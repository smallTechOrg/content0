# Architecture

## Stack
Python 3.12 + FastAPI + uvicorn, stdlib sqlite3, httpx for both the LLM gateway and URL
fetching, a single static HTML/JS page. Assumed: chosen for fastest demo-ready path
(no build step, one process, one command). LLM: the company's OpenAI-compatible gateway
(`POST {base_url}/chat/completions`).

## Layout
- `app/main.py` — FastAPI app: `/health`, `/api/profile` (GET/PUT), `/api/generate` (POST), `/api/history` (GET), serves `app/static/index.html` at `/`.
- `app/llm.py` — gateway client + prompt building + JSON parsing.
- `app/sources.py` — fetch URL → readable text (trimmed).
- `app/db.py` — SQLite (`data/content0.db`): `profile` (single row), `generations`.
- `app/static/index.html` — UI.
- `tests/` — pytest; LLM mocked for unit tests, one live test when the gateway is configured.

## Conventions
- Env vars: `CONTENT0_LLM_BASE_URL`, `CONTENT0_LLM_API_KEY`, `CONTENT0_LLM_MODEL`, `CONTENT0_DB_PATH`, `PORT`.
- Run: `uv run uvicorn app.main:app --port $PORT` from repo root.
- Never log or return the API key.
