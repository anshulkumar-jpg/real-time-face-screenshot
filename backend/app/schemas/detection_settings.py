"""Per-camera detection settings.

``CameraSettings`` holds *overrides* (``None`` = inherit the global default).
``EffectiveSettings`` is the fully resolved, immutable value handed to the
pipeline and decision engine.  Calibration offsets define the head orientation
that counts as "looking at this camera" (e.g. a camera mounted above the
person's head sees a face that is pitched downward even when looking at it).
"""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.config import RuntimeDefaults


class CameraSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    face_confidence_threshold: Optional[float] = Field(None, gt=0, le=1)
    max_yaw_angle: Optional[float] = Field(None, gt=0, le=90)
    max_pitch_angle: Optional[float] = Field(None, gt=0, le=90)
    yaw_offset: Optional[float] = Field(None, ge=-90, le=90,
                                        description="Expected yaw (deg) when looking at this camera")
    pitch_offset: Optional[float] = Field(None, ge=-90, le=90,
                                          description="Expected pitch (deg) when looking at this camera")
    min_look_duration_seconds: Optional[float] = Field(None, ge=0, le=60)
    snapshot_cooldown_seconds: Optional[float] = Field(None, ge=0, le=3600)
    processing_fps: Optional[float] = Field(None, gt=0, le=60)
    min_face_size_px: Optional[int] = Field(None, ge=16, le=1024)
    min_pose_reliability: Optional[float] = Field(None, ge=0, le=1)
    eye_gaze_enabled: Optional[bool] = None
    gaze_max_horizontal_offset: Optional[float] = Field(None, gt=0, le=0.5)
    gaze_max_vertical_offset: Optional[float] = Field(None, gt=0, le=0.5)

    def merged_with(self, other: "CameraSettings") -> "CameraSettings":
        """Return a copy where explicitly-set fields of ``other`` replace ours."""
        data = self.model_dump()
        data.update(other.model_dump(exclude_unset=True))
        return CameraSettings(**data)


class EffectiveSettings(BaseModel):
    model_config = ConfigDict(frozen=True)

    face_confidence_threshold: float = 0.60
    max_yaw_angle: float = 20.0
    max_pitch_angle: float = 20.0
    yaw_offset: float = 0.0
    pitch_offset: float = 0.0
    min_look_duration_seconds: float = 0.75
    snapshot_cooldown_seconds: float = 10.0
    processing_fps: float = 8.0
    min_face_size_px: int = 48
    min_pose_reliability: float = 0.35
    eye_gaze_enabled: bool = False
    gaze_max_horizontal_offset: float = 0.18
    gaze_max_vertical_offset: float = 0.25
    # Seconds of uncertain / missing observations tolerated inside one look episode.
    look_grace_seconds: float = 0.4
    face_padding: float = 0.25
    jpeg_quality: int = 90
    save_annotated: bool = True

    def decision_dict(self) -> dict[str, Any]:
        """Subset recorded in snapshot metadata ("camera configuration used for the decision")."""
        return {k: v for k, v in self.model_dump().items()
                if k not in ("jpeg_quality", "save_annotated", "face_padding")}


def resolve_settings(defaults: RuntimeDefaults, overrides: Optional[CameraSettings]) -> EffectiveSettings:
    values: dict[str, Any] = defaults.model_dump(exclude={"image_retention_days"})
    if overrides is not None:
        values.update({k: v for k, v in overrides.model_dump().items() if v is not None})
    allowed = set(EffectiveSettings.model_fields)
    return EffectiveSettings(**{k: v for k, v in values.items() if k in allowed})
