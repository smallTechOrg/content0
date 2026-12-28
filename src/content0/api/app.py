"""``create_app()``: logging, middleware, error handlers, routers, the web app."""

from __future__ import annotations

import threading
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response

from content0 import __version__
from content0.api.errors import install_error_handlers
from content0.api.routes import (
    auth,
    brand_assets,
    brands,
    calendar,
    extraction,
    figma,
    files,
    health,
    hooks,
    ideas,
    internal,
    jobs,
    mcp,
    memory,
    notifications,
    performance,
    posting,
    posts,
    properties,
    publications,
    references,
    review,
    session,
    sources,
    uploads,
    usage,
    video,
    weekly_batches,
)
from content0.api.spa import install_spa
from content0.auth import session as web_session
from content0.config import Settings, check_startup, get_settings
from content0.deps import get_deps
from content0.errors import NotFound
from content0.ids import new_id
from content0.jobs import runner, schedule
from content0.logging import bind_request, clear_context, configure_logging, get_logger

log = get_logger(__name__)

API_ROUTERS = (session, jobs, files, usage, brands, sources, brand_assets, extraction, posts, references,
               # Phase 2 (contracts slice P2-0; each owning slice replaces the 501 bodies)
               calendar, ideas, weekly_batches, review, notifications, properties, memory,
               # Phase 3
               video,
               # Phase 4
               publications, performance, uploads,
               # SMA-253: the posting service (A222)
               posting,
               # A232-A235: premade posts from Figma
               figma)
SWEEP_SECONDS = 300


def _start_sweeper(stop: threading.Event) -> threading.Thread:
    def loop() -> None:
        while not stop.wait(SWEEP_SECONDS):
            try:
                runner.fail_stale_jobs()
            except Exception as exc:  # pragma: no cover - keep the sweeper alive
                log.warning("sweep_failed", error=type(exc).__name__)
            try:
                schedule.tick()           # weekly batch, daily property read, weekly learning (A66)
            except Exception as exc:  # pragma: no cover - keep the sweeper alive
                log.warning("schedule_failed", error=type(exc).__name__)

    thread = threading.Thread(target=loop, name="content0-sweeper", daemon=True)
    thread.start()
    return thread


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application. Raises ``ConfigError`` when a start-up rule refuses these settings."""
    settings = settings or get_settings()
    configure_logging(settings.resolved_log_format, settings.log_level)
    check_startup(settings)
    get_deps()   # builds the wiring once; refuses unknown CONTENT0_PUBLISHER / CONTENT0_PERFORMANCE_SOURCE

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        stop = threading.Event()
        if settings.job_mode == "thread":
            recovered = runner.recover_after_restart()
            if recovered:
                log.info("jobs_recovered", failed=recovered)
            _start_sweeper(stop)
        log.info("server_start", env=settings.env, version=settings.version, job_mode=settings.job_mode,
                 developer_mode=settings.developer_mode, llm_configured=settings.llm_configured)
        try:
            yield
        finally:
            stop.set()
            if settings.job_mode == "thread":
                runner.reset_job_pool()

    app = FastAPI(title="content0", version=__version__, lifespan=lifespan, docs_url="/api/docs",
                  redoc_url=None, openapi_url="/api/openapi.json")

    @app.middleware("http")
    async def request_log(request: Request, call_next) -> Response:  # type: ignore[no-untyped-def]
        request_id = new_id("req_")
        bind_request(request_id)
        started = time.monotonic()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            response.headers["X-Request-ID"] = request_id
            if getattr(request.state, "session_recheck", False):
                response.headers[web_session.RECHECK_HEADER] = "1"
            return response
        finally:
            log.info("http_request", method=request.method, path=request.url.path, status=status,
                     latency_ms=int((time.monotonic() - started) * 1000),
                     error=getattr(request.state, "error_code", None))
            clear_context()

    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(auth.router)          # Phase 3: /auth/zer0/start, /auth/zer0/callback, /auth/logout
    app.include_router(mcp.router)           # Phase 3: POST /mcp
    app.include_router(internal.router)      # P3-E: POST /internal/jobs/{id}/run, POST /internal/tick
    app.include_router(hooks.router)         # A226: POST /hooks/zernio/{tenant}/{connection_id}
    for module in API_ROUTERS:
        app.include_router(module.router, prefix="/api")

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
    def unknown_api_route(path: str) -> None:
        raise NotFound("Not found.")

    install_spa(app)
    return app
