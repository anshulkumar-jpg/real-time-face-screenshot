from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.database.repositories import UserRepository
from app.dependencies import AppContext, CurrentUser, get_ctx, get_current_user, get_db
from app.schemas.auth import LoginIn, TokenOut, UserOut
from app.utils.security import create_token, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])

_MAX_FAILURES = 5
_WINDOW = 300.0
# A hash to compare against when the user does not exist, so timing does not reveal valid usernames.
_DUMMY_HASH = "pbkdf2_sha256$1000$00000000000000000000000000000000$" + "0" * 64


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, ctx: AppContext = Depends(get_ctx), db: Session = Depends(get_db)):
    key = f"{request.client.host if request.client else '?'}|{body.username.lower()}"
    now = time.monotonic()
    fails = [t for t in ctx.login_failures.get(key, []) if now - t < _WINDOW]
    if len(fails) >= _MAX_FAILURES:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed logins; try again in a few minutes")
    user = UserRepository(db).get_by_username(body.username)
    ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if not user or not ok:
        fails.append(now)
        ctx.login_failures[key] = fails
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect username or password")
    ctx.login_failures.pop(key, None)
    token = create_token(ctx.settings, user.username, user.role)
    return TokenOut(access_token=token, expires_in=ctx.settings.access_token_minutes * 60,
                    username=user.username, role=user.role)


@router.get("/me", response_model=UserOut)
def me(user: CurrentUser = Depends(get_current_user)):
    return UserOut(username=user.username, role=user.role)
