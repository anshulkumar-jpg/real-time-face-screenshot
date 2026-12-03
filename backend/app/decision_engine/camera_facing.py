"""Camera-direction validation: is this face oriented toward the camera *right now*?"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from app.detection.types import FaceDetection, PoseResult
from app.schemas.detection_settings import EffectiveSettings


class FacingState(str, Enum):
    FACING = "facing"
    NOT_FACING = "not_facing"
    UNCERTAIN = "uncertain"  # low confidence / small / blurred / occluded: never counts as facing


@dataclass(frozen=True)
class FacingResult:
    state: FacingState
    reasons: tuple[str, ...] = ()
    yaw_deviation: Optional[float] = None    # yaw - calibrated yaw_offset
    pitch_deviation: Optional[float] = None  # pitch - calibrated pitch_offset

    @property
    def is_facing(self) -> bool:
        return self.state is FacingState.FACING


def classify_camera_facing(detection: FaceDetection, pose: Optional[PoseResult],
                           settings: EffectiveSettings) -> FacingResult:
    """Evaluate detection confidence, face size, pose reliability, yaw/pitch (relative to the
    camera's calibrated direction) and, if enabled, eye gaze."""
    if detection.confidence < settings.face_confidence_threshold:
        return FacingResult(FacingState.UNCERTAIN, ("low_face_confidence",))
    if detection.min_side < settings.min_face_size_px:
        return FacingResult(FacingState.UNCERTAIN, ("face_too_small",))
    if pose is None or not pose.valid:
        reasons = tuple(pose.reasons) if pose is not None and pose.reasons else ("pose_unavailable",)
        return FacingResult(FacingState.UNCERTAIN, reasons)
    if pose.reliability < settings.min_pose_reliability:
        return FacingResult(FacingState.UNCERTAIN, ("low_pose_reliability",))

    yaw_dev = pose.yaw - settings.yaw_offset
    pitch_dev = pose.pitch - settings.pitch_offset
    reasons: list[str] = []
    if abs(yaw_dev) > settings.max_yaw_angle:
        reasons.append("yaw_exceeded")
    if abs(pitch_dev) > settings.max_pitch_angle:
        reasons.append("pitch_exceeded")
    if reasons:
        return FacingResult(FacingState.NOT_FACING, tuple(reasons), yaw_dev, pitch_dev)

    if settings.eye_gaze_enabled:
        if pose.gaze is None:
            return FacingResult(FacingState.UNCERTAIN, ("gaze_unavailable",), yaw_dev, pitch_dev)
        if (abs(pose.gaze.horizontal) > settings.gaze_max_horizontal_offset
                or abs(pose.gaze.vertical) > settings.gaze_max_vertical_offset):
            return FacingResult(FacingState.NOT_FACING, ("gaze_off_camera",), yaw_dev, pitch_dev)

    return FacingResult(FacingState.FACING, (), yaw_dev, pitch_dev)
