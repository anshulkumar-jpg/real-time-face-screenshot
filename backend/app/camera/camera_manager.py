"""Owns all live camera workers (bounded by ``MAX_CAMERAS``)."""
from __future__ import annotations

import threading
from typing import Callable, Optional

from app.camera.base import FrameSource
from app.camera.camera_worker import STATE_STOPPED, CameraSpec, CameraWorker, InferenceGate
from app.camera.rtsp_stream import RtspStream
from app.camera.webcam_stream import WebcamStream
from app.config import Settings
from app.schemas.detection_settings import CameraSettings, EffectiveSettings
from app.snapshot.snapshot_writer import SnapshotWriter
from app.utils.logger import get_logger
from app.workers.frame_processor import FrameProcessor

log = get_logger(__name__)


class CameraLimitError(Exception):
    pass


def make_stream(spec: CameraSpec, rtsp_backend: str = "ffmpeg") -> FrameSource:
    if spec.source_type == "rtsp":
        return RtspStream(spec.source, rtsp_backend)
    if spec.source_type == "webcam":
        return WebcamStream(spec.source)
    raise ValueError(f"unsupported source type {spec.source_type!r}")


class CameraManager:
    def __init__(self, settings: Settings, resolver: Callable[[CameraSettings], EffectiveSettings],
                 writer: SnapshotWriter, *,
                 stream_factory: Optional[Callable[[CameraSpec], FrameSource]] = None,
                 processor_factory: Optional[Callable[[], FrameProcessor]] = None):
        self.settings = settings
        self._resolver = resolver
        self._writer = writer
        self._stream_factory = stream_factory or (lambda spec: make_stream(spec, settings.rtsp_backend))
        self._processor_factory = processor_factory or (lambda: FrameProcessor.from_settings(settings))
        self._gate = InferenceGate(settings.inference_concurrency)
        self._workers: dict[str, CameraWorker] = {}
        self._lock = threading.RLock()

    def start(self, spec: CameraSpec) -> CameraWorker:
        with self._lock:
            worker = self._workers.get(spec.id)
            if worker is not None and worker.is_running:
                return worker
            running = sum(1 for w in self._workers.values() if w.is_running)
            if running >= self.settings.max_cameras:
                raise CameraLimitError(f"MAX_CAMERAS={self.settings.max_cameras} cameras are already running")
            worker = CameraWorker(
                spec, settings_resolver=self._resolver, stream_factory=self._stream_factory,
                processor_factory=self._processor_factory, writer=self._writer, gate=self._gate,
                queue_size=self.settings.frame_queue_size)
            self._workers[spec.id] = worker
            worker.start()
            log.info("camera %s started", spec.id)
            return worker

    def stop(self, camera_id: str) -> None:
        with self._lock:
            worker = self._workers.get(camera_id)
        if worker is not None:
            worker.stop()
            log.info("camera %s stopped", camera_id)

    def remove(self, camera_id: str) -> None:
        self.stop(camera_id)
        with self._lock:
            self._workers.pop(camera_id, None)

    def update_spec(self, spec: CameraSpec, *, restart: bool = False) -> None:
        """Apply changed settings to a running worker (hot) or restart it if the source changed."""
        with self._lock:
            worker = self._workers.get(spec.id)
        if worker is None or not worker.is_running:
            return
        if restart:
            worker.stop()
            self.start(spec)
        else:
            worker.spec = spec

    def get(self, camera_id: str) -> Optional[CameraWorker]:
        with self._lock:
            return self._workers.get(camera_id)

    def is_running(self, camera_id: str) -> bool:
        w = self.get(camera_id)
        return bool(w and w.is_running)

    def status(self, camera_id: str) -> dict:
        w = self.get(camera_id)
        if w is None:
            return {"state": STATE_STOPPED, "live_available": False}
        return w.status()

    def running_count(self) -> int:
        with self._lock:
            return sum(1 for w in self._workers.values() if w.is_running)

    def all_status(self) -> dict[str, dict]:
        with self._lock:
            return {cid: w.status() for cid, w in self._workers.items()}

    def stop_all(self) -> None:
        with self._lock:
            workers = list(self._workers.values())
        for w in workers:
            try:
                w.stop()
            except Exception:
                log.exception("error stopping camera %s", w.spec.id)
