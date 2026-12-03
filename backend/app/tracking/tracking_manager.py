"""Glue between detections and the tracker; one instance per camera stream."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from app.detection.types import FaceDetection, FaceObservation
from app.tracking.face_tracker import FaceTracker, Track


@dataclass
class TrackedObservation:
    track: Track
    observation: FaceObservation


class TrackingManager:
    def __init__(self, tracker: FaceTracker | None = None):
        self.tracker = tracker or FaceTracker()

    def update(self, observations: Sequence[FaceObservation], ts: float, face_conf_threshold: float,
               max_lost_seconds: float | None = None
               ) -> tuple[list[TrackedObservation], list[int]]:
        """Return ``(tracked observations for this frame, ids of tracks that ended)``."""
        self.tracker.high_threshold = face_conf_threshold
        self.tracker.low_threshold = min(0.3, face_conf_threshold)
        if max_lost_seconds is not None:
            self.tracker.max_lost_seconds = max_lost_seconds
        dets: list[FaceDetection] = [o.detection for o in observations]
        tracks, removed = self.tracker.update(dets, ts)
        tracked = [TrackedObservation(t, observations[t.matched_det_index])
                   for t in tracks if t.matched_det_index is not None]
        return tracked, [t.id for t in removed]
