"""Validated application configuration.

Two layers exist:

* :class:`Settings` – process-level configuration read from environment
  variables / ``.env`` (database URL, secrets, paths, capacity limits).
* :class:`RuntimeDefaults` – detection / snapshot defaults that an administrator
  may change at runtime through ``PATCH /api/v1/config`` (persisted in the
  ``system_config`` table).  Each camera may override any of these values.
"""
from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]
_DEV_SECRET = "dev-insecure-secret-change-me-0123456789abcdef"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", str(PROJECT_ROOT / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    environment: Literal["development", "production", "test"] = "development"

    # --- infrastructure -------------------------------------------------
    database_url: str = "postgresql+psycopg://lookcam:lookcam@localhost:5432/lookcam"
    snapshot_storage_path: Path = PROJECT_ROOT / "storage" / "snapshots"
    upload_storage_path: Path = PROJECT_ROOT / "storage" / "uploads"
    models_dir: Path = PROJECT_ROOT / "models"
    cors_origins: str = "http://localhost:5173,http://localhost:3000"
    display_timezone: str = "UTC"

    # --- security -------------------------------------------------------
    secret_key: str = _DEV_SECRET
    encryption_key: Optional[str] = None  # urlsafe-base64 Fernet key; derived from secret_key if unset
    access_token_minutes: int = 12 * 60
    admin_username: str = "admin"
    admin_password: Optional[str] = None  # only used to bootstrap the first admin (stored hashed)
    password_hash_iterations: int = 390_000

    # --- detection defaults (env overrides; see RuntimeDefaults) ---------
    face_confidence_threshold: float = 0.60
    max_yaw_angle: float = 20.0
    max_pitch_angle: float = 20.0
    min_look_duration_seconds: float = 0.75
    snapshot_cooldown_seconds: float = 10.0
    processing_fps: float = 8.0
    image_retention_days: int = 30
    min_face_size_px: int = 48
    face_padding: float = 0.25
    jpeg_quality: int = 90
    save_annotated: bool = True
    eye_gaze_enabled: bool = False
    yaw_offset: float = 0.0                 # head yaw (deg) that counts as "looking at the camera"
    pitch_offset: float = 0.0               # head pitch (deg) that counts as "looking at the camera"
    min_pose_reliability: float = 0.35      # below this the pose is UNCERTAIN and never triggers
    gaze_max_horizontal_offset: float = 0.18
    gaze_max_vertical_offset: float = 0.25
    look_grace_seconds: float = 0.4         # uncertain/missing frames tolerated inside one look

    # --- capacity -------------------------------------------------------
    max_cameras: int = 8
    gpu_device: str = "cpu"  # "cpu", "cuda", "cuda:0" (see README: only honoured if OpenCV has CUDA)
    inference_concurrency: int = 2
    frame_queue_size: int = 2
    snapshot_writer_threads: int = 2
    snapshot_queue_size: int = 64
    max_video_jobs: int = 1
    max_upload_mb: int = 1024
    retention_interval_seconds: int = 3600
    auto_create_tables: bool = False  # PostgreSQL normally uses Alembic; SQLite always auto-creates

    # --- models ---------------------------------------------------------
    face_detector_backend: Literal["yunet", "mediapipe"] = "yunet"
    rtsp_backend: Literal["ffmpeg", "gstreamer"] = "ffmpeg"

    @field_validator("face_confidence_threshold")
    @classmethod
    def _conf(cls, v: float) -> float:
        if not 0 < v <= 1:
            raise ValueError("FACE_CONFIDENCE_THRESHOLD must be in (0, 1]")
        return v

    @field_validator("max_cameras", "inference_concurrency", "frame_queue_size",
                     "snapshot_writer_threads", "snapshot_queue_size", "max_video_jobs")
    @classmethod
    def _positive(cls, v: int) -> int:
        if v < 1:
            raise ValueError("must be >= 1")
        return v

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def validate_for_runtime(self) -> None:
        if self.environment == "production" and self.secret_key == _DEV_SECRET:
            raise RuntimeError("SECRET_KEY must be set to a strong random value in production")
        if self.secret_key == _DEV_SECRET:
            logging.getLogger(__name__).warning(
                "Using the insecure development SECRET_KEY. Set SECRET_KEY before deploying."
            )


class RuntimeDefaults(BaseModel):
    """Global defaults editable at runtime. Camera settings override these."""

    model_config = ConfigDict(extra="forbid")

    face_confidence_threshold: float = Field(0.60, gt=0, le=1)
    max_yaw_angle: float = Field(20.0, gt=0, le=90)
    max_pitch_angle: float = Field(20.0, gt=0, le=90)
    min_look_duration_seconds: float = Field(0.75, ge=0, le=60)
    snapshot_cooldown_seconds: float = Field(10.0, ge=0, le=3600)
    processing_fps: float = Field(8.0, gt=0, le=60)
    image_retention_days: int = Field(30, ge=1, le=3650)
    min_face_size_px: int = Field(48, ge=16, le=1024)
    face_padding: float = Field(0.25, ge=0, le=1.0)
    jpeg_quality: int = Field(90, ge=30, le=100)
    save_annotated: bool = True
    eye_gaze_enabled: bool = False
    yaw_offset: float = Field(0.0, ge=-90, le=90)
    pitch_offset: float = Field(0.0, ge=-90, le=90)
    min_pose_reliability: float = Field(0.35, ge=0, le=1)
    gaze_max_horizontal_offset: float = Field(0.18, gt=0, le=0.5)
    gaze_max_vertical_offset: float = Field(0.25, gt=0, le=0.5)
    look_grace_seconds: float = Field(0.4, ge=0, le=10)

    @classmethod
    def from_settings(cls, s: Settings) -> "RuntimeDefaults":
        return cls(**{k: getattr(s, k) for k in cls.model_fields})


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
