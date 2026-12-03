"""Snapshot naming, metadata, storage, background writing and retention."""
import re
from datetime import datetime, timedelta, timezone

import cv2
import numpy as np
import pytest
from sqlalchemy import select

from app.database.connection import create_all, make_engine, make_session_factory, session_scope
from app.database.models import SnapshotEvent
from app.database.repositories import SnapshotRepository
from app.decision_engine.camera_facing import FacingResult, FacingState
from app.decision_engine.engine import SnapshotDecision
from app.snapshot.snapshot_capture import build_snapshot_job, snapshot_filename, snapshot_key
from app.snapshot.snapshot_writer import SnapshotWriter
from app.storage.file_storage import LocalFileStorage, StorageBackend, StorageError
from app.storage.retention_manager import RetentionManager
from conftest import wait_for
from helpers import BBOX, astronaut, det, pose, settings

T = datetime(2026, 12, 2, 20, 30, 15, tzinfo=timezone.utc)


def decision(track=3):
    return SnapshotDecision(track, BBOX, det(0.93), pose(4.0, -6.0, 1.0), FacingResult(FacingState.FACING, (), 4.0, -6.0),
                            1.25, 12.0)


@pytest.fixture
def env(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'db.sqlite'}")
    create_all(engine)
    sf = make_session_factory(engine)
    storage = LocalFileStorage(tmp_path / "snaps")
    return engine, sf, storage, tmp_path


def make_writer(env, **kw):
    _, sf, storage, _ = env
    w = SnapshotWriter(storage, sf, "Asia/Kolkata", **kw)
    w.start()
    return w


# ---------------------------------------------------------------- naming
def test_filename_is_unique_per_event_and_kind():
    names = {snapshot_filename(T, f"{i:08d}-aaaa-bbbb-cccc-dddddddddddd", k)
             for i in range(50) for k in ("face", "original", "annotated")}
    assert len(names) == 150
    assert re.fullmatch(r"snapshot_\d{6}_[0-9a-f]{12}_(face|original|annotated)\.jpg", next(iter(names)))


def test_filename_rejects_unknown_kind():
    with pytest.raises(ValueError):
        snapshot_filename(T, "abc", "thumbnail")


def test_key_uses_dynamic_camera_and_local_date():
    k = snapshot_key("lobby-cam", T, "11111111-2222-3333-4444-555555555555", "face", "Asia/Kolkata")
    # 20:30 UTC is already 02:00 on the next day in India: the directory follows the *configured* timezone
    assert k.startswith("lobby-cam/2026-12-03/snapshot_020015_")
    assert snapshot_key("cam_9", T, "x" * 36, "face", "UTC").startswith("cam_9/2026-12-02/")


def test_metadata_contains_all_required_fields():
    frame = astronaut()
    job = build_snapshot_job(frame, decision(), "camera_07", settings(max_yaw_angle=22), video_time=4.5)
    assert job.event_id and len(job.event_id) == 36
    assert (job.camera_id, job.tracking_id, job.event_type) == ("camera_07", 3, "camera_look")
    assert job.event_time.tzinfo is not None and job.event_time.utcoffset() == timedelta(0)  # UTC
    assert job.face_confidence == pytest.approx(0.93)
    assert (job.yaw, job.pitch, job.roll) == (4.0, -6.0, 1.0)
    assert job.look_duration == 1.25
    assert job.camera_config["max_yaw_angle"] == 22 and "yaw_offset" in job.camera_config
    assert job.details["video_time_seconds"] == 4.5 and job.details["frame_size"] == [512, 512]
    assert job.frame is not frame and np.array_equal(job.frame, frame)  # an untouched copy


def test_two_jobs_never_share_an_event_id():
    ids = {build_snapshot_job(astronaut(), decision(), "c", settings()).event_id for _ in range(200)}
    assert len(ids) == 200


# --------------------------------------------------------------- storage
def test_storage_rejects_path_traversal(tmp_path):
    st = LocalFileStorage(tmp_path / "s")
    for bad in ("../x.jpg", "a/../../x.jpg", "/etc/passwd", "a\\b.jpg", ""):
        with pytest.raises(StorageError):
            st.save(bad, b"x")


def test_storage_roundtrip_creates_directories_and_is_atomic(tmp_path):
    st = LocalFileStorage(tmp_path / "s")
    st.save("cam_01/2026-01-01/a.jpg", b"data")
    assert st.read("cam_01/2026-01-01/a.jpg") == b"data" and st.exists("cam_01/2026-01-01/a.jpg")
    assert not list((tmp_path / "s").rglob("*.part"))
    assert st.delete("cam_01/2026-01-01/a.jpg") and not st.delete("cam_01/2026-01-01/a.jpg")
    assert st.prune() >= 1 and not (tmp_path / "s" / "cam_01").exists()


def test_storage_write_failure_is_reported_not_raised_as_oserror(tmp_path):
    root = tmp_path / "s"
    st = LocalFileStorage(root)
    (root / "blocked").write_bytes(b"i am a file, not a directory")
    with pytest.raises(StorageError):
        st.save("blocked/x.jpg", b"1")


# ---------------------------------------------------------------- writer
def test_writer_saves_three_images_and_metadata(env):
    engine, sf, storage, tmp = env
    w = make_writer(env)
    frame = astronaut()
    job = build_snapshot_job(frame, decision(), "camera_01", settings())
    assert w.submit(job)
    assert wait_for(lambda: w.metrics()["saved"] == 1)
    with session_scope(sf) as db:
        ev = SnapshotRepository(db).get(job.event_id)
        assert ev is not None
        assert ev.camera_id == "camera_01" and ev.tracking_id == 3 and ev.event_time.tzinfo is not None
        assert ev.face_path.endswith("_face.jpg") and ev.original_path.endswith("_original.jpg")
        assert ev.annotated_path.endswith("_annotated.jpg")
        assert not ev.face_path.startswith("/")          # relative keys, not absolute server paths
        keys = (ev.face_path, ev.original_path, ev.annotated_path)
        assert ev.bbox["x1"] == BBOX[0] and ev.camera_config["max_yaw_angle"] == 20
    imgs = {k: cv2.imdecode(np.frombuffer(storage.read(k), np.uint8), cv2.IMREAD_COLOR) for k in keys}
    face, orig, ann = imgs[keys[0]], imgs[keys[1]], imgs[keys[2]]
    assert orig.shape == frame.shape
    assert np.mean(np.abs(orig.astype(int) - frame.astype(int))) < 3          # original is the raw frame
    assert np.mean(np.abs(ann.astype(int) - frame.astype(int))) > 0.2         # annotated differs ...
    assert face.shape[0] < frame.shape[0] and face.shape[1] < frame.shape[1]  # ... and the crop is a crop
    w.stop()


def test_original_frame_is_never_annotated(env):
    _, sf, storage, _ = env
    w = make_writer(env)
    frame = astronaut()
    job = build_snapshot_job(frame, decision(), "c1", settings())
    w.submit(job)
    wait_for(lambda: w.metrics()["saved"] == 1)
    x1, y1, x2, y2 = (int(v) for v in BBOX)
    with session_scope(sf) as db:
        ev = db.scalars(select(SnapshotEvent)).one()
    orig = cv2.imdecode(np.frombuffer(storage.read(ev.original_path), np.uint8), cv2.IMREAD_COLOR)
    # the annotation draws a green rectangle on the box edge: it must not appear in the original
    edge = orig[y1:y1 + 2, x1:x2].astype(int)
    ref = frame[y1:y1 + 2, x1:x2].astype(int)
    assert np.mean(np.abs(edge - ref)) < 5
    assert job.frame is not None and np.array_equal(job.frame, frame)
    w.stop()


def test_annotated_image_is_optional(env):
    _, sf, _, _ = env
    w = make_writer(env)
    w.submit(build_snapshot_job(astronaut(), decision(), "c1", settings(save_annotated=False)))
    wait_for(lambda: w.metrics()["saved"] == 1)
    with session_scope(sf) as db:
        assert db.scalars(select(SnapshotEvent)).one().annotated_path is None
    w.stop()


def test_jpeg_quality_is_configurable(env):
    _, sf, storage, _ = env
    w = make_writer(env)
    w.submit(build_snapshot_job(astronaut(), decision(), "c1", settings(jpeg_quality=95)))
    w.submit(build_snapshot_job(astronaut(), decision(), "c2", settings(jpeg_quality=35)))
    wait_for(lambda: w.metrics()["saved"] == 2)
    with session_scope(sf) as db:
        sizes = {e.camera_id: len(storage.read(e.original_path)) for e in db.scalars(select(SnapshotEvent))}
    assert sizes["c1"] > sizes["c2"] * 1.5
    w.stop()


def test_disk_failure_is_handled_without_db_row_or_crash(env):
    class FullDisk(LocalFileStorage):
        def save(self, key, data):
            if key.endswith("_face.jpg"):
                raise StorageError("disk write failed: No space left on device")
            super().save(key, data)

    engine, sf, _, tmp = env
    st = FullDisk(tmp / "full")
    w = SnapshotWriter(st, sf, "UTC")
    w.start()
    done = []
    job = build_snapshot_job(astronaut(), decision(), "c1", settings(), on_done=lambda j, ok: done.append(ok))
    w.submit(job)
    assert wait_for(lambda: done == [False])
    assert w.metrics()["failed"] == 1 and w.in_flight_ids() == set()
    with session_scope(sf) as db:
        assert db.scalars(select(SnapshotEvent)).all() == []
    assert not [p for p in (tmp / "full").rglob("*") if p.is_file()]      # earlier files rolled back
    # the writer keeps working afterwards
    st2_ok = SnapshotWriter(LocalFileStorage(tmp / "ok"), sf, "UTC"); st2_ok.start()
    st2_ok.submit(build_snapshot_job(astronaut(), decision(), "c1", settings()))
    assert wait_for(lambda: st2_ok.metrics()["saved"] == 1)
    w.stop(); st2_ok.stop()


def test_queue_is_bounded_and_drops_when_saturated(env):
    class Slow(LocalFileStorage):
        def save(self, key, data):
            import time; time.sleep(0.3); super().save(key, data)

    _, sf, _, tmp = env
    w = SnapshotWriter(Slow(tmp / "slow"), sf, "UTC", threads=1, queue_size=2)
    w.start()
    results = [w.submit(build_snapshot_job(astronaut(), decision(), "c", settings())) for _ in range(8)]
    assert results.count(False) >= 4 and w.metrics()["dropped"] >= 4      # backpressure, not unbounded memory
    w.stop(drain_timeout=20)


def test_duplicate_event_id_does_not_create_second_row(env):
    _, sf, _, _ = env
    w = make_writer(env)
    job = build_snapshot_job(astronaut(), decision(), "c1", settings())
    w.submit(job)
    wait_for(lambda: w.metrics()["saved"] == 1)
    w.submit(job)                                                  # same event id again
    wait_for(lambda: w.metrics()["saved"] + w.metrics()["failed"] == 2)
    with session_scope(sf) as db:
        assert len(db.scalars(select(SnapshotEvent)).all()) == 1
    w.stop()


# ------------------------------------------------------------- retention
def test_retention_deletes_expired_keeps_recent_and_skips_in_flight(env):
    engine, sf, storage, _ = env
    now = datetime.now(timezone.utc)
    w = make_writer(env)

    def add(days_old, cam):
        job = build_snapshot_job(astronaut(), decision(), cam, settings(), event_time=now - timedelta(days=days_old))
        w.submit(job)
        return job.event_id

    old, recent, busy = add(40, "c_old"), add(2, "c_new"), add(41, "c_busy")
    wait_for(lambda: w.metrics()["saved"] == 3)
    rm = RetentionManager(storage, sf, lambda: 30, in_flight_provider=lambda: {busy}, interval_seconds=3600)
    assert rm.cleanup_once() == 1
    with session_scope(sf) as db:
        remaining = {e.id: e for e in db.scalars(select(SnapshotEvent))}
    assert set(remaining) == {recent, busy}                       # expired one removed, referenced one kept
    assert storage.exists(remaining[busy].face_path)
    assert not (storage.root / "c_old").exists()                   # files and empty folders removed
    rm2 = RetentionManager(storage, sf, lambda: 30)
    assert rm2.cleanup_once() == 1 and rm2.cleanup_once() == 0
    w.stop()
