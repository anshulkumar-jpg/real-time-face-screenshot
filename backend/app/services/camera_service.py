"""Camera business logic (registration, update, start/stop, connectivity test, calibration)."""
from __future__ import annotations

import concurrent.futures
from typing import Optional

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.camera.camera_manager import CameraLimitError, make_stream
from app.camera.camera_worker import CameraSpec
from app.database.models import Camera
from app.database.repositories import CameraRepository
from app.dependencies import AppContext
from app.schemas.camera import (CalibrationOut, CameraCreate, CameraOut, CameraStatus, CameraUpdate,
                                ConnectionTestOut)
from app.schemas.detection_settings import CameraSettings
from app.utils.logger import get_logger, sanitize_error
from app.utils.security import decrypt_secret, encrypt_secret, mask_source, validate_source

log = get_logger(__name__)


def _not_found(camera_id: str) -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, f"Camera '{camera_id}' not found")


def get_camera_or_404(db: Session, camera_id: str) -> Camera:
    cam = CameraRepository(db).get(camera_id)
    if cam is None:
        raise _not_found(camera_id)
    return cam


def build_spec(ctx: AppContext, cam: Camera) -> CameraSpec:
    try:
        source = decrypt_secret(ctx.settings, cam.source_encrypted)
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    return CameraSpec(id=cam.id, name=cam.name, source_type=cam.source_type, source=source,
                      snapshot_enabled=cam.snapshot_enabled, overrides=CameraSettings(**(cam.settings or {})))


def to_out(ctx: AppContext, cam: Camera) -> CameraOut:
    overrides = CameraSettings(**(cam.settings or {}))
    return CameraOut(
        id=cam.id, name=cam.name, source_type=cam.source_type, source_display=cam.source_display,
        snapshot_enabled=cam.snapshot_enabled, desired_running=cam.desired_running,
        settings=overrides, effective_settings=ctx.runtime_config.resolve(overrides),
        status=CameraStatus(**ctx.camera_manager.status(cam.id)),
        created_at=cam.created_at, updated_at=cam.updated_at)


def create_camera(ctx: AppContext, db: Session, body: CameraCreate) -> Camera:
    repo = CameraRepository(db)
    if repo.count() >= ctx.settings.max_cameras:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"Camera limit reached (MAX_CAMERAS={ctx.settings.max_cameras})")
    camera_id = body.id or repo.next_id()
    if repo.get(camera_id) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Camera '{camera_id}' already exists")
    source = validate_source(body.source_type, body.source.get_secret_value())
    cam = Camera(
        id=camera_id, name=body.name, source_type=body.source_type,
        source_encrypted=encrypt_secret(ctx.settings, source),
        source_display=mask_source(body.source_type, source),
        snapshot_enabled=body.snapshot_enabled, desired_running=False,
        settings=body.settings.model_dump(exclude_none=True))
    return repo.add(cam)


def update_camera(ctx: AppContext, db: Session, cam: Camera, body: CameraUpdate) -> Camera:
    source_changed = False
    if body.name is not None:
        cam.name = body.name
    if body.snapshot_enabled is not None:
        cam.snapshot_enabled = body.snapshot_enabled
    if body.source is not None or body.source_type is not None:
        new_type = body.source_type or cam.source_type
        if body.source is not None:
            source = body.source.get_secret_value()
        else:
            source = decrypt_secret(ctx.settings, cam.source_encrypted)
        try:
            source = validate_source(new_type, source)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        cam.source_type = new_type
        cam.source_encrypted = encrypt_secret(ctx.settings, source)
        cam.source_display = mask_source(new_type, source)
        source_changed = True
    if body.settings is not None:
        current = CameraSettings(**(cam.settings or {}))
        merged = current.merged_with(body.settings)  # only explicitly sent fields change
        cam.settings = merged.model_dump(exclude_none=True)
    db.flush()
    if ctx.camera_manager.is_running(cam.id):
        ctx.camera_manager.update_spec(build_spec(ctx, cam), restart=source_changed)
    return cam


def delete_camera(ctx: AppContext, db: Session, cam: Camera) -> None:
    ctx.camera_manager.remove(cam.id)
    CameraRepository(db).delete(cam)


def start_camera(ctx: AppContext, db: Session, cam: Camera) -> None:
    try:
        ctx.camera_manager.start(build_spec(ctx, cam))
    except CameraLimitError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    cam.desired_running = True


def stop_camera(ctx: AppContext, db: Session, cam: Camera) -> None:
    ctx.camera_manager.stop(cam.id)
    cam.desired_running = False


def test_connection(ctx: AppContext, source_type: str, source: str, timeout: float = 12.0) -> ConnectionTestOut:
    """Open the source and read one frame, bounded by ``timeout`` seconds."""
    spec = CameraSpec(id="test", name="test", source_type=source_type, source=source)

    def _probe() -> ConnectionTestOut:
        stream = (ctx.stream_factory or (lambda s: make_stream(s, ctx.settings.rtsp_backend)))(spec)
        try:
            if not stream.open():
                return ConnectionTestOut(ok=False, message="Could not open the video source "
                                                           "(check address, credentials, network and that the camera is on).")
            for _ in range(30):
                ok, frame = stream.read()
                if ok and frame is not None:
                    h, w = frame.shape[:2]
                    return ConnectionTestOut(ok=True, width=w, height=h, fps=stream.fps or None,
                                             message=f"Connected: received a {w}x{h} frame.")
            return ConnectionTestOut(ok=False, message="Connected but no frames were received.")
        finally:
            stream.release()

    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="cam-test")
    fut = pool.submit(_probe)
    try:
        return fut.result(timeout=timeout)
    except concurrent.futures.TimeoutError:
        return ConnectionTestOut(ok=False, message=f"Timed out after {timeout:.0f}s waiting for the camera.")
    except Exception as exc:
        return ConnectionTestOut(ok=False, message=sanitize_error(f"Connection test failed: {exc}"))
    finally:
        pool.shutdown(wait=False)


def calibrate_from_live(ctx: AppContext, db: Session, cam: Camera) -> CalibrationOut:
    """Set the expected camera-facing direction to the pose of the largest face currently seen."""
    worker = ctx.camera_manager.get(cam.id)
    sample = worker.calibration_sample() if worker and worker.is_running else None
    if sample is None:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "No reliable face is visible. Start the camera and have one person look straight "
                            "at it, then calibrate again.")
    yaw, pitch = round(sample["yaw"], 1), round(sample["pitch"], 1)
    settings = dict(cam.settings or {})
    settings.update(yaw_offset=yaw, pitch_offset=pitch)
    cam.settings = CameraSettings(**settings).model_dump(exclude_none=True)
    db.flush()
    ctx.camera_manager.update_spec(build_spec(ctx, cam))
    return CalibrationOut(yaw_offset=yaw, pitch_offset=pitch,
                          message="Calibrated: this head orientation now counts as looking at the camera.")
