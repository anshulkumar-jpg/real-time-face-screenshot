"""End-to-end tests with the REAL detection models (YuNet + MediaPipe Face Landmarker).

Uses videos built from a public-domain photo (NASA astronaut portrait, facing the camera) because no CCTV
hardware is available.  No RTSP camera is involved in these tests.
"""
import socket
import threading
import time

import cv2
import httpx
import numpy as np
import pytest
import uvicorn

from app.main import create_app
from conftest import login, make_settings, needs_models, wait_for
from helpers import FakeStream, astronaut, write_video

pytestmark = needs_models


def upload(c, path, camera_id=None):
    data = {"camera_id": camera_id} if camera_id else None
    r = c.post("/api/v1/video/upload", files={"file": (path.name, path.read_bytes())}, data=data,
               headers=c.headers_admin)
    assert r.status_code == 202, r.text
    jid = r.json()["id"]
    job = wait_for(lambda: (j := c.get(f"/api/v1/video/jobs/{jid}", headers=c.headers_admin).json())["status"]
                   in ("completed", "failed", "stopped") and j, timeout=120)
    assert job["status"] == "completed", job
    return job


def snapshots(c, camera_id):
    return c.get(f"/api/v1/snapshots?camera_id={camera_id}", headers=c.headers_admin).json()


def test_person_faces_camera_snapshot_is_saved_with_metadata_and_images(real_client, tmp_path):
    c = real_client
    job = upload(c, write_video(tmp_path / "look.mp4", [("face", 3)]))
    assert job["processed_frames"] >= 25
    snaps = snapshots(c, job["camera_id"])
    assert snaps["total"] == 1
    s = snaps["items"][0]

    # metadata required by the specification
    assert s["id"] and s["camera_id"] == job["camera_id"] and s["tracking_id"] >= 1
    assert s["face_confidence"] >= 0.6 and abs(s["yaw"]) < 20 and abs(s["pitch"]) < 20
    assert s["look_duration_seconds"] >= 0.75 and s["event_type"] == "camera_look"
    assert s["camera_config"]["max_yaw_angle"] == 20 and s["camera_config"]["min_look_duration_seconds"] == 0.75
    assert s["details"]["pose_source"] == "mediapipe_matrix" and s["details"]["video_time_seconds"] >= 0.7

    # persisted in the database as UTC
    from sqlalchemy import select
    from app.database.models import SnapshotEvent
    with c.ctx.session_factory() as db:
        ev = db.scalars(select(SnapshotEvent)).one()
        assert ev.event_time.utcoffset().total_seconds() == 0 and ev.face_path.startswith(job["camera_id"] + "/")

    H = c.headers_admin
    img = lambda u: cv2.imdecode(np.frombuffer(c.get(u, headers=H).content, np.uint8), cv2.IMREAD_COLOR)
    orig, face, ann = img(s["image_url"]), img(s["face_url"]), img(s["annotated_url"])
    ref = astronaut()
    assert orig.shape == ref.shape and np.mean(np.abs(orig.astype(int) - ref.astype(int))) < 10   # raw frame, not annotated
    assert face.shape[0] < 250 and face.shape[1] < 250 and min(face.shape[:2]) > 80                # a face crop
    green = np.all(np.abs(ann.astype(int) - np.array([0, 200, 0])) < 40, axis=2)
    assert green.sum() > 100 and (np.all(np.abs(orig.astype(int) - np.array([0, 200, 0])) < 40, axis=2).sum() < 20)
    # the crop really contains a detectable face
    from app.detection.face_detector import create_face_detector
    from conftest import MODELS
    padded = cv2.copyMakeBorder(face, 40, 40, 40, 40, cv2.BORDER_REPLICATE)
    assert len(create_face_detector("yunet", MODELS).detect(padded)) >= 1


def test_person_looking_away_produces_no_snapshot(real_client, tmp_path):
    """The camera is calibrated for a person looking 35 deg to the side; this person looks straight ahead."""
    c, H = real_client, real_client.headers_admin
    c.post("/api/v1/cameras", headers=H, json={"id": "side_cam", "name": "Side", "source_type": "webcam",
                                               "source": "0", "settings": {"yaw_offset": 35}})
    v = write_video(tmp_path / "look.mp4", [("face", 4)])
    job = upload(c, v, "side_cam")
    assert job["processed_frames"] >= 30 and job["snapshots_count"] == 0
    assert snapshots(c, job["camera_id"])["total"] == 0
    # control: same video, default calibration, does produce one
    assert snapshots(c, upload(c, v)["camera_id"])["total"] == 1


def test_stricter_threshold_rejects_the_same_pose(real_client, tmp_path):
    c, H = real_client, real_client.headers_admin
    v = write_video(tmp_path / "look.mp4", [("face", 3)])
    c.post("/api/v1/cameras", headers=H, json={"id": "strict", "name": "S", "source_type": "webcam", "source": "0",
                                               "settings": {"max_pitch_angle": 3}})   # subject pitch is ~ -7 deg
    assert snapshots(c, upload(c, v, "strict")["camera_id"])["total"] == 0
    c.patch("/api/v1/cameras/strict", headers=H, json={"settings": {"max_pitch_angle": 25}})
    assert snapshots(c, upload(c, v, "strict")["camera_id"])["total"] == 1


def test_too_short_look_is_ignored(real_client, tmp_path):
    job = upload(real_client, write_video(tmp_path / "short.mp4", [("blank", 1), ("face", 0.5), ("blank", 1)]))
    assert snapshots(real_client, job["camera_id"])["total"] == 0


def test_cooldown_and_repeat_looks(real_client, tmp_path):
    c, H = real_client, real_client.headers_admin
    # look 1.5 s, leave 2.5 s, look again, leave, look again (video time: 0-1.5, 4-5.5, 8-9.5 s)
    v = write_video(tmp_path / "rep.mp4", [("face", 1.5), ("blank", 2.5), ("face", 1.5), ("blank", 2.5), ("face", 1.5)])
    assert c.patch("/api/v1/config", headers=H, json={"snapshot_cooldown_seconds": 10}).status_code == 200
    assert snapshots(c, upload(c, v)["camera_id"])["total"] == 1                 # cooldown suppresses repeats
    c.patch("/api/v1/config", headers=H, json={"snapshot_cooldown_seconds": 0})
    assert snapshots(c, upload(c, v)["camera_id"])["total"] == 3                 # look away + look back => new snapshot
    c.patch("/api/v1/config", headers=H, json={"snapshot_cooldown_seconds": 3})
    assert snapshots(c, upload(c, v)["camera_id"])["total"] == 3                 # gaps (4 s) exceed a 3 s cooldown


def test_two_people_in_one_frame_each_get_one_snapshot(real_client, tmp_path):
    c = real_client
    a = astronaut()
    canvas = np.full((520, 1100, 3), 35, np.uint8)
    canvas[:512, :512] = a
    canvas[:512, 560:1072] = cv2.flip(a, 1)                 # mirrored copy = a second person facing the camera
    path = tmp_path / "two.mp4"
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (1100, 520))
    for _ in range(30):
        w.write(canvas)
    w.release()
    job = upload(c, path)
    items = snapshots(c, job["camera_id"])["items"]
    assert len(items) == 2 and len({i["tracking_id"] for i in items}) == 2
    xs = sorted((i["bbox"]["x1"] + i["bbox"]["x2"]) / 2 for i in items)
    assert xs[0] < 400 and xs[1] > 700


# ------------------------------------------------- real camera worker + live view
@pytest.fixture
def live_server(tmp_path):
    """Real HTTP server (needed for an endless MJPEG response) with a 'camera' that replays a face photo."""
    s = make_settings(tmp_path)
    face = astronaut()
    app = create_app(s, stream_factory=lambda spec: FakeStream([face] * 100000, delay=0.04), run_background=False)
    sock = socket.socket(); sock.bind(("127.0.0.1", 0)); port = sock.getsockname()[1]; sock.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    assert wait_for(lambda: server.started, timeout=20)
    yield f"http://127.0.0.1:{port}", app
    server.should_exit = True
    t.join(timeout=20)


def test_live_camera_real_pipeline_snapshot_and_mjpeg_stream(live_server):
    base, app = live_server
    with httpx.Client(base_url=base, timeout=20) as http:
        tok = http.post("/api/v1/auth/login", json={"username": "admin", "password": "test-password"}).json()["access_token"]
        H = {"Authorization": f"Bearer {tok}"}
        cam = http.post("/api/v1/cameras", headers=H, json={
            "name": "Replay", "source_type": "rtsp", "source": "rtsp://user:pw@10.9.9.9/none",
            "settings": {"processing_fps": 10}}).json()
        assert http.post(f"/api/v1/cameras/{cam['id']}/start", headers=H).status_code == 200
        assert wait_for(lambda: http.get(f"/api/v1/cameras/{cam['id']}/status", headers=H).json()["state"] == "running", 20)
        # snapshot appears after the look-duration condition is satisfied
        assert wait_for(lambda: http.get("/api/v1/snapshots", headers=H).json()["total"] == 1, timeout=20)
        # live MJPEG with server-side annotations; the RTSP URL never reaches the browser
        url = http.post(f"/api/v1/cameras/{cam['id']}/stream-token", headers=H).json()["url"]
        assert "rtsp" not in url and "10.9.9.9" not in url
        buf = b""
        with http.stream("GET", url) as r:
            assert r.status_code == 200 and r.headers["content-type"].startswith("multipart/x-mixed-replace")
            for chunk in r.iter_bytes():
                buf += chunk
                if buf.count(b"\xff\xd8") >= 1 and buf.count(b"\r\n--frame") >= 1:
                    break
                if len(buf) > 3_000_000:
                    break
        start = buf.index(b"\xff\xd8")
        end = buf.index(b"\r\n--frame", start)
        frame = cv2.imdecode(np.frombuffer(buf[start:end], np.uint8), cv2.IMREAD_COLOR)
        assert frame is not None and frame.shape[1] > 100
        green = np.all(np.abs(frame.astype(int) - np.array([0, 200, 0])) < 40, axis=2)
        assert green.sum() > 50                                            # facing => green bounding box drawn
        tracks = http.get(f"/api/v1/cameras/{cam['id']}/tracks", headers=H).json()["tracks"]
        assert tracks and tracks[0]["state"] == "facing" and abs(tracks[0]["yaw"]) < 20
        # a second snapshot is NOT taken while the person keeps looking (cooldown / once per episode)
        time.sleep(2.0)
        assert http.get("/api/v1/snapshots", headers=H).json()["total"] == 1
        assert http.post(f"/api/v1/cameras/{cam['id']}/stop", headers=H).status_code == 200
