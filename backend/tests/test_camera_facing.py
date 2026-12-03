import pytest

from app.decision_engine.camera_facing import FacingState, classify_camera_facing
from app.detection.types import GazeResult, PoseResult
from helpers import det, pose, settings


def cls(d=None, p=None, **kw):
    return classify_camera_facing(d or det(), p if p is not None else pose(), settings(**kw))


def test_frontal_face_is_facing():
    r = cls(p=pose(0, 0))
    assert r.state is FacingState.FACING and r.reasons == ()


@pytest.mark.parametrize("yaw,pitch,expected", [
    (19.9, 0, FacingState.FACING), (-19.9, 0, FacingState.FACING), (20.1, 0, FacingState.NOT_FACING),
    (-25, 0, FacingState.NOT_FACING), (0, 19, FacingState.FACING), (0, 21, FacingState.NOT_FACING),
    (0, -30, FacingState.NOT_FACING), (15, 15, FacingState.FACING), (21, 21, FacingState.NOT_FACING)])
def test_default_thresholds(yaw, pitch, expected):
    assert cls(p=pose(yaw, pitch)).state is expected


def test_reasons_name_the_exceeded_axis():
    assert cls(p=pose(30, 0)).reasons == ("yaw_exceeded",)
    assert cls(p=pose(0, 30)).reasons == ("pitch_exceeded",)
    assert set(cls(p=pose(30, 30)).reasons) == {"yaw_exceeded", "pitch_exceeded"}


def test_thresholds_are_configurable_per_camera():
    strict, loose = dict(max_yaw_angle=10), dict(max_yaw_angle=35)
    assert cls(p=pose(15, 0), **strict).state is FacingState.NOT_FACING
    assert cls(p=pose(15, 0), **loose).state is FacingState.FACING


def test_calibration_offsets_define_the_facing_direction():
    """A ceiling camera sees a person who looks straight at it with ~-25 deg pitch."""
    p = pose(2, -25)
    assert cls(p=p).state is FacingState.NOT_FACING                      # uncalibrated: looks 'down'
    r = cls(p=p, pitch_offset=-25)
    assert r.state is FacingState.FACING and r.pitch_deviation == pytest.approx(0.0)
    # ... and looking at the floor is still rejected after calibration
    assert cls(p=pose(2, -55), pitch_offset=-25).state is FacingState.NOT_FACING


def test_low_detection_confidence_is_uncertain():
    r = cls(d=det(conf=0.5))
    assert r.state is FacingState.UNCERTAIN and "low_face_confidence" in r.reasons


def test_small_face_is_uncertain():
    r = cls(d=det(bbox=(0, 0, 30, 30)))
    assert r.state is FacingState.UNCERTAIN and r.reasons == ("face_too_small",)


@pytest.mark.parametrize("p", [None, PoseResult.uncertain("no_landmarks"), pose(valid=False),
                               pose(reliability=0.1)])
def test_unreliable_pose_is_uncertain_never_facing(p):
    r = classify_camera_facing(det(), p, settings(min_pose_reliability=0.35))
    assert r.state is FacingState.UNCERTAIN


def test_gaze_rule_only_applies_when_enabled():
    away = pose(0, 0, gaze=GazeResult(0.4, 0.0))
    assert cls(p=away).state is FacingState.FACING                        # disabled -> head pose only
    assert cls(p=away, eye_gaze_enabled=True).state is FacingState.NOT_FACING
    assert cls(p=pose(0, 0, gaze=GazeResult(0.05, 0.05)), eye_gaze_enabled=True).state is FacingState.FACING


def test_gaze_enabled_but_missing_is_uncertain():
    assert cls(p=pose(0, 0, gaze=None), eye_gaze_enabled=True).state is FacingState.UNCERTAIN
