# Architecture

## Stack
Python 3.12 · FastAPI · uvicorn · stdlib sqlite3 (FTS5 for retrieval) · httpx (LLM gateway + URL fetch) ·
pypdf (PDF text) · vanilla JS SPA with no build step. LLM: the company's OpenAI-compatible gateway
(`POST {base}/chat/completions`). Rationale: one process and one command, no infra, fast to iterate.

## Layout
- `app/main.py` — HTTP API + static serving; startup marks stale runs failed and migrates the v0.1 profile.
- `app/agent.py` — the agent pipeline (gather → plan → draft → review → save), refine, idea suggestions; runs as an asyncio task that writes progress to the `runs` row.
- `app/llm.py` — gateway client, JSON parse with one repair retry, usage accounting, friendly errors (401/429/timeout).
- `app/platforms.py` — per-platform rules (prompted) and deterministic validators (enforced).
- `app/sources.py` — URL/HTML/PDF/file → text.
- `app/graphics.py` — branded graphic renderer (templates, sizes, styles, font discovery, contrast-safe theming, text fitting).
- `app/db.py` — schema: brands (+ visual identity), documents, chunks (FTS5), campaigns, runs, posts (with version history),
  graphics (one per post, versioned PNG files in `data/graphics/`). Additive column migrations run on startup.
- `app/static/` — `index.html`, `app.css`, `app.js` (hash routes: create, campaigns, campaign/:id, library, brand).
- `tests/test_app.py` — API and pipeline tests with a fake LLM, plus a live gateway test.
- `tests/ui_smoke.py` — real-browser end-to-end test (installed Chrome via Playwright, own server, throwaway DB).

## API
`/health` · `/api/config` · `/api/stats` · `/api/brands[/{id}]` · `/api/brands/{id}/documents[/upload|/url]` ·
`/api/documents/{id}` · `/api/brands/{id}/search` · `/api/campaigns` (POST creates and starts a run) ·
`/api/campaigns/{id}[/runs]` · `/api/runs/{id}` (polled by the UI) · `/api/brands/{id}/posts` ·
`/api/posts/{id}` (PATCH text/status) · `/api/posts/{id}/graphic` (POST: agent copy, or re-render given fields; DELETE) ·
`/api/graphics/{id}.png[?download=1]` · `/api/brands/{id}/logo|font` (upload/delete) · `/api/brands/{id}/preview.png` (live preview with unsaved overrides) · · `/api/posts/{id}/refine` · `/api/posts/{id}/restore/{i}` · `/api/brands/{id}/ideas`

## Conventions
- Env: `CONTENT0_LLM_BASE_URL`, `CONTENT0_LLM_API_KEY`, `CONTENT0_LLM_MODEL`, `CONTENT0_DB_PATH`. `.env` is re-read on each LLM call.
- Run: `uv run uvicorn app.main:app --port 8000`. Gate: `uv run pytest -q` and `uv run python tests/ui_smoke.py`.
- Never log or return the API key. Never use blocking browser dialogs in the UI (inline two-click confirms instead).
