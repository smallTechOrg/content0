"""One ``tools/call``: verify the Zer0 identity, build the caller's ``TenantContext``, check the role, run the tool.

* Every call needs ``X-Zer0-Identity`` (contract A), verified for audience ``content0`` and a tenant this deployment
  serves (``CONTENT0_ZER0_TENANTS``). No issuer configured = every call refused with a plain reason.
* A token with an ``act`` claim (agent-to-agent, contract C.3) is refused: content0 offers no tool to other agents yet.
* The context is ``TenantContext(tenant, Actor(sub, email, name), role, source="mcp")``; the person is remembered in
  ``app_user`` (keyed by ``sub``) as the web session does.
* Refusals, service errors (``AppError``) and bad arguments become ``isError`` tool results with a plain sentence;
  anything unexpected becomes a generic one. Logs carry ``sub``, ``tenant``, the tool and the decision, never a token.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select

from content0.auth import zer0
from content0.clock import utc_now
from content0.config import Settings, get_settings
from content0.db.models import AppUser
from content0.db.session import tenant_session
from content0.errors import AppError
from content0.logging import bind_tenant, get_logger
from content0.mcp.tools import BY_NAME, Tool, ToolError
from content0.tenancy.context import ROLE_ORDER, Actor, TenantContext, is_tenant_slug

log = get_logger("content0.mcp")

NEEDS_IDENTITY = "content0 needs to know who is asking: this call carried no Zer0 identity. Ask a Zer0 admin."
NOT_CONFIGURED = "content0 cannot verify Zer0 identities: CONTENT0_ZER0_ISSUER is not set. Ask a content0 admin."
NOT_VERIFIED = ("Your Zer0 identity could not be verified ({reason}), so content0 refused the call. Try again; if it "
                "keeps failing, ask a Zer0 admin.")
WRONG_TENANT = "content0 does not serve your organisation. Ask a Zer0 admin."
UNAVAILABLE = "content0 could not check your Zer0 identity right now (Zer0 unreachable). Try again shortly."
NO_ACCESS = "You don't have access to content0. Ask a Zer0 admin for a role on content0."
AGENT_CALL = ("content0 does not take calls made by another agent on a person's behalf yet. Ask content0 directly "
              "through Zer0 (Slack or Claude).")
NEEDS_ROLE = "{action} needs the {role} role in content0, and you are {article} {mine}. Ask a Zer0 admin for access."
FAILED = "The content0 tool failed unexpectedly; nothing was changed."
_ACTIONS = {
    "create_post": "Creating a post",
    "propose_week": "Planning the week",
    "review_post": "Approving a post or requesting changes",
}


class Refusal(Exception):
    def __init__(self, message: str, decision: str) -> None:
        super().__init__(message)
        self.message = message
        self.decision = decision


def tool_result(payload: dict[str, Any], *, is_error: bool = False) -> dict[str, Any]:
    text = json.dumps(payload, ensure_ascii=False, default=str)
    out: dict[str, Any] = {"content": [{"type": "text", "text": text}], "isError": is_error}
    if not is_error:
        out["structuredContent"] = json.loads(text)
    return out


def _error(message: str) -> dict[str, Any]:
    return tool_result({"error": message}, is_error=True)


def verify(header: str | None, settings: Settings) -> zer0.Identity:
    """The verified caller, or ``Refusal``. Never logs the token."""
    if header is None or not header.strip():
        raise Refusal(NEEDS_IDENTITY, "refused_no_identity")
    if not settings.zer0_issuer:
        log.warning("mcp_identity_not_configured")
        raise Refusal(NOT_CONFIGURED, "refused_not_configured")
    try:
        identity = zer0.verify_identity_header(header.strip(), settings)
    except zer0.Zer0Error as exc:
        if exc.reason == "tenant":
            raise Refusal(WRONG_TENANT, "refused_tenant") from None
        if exc.reason in ("unavailable", "not_configured"):
            raise Refusal(UNAVAILABLE if exc.reason == "unavailable" else NOT_CONFIGURED,
                          f"refused_{exc.reason}") from None
        reason = exc.message.rstrip(".")
        reason = reason[:1].lower() + reason[1:]
        raise Refusal(NOT_VERIFIED.format(reason=reason), f"refused_invalid_{exc.reason}") from None
    if identity.claims.get("act") is not None:
        raise Refusal(AGENT_CALL, "refused_act")
    if not is_tenant_slug(identity.tenant):
        raise Refusal(WRONG_TENANT, "refused_tenant")
    return identity


def authorize(identity: zer0.Identity, tool: Tool) -> TenantContext:
    role = identity.role
    if role is None:
        raise Refusal(NO_ACCESS, "refused_no_role")
    if ROLE_ORDER[role] < ROLE_ORDER[tool.role]:
        article = "an" if role[0] in "aeiou" else "a"
        raise Refusal(NEEDS_ROLE.format(action=_ACTIONS.get(tool.name, "This"), role=tool.role, article=article,
                                        mine=role), f"refused_role_{tool.role}")
    actor = Actor(sub=identity.sub, email=identity.email, name=identity.name or identity.email or identity.sub)
    return TenantContext(tenant=identity.tenant, actor=actor, role=role, source="mcp")  # type: ignore[arg-type]


def remember(ctx: TenantContext) -> None:
    """``app_user``: people seen in this tenant, keyed by ``sub`` (as ``GET /api/session`` does)."""
    with tenant_session(ctx) as session:
        user = session.scalar(select(AppUser).where(AppUser.sub == ctx.actor.sub))
        if user is None:
            user = AppUser(sub=ctx.actor.sub)
            session.add(user)
        user.email, user.name, user.role, user.last_seen_at = ctx.actor.email, ctx.actor.name, ctx.role, utc_now()


def _validation_message(exc: ValidationError) -> str:
    first = exc.errors()[0] if exc.errors() else {}
    where = ".".join(str(part) for part in first.get("loc", ()) if part != "body")
    text = str(first.get("msg", "is not valid")).removeprefix("Value error, ")
    return f"The arguments are not valid: {where}: {text}." if where else f"The arguments are not valid: {text}."


def call_tool(params: dict[str, Any], identity_header: str | None, settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    name = params.get("name")
    tool = BY_NAME.get(name) if isinstance(name, str) else None
    if tool is None:
        return _error(f"Unknown tool: {name!r}.")
    args = params.get("arguments") or {}
    if not isinstance(args, dict):
        return _error("arguments must be an object.")
    unknown = sorted(set(args) - set(tool.input_schema.get("properties", {})))
    if unknown:
        return _error(f"{tool.name} does not take: {', '.join(unknown)}.")

    identity: zer0.Identity | None = None
    try:
        identity = verify(identity_header, settings)
        ctx = authorize(identity, tool)
    except Refusal as refused:
        log.warning("mcp_tool_call", tool=tool.name, decision=refused.decision,
                    sub=identity.sub if identity else None, tenant=identity.tenant if identity else None)
        return _error(refused.message)

    bind_tenant(ctx.tenant, ctx.actor.sub)
    log.info("mcp_tool_call", tool=tool.name, decision="allowed", sub=ctx.actor.sub, tenant=ctx.tenant, role=ctx.role)
    try:
        remember(ctx)
        result = tool.run(ctx, args)
    except ToolError as exc:
        log.info("mcp_tool_done", tool=tool.name, decision="rejected", sub=ctx.actor.sub, tenant=ctx.tenant)
        return _error(str(exc))
    except AppError as exc:
        log.info("mcp_tool_done", tool=tool.name, decision=f"rejected_{exc.code}", sub=ctx.actor.sub,
                 tenant=ctx.tenant)
        return _error(f"{exc.message} {exc.hint}" if exc.hint else exc.message)
    except ValidationError as exc:
        log.info("mcp_tool_done", tool=tool.name, decision="rejected_validation", sub=ctx.actor.sub, tenant=ctx.tenant)
        return _error(_validation_message(exc))
    except Exception:  # noqa: BLE001 - a tool failure is a tool error, never a transport error
        log.exception("mcp_tool_failed", tool=tool.name, sub=ctx.actor.sub, tenant=ctx.tenant)
        return _error(FAILED)
    log.info("mcp_tool_done", tool=tool.name, decision="done", sub=ctx.actor.sub, tenant=ctx.tenant,
             write=tool.write)
    return tool_result(result)


def annotations(tool: Tool) -> dict[str, Any]:
    # A write tool must NOT carry readOnlyHint: Zer0 then asks the person to confirm before calling it.
    return {"destructiveHint": False} if tool.write else {"readOnlyHint": True}
