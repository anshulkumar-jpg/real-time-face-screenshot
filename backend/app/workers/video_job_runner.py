"""Processing of uploaded video files through a bounded thread pool."""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Optional

from sqlalchemy.orm import Session, sessionmaker

from app.camera.video_file import VideoFileStream
from app.config import Settings
from app.database.connection import session_scope
from app.database.repositories import CameraRepository, VideoJobRepository
from app.schemas.detection_settings import CameraSettings, EffectiveSettings
from app.snapshot.snapshot_capture import SnapshotJob, build_snapshot_job
from app.snapshot.snapshot_writer import SnapshotWriter
from app.utils.image_utils import is_valid_frame
from app.utils.logger import get_logger, sanitize_error
from app.utils.time_utils import utcnow
from app.workers.frame_processor import FrameProcessor

log = get_logger(__name__)


class VideoJobRunner:
    def __init__(self, settings: Settings, session_factory: sessionmaker[Session],
                 resolver: Callable[[CameraSettings], EffectiveSettings], writer: SnapshotWriter,
                 processor_factory: Optional[Callable[[], FrameProcessor]] = None):
        self._settings = settings
        self._sf = session_factory
        self._resolve = resolver
        self._writer = writer
        self._processor_factory = processor_factory or (lambda: FrameProcessor.from_settings(settings))
        self._pool = ThreadPoolExecutor(max_workers=settings.max_video_jobs, thread_name_prefix="video-job")
        self._stops: dict[str, threading.Event] = {}
        self._lock = threading.Lock()

    # --------------------------------------------------------------- control
    def submit(self, job_id: str) -> None:
        with self._lock:
            self._stops[job_id] = threading.Event()
        self._pool.submit(self._run_safe, job_id)

    def stop_job(self, job_id: str) -> bool:
        with self._lock:
            ev = self._stops.get(job_id)
        if ev is None:
            return False
        ev.set()
        return True

    def shutdown(self) -> None:
        with self._lock:
            for ev in self._stops.values():
                ev.set()
        self._pool.shutdown(wait=True, cancel_futures=True)

    def recover_interrupted(self) -> int:
        """Mark jobs left queued/running by a previous process as failed."""
        with session_scope(self._sf) as db:
            repo = VideoJobRepository(db)
            jobs = list(repo.active())
            for j in jobs:
                j.status, j.error, j.finished_at = "failed", "interrupted by server restart", utcnow()
            return len(jobs)

    # ------------------------------------------------------------- execution
    def _update(self, job_id: str, **fields) -> None:
        with session_scope(self._sf) as db:
            job = VideoJobRepository(db).get(job_id)
            if job is not None:
                for k, v in fields.items():
                    setattr(job, k, v)

    def _run_safe(self, job_id: str) -> None:
        stop = self._stops.get(job_id) or threading.Event()
        path: Optional[Path] = None
        try:
            with session_scope(self._sf) as db:
                job = VideoJobRepository(db).get(job_id)
                if job is None:
                    return
                camera_id = job.camera_id
                path = Path(job.stored_path) if job.stored_path else None
                overrides = CameraSettings()
                if job.settings_camera_id:
                    cam = CameraRepository(db).get(job.settings_camera_id)
                    if cam is not None:
                        overrides = CameraSettings(**(cam.settings or {}))
            if stop.is_set():
                self._update(job_id, status="stopped", finished_at=utcnow())
                return
            if path is None or not path.is_file():
                raise FileNotFoundError("uploaded video is no longer available")
            self._update(job_id, status="running", started_at=utcnow())
            status = self._process(job_id, camera_id, path, overrides, stop)
            self._update(job_id, status=status, finished_at=utcnow())
        except Exception as exc:
            log.exception("video job %s failed", job_id)
            self._update(job_id, status="failed", error=sanitize_error(str(exc))[:500], finished_at=utcnow())
        finally:
            with self._lock:
                self._stops.pop(job_id, None)
            if path is not None:
                try:
                    path.unlink(missing_ok=True)  # uploads are deleted after processing
                except OSError:
                    pass
                self._update(job_id, stored_path=None)

    def _process(self, job_id: str, camera_id: str, path: Path, overrides: CameraSettings,
                 stop: threading.Event) -> str:
        stream = VideoFileStream(path)
        if not stream.open():
            raise ValueError("the uploaded file could not be decoded as video")
        processor = self._processor_factory()
        pending = 0
        saved = 0
        plock = threading.Lock()
        cond = threading.Condition(plock)

        def on_done(_job: SnapshotJob, ok: bool) -> None:
            nonlocal pending, saved
            with cond:
                pending -= 1
                saved += 1 if ok else 0
                cond.notify_all()

        try:
            fps = stream.fps
            settings = self._resolve(overrides)
            stride = max(1, round(fps / settings.processing_fps))
            self._update(job_id, total_frames=stream.frame_count)
            idx = 0
            processed = 0
            last_progress = time.monotonic()
            while not stop.is_set():
                if idx % stride != 0:
                    if not stream.skip():
                        break
                    idx += 1
                    continue
                ok, frame = stream.read()
                if not ok:
                    break
                if not is_valid_frame(frame):
                    idx += 1
                    continue
                ts = idx / fps  # video time drives look-duration/cooldown, so results do not depend on speed
                result = processor.process(frame, ts, settings)
                processed += 1
                for d in result.decisions:
                    job = build_snapshot_job(frame, d, camera_id, settings, video_time=ts, on_done=on_done)
                    with cond:
                        pending += 1
                    if not self._writer.submit(job, timeout=10.0):  # offline job: wait rather than drop
                        with cond:
                            pending -= 1
                        processor.engine.rollback_snapshot(d.track_id)
                idx += 1
                now = time.monotonic()
                if now - last_progress >= 1.0:
                    last_progress = now
                    self._update(job_id, processed_frames=idx, snapshots_count=saved)
            with cond:  # let queued snapshots finish so the final count is exact
                cond.wait_for(lambda: pending <= 0, timeout=60)
            self._update(job_id, processed_frames=idx, snapshots_count=saved)
            return "stopped" if stop.is_set() else "completed"
        finally:
            stream.release()
            processor.close()
