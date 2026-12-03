"""Background cleanup of expired snapshots."""
from __future__ import annotations

import threading
from datetime import timedelta
from typing import Callable

from sqlalchemy.orm import Session, sessionmaker

from app.database.connection import session_scope
from app.database.repositories import SnapshotRepository
from app.storage.file_storage import StorageBackend, StorageError
from app.utils.logger import get_logger
from app.utils.time_utils import utcnow

log = get_logger(__name__)


class RetentionManager:
    def __init__(self, storage: StorageBackend, session_factory: sessionmaker[Session],
                 retention_days_provider: Callable[[], int],
                 in_flight_provider: Callable[[], set[str]] = lambda: set(),
                 interval_seconds: int = 3600):
        self.storage = storage
        self.session_factory = session_factory
        self.retention_days_provider = retention_days_provider
        self.in_flight_provider = in_flight_provider
        self.interval = interval_seconds
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="retention", daemon=True)

    def start(self) -> None:
        if not self._thread.is_alive():
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=5)

    def _run(self) -> None:
        # First pass shortly after startup, then at the configured interval.
        wait = 30.0
        while not self._stop.wait(wait):
            try:
                self.cleanup_once()
            except Exception:
                log.exception("retention cleanup failed")
            wait = float(self.interval)

    def cleanup_once(self, batch: int = 500) -> int:
        """Delete expired snapshots (files + rows). Skips ones still referenced by an active job."""
        cutoff = utcnow() - timedelta(days=self.retention_days_provider())
        removed = 0
        while True:
            skip = self.in_flight_provider()
            with session_scope(self.session_factory) as db:
                repo = SnapshotRepository(db)
                rows = [r for r in repo.expired(cutoff, batch) if r.id not in skip]
                if not rows:
                    break
                removed_this = 0
                for ev in rows:
                    ok = True
                    for key in (ev.face_path, ev.original_path, ev.annotated_path):
                        if not key:
                            continue
                        try:
                            self.storage.delete(key)
                        except StorageError as exc:
                            ok = False
                            log.warning("could not delete %s: %s", key, exc)
                    if ok:  # keep the row if a file could not be deleted so it is retried next run
                        repo.delete(ev)
                        removed_this += 1
                removed += removed_this
                if len(rows) < batch or removed_this == 0:
                    break
        if removed:
            self.storage.prune()
            log.info("retention: removed %d expired snapshots", removed)
        return removed
