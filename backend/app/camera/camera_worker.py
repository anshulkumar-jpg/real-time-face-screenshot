"""One independent processing unit per camera.

Threads per camera (bounded: exactly two):

* **capture** – reads frames continuously (so the RTSP buffer never backs up),
  validates them, reconnects with exponential backoff on failure, publishes the
  latest frame for live view and enqueues frames at ``processing_fps`` into a
  small bounded queue (oldest frame is dropped on overflow = backpressure).
* **processing** – detection, tracking, decision engine; snapshot jobs are handed
  to the shared background :class:`SnapshotWriter` (non-blocking).

A failure in one worker never affects another; every loop catches exceptions.
"""
from __future__ import annotations

import queue
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

import numpy as np

from app.camera.base import FrameSource
from app.decision_engine.camera_facing import FacingState
from app.schemas.detection_settings import CameraSettings, EffectiveSettings
from app.snapshot.snapshot_capture import build_snapshot_job
from app.snapshot.snapshot_writer import SnapshotWriter
from app.utils.image_utils import draw_face_annotation, encode_jpeg, is_valid_frame, resize_max_width
from app.utils.logger import get_logger, sanitize_error
from app.workers.frame_processor import FrameProcessor, FrameResult

log = get_logger(__name__)

STATE_STOPPED, STATE_STARTING, STATE_RUNNING = "stopped", "starting", "running"
STATE_RECONNECTING, STATE_ERROR, STATE_STOPPING = "reconnecting", "error", "stopping"

_COLORS = {FacingState.FACING: (0, 200, 0), FacingState.NOT_FACING: (0, 140, 255),
           FacingState.UNCERTAIN: (160, 160, 160)}


@dataclass
class CameraSpec:
    id: str
    name: str
    source_type: str
    source: str = field(repr=False)  # may contain credentials: never logged / serialised
    snapshot_enabled: bool = True
    overrides: CameraSettings = field(default_factory=CameraSettings)


class InferenceGate:
    """Caps how many cameras run model inference at the same moment."""

    def __init__(self, n: int):
        self._sem = threading.BoundedSemaphore(n)

    def __enter__(self):
        self._sem.acquire()

    def __exit__(self, *exc):
        self._sem.release()


class _Rate:
    """Events-per-second over a sliding window."""

    def __init__(self, window: float = 3.0):
        self.window = window
        self._times: list[float] = []

    def tick(self, now: float) -> None:
        self._times.append(now)
        cut = now - self.window
        while self._times and self._times[0] < cut:
            self._times.pop(0)

    def rate(self, now: float) -> float:
        cut = now - self.window
        n = sum(1 for t in self._times if t >= cut)
        return n / self.window


class CameraWorker:
    MAX_BACKOFF = 30.0

    def __init__(self, spec: CameraSpec, *, settings_resolver: Callable[[CameraSettings], EffectiveSettings],
                 stream_factory: Callable[[CameraSpec], FrameSource],
                 processor_factory: Callable[[], FrameProcessor], writer: SnapshotWriter,
                 gate: InferenceGate, queue_size: int = 2, read_timeout: float = 10.0,
                 initial_backoff: float = 1.0, sleep: Callable[[float], None] = time.sleep):
        self.spec = spec
        self._resolve = settings_resolver
        self._stream_factory = stream_factory
        self._processor_factory = processor_factory
        self._writer = writer
        self._gate = gate
        self._read_timeout = read_timeout
        self._initial_backoff = initial_backoff
        self._sleep = sleep
        self._q: "queue.Queue[tuple[np.ndarray, float]]" = queue.Queue(maxsize=queue_size)
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()

        self.state = STATE_STOPPED
        self.last_error: Optional[str] = None
        self.started_at: Optional[float] = None
        self.last_frame_at: Optional[float] = None
        self.frames_read = 0
        self.frames_processed = 0
        self.frames_dropped = 0
        self.corrupted_frames = 0
        self.reconnect_count = 0
        self.processing_errors = 0
        self.snapshots_queued = 0
        self.snapshots_dropped = 0
        self.faces_in_frame = 0
        self.active_tracks = 0
        self.avg_inference_ms = 0.0
        self.source_resolution: Optional[tuple[int, int]] = None
        self._cap_rate, self._proc_rate = _Rate(), _Rate()

        self._latest_frame: Optional[np.ndarray] = None
        self._frame_seq = 0
        self._last_result: Optional[tuple[FrameResult, float]] = None
        self._jpeg_cache: dict[tuple, tuple[int, float, bytes]] = {}

    # ------------------------------------------------------------ lifecycle
    def start(self) -> None:
        if self._threads and any(t.is_alive() for t in self._threads):
            return
        self._stop.clear()
        self.state = STATE_STARTING
        self.last_error = None
        self.started_at = time.monotonic()
        self._threads = [
            threading.Thread(target=self._capture_loop, name=f"cap-{self.spec.id}", daemon=True),
            threading.Thread(target=self._process_loop, name=f"proc-{self.spec.id}", daemon=True),
        ]
        for t in self._threads:
            t.start()

    def stop(self, timeout: float = 5.0) -> None:
        if self.state == STATE_STOPPED and not self._threads:
            return
        self.state = STATE_STOPPING
        self._stop.set()
        deadline = time.monotonic() + timeout
        for t in self._threads:
            t.join(timeout=max(0.05, deadline - time.monotonic()))
        if any(t.is_alive() for t in self._threads):
            log.warning("camera %s: worker thread did not stop within %.0fs (blocked read?)", self.spec.id, timeout)
        self._threads = [t for t in self._threads if t.is_alive()]
        self.state = STATE_STOPPED
        self._latest_frame = None
        self._last_result = None

    @property
    def is_running(self) -> bool:
        return self.state in (STATE_STARTING, STATE_RUNNING, STATE_RECONNECTING)

    # --------------------------------------------------------- capture side
    def _backoff_wait(self, delay: float) -> None:
        end = time.monotonic() + delay + random.uniform(0, 0.25 * delay)
        while not self._stop.is_set() and time.monotonic() < end:
            self._sleep(0.05)

    def _capture_loop(self) -> None:
        delay = self._initial_backoff
        first = True
        while not self._stop.is_set():
            if not first:
                self.state = STATE_RECONNECTING
                self.reconnect_count += 1
            first = False
            stream: Optional[FrameSource] = None
            try:
                stream = self._stream_factory(self.spec)
                if not stream.open():
                    raise ConnectionError("could not open video source")
                self.source_resolution = (stream.width, stream.height) if stream.width else None
                delay = self._initial_backoff
                self._read_frames(stream)
            except Exception as exc:
                self.last_error = sanitize_error(f"{type(exc).__name__}: {exc}")
                if self.state != STATE_STOPPING:
                    self.state = STATE_RECONNECTING if self.reconnect_count else STATE_ERROR
            finally:
                if stream is not None:
                    stream.release()  # always free the capture device / socket
            if self._stop.is_set():
                break
            log.warning("camera %s: connection lost/unavailable (%s); retrying in %.0fs",
                        self.spec.id, self.last_error, delay)
            self._backoff_wait(delay)
            delay = min(self.MAX_BACKOFF, delay * 2)

    def _read_frames(self, stream: FrameSource) -> None:
        last_good = time.monotonic()
        next_enqueue = 0.0
        while not self._stop.is_set():
            ok, frame = stream.read()
            now = time.monotonic()
            if not ok or not is_valid_frame(frame):
                if ok:
                    self.corrupted_frames += 1
                if now - last_good > self._read_timeout:
                    raise ConnectionError(f"no valid frame for {self._read_timeout:.0f}s")
                self._sleep(0.02)
                continue
            last_good = now
            if self.state != STATE_RUNNING:
                self.state = STATE_RUNNING
                self.last_error = None
            self.frames_read += 1
            self.last_frame_at = now
            self._cap_rate.tick(now)
            self.source_resolution = (frame.shape[1], frame.shape[0])
            with self._lock:
                self._latest_frame = frame
                self._frame_seq += 1
            interval = 1.0 / max(0.1, self._resolve(self.spec.overrides).processing_fps)
            if now >= next_enqueue:  # configurable frame skipping
                next_enqueue = now + interval
                try:
                    self._q.put_nowait((frame, now))
                except queue.Full:
                    try:
                        self._q.get_nowait()  # backpressure: drop the oldest frame
                        self.frames_dropped += 1
                    except queue.Empty:
                        pass
                    try:
                        self._q.put_nowait((frame, now))
                    except queue.Full:
                        self.frames_dropped += 1

    # ------------------------------------------------------ processing side
    def _process_loop(self) -> None:
        processor: Optional[FrameProcessor] = None
        consecutive_errors = 0
        try:
            while not self._stop.is_set():
                if processor is None:
                    try:
                        processor = self._processor_factory()
                    except Exception as exc:
                        self.last_error = sanitize_error(f"model initialisation failed: {exc}")
                        self.state = STATE_ERROR
                        log.error("camera %s: %s", self.spec.id, self.last_error)
                        self._backoff_wait(10.0)  # e.g. models downloaded in the meantime
                        continue
                try:
                    frame, ts = self._q.get(timeout=0.5)
                except queue.Empty:
                    continue
                try:
                    settings = self._resolve(self.spec.overrides)
                    with self._gate:
                        result = processor.process(frame, ts, settings)
                    consecutive_errors = 0
                    self._publish(frame, ts, result, settings, processor)
                except Exception:
                    consecutive_errors += 1
                    self.processing_errors += 1
                    log.exception("camera %s: processing error", self.spec.id)
                    if consecutive_errors >= 5:  # rebuild the models if something is badly wrong
                        try:
                            processor.close()
                        except Exception:
                            pass
                        processor = None
                        consecutive_errors = 0
        finally:
            if processor is not None:
                try:
                    processor.close()
                except Exception:
                    pass

    def _publish(self, frame: np.ndarray, ts: float, result: FrameResult, settings: EffectiveSettings,
                 processor: FrameProcessor) -> None:
        self.frames_processed += 1
        self._proc_rate.tick(time.monotonic())
        self.faces_in_frame = result.faces_detected
        self.active_tracks = len(result.evaluations)
        a = 0.2
        self.avg_inference_ms = result.inference_ms if self.frames_processed == 1 else (
            (1 - a) * self.avg_inference_ms + a * result.inference_ms)
        with self._lock:
            self._last_result = (result, time.monotonic())
        if not self.spec.snapshot_enabled:
            return
        for decision in result.decisions:
            job = build_snapshot_job(frame, decision, self.spec.id, settings)
            if self._writer.submit(job):
                self.snapshots_queued += 1
            else:
                self.snapshots_dropped += 1
                processor.engine.rollback_snapshot(decision.track_id)  # retry on the next frame

    # ------------------------------------------------------------ live view
    def tracks_snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            last = self._last_result
        if last is None or time.monotonic() - last[1] > 2.0:
            return []
        out = []
        for ev in last[0].evaluations:
            out.append({
                "tracking_id": ev.track_id,
                "bbox": [round(v, 1) for v in ev.bbox],
                "face_confidence": round(ev.detection.confidence, 3),
                "yaw": round(ev.pose.yaw, 1), "pitch": round(ev.pose.pitch, 1), "roll": round(ev.pose.roll, 1),
                "pose_valid": ev.pose.valid,
                "state": ev.facing.state.value,
                "reasons": list(ev.facing.reasons),
                "look_duration": round(ev.look_duration, 2),
                "cooldown_active": ev.cooldown_active,
            })
        return out

    def calibration_sample(self) -> Optional[dict[str, float]]:
        """Pose of the largest valid face in the latest result (for the calibration endpoint)."""
        with self._lock:
            last = self._last_result
        if last is None or time.monotonic() - last[1] > 2.0:
            return None
        valid = [e for e in last[0].evaluations if e.pose.valid]
        if not valid:
            return None
        e = max(valid, key=lambda x: x.detection.area)
        return {"yaw": e.pose.yaw, "pitch": e.pose.pitch}

    def live_jpeg(self, annotate: bool = True, max_width: int = 960, quality: int = 70
                  ) -> Optional[tuple[int, bytes]]:
        """Return ``(sequence, jpeg)`` for the newest frame, or None if there is no frame yet."""
        with self._lock:
            frame, seq, last = self._latest_frame, self._frame_seq, self._last_result
        if frame is None:
            return None
        key = (annotate, max_width, quality)
        cached = self._jpeg_cache.get(key)
        if cached and cached[0] == seq:
            return seq, cached[2]
        # Downscale FIRST, then draw on the small image (scaling the boxes): avoids copying and
        # drawing on a full 1080p frame for every streamed frame.
        img = resize_max_width(frame, max_width)
        if annotate and last is not None and time.monotonic() - last[1] < 1.5:
            if img is frame:
                img = frame.copy()  # never draw on the shared latest frame
            k = img.shape[1] / frame.shape[1]
            for ev in last[0].evaluations:
                label = [f"ID {ev.track_id} {ev.facing.state.value.upper().replace('_', ' ')}"]
                if ev.pose.valid:
                    label.append(f"Y{ev.pose.yaw:+.0f} P{ev.pose.pitch:+.0f} R{ev.pose.roll:+.0f}")
                bbox = tuple(v * k for v in ev.bbox)
                draw_face_annotation(img, bbox, label, _COLORS[ev.facing.state])
        data = encode_jpeg(img, quality)
        self._jpeg_cache[key] = (seq, time.monotonic(), data)
        return seq, data

    # --------------------------------------------------------------- status
    def status(self) -> dict[str, Any]:
        now = time.monotonic()
        return {
            "state": self.state,
            "last_error": self.last_error,
            "uptime_seconds": round(now - self.started_at, 1) if self.started_at and self.is_running else 0.0,
            "capture_fps": round(self._cap_rate.rate(now), 1),
            "processing_fps": round(self._proc_rate.rate(now), 1),
            "avg_inference_ms": round(self.avg_inference_ms, 1),
            "frames_read": self.frames_read,
            "frames_processed": self.frames_processed,
            "frames_dropped": self.frames_dropped,
            "corrupted_frames": self.corrupted_frames,
            "reconnect_count": self.reconnect_count,
            "processing_errors": self.processing_errors,
            "snapshots_queued": self.snapshots_queued,
            "snapshots_dropped": self.snapshots_dropped,
            "faces_in_frame": self.faces_in_frame,
            "active_tracks": self.active_tracks,
            "seconds_since_last_frame": round(now - self.last_frame_at, 1) if self.last_frame_at else None,
            "resolution": list(self.source_resolution) if self.source_resolution else None,
            "live_available": self._latest_frame is not None,
        }
