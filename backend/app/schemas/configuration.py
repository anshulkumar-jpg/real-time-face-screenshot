from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from app.config import RuntimeDefaults


class ConfigPatch(BaseModel):
    """Partial update of the global defaults (cameras may still override each value)."""

    model_config = ConfigDict(extra="forbid")

    face_confidence_threshold: Optional[float] = Field(None, gt=0, le=1)
    max_yaw_angle: Optional[float] = Field(None, gt=0, le=90)
    max_pitch_angle: Optional[float] = Field(None, gt=0, le=90)
    min_look_duration_seconds: Optional[float] = Field(None, ge=0, le=60)
    snapshot_cooldown_seconds: Optional[float] = Field(None, ge=0, le=3600)
    processing_fps: Optional[float] = Field(None, gt=0, le=60)
    image_retention_days: Optional[int] = Field(None, ge=1, le=3650)
    min_face_size_px: Optional[int] = Field(None, ge=16, le=1024)
    face_padding: Optional[float] = Field(None, ge=0, le=1.0)
    jpeg_quality: Optional[int] = Field(None, ge=30, le=100)
    save_annotated: Optional[bool] = None
    eye_gaze_enabled: Optional[bool] = None


class ConfigOut(BaseModel):
    defaults: RuntimeDefaults
    # Read-only deployment facts (no paths, URLs or secrets).
    max_cameras: int
    gpu_device: str
    detector_device: str
    face_detector_backend: str
    display_timezone: str
    inference_concurrency: int
