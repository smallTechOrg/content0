# content0

On-brand social content agent: save your brand voice + company facts once, type a brief
(optionally with source URLs), get LinkedIn and X post variants with a brand-voice check.

## Setup
1. `cp .env.example .env` and fill `CONTENT0_LLM_BASE_URL` (OpenAI-compatible, e.g. `https://gw/v1`), `CONTENT0_LLM_API_KEY`, `CONTENT0_LLM_MODEL`.
2. `uv sync`

## Run
`uv run uvicorn app.main:app --port 8000` → http://localhost:8000

## Test
`uv run pytest -q` (the live test runs when the gateway is configured)

See `spec/` for the design and roadmap.
