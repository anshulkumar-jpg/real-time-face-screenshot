"""Image helpers: box geometry, cropping, blur measure, annotation, JPEG encoding."""
from __future__ import annotations

from typing import Optional, Sequence, Tuple

import cv2
import numpy as np

Box = Tuple[float, float, float, float]  # x1, y1, x2, y2


def box_area(b: Box) -> float:
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])


def box_min_side(b: Box) -> float:
    return min(b[2] - b[0], b[3] - b[1])


def iou(a: Box, b: Box) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    union = box_area(a) + box_area(b) - inter
    return inter / union if union > 0 else 0.0


def clip_box(b: Box, width: int, height: int) -> Box:
    return (max(0.0, b[0]), max(0.0, b[1]), min(float(width), b[2]), min(float(height), b[3]))


def visible_fraction(b: Box, width: int, height: int) -> float:
    """Fraction of the box area that lies inside the frame (1.0 = fully visible)."""
    area = box_area(b)
    if area <= 0:
        return 0.0
    return box_area(clip_box(b, width, height)) / area


def expand_box(b: Box, padding: float, width: int, height: int) -> Tuple[int, int, int, int]:
    """Expand ``b`` by ``padding`` (fraction of its size per side) and clip to the frame."""
    w, h = b[2] - b[0], b[3] - b[1]
    x1 = int(round(b[0] - w * padding))
    y1 = int(round(b[1] - h * padding))
    x2 = int(round(b[2] + w * padding))
    y2 = int(round(b[3] + h * padding))
    x1, y1 = max(0, x1), max(0, y1)
    x2, y2 = min(width, x2), min(height, y2)
    return x1, y1, x2, y2


def crop_with_padding(frame: np.ndarray, b: Box, padding: float) -> np.ndarray:
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = expand_box(b, padding, w, h)
    if x2 <= x1 or y2 <= y1:
        return np.zeros((1, 1, 3), dtype=frame.dtype)
    return frame[y1:y2, x1:x2].copy()


def blur_score(img: np.ndarray, size: int = 112) -> float:
    """Variance of the Laplacian on a normalised grayscale version (higher = sharper)."""
    if img.size == 0:
        return 0.0
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    gray = cv2.resize(gray, (size, size), interpolation=cv2.INTER_AREA)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def encode_jpeg(img: np.ndarray, quality: int = 90) -> bytes:
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
    if not ok:
        raise ValueError("JPEG encoding failed")
    return buf.tobytes()


def resize_max_width(img: np.ndarray, max_width: int) -> np.ndarray:
    h, w = img.shape[:2]
    if w <= max_width:
        return img
    scale = max_width / w
    return cv2.resize(img, (max_width, int(h * scale)), interpolation=cv2.INTER_AREA)


def draw_face_annotation(
    img: np.ndarray,
    bbox: Box,
    label_lines: Sequence[str],
    color: Tuple[int, int, int] = (0, 200, 0),
    thickness: Optional[int] = None,
) -> None:
    """Draw a bounding box and stacked text labels *in place* (caller passes a copy)."""
    h, w = img.shape[:2]
    t = thickness or max(2, int(round(min(h, w) / 300)))
    x1, y1, x2, y2 = (int(round(v)) for v in bbox)
    cv2.rectangle(img, (x1, y1), (x2, y2), color, t)
    font_scale = max(0.4, min(h, w) / 900)
    line_h = int(22 * font_scale / 0.5)
    y = y1 - 6 - line_h * (len(label_lines) - 1)
    if y < line_h:  # not enough room above the box -> draw inside the bottom
        y = y2 + line_h
    for line in label_lines:
        (tw, th), _ = cv2.getTextSize(line, cv2.FONT_HERSHEY_SIMPLEX, font_scale, 1)
        cv2.rectangle(img, (x1, y - th - 3), (x1 + tw + 4, y + 3), (0, 0, 0), -1)
        cv2.putText(img, line, (x1 + 2, y), cv2.FONT_HERSHEY_SIMPLEX, font_scale, color, 1, cv2.LINE_AA)
        y += line_h


def is_valid_frame(frame: Optional[np.ndarray]) -> bool:
    return (
        frame is not None
        and isinstance(frame, np.ndarray)
        and frame.ndim == 3
        and frame.shape[2] == 3
        and frame.shape[0] >= 16
        and frame.shape[1] >= 16
        and frame.dtype == np.uint8
    )
