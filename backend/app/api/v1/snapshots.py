from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.orm import Session

from app.dependencies import AppContext, CurrentUser, get_ctx, get_current_user, get_db, require_admin
from app.schemas.snapshot import SnapshotList, SnapshotOut
from app.services import snapshot_service as svc

router = APIRouter(prefix="/snapshots", tags=["snapshots"])
_IMG_HEADERS = {"Cache-Control": "private, max-age=3600", "X-Content-Type-Options": "nosniff"}


@router.get("", response_model=SnapshotList)
def list_snapshots(camera_id: Optional[str] = None, start: Optional[datetime] = None,
                   end: Optional[datetime] = None, tracking_id: Optional[int] = Query(None, ge=0),
                   page: int = Query(1, ge=1), page_size: int = Query(24, ge=1, le=100),
                   ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
                   _: CurrentUser = Depends(get_current_user)):
    return svc.list_snapshots(ctx, db, camera_id=camera_id, start=start, end=end, tracking_id=tracking_id,
                              page=page, page_size=page_size)


@router.get("/{snapshot_id}", response_model=SnapshotOut)
def get_snapshot(snapshot_id: str, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
                 _: CurrentUser = Depends(get_current_user)):
    return svc.to_out(ctx, svc.get_or_404(db, snapshot_id))


def _image(kind: str):
    def endpoint(snapshot_id: str, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
                 _: CurrentUser = Depends(get_current_user)) -> Response:
        ev = svc.get_or_404(db, snapshot_id)
        return Response(content=svc.read_image(ctx, ev, kind), media_type="image/jpeg", headers=_IMG_HEADERS)
    return endpoint


router.add_api_route("/{snapshot_id}/image", _image("original"), methods=["GET"], response_class=Response,
                     summary="Original (unannotated) frame")
router.add_api_route("/{snapshot_id}/face", _image("face"), methods=["GET"], response_class=Response,
                     summary="Face crop")
router.add_api_route("/{snapshot_id}/annotated", _image("annotated"), methods=["GET"], response_class=Response,
                     summary="Annotated frame")


@router.delete("/{snapshot_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_snapshot(snapshot_id: str, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db),
                    _: CurrentUser = Depends(require_admin)):
    svc.delete_snapshot(ctx, db, svc.get_or_404(db, snapshot_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
