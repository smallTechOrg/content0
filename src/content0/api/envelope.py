"""The one success envelope: ``{"data": T}`` (A40)."""

from __future__ import annotations

from typing import Any

from fastapi.responses import JSONResponse
from pydantic import BaseModel


def to_jsonable(value: Any) -> Any:
    """Contract models (also inside lists and dicts) -> plain JSON values."""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {key: to_jsonable(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [to_jsonable(item) for item in value]
    return value


def ok(data: Any, status: int = 200) -> JSONResponse:
    """``{"data": …}`` with HTTP ``status`` (200; 201 created; 202 a job was started)."""
    return JSONResponse({"data": to_jsonable(data)}, status_code=status)


def page(items: list[Any], total: int | None = None) -> JSONResponse:
    """``{"data": {"items": […], "total": n}}``."""
    return ok({"items": items, "total": len(items) if total is None else total})


def error_body(code: str, message: str, hint: str | None = None, details: Any = None) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if hint:
        error["hint"] = hint
    if details is not None:
        error["details"] = to_jsonable(details)
    return {"error": error}
