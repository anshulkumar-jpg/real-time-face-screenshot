from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Tuple

Box = Tuple[float, float, float, float]  # x1, y1, x2, y2 in frame pixels


@dataclass(frozen=True)
class FaceDetection:
    bbox: Box
    confidence: float

    @property
    def width(self) -> float:
        return self.bbox[2] - self.bbox[0]

    @property
    def height(self) -> float:
        return self.bbox[3] - self.bbox[1]

    @property
    def min_side(self) -> float:
        return min(self.width, self.height)

    @property
    def area(self) -> float:
        return max(0.0, self.width) * max(0.0, self.height)


@dataclass(frozen=True)
class GazeResult:
    """Iris position relative to the eye corners, averaged over both eyes.

    ``horizontal``: -0.5 (iris at image-left corner) .. +0.5 (image-right corner); 0 = centred.
    ``vertical``:   -0.5 (iris at upper lid) .. +0.5 (lower lid); 0 = centred.
    """

    horizontal: float
    vertical: float


@dataclass
class PoseResult:
    """Head orientation in degrees.

    Conventions (camera view, un-mirrored image):
    * yaw   > 0: face turned toward image-right; 0 = frontal.
    * pitch > 0: face tilted upward (looking up); 0 = frontal.
    * roll  > 0: head tilted counter-clockwise in the image.

    ``valid`` is False (and ``reliability`` low) when the pose is *uncertain*:
    face too small / blurred / partly outside the frame / landmarks not found.
    Uncertain poses are never treated as camera-facing.
    """

    yaw: float = 0.0
    pitch: float = 0.0
    roll: float = 0.0
    reliability: float = 0.0
    valid: bool = False
    reasons: list[str] = field(default_factory=list)
    source: str = "none"
    gaze: Optional[GazeResult] = None

    @classmethod
    def uncertain(cls, *reasons: str) -> "PoseResult":
        return cls(valid=False, reliability=0.0, reasons=list(reasons))


@dataclass
class FaceObservation:
    detection: FaceDetection
    pose: PoseResult
