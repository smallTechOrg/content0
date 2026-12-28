"""Application errors. Handlers in ``api/errors.py`` render them as the API envelope."""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    """An error a person can be shown: a stable ``code`` and a plain-sentence ``message``."""

    code: str = "error"
    status: int = 400

    def __init__(
        self,
        code: str | None = None,
        message: str = "",
        hint: str | None = None,
        status: int | None = None,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code
        if status is not None:
            self.status = status
        self.message = message
        self.hint = hint
        self.details = details

    def to_dict(self) -> dict[str, Any]:
        body: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.hint:
            body["hint"] = self.hint
        if self.details is not None:
            body["details"] = self.details
        return body


class NotFound(AppError):
    code = "not_found"
    status = 404

    def __init__(self, message: str = "Not found.", *, code: str | None = None, hint: str | None = None,
                 details: Any = None) -> None:
        super().__init__(code, message, hint, None, details)


class Forbidden(AppError):
    code = "forbidden"
    status = 403

    def __init__(self, message: str = "Your role does not allow this.", *, code: str | None = None,
                 hint: str | None = None, details: Any = None) -> None:
        super().__init__(code, message, hint, None, details)


class Conflict(AppError):
    code = "conflict"
    status = 409

    def __init__(self, code: str = "conflict", message: str = "This cannot be done right now.", *,
                 hint: str | None = None, details: Any = None) -> None:
        super().__init__(code, message, hint, None, details)


class ValidationFailed(AppError):
    code = "validation_error"
    status = 422

    def __init__(self, message: str = "The request is not valid.", *, code: str | None = None,
                 hint: str | None = None, details: Any = None) -> None:
        super().__init__(code, message, hint, None, details)


class Unauthenticated(AppError):
    code = "unauthenticated"
    status = 401

    def __init__(self, message: str = "Sign in to continue.", *, details: Any = None) -> None:
        super().__init__(None, message, None, None, details)


class NotBuilt(AppError):
    """A route or job of a later slice whose contract is fixed but whose work is not built yet (501).

    Phase 2 lands every route and job kind first (slice P2-0) and the owning slice replaces the body; a
    placeholder answers this instead of pretending to work."""

    code = "not_built"
    status = 501

    def __init__(self, what: str = "This part of content0") -> None:
        super().__init__(None, f"{what} is not built yet.", "It arrives with a later part of phase 2.")


class TenantViolation(Exception):
    """A write tried to cross a tenant boundary. Never shown to a person: it is a bug."""


class ConfigError(Exception):
    """A setting is missing or invalid. The message names the variable and never echoes a value."""


class BrandNotReady(Conflict):
    """The brand cannot produce yet: no saved version, a missing font or logo. ``details`` = readiness."""

    def __init__(self, message: str = "This brand is not ready to produce posts yet.", *,
                 details: Any = None) -> None:
        super().__init__("brand_not_ready", message, details=details)


class RenderError(AppError):
    """The render environment is broken (the browser will not start, ffmpeg is missing, …)."""

    code = "render_failed"
    status = 500

    def __init__(self, message: str = "The image could not be rendered.", *, code: str | None = None,
                 hint: str | None = None) -> None:
        super().__init__(code, message, hint)


class FontMissing(RenderError):
    """A family the design system requires has no font file and the policy is ``fail``."""

    code = "font_missing"
    status = 409

    def __init__(self, family: str) -> None:
        super().__init__(f"{family} is required by this brand and has no font file.",
                         hint="Upload it or pick a bundled font.")
        self.family = family
