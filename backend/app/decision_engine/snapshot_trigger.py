"""Snapshot trigger conditions (duration, once-per-episode, cooldown)."""
from __future__ import annotations

from app.decision_engine.camera_facing import FacingState
from app.decision_engine.temporal_validator import TrackDecisionState
from app.schemas.detection_settings import EffectiveSettings


def should_trigger_snapshot(state: TrackDecisionState, ts: float, settings: EffectiveSettings) -> bool:
    """True when this track should be photographed *now*.

    All of: currently camera-facing; continuous look duration >= configured minimum;
    no snapshot yet in this look episode (never one per frame); cooldown elapsed.
    If the cooldown is still running when the duration is reached, the snapshot is
    taken as soon as it expires provided the person is still looking.
    """
    if state.facing_state is not FacingState.FACING:
        return False
    if state.look_duration < settings.min_look_duration_seconds:
        return False
    if state.episode_snapshotted:
        return False
    if state.cooldown_active(ts, settings.snapshot_cooldown_seconds):
        return False
    return True


def mark_snapshot_taken(state: TrackDecisionState, ts: float) -> tuple[bool, float | None]:
    """Record a trigger. Returns the previous (episode flag, last snapshot ts) for rollback."""
    prev = (state.episode_snapshotted, state.last_snapshot_ts)
    state.episode_snapshotted = True
    state.last_snapshot_ts = ts
    return prev
