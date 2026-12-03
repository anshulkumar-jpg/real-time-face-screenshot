from __future__ import annotations

import asyncio
from typing import Optional

import jwt
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.database.repositories import CameraRepository
from app.dependencies import AppContext, CurrentUser, get_ctx, get_current_user, get_db, require_admin
from app.schemas.camera import (CalibrationOut, CameraCreate, CameraOut, CameraStatus, CameraUpdate,
                                ConnectionTestIn, ConnectionTestOut, StreamTokenOut)
from app.services import camera_service as svc
from app.utils.security import create_token, decode_token

router = APIRouter(prefix="/cameras", tags=["cameras"])
STREAM_TOKEN_SECONDS = 120


@router.post("", response_model=CameraOut, status_code=status.HTTP_201_CREATED)
def register_camera(body: CameraCreate, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
                    _: CurrentUser = Depends(require_admin)):
    cam = svc.create_camera(ctx, db, body)
    db.commit()
    if body.autostart:
        svc.start_camera(ctx, db, cam)
    return svc.to_out(ctx, cam)


@router.get("", response_model=list[CameraOut])
def list_cameras(ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
                 _: CurrentUser = Depends(get_current_user)):
    return [svc.to_out(ctx, c) for c in CameraRepository(db).list()]


@router.post("/test", response_model=ConnectionTestOut)
async def test_new_source(body: ConnectionTestIn, ctx: AppContext = Depends(get_ctx),
                          _: CurrentUser = Depends(require_admin)):
    """Test connectivity of a source *before* registering it."""
    return await run_in_threadpool(svc.test_connection, ctx, body.source_type, body.source.get_secret_value())


@router.get("/{camera_id}", response_model=CameraOut)
def get_camera(camera_id: str, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
               _: CurrentUser = Depends(get_current_user)):
    return svc.to_out(ctx, svc.get_camera_or_404(db, camera_id))


@router.patch("/{camera_id}", response_model=CameraOut)
def update_camera(camera_id: str, body: CameraUpdate, ctx: AppContext = Depends(get_ctx),
                  db: Session = Depends(get_db), _: CurrentUser = Depends(require_admin)):
    cam = svc.update_camera(ctx, db, svc.get_camera_or_404(db, camera_id), body)
    return svc.to_out(ctx, cam)


@router.delete("/{camera_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_camera(camera_id: str, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
                  _: CurrentUser = Depends(require_admin)):
    svc.delete_camera(ctx, db, svc.get_camera_or_404(db, camera_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{camera_id}/start", response_model=CameraOut)
def start_camera(camera_id: str, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
                 _: CurrentUser = Depends(require_admin)):
    cam = svc.get_camera_or_404(db, camera_id)
    svc.start_camera(ctx, db, cam)
    return svc.to_out(ctx, cam)


@router.post("/{camera_id}/stop", response_model=CameraOut)
def stop_camera(camera_id: str, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
                _: CurrentUser = Depends(require_admin)):
    cam = svc.get_camera_or_404(db, camera_id)
    svc.stop_camera(ctx, db, cam)
    return svc.to_out(ctx, cam)


@router.get("/{camera_id}/status", response_model=CameraStatus)
def camera_status(camera_id: str, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
                  _: CurrentUser = Depends(get_current_user)):
    svc.get_camera_or_404(db, camera_id)
    return CameraStatus(**ctx.camera_manager.status(camera_id))


@router.post("/{camera_id}/test", response_model=ConnectionTestOut)
async def test_saved_camera(camera_id: str, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
                            _: CurrentUser = Depends(require_admin)):
    cam = svc.get_camera_or_404(db, camera_id)
    spec = svc.build_spec(ctx, cam)
    if ctx.camera_manager.is_running(camera_id):
        return ConnectionTestOut(ok=True, message="Camera is currently running; connectivity is already established.")
    return await run_in_threadpool(svc.test_connection, ctx, spec.source_type, spec.source)


@router.post("/{camera_id}/calibrate", response_model=CalibrationOut)
def calibrate(camera_id: str, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
              _: CurrentUser = Depends(require_admin)):
    """Use the face currently looking at the camera as the reference "facing" direction."""
    return svc.calibrate_from_live(ctx, db, svc.get_camera_or_404(db, camera_id))


# --------------------------------------------------------------- live view
@router.get("/{camera_id}/tracks")
def live_tracks(camera_id: str, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
                _: CurrentUser = Depends(get_current_user)):
    svc.get_camera_or_404(db, camera_id)
    worker = ctx.camera_manager.get(camera_id)
    return {"camera_id": camera_id, "tracks": worker.tracks_snapshot() if worker else []}


@router.post("/{camera_id}/stream-token", response_model=StreamTokenOut)
def stream_token(camera_id: str, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
                 user: CurrentUser = Depends(get_current_user)):
    """Short-lived token for the MJPEG stream (an <img> tag cannot send an Authorization header)."""
    svc.get_camera_or_404(db, camera_id)
    token = create_token(ctx.settings, user.username, user.role, kind="stream",
                         minutes=STREAM_TOKEN_SECONDS // 60, extra={"camera": camera_id})
    return StreamTokenOut(token=token, expires_in=STREAM_TOKEN_SECONDS,
                          url=f"/api/v1/cameras/{camera_id}/live?token={token}")


@router.get("/{camera_id}/live")
async def live_stream(camera_id: str, request: Request, token: str = Query(...), annotate: bool = True,
                      ctx: AppContext = Depends(get_ctx)):
    """MJPEG stream (multipart/x-mixed-replace) of the processed camera, annotated server-side.

    The RTSP URL is never exposed to the browser; the backend re-encodes frames.
    """
    try:
        payload = decode_token(ctx.settings, token, kind="stream")
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired stream token")
    if payload.get("camera") != camera_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Token is not valid for this camera")
    worker = ctx.camera_manager.get(camera_id)
    if worker is None or not worker.is_running:
        raise HTTPException(status.HTTP_409_CONFLICT, "Camera is not running; no live video available")

    async def frames():
        last_seq = -1
        idle = 0
        while not await request.is_disconnected():
            item = await run_in_threadpool(worker.live_jpeg, annotate)
            if item is None or item[0] == last_seq:
                idle += 1
                if not worker.is_running and idle > 20:
                    return
                await asyncio.sleep(0.05)
                continue
            idle = 0
            last_seq, jpeg = item
            yield (b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: " + str(len(jpeg)).encode()
                   + b"\r\n\r\n" + jpeg + b"\r\n")
            await asyncio.sleep(1 / 15)  # cap at ~15 fps to the browser

    return StreamingResponse(frames(), media_type="multipart/x-mixed-replace; boundary=frame",
                             headers={"Cache-Control": "no-store"})
