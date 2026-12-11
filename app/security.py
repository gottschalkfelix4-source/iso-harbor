from __future__ import annotations

import hashlib
import hmac

from fastapi import HTTPException, Request

COOKIE_NAME = "isoharbor_session"


def session_token(secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), b"isoharbor-admin", hashlib.sha256).hexdigest()


def is_admin(request: Request) -> bool:
    settings = request.app.state.settings
    cookie = request.cookies.get(COOKIE_NAME, "")
    return bool(cookie) and hmac.compare_digest(cookie, session_token(settings.session_secret))


def check_password(request: Request, password: str) -> bool:
    settings = request.app.state.settings
    return hmac.compare_digest(password.encode("utf-8"), settings.admin_password.encode("utf-8"))


def require_admin_api(request: Request) -> None:
    if not is_admin(request):
        raise HTTPException(status_code=401, detail="Admin-Anmeldung erforderlich")


def set_session_cookie(response, request: Request) -> None:
    settings = request.app.state.settings
    response.set_cookie(
        COOKIE_NAME,
        session_token(settings.session_secret),
        max_age=7 * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.secure_cookies,
        path="/",
    )


def clear_session_cookie(response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/")
