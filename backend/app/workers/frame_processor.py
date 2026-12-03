"""Frame -> detections -> tracks -> decisions. Shared by live camera workers and video jobs."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from app.config import Settings
from app.decision_engine.engine import DecisionEngine, SnapshotDecision, TrackEvaluation
from app.detection.detection_pipeline import DetectionPipeline
from app.detection.face_detector import create_face_detector
from app.detection.head_pose_estimator import HeadPoseEstimator
from app.schemas.detection_settings import EffectiveSettings
from app.tracking.tracking_manager import TrackingManager


@dataclass
class FrameResult:
    evaluations: list[TrackEvaluation] = field(default_factory=list)
    decisions: list[SnapshotDecision] = field(default_factory=list)
    faces_detected: int = 0
    inference_ms: float = 0.0


class FrameProcessor:
    """Owns the (non thread-safe) models, tracker and decision engine of one stream."""

    def __init__(self, pipeline: DetectionPipeline, tracking: Optional[TrackingManager] = None,
                 engine: Optional[DecisionEngine] = None):
        self.pipeline = pipeline
        self.tracking = tracking or TrackingManager()
        self.engine = engine or DecisionEngine()

    @classmethod
    def from_settings(cls, settings: Settings) -> "FrameProcessor":
        detector = create_face_detector(settings.face_detector_backend, settings.models_dir, settings.gpu_device)
        pose = HeadPoseEstimator(settings.models_dir)
        return cls(DetectionPipeline(detector, pose))

    def process(self, frame: np.ndarray, ts: float, settings: EffectiveSettings) -> FrameResult:
        t0 = time.perf_counter()
        observations = self.pipeline.run(frame, settings)
        # A track may be missing for a short while (blur, occlusion) before it is dropped.
        tracked, removed_ids = self.tracking.update(
            observations, ts, settings.face_confidence_threshold,
            max_lost_seconds=max(1.0, settings.look_grace_seconds * 3))
        self.engine.drop_tracks(removed_ids)
        items = [(t.track.id, t.observation.detection, t.observation.pose) for t in tracked]
        decisions, evaluations = self.engine.evaluate(items, ts, settings)
        return FrameResult(evaluations, decisions, len(observations), (time.perf_counter() - t0) * 1000.0)

    def close(self) -> None:
        self.pipeline.close()
