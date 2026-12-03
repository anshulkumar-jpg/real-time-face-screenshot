"""State-based decision engine combining facing classification, temporal validation and triggering."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Optional, Sequence

from app.decision_engine.camera_facing import FacingResult, classify_camera_facing
from app.decision_engine.snapshot_trigger import mark_snapshot_taken, should_trigger_snapshot
from app.decision_engine.temporal_validator import TemporalValidator, TrackDecisionState
from app.detection.types import Box, FaceDetection, PoseResult
from app.schemas.detection_settings import EffectiveSettings
from app.utils.image_utils import iou

# A new track that appears where a snapshot was just taken inherits that snapshot's cooldown.
# This is purely spatial/temporal (no appearance features, no identity): it stops duplicate captures
# when the tracker briefly loses a face and re-creates it under a new ID.
INHERIT_IOU = 0.3


@dataclass
class SnapshotDecision:
    track_id: int
    bbox: Box
    detection: FaceDetection
    pose: PoseResult
    facing: FacingResult
    look_duration: float
    ts: float


@dataclass
class TrackEvaluation:
    track_id: int
    bbox: Box
    detection: FaceDetection
    pose: PoseResult
    facing: FacingResult
    look_duration: float
    cooldown_active: bool


class DecisionEngine:
    def __init__(self) -> None:
        self._states: dict[int, TrackDecisionState] = {}
        self._validator = TemporalValidator()
        self._rollback: dict[int, tuple[bool, Optional[float]]] = {}
        self._recent: list[tuple[float, Box]] = []  # (ts, bbox) of recent snapshots

    @property
    def states(self) -> dict[int, TrackDecisionState]:
        return self._states

    def evaluate(self, items: Sequence[tuple[int, FaceDetection, PoseResult]], ts: float,
                 settings: EffectiveSettings) -> tuple[list[SnapshotDecision], list[TrackEvaluation]]:
        """Process one frame.

        ``items``: (track_id, detection, pose) for every track observed in this frame.
        Tracks known to the engine but absent from ``items`` are aged (grace period).
        """
        decisions: list[SnapshotDecision] = []
        evaluations: list[TrackEvaluation] = []
        seen: set[int] = set()
        for track_id, det, pose in items:
            seen.add(track_id)
            state = self._states.get(track_id)
            if state is None:
                state = TrackDecisionState(track_id=track_id, last_bbox=det.bbox)
                state.last_snapshot_ts = self._inherited_snapshot_ts(det.bbox, ts, settings)
                self._states[track_id] = state
            facing = classify_camera_facing(det, pose, settings)
            self._validator.update(state, facing, pose, det.bbox, ts, settings)
            evaluations.append(TrackEvaluation(
                track_id, det.bbox, det, pose, facing, state.look_duration,
                state.cooldown_active(ts, settings.snapshot_cooldown_seconds)))
            if should_trigger_snapshot(state, ts, settings):
                self._rollback[track_id] = mark_snapshot_taken(state, ts)
                self._recent.append((ts, det.bbox))
                decisions.append(SnapshotDecision(track_id, det.bbox, det, pose, facing, state.look_duration, ts))
        for track_id, state in self._states.items():
            if track_id not in seen:
                self._validator.tick_missing(state, ts, settings)
        return decisions, evaluations

    def _inherited_snapshot_ts(self, bbox: Box, ts: float, settings: EffectiveSettings) -> Optional[float]:
        horizon = settings.snapshot_cooldown_seconds
        self._recent = [(t, b) for (t, b) in self._recent if ts - t < horizon]
        best: Optional[float] = None
        for t, b in self._recent:
            if iou(bbox, b) >= INHERIT_IOU and (best is None or t > best):
                best = t
        return best

    def rollback_snapshot(self, track_id: int) -> None:
        """Undo a trigger whose snapshot could not be queued, so it is retried on the next frame."""
        state = self._states.get(track_id)
        prev = self._rollback.pop(track_id, None)
        if state is not None and prev is not None:
            taken_ts = state.last_snapshot_ts
            state.episode_snapshotted, state.last_snapshot_ts = prev
            self._recent = [(t, b) for (t, b) in self._recent if t != taken_ts]

    def drop_tracks(self, track_ids: Iterable[int]) -> None:
        for tid in track_ids:
            self._states.pop(tid, None)
            self._rollback.pop(tid, None)
