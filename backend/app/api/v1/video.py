from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.database.repositories import VideoJobRepository
from app.dependencies import AppContext, CurrentUser, get_ctx, get_current_user, get_db, require_admin
from app.schemas.video import VideoJobOut
from app.services import video_service as svc

router = APIRouter(prefix="/video", tags=["video"])


@router.post("/upload", response_model=VideoJobOut, status_code=status.HTTP_202_ACCEPTED)
async def upload_video(file: UploadFile = File(...), camera_id: Optional[str] = Form(
                           None, description="Optional registered camera whose thresholds/calibration to use"),
                       ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
                       _: CurrentUser = Depends(require_admin)):
    job = await svc.create_job_from_upload(ctx, db, file, camera_id or None)
    db.commit()  # the worker thread must be able to see the row
    ctx.video_runner.submit(job.id)
    return svc.to_out(job)


@router.get("/jobs", response_model=list[VideoJobOut])
def list_jobs(db: Session = Depends(get_db), _: CurrentUser = Depends(get_current_user)):
    return [svc.to_out(j) for j in VideoJobRepository(db).list()]


def _job_or_404(db: Session, job_id: str):
    job = VideoJobRepository(db).get(job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Video job not found")
    return job


@router.get("/jobs/{job_id}", response_model=VideoJobOut)
def get_job(job_id: str, db: Session = Depends(get_db), _: CurrentUser = Depends(get_current_user)):
    return svc.to_out(_job_or_404(db, job_id))


@router.post("/jobs/{job_id}/stop", response_model=VideoJobOut)
def stop_job(job_id: str, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
             _: CurrentUser = Depends(require_admin)):
    job = _job_or_404(db, job_id)
    if job.status in ("completed", "failed", "stopped"):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Job already {job.status}")
    ctx.video_runner.stop_job(job_id)
    return svc.to_out(job)
