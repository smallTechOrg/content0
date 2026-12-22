"""Sign-in through Zer0 (P3-C, identity.md B): ``/auth/zer0/start``, ``/auth/zer0/callback``, ``/auth/logout``.
Mounted at the root (not under ``/api``).

``start`` keeps state, nonce and a PKCE (S256) verifier in a short-lived encrypted cookie bound to this browser and
redirects to Zer0's authorization endpoint. ``callback`` checks the state against that cookie, exchanges the code
(client_secret_basic + code_verifier), verifies the ID token (RS256 via JWKS, iss, aud = client id, exp/iat with
60 s skew, nonce, a served tenant), refuses a person with no role for content0, exchanges the ID token for a
12-hour delegation (a failure never blocks the sign-in), remembers the person in ``app_user`` and starts
content0's own session (``auth/session.py``). Errors are short HTML pages with a plain sentence and a link to
sign in again; no token and no stack trace ever reaches them or the log.

A session Zer0 confirmed longer ago than ``CONTENT0_SESSION_RECHECK_MINUTES`` is re-checked by a silent sign-in
(``start?silent=1``, ``prompt=none``): Zer0's answer replaces the role, or ends the session (``access_denied``: no
access any more; ``login_required`` / ``interaction_required``: no Zer0 session, so an ordinary sign-in follows).
When Zer0 cannot be asked (unreachable, a server error) the session is kept as it is until its hard expiry.

The redirect URI is ``<CONTENT0_PUBLIC_URL>/auth/zer0/callback`` when the public URL is not a loopback address,
otherwise the host the browser is on (a laptop). Register it in Zer0 exactly.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import secrets
import time
from typing import Any
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from content0.auth import session as web_session
from content0.auth import zer0
from content0.auth.crypto import InvalidToken, fernet
from content0.auth.delegations import forget_delegation, save_delegation
from content0.config import Settings, get_settings
from content0.logging import get_logger
from content0.tenancy.context import Actor, TenantContext, is_tenant_slug

log = get_logger(__name__)
router = APIRouter(tags=["auth"])

START_PATH = "/auth/zer0/start"
CALLBACK_PATH = "/auth/zer0/callback"
LOGOUT_PATH = "/auth/logout"
PENDING_COOKIE = "content0_zer0_pending"
PENDING_TTL_S = 600
NO_STORE = {"Cache-Control": "no-store"}
DEFAULT_NEXT = "/"
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}

START_AGAIN = "That sign-in took too long or was started in another tab. Sign in again."
NOT_CONFIGURED = "Sign-in through Zer0 is not set up on this content0."


# ---------------------------------------------------------------------------- helpers
def safe_next(value: str | None) -> str:
    """A same-site path to land on after sign-in; anything else (other hosts, schemes, ``//``, ``/auth``) is "/"."""
    if not value or not isinstance(value, str) or len(value) > 2000:
        return DEFAULT_NEXT
    if not value.startswith("/") or value.startswith("//") or "\\" in value:
        return DEFAULT_NEXT
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return DEFAULT_NEXT
    parts = urlsplit(value)
    if parts.scheme or parts.netloc:
        return DEFAULT_NEXT
    if parts.path == "/auth" or parts.path.startswith("/auth/"):
        return DEFAULT_NEXT
    return value


def code_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode("ascii").rstrip("=")


def redirect_uri(request: Request, settings: Settings) -> str:
    public = settings.public_url.rstrip("/")
    host = (urlsplit(public).hostname or "").lower()
    if public and host and host not in LOOPBACK_HOSTS:
        return f"{public}{CALLBACK_PATH}"
    host_header = request.headers.get("host", "").strip() or "127.0.0.1"
    return f"{request.url.scheme}://{host_header}{CALLBACK_PATH}"


def _page(title: str, message: str, status: int, next_path: str = DEFAULT_NEXT) -> HTMLResponse:
    again = f"{START_PATH}?next={quote(next_path, safe='/')}"
    body = (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{html.escape(title)} · content0</title>"
        "<style>body{font-family:system-ui,sans-serif;max-width:32rem;margin:4rem auto;padding:0 1rem;"
        "color:black}a{color:darkslateblue}</style></head><body>"
        f"<h1>{html.escape(title)}</h1><p data-testid=\"auth-message\">{html.escape(message)}</p>"
        f"<p><a data-testid=\"auth-sign-in-again\" href=\"{html.escape(again)}\">Sign in again</a></p>"
        "</body></html>"
    )
    return HTMLResponse(body, status_code=status, headers=NO_STORE)


def _fail(settings: Settings, message: str, status: int, next_path: str = DEFAULT_NEXT,
          title: str = "Sign-in did not finish") -> HTMLResponse:
    response = _page(title, message, status, next_path)
    response.delete_cookie(PENDING_COOKIE, path="/auth/zer0", httponly=True, samesite="lax",
                           secure=web_session.cookie_secure(settings))
    return response


def _pending_value(settings: Settings, data: dict[str, Any]) -> str:
    return fernet(settings, "pending").encrypt(json.dumps(data, separators=(",", ":")).encode("utf-8")).decode("ascii")


def _read_pending(request: Request, settings: Settings) -> dict[str, Any] | None:
    raw = request.cookies.get(PENDING_COOKIE)
    if not raw or len(raw) > 4096:
        return None
    try:
        data = json.loads(fernet(settings, "pending").decrypt(raw.encode("ascii"), ttl=PENDING_TTL_S))
    except (InvalidToken, ValueError, TypeError, UnicodeError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("e"), int) or data["e"] <= time.time():
        return None
    if not all(isinstance(data.get(k), str) and data.get(k) for k in ("s", "n", "v", "r")):
        return None
    return data


def _client_secret(settings: Settings) -> str:
    return settings.zer0_client_secret.get_secret_value() if settings.zer0_client_secret else ""


def _delegate(settings: Settings, ctx: TenantContext, id_token: str) -> None:
    """ID token -> 12-hour delegation, kept encrypted on ``app_user``. Never blocks the sign-in."""
    try:
        exchanged = zer0.token_exchange(settings, {
            "subject_token": id_token, "subject_token_type": zer0.TYPE_JWT,
            "requested_token_type": zer0.TYPE_DELEGATION,
        })
        save_delegation(ctx, settings, exchanged.access_token, exchanged.expires_in)
        log.info("zer0_delegation_saved", sub=ctx.actor.sub, tenant=ctx.tenant)
    except zer0.Zer0Error as exc:
        log.warning("zer0_delegation_failed", reason=exc.reason[:40], sub=ctx.actor.sub, tenant=ctx.tenant)
    except Exception as exc:  # noqa: BLE001 - a delegation problem must never block the sign-in
        log.warning("zer0_delegation_failed", reason=type(exc).__name__, sub=ctx.actor.sub, tenant=ctx.tenant)


# ---------------------------------------------------------------------------- routes
def _keep_session(settings: Settings, found: web_session.WebSession, target: str) -> Response:
    """Zer0 could not be asked: the session stays as it is (role, hard expiry); the re-check is postponed."""
    log.warning("zer0_recheck_postponed", sub=found.ctx.actor.sub, tenant=found.ctx.tenant)
    response = RedirectResponse(target, status_code=303, headers=NO_STORE)
    response.delete_cookie(PENDING_COOKIE, path="/auth/zer0", httponly=True, samesite="lax",
                           secure=web_session.cookie_secure(settings))
    web_session.keep_cookie(response, settings, found)
    return response


def _current_session(request: Request, settings: Settings) -> web_session.WebSession | None:
    return web_session.read(settings, request.cookies.get(web_session.COOKIE))


def _end_session(request: Request, settings: Settings, response: Response) -> Response:
    """Access is gone: a session this browser still holds ends too."""
    if web_session.COOKIE not in request.cookies:
        return response
    web_session.clear_cookie(response, settings)
    return response


@router.get(START_PATH, include_in_schema=False)
def zer0_start(request: Request, next: str | None = None,  # noqa: A002 - the query parameter's name
               silent: bool = False) -> Response:
    settings = get_settings()
    target = safe_next(next)
    if not settings.zer0_issuer:
        return _fail(settings, NOT_CONFIGURED, 404, target, title="Sign-in is not set up")
    current = _current_session(request, settings) if silent else None
    silent = current is not None                 # a silent re-check needs a session to re-check
    state, nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    callback = redirect_uri(request, settings)
    params = {
        "response_type": "code",
        "client_id": settings.zer0_client_id,
        "redirect_uri": callback,
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": code_challenge(verifier),
        "code_challenge_method": "S256",
        "prompt": "none" if silent else "select_account",
    }
    try:
        location = zer0.get_client(settings).authorize_url(params)
    except zer0.Zer0Error as exc:
        log.warning("zer0_login_failed", reason=exc.reason)
        if current is not None:
            return _keep_session(settings, current, target)
        return _fail(settings, "Zer0 could not be reached to sign you in. Try again shortly.", 503, target)
    response = RedirectResponse(location, status_code=303, headers=NO_STORE)
    pending = {"s": state, "n": nonce, "v": verifier, "r": callback, "x": target, "e": int(time.time()) + PENDING_TTL_S,
               "q": 1 if silent else 0}
    response.set_cookie(PENDING_COOKIE, _pending_value(settings, pending), max_age=PENDING_TTL_S, path="/auth/zer0",
                        httponly=True, samesite="lax", secure=web_session.cookie_secure(settings))
    log.info("zer0_login_started", silent=silent)
    return response


@router.get(CALLBACK_PATH, include_in_schema=False)
def zer0_callback(request: Request, code: str | None = None, state: str | None = None,
                  error: str | None = None) -> Response:
    settings = get_settings()
    if not settings.zer0_issuer:
        return _fail(settings, NOT_CONFIGURED, 404, title="Sign-in is not set up")
    pending = _read_pending(request, settings)
    if pending is None:
        log.warning("zer0_login_failed", reason="no_pending")
        return _fail(settings, START_AGAIN, 400)
    target = safe_next(pending.get("x"))
    if not state or not hmac.compare_digest(state.encode(), str(pending["s"]).encode()):
        log.warning("zer0_login_failed", reason="state")
        return _fail(settings, START_AGAIN, 400, target)
    silent = pending.get("q") == 1
    current = _current_session(request, settings) if silent else None
    if error:
        log.warning("zer0_login_failed", reason="provider_error", error=error[:60], silent=silent)
        if error == "access_denied":
            return _end_session(request, settings, _fail(
                settings, "Zer0 did not sign you in: you may not have access to content0. Ask a Zer0 admin.",
                403, target, title="No access to content0"))
        if silent and error in ("login_required", "interaction_required"):
            # no Zer0 session to re-check with: this session ends and an ordinary sign-in follows
            again = RedirectResponse(f"{START_PATH}?next={quote(target, safe='/')}", status_code=303, headers=NO_STORE)
            again.delete_cookie(PENDING_COOKIE, path="/auth/zer0", httponly=True, samesite="lax",
                                secure=web_session.cookie_secure(settings))
            return _end_session(request, settings, again)
        if current is not None:
            return _keep_session(settings, current, target)
        return _fail(settings, "Zer0 did not sign you in. Try again.", 400, target)
    if not code:
        log.warning("zer0_login_failed", reason="no_code")
        return _fail(settings, "Zer0 sent no sign-in code. Try again.", 400, target)
    client = zer0.get_client(settings)
    try:
        id_token = client.exchange_code(code=code, redirect_uri=str(pending["r"]), code_verifier=str(pending["v"]),
                                        client_id=settings.zer0_client_id, client_secret=_client_secret(settings))
        identity = client.verify(id_token, audience=settings.zer0_client_id, tenants=settings.served_tenants,
                                 nonce=str(pending["n"]), max_lifetime_s=zer0.ID_TOKEN_MAX_LIFETIME_S)
    except zer0.Zer0Error as exc:
        log.warning("zer0_login_failed", reason=exc.reason)
        if current is not None and exc.reason in ("exchange", "unavailable"):
            return _keep_session(settings, current, target)
        if exc.reason == "tenant":
            return _fail(settings, "You signed in to an organisation this content0 does not serve. Sign in again "
                                   "and pick the right one.", 403, target)
        status = 502 if exc.reason in ("exchange", "unavailable") else 400
        return _fail(settings, f"Sign-in failed: {exc.message}", status, target)
    role = identity.role
    if role is None:
        log.warning("zer0_login_refused", reason="no_role", sub=identity.sub, tenant=identity.tenant)
        return _end_session(request, settings, _fail(
            settings, f"You don't have access to content0 in {identity.tenant}. Ask a Zer0 admin.", 403, target,
            title="No access to content0"))
    if not is_tenant_slug(identity.tenant):
        log.warning("zer0_login_refused", reason="tenant_slug", sub=identity.sub)
        return _fail(settings, "Zer0 named an organisation content0 cannot use. Ask a Zer0 admin.", 403, target)
    ctx = TenantContext(tenant=identity.tenant, actor=Actor(sub=identity.sub, email=identity.email,
                                                            name=identity.name), role=role, source="web")  # type: ignore[arg-type]
    web_session.remember_person(ctx)
    _delegate(settings, ctx, id_token)
    if current is not None and current.ctx.role != role:
        log.info("session_role_changed", sub=identity.sub, tenant=identity.tenant, before=current.ctx.role, after=role)
    log.info("login_ok", method="zer0", sub=identity.sub, tenant=identity.tenant, role=role, silent=silent)
    response = RedirectResponse(target, status_code=303, headers=NO_STORE)
    response.delete_cookie(PENDING_COOKIE, path="/auth/zer0", httponly=True, samesite="lax",
                           secure=web_session.cookie_secure(settings))
    web_session.set_cookie(response, settings, ctx)
    return response


@router.get(LOGOUT_PATH, include_in_schema=False)
def logout(request: Request) -> Response:
    """Ends content0's session only (and forgets the person's delegation). "Sign out everywhere" is Zer0's."""
    settings = get_settings()
    ctx = web_session.decode(settings, request.cookies.get(web_session.COOKIE))
    if ctx is not None:
        try:
            forget_delegation(ctx)
        except Exception as exc:  # noqa: BLE001 - logging out always works
            log.warning("zer0_forget_delegation_failed", reason=type(exc).__name__)
        log.info("logout", sub=ctx.actor.sub, tenant=ctx.tenant)
    # a page of its own: going to "/" would send the browser straight back to Zer0's account chooser
    response = _page("You are signed out", "You are signed out of content0. Zer0 keeps you signed in to the other "
                     "agents; sign out there to end every session.", 200)
    response.headers.update(NO_STORE)
    web_session.clear_cookie(response, settings)
    return response
