"""Head-pose estimation (yaw / pitch / roll).

Primary method: MediaPipe **Face Landmarker** (478 landmarks + a 4x4 facial
transformation matrix) run on a padded crop of every detected face.  The
rotation part of the matrix gives the head orientation directly.  Chosen over
6DRepNet because the model is tiny (3.7 MB), runs in real time on CPU, needs
no PyTorch and also provides iris landmarks for the optional eye-gaze feature.

Fallback method: ``pose_from_landmarks`` solves PnP on six landmarks against a
generic 3-D face model (less accurate, used only if the matrix is missing).

Pose is flagged *uncertain* (``valid=False``) when the face is small, blurred,
partially outside the frame, or landmarks cannot be found -- never silently
reported as camera-facing.

Coordinate frame for all rotation maths: x = image-right, y = up, z = toward
the viewer/camera; a frontal face has the identity rotation.
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional, Sequence, Tuple

import cv2
import numpy as np

from app.detection.eye_gaze_estimator import estimate_gaze
from app.detection.types import FaceDetection, PoseResult
from app.schemas.detection_settings import EffectiveSettings
from app.utils.image_utils import blur_score, expand_box, visible_fraction
from app.utils.logger import get_logger
from app.utils.mp_cleanup import register as _register_closeable

log = get_logger(__name__)

LANDMARKER_FILE = "head_pose/face_landmarker.task"
# MediaPipe mesh indices: nose tip, chin, outer eye corners (image-left/right), mouth corners (image-left/right)
PNP_LANDMARKS = (1, 152, 33, 263, 61, 291)
# Generic face model, camera frame (x right, y down, z away from camera), millimetres, nose tip at origin.
_PNP_MODEL = np.array([
    (0.0, 0.0, 0.0),
    (0.0, 330.0, 65.0),
    (-225.0, -170.0, 135.0),
    (225.0, -170.0, 135.0),
    (-150.0, 150.0, 125.0),
    (150.0, 150.0, 125.0),
], dtype=np.float64)
_FLIP = np.diag([1.0, -1.0, -1.0])  # camera-cv frame <-> mediapipe frame


# ------------------------------------------------------------- rotation maths
def _rx(a: float) -> np.ndarray:
    c, s = np.cos(a), np.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], dtype=np.float64)


def _ry(a: float) -> np.ndarray:
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], dtype=np.float64)


def _rz(a: float) -> np.ndarray:
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], dtype=np.float64)


def rotation_from_euler(yaw: float, pitch: float, roll: float) -> np.ndarray:
    """Rotation for the given angles in degrees (inverse of :func:`euler_from_rotation`)."""
    y, p, r = np.radians([yaw, pitch, roll])
    return _ry(y) @ _rx(-p) @ _rz(r)


def euler_from_rotation(R: np.ndarray) -> Tuple[float, float, float]:
    """Return (yaw, pitch, roll) in degrees from a 3x3 rotation matrix."""
    fwd = R[:, 2]  # where the face's "front" points
    yaw = np.arctan2(fwd[0], fwd[2])
    pitch = np.arcsin(np.clip(fwd[1], -1.0, 1.0))
    r_yp = _ry(yaw) @ _rx(-pitch)
    r_roll = r_yp.T @ R
    roll = np.arctan2(r_roll[1, 0], r_roll[0, 0])
    return float(np.degrees(yaw)), float(np.degrees(pitch)), float(np.degrees(roll))


def pose_from_matrix(matrix4: np.ndarray) -> Optional[Tuple[float, float, float]]:
    """Angles from MediaPipe's facial transformation matrix (None if degenerate)."""
    m = np.asarray(matrix4, dtype=np.float64)
    if m.shape != (4, 4) or not np.all(np.isfinite(m)):
        return None
    R = m[:3, :3]
    scale = np.linalg.norm(R[:, 0])
    if scale < 1e-6:
        return None
    R = R / scale
    if np.linalg.det(R) < 0:
        return None
    return euler_from_rotation(R)


def pose_from_landmarks(points: np.ndarray, width: float, height: float
                        ) -> Optional[Tuple[float, float, float, float]]:
    """PnP fallback.

    ``points``: (6, 2) pixel coordinates ordered as ``PNP_LANDMARKS``.
    Returns (yaw, pitch, roll, reprojection_error_px) or None.
    """
    pts = np.asarray(points, dtype=np.float64).reshape(6, 2)
    focal = float(max(width, height))
    K = np.array([[focal, 0, width / 2.0], [0, focal, height / 2.0], [0, 0, 1]], dtype=np.float64)
    ok, rvec, tvec = cv2.solvePnP(_PNP_MODEL, pts, K, np.zeros(4), flags=cv2.SOLVEPNP_ITERATIVE)
    if not ok:
        return None
    proj, _ = cv2.projectPoints(_PNP_MODEL, rvec, tvec, K, np.zeros(4))
    err = float(np.mean(np.linalg.norm(proj.reshape(-1, 2) - pts, axis=1)))
    R_cv, _ = cv2.Rodrigues(rvec)
    yaw, pitch, roll = euler_from_rotation(_FLIP @ R_cv @ _FLIP)
    return yaw, pitch, roll, err


def project_model_for_test(yaw: float, pitch: float, roll: float, width: int, height: int,
                           distance: float = 900.0) -> np.ndarray:
    """Synthesise the six PnP landmark pixels for a known pose (used by tests/benchmarks)."""
    R_cv = _FLIP @ rotation_from_euler(yaw, pitch, roll) @ _FLIP
    rvec, _ = cv2.Rodrigues(R_cv)
    focal = float(max(width, height))
    K = np.array([[focal, 0, width / 2.0], [0, focal, height / 2.0], [0, 0, 1]], dtype=np.float64)
    pts, _ = cv2.projectPoints(_PNP_MODEL, rvec, np.array([0.0, 0.0, distance]), K, np.zeros(4))
    return pts.reshape(-1, 2)


# ---------------------------------------------------------------- reliability
def compute_reliability(face_min_side: float, blur: float, visible: float, *,
                        full_size_px: float = 80.0, sharp_var: float = 40.0) -> Tuple[float, list[str]]:
    """Combine size / sharpness / visibility into 0..1 (the weakest factor dominates)."""
    reasons: list[str] = []
    size_s = float(np.clip(face_min_side / full_size_px, 0.0, 1.0))
    blur_s = float(np.clip(blur / sharp_var, 0.0, 1.0))
    vis_s = float(np.clip((visible - 0.5) / 0.5, 0.0, 1.0))  # <50 % visible -> 0, 100 % -> 1
    if size_s < 0.6:
        reasons.append("face_small")
    if blur_s < 0.35:
        reasons.append("face_blurred")
    if vis_s < 0.6:
        reasons.append("face_partially_visible")
    return min(size_s, blur_s, vis_s), reasons


class HeadPoseEstimator:
    """Runs MediaPipe Face Landmarker on face crops. One instance per processing thread (not thread-safe)."""

    def __init__(self, models_dir: Path, crop_padding: float = 0.35):
        import mediapipe as mp
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision

        model_path = Path(models_dir) / LANDMARKER_FILE
        if not model_path.is_file():
            raise FileNotFoundError(
                f"Face Landmarker model not found at {model_path}. Run: python scripts/download_models.py")
        self._mp = mp
        opts = vision.FaceLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(model_path)),
            running_mode=vision.RunningMode.IMAGE,
            num_faces=1,
            min_face_detection_confidence=0.3,
            min_face_presence_confidence=0.3,
            output_facial_transformation_matrixes=True,
            output_face_blendshapes=False,
        )
        self._landmarker = vision.FaceLandmarker.create_from_options(opts)
        self.crop_padding = crop_padding
        _register_closeable(self)

    def close(self) -> None:
        lm, self._landmarker = getattr(self, '_landmarker', None), None
        if lm is not None:
            try:
                lm.close()
            except Exception:  # pragma: no cover
                pass

    def estimate(self, frame_bgr: np.ndarray, det: FaceDetection, settings: EffectiveSettings) -> PoseResult:
        h, w = frame_bgr.shape[:2]
        reasons: list[str] = []
        if min(det.width, det.height) < settings.min_face_size_px:
            return PoseResult.uncertain("face_too_small")  # not worth running the landmarker
        vis = visible_fraction(det.bbox, w, h)
        x1, y1, x2, y2 = expand_box(det.bbox, self.crop_padding, w, h)
        if x2 - x1 < 16 or y2 - y1 < 16:
            return PoseResult.uncertain("crop_too_small")
        crop = frame_bgr[y1:y2, x1:x2]
        face_crop = frame_bgr[
            max(0, int(det.bbox[1])):min(h, int(det.bbox[3])), max(0, int(det.bbox[0])):min(w, int(det.bbox[2]))]
        blur = blur_score(face_crop)

        rgb = np.ascontiguousarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))
        try:
            res = self._landmarker.detect(self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb))
        except Exception as exc:  # model errors must never kill the camera loop
            log.warning("face landmarker failed: %s", exc)
            return PoseResult.uncertain("landmarker_error")
        if not res.face_landmarks:
            return PoseResult.uncertain("no_landmarks")

        lm = res.face_landmarks[0]
        angles: Optional[Tuple[float, float, float]] = None
        source = "mediapipe_matrix"
        if res.facial_transformation_matrixes:
            angles = pose_from_matrix(np.array(res.facial_transformation_matrixes[0]))
        if angles is None:
            ch, cw = crop.shape[:2]
            pts = np.array([(lm[i].x * cw, lm[i].y * ch) for i in PNP_LANDMARKS])
            fb = pose_from_landmarks(pts, cw, ch)
            if fb is None:
                return PoseResult.uncertain("pose_solver_failed")
            angles, source = fb[:3], "pnp_fallback"

        reliability, reasons = compute_reliability(min(det.width, det.height), blur, vis)
        gaze = estimate_gaze(lm) if settings.eye_gaze_enabled else None
        valid = reliability >= settings.min_pose_reliability
        if not valid and not reasons:
            reasons = ["low_reliability"]
        return PoseResult(yaw=angles[0], pitch=angles[1], roll=angles[2], reliability=reliability,
                          valid=valid, reasons=[] if valid else reasons, source=source, gaze=gaze)
