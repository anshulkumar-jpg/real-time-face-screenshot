"""Minimal "just give me the stream" API.

``POST /api/v1/streams {"url": "<any stream address>"}`` (RTSP, RTMP, HLS, MJPEG/HTTP) registers the stream as a camera with an automatic name,
the global default thresholds and starts processing it. Nothing else has to be supplied.
"""
from __future__ import annotations

import re
from typing import Optional
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator
from sqlalchemy.orm import Session

from app.dependencies import AppContext, CurrentUser, get_ctx, get_db, require_admin
from app.schemas.camera import CameraCreate, CameraOut
from app.services import camera_service as svc
from app.utils.security import validate_source

router = APIRouter(prefix="/streams", tags=["streams"])

_WEBCAM_RE = re.compile(r"^(\d+|/dev/video\d+)$")


class StreamIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    url: SecretStr = Field(..., description="rtsp:// rtmp:// http(s):// (HLS .m3u8, MJPEG, MediaMTX page) or a webcam index such as 0")
    name: Optional[str] = Field(None, min_length=1, max_length=128, description="Optional; derived from the host")
    start: bool = Field(True, description="Start processing immediately")

    @model_validator(mode="after")
    def _check(self) -> "StreamIn":
        try:
            validate_source(_source_type(self.url.get_secret_value()), self.url.get_secret_value())
        except ValueError as exc:
            raise ValueError(str(exc)) from None
        return self


def _source_type(url: str) -> str:
    return "webcam" if _WEBCAM_RE.match(url.strip()) else "rtsp"


def _auto_name(url: str, source_type: str) -> str:
    if source_type == "webcam":
        return f"webcam-{url.strip()}".replace("/dev/", "")
    return f"cam-{urlsplit(url.strip()).hostname or 'stream'}"


@router.post("", response_model=CameraOut, status_code=status.HTTP_201_CREATED)
def add_stream(body: StreamIn, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
               _: CurrentUser = Depends(require_admin)):
    url = body.url.get_secret_value().strip()
    stype = _source_type(url)
    cam = svc.create_camera(ctx, db, CameraCreate(
        name=body.name or _auto_name(url, stype), source_type=stype, source=SecretStr(url),
        autostart=body.start))
    db.commit()
    if body.start:
        svc.start_camera(ctx, db, cam)
    return svc.to_out(ctx, cam)
