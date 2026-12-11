# Roadmap

## Phase 1 — On-brand social posts (demo)
- Goal: brand profile → brief (+URLs) → LinkedIn/X variants with voice check, history.
- Slices: (a) db + profile API, (b) sources + llm + generate API, (c) UI.
- Key files: app/*.py, app/static/index.html, tests/test_app.py
- Gate: `uv run pytest -q` and live smoke (`/health`, `/api/generate` against the real gateway).
- User test: open the URL, fill brand profile, type a brief, click Generate, copy a post.

## Phase 2 — More formats
Blog articles, newsletters, refine/regenerate a single post, per-user profiles.

## Phase 3 — Content calendar & scheduling
Batch planning and scheduled draft generation.
