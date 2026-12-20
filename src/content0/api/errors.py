"""Error handlers: every failure leaves as ``{"error": {code, message, hint?, details?}}``."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from content0.api.envelope import error_body
from content0.errors import AppError, TenantViolation
from content0.logging import get_logger

log = get_logger(__name__)

_STATUS_CODES = {
    400: "bad_request", 401: "unauthenticated", 403: "forbidden", 404: "not_found", 405: "method_not_allowed",
    409: "conflict", 413: "file_too_large", 415: "unsupported_file", 422: "validation_error",
}
_STATUS_MESSAGES = {
    404: "Not found.", 405: "This method is not allowed here.", 413: "The file is too large.",
}


def _field_path(location: tuple) -> str:
    parts = [str(part) for part in location if part not in ("body", "query", "path")]
    return ".".join(parts)


def validation_message(errors: list[dict]) -> str:
    """One plain sentence naming the first offending field."""
    if not errors:
        return "The request is not valid."
    first = errors[0]
    path = _field_path(tuple(first.get("loc", ())))
    kind = first.get("type", "")
    if kind == "extra_forbidden":
        text = f"Unknown field: {path}." if path else "Unknown field."
    elif kind == "missing":
        text = f"Missing field: {path}." if path else "The request body is missing."
    else:
        reason = str(first.get("msg", "is not valid")).removeprefix("Value error, ")
        text = f"{path}: {reason}." if path else f"{reason[:1].upper()}{reason[1:]}."
    more = len(errors) - 1
    return text if more <= 0 else f"{text} ({more} more)"


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        request.state.error_code = exc.code
        return JSONResponse(error_body(exc.code, exc.message, exc.hint, exc.details), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        request.state.error_code = "validation_error"
        errors = [{"path": _field_path(tuple(e.get("loc", ()))), "type": e.get("type", ""),
                   "message": str(e.get("msg", ""))} for e in exc.errors()]
        return JSONResponse(
            error_body("validation_error", validation_message(exc.errors()), details={"errors": errors}),
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _STATUS_CODES.get(exc.status_code, "error")
        request.state.error_code = code
        message = _STATUS_MESSAGES.get(exc.status_code) or (
            exc.detail if isinstance(exc.detail, str) else "The request could not be handled.")
        return JSONResponse(error_body(code, message), status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(TenantViolation)
    async def _tenant(request: Request, exc: TenantViolation) -> JSONResponse:
        request.state.error_code = "not_found"
        log.warning("tenant_denied", reason=str(exc), path=request.url.path)
        return JSONResponse(error_body("not_found", "Not found."), status_code=404)

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        request.state.error_code = "internal_error"
        log.error("unhandled_error", path=request.url.path, error=type(exc).__name__, exc_info=exc)
        return JSONResponse(error_body("internal_error", "Something went wrong on our side."), status_code=500)
