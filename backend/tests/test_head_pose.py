import cv2
import numpy as np
import pytest

from app.detection.head_pose_estimator import (HeadPoseEstimator, compute_reliability, euler_from_rotation,
                                               pose_from_landmarks, pose_from_matrix, project_model_for_test,
                                               rotation_from_euler)
from app.detection.detection_pipeline import DetectionPipeline
from app.detection.face_detector import create_face_detector
from app.detection.eye_gaze_estimator import estimate_gaze
from app.detection.types import FaceDetection
from conftest import MODELS, needs_models
from helpers import astronaut, settings

ANGLES = [(0, 0, 0), (25, 0, 0), (-30, 10, 0), (0, 20, 0), (0, -25, 5), (15, -10, 10), (-40, 15, -12), (50, 0, 0)]


@pytest.mark.parametrize("yaw,pitch,roll", ANGLES)
def test_euler_round_trip(yaw, pitch, roll):
    out = euler_from_rotation(rotation_from_euler(yaw, pitch, roll))
    assert out == pytest.approx((yaw, pitch, roll), abs=1e-6)


def test_matrix_pose_ignores_scale_and_translation():
    R = rotation_from_euler(18, -7, 3)
    m = np.eye(4)
    m[:3, :3] = R * 11.5          # MediaPipe matrices include scale
    m[:3, 3] = (1, 2, -40)
    assert pose_from_matrix(m) == pytest.approx((18, -7, 3), abs=1e-6)


def test_matrix_pose_rejects_degenerate_input():
    assert pose_from_matrix(np.zeros((4, 4))) is None
    bad = np.eye(4)
    bad[0, 0] = np.nan
    assert pose_from_matrix(bad) is None
    refl = np.diag([1.0, 1.0, -1.0, 1.0])  # reflection, not a rotation
    assert pose_from_matrix(refl) is None


@pytest.mark.parametrize("yaw,pitch,roll", [(0, 0, 0), (20, 0, 0), (-25, 8, 0), (0, 15, 5), (10, -12, -8)])
def test_pnp_recovers_known_pose_from_synthetic_landmarks(yaw, pitch, roll):
    pts = project_model_for_test(yaw, pitch, roll, 640, 480)
    y, p, r, err = pose_from_landmarks(pts, 640, 480)
    assert (y, p, r) == pytest.approx((yaw, pitch, roll), abs=2.5)
    assert err < 1.0


def test_sign_convention_positive_yaw_moves_nose_toward_image_right():
    """Documented convention: yaw > 0 = face turned toward image-right."""
    frontal = project_model_for_test(0, 0, 0, 640, 480)
    turned = project_model_for_test(25, 0, 0, 640, 480)
    eye_mid = lambda p: (p[2][0] + p[3][0]) / 2
    assert turned[0][0] - eye_mid(turned) > frontal[0][0] - eye_mid(frontal)
    up = project_model_for_test(0, 20, 0, 640, 480)
    assert up[0][1] - (up[2][1] + up[3][1]) / 2 < frontal[0][1] - (frontal[2][1] + frontal[3][1]) / 2  # nose rises


def test_reliability_flags_small_blurred_and_partial_faces():
    ok, reasons = compute_reliability(120, 200, 1.0)
    assert ok == 1.0 and reasons == []
    small, r_small = compute_reliability(30, 200, 1.0)
    assert small < 0.5 and "face_small" in r_small
    blurry, r_blur = compute_reliability(120, 3, 1.0)
    assert blurry < 0.2 and "face_blurred" in r_blur
    partial, r_part = compute_reliability(120, 200, 0.55)
    assert partial < 0.2 and "face_partially_visible" in r_part


def test_gaze_needs_iris_landmarks():
    class P:
        def __init__(s, x, y): s.x, s.y = x, y
    assert estimate_gaze([P(0, 0)] * 468) is None  # no iris landmarks
    lm = [P(0.5, 0.5)] * 478
    assert estimate_gaze(lm) is None               # degenerate eye geometry


def test_gaze_centered_and_looking_right():
    class P:
        def __init__(s, x, y): s.x, s.y = x, y
    lm = [P(0, 0) for _ in range(478)]
    # image-left eye: corners 33 (left) / 133 (right), lids 159/145, iris 468
    for idx, (x, y) in {33: (0.30, 0.40), 133: (0.40, 0.40), 159: (0.35, 0.38), 145: (0.35, 0.42)}.items():
        lm[idx] = P(x, y)
    for idx, (x, y) in {362: (0.60, 0.40), 263: (0.70, 0.40), 386: (0.65, 0.38), 374: (0.65, 0.42)}.items():
        lm[idx] = P(x, y)
    lm[468], lm[473] = P(0.35, 0.40), P(0.65, 0.40)
    g = estimate_gaze(lm)
    assert abs(g.horizontal) < 1e-6 and abs(g.vertical) < 1e-6
    lm[468], lm[473] = P(0.385, 0.40), P(0.685, 0.40)      # iris moved toward image-right
    assert estimate_gaze(lm).horizontal > 0.3


@needs_models
def test_real_frontal_face_has_small_angles_and_is_valid():
    img = astronaut()
    det = create_face_detector("yunet", MODELS)
    pipe = DetectionPipeline(det, HeadPoseEstimator(MODELS))
    obs = pipe.run(img, settings())
    assert len(obs) == 1
    p = obs[0].pose
    assert p.valid and p.source == "mediapipe_matrix"
    assert abs(p.yaw) < 10 and abs(p.pitch) < 20 and abs(p.roll) < 10
    pipe.close()


@needs_models
def test_tiny_face_is_uncertain_not_camera_facing():
    """A face shrunk below the minimum size must be reported uncertain, never silently 'valid'."""
    img = cv2.resize(astronaut(), (150, 150))
    est = HeadPoseEstimator(MODELS)
    d = FaceDetection((40, 30, 75, 75), 0.95)  # ~35 px face
    res = est.estimate(img, d, settings(min_face_size_px=48))
    assert res.valid is False and res.reasons == ["face_too_small"]
    est.close()


@needs_models
def test_blurred_face_is_uncertain():
    img = cv2.GaussianBlur(astronaut(), (0, 0), 4)
    est = HeadPoseEstimator(MODELS)
    d = FaceDetection((200, 90, 305, 235), 0.95)
    res = est.estimate(img, d, settings())
    assert res.valid is False and "face_blurred" in res.reasons
    est.close()


@needs_models
def test_pipeline_skips_pose_for_faces_below_minimum_size():
    img = astronaut()
    pipe = DetectionPipeline(create_face_detector("yunet", MODELS), HeadPoseEstimator(MODELS))
    obs = pipe.run(img, settings(min_face_size_px=400))
    assert len(obs) == 1 and not obs[0].pose.valid and "face_too_small" in obs[0].pose.reasons
    pipe.close()
