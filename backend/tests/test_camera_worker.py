"""Camera state management: capture, reconnection, corrupted frames, backpressure, isolation."""
import time

import numpy as np
import pytest

from app.camera.camera_manager import CameraLimitError, CameraManager
from app.camera.camera_worker import (STATE_RECONNECTING, STATE_RUNNING, STATE_STOPPED, CameraSpec, CameraWorker,
                                      InferenceGate)
from app.config import RuntimeDefaults
from app.database.connection import create_all, make_engine, make_session_factory
from app.schemas.detection_settings import CameraSettings, resolve_settings
from app.snapshot.snapshot_writer import SnapshotWriter
from app.storage.file_storage import LocalFileStorage
from conftest import make_settings, wait_for
from helpers import FakeStream, blank, facing_obs, scripted_processor

DEFAULTS = RuntimeDefaults()


def resolver(o: CameraSettings):
    return resolve_settings(DEFAULTS, o)


@pytest.fixture
def writer(tmp_path):
    sf = make_session_factory(_engine(tmp_path))
    w = SnapshotWriter(LocalFileStorage(tmp_path / "s"), sf, "UTC")
    w.start()
    yield w
    w.stop()


def _engine(tmp_path):
    e = make_engine(f"sqlite:///{tmp_path / 'w.db'}")
    create_all(e)
    return e


def make_worker(writer, streams, processor=None, **kw):
    it = iter(streams)
    spec = CameraSpec("cam_t", "t", "rtsp", "rtsp://u:p@h/x", True, CameraSettings(processing_fps=50))
    w = CameraWorker(spec, settings_resolver=resolver, stream_factory=lambda s: next(it),
                     processor_factory=processor or (lambda: scripted_processor(lambda i: [])), writer=writer,
                     gate=InferenceGate(2), initial_backoff=0.05, **kw)
    return w


def test_worker_runs_and_reports_status(writer):
    s = FakeStream([blank()] * 2000)
    w = make_worker(writer, [s])
    w.start()
    assert wait_for(lambda: w.state == STATE_RUNNING and w.frames_processed > 3)
    st = w.status()
    assert st["capture_fps"] > 0 and st["frames_read"] > 3 and st["resolution"] == [640, 480]
    assert st["live_available"] and w.live_jpeg()[1][:2] == b"\xff\xd8"
    w.stop()
    assert w.state == STATE_STOPPED and s.released                     # capture resources released
    assert not any(t.is_alive() for t in w._threads)


def test_reconnects_after_open_failure_and_after_stream_loss(writer):
    streams = [FakeStream([], open_ok=False),                     # camera unreachable at first
               FakeStream([blank()] * 30),                         # then connects, delivers frames, drops
               FakeStream([blank()] * 5000)]                       # reconnect succeeds
    w = make_worker(writer, streams, read_timeout=0.3)
    w.start()
    assert wait_for(lambda: w.reconnect_count >= 2 and w.state == STATE_RUNNING and w.frames_read > 60, timeout=15)
    assert streams[0].released and streams[1].released                 # every failed connection was released
    w.stop()
    assert streams[2].released


def test_corrupted_frames_are_skipped_and_counted(writer):
    bad = [np.zeros((3, 3, 3), np.uint8), np.zeros((480, 640), np.uint8), np.zeros((480, 640, 3), np.float32)]
    frames = [blank(), *bad, blank(), *bad, blank()] * 5
    w = make_worker(writer, [FakeStream(frames, loop=True)])
    w.start()
    assert wait_for(lambda: w.corrupted_frames >= 6 and w.frames_processed > 2)
    assert w.state == STATE_RUNNING and w.processing_errors == 0
    w.stop()


def test_processing_errors_do_not_kill_the_worker(writer):
    def boom(i):
        if i % 2 == 0:
            raise RuntimeError("model exploded")
        return []
    w = make_worker(writer, [FakeStream([blank()] * 5000)], processor=lambda: scripted_processor(boom))
    w.start()
    assert wait_for(lambda: w.processing_errors >= 2 and w.frames_processed >= 2)
    w.stop()


def test_backpressure_drops_old_frames_and_queue_stays_bounded(writer):
    class Slow:
        def __call__(self):
            def script(i):
                time.sleep(0.15)
                return []
            return scripted_processor(script)
    w = make_worker(writer, [FakeStream([blank()] * 5000, delay=0.002)], processor=Slow(), queue_size=2)
    w.start()
    assert wait_for(lambda: w.frames_dropped > 10)
    assert w._q.qsize() <= 2 and w.frames_processed < w.frames_read / 3
    w.stop()


def test_failure_in_one_camera_does_not_stop_the_others(tmp_path):
    settings = make_settings(tmp_path, max_cameras=5)
    sf = make_session_factory(_engine(tmp_path))
    wr = SnapshotWriter(LocalFileStorage(tmp_path / "s"), sf, "UTC"); wr.start()
    streams = {"bad": FakeStream([], open_ok=False), "good": FakeStream([blank()] * 5000)}

    mgr = CameraManager(settings, resolver, wr, stream_factory=lambda spec: streams[spec.id],
                        processor_factory=lambda: scripted_processor(lambda i: []))
    mgr.start(CameraSpec("bad", "b", "rtsp", "rtsp://h/x"))
    mgr.start(CameraSpec("good", "g", "rtsp", "rtsp://h/y"))
    assert wait_for(lambda: mgr.get("good").frames_processed > 3)
    assert mgr.get("bad").frames_processed == 0 and mgr.get("bad").last_error
    assert mgr.status("good")["state"] == STATE_RUNNING
    mgr.stop("bad")
    assert mgr.get("good").is_running
    mgr.stop_all(); wr.stop()


def test_manager_enforces_max_cameras_and_reports_stopped_state(tmp_path):
    settings = make_settings(tmp_path, max_cameras=2)
    sf = make_session_factory(_engine(tmp_path))
    wr = SnapshotWriter(LocalFileStorage(tmp_path / "s"), sf, "UTC"); wr.start()
    mgr = CameraManager(settings, resolver, wr, stream_factory=lambda s: FakeStream([blank()] * 5000),
                        processor_factory=lambda: scripted_processor(lambda i: []))
    assert mgr.status("nope")["state"] == "stopped"
    mgr.start(CameraSpec("a", "a", "rtsp", "rtsp://h/1"))
    mgr.start(CameraSpec("b", "b", "rtsp", "rtsp://h/2"))
    with pytest.raises(CameraLimitError):
        mgr.start(CameraSpec("c", "c", "rtsp", "rtsp://h/3"))
    mgr.stop("a")
    mgr.start(CameraSpec("c", "c", "rtsp", "rtsp://h/3"))              # a slot freed up
    assert mgr.running_count() == 2
    mgr.stop_all(); wr.stop()


def test_snapshot_flow_through_worker_and_cooldown(tmp_path):
    """Person faces the camera -> exactly one snapshot, saved + stored; cooldown blocks a second look."""
    from sqlalchemy import select
    from app.database.connection import session_scope
    from app.database.models import SnapshotEvent
    sf = make_session_factory(_engine(tmp_path))
    wr = SnapshotWriter(LocalFileStorage(tmp_path / "s"), sf, "UTC"); wr.start()
    t0 = time.monotonic()

    def script(i):                      # looks at the camera for 2 s, away 0.6 s, back again
        el = time.monotonic() - t0
        yaw = 0 if (el < 2.0 or el > 2.6) else 50
        return [facing_obs(yaw=yaw)]

    spec = CameraSpec("cam_f", "f", "rtsp", "rtsp://h/x", True,
                      CameraSettings(processing_fps=30, snapshot_cooldown_seconds=60, min_look_duration_seconds=0.5))
    w = CameraWorker(spec, settings_resolver=resolver, stream_factory=lambda s: FakeStream([blank()] * 100000, delay=0.01),
                     processor_factory=lambda: scripted_processor(script), writer=wr, gate=InferenceGate(1))
    w.start()
    assert wait_for(lambda: wr.metrics()["saved"] >= 1, timeout=10)
    time.sleep(3.5)                                                    # long enough for the second look
    w.stop()
    assert wr.metrics()["saved"] == 1                                    # cooldown prevented a duplicate
    with session_scope(sf) as db:
        ev = db.scalars(select(SnapshotEvent)).one()
        assert ev.camera_id == "cam_f" and ev.look_duration_seconds >= 0.5
    wr.stop()


def test_looking_away_produces_no_snapshot(tmp_path):
    sf = make_session_factory(_engine(tmp_path))
    wr = SnapshotWriter(LocalFileStorage(tmp_path / "s"), sf, "UTC"); wr.start()
    spec = CameraSpec("cam_a", "a", "rtsp", "rtsp://h/x", True, CameraSettings(processing_fps=30))
    w = CameraWorker(spec, settings_resolver=resolver, stream_factory=lambda s: FakeStream([blank()] * 100000, delay=0.01),
                     processor_factory=lambda: scripted_processor(lambda i: [facing_obs(yaw=55)]), writer=wr,
                     gate=InferenceGate(1))
    w.start()
    assert wait_for(lambda: w.frames_processed > 40)
    w.stop()
    assert wr.metrics() == {"saved": 0, "failed": 0, "dropped": 0, "queued": 0, "in_flight": 0}
    assert w.snapshots_queued == 0
    wr.stop()


def test_snapshot_disabled_camera_never_queues(tmp_path):
    sf = make_session_factory(_engine(tmp_path))
    wr = SnapshotWriter(LocalFileStorage(tmp_path / "s"), sf, "UTC"); wr.start()
    spec = CameraSpec("cam_n", "n", "rtsp", "rtsp://h/x", False, CameraSettings(processing_fps=30, min_look_duration_seconds=0.2))
    w = CameraWorker(spec, settings_resolver=resolver, stream_factory=lambda s: FakeStream([blank()] * 100000, delay=0.01),
                     processor_factory=lambda: scripted_processor(lambda i: [facing_obs()]), writer=wr, gate=InferenceGate(1))
    w.start()
    assert wait_for(lambda: w.frames_processed > 40)
    w.stop()
    assert w.snapshots_queued == 0 and wr.metrics()["saved"] == 0
    wr.stop()
