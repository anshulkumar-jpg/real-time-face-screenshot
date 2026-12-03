from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import ValidationError

from app.dependencies import AppContext, CurrentUser, get_ctx, get_current_user, require_admin
from app.schemas.configuration import ConfigOut, ConfigPatch

router = APIRouter(prefix="/config", tags=["config"])


def _out(ctx: AppContext) -> ConfigOut:
    s = ctx.settings
    return ConfigOut(defaults=ctx.runtime_config.get(), max_cameras=s.max_cameras, gpu_device=s.gpu_device,
                     detector_device=ctx.detector_device, face_detector_backend=s.face_detector_backend,
                     display_timezone=s.display_timezone, inference_concurrency=s.inference_concurrency)


@router.get("", response_model=ConfigOut)
def get_config(ctx: AppContext = Depends(get_ctx), _: CurrentUser = Depends(get_current_user)):
    return _out(ctx)


@router.patch("", response_model=ConfigOut)
def patch_config(body: ConfigPatch, ctx: AppContext = Depends(get_ctx), _: CurrentUser = Depends(require_admin)):
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    if not changes:
        raise HTTPException(422, "No supported configuration values were provided")
    try:
        ctx.runtime_config.update(changes)
    except ValidationError as exc:
        raise HTTPException(422,
                            "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()))
    return _out(ctx)
