"""REST API integration tests (SQLite DB, scripted streams/processors: no models or hardware needed)."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.database.models import Camera, SnapshotEvent, VideoJob
from app.main import create_app
from app.snapshot.snapshot_capture import build_snapshot_job
from conftest import login, make_settings, wait_for
from helpers import FakeStream, astronaut, blank, facing_obs, write_video
from test_snapshot import decision

RTSP = "rtsp://admin:S3cret-pw@192.168.1.50:554/Streaming/Channels/101"


def mk_camera(c, **kw):
    body = {"name": "Lobby", "source_type": "rtsp", "source": RTSP, **kw}
    r = c.post("/api/v1/cameras", json=body, headers=c.headers_admin)
    assert r.status_code == 201, r.text
    return r.json()


def add_snapshot(c, camera_id="camera_01", when=None, track=1):
    from helpers import settings as eff
    job = build_snapshot_job(astronaut(), decision(track), camera_id, eff(), event_time=when)
    assert c.ctx.writer.submit(job)
    assert wait_for(lambda: job.event_id not in c.ctx.writer.in_flight_ids())
    return job.event_id


# ------------------------------------------------------------------ auth
def test_health_is_public_but_everything_else_needs_login(fake_client):
    c = fake_client
    assert c.get("/health").json() == {"status": "ok", "database": True}
    for path in ("/api/v1/cameras", "/api/v1/snapshots", "/api/v1/config", "/api/v1/stats", "/api/v1/video/jobs"):
        assert c.get(path).status_code == 401, path
    assert c.get("/api/v1/snapshots", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_login_failure_and_lockout(fake_client):
    c = fake_client
    for _ in range(5):
        assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "nope"}).status_code == 401
    assert c.post("/api/v1/auth/login", json={"username": "admin", "password": "test-password"}).status_code == 429


def test_viewer_cannot_modify(fake_client):
    c = fake_client
    cam = mk_camera(c)
    h = c.headers_viewer
    assert c.get("/api/v1/cameras", headers=h).status_code == 200
    assert c.post("/api/v1/cameras", json={"name": "x", "source_type": "webcam", "source": "0"}, headers=h).status_code == 403
    assert c.patch(f"/api/v1/cameras/{cam['id']}", json={"name": "y"}, headers=h).status_code == 403
    assert c.post(f"/api/v1/cameras/{cam['id']}/start", headers=h).status_code == 403
    assert c.delete(f"/api/v1/cameras/{cam['id']}", headers=h).status_code == 403
    assert c.patch("/api/v1/config", json={"max_yaw_angle": 30}, headers=h).status_code == 403


# --------------------------------------------------------------- cameras
def test_register_list_get_update_delete(fake_client):
    c, H = fake_client, fake_client.headers_admin
    a = mk_camera(c)
    b = mk_camera(c, name="Door", settings={"max_pitch_angle": 33})
    assert (a["id"], b["id"]) == ("camera_01", "camera_02")
    assert b["settings"]["max_pitch_angle"] == 33 and b["effective_settings"]["max_pitch_angle"] == 33
    assert a["effective_settings"]["max_pitch_angle"] == 20                      # inherits the global default
    assert [x["id"] for x in c.get("/api/v1/cameras", headers=H).json()] == ["camera_01", "camera_02"]
    assert c.get("/api/v1/cameras/camera_02", headers=H).json()["name"] == "Door"

    r = c.patch("/api/v1/cameras/camera_02", headers=H,
                json={"name": "Back door", "settings": {"snapshot_cooldown_seconds": 30}})
    out = r.json()
    assert r.status_code == 200 and out["name"] == "Back door"
    assert out["settings"]["snapshot_cooldown_seconds"] == 30 and out["settings"]["max_pitch_angle"] == 33  # merged
    assert c.patch("/api/v1/cameras/camera_02", headers=H, json={"snapshot_enabled": False}).json()["snapshot_enabled"] is False

    assert c.delete("/api/v1/cameras/camera_02", headers=H).status_code == 204
    assert c.get("/api/v1/cameras/camera_02", headers=H).status_code == 404
    assert c.delete("/api/v1/cameras/camera_02", headers=H).status_code == 404


def test_camera_validation_and_conflicts(fake_client):
    c, H = fake_client, fake_client.headers_admin
    bad = [{"name": "x", "source_type": "rtsp", "source": "http://h/x"},
           {"name": "", "source_type": "rtsp", "source": RTSP},
           {"name": "x", "source_type": "usb", "source": "0"},
           {"name": "x", "source_type": "webcam", "source": "../../x"},
           {"name": "x", "source_type": "rtsp", "source": RTSP, "id": "../evil"},
           {"name": "x", "source_type": "rtsp", "source": RTSP, "settings": {"max_yaw_angle": 500}},
           {"name": "x", "source_type": "rtsp", "source": RTSP, "settings": {"unknown": 1}}]
    for body in bad:
        r = c.post("/api/v1/cameras", json=body, headers=H)
        assert r.status_code == 422, body
        assert "S3cret" not in r.text                                          # validation errors don't echo input
    mk_camera(c, id="lobby")
    assert c.post("/api/v1/cameras", json={"id": "lobby", "name": "d", "source_type": "webcam", "source": "0"},
                  headers=H).status_code == 409


def test_max_cameras_limit(fake_client):
    c = fake_client                     # fixture sets MAX_CAMERAS=3
    for _ in range(3):
        mk_camera(c)
    r = c.post("/api/v1/cameras", json={"name": "x", "source_type": "webcam", "source": "0"}, headers=c.headers_admin)
    assert r.status_code == 409 and "MAX_CAMERAS" in r.json()["detail"]


def test_credentials_are_never_returned_or_stored_in_plaintext(fake_client):
    c, H = fake_client, fake_client.headers_admin
    cam = mk_camera(c)
    blob = json.dumps([cam, c.get("/api/v1/cameras", headers=H).json(), c.get("/api/v1/cameras/camera_01", headers=H).json(),
                       c.get("/api/v1/stats", headers=H).json(), c.get("/api/v1/metrics", headers=H).json()])
    for secret in ("S3cret", "admin:", "192.168.1.50:554/Streaming", "Channels/101"):
        assert secret not in blob
    assert cam["source_display"] == "rtsp://192.168.1.50:554/***" and "source" not in cam
    with c.ctx.session_factory() as db:
        row = db.get(Camera, "camera_01")
        assert "S3cret" not in row.source_encrypted and "192.168" not in row.source_encrypted


def test_start_stop_status_cycle(fake_client):
    c, H = fake_client, fake_client.headers_admin
    mk_camera(c)
    assert c.get("/api/v1/cameras/camera_01/status", headers=H).json()["state"] == "stopped"
    r = c.post("/api/v1/cameras/camera_01/start", headers=H)
    assert r.status_code == 200 and r.json()["desired_running"] is True
    assert wait_for(lambda: c.get("/api/v1/cameras/camera_01/status", headers=H).json()["state"] == "running")
    st = c.get("/api/v1/cameras/camera_01/status", headers=H).json()
    assert wait_for(lambda: c.get("/api/v1/cameras/camera_01/status", headers=H).json()["frames_processed"] > 2)
    assert st["live_available"] is True
    assert c.get("/api/v1/stats", headers=H).json()["active_cameras"] == 1
    assert c.post("/api/v1/cameras/camera_01/start", headers=H).status_code == 200        # idempotent

    r = c.post("/api/v1/cameras/camera_01/stop", headers=H)
    assert r.json()["status"]["state"] == "stopped" and r.json()["desired_running"] is False
    assert c.get("/api/v1/stats", headers=H).json()["active_cameras"] == 0
    assert c.ctx.camera_manager.get("camera_01").state == "stopped"
    assert c.post("/api/v1/cameras/nope/start", headers=H).status_code == 404


def test_deleting_a_running_camera_stops_its_worker(fake_client):
    c, H = fake_client, fake_client.headers_admin
    mk_camera(c)
    c.post("/api/v1/cameras/camera_01/start", headers=H)
    worker = c.ctx.camera_manager.get("camera_01")
    assert wait_for(lambda: worker.is_running)
    assert c.delete("/api/v1/cameras/camera_01", headers=H).status_code == 204
    assert worker.state == "stopped" and c.ctx.camera_manager.get("camera_01") is None


def test_hot_update_of_running_camera_settings(fake_client):
    c, H = fake_client, fake_client.headers_admin
    mk_camera(c)
    c.post("/api/v1/cameras/camera_01/start", headers=H)
    worker = c.ctx.camera_manager.get("camera_01")
    c.patch("/api/v1/cameras/camera_01", headers=H, json={"settings": {"max_yaw_angle": 44}})
    assert worker.spec.overrides.max_yaw_angle == 44 and worker.is_running


def test_connectivity_test_endpoints(fake_client):
    c, H = fake_client, fake_client.headers_admin
    c.ctx.stream_factory = lambda spec: FakeStream([blank(320, 240)] * 5)
    r = c.post("/api/v1/cameras/test", json={"source_type": "rtsp", "source": RTSP}, headers=H).json()
    assert r["ok"] is True and (r["width"], r["height"]) == (320, 240) and "S3cret" not in json.dumps(r)
    c.ctx.stream_factory = lambda spec: FakeStream([], open_ok=False)
    r = c.post("/api/v1/cameras/test", json={"source_type": "rtsp", "source": RTSP}, headers=H).json()
    assert r["ok"] is False and "S3cret" not in json.dumps(r)
    mk_camera(c)
    assert c.post("/api/v1/cameras/camera_01/test", headers=H).json()["ok"] is False
    assert c.post("/api/v1/cameras/test", json={"source_type": "rtsp", "source": "ftp://x"}, headers=H).status_code == 422


def test_calibration_from_live_face(fake_client):
    c, H = fake_client, fake_client.headers_admin
    mk_camera(c)
    r = c.post("/api/v1/cameras/camera_01/calibrate", headers=H)
    assert r.status_code == 409                                                # not running: nothing to calibrate from
    c.state["script"] = lambda i: [facing_obs(yaw=3.0, pitch=-26.0)]           # ceiling camera: looks "down"
    c.post("/api/v1/cameras/camera_01/start", headers=H)
    assert wait_for(lambda: c.get("/api/v1/cameras/camera_01/tracks", headers=H).json()["tracks"])
    track = c.get("/api/v1/cameras/camera_01/tracks", headers=H).json()["tracks"][0]
    assert track["state"] == "not_facing" and "pitch_exceeded" in track["reasons"]
    r = c.post("/api/v1/cameras/camera_01/calibrate", headers=H).json()
    assert r["pitch_offset"] == pytest.approx(-26.0, abs=0.1) and r["yaw_offset"] == pytest.approx(3.0, abs=0.1)
    cam = c.get("/api/v1/cameras/camera_01", headers=H).json()
    assert cam["effective_settings"]["pitch_offset"] == pytest.approx(-26.0, abs=0.1)
    assert wait_for(lambda: c.get("/api/v1/cameras/camera_01/tracks", headers=H).json()["tracks"][0]["state"] == "facing")


def test_end_to_end_with_scripted_face_creates_snapshot_via_camera(fake_client):
    """camera running + person faces it -> snapshot stored -> visible through the API; looking away -> none."""
    c, H = fake_client, fake_client.headers_admin
    mk_camera(c, settings={"min_look_duration_seconds": 0.3, "processing_fps": 30, "snapshot_cooldown_seconds": 30})
    c.state["script"] = lambda i: [facing_obs(yaw=60)]                         # looking away
    c.post("/api/v1/cameras/camera_01/start", headers=H)
    assert wait_for(lambda: c.get("/api/v1/cameras/camera_01/status", headers=H).json()["frames_processed"] > 20)
    assert c.get("/api/v1/snapshots", headers=H).json()["total"] == 0
    c.state["script"] = lambda i: [facing_obs(yaw=2)]                          # looks at the camera
    assert wait_for(lambda: c.get("/api/v1/snapshots", headers=H).json()["total"] == 1, timeout=10)
    import time; time.sleep(1.5)
    snaps = c.get("/api/v1/snapshots", headers=H).json()
    assert snaps["total"] == 1                                                 # cooldown + once per look


# ------------------------------------------------------------- snapshots
def test_snapshot_listing_filters_pagination_and_images(fake_client):
    c, H = fake_client, fake_client.headers_admin
    now = datetime.now(timezone.utc)
    ids = [add_snapshot(c, "camera_01", now - timedelta(hours=i), track=i % 3) for i in range(5)]
    other = add_snapshot(c, "camera_02", now - timedelta(minutes=5), track=9)

    r = c.get("/api/v1/snapshots?page_size=4", headers=H).json()
    assert r["total"] == 6 and len(r["items"]) == 4 and r["page"] == 1
    times = [i["event_time"] for i in r["items"]]
    assert times == sorted(times, reverse=True)                                # newest first
    assert len(c.get("/api/v1/snapshots?page_size=4&page=2", headers=H).json()["items"]) == 2
    assert c.get("/api/v1/snapshots?page_size=4&page=3", headers=H).json()["items"] == []
    assert c.get("/api/v1/snapshots?camera_id=camera_02", headers=H).json()["total"] == 1
    assert c.get("/api/v1/snapshots?tracking_id=9", headers=H).json()["items"][0]["id"] == other
    start = (now - timedelta(hours=2, minutes=30)).isoformat()
    assert c.get("/api/v1/snapshots", params={"camera_id": "camera_01", "start": start}, headers=H).json()["total"] == 3
    end = (now - timedelta(hours=3, minutes=30)).isoformat()
    assert c.get("/api/v1/snapshots", params={"camera_id": "camera_01", "end": end}, headers=H).json()["total"] == 1
    assert c.get("/api/v1/snapshots?page_size=1000", headers=H).status_code == 422
    assert c.get("/api/v1/snapshots?page=0", headers=H).status_code == 422

    item = c.get(f"/api/v1/snapshots/{ids[0]}", headers=H).json()
    for key in ("id", "camera_id", "tracking_id", "event_time", "event_time_local", "face_confidence", "yaw",
                "pitch", "roll", "look_duration_seconds", "camera_config", "event_type", "face_url", "image_url"):
        assert key in item
    assert item["timezone"] == "Asia/Kolkata" and item["event_time_local"].endswith("+05:30")
    assert item["event_time"].endswith("Z") or item["event_time"].endswith("+00:00")        # UTC in the API/DB

    for kind, url in (("original", "image"), ("face", "face"), ("annotated", "annotated")):
        r = c.get(f"/api/v1/snapshots/{ids[0]}/{url}", headers=H)
        assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.content[:2] == b"\xff\xd8", kind
        assert c.get(f"/api/v1/snapshots/{ids[0]}/{url}").status_code == 401                    # authenticated only
    assert c.get("/api/v1/snapshots/does-not-exist", headers=H).status_code == 404
    assert c.get("/api/v1/snapshots/does-not-exist/image", headers=H).status_code == 404


def test_snapshot_responses_never_expose_server_paths(fake_client):
    c, H = fake_client, fake_client.headers_admin
    sid = add_snapshot(c)
    blob = json.dumps([c.get(f"/api/v1/snapshots/{sid}", headers=H).json(), c.get("/api/v1/snapshots", headers=H).json(),
                       c.get("/api/v1/config", headers=H).json()])
    root = str(c.ctx.settings.snapshot_storage_path)
    assert root not in blob and "/tmp" not in blob and ".jpg" not in blob
    assert "face_path" not in blob and "original_path" not in blob


def test_delete_snapshot_removes_row_and_files(fake_client):
    c, H = fake_client, fake_client.headers_admin
    sid = add_snapshot(c)
    with c.ctx.session_factory() as db:
        ev = db.get(SnapshotEvent, sid)
        keys = [ev.face_path, ev.original_path, ev.annotated_path]
    assert all(c.ctx.storage.exists(k) for k in keys)
    assert c.delete(f"/api/v1/snapshots/{sid}", headers=c.headers_viewer).status_code == 403   # authorization rule
    assert c.get(f"/api/v1/snapshots/{sid}", headers=H).status_code == 200
    assert c.delete(f"/api/v1/snapshots/{sid}", headers=H).status_code == 204
    assert not any(c.ctx.storage.exists(k) for k in keys)
    assert c.get(f"/api/v1/snapshots/{sid}", headers=H).status_code == 404
    assert c.delete(f"/api/v1/snapshots/{sid}", headers=H).status_code == 404


def test_missing_image_file_gives_404_not_500(fake_client):
    c, H = fake_client, fake_client.headers_admin
    sid = add_snapshot(c)
    with c.ctx.session_factory() as db:
        c.ctx.storage.delete(db.get(SnapshotEvent, sid).face_path)
    assert c.get(f"/api/v1/snapshots/{sid}/face", headers=H).status_code == 404


# ---------------------------------------------------------------- config
def test_config_get_patch_validation_and_persistence(fake_client):
    c, H = fake_client, fake_client.headers_admin
    cfg = c.get("/api/v1/config", headers=H).json()
    assert cfg["defaults"]["face_confidence_threshold"] == 0.6 and cfg["defaults"]["max_yaw_angle"] == 20
    assert cfg["defaults"]["min_look_duration_seconds"] == 0.75 and cfg["defaults"]["snapshot_cooldown_seconds"] == 10
    assert "database_url" not in json.dumps(cfg) and "secret" not in json.dumps(cfg).lower()

    r = c.patch("/api/v1/config", json={"max_yaw_angle": 25, "snapshot_cooldown_seconds": 5}, headers=H)
    assert r.status_code == 200 and r.json()["defaults"]["max_yaw_angle"] == 25
    mk_camera(c)
    assert c.get("/api/v1/cameras/camera_01", headers=H).json()["effective_settings"]["max_yaw_angle"] == 25

    for bad in ({"max_yaw_angle": 500}, {"max_yaw_angle": -1}, {"face_confidence_threshold": 0}, {"jpeg_quality": 5},
                {"database_url": "x"}, {"snapshot_cooldown_seconds": "abc"}, {}):
        r = c.patch("/api/v1/config", json=bad, headers=H)
        assert r.status_code == 422, bad
        assert r.json()["detail"]
    assert c.get("/api/v1/config", headers=H).json()["defaults"]["max_yaw_angle"] == 25      # unchanged by failures

    c.ctx.runtime_config.load()                                                               # survives a reload from DB
    assert c.ctx.runtime_config.get().snapshot_cooldown_seconds == 5


# ------------------------------------------------------------ live view
def test_live_stream_token_flow(fake_client):
    c, H = fake_client, fake_client.headers_admin
    mk_camera(c)
    assert c.post("/api/v1/cameras/camera_01/stream-token").status_code == 401
    tok = c.post("/api/v1/cameras/camera_01/stream-token", headers=H).json()
    assert tok["url"].startswith("/api/v1/cameras/camera_01/live?token=") and tok["expires_in"] == 120
    assert c.get("/api/v1/cameras/camera_01/live?token=garbage").status_code == 401
    assert c.get("/api/v1/cameras/camera_01/live").status_code == 422                          # token required
    # an ordinary API token must not work as a stream token
    api_tok = H["Authorization"].split()[1]
    assert c.get(f"/api/v1/cameras/camera_01/live?token={api_tok}").status_code == 401
    # camera not running -> clear message instead of a fake stream
    r = c.get(tok["url"])
    assert r.status_code == 409 and "not running" in r.json()["detail"]
    mk_camera(c, name="Other")
    other = c.post("/api/v1/cameras/camera_02/stream-token", headers=H).json()
    assert c.get(f"/api/v1/cameras/camera_01/live?token={other['token']}").status_code == 403   # token bound to a camera


# ----------------------------------------------------------------- video
def test_video_upload_validation(fake_client, tmp_path):
    c, H = fake_client, fake_client.headers_admin
    assert c.post("/api/v1/video/upload", files={"file": ("x.txt", b"hello")}, headers=H).status_code == 415
    r = c.post("/api/v1/video/upload", files={"file": ("fake.mp4", b"this is not a video" * 100)}, headers=H)
    assert r.status_code == 422 and "readable video" in r.json()["detail"]
    assert not list(c.ctx.settings.upload_storage_path.glob("*"))                              # junk upload removed
    assert c.post("/api/v1/video/upload", files={"file": ("a.mp4", b"x")}, data={"camera_id": "ghost"},
                  headers=H).status_code == 404
    v = write_video(tmp_path / "v.mp4", [("face", 1)])
    assert c.post("/api/v1/video/upload", files={"file": ("v.mp4", v.read_bytes())}, headers=c.headers_viewer).status_code == 403
    assert c.post("/api/v1/video/upload", files={"file": ("v.mp4", v.read_bytes())}).status_code == 401


def test_video_upload_size_limit(tmp_path):
    s = make_settings(tmp_path, max_upload_mb=1)
    app = create_app(s, processor_factory=lambda: None, run_background=False)
    with TestClient(app) as c:
        h = login(c)
        r = c.post("/api/v1/video/upload", files={"file": ("big.mp4", b"\0" * (2 * 1024 * 1024))}, headers=h)
        assert r.status_code == 413
        assert not list(s.upload_storage_path.glob("*"))


def test_video_job_lifecycle_with_scripted_face(fake_client, tmp_path):
    c, H = fake_client, fake_client.headers_admin
    c.state["script"] = lambda i: [facing_obs()]
    v = write_video(tmp_path / "v.mp4", [("face", 4)])
    r = c.post("/api/v1/video/upload", files={"file": ("../../evil name!.mp4", v.read_bytes())}, headers=H)
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["camera_id"].startswith("upload_") and job["filename"] == "evil name_.mp4"        # sanitised
    assert "stored_path" not in job
    assert wait_for(lambda: c.get(f"/api/v1/video/jobs/{job['id']}", headers=H).json()["status"] == "completed", timeout=30)
    done = c.get(f"/api/v1/video/jobs/{job['id']}", headers=H).json()
    assert done["progress"] == 1.0 and done["snapshots_count"] == 1 and done["processed_frames"] >= 30
    snaps = c.get(f"/api/v1/snapshots?camera_id={job['camera_id']}", headers=H).json()
    assert snaps["total"] == 1
    assert not list(c.ctx.settings.upload_storage_path.glob("*"))                                 # upload removed afterwards
    assert c.get("/api/v1/video/jobs", headers=H).json()[0]["id"] == job["id"]
    assert c.get("/api/v1/video/jobs/nope", headers=H).status_code == 404
    assert c.post(f"/api/v1/video/jobs/{job['id']}/stop", headers=H).status_code == 409            # already completed


def test_video_job_can_be_stopped(fake_client, tmp_path):
    import time
    c, H = fake_client, fake_client.headers_admin

    def slow(i):
        time.sleep(0.05)
        return []
    c.state["script"] = slow
    v = write_video(tmp_path / "long.mp4", [("blank", 60)])
    job = c.post("/api/v1/video/upload", files={"file": ("long.mp4", v.read_bytes())}, headers=H).json()
    assert wait_for(lambda: c.get(f"/api/v1/video/jobs/{job['id']}", headers=H).json()["status"] == "running", timeout=15)
    assert c.post(f"/api/v1/video/jobs/{job['id']}/stop", headers=H).status_code == 200
    assert wait_for(lambda: c.get(f"/api/v1/video/jobs/{job['id']}", headers=H).json()["status"] == "stopped", timeout=15)
    final = c.get(f"/api/v1/video/jobs/{job['id']}", headers=H).json()
    assert 0 < final["processed_frames"] < 600


def test_video_job_uses_camera_calibration(fake_client, tmp_path):
    c, H = fake_client, fake_client.headers_admin
    mk_camera(c, settings={"yaw_offset": 40})                                                    # camera sits 40 deg off-axis
    c.state["script"] = lambda i: [facing_obs(yaw=0)]
    v = write_video(tmp_path / "v.mp4", [("face", 3)])
    j = c.post("/api/v1/video/upload", files={"file": ("v.mp4", v.read_bytes())}, data={"camera_id": "camera_01"},
               headers=H).json()
    assert wait_for(lambda: c.get(f"/api/v1/video/jobs/{j['id']}", headers=H).json()["status"] == "completed", timeout=30)
    assert c.get("/api/v1/snapshots", headers=H).json()["total"] == 0                            # looking at 0 deg = away


def test_interrupted_jobs_are_marked_failed_on_startup(fake_client):
    c = fake_client
    with c.ctx.session_factory() as db:
        db.add(VideoJob(id="j1", camera_id="upload_j1", filename="a.mp4", status="running"))
        db.commit()
    assert c.ctx.video_runner.recover_interrupted() == 1
    with c.ctx.session_factory() as db:
        j = db.get(VideoJob, "j1")
        assert j.status == "failed" and "restart" in j.error


def test_cameras_marked_running_restart_with_the_app(tmp_path):
    s = make_settings(tmp_path)
    factory = lambda spec: FakeStream([blank()] * 5000)
    app1 = create_app(s, stream_factory=factory, processor_factory=lambda: __import__("helpers").scripted_processor(lambda i: []),
                      run_background=False)
    with TestClient(app1) as c:
        h = login(c)
        mk = c.post("/api/v1/cameras", json={"name": "L", "source_type": "rtsp", "source": RTSP}, headers=h).json()
        c.post(f"/api/v1/cameras/{mk['id']}/start", headers=h)
    app2 = create_app(s, stream_factory=factory, processor_factory=lambda: __import__("helpers").scripted_processor(lambda i: []),
                      run_background=True)
    with TestClient(app2) as c2:
        w = c2.app.state.ctx.camera_manager.get("camera_01")
        assert w is not None and wait_for(lambda: w.is_running)
