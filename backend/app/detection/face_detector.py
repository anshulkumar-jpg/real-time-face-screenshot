"""Face detection.

Two interchangeable backends are provided:

``yunet`` (default)
    OpenCV's YuNet ONNX model via ``cv2.FaceDetectorYN``.  Chosen as the default
    because it is small (~230 KB), fast on CPU, handles small and non-frontal
    faces well, has no extra runtime dependency beyond OpenCV and can run on
    CUDA when OpenCV is built with it.
``mediapipe``
    MediaPipe BlazeFace short-range (best for faces that fill a large part of
    the frame; weaker on small faces typical of wide CCTV views).

Both return *all* detections above a low score floor; callers apply the
configurable confidence / size thresholds (see :func:`filter_detections`).
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Sequence

import cv2
import numpy as np

from app.detection.types import FaceDetection
from app.schemas.detection_settings import EffectiveSettings
from app.utils.logger import get_logger
from app.utils.mp_cleanup import register as _register_closeable

log = get_logger(__name__)

DETECTOR_SCORE_FLOOR = 0.30  # low-confidence detections are still useful for tracking continuity
YUNET_FILE = "face_detection/face_detection_yunet_2023mar.onnx"
BLAZE_FILE = "face_detection/blaze_face_short_range.tflite"


class FaceDetector(ABC):
    device: str = "cpu"

    @abstractmethod
    def detect(self, frame_bgr: np.ndarray) -> list[FaceDetection]:
        """Return face detections (boxes in frame pixels) with confidences."""

    def close(self) -> None:  # pragma: no cover - nothing to release by default
        pass


def _select_dnn_target(gpu_device: str) -> tuple[int, int, str]:
    if gpu_device.lower().startswith("cuda"):
        try:
            if cv2.cuda.getCudaEnabledDeviceCount() > 0:
                return cv2.dnn.DNN_BACKEND_CUDA, cv2.dnn.DNN_TARGET_CUDA, "cuda"
        except Exception:
            pass
        log.warning("GPU_DEVICE=%s requested but this OpenCV build has no CUDA support; using CPU", gpu_device)
    return cv2.dnn.DNN_BACKEND_OPENCV, cv2.dnn.DNN_TARGET_CPU, "cpu"


class YuNetFaceDetector(FaceDetector):
    def __init__(self, model_path: Path, gpu_device: str = "cpu", max_side: int = 960):
        if not Path(model_path).is_file():
            raise FileNotFoundError(
                f"YuNet model not found at {model_path}. Run: python scripts/download_models.py")
        backend, target, self.device = _select_dnn_target(gpu_device)
        self._det = cv2.FaceDetectorYN.create(
            str(model_path), "", (320, 320), DETECTOR_SCORE_FLOOR, 0.3, 500, backend, target)
        self.max_side = max_side

    def detect(self, frame_bgr: np.ndarray) -> list[FaceDetection]:
        h, w = frame_bgr.shape[:2]
        scale = 1.0
        img = frame_bgr
        if max(h, w) > self.max_side:
            scale = self.max_side / max(h, w)
            img = cv2.resize(frame_bgr, (int(round(w * scale)), int(round(h * scale))), interpolation=cv2.INTER_AREA)
        ih, iw = img.shape[:2]
        self._det.setInputSize((iw, ih))
        _, faces = self._det.detect(img)
        out: list[FaceDetection] = []
        if faces is None:
            return out
        for f in faces:
            x, y, bw, bh = (float(v) / scale for v in f[:4])
            out.append(FaceDetection(bbox=(x, y, x + bw, y + bh), confidence=float(f[-1])))
        return out


class MediaPipeFaceDetector(FaceDetector):
    def __init__(self, model_path: Path):
        import mediapipe as mp
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision

        if not Path(model_path).is_file():
            raise FileNotFoundError(
                f"BlazeFace model not found at {model_path}. Run: python scripts/download_models.py")
        self._mp = mp
        opts = vision.FaceDetectorOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(model_path)),
            min_detection_confidence=DETECTOR_SCORE_FLOOR,
            running_mode=vision.RunningMode.IMAGE,
        )
        self._det = vision.FaceDetector.create_from_options(opts)
        _register_closeable(self)

    def detect(self, frame_bgr: np.ndarray) -> list[FaceDetection]:
        rgb = np.ascontiguousarray(cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB))
        res = self._det.detect(self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb))
        out: list[FaceDetection] = []
        for d in res.detections:
            bb = d.bounding_box
            score = float(d.categories[0].score) if d.categories else 0.0
            out.append(FaceDetection(
                bbox=(float(bb.origin_x), float(bb.origin_y),
                      float(bb.origin_x + bb.width), float(bb.origin_y + bb.height)),
                confidence=score))
        return out

    def close(self) -> None:
        det, self._det = getattr(self, '_det', None), None
        if det is not None:
            try:
                det.close()
            except Exception:  # pragma: no cover
                pass


def create_face_detector(backend: str, models_dir: Path, gpu_device: str = "cpu") -> FaceDetector:
    if backend == "mediapipe":
        return MediaPipeFaceDetector(Path(models_dir) / BLAZE_FILE)
    return YuNetFaceDetector(Path(models_dir) / YUNET_FILE, gpu_device)


def filter_detections(dets: Sequence[FaceDetection], frame_shape: tuple[int, ...],
                      settings: EffectiveSettings, *, apply_thresholds: bool = True) -> list[FaceDetection]:
    """Validate raw detector output: finite, positive-sized, (optionally) confident and large enough.

    Detections whose visible area is under 50 % of the raw box (face mostly
    outside the frame) are dropped.  With ``apply_thresholds=False`` only the
    structural validation runs (used to feed the tracker low-confidence boxes).
    """
    h, w = frame_shape[:2]
    out: list[FaceDetection] = []
    for d in dets:
        x1, y1, x2, y2 = d.bbox
        if not all(np.isfinite([x1, y1, x2, y2, d.confidence])):
            continue
        if x2 <= x1 or y2 <= y1:
            continue
        if not 0.0 <= d.confidence <= 1.0:
            continue
        raw_area = (x2 - x1) * (y2 - y1)
        cx1, cy1, cx2, cy2 = max(0.0, x1), max(0.0, y1), min(float(w), x2), min(float(h), y2)
        if cx2 <= cx1 or cy2 <= cy1 or (cx2 - cx1) * (cy2 - cy1) < 0.5 * raw_area:
            continue
        if apply_thresholds:
            if d.confidence < settings.face_confidence_threshold:
                continue
            if min(cx2 - cx1, cy2 - cy1) < settings.min_face_size_px:
                continue
        out.append(d)  # keep object identity: callers rely on it
    return out
