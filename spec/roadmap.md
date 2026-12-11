# Roadmap

## Phase 1 — On-brand social posts (shipped, superseded)
Single profile and a single LLM call.

## Phase 2 — Real content agent (this PR)
- Goal: brands + knowledge base → multi-step agent with live progress → post workflow (refine/edit/approve/library).
- Slices: (a) data and knowledge base, (b) agent pipeline, (c) API, (d) UI.
- Gate: `uv run pytest -q` (incl. live gateway) and `uv run python tests/ui_smoke.py` (real browser, whole flow, zero JS errors, no mobile overflow).
- User test: open the URL, set up a brand and knowledge, create a campaign, watch the run, refine and approve, check the library.

## Phase 3 — Branded graphics (this PR)
Visual identity per brand (colors, font, logo, footer, live preview), a graphics step in the agent, a per-post graphic editor and download.
Gate: `uv run pytest -q` (28 tests) and `uv run python tests/ui_smoke.py` (incl. visual identity, logo upload, graphic edit).

## Phase 4 — More formats
Blog articles, newsletters, landing-page copy; repurpose one post across formats.

Also: LinkedIn carousel (multi-slide PDF), AI image backgrounds once an image model is available on the gateway.

## Phase 5 — Team and calendar
Logins and roles, comments and assignees, content calendar, scheduled batch generation, export to a scheduling tool.
