"""Double-submit CSRF protection middleware for cookie-authenticated mutations."""

from __future__ import annotations

import hmac

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

ACCESS_COOKIE_NAME = "codelens_access_token"
CSRF_COOKIE_NAME = "codelens_csrf"
CSRF_HEADER_NAME = "x-csrf-token"

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}
_EXEMPT_SUFFIXES = (
    "/auth/login",
    "/auth/register",
    "/auth/google",
    "/auth/password/forgot",
    "/auth/password/reset",
)


class CSRFMiddleware(BaseHTTPMiddleware):
    """Enforce double-submit CSRF validation on cookie-authenticated state-changing requests."""

    async def dispatch(self, request: Request, call_next):
        if request.method in _SAFE_METHODS:
            return await call_next(request)

        if any(request.url.path.endswith(suffix) for suffix in _EXEMPT_SUFFIXES):
            return await call_next(request)

        auth_header = request.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            return await call_next(request)

        if request.cookies.get(ACCESS_COOKIE_NAME):
            csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME, "")
            csrf_header = request.headers.get(CSRF_HEADER_NAME, "")
            if not csrf_cookie or not csrf_header or not hmac.compare_digest(csrf_cookie, csrf_header):
                return JSONResponse(
                    status_code=403,
                    content={
                        "error": {
                            "code": "csrf_failed",
                            "message": "CSRF token missing or invalid.",
                        }
                    },
                )

        return await call_next(request)
