All commands run from the repo root.

# content0

content0 is the content operations agent of the Zer0 stack. A tenant sets up a brand from its own documents
and website, and gets posts for LinkedIn, X and Instagram (single image, carousel or short motion video) whose
graphics are rendered from the brand's own design system and checked against it. A content head directs,
reviews and approves; approved posts are posted by hand from a ready-to-post pack.

The product and the build plan are in `spec/` (`vision.md`, `roadmap.md`, `architecture.md`).

## Where the build is

**Scaffold.** The new multi-tenant structure boots, migrates and serves the web app shell. Nothing of the
product works yet: every Phase 1 feature is a labelled placeholder.

| Works now | Placeholder until Phase 1 | Labelled stub for a later phase |
|---|---|---|
| `uv run content0 serve`, `/health`, `/api/session`, `/api/jobs/{id}`, `/api/files/{id}`, `/api/usage` | Setup wizard, Brand page, Create, Post, Library | Calendar, Review, Properties (phase 2), Connections (phase 3), Performance (phase 4) |
| Tenant isolation in one session layer, the job runner, the LLM client, design-system validation | Brand import, rendering, preflight, the production pipeline, the ready-to-post pack | Zer0 sign-in and MCP (phase 3), publishing and performance (phase 4), deployment (phase 5) |

The single-tenant prototype that was here before is parked in `legacy/` as the porting reference. It is not
packaged, tested or linted, and the last Phase 1 slice deletes it. Its database `data/content0.db` is never
opened: the new default database is `data/local/content0.sqlite3`.

## Requirements

- Python 3.12 and [uv](https://docs.astral.sh/uv/)
- Node 22.16.0 through asdf (every npm command below carries `ASDF_NODEJS_VERSION=22.16.0`)
- Google Chrome (the renderer and the browser tests drive the installed Chrome)
- ffmpeg (video export; without it video is reported as unavailable)

## Setup

1. Install the Python dependencies.

   ```
   uv sync
   ```
   Verify: `uv run content0 --help` lists `serve`, `migrate`, `check-llm` and `gen-secret-key`.

2. Install and build the web app.

   ```
   ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend ci
   ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend run build
   ```
   Verify: `ls frontend/dist/index.html` prints the path.

3. Configure the LLM gateway (an OpenAI-compatible endpoint, router0).

   ```
   cp .env.example .env
   ```
   Set `CONTENT0_LLM_BASE_URL`, `CONTENT0_LLM_API_KEY` and `CONTENT0_LLM_MODEL` in `.env`. `.env` is gitignored.
   Every other setting is optional and documented in `.env.example`.
   Verify: `uv run python -m content0.llm.check` prints `LLM OK model=<slug> latency_ms=<n>`.

4. Create the database.

   ```
   uv run alembic upgrade head
   ```
   Verify: `uv run alembic current` prints `0001 (head)`.

## Run

```
uv run content0 serve
```

Open http://127.0.0.1:8010/. You see the shell: the navigation, "Developer mode · tenant local", and
placeholder pages. Verify from a second terminal: `curl -s http://127.0.0.1:8010/health` prints
`{"status":"ok","version":"dev"}`.

Developer mode has no login and one tenant (`CONTENT0_DEFAULT_TENANT`, default `local`). It is on only when
`CONTENT0_ENV` is `local` or `test`, no Zer0 issuer is set and the host is a loopback address; otherwise the
server refuses to start without Zer0.

The server migrates the database at start (`CONTENT0_AUTO_MIGRATE=true`). Settings are read at start: restart
after changing `.env`.

## Test

```
uv run ruff check src tests scripts
ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend run typecheck
ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend run lint
uv run pytest -q
uv run pytest -q -m live
uv run python scripts/boot_check.py
```

- `uv run pytest -q`: unit and integration tests on a throwaway database with a fake LLM. It includes tenant
  isolation with two tenants (`alpha`, `beta`) at the session, file and job layers, and a real-browser run of
  the shell (needs Chrome and a built `frontend/dist`). It never reads `.env` and proves `data/content0.db`
  is untouched.
- `uv run pytest -q -m live`: the real LLM through `.env`. It fails, it does not skip, when `CONTENT0_LLM_*`
  are missing.
- `uv run python scripts/boot_check.py`: starts `uv run content0 serve` on a free port with a throwaway
  database, checks `/health`, the built page and its assets, and stops the server.

## Develop the web app

```
ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend run dev
```

Vite serves on http://127.0.0.1:5183 and proxies `/api`, `/health`, `/auth` and `/mcp` to the server on port
8010 (start it with `uv run content0 serve`). This is a convenience only: tests and the gate always use the
built app served by the API process.

## Layout

| Path | What |
|---|---|
| `src/content0/` | The Python package: `config`, `contracts/`, `tenancy/`, `db/`, `storage/`, `llm/`, `jobs/`, `providers/`, `fonts/`, `design/`, `api/`, and the Phase 1 modules (`brands/`, `render/`, `preflight/`, `agent/`, `posts/`) |
| `migrations/` | Alembic migrations (`0001` creates every Phase 1 table) |
| `frontend/` | React + TypeScript + Vite + Tailwind web app, built to `frontend/dist` and served by the API process |
| `tests/` | `unit/`, `integration/`, `live/`, `fakes/` (the fake LLM), `support/` |
| `scripts/` | `boot_check.py` |
| `spec/` | The specification: the source of truth |
| `legacy/` | The old prototype, parked until the end of Phase 1 |

The bundled fonts in `src/content0/fonts/bundled/` are under the SIL Open Font License 1.1; each family's
`OFL.txt` is next to its files and `manifest.json` records where each file came from.
