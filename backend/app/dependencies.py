"""Shared application context and FastAPI dependencies."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterator, Optional

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.camera.camera_manager import CameraManager
from app.config import Settings
from app.services.runtime_config import RuntimeConfigService
from app.snapshot.snapshot_writer import SnapshotWriter
from app.storage.file_storage import StorageBackend
from app.storage.retention_manager import RetentionManager
from app.utils.security import decode_token
from app.workers.video_job_runner import VideoJobRunner


@dataclass
class AppContext:
    settings: Settings
    engine: Engine
    session_factory: sessionmaker[Session]
    runtime_config: RuntimeConfigService
    storage: StorageBackend
    writer: SnapshotWriter
    camera_manager: CameraManager
    video_runner: VideoJobRunner
    retention: RetentionManager
    detector_device: str = "cpu"
    stream_factory: Optional[Callable] = None  # injectable (tests); None = real OpenCV sources
    login_failures: dict[str, list[float]] = field(default_factory=dict)


@dataclass
class CurrentUser:
    username: str
    role: str

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


_bearer = HTTPBearer(auto_error=False)


def get_ctx(request: Request) -> AppContext:
    return request.app.state.ctx


def get_db(ctx: AppContext = Depends(get_ctx)) -> Iterator[Session]:
    db = ctx.session_factory()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def get_current_user(creds: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
                     ctx: AppContext = Depends(get_ctx)) -> CurrentUser:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated",
                                 headers={"WWW-Authenticate": "Bearer"})
    if creds is None:
        raise unauthorized
    try:
        payload = decode_token(ctx.settings, creds.credentials, kind="access")
    except jwt.PyJWTError:
        raise unauthorized
    return CurrentUser(username=payload["sub"], role=payload.get("role", "viewer"))


def require_admin(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator role required")
    return user
