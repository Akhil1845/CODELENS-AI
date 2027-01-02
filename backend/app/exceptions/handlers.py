"""FastAPI exception handlers translating CodeLensError subclasses to HTTP responses."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from backend.app.core.redaction import redact_secrets
from shared.exceptions import (
    ApprovalRequiredError,
    CodeLensError,
    ExternalToolUnavailableError,
    ProviderUnavailableError,
    ResourceNotFoundError,
    SecurityBoundaryError,
    ValidationError,
)


def register_exception_handlers(app: FastAPI) -> None:
    """Register domain exception handlers on the central FastAPI app."""

    @app.exception_handler(CodeLensError)
    async def codelens_error_handler(_request: Request, exc: CodeLensError) -> JSONResponse:
        status_code = 400
        if isinstance(exc, ResourceNotFoundError):
            status_code = 404
        elif isinstance(exc, SecurityBoundaryError):
            status_code = 403
        elif isinstance(exc, ApprovalRequiredError):
            status_code = 409
        elif isinstance(exc, ProviderUnavailableError | ExternalToolUnavailableError):
            status_code = 503
        elif isinstance(exc, ValidationError):
            status_code = 422

        return JSONResponse(
            status_code=status_code,
            content={"error": {"code": exc.code, "message": redact_secrets(exc.message)}},
        )
