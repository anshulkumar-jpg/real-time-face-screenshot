"""Optional eye-gaze estimate from MediaPipe iris landmarks.

The iris centre is expressed relative to the eye corners / eyelids.  This is a
*coarse* indicator (it cannot tell where in the world the person looks) and is
only used, when enabled, as an additional requirement on top of head pose.
"""
from __future__ import annotations

from typing import Optional, Sequence

from app.detection.types import GazeResult

# (outer corner, inner corner, upper lid, lower lid, iris centre) per eye, MediaPipe mesh indices.
# "left"/"right" are image-left / image-right.
_EYE_IMAGE_LEFT = dict(left_corner=33, right_corner=133, upper=159, lower=145, iris=468)
_EYE_IMAGE_RIGHT = dict(left_corner=362, right_corner=263, upper=386, lower=374, iris=473)


def estimate_gaze(landmarks: Sequence) -> Optional[GazeResult]:
    """``landmarks``: sequence of objects with ``.x`` / ``.y`` (normalised); needs 478 points."""
    if landmarks is None or len(landmarks) < 478:
        return None
    hs, vs = [], []
    for eye in (_EYE_IMAGE_LEFT, _EYE_IMAGE_RIGHT):
        lx, rx = landmarks[eye["left_corner"]].x, landmarks[eye["right_corner"]].x
        uy, ly = landmarks[eye["upper"]].y, landmarks[eye["lower"]].y
        ix, iy = landmarks[eye["iris"]].x, landmarks[eye["iris"]].y
        width, height = rx - lx, ly - uy
        if width <= 1e-6 or height <= 1e-6:
            return None
        hs.append((ix - lx) / width - 0.5)
        vs.append((iy - uy) / height - 0.5)
    return GazeResult(horizontal=float(sum(hs) / 2), vertical=float(sum(vs) / 2))
