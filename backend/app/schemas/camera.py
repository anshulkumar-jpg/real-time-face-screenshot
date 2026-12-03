from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator

from app.schemas.detection_settings import CameraSettings, EffectiveSettings
from app.utils.security import validate_source

CAMERA_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$"
SourceType = Literal["rtsp", "webcam"]


class CameraCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Optional[str] = Field(None, pattern=CAMERA_ID_PATTERN, description="Auto-generated (camera_01, ...) if omitted")
    name: str = Field(..., min_length=1, max_length=128)
    source_type: SourceType
    source: SecretStr = Field(..., description="RTSP URL (credentials allowed, stored encrypted) or webcam index")
    snapshot_enabled: bool = True
    autostart: bool = False
    settings: CameraSettings = Field(default_factory=CameraSettings)

    @model_validator(mode="after")
    def _check_source(self) -> "CameraCreate":
        try:
            validate_source(self.source_type, self.source.get_secret_value())
        except ValueError as exc:
            raise ValueError(str(exc)) from None
        return self


class CameraUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Optional[str] = Field(None, min_length=1, max_length=128)
    source_type: Optional[SourceType] = None
    source: Optional[SecretStr] = None
    snapshot_enabled: Optional[bool] = None
    settings: Optional[CameraSettings] = None


class CameraStatus(BaseModel):
    model_config = ConfigDict(extra="allow")

    state: str
    last_error: Optional[str] = None
    live_available: bool = False


class CameraOut(BaseModel):
    id: str
    name: str
    source_type: str
    source_display: str  # credentials, path and query are never included
    snapshot_enabled: bool
    desired_running: bool
    settings: CameraSettings
    effective_settings: EffectiveSettings
    status: CameraStatus
    created_at: datetime
    updated_at: datetime


class ConnectionTestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_type: SourceType
    source: SecretStr

    @model_validator(mode="after")
    def _check_source(self) -> "ConnectionTestIn":
        try:
            validate_source(self.source_type, self.source.get_secret_value())
        except ValueError as exc:
            raise ValueError(str(exc)) from None
        return self


class ConnectionTestOut(BaseModel):
    ok: bool
    width: Optional[int] = None
    height: Optional[int] = None
    fps: Optional[float] = None
    message: str


class StreamTokenOut(BaseModel):
    token: str
    expires_in: int
    url: str


class CalibrationOut(BaseModel):
    yaw_offset: float
    pitch_offset: float
    message: str
