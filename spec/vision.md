# Vision — content0

An AI content agent for a small marketing team. Each **brand** has a voice guide, a target audience, do/don't rules,
example posts and a searchable **knowledge base** (pasted text, uploaded PDFs/docs, imported web pages).
A team member writes a **campaign brief** (goal, audience, optional source URLs) and the agent produces
on-brand **social posts** — LinkedIn, X posts, X threads, Instagram captions — that are planned, drafted,
self-reviewed and fact-checked against the knowledge base. The team refines, edits and approves posts;
approved posts become the agent's style examples, so it learns the team's taste.

## Core path (Phase 2 — shipped)
Brand + knowledge → brief → live agent run (context → plan → draft → editorial review → checks) →
post cards with score, flags and editor notes → refine / edit / approve → content library.

## Assumptions (the user asked for decisions without further questions — all recorded here)
- Assumed: one shared workspace with no login (small internal team). Multi-user auth is a later phase.
- Assumed: multiple brands per workspace (e.g. the company page and a founder's profile).
- Assumed: posts are drafts with status draft → approved → published. "Published" is a manual mark; the app never posts to social networks.
- Assumed: knowledge retrieval uses SQLite FTS5 (BM25), not embeddings: local, free and good enough for brand-sized corpora.
- Assumed: 3 LLM calls per campaign run (plan, draft, review) plus 1 per refine: quality over minimal cost.
- Assumed: best guess plus flags rather than clarifying questions; assumptions and missing facts are shown on the plan.
- Assumed: source URLs are fetched server-side; JS-only pages and logins are unsupported and are shown as warnings.
- Assumed: data stays local in SQLite (`data/content0.db`); only prompts go to the company's LLM gateway.
