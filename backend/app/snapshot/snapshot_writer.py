"""Background snapshot persistence.

The video-processing thread only enqueues a job (a non-blocking operation on a
bounded queue).  A small pool of writer threads encodes the JPEGs, stores them
through the :class:`~app.storage.file_storage.StorageBackend` and finally inserts
the metadata row.  Files are removed again if the DB insert fails, so storage and
database stay consistent.
"""
from __future__ import annotations

import queue
import threading
import time
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.database.connection import session_scope
from app.database.models import SnapshotEvent
from app.database.repositories import SnapshotRepository
from app.snapshot.image_processor import make_annotated, make_face_crop, to_jpeg
from app.snapshot.snapshot_capture import SnapshotJob, snapshot_key
from app.storage.file_storage import StorageBackend, StorageError
from app.utils.logger import get_logger
from app.utils.time_utils import to_local

log = get_logger(__name__)
_STOP = object()


class SnapshotWriter:
    def __init__(self, storage: StorageBackend, session_factory: sessionmaker[Session], tz_name: str = "UTC",
                 threads: int = 2, queue_size: int = 64):
        self.storage = storage
        self.session_factory = session_factory
        self.tz_name = tz_name
        self._q: "queue.Queue[object]" = queue.Queue(maxsize=queue_size)
        self._threads = [threading.Thread(target=self._run, name=f"snapshot-writer-{i}", daemon=True)
                         for i in range(threads)]
        self._lock = threading.Lock()
        self._in_flight: set[str] = set()
        self._accepting = False
        self.saved = 0
        self.failed = 0
        self.dropped = 0

    # lifecycle ---------------------------------------------------------------
    def start(self) -> None:
        self._accepting = True
        for t in self._threads:
            if not t.is_alive():
                t.start()

    def stop(self, drain_timeout: float = 10.0) -> None:
        """Stop accepting jobs, let queued ones finish (bounded), then join the threads."""
        self._accepting = False
        deadline = time.monotonic() + drain_timeout
        while time.monotonic() < deadline and (not self._q.empty() or self._in_flight):
            time.sleep(0.05)
        for _ in self._threads:
            try:
                self._q.put_nowait(_STOP)
            except queue.Full:
                break
        for t in self._threads:
            t.join(timeout=max(0.1, deadline - time.monotonic()))

    # producer API ------------------------------------------------------------
    def submit(self, job: SnapshotJob, timeout: float = 0.0) -> bool:
        """Queue a job. Returns False (job dropped) if the writer is saturated or stopped."""
        if not self._accepting:
            return False
        with self._lock:
            self._in_flight.add(job.event_id)
        try:
            if timeout > 0:
                self._q.put(job, timeout=timeout)
            else:
                self._q.put_nowait(job)
            return True
        except queue.Full:
            with self._lock:
                self._in_flight.discard(job.event_id)
                self.dropped += 1
            log.warning("snapshot queue full: dropping snapshot for %s track %s", job.camera_id, job.tracking_id)
            return False

    def in_flight_ids(self) -> set[str]:
        with self._lock:
            return set(self._in_flight)

    def metrics(self) -> dict[str, int]:
        return {"saved": self.saved, "failed": self.failed, "dropped": self.dropped,
                "queued": self._q.qsize(), "in_flight": len(self.in_flight_ids())}

    # consumer ----------------------------------------------------------------
    def _run(self) -> None:
        while True:
            item = self._q.get()
            if item is _STOP:
                return
            job: SnapshotJob = item  # type: ignore[assignment]
            ok = False
            try:
                ok = self._process(job)
            except Exception:  # never let a worker thread die
                log.exception("unexpected snapshot failure for %s", job.camera_id)
            finally:
                with self._lock:
                    self._in_flight.discard(job.event_id)
                    if ok:
                        self.saved += 1
                    else:
                        self.failed += 1
                if job.on_done:
                    try:
                        job.on_done(job, ok)
                    except Exception:  # pragma: no cover
                        log.exception("snapshot callback failed")

    def _save_with_retry(self, key: str, data: bytes, attempts: int = 2) -> None:
        for i in range(attempts):
            try:
                self.storage.save(key, data)
                return
            except StorageError:
                if i == attempts - 1:
                    raise
                time.sleep(0.2)

    def _process(self, job: SnapshotJob) -> bool:
        tz = self.tz_name
        keys = {k: snapshot_key(job.camera_id, job.event_time, job.event_id, k, tz)
                for k in ("face", "original", "annotated")}
        saved_keys: list[str] = []
        try:
            q = job.jpeg_quality
            face_bytes = to_jpeg(make_face_crop(job.frame, job.bbox, job.face_padding), q)
            orig_bytes = to_jpeg(job.frame, q)  # the unmodified original frame
            self._save_with_retry(keys["original"], orig_bytes); saved_keys.append(keys["original"])
            self._save_with_retry(keys["face"], face_bytes); saved_keys.append(keys["face"])
            annotated_key: Optional[str] = None
            if job.save_annotated:
                ann = make_annotated(job.frame, job.bbox, track_id=job.tracking_id, facing_label=job.facing_label,
                                     yaw=job.yaw, pitch=job.pitch, roll=job.roll,
                                     local_time=to_local(job.event_time, tz))
                self._save_with_retry(keys["annotated"], to_jpeg(ann, q)); saved_keys.append(keys["annotated"])
                annotated_key = keys["annotated"]

            event = SnapshotEvent(
                id=job.event_id, camera_id=job.camera_id, tracking_id=job.tracking_id,
                event_type=job.event_type, event_time=job.event_time,
                face_confidence=job.face_confidence, yaw=job.yaw, pitch=job.pitch, roll=job.roll,
                look_duration_seconds=job.look_duration,
                face_path=keys["face"], original_path=keys["original"], annotated_path=annotated_key,
                bbox={"x1": job.bbox[0], "y1": job.bbox[1], "x2": job.bbox[2], "y2": job.bbox[3]},
                camera_config=job.camera_config, details=job.details,
            )
            try:
                with session_scope(self.session_factory) as db:
                    SnapshotRepository(db).add(event)
            except IntegrityError:
                log.warning("duplicate snapshot event %s ignored", job.event_id)
            return True
        except StorageError as exc:
            log.error("snapshot for %s not saved (%s)", job.camera_id, exc)
        except Exception:
            log.exception("snapshot for %s not saved", job.camera_id)
        # failure path: leave no orphan files behind
        for key in saved_keys:
            try:
                self.storage.delete(key)
            except StorageError:
                pass
        return False
