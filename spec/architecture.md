# Architecture: content0

HOW the product in `vision.md` is built. Product behaviour lives in `capabilities/`, tables in `data.md`,
HTTP routes in `api.md`, screens in `ui.md`, the AI design and the design-system schema in `agent.md`, the build
plan in `roadmap.md`. Decisions made without the owner are marked `Assumed (Ann)` and listed in `vision.md`.

## System overview

One Python process serves the API, the built web app and (from Phase 3) the MCP endpoint on one origin.
Background work (extraction, production, rendering) runs through a job runner.

```
Browser (React SPA, built files)          content0 process (FastAPI)
┌───────────────────────────┐  /api/*     ┌──────────────────────────────────────────────┐
│ setup wizard, brand page, │ ──────────▶ │ api/ routes ─▶ tenancy (TenantContext)        │
│ create, post detail,      │ ◀── JSON ── │   │                                           │
│ library, (calendar, ...)  │  polling    │   ├─▶ brands/  posts/      (services)         │
└───────────────────────────┘  /api/jobs  │   ├─▶ jobs/runner ─▶ handlers                 │
Zer0 (Phase 3) ── POST /mcp ────────────▶ │   │       ├─ brands/extract   (LLM)           │
                                          │   │       └─ agent/pipeline   (LLM)           │
                                          │   │             ├─ render/   headless Chromium│
                                          │   │             ├─ render/export  ffmpeg      │
                                          │   │             └─ preflight/ deterministic   │
                                          │   ├─▶ db/ tenant_session ─▶ SQLite | Postgres │
                                          │   ├─▶ storage/ FileStore ─▶ <tenant>/...      │
                                          │   ├─▶ llm/ OpenAI-compatible client ─▶ router0│
                                          │   └─▶ providers/ (standalone | Zer0-backed)   │
                                          └──────────────────────────────────────────────┘
```

### Components

| Component | Responsibility |
|---|---|
| `config` | Typed `CONTENT0_*` settings from the environment and `.env`; validated at start; secrets never printable. |
| `contracts` | Frozen pydantic models for every shape that crosses a slice boundary (design system, specs, reports, API bodies). |
| `tenancy` | `TenantContext`, role checks, the FastAPI dependencies that resolve it. |
| `db` | Engine, the tenant-scoped session (the one isolation point), ORM models, revision check. |
| `storage` | `FileStore`: tenant-namespaced files (local directory; GCS in Phase 5). |
| `llm` | `LLMClient` port, OpenAI-compatible adapter, tolerant JSON parsing, usage ledger. |
| `jobs` | Submit, dispatch, claim, run, step progress, heartbeat, stale-job recovery. |
| `providers` | Interfaces for context sources, borrowed connections, company activity, and the two hand-off points `Publisher` and `PerformanceSource`; standalone, not-connected and Zer0-backed implementations. No network API client lives here or anywhere else. |
| `brands` | Brand CRUD, sources and ingestion, knowledge search, fonts and logos, versions, extraction. |
| `design` | Design-system validation and colour maths shared by extraction, renderer and preflight. |
| `render` | HTML templates driven by design-system data, headless Chromium rendering, motion video frames, ffmpeg export. |
| `preflight` | Deterministic rule checks over the rendered DOM report and PNG. |
| `agent` | The production pipeline and refine flows (`agent.md`). Pure orchestration over ports. |
| `posts` | Post state: captions, assets, statuses, revisions, library queries. |
| `api` | Routes, envelope, error handlers, SPA serving. |
| `frontend/` | React SPA built to static files served by the API process. |

## Stack

| Choice | Rationale |
|---|---|
| **Python 3.12** (`.python-version`), **uv** | Binding (brief): match the Zer0 Python agents (scraper0, sales0). `uv sync`, `uv run …` everywhere. |
| **FastAPI ≥ 0.115 + uvicorn[standard]** | Binding. Async fits concurrent LLM calls and Playwright in one process; pydantic models are the contract layer. |
| **SQLAlchemy 2 (sync ORM) + Alembic** | Binding. Sync sessions keep the tenant-scoping hook simple; routes are `def` (threadpool), async code calls the DB through `anyio.to_thread`. Alembic with `render_as_batch=True` so one migration set runs on both engines. |
| **Postgres in production (`psycopg[binary]` ≥ 3.2), SQLite locally** | Binding. Only portable SQL and the SQLAlchemy `JSON` type are used; no dialect-specific features (no FTS5, no `tsvector`, no `JSONB` operators). |
| **pydantic v2 + pydantic-settings** | Typed settings (`extra="ignore"`, `env_ignore_empty=True`); contracts validated at every boundary. |
| **structlog** | Binding (structured logging, as scraper0 and sales0). JSON in production, console locally. |
| **httpx** | LLM gateway, URL fetching, Zer0 discovery and token exchange. No provider SDK: one OpenAI-compatible endpoint. |
| **LLM through router0** | Binding. `CONTENT0_LLM_BASE_URL`, `CONTENT0_LLM_API_KEY`, `CONTENT0_LLM_MODEL` keep working exactly as today. |
| **Job runner with modes `thread` (default), `inline`, `cloud_tasks`** | Binding (job runner with a local in-process mode). Same shape as scraper0 `jobs/runner.py`. |
| **Playwright (Python, async) driving Chromium** | The renderer and the render check. Locally it drives the installed Google Chrome (`channel="chrome"`, no download); in the container it uses Playwright's Chromium. |
| **ffmpeg (system binary)** | Encodes captured frames to MP4 (H.264, yuv420p, faststart) and GIF (palette pass). |
| **Jinja2 (autoescape on)** | Render templates. Every model and user string is escaped in one place. |
| **Pillow** | PNG inspection in preflight (size, dominant colours), carousel PDF assembly, the contact sheet. Not a layout engine here. |
| **fonttools** | Reads family, weight, style and variable axes from uploaded and bundled font files. |
| **pypdf, python-multipart, cryptography, tzdata** | PDF text extraction; uploads; Zer0 token verification and secret encryption (Phase 3); time zones (Phase 2). |
| **React 19 + TypeScript + Vite 6 + React Router 7 + TanStack Query 5 + Tailwind CSS 4** | See "Front end" below. |
| **Node 22.16.0 via asdf** | The front-end toolchain. Every npm command in this spec carries `ASDF_NODEJS_VERSION=22.16.0`; `frontend/package.json` pins `"engines": {"node": ">=22.16 <23"}`. |
| **pytest + pytest-timeout + ruff** (dev group) | Tests and lint, as the reference agents. |

### Front end: a built React SPA served by the API process

> **Assumed (A25):** the web app is a React + TypeScript single-page app built with Vite into `frontend/dist`
> and served by FastAPI on the same origin. scraper0 uses Next.js as a second server; content0 does not.

Reasoning:

- The product needs a real component structure: a calendar, editors for a nested design system, review queues,
  asset viewers. The existing single `index.html` + `app.js` cannot carry that. A typed component framework is
  justified, so the build becomes part of the gates (`tech-stack.md`).
- React, TypeScript and Tailwind are what scraper0's dashboard uses, so components, conventions and people carry
  across agents.
- Next.js adds a second Node server in production (two services, an API URL compiled into rewrites, a proxy in
  front of every API call and of long downloads). content0 is an app behind sign-in with no public pages, so
  server rendering and SEO buy nothing.
- One origin is the canonical run and test path: the session cookie is first-party without a proxy, MCP, API and
  app share one URL (`CONTENT0_PUBLIC_URL`), there is one container, and the gate tests exactly what ships.
- Gate on this machine: `ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend ci` and `… run build`, then Playwright
  (Python) drives the installed Chrome against the server that serves `frontend/dist`.

Dev convenience only (never the test path): `npm --prefix frontend run dev` serves Vite on port 5183 and proxies
`/api`, `/health`, `/auth`, `/mcp` to `http://127.0.0.1:8010`.

### Rendering: one HTML renderer for stills, carousels and motion

> **Assumed (A26):** single images, carousel slides and video scenes are all rendered from the same HTML and CSS
> templates in headless Chromium. Pillow is not used for layout.

Reasoning:

- The design system describes things CSS already has: letter spacing as a fraction of the font size, uppercase
  labels, cards with a border width and radius, dashed lines, variable-font weights, SVG logos. Pillow has no
  tracking, no SVG and no layout model; the old renderer hard-coded every coordinate per template.
- Motion video is HTML animation by decision of the brief. One layout engine means a video scene at rest is the
  same picture as a still, so the same preflight applies to both and there is one anatomy implementation.
- Preflight measures the real page (computed font family and whether that font actually loaded, computed
  colours, bounding boxes against the safe margin) instead of trusting what the renderer meant to draw.
- Real font files: `@font-face` rules point at the brand's uploaded or bundled files; the page reports
  `document.fonts.check()` per text layer, so a silent fallback is detectable.
- Cost: a Chromium at runtime (scraper0 already ships one) and about a second per still.

What is ported from `app/graphics.py`: the fitting rule (largest size between `start` and `min` at which the
wrapped text fits the box and the line limit, shrinking by a factor of 0.92; never an ellipsis: text that cannot
fit at `min` is reported as `overflow` and fails preflight `text_fits`) runs in the page as `fit.js` against real
layout; the WCAG contrast and `readable_on` logic moves to `design/color.py` and is used by validation, the
renderer (`on_highlight` fallback) and preflight.

Render pages are offline: every request is intercepted. `https://render.invalid/font/<file_id>` and
`https://render.invalid/logo/<file_id>` are answered from the `FileStore` of the current tenant; anything else is
aborted and recorded as an issue.

> **Assumed (A28):** video frames are captured by stepping time, not by recording. Animations are CSS only; the
> capture loop pauses them and sets `currentTime` on every animation for frame `n` to `n * 1000 / fps`, then
> screenshots. Frame count and timing are exact and repeatable.

> **Assumed (A44):** `CONTENT0_BROWSER_CHANNEL` selects the browser: `chrome` (default; the installed Google
> Chrome) or `chromium` (Playwright's own, set in the Dockerfile).

> **Assumed (A45):** ffmpeg is found through `CONTENT0_FFMPEG_PATH`, else `PATH`, else the usual locations
> `/opt/homebrew/bin/ffmpeg`, `/usr/local/bin/ffmpeg`, `/usr/bin/ffmpeg`. When none exists, video is reported as
> unavailable in `GET /api/session` with the reason; image and carousel keep working.

### Other stack decisions

> **Assumed (A29):** knowledge search is BM25 computed in Python over the brand's chunks (terms stored per
> chunk), not SQLite FTS5 and not Postgres full-text search. One code path on both engines; brand corpora are
> small. Revisit above 20,000 chunks per brand.

> **Assumed (A36):** no agent framework. The pipelines are fixed, bounded sequences with batch fan-out; plain
> `asyncio` is simpler to test and has no hidden state (`agent.md`).

> **Assumed (A37):** one model, `CONTENT0_LLM_MODEL`, for every step; `CONTENT0_LLM_MODEL_FAST` (optional,
> defaults to the main model) is used for short structured steps (plan, review). The slug is validated by
> `uv run python -m content0.llm.check` in the scaffold gate.

> **Assumed (A38):** the server listens on port 8010 (`CONTENT0_PORT`), host `127.0.0.1` (`CONTENT0_HOST`).

> **Assumed (A01):** the developer-mode tenant defaults to `local` (`CONTENT0_DEFAULT_TENANT`). No real tenant's
> slug is a default anywhere.

> **Assumed (A35):** job modes are `thread` (in-process worker pool; the default and the local mode), `inline`
> (tests) and `cloud_tasks` (production, Phase 5), the same three as scraper0.

> **Assumed (A34):** live progress is polling `GET /api/jobs/{id}` once a second, not SSE. In production a job
> runs in another request (Cloud Tasks), so progress has to come from the job row anyway; polling works through
> any proxy.

### Dependencies (`pyproject.toml`)

Main: `fastapi>=0.115`, `uvicorn[standard]>=0.30`, `sqlalchemy>=2.0`, `alembic>=1.13`, `psycopg[binary]>=3.2`,
`pydantic>=2.7`, `pydantic-settings>=2.3`, `structlog>=24.1`, `httpx>=0.27`, `jinja2>=3.1`,
`python-multipart>=0.0.9`, `playwright>=1.45`, `pillow>=10.4`, `fonttools>=4.53`, `pypdf>=5.0`,
`cryptography>=42`, `tzdata>=2024.1`.
Dev group: `pytest>=8.2`, `pytest-timeout>=2.3`, `ruff>=0.6`.
`requires-python = ">=3.12,<3.13"`; build `hatchling`, `packages = ["src/content0"]`;
`[project.scripts] content0 = "content0.cli:main"`; `[tool.uv] default-groups = ["dev"]`. `uv.lock` committed.

## Layout

```
.python-version                  # 3.12
.tool-versions                   # nodejs 22.16.0
pyproject.toml  uv.lock  alembic.ini        # script_location = migrations
.env.example                     # every CONTENT0_* variable below; .env is gitignored and never opened by tools
.gitignore                       # .env, .venv/, data/, frontend/node_modules/, frontend/dist/, __pycache__/
README.md
Dockerfile                       # Phase 5
spec/                            # this spec (brief.md and reference/ are inputs, never edited)
data/                            # runtime only, gitignored
  content0.db                    # the OLD app's database: never opened, never modified
  local/content0.sqlite3         # new default database
  local/files/<tenant>/...       # new default file store
migrations/
  env.py  script.py.mako
  versions/0001_baseline.py      # every Phase 1 table (data.md); later phases add 0002, 0003, ...
  versions/0002_phase2.py        # every Phase 2 table and the post columns (data.md › Phase 2 tables)
src/content0/
  __init__.py                    # __version__
  __main__.py                    # python -m content0 == content0 serve
  cli.py                         # serve | migrate | check-llm | gen-secret-key
  config.py                      # Settings, get_settings(), reset_settings()
  logging.py                     # structlog setup, request_id / tenant / job_id context
  ids.py  clock.py  errors.py    # new_id(prefix); utc_now(); AppError hierarchy
  deps.py                        # Deps (settings, llm, engine, files, providers), get_deps(), reset_deps()
  channels.py                    # platform facts: caption limits, hashtag limits, media limits per channel
  contracts/
    design_system.py             # DesignSystem and sub-models, fixed vocabularies (agent.md)
    brand.py                     # BrandProfile, ProvenanceEntry, BrandBundle, FontRef, LogoRef, ProposalData
    specs.py                     # ImageSpec, SlideSpec, CarouselSpec, VideoSpec, Visual union
    render.py                    # DomReport, RenderedStill, RenderedVideo, MotionCheck, Renderer protocols
    preflight.py                 # PreflightReport, RuleResult, PreflightContext
    production.py                # PostRequest, Direction, Plan, CaptionDraft, ProductionResult, RefineRequest
    jobs.py                      # JobKind, StepDef, StepState, JobView
    api.py                       # every HTTP request and response body of Phase 1 (api.md)
    calendar.py planning.py review.py properties.py memory.py   # Phase 2 shapes (api.md › Phase 2)
  tenancy/
    context.py                   # Actor, TenantContext, Role, require_role
    deps.py                      # get_ctx, require_viewer / require_editor / require_admin
    settings.py                  # Phase 2: tenant time zone and weekly run, week arithmetic
  db/
    base.py                      # Base, TenantOwned mixin, JSON column type
    engine.py                    # get_engine(), reset_engine(), SQLite pragmas
    session.py                   # tenant_session(ctx)  <- the isolation point
    system.py                    # system_session(): tenant table, job claiming, web sessions only
    models.py                    # all ORM models (data.md)
    revision.py                  # current_revision(), head_revision(), is_at_head()
  storage/
    files.py                     # FileStore protocol, LocalFileStore, StoredFile
    gcs.py                       # Phase 5
  llm/
    client.py                    # LLMClient protocol, LLMReply, CallContext, Usage, LLMError hierarchy
    openai_compat.py             # OpenAICompatClient
    json_tools.py                # parse_json, chat_json (repair retry, truncation detection)
    ledger.py                    # records llm_call rows
    check.py                     # python -m content0.llm.check
  jobs/
    runner.py                    # submit, dispatch, run_job, cancel, fail_stale_jobs
    reporter.py                  # StepReporter
    registry.py                  # JobKind -> "module:function" (lazy import)
    schedule.py                  # Phase 2: tick() for the weekly batch, daily property read, weekly learning
    cloud_tasks.py               # Phase 5
  providers/
    base.py                      # ContextSourceProvider, ConnectionProvider, ActivityProvider, Publisher, PerformanceSource
    registry.py                  # Providers: which implementation serves which kind for this deployment
    standalone.py                # paste / upload / url / website sources
    not_connected.py             # the clean "needs a Zer0 connection" sources; NoPublisher, NoPerformanceSource
    zer0/                        # Phase 3: token exchange, Drive, Figma, agent calls
  fonts/
    catalog.py                   # bundled catalogue, font file inspection
    bundled/manifest.json
    bundled/<Family>/*.ttf + OFL.txt        # Montserrat, Inter, Poppins, Source Sans 3, Lora, Playfair Display
  design/
    validate.py                  # validate_design_system(...)
    color.py                     # hex parsing, contrast, readable_on, colour distance
    defaults.py                  # the neutral starter design system (no brand values)
  brands/
    service.py                   # brands, versions, readiness
    sources.py                   # create and ingest sources
    website.py                   # same-site crawl, colour and font harvest
    textio.py                    # html_to_text, pdf_to_text, file_to_text, safe_fetch (ported from app/sources.py)
    knowledge.py                 # chunking, terms, BM25 search (ported from app/db.py)
    assets.py                    # fonts and logos, SVG sanitising
    extract.py                   # extract_brand(...) pipeline
    provenance.py                # quote verification, merge with manual edits
    jobs.py                      # handle_brand_extract
  render/
    engine.py                    # RenderEngine, RenderSession
    document.py                  # build_document(bundle, slides, size, mode) -> HTML
    visuals.py                   # per visual type: view-model building from a Visual spec
    templates/                   # base.html.j2, anatomy.html.j2, visuals/<type>.html.j2, render.css.j2
    js/fit.js  js/collect.js     # in-page fitting and DOM report
    video.py                     # timeline, frame stepping, scene holds
    motion.py                    # validate_motion_css, preset_motion, check_motion
    export.py                    # ffmpeg MP4 / GIF, carousel PDF
  preflight/
    runner.py                    # run_preflight(...)
    spec_check.py                # check_spec(...): brand rules a spec breaks, before rendering
    rules/                       # one module per rule family (canvas, margins, fonts, colours, copy, anatomy, data)
  agent/
    pipeline.py                  # run_production(...)
    refine.py                    # run_refine(...), rerender(...)
    state.py                     # ProductionState, PostState
    batching.py                  # batches, gather_limited, with_split_retry (ported from app/agent.py)
    steps/                       # context.py plan.py draft.py review.py design.py motion.py fix.py persist.py
    prompt_loader.py
    jobs.py                      # handle_produce_post, handle_refine_post, handle_render_post
    planning/                    # Phase 2 (P2-B): service.py jobs.py and the weekly_batch steps
    learning/                    # Phase 2 (P2-E): notes.py (what production reads) service.py jobs.py
  calendar/                      # Phase 2 (P2-A): slots.py ideas.py, themes, cadence
  review/                        # Phase 2 (P2-C): notify.py, comments, queue, bulk approve
  properties/                    # Phase 2 (P2-D): context.py coverage.py service.py jobs.py, reading, history, index
  prompts/
    brand/*.md                   # profile, tokens, rules, repair
    production/*.md              # system, plan, draft, review, design_image, design_carousel, design_video, motion, motion_fix, design_fix, refine_caption, refine_design
    planning/*.md  repurpose/*.md  learning/*.md   # Phase 2: candidates; atomise, gaps; learn
  posts/
    service.py                   # create, edit captions and specs, select option, delete
    status.py                    # transitions and role rules
    revisions.py                 # record_revision, restore_revision
    library.py                   # list and filter
    pack.py                      # build_pack, build_pack_zip: the ready-to-post pack of an approved post
    origin.py                    # Phase 2: link a post to its slot, idea and property item
  api/
    app.py                       # create_app(): logging, middleware, handlers, routers, SPA
    envelope.py  errors.py  spa.py
    routes/                      # health.py session.py jobs.py files.py brands.py sources.py brand_assets.py
                                 # extraction.py posts.py references.py usage.py
                                 # Phase 2: calendar.py ideas.py weekly_batches.py review.py notifications.py
                                 # properties.py memory.py
  mcp/                           # Phase 3
  publishing/                    # Phase 4: schedule, due tick, ready-to-post, mark published, hand-off to Publisher
  performance/                   # Phase 4: manual entry, CSV import, PerformanceSource pull, snapshots, aggregates
frontend/
  package.json  package-lock.json  tsconfig.json  vite.config.ts  eslint.config.js  index.html
  src/
    main.tsx
    app/        router.tsx  shell.tsx  query.ts  session.tsx
    api/        client.ts  types.ts  jobs.ts
    ui/         Button, Field, Dialog, ConfirmDialog, Toast, Tabs, Badge, Spinner, EmptyState, StepProgress, StubPage
    features/   setup/  brands/  create/  posts/  library/  stubs/
                calendar/  review/  properties/  brands/memory/  posts/review/      # Phase 2
    styles/     index.css
tests/
  conftest.py                    # env isolation, throwaway database, tenant fixtures, fake LLM fixture
  fakes/                         # fake_llm.py, fake_renderer.py, fake_issuer.py (Phase 3), fake_publisher.py (Phase 4)
  support/                       # oracle.py (independent checks derived from the guidelines document)
  fixtures/smalltech/            # guidelines copy, logo-light.svg, logo-dark.svg, recorded LLM replies, sample specs
  unit/  integration/  live/  e2e/ui_smoke.py
scripts/
  boot_check.py  contact_sheet.py
deploy/                          # Phase 5: deploy.sh, docs
legacy/                          # the old app/ and its tests, parked by the scaffold, deleted at the end of Phase 1
```

> **Assumed (A31):** the scaffold moves `app/`, `tests/test_app.py`, `tests/ui_smoke.py` and the old
> `tests/conftest.py` to `legacy/` (not packaged, not collected by pytest, not linted, not reachable from any
> documented command). It is the porting reference during Phase 1. The last Phase 1 slice deletes `legacy/` once
> the replacement passes the gate, and the gate asserts `app/` and `legacy/` are gone.

> **Assumed (A32):** the old database `data/content0.db` is left behind: no migration, never opened. The new
> default is `data/local/content0.sqlite3`. `Settings` refuses a `CONTENT0_DATABASE_URL` whose file is
> `data/content0.db`, and tests assert the file's size and modification time are unchanged by a full run.

## Settings

All settings are `CONTENT0_<NAME>` (agent standard §5), declared once in `config.py` by the scaffold, including
those of later phases, so no later slice edits `config.py`. `.env` at the repo root, resolved absolutely.
Enum-like values are read through properties that strip inline `# comments` and whitespace.

| Variable | Default | Meaning |
|---|---|---|
| `CONTENT0_ENV` | `local` | `local`, `test`, `staging`, `production` |
| `CONTENT0_HOST` / `CONTENT0_PORT` | `127.0.0.1` / `8010` | bind address |
| `CONTENT0_PUBLIC_URL` | `http://127.0.0.1:8010` | base of every link the agent gives out |
| `CONTENT0_VERSION` | `dev` | deployed commit, shown by `/health` |
| `CONTENT0_LOG_FORMAT` / `CONTENT0_LOG_LEVEL` | `console` locally, `json` otherwise / `INFO` | |
| `CONTENT0_DATABASE_URL` | `sqlite:///<repo>/data/local/content0.sqlite3` | Postgres in production: `postgresql+psycopg://…` |
| `CONTENT0_TEST_DATABASE_URL` | unset | read only by `tests/conftest.py`; when set the suite runs on that server |
| `CONTENT0_AUTO_MIGRATE` | `true` | run `alembic upgrade head` at start |
| `CONTENT0_DB_POOL_SIZE` / `CONTENT0_DB_MAX_OVERFLOW` | `2` / `1` | Postgres pool |
| `CONTENT0_FILES_BACKEND` | `local` | `local` or `gcs` (Phase 5) |
| `CONTENT0_FILES_DIR` | `<repo>/data/local/files` | root of the local file store |
| `CONTENT0_FILES_BUCKET` | unset | GCS bucket (Phase 5) |
| `CONTENT0_DEFAULT_TENANT` | `local` | the one tenant of developer mode |
| `CONTENT0_LLM_BASE_URL` / `CONTENT0_LLM_API_KEY` / `CONTENT0_LLM_MODEL` | unset | OpenAI-compatible router0 |
| `CONTENT0_LLM_MODEL_FAST` | = `CONTENT0_LLM_MODEL` | model for short structured steps |
| `CONTENT0_LLM_MAX_TOKENS` | `8000` | output cap sent on every call |
| `CONTENT0_LLM_TIMEOUT_S` / `CONTENT0_LLM_MAX_RETRIES` | `240` / `3` | |
| `CONTENT0_LLM_PARALLEL` | `3` | concurrent LLM calls per job |
| `CONTENT0_JOB_MODE` | `thread` | `thread`, `inline`, `cloud_tasks` |
| `CONTENT0_JOB_WORKERS` | `2` | worker threads in `thread` mode |
| `CONTENT0_BROWSER_CHANNEL` | `chrome` | `chrome` or `chromium` |
| `CONTENT0_RENDER_TIMEOUT_S` | `30` | per page load or capture step |
| `CONTENT0_FFMPEG_PATH` | unset | explicit ffmpeg binary |
| `CONTENT0_VIDEO_FPS` / `CONTENT0_VIDEO_MAX_SECONDS` | `30` / `20` | |
| `CONTENT0_GIF_WIDTH` / `CONTENT0_GIF_FPS` | `540` / `15` | |
| `CONTENT0_MOTION_FIX_ATTEMPTS` | `2` | fix rounds for motion CSS |
| `CONTENT0_DESIGN_FIX_ROUNDS` | `1` | design rounds after a failed preflight |
| `CONTENT0_MAX_UPLOAD_MB` | `20` | any single upload |
| `CONTENT0_FETCH_MAX_PAGES` | `8` | pages read from one website source |
| `CONTENT0_ZER0_ISSUER` / `CONTENT0_ZER0_CLIENT_ID` / `CONTENT0_ZER0_CLIENT_SECRET` | unset / `content0` / unset | sign-in and token exchange (Phase 3) |
| `CONTENT0_ZER0_TENANTS` | = default tenant | comma list of Zer0 tenant slugs served, or `*` |
| `CONTENT0_MCP_TOKEN` | unset | bearer token Zer0 uses for `/mcp`; unset = MCP off |
| `CONTENT0_REQUIRE_IDENTITY` | `true` | refuse MCP calls without a valid `X-Zer0-Identity` |
| `CONTENT0_SECRET_KEY` | unset | Fernet key for stored delegations; required outside `local` and `test` |
| `CONTENT0_SESSION_HOURS` / `CONTENT0_COOKIE_SECURE` | `12` / `false` | web session |
| `CONTENT0_INTERNAL_TOKEN` | unset | bearer for `/internal/*` (Cloud Tasks, scheduler) |
| `CONTENT0_CLOUD_TASKS_QUEUE` | unset | Phase 5 |
| `CONTENT0_AGENT_URLS` | unset | Phase 3: `tools0=https://…/mcp;sales0=https://…/mcp` |
| `CONTENT0_AGENT_TOKEN_<NAME>` | unset | Phase 3: content0's bearer token on that agent's MCP server |
| `CONTENT0_PUBLISHER` | `zernio` | which `Publisher` implementation the registry installs (A223): `zernio` ("not connected" until a key exists), `none` (people post from the pack), `linkedin` (dormant, A221) |
| `CONTENT0_PERFORMANCE_SOURCE` | `none` | which `PerformanceSource` implementation the registry installs: `none` (numbers are typed in or imported) or Zernio when a key exists |
| `CONTENT0_ZERNIO_API_KEY` | empty | deployment-wide Zernio key (secret store); a tenant's own key, stored encrypted, takes precedence |
| `CONTENT0_AYRSHARE_API_KEY` | empty | placeholder for the fallback provider; no Ayrshare provider is built |

Start-up checks (fail loudly, naming the variable, never echoing a value):

- `CONTENT0_ENV` not in (`local`, `test`) and any of `ZER0_ISSUER`, `ZER0_CLIENT_SECRET`, `SECRET_KEY` missing:
  refuse to start.
- `CONTENT0_ENV=local` with no issuer and a non-loopback `CONTENT0_HOST`: refuse to start (developer mode is
  only for a developer machine).
- Database not at the Alembic head and `AUTO_MIGRATE` off: refuse to start.
- `CONTENT0_PUBLISHER` or `CONTENT0_PERFORMANCE_SOURCE` naming an implementation the registry does not have:
  refuse to start, listing the known values.
- Missing `CONTENT0_LLM_*`: the server starts; `GET /api/session` reports `llm_configured: false`, every LLM job
  fails at once with code `llm_not_configured` and the hint "Set CONTENT0_LLM_BASE_URL, CONTENT0_LLM_API_KEY and
  CONTENT0_LLM_MODEL in .env". Settings are read at start; a changed `.env` needs a restart.

`GET /health` (public, no login, cheap): `{"status": "ok", "version": "<CONTENT0_VERSION or dev>"}`; `status`
is `error` with HTTP 503 when `SELECT 1` fails.

## Tenancy

A tenant is a Zer0 tenant slug (`[a-z0-9][a-z0-9-]{1,30}`). Every row that belongs to a tenant has a `tenant`
column; every stored file lives under `<tenant>/`.

### The context

```python
# tenancy/context.py
Role = Literal["viewer", "editor", "admin"]
ROLE_ORDER = {"viewer": 1, "editor": 2, "admin": 3}

@dataclass(frozen=True)
class Actor:
    sub: str            # Zer0 user id; "dev" in developer mode; "system" for scheduled jobs
    email: str
    name: str

@dataclass(frozen=True)
class TenantContext:
    tenant: str
    actor: Actor
    role: Role
    source: Literal["dev", "web", "mcp", "job"]

def require_role(ctx: TenantContext, minimum: Role) -> None   # raises Forbidden(code="forbidden")
```

Nothing below the API layer reads the tenant from anywhere else: every service, repository, file and job
function takes `ctx` as its first argument.

### How the tenant is resolved

| Entry | Resolution |
|---|---|
| Web request, developer mode | `tenancy/deps.get_ctx` returns tenant `CONTENT0_DEFAULT_TENANT`, actor `dev`, role `admin`, source `dev`. No header or query parameter can change it. |
| Web request, Zer0 mode (Phase 3) | The sealed session cookie `content0_session` (Fernet, key derived from `CONTENT0_SECRET_KEY`) carries tenant, actor and role from the verified ID token; there is no session table (A160). No valid session: 401 with `login_url`. |
| MCP call (Phase 3) | Bearer `CONTENT0_MCP_TOKEN` authenticates Zer0; `X-Zer0-Identity` is verified (RS256, `iss`, `aud=content0`, `exp`/`iat`, `typ`); `tenant` must be in `CONTENT0_ZER0_TENANTS`; the context is built from its claims, source `mcp`. |
| Background job | The `job` row carries `tenant`, `created_by_*` and the role at submit time. `run_job` builds the context from the row (source `job`) and passes it to the handler. Scheduled work lists tenants through `system_session()` and submits one job per tenant with actor `system`, role `editor`. |

> **Assumed (A41):** developer mode (no login) is on only when `CONTENT0_ENV` is `local` or `test`, no issuer is
> set and the host is loopback.

> **Assumed (A42):** content0 is multi-tenant in one deployment. It accepts verified Zer0 tokens whose `tenant`
> is listed in `CONTENT0_ZER0_TENANTS` (`*` = any). The content0 tenant is the Zer0 slug, unchanged.

### The isolation rule, enforced in one place

`db/session.py` is the only way application code gets a session:

```python
@contextmanager
def tenant_session(ctx: TenantContext) -> Iterator[Session]: ...
```

It returns a session bound to `ctx.tenant` with two hooks, both defined in that module:

1. `do_orm_execute`: every ORM `SELECT`, `UPDATE` and `DELETE` gets
   `with_loader_criteria(TenantOwned, lambda cls: cls.tenant == tenant, include_aliases=True)`. Lazy loads and
   relationship loads included. A query cannot opt out.
2. `before_flush`: every new `TenantOwned` object gets `tenant = ctx.tenant`; an object that already carries a
   different tenant, or a dirty object whose `tenant` changed, raises `TenantViolation` and the flush is aborted.

Rules that keep it one place:

- Every model except `Tenant` inherits `TenantOwned` (`tenant: str`, not null, indexed, first column of every
  composite index and unique constraint).
- `Session`, `sessionmaker`, `get_engine` and `sqlalchemy.text` are imported only inside `content0/db/`,
  `migrations/` and `jobs/runner.py` (job claiming). A unit test greps the source tree and fails on any other
  import (type-only imports under `TYPE_CHECKING` are allowed).
- `system_session()` (no tenant filter) is used only for: creating the `tenant` row and reading or writing its
  `settings` (Phase 2, through `tenancy/settings.py`), listing tenants for scheduled work, claiming queued jobs,
  stale job recovery, the web-session lookup and the health probe. The same grep test pins its callers.
- Ids are unguessable (`new_id(prefix)`: prefix plus 20 random base32 characters), but isolation never depends on
  that: a lookup of another tenant's id returns nothing and the API answers 404.

> **Assumed (A33):** isolation is enforced in the ORM session, not with Postgres row-level security, so it
> behaves identically on SQLite and Postgres and is covered by the same tests. RLS can be added later as a
> second layer.

### Files

```python
# storage/files.py
class StoredFile(BaseModel): id: str; kind: str; mime: str; bytes: int; sha256: str; width: int | None; height: int | None
class FileStore(Protocol):
    def put(self, ctx: TenantContext, *, kind: FileKind, data: bytes, ext: str, mime: str,
            brand_id: str | None = None, meta: dict | None = None) -> StoredFile   # writes the asset_file row too
    def read(self, ctx: TenantContext, file_id: str) -> bytes                       # FileNotFound for other tenants
    def open_path(self, ctx: TenantContext, file_id: str) -> Path                   # local backend; for ffmpeg and Range
    def delete(self, ctx: TenantContext, file_id: str) -> None
```

The storage key is always `"{ctx.tenant}/{kind}/{file_id}.{ext}"`. The key is built only inside `FileStore`;
callers hold file ids, never paths. `read`, `open_path` and `delete` look the row up through `tenant_session(ctx)`
and also verify the key starts with `ctx.tenant + "/"`. `GET /api/files/{file_id}` is the only route that serves
stored bytes.

### Tests that prove isolation (two tenants, `alpha` and `beta`)

- Layer: rows created as `alpha` are invisible to `beta` through `get`, filtered queries, joins, relationship
  loads, bulk `UPDATE` and `DELETE`; inserting with a foreign tenant raises `TenantViolation`.
- Files: `beta` cannot read, open or delete an `alpha` file id; keys on disk start with the right tenant.
- HTTP: with `get_ctx` overridden to `alpha` then `beta` (FastAPI `dependency_overrides`, tests only), a
  parametrised test walks every registered route with `alpha` resource ids as `beta` and expects 404 (never 403,
  never data); list routes return only own rows.
- Jobs: a job submitted by `alpha` runs with an `alpha` context and writes only `alpha` rows and files; search and
  examples used in prompts never include `beta` text (asserted on the fake LLM's recorded prompts).
- Guard: the grep test above.

### Local developer mode

No login. One tenant from `CONTENT0_DEFAULT_TENANT`. Every data path is still tenant-scoped: the same
`tenant_session`, the same `<tenant>/` file prefix, the same job context. The `tenant` row is created on first
use. The web app shows "Developer mode · tenant `<slug>`" in the shell.

## Roles

Roles are Zer0's, in order `viewer < editor < admin`. The content head is the admin. One person may hold all
(admin includes the others).

| Action | viewer | editor | admin |
|---|---|---|---|
| Read brands, posts, assets, calendar, library, performance | yes | yes | yes |
| Add sources, run extraction, edit a proposal | | yes | yes |
| Save a brand version, upload fonts and logos, restore a version, archive a brand | | | yes |
| Create, edit, refine, re-render posts; submit for review | | yes | yes |
| Approve, request changes, override a failed preflight with a reason | | | yes |
| Calendar themes and cadence, curate the weekly batch (Phase 2) | | | yes |
| Add ideas to the backlog (Phase 2) | | yes | yes |
| Read and download the ready-to-post pack of an approved post | yes | yes | yes |
| Schedule, mark as published, enter or import performance numbers (Phase 4) | | yes | yes |
| Connections (Phase 3), channel accounts and their posting mode (Phase 4) | | | yes |

Routes declare their minimum role with the `require_viewer` / `require_editor` / `require_admin` dependencies;
MCP write tools need `editor` or above (agent standard §3). A refused web call is 403 `forbidden`.

## Dependence and independence

content0 is complete on its own. Zer0 makes setup faster and keeps things fresh. The core never knows where
data came from: it talks to these interfaces (`providers/base.py`), and `providers/registry.py` picks the
implementation per deployment and tenant.

```python
class ConnectionState(BaseModel):
    state: Literal["connected", "not_connected", "unavailable"]
    reason: str                      # plain sentence for the UI
    action_url: str | None = None    # where an admin can connect it (a Zer0 page), when known

class SourceContent(BaseModel):
    title: str; text: str; content_hash: str
    harvest: dict = {}               # optional structured finds: {"colors": [...], "font_families": [...]}
    fetched_at: datetime

class ContextSourceProvider(Protocol):        # brand sources, references, properties
    kinds: frozenset[str]                     # e.g. {"paste", "upload", "url", "website"}
    def state(self, ctx: TenantContext) -> ConnectionState
    async def fetch(self, ctx: TenantContext, source: SourceRef) -> SourceContent   # raises SourceError(code, message)

class ConnectionProvider(Protocol):           # short-lived tokens borrowed for an external system
    def state(self, ctx: TenantContext, target: str) -> ConnectionState
    async def access_token(self, ctx: TenantContext, target: str, scopes: list[str]) -> BorrowedToken

class ActivityProvider(Protocol):             # Phase 3: company activity through Zer0's agents
    def state(self, ctx: TenantContext) -> ConnectionState
    async def recent(self, ctx: TenantContext, since: datetime, limit: int) -> list[ActivityItem]

# --- the two hand-off points for publishing and performance (used from Phase 4) ---

class PublishRequest(BaseModel):
    publication_id: str
    post_id: str
    account: str | None              # the channel account's handle or page address, as the admin entered it
    pack: ChannelPack                # api.md: channel, caption, hashtags, files in posting order (file ids)
    idempotency_key: str             # stable per publication; the same key must never produce a second post

class PublishResult(BaseModel):
    status: Literal["published", "failed"]
    url: str | None = None           # the live link, required when published
    external_id: str | None = None
    published_at: datetime | None = None
    error: ErrorInfo | None = None   # required when failed
    retryable: bool = False

class PublishedRef(BaseModel): publication_id: str; channel: Channel; url: str; published_at: datetime

class MetricReading(BaseModel):      # any number may be absent
    publication_id: str; captured_at: datetime
    impressions: int | None = None; reactions: int | None = None; comments: int | None = None
    shares: int | None = None; clicks: int | None = None; follows: int | None = None

class Publisher(Protocol):                    # ONE interface for every channel
    key: str                                  # "none" here; the value of CONTENT0_PUBLISHER
    def state(self, ctx: TenantContext) -> ConnectionState
    async def publish(self, ctx: TenantContext, request: PublishRequest) -> PublishResult

class PerformanceSource(Protocol):            # ONE interface for every channel
    key: str                                  # "none" here; the value of CONTENT0_PERFORMANCE_SOURCE
    def state(self, ctx: TenantContext) -> ConnectionState
    async def fetch(self, ctx: TenantContext, refs: list[PublishedRef]) -> list[MetricReading]
```

`Providers` (the registry object in `Deps`) exposes exactly one `publisher` and one `performance` attribute.

### Publishing and performance: through a posting service, no network APIs of our own

content0 contains no client of its own for the API of LinkedIn, X, Instagram or any other network and borrows
no network connection from Zer0 (A52, A60). Posting and reading go through the posting service Zernio (A222-A229,
`integrations/zernio.md`), with Ayrshare as the fallback provider behind the same interface. The LinkedIn page
publisher (A208) stays in the code, dormant (A221). The channels are content targets only: `channels.py` knows their
caption, hashtag and media limits and the design system knows their sizes. Everything that leaves content0
leaves as a **ready-to-post pack** (`posts/pack.py`, `api.md` › Ready-to-post pack), which is also the one
payload of the `Publisher` interface.

| Implementation | Where | `state()` | Behaviour |
|---|---|---|---|
| `NoPublisher` (`key = "none"`) | `providers/not_connected.py`, scaffold | `not_connected`, reason "No publisher is connected. Post from the ready-to-post pack and mark the post as published." | `publish` is never called by the core while the state is not `connected`; if called it returns `failed`, `retryable=False`, code `publisher_not_connected` |
| `NoPerformanceSource` (`key = "none"`) | `providers/not_connected.py`, scaffold | `not_connected`, reason "No performance source is connected. Type the numbers in or import a CSV." | `fetch` returns an empty list |
| `FakePublisher`, `FakePerformanceSource` | `tests/fakes/fake_publisher.py`, Phase 4 | `connected` (switchable) | In-process stand-ins installed through `reset_deps`: they record every request they were handed and answer from a script (published with a link; a retryable failure n times, then published; a permanent failure; fixed readings). They speak no network protocol. Never importable from `src/` |
| Zernio (`key = "zernio"`, the default) | `providers/posting/`, SMA-253 | `connected` once a key exists (`CONTENT0_ZERNIO_API_KEY` deployment-wide, or the tenant's key stored encrypted); otherwise `not_connected` | Implements both protocols: posts the pack (text, images, PDF document carousels, video) now or scheduled, edits and deletes, takes the result by webhook; reads every page post, including ones not made through it, with per-post numbers as `MetricReading`s. All Zernio calls live in one module (A228) |
| Ayrshare | not built | | The fallback provider behind the same protocols; `CONTENT0_AYRSHARE_API_KEY` is a placeholder. Adding it is one module and one registry value; nothing in the core changes |
| scraper0 (Linear SMA-187) | not built | | Not the posting or reading route. Its `recent_activity` action is at most an optional extra reader |

Rules for the core (Phase 4, `publishing/` and `performance/`):

- The core asks `publisher.state(ctx)` and never branches on `publisher.key` or on the channel.
- A due publication is handed to the publisher only when its state is `connected` and the channel account's
  mode is `publisher`; otherwise it becomes `ready_to_post` and waits for a person (A61).
- One hand-off per publication with its `idempotency_key`. A `failed` result with `retryable=True` is retried
  up to 3 times with growing waits, with the same key; then the publication is `failed` with the reason and can
  be retried or switched to `ready_to_post`.
- Numbers from every origin (typed, CSV, `PerformanceSource`) are stored as the same snapshot rows with their
  origin; aggregates never depend on the origin.

| Need | Standalone implementation (always present) | Zer0-backed implementation |
|---|---|---|
| Documents | paste, upload (PDF, TXT, MD), URL, website crawl | Google Drive / Docs through a borrowed Google token (Phase 3) |
| Design files | upload of exported guidelines; manual entry | Figma: text of chosen frames through tools0 (Phase 3); styles and variables through a lent Figma token (Phase 5) |
| Sign-in, tenants, roles | developer mode on a developer machine only | Zer0 OIDC and `X-Zer0-Identity` (Phase 3) |
| Company activity | ideas people add by hand | delegated calls to other agents (Phase 3) |
| Publishing | ready-to-post pack with copy and download (Phase 1); schedule, "ready to post", mark as published with the live link (Phase 4); `NoPublisher` | none. Zer0 lends no network connections; posting goes through Zernio behind `Publisher` (Ayrshare as fallback) |
| Performance | manual entry and CSV import (Phase 4); `NoPerformanceSource` | none; Zernio behind `PerformanceSource` |

"Not connected" is a state, not an error. "No publisher connected" is the state until a Zernio key exists, shown
with what to do (post from the pack). In Phase 1 the `google_doc` and `figma` source kinds exist and are
served by `providers/not_connected.py`: adding such a source stores it with status `needs_connection`, the UI
shows "Needs a Zer0 connection" with what to do instead (paste, upload or export), extraction skips it with a
visible note, and nothing fails. `GET /api/session` lists the state of every connection (Google and Figma;
from Phase 4 also the publisher and the performance source) so the UI never guesses.

## Internal interfaces (binding between slices)

Signatures below are contracts. The scaffold lands them (as complete code where marked "scaffold", otherwise as
stubs raising `NotImplementedError`); each Phase 1 slice fills in only its own modules.

### LLM port (scaffold, complete)

```python
# llm/client.py
class CallContext(BaseModel): tenant: str; job_id: str | None; purpose: str      # purpose = step tag, e.g. "plan"
class LLMReply(BaseModel): text: str; finish_reason: str; model: str; prompt_tokens: int; completion_tokens: int; latency_ms: int
class Usage: llm_calls: int; prompt_tokens: int; completion_tokens: int; def add(self, reply: LLMReply) -> None
class LLMError(AppError)            # code, message, hint
class LLMNotConfigured(LLMError)    # "llm_not_configured"
class LLMAuthError(LLMError)        # 401 / 403, no retry, "llm_auth"
class LLMUnavailable(LLMError)      # timeout, 429, 5xx after retries, "llm_unavailable"
class LLMTruncated(LLMError)        # finish_reason == "length", "llm_truncated": the caller must split the work
class LLMInvalidOutput(LLMError)    # not valid JSON or wrong shape after one repair, "llm_invalid_output"
class LLMClient(Protocol):
    async def chat(self, messages: list[dict], *, ctx: CallContext, temperature: float = 0.7,
                   max_tokens: int | None = None, fast: bool = False) -> LLMReply

# llm/json_tools.py
def parse_json(text: str) -> Any                       # fences stripped, first JSON value, strict=False
async def chat_json(llm: LLMClient, messages: list[dict], *, ctx: CallContext, usage: Usage,
                    temperature: float = 0.7, fast: bool = False, schema: type[BaseModel] | None = None) -> Any
```

`OpenAICompatClient` posts `{model, messages, temperature, max_tokens}` to `{base}/chat/completions`; drops
`max_tokens` for the rest of the process when the gateway rejects it (ported); retries 429, 5xx and timeouts with
back-off 1 s, 2 s, 4 s; writes one `llm_call` log line and one `llm_call` row per attempt. `chat_json` parses
tolerantly; on invalid JSON (or a `schema` validation error) it asks once more with the error appended; a reply
cut off at the output limit raises `LLMTruncated` without a repair attempt (asking again for the same oversized
reply cannot help).

### Jobs (scaffold, complete)

```python
# contracts/jobs.py
JobKind = Literal["brand_extract", "produce_post", "refine_post", "render_post",
                  "weekly_batch", "gap_ideas", "repurpose_item", "property_refresh", "learn_notes"]   # Phase 2
class StepDef(BaseModel): key: str; label: str; hint: str
class StepState(StepDef): status: Literal["pending", "running", "done", "skipped", "error"]; detail: str = ""; seconds: float | None = None

# jobs/runner.py
def submit(ctx: TenantContext, kind: JobKind, input: dict, *, subject: tuple[str, str] | None = None) -> str   # job id; then dispatch
def dispatch(job_id: str) -> None                 # thread pool | inline | Cloud Tasks
def run_job(job_id: str) -> None                  # atomic claim, context from the row, asyncio.run(handler)
def request_cancel(ctx: TenantContext, job_id: str) -> None
def fail_stale_jobs() -> int                      # running without a heartbeat for 10 minutes -> failed

# jobs/reporter.py
class StepReporter:
    usage: Usage
    def declare(self, steps: list[StepDef]) -> None
    def start(self, key: str) -> None
    def done(self, key: str, detail: str = "") -> None
    def skip(self, key: str, detail: str = "") -> None
    def note(self, key: str, detail: str) -> None           # update detail while running
    def cancelled(self) -> bool

# jobs/registry.py
JobHandler = Callable[[TenantContext, dict, StepReporter], Awaitable[dict]]         # (ctx, input) -> result
HANDLERS: dict[JobKind, str] = {
    "brand_extract": "content0.brands.jobs:handle_brand_extract",
    "produce_post":  "content0.agent.jobs:handle_produce_post",
    "refine_post":   "content0.agent.jobs:handle_refine_post",
    "render_post":   "content0.agent.jobs:handle_render_post",
    # Phase 2 (inputs and results: api.md › Phase 2 jobs)
    "weekly_batch":     "content0.agent.planning.jobs:handle_weekly_batch",
    "property_refresh": "content0.properties.jobs:handle_property_refresh",
    "repurpose_item":   "content0.properties.jobs:handle_repurpose_item",
    "gap_ideas":        "content0.properties.jobs:handle_gap_ideas",
    "learn_notes":      "content0.agent.learning.jobs:handle_learn_notes",
}
```

A handler that raises `AppError` ends the job `failed` with that code, message and hint; any other exception
ends it `failed` with code `internal_error` (logged with traceback, never returned). Steps still `running` are
marked `error`. In `thread` mode jobs left `running` by a previous process are failed at start with "The server
restarted during this run. Start it again."

### Brands (slices P1-A and P1-B)

```python
# contracts/brand.py
class FontRef(BaseModel): id: str; family: str; weight_min: int; weight_max: int; style: Literal["normal", "italic"]; file_id: str; source: Literal["bundled", "upload"]
class LogoRef(BaseModel): ground: Literal["light", "dark"]; file_id: str; format: Literal["svg", "png"]; width: int; height: int
class BrandBundle(BaseModel):            # everything the renderer, preflight and agent need about a brand
    brand_id: str; brand_name: str; version_id: str; version: int
    profile: BrandProfile; design: DesignSystem; fonts: list[FontRef]; logos: dict[str, LogoRef]
class ProposalData(BaseModel):
    profile: BrandProfile; design_system: DesignSystem; provenance: dict[str, ProvenanceEntry]
    issues: list[DesignIssue]; font_resolution: list[FontResolution]; unmapped: list[str]

# brands/service.py (P1-A)
def create_brand(ctx, name: str) -> BrandSummary
def get_brand(ctx, brand_id: str) -> BrandDetail
def save_version(ctx, brand_id: str, body: SaveVersionRequest) -> BrandDetail       # validates; attaches bundled fonts named in the design system
def load_bundle(ctx, brand_id: str, version_id: str | None = None) -> BrandBundle   # raises BrandNotReady(code="brand_not_ready", details=readiness)
def readiness(ctx, brand_id: str) -> Readiness

# brands/sources.py (P1-A)
def add_source(ctx, brand_id: str, body: SourceCreate, upload: UploadedFile | None = None) -> Source
async def ingest_pending(ctx, brand_id: str, providers: Providers, source_ids: list[str] | None = None) -> list[Source]
#   fetches and parses every pending source, stores text, chunks and harvest; never raises for one bad source

# brands/knowledge.py (P1-A)
#   KnowledgeHit(source_id: str, title: str, text: str, score: float)
def search(ctx, brand_id: str, query: str, k: int = 6) -> list[KnowledgeHit]        # BM25; [] when nothing matches
def overview(ctx, brand_id: str, k: int = 3) -> list[KnowledgeHit]                  # first chunk of the newest sources

# brands/extract.py (P1-B)
async def extract_brand(ctx, brand_id: str, *, llm: LLMClient, providers: Providers, report: StepReporter,
                        source_ids: list[str] | None = None) -> str                 # proposal id

# design/validate.py (scaffold, complete)
def validate_design_system(design: DesignSystem, *, fonts: list[FontRef], bundled_families: set[str],
                           logos: dict[str, LogoRef] | None = None) -> list[DesignIssue]
```

### Renderer (slice P1-C)

```python
# contracts/render.py
class Box(BaseModel): x: float; y: float; w: float; h: float
class TextLayer(BaseModel):
    part: str; text_role: str; text: str; scene: int = 0
    font_family: str; font_weight: int; font_loaded: bool; font_size_px: float
    letter_spacing_em: float; text_transform: str; color: str            # "#RRGGBB"
    highlight_runs: list[HighlightRun]                                    # text and colour of emphasised phrases
    box: Box; lines: int; overflow: bool
class ShapeLayer(BaseModel): part: str; role: str; fill: str | None; stroke: str | None; stroke_width: float; radius: float; box: Box; scene: int = 0
class ImageLayer(BaseModel): part: str; file_id: str; box: Box; natural_ratio: float; scene: int = 0
class DomReport(BaseModel):
    width: int; height: int; background: str; mode: str; size_key: str
    texts: list[TextLayer]; shapes: list[ShapeLayer]; images: list[ImageLayer]
    effects: list[str]                      # "gradient" | "shadow" | "outline" | "photo" found in computed styles
    blocked_requests: list[str]; console_errors: list[str]
class RenderedStill(BaseModel): png: bytes; html: str; dom: DomReport
class MotionIssue(BaseModel): kind: Literal["invalid_css", "console_error", "static", "final_state_differs", "timeout"]; message: str
class MotionCheck(BaseModel): ok: bool; issues: list[MotionIssue]
class RenderedVideo(BaseModel):
    html: str; frames_dir: Path; frame_count: int; fps: int; duration_ms: int
    scene_holds: list[RenderedStill]        # the fully composed frame of each scene
    check: MotionCheck; motion_source: Literal["llm", "preset"]

# render/engine.py
class RenderEngine:
    def __init__(self, settings: Settings, files: FileStore) -> None
    def open(self, ctx: TenantContext) -> AsyncContextManager["RenderSession"]       # one browser per session
class RenderSession:
    async def render_image(self, bundle: BrandBundle, spec: ImageSpec, size_key: str) -> RenderedStill
    async def render_carousel(self, bundle: BrandBundle, spec: CarouselSpec, size_key: str) -> list[RenderedStill]
    async def render_video(self, bundle: BrandBundle, spec: VideoSpec, size_key: str, *, workdir: Path) -> RenderedVideo
    #   uses spec.motion.css when present and valid, else the preset; never raises for bad motion CSS

# render/motion.py
def validate_motion_css(css: str, parts: list[str]) -> list[MotionIssue]     # allow-list of at-rules, selectors, properties
def preset_motion(spec: VideoSpec) -> str                                     # deterministic staggered reveal
def scene_outline(bundle: BrandBundle, spec: VideoSpec, size_key: str) -> list[SceneOutline]   # parts, items and start times for the motion prompt

# render/visuals.py
def sample_spec(bundle: BrandBundle, visual_type: str) -> ImageSpec          # neutral placeholder content for previews

# render/export.py
def ffmpeg_path(settings: Settings) -> Path | None
async def export_mp4(frames_dir: Path, fps: int, out: Path, *, pad_color: str) -> ExportInfo   # pads odd sizes by 1 px
async def export_gif(frames_dir: Path, fps: int, out: Path, *, width: int, gif_fps: int) -> ExportInfo
def build_pdf(pngs: list[bytes]) -> bytes
```

`RenderError(code="render_failed")` is raised only for a broken environment (browser will not start, missing
font file for a required family with policy `fail` raises `FontMissing(code="font_missing")`).

### Preflight (slice P1-D)

```python
# contracts/preflight.py
class PreflightContext(BaseModel):
    source_texts: list[str]          # captions, topic, direction notes, cited facts: where numbers may come from
    kind: Literal["image", "carousel_slide", "video_scene"]
    slide_index: int = 0
    padded: bool = False             # video exported with 1 px padding
class RuleResult(BaseModel):
    rule: str; label: str; status: Literal["pass", "fail", "warn", "skipped"]
    severity: Literal["fail", "warn"]; message: str; details: dict = {}
class PreflightReport(BaseModel): passed: bool; results: list[RuleResult]; checked_at: datetime
#   passed == no result with status "fail"

# preflight/runner.py
def run_preflight(bundle: BrandBundle, spec: SlideSpec, still: RenderedStill, context: PreflightContext) -> PreflightReport
def fixable_failures(report: PreflightReport) -> list[RuleResult]    # failures a copy change can fix

# preflight/spec_check.py  (before any render; same word, number and case logic as the rules)
class SpecViolation(BaseModel): rule: str; message: str; slide_index: int = 0
def check_spec(bundle: BrandBundle, spec: ImageSpec | CarouselSpec | VideoSpec, source_texts: list[str]) -> list[SpecViolation]
```

`run_preflight` is pure and deterministic: no LLM, no network, no browser. Every enabled rule of the design
system yields exactly one result; a rule that cannot be evaluated is `skipped` with the reason, never dropped.

### Agent (slice P1-E)

```python
# contracts/production.py
class PostRequest(BaseModel):          # one post to produce; the post row already exists
    post_id: str; brand_id: str; topic: str; channels: list[Channel]
    format: Literal["auto", "image", "carousel", "video"]; direction: Direction
class ErrorInfo(BaseModel): code: str; message: str; hint: str | None = None
class ProductionResult(BaseModel): post_ids: list[str]; failed: list[FailedPost]     # FailedPost(post_id, error: ErrorInfo)
class RefineRequest(BaseModel):        # = api.md RefineBody
    target: Literal["captions", "caption", "asset"]; channel: Channel | None; asset_id: str | None
    instruction: str; quick: str | None
class RefineResult(BaseModel): post_id: str; revision: int
#   Direction, Plan, Caption: the shapes of data.md and api.md

# agent/pipeline.py
async def run_production(ctx, requests: list[PostRequest], *, deps: Deps, report: StepReporter) -> ProductionResult
# agent/refine.py
async def run_refine(ctx, post_id: str, request: RefineRequest, *, deps: Deps, report: StepReporter) -> RefineResult
async def rerender(ctx, post_id: str, asset_id: str, *, deps: Deps, report: StepReporter) -> RefineResult   # no LLM
```

### Wiring (scaffold, complete)

```python
# deps.py
@dataclass
class Deps: settings: Settings; llm: LLMClient; engine: RenderEngine; files: FileStore; providers: Providers
def get_deps() -> Deps            # built once per process; routes and job handlers both use it
def reset_deps(deps: Deps | None = None) -> None     # tests install fakes here
```

Job inputs (the `input` JSON of a `job` row; the handler loads everything else through `ctx`):

| Kind | Input | Result |
|---|---|---|
| `brand_extract` | `{"brand_id": str, "source_ids": [str] \| null}` | `{"proposal_id": str}` |
| `produce_post` | `{"post_ids": [str]}` (each post row holds its topic, channels, format and direction) | `{"post_ids": [str], "failed": [{"post_id", "code", "message"}]}` |
| `refine_post` | `{"post_id": str, "request": RefineRequest}` | `{"post_id": str, "revision": int}` |
| `render_post` | `{"post_id": str, "asset_id": str \| null}` (null = every asset, used by restore) | `{"post_id": str, "revision": int}` |

A handler sets `post.job_id` to null when it ends, whatever the outcome.

### Posts (slice P1-F; `revisions.py` is scaffold, complete)

```python
# posts/service.py
def create_post(ctx, body: PostCreate) -> tuple[str, str]            # (post_id, job_id): row with status draft, then submit produce_post
def get_post(ctx, post_id: str) -> PostDetail
def set_caption(ctx, post_id: str, channel: Channel, text: str) -> PostDetail
def check_asset_spec(ctx, post_id: str, asset_id: str, body: AssetSpecUpdate) -> list[SpecViolation]   # brand rules it would break
def set_asset_spec(ctx, post_id: str, asset_id: str, body: AssetSpecUpdate) -> str    # schema-validates, saves, submits render_post
def select_asset(ctx, post_id: str, asset_id: str) -> PostDetail
# posts/status.py
def allowed_transitions(ctx, post) -> list[PostStatus]
def change_status(ctx, post_id: str, body: StatusChange) -> PostDetail
# posts/revisions.py
def record_revision(session: Session, ctx, post_id: str, kind: RevisionKind, summary: str) -> int   # snapshot of captions, specs, selected asset
def restore_revision(ctx, post_id: str, number: int) -> str           # restores captions and specs, submits render_post
# posts/library.py
def list_posts(ctx, filters: PostFilters) -> PostList
# posts/pack.py  (pure assembly from stored rows and files: no LLM, no render, nothing persisted)
def build_pack(ctx, post_id: str) -> PostPack                         # Conflict("pack_not_available") unless the post is approved
def build_pack_zip(ctx, post_id: str, channel: Channel | None, *, files: FileStore) -> tuple[str, bytes]   # (filename, zip bytes)
def extract_hashtags(text: str) -> list[str]                          # "#" + letters, digits, "_" ; in order; repeats dropped case-insensitively
```

`PostPack` and `ChannelPack` are defined in `api.md` › Ready-to-post pack and live in `contracts/api.py`
(scaffold). The zip is built in memory with the standard library; the layout is in `api.md`. `ChannelPack` is
the same object Phase 4 puts into a `PublishRequest`.

### Phase 2 (contracts slice P2-0; one owner per module)

The contracts slice lands every module named here. Those marked **complete** are finished code that other
slices call as they are; the others are placeholders with their final signature: a function another slice
reads returns an empty, valid value (so every consumer works before its owner lands, and production is exactly
as in Phase 1), and a function that starts work raises `NotBuilt` (code `not_built`, 501). Each owner replaces
the bodies of its own modules and keeps the signatures; nobody edits another slice's module or a Phase 1 agent
file.

```python
# --- shared, complete in P2-0 ------------------------------------------------------------------------------
# tenancy/settings.py   (tenant.settings is read and written only here, through db/system.py)
def get_tenant_settings(ctx) -> TenantSettings                       # {timezone, weekly_run}
def update_tenant_settings(ctx, update: CalendarSettingsUpdate) -> TenantSettings   # admin; unknown zone -> ValidationFailed
def calendar_settings(ctx) -> CalendarSettings
def tenant_zone(ctx) -> ZoneInfo                                     # UTC while unset (A63)
def local_now(ctx, now=None) -> datetime;  def local_today(ctx, now=None) -> date
def week_start_of(day: date) -> date                                 # the Monday (A49)
def coming_week(ctx, now=None) -> date                               # Monday of next week, tenant zone
def local_instant(zone, day: date, hhmm: str) -> datetime            # -> UTC
def local_parts(zone, instant: datetime) -> tuple[date, str]         # -> (date, "HH:MM")

# posts/service.py  (linking produced posts to their slot, idea and item)
@dataclass(frozen=True)
class NewPost: body: PostCreate; origin: PostOrigin | None = None; pillar: str | None = None
def create_linked_posts(ctx, items: list[NewPost], *, subject: tuple[str, str] | None = None) -> tuple[list[str], str]
    # (post_ids, job_id): validates every item first, creates draft rows linked through posts/origin.py, then
    # ONE produce_post job for all (subject e.g. ("weekly_batch", id)); post.job_id = that job
def is_working(session, ctx, post_id) -> bool                        # also true while the job in post.job_id runs
# posts/origin.py
def link_origin(session, post, origin: PostOrigin | None, *, pillar: str | None = None) -> None
    # sets post.slot_id / idea_id / property_item_id / pillar; slot -> post_id + "produced"; idea -> "used";
    # NotFound for an id of another brand
def origin_of(post) -> PostOrigin | None                             # PostSummary.origin

# calendar/slots.py (module owned by P2-A; slot_views complete in P2-0)
def slot_views(ctx, brand_id, start: date, end: date, *, statuses=VISIBLE_STATUSES) -> list[CalendarSlot]
# calendar/ideas.py (module owned by P2-A; create_ideas complete in P2-0)
def create_ideas(ctx, brand_id, drafts: list[IdeaDraft]) -> list[str]   # the agent's ideas: status new, unpinned

# jobs/schedule.py  (complete; A66)
def tick(now=None) -> TickResult                                     # every tenant; never raises for one tenant
def tick_tenant(tenant, now=None) -> TickResult
def weekly_run_due(ctx, now) -> bool
def brands_due_for_batch(ctx, week_start) -> list[str]
def properties_due_for_read(ctx, now) -> list[str]
def brands_due_for_learning(ctx, now) -> list[str]

# errors.py
class NotBuilt(AppError)                                             # 501 "not_built"; placeholders only

# --- P2-A calendar and backlog: content0/calendar/** ------------------------------------------------------
def ensure_slots(ctx, brand_id, start: date, end: date) -> int       # calendar/slots.py; placeholder adds nothing
    # materialise the active cadence rules' slots of the range, idempotently (A65); consumed by P2-B (collect)

# --- P2-B planning agent: content0/agent/planning/** --------------------------------------------------------
def start_weekly_batch(ctx, brand_id, week_start: date | None = None, *, scheduled=False) -> tuple[str, str]
    # agent/planning/service.py -> (batch_id, job_id); called by the route and by the weekly tick
async def handle_weekly_batch(ctx, input, report) -> dict            # agent/planning/jobs.py
    # consumes: calendar.slots.ensure_slots + slot_views, properties.coverage.compute_coverage,
    # agent.learning.notes.enabled_notes, review.notify.notify (batch_proposed), posts.service.create_linked_posts

# --- P2-C review workflow: content0/review/** and posts/status.py --------------------------------------------
def notify(session, ctx, *, kind, subject_type, subject_id, title, body="", recipients=None) -> int
    # review/notify.py; placeholder records nothing. Called inside the caller's tenant_session (A71)
# posts/status.py (taken over): TRANSITIONS gains the Phase 2 rows of api.md › Status rules; allowed() and
# change_status() keep their signatures; a status change calls notify()

# --- P2-D properties and repurposing: content0/properties/** -------------------------------------------------
def already_said(ctx, brand_id, query: str, k: int = 3) -> list[AlreadySaid]     # properties/context.py; []
def item_facts(ctx, item_id: str) -> list[ItemFact]                              # properties/context.py; []
def compute_coverage(ctx, brand_id, as_of: date | None = None) -> CoverageMatrix # properties/coverage.py; empty
def start_refresh(ctx, property_id, urls: list[str] | None = None) -> str        # properties/service.py; NotBuilt
async def handle_property_refresh / handle_repurpose_item / handle_gap_ideas(ctx, input, report) -> dict
    # properties/jobs.py. Item indexing: the refresh and the history import chunk each item into
    # property_item_chunk (same chunking and terms as brands/knowledge.py, imported, not copied) and
    # already_said() searches it; brands/knowledge.py is not changed (A69)

# --- P2-E learning: content0/agent/learning/** ---------------------------------------------------------------
def enabled_notes(ctx, brand_id) -> list[str]                                    # agent/learning/notes.py; []
def approved_examples(ctx, brand_id, channels, limit=4) -> list[ExamplePost]     # agent/learning/notes.py; []
def used_openings(ctx, brand_id, days=30) -> list[str]                           # agent/learning/notes.py; []
def start_learning(ctx, brand_id) -> str                                         # agent/learning/service.py; NotBuilt
async def handle_learn_notes(ctx, input, report) -> dict                         # agent/learning/jobs.py
```

Where production reads them (`agent/steps/context.py :: gather_context`, then `agent/blocks.py`; landed by
P2-0, never edited by a later slice):

| Hook | State field | Reaches the prompt as | Empty means |
|---|---|---|---|
| `item_facts` (when `PostRequest.property_item_id`) | `post.facts` `[P1..]` replace the knowledge hits | the FACTS block, heading names the item | knowledge hits `[K..]` as in Phase 1 (with a warning when an item was named) |
| `already_said` | `post.already_said`, facts `[S1..]` after `[R..]` | FACTS; `Plan.already_said` lists the items | no `[S]` fact, no `already_said` on the plan |
| `enabled_notes` | `post.notes` | "WHAT THIS TEAM PREFERS" after the creative direction (direction block) | the Phase 1 direction block, word for word |
| `approved_examples` | `post.approved` | "POSTS THIS TEAM APPROVED" in the caption context | nothing added |
| `used_openings` | `post.used_hooks` | "OPENINGS ALREADY USED (do not repeat)" (Phase 1 block, now filled) | nothing added |

`tests/unit/agent/test_phase2_hooks.py` pins both sides; the Phase 1 production tests (recorded prompts of the
fake LLM) pin that empty hooks change nothing.

Front end: the router imports `features/calendar`, `features/review`, `features/properties` (placeholders that
render the Phase 1 stub text and call no API; the real screens' roots carry `data-testid="<key>-page"`), the
post page mounts `features/posts/review` (`<PostReview post onChanged />`, between the visual and the pack) and
the brand page mounts `features/brands/memory` (`<BrandMemory brand />`, below the tabs); both render nothing
until P2-G and P2-H fill them. API shapes come only from `src/api/types.ts` (complete in P2-0); each feature
keeps its own query hooks in its folder, as in Phase 1.

**The weekly run (A66).** `jobs/schedule.tick(now)` runs over every tenant (`db/system.list_tenants`) with a
context of actor `system`, role `editor`. It starts (1) the coming week's batch for every active brand with an
active cadence rule and no batch for that week, once the tenant's weekly weekday and time have passed; (2) a
read of every website and blog property not read in the last 24 hours and not being read; (3) learning for
every brand with an approved post and no `learn_notes` job in the last 7 days. Each starter belongs to its
slice; one that raises `NotBuilt` is skipped silently, any other failure is logged and counted. Idempotency comes
from what each run leaves behind (the `weekly_batch` row, `property.last_read_at`, the `learn_notes` job row).

> **Assumed (A66):** in `thread` job mode the server's sweeper thread calls `schedule.tick()` every 5 minutes
> (with the stale-job sweep); `inline` mode (tests) never ticks by itself, and tests call `tick(now)` with a
> fixed time. From Phase 5, `POST /internal/tick` calls the same function on Cloud Run. A batch that was due
> while no server ran is made at the next tick of the same week; after Sunday it is not made (the admin
> proposes by hand).

## Data flow: create a post (Phase 1)

1. `POST /api/posts` validates the body, calls `load_bundle` (409 `brand_not_ready` with the checklist when the
   brand has no saved version, a missing required font or logo), creates the `post` row (`draft`) and submits
   `produce_post`. Answer: `{post_id, job_id}`.
2. The browser shows the post page and polls `GET /api/jobs/{job_id}`: steps move from `pending` to `done`.
3. The handler runs `run_production` (`agent.md`): context, plan, draft, review, design, render, (motion),
   preflight, save. It writes captions, assets, renditions, files and revision 1.
4. `GET /api/posts/{post_id}` returns captions, assets with files and the preflight report per slide.
5. Edits and refinements create new revisions; status changes go through `posts/status.py`.
6. Once the post is `approved`, `GET /api/posts/{post_id}/pack` assembles the ready-to-post pack from the stored
   captions and the selected asset's files, and `GET /api/posts/{post_id}/pack.zip` streams it as one archive.
   A content change returns the post to `draft` (A13) and the pack is refused until it is approved again.

## Observability

structlog, one event per line; every line carries `ts`, `level`, `event`, and from context `request_id`,
`tenant`, `actor`, `job_id` when present. Tokens, keys, cookies, file contents and full prompts are never logged.

| `event` | Fields |
|---|---|
| `http_request` | `method`, `path`, `status`, `latency_ms`, `error` |
| `llm_call` | `purpose`, `model`, `attempt`, `prompt_tokens`, `completion_tokens`, `latency_ms`, `finish_reason`, `input_summary` (first 120 characters of the last user message), `output_summary` (first 120 characters), `error` |
| `job_start` / `job_step` / `job_end` | `kind`, `step`, `status`, `seconds`, `detail`, `error` |
| `render` | `kind`, `size_key`, `mode`, `slides`, `duration_ms`, `blocked_requests`, `error` |
| `motion_check` | `ok`, `issue_kinds`, `attempt`, `motion_source` |
| `preflight` | `passed`, `failed_rules`, `warned_rules` |
| `source_fetch` | `kind`, `status`, `chars`, `error` |
| `tenant_denied` | `reason`, `path` |
| `pack_built` | `post_id`, `channels`, `files`, `bytes` (zip only), `latency_ms` |
| `publish_handoff` (Phase 4) | `publication_id`, `channel`, `publisher`, `attempt`, `status`, `retryable`, `error` |

Raw replies of failed LLM parses are kept in the tenant's file store under kind `llm_failure` (first 20,000
characters), not in logs. Each request gets a `request_id` returned as `X-Request-ID`.

## Security rules

- All model and user text is data. The web app renders it as React text nodes; `dangerouslySetInnerHTML` is
  forbidden (lint rule). Render templates are Jinja2 with autoescape; a test renders `<script>` and `"onerror=`
  payloads in every text field and asserts the DOM report shows them as literal text.
- Uploaded SVG logos are sanitised on upload (`script`, `foreignObject`, event attributes, external references
  and `javascript:` URLs removed), shown only through `<img>`, and served with
  `Content-Security-Policy: sandbox` and `X-Content-Type-Options: nosniff`.
- Uploaded fonts must parse with fonttools; uploads are limited to `CONTENT0_MAX_UPLOAD_MB` and to the listed
  types (A43).
- URL fetching (`brands/textio.safe_fetch`): http and https only, at most 5 redirects, each hop re-checked; hosts
  resolving to loopback, link-local or private ranges are refused (`source_blocked`); 15 s timeout; 5 MB cap.
- Model-written motion CSS is validated against an allow-list before it reaches a page, and pages are offline.
- No blocking browser dialogs: the SPA never calls `alert`, `confirm` or `prompt`; the E2E run fails on any
  `dialog` event.

## Conventions

- **Python:** `from __future__ import annotations`; typed everywhere; snake_case modules and functions,
  PascalCase classes, `UPPER_SNAKE` constants; one responsibility per module; no `print` outside `cli.py`,
  `llm/check.py` and `scripts/`.
- **Boundaries:** values crossing a module boundary are models from `contracts/` (or the dataclasses named
  above), never raw dicts. `contracts/` models use `extra="forbid"`; timestamps are timezone-aware UTC and
  serialise as ISO 8601 ending in `Z` (A57).
- **Tenant first:** every service, repository, storage and job function takes `ctx: TenantContext` first.
- **No brand values in code:** no tenant slug, brand name, hex colour or font family appears in `src/` outside
  `fonts/bundled/` (font files and their manifest). `design/defaults.py` holds only neutral structural defaults
  and derives colours from none (a brand with no palette cannot render). A unit test scans `src/content0/**/*.py`,
  templates and prompt files for `#[0-9a-fA-F]{6}` literals and for the family names in the bundled manifest (as
  whole words, case-sensitive) and fails on any hit outside the allow-listed paths (`fonts/bundled/`, colour maths constants for black and white
  in `design/color.py`).
- **Async:** agent, llm, render and providers are `async`; DB access is sync through `tenant_session`, called
  from `def` routes or with `anyio.to_thread.run_sync` from async code; never block the event loop.
- **Errors:** `AppError(code, message, hint=None, status=400, details=None)`; subclasses `NotFound` (404),
  `Forbidden` (403), `Conflict` (409), `ValidationFailed` (422). Handlers in `api/errors.py` render the envelope
  (`api.md`). Unhandled exceptions become `internal_error` 500. Pipeline failures travel on the job row, never as
  a route exception.
- **Prompts:** only files under `src/content0/prompts/`, loaded by `agent/prompt_loader.load(name)`, placeholders
  `{name}` with `str.format_map`, literal braces doubled. The first line of every prompt file is its step tag,
  e.g. `<step:plan>`; the tag is sent to the model and is what the fake LLM matches on.
- **Database:** ORM queries only; ids from `new_id(prefix)`; JSON columns hold validated contract models;
  migrations have explicit revision ids `0001`, `0002`, … and run on SQLite and Postgres.

> **Assumed (A62):** a downgrade drops tables with their rows, so `migrations/env.py` refuses any downgrade
> (CLI or `command.downgrade`) whose database is the default developer database or any SQLite file under
> `data/`, unless `CONTENT0_ALLOW_DEV_DOWNGRADE=1` is set on that same command (`db/revision.py ::
> check_downgrade_allowed`). Upgrades are never refused. Migration work runs against a throwaway file with
> `CONTENT0_DATABASE_URL` set inline on each command, never through `export`.
- **Singletons:** `get_settings`, `get_engine`, the job pool and the provider registry expose `reset_*()` for
  tests.
- **Front end:** TypeScript strict; function components; server state through TanStack Query hooks in each
  feature; API types only from `src/api/types.ts` (hand-written mirror of `contracts/api.py`, checked by a test
  that compares field names against the OpenAPI document); `data-testid` values exactly as in `ui.md`; no inline
  event-handler strings; layout works from 360 px wide with no horizontal scroll.
- **Tests:**
  - `tests/unit` (no network, no browser; fake LLM), `tests/integration` (API through `TestClient`, real
    database, real Chromium and ffmpeg where marked, fake LLM), `tests/live` (real LLM through `.env`),
    `tests/e2e/ui_smoke.py` (self-started server, real browser, real LLM).
  - Markers, registered with `--strict-markers`: `live`, `browser` (needs Chrome), `video` (needs ffmpeg).
    `addopts = "-ra --strict-markers -m 'not live'"`, `timeout = 300`. `uv run pytest -q` runs everything but
    `live`; `uv run pytest -q -m live` runs the live tests and fails (does not skip) when `CONTENT0_LLM_*` are
    missing, checked by presence only.
  - Database: a session fixture points `CONTENT0_DATABASE_URL` at a fresh SQLite file in a temporary directory
    (or at `CONTENT0_TEST_DATABASE_URL` when set, creating and dropping a schema), runs
    `alembic upgrade head`, and resets settings and engine. `CONTENT0_FILES_DIR` is a temporary directory,
    `CONTENT0_JOB_MODE=inline`, `CONTENT0_ENV=test`.
  - Fake LLM: `tests/fakes/fake_llm.py` implements `LLMClient`, answers by step tag, records every call, and has
    switches ported from the old suite (`bad_json_once`, `truncate_multi`, `review_broken`) plus per-step reply
    overrides.
  - Assertions on live output are structural, never exact prose. Test names read as sentences.

> **Assumed (A30):** the suite runs on SQLite by default, because Phases 1 and 2 ship only developer mode, whose
> engine is SQLite. The same suite runs on Postgres when `CONTENT0_TEST_DATABASE_URL` is set, and that run is a
> required gate command from Phase 3 on (the first phase that leads to a deployment).

- **README:** first line "All commands run from the repo root"; every Python command starts with `uv run`, every
  npm command with `ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend`; every setup command is followed by its
  verify command.
