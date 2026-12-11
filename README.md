# content0

An AI content agent that writes on-brand social posts (LinkedIn, X posts and threads, Instagram) grounded in your own docs.

**How it works:** set up a brand (voice guide, audience, do/don't rules, example posts) and a knowledge base
(paste text, upload PDFs, import web pages). Write a campaign brief. The agent gathers context, plans distinct
angles, drafts every post, then reviews them as an editor: it scores brand fit, flags claims not backed by
your docs and rewrites weak drafts. You refine, edit, approve and track posts in the content library.
Approved posts teach the agent your taste.

## Setup
1. `cp .env.example .env` and set `CONTENT0_LLM_BASE_URL` (OpenAI-compatible, e.g. `https://gw/v1`), `CONTENT0_LLM_API_KEY` and `CONTENT0_LLM_MODEL`.
2. `uv sync`

## Run
`uv run uvicorn app.main:app --port 8000` → http://localhost:8000

## Test
- `uv run pytest -q`: API and agent pipeline with a fake LLM, plus a live test when the gateway is configured.
- `uv run python tests/ui_smoke.py`: drives the whole UI in headless Chrome against its own server and throwaway database.

Design docs live in `spec/`.
