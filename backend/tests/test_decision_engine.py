"""Look-duration, once-per-episode, cooldown and grace logic of the decision engine."""
import pytest

from app.decision_engine.camera_facing import FacingState
from app.decision_engine.engine import DecisionEngine
from helpers import BBOX, det, pose, settings

S = settings(min_look_duration_seconds=0.75, snapshot_cooldown_seconds=10, look_grace_seconds=0.4)
FACE = (1, det(), pose(0, 0))
AWAY = (1, det(), pose(45, 0))
BLURRY = (1, det(), pose(valid=False, reliability=0.0))


def run(engine, frames, s=S, fps=10, t0=0.0):
    """Feed one item (or None = track unseen) per frame; return the timestamps that triggered snapshots."""
    hits = []
    for i, item in enumerate(frames):
        ts = t0 + i / fps
        decisions, _ = engine.evaluate([] if item is None else [item], ts, s)
        hits += [round(ts, 3) for _ in decisions]
    return hits


def test_snapshot_only_after_minimum_look_duration():
    e = DecisionEngine()
    hits = run(e, [FACE] * 20)
    assert hits == [0.8]                       # first frame at t=0, duration reaches 0.75 -> 0.8 at 10 fps
    # (0.7 -> duration 0.7 < 0.75: no trigger; 0.8 -> 0.8 >= 0.75: trigger)


def test_not_triggered_if_look_is_shorter_than_minimum():
    e = DecisionEngine()
    assert run(e, [FACE] * 7 + [AWAY] * 5) == []   # 0.6 s of looking


def test_never_one_snapshot_per_frame_while_continuously_looking():
    e = DecisionEngine()
    assert len(run(e, [FACE] * 300)) == 1           # 30 s continuous look -> exactly one


def test_duration_state_is_tracked():
    e = DecisionEngine()
    run(e, [FACE] * 6)
    st = e.states[1]
    assert st.facing_state is FacingState.FACING
    assert st.first_facing_ts == 0.0 and st.look_duration == pytest.approx(0.5)
    assert st.last_bbox == BBOX and st.pose_state is not None


def test_looking_away_resets_the_timer_immediately():
    e = DecisionEngine()
    run(e, [FACE] * 6)
    run(e, [AWAY], t0=0.6)
    st = e.states[1]
    assert st.look_duration == 0.0 and st.first_facing_ts is None
    # then 0.7 s of looking is not enough, because the timer restarted
    assert run(e, [FACE] * 8, t0=0.7) == []


def test_look_away_and_back_after_cooldown_triggers_again():
    e = DecisionEngine()
    frames = [FACE] * 10 + [AWAY] * 5 + [FACE] * 10          # second look starts at 1.5 s: cooldown active
    assert run(e, frames) == [0.8]
    # long after the cooldown, a new look produces a second snapshot
    later = run(e, [AWAY] * 3 + [FACE] * 10, t0=20.0)
    assert len(later) == 1


def test_cooldown_blocks_second_look_inside_window_but_fires_when_it_expires():
    e = DecisionEngine()
    s = settings(min_look_duration_seconds=0.5, snapshot_cooldown_seconds=3, look_grace_seconds=0.2)
    # look 0-1 s (snapshot at 0.5), away 1-1.5 s, look again 1.5-6 s while still inside the cooldown
    frames = [FACE] * 10 + [AWAY] * 5 + [FACE] * 45
    hits = run(e, frames, s)
    assert hits == [0.5, 3.5]              # second one only once cooldown (3.5 s = 0.5 + 3) has elapsed


def test_cooldown_state_is_reported():
    e = DecisionEngine()
    _, evals = e.evaluate([FACE], 0.0, S)
    assert evals[0].cooldown_active is False
    run(e, [FACE] * 12, t0=0.0)
    _, evals = e.evaluate([FACE], 1.3, S)
    assert evals[0].cooldown_active is True


def test_uncertain_frames_within_grace_do_not_reset_timer():
    e = DecisionEngine()
    frames = [FACE] * 5 + [BLURRY] * 2 + [FACE] * 6      # 0.2 s of blur < 0.4 s grace
    assert run(e, frames) == [0.8]


def test_uncertain_frames_beyond_grace_reset_timer():
    e = DecisionEngine()
    frames = [FACE] * 5 + [BLURRY] * 6 + [FACE] * 6      # 0.6 s of blur > 0.4 s grace
    assert run(e, frames) == []


def test_uncertain_never_adds_look_time():
    e = DecisionEngine()
    assert run(e, [FACE] * 2 + [BLURRY] * 3 + [FACE] * 1) == []   # total only 0.3 s of real facing


def test_track_missing_for_a_while_resets_episode():
    e = DecisionEngine()
    run(e, [FACE] * 5)
    run(e, [None] * 6, t0=0.5)           # unseen for 0.6 s > grace
    assert e.states[1].first_facing_ts is None


def test_uncertain_or_low_confidence_faces_never_trigger():
    e = DecisionEngine()
    low = (1, det(conf=0.4), pose())
    small = (1, det(bbox=(0, 0, 20, 20)), pose())
    assert run(e, [low] * 30) == [] and run(DecisionEngine(), [small] * 30) == []


def test_rollback_allows_retry_when_snapshot_could_not_be_queued():
    e = DecisionEngine()
    d1, _ = e.evaluate([FACE], 0.0, S)
    for i in range(1, 9):
        d1, _ = e.evaluate([FACE], i / 10, S)
    assert len(d1) == 1
    e.rollback_snapshot(1)
    d2, _ = e.evaluate([FACE], 0.9, S)
    assert len(d2) == 1                  # retried on the next frame


def test_new_track_at_same_place_inherits_cooldown():
    """If the tracker loses a face and creates a new ID, the cooldown still applies."""
    e = DecisionEngine()
    assert len(run(e, [FACE] * 12)) == 1
    e.drop_tracks([1])
    newface = (2, det(), pose())
    hits = run(e, [newface] * 15, t0=2.0)
    assert hits == []
    far = (3, det(bbox=(450, 100, 580, 250)), pose())          # a different person elsewhere is not blocked
    assert len(run(e, [far] * 12, t0=2.0)) == 1


def test_multiple_people_are_independent():
    e = DecisionEngine()
    a = (1, det(bbox=(10, 10, 140, 160)), pose())
    b = (2, det(bbox=(400, 10, 530, 160)), pose(60, 0))
    hits = []
    for i in range(12):
        d, _ = e.evaluate([a, b], i / 10, S)
        hits += [x.track_id for x in d]
    assert hits == [1]
