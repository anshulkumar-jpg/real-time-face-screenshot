"""Image products of a snapshot: face crop, annotated frame, JPEG bytes."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

import numpy as np

from app.utils.image_utils import Box, crop_with_padding, draw_face_annotation, encode_jpeg


def make_face_crop(frame: np.ndarray, bbox: Box, padding: float) -> np.ndarray:
    return crop_with_padding(frame, bbox, padding)


def make_annotated(frame: np.ndarray, bbox: Box, *, track_id: int, facing_label: str,
                   yaw: float, pitch: float, roll: float, local_time: datetime) -> np.ndarray:
    """Return a *new* annotated image; the original frame is never modified."""
    img = frame.copy()
    draw_face_annotation(img, bbox, [
        f"ID {track_id} | {facing_label}",
        f"yaw {yaw:+.1f}  pitch {pitch:+.1f}  roll {roll:+.1f}",
        local_time.strftime("%Y-%m-%d %H:%M:%S %Z").strip(),
    ])
    return img


def to_jpeg(img: np.ndarray, quality: int) -> bytes:
    return encode_jpeg(img, quality)
