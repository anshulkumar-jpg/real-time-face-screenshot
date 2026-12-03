"""Per-track temporal state: how long has this face *continuously* faced the camera?"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from app.decision_engine.camera_facing import FacingResult, FacingState
from app.detection.types import Box, PoseResult
from app.schemas.detection_settings import EffectiveSettings


@dataclass
class TrackDecisionState:
    track_id: int
    last_bbox: Box
    pose_state: Optional[PoseResult] = None             # current head-pose state
    facing_state: FacingState = FacingState.UNCERTAIN   # camera-facing state
    first_facing_ts: Optional[float] = None             # start of the current look episode
    last_facing_ts: Optional[float] = None
    look_duration: float = 0.0                          # continuous camera-facing duration (s)
    last_snapshot_ts: Optional[float] = None
    episode_snapshotted: bool = False                   # one snapshot per look episode
    last_update_ts: float = 0.0

    def cooldown_active(self, ts: float, cooldown: float) -> bool:
        return self.last_snapshot_ts is not None and (ts - self.last_snapshot_ts) < cooldown

    def reset_episode(self) -> None:
        self.first_facing_ts = None
        self.last_facing_ts = None
        self.look_duration = 0.0
        self.episode_snapshotted = False


class TemporalValidator:
    """Updates a :class:`TrackDecisionState` from a per-frame :class:`FacingResult`.

    * ``FACING`` starts or continues a look episode.
    * ``NOT_FACING`` ends it immediately (timer reset).
    * ``UNCERTAIN`` (or a missed detection) is tolerated for ``look_grace_seconds``
      so a single blurry frame does not reset the timer, then ends the episode.
      Uncertain frames never *add* to the look duration.
    """

    def update(self, state: TrackDecisionState, facing: FacingResult, pose: Optional[PoseResult],
               bbox: Box, ts: float, settings: EffectiveSettings) -> None:
        state.pose_state = pose
        state.facing_state = facing.state
        state.last_bbox = bbox
        state.last_update_ts = ts
        if facing.state is FacingState.FACING:
            if state.first_facing_ts is None:
                state.first_facing_ts = ts
            state.last_facing_ts = ts
            state.look_duration = ts - state.first_facing_ts
        elif facing.state is FacingState.NOT_FACING:
            state.reset_episode()
        else:
            self.tick_missing(state, ts, settings)

    def tick_missing(self, state: TrackDecisionState, ts: float, settings: EffectiveSettings) -> None:
        """Called when there is no usable observation (uncertain frame or track temporarily unseen)."""
        if state.last_facing_ts is not None and (ts - state.last_facing_ts) > settings.look_grace_seconds:
            state.reset_episode()
