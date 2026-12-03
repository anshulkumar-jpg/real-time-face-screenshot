"""Test doubles and builders shared by the test-suite."""
from __future__ import annotations

import time
from pathlib import Path
from typing import Callable, Optional, Sequence

import cv2
import numpy as np

from app.camera.base import FrameSource
from app.decision_engine.engine import DecisionEngine
from app.detection.detection_pipeline import DetectionPipeline
from app.detection.types import FaceDetection, FaceObservation, GazeResult, PoseResult
from app.schemas.detection_settings import EffectiveSettings
from app.tracking.tracking_manager import TrackingManager
from app.workers.frame_processor import FrameProcessor

DATA = Path(__file__).parent / "data"
BBOX = (200.0, 150.0, 330.0, 300.0)


def settings(**kw) -> EffectiveSettings:
    return EffectiveSettings(**kw)


def pose(yaw=0.0, pitch=0.0, roll=0.0, reliability=1.0, valid=True, gaze: Optional[GazeResult] = None) -> PoseResult:
    return PoseResult(yaw=yaw, pitch=pitch, roll=roll, reliability=reliability, valid=valid, source="test", gaze=gaze)


def det(conf=0.95, bbox=BBOX) -> FaceDetection:
    return FaceDetection(bbox=bbox, confidence=conf)


def astronaut() -> np.ndarray:
    return cv2.imread(str(DATA / "astronaut.jpg"))


def blank(w=640, h=480, value=40) -> np.ndarray:
    return np.full((h, w, 3), value, dtype=np.uint8)


class FakeStream(FrameSource):
    """Scripted source. ``frames``: list of frames (or None for a read failure)."""

    def __init__(self, frames: Sequence[Optional[np.ndarray]], *, open_ok=True, loop=False, delay=0.005,
                 fail_after=False):
        self._frames = list(frames)
        self._i = 0
        self._open_ok = open_ok
        self._loop = loop
        self._delay = delay
        self._fail_after = fail_after  # after the frames run out keep failing instead of blocking
        self.opened = False
        self.released = False
        self.width, self.height, self.fps = 640, 480, 25.0

    def open(self) -> bool:
        self.opened = self._open_ok
        return self._open_ok

    def read(self):
        time.sleep(self._delay)
        if self._i >= len(self._frames):
            if self._loop and self._frames:
                self._i = 0
            else:
                return False, None
        f = self._frames[self._i]
        self._i += 1
        if f is None:
            return False, None
        return True, f

    def release(self) -> None:
        self.released = True


class ScriptedPipeline(DetectionPipeline):
    """Detection pipeline replacement: returns the observations produced by ``script(frame_index)``."""

    def __init__(self, script: Callable[[int], Sequence[FaceObservation]]):
        self.script = script
        self.calls = 0
        self.closed = False

    def run(self, frame, settings):
        i = self.calls
        self.calls += 1
        return list(self.script(i))

    def close(self) -> None:
        self.closed = True


def facing_obs(conf=0.95, bbox=BBOX, **pose_kw) -> FaceObservation:
    return FaceObservation(det(conf, bbox), pose(**pose_kw))


def scripted_processor(script) -> FrameProcessor:
    return FrameProcessor(ScriptedPipeline(script), TrackingManager(), DecisionEngine())


def write_video(path: Path, segments: Sequence[tuple[str, float]], fps: int = 10) -> Path:
    """Create a test video: segments of ('face'|'blank', seconds); 'face' repeats the astronaut photo."""
    face, empty = astronaut(), blank(512, 512)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (512, 512))
    assert writer.isOpened(), "cannot create test video (mp4v codec missing?)"
    for kind, seconds in segments:
        for _ in range(int(round(seconds * fps))):
            writer.write(face if kind == "face" else empty)
    writer.release()
    return path
