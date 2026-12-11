# Vision — content0

A content generation agent for a small marketing team. A team member saves the company's
**brand voice/style guide** and **company & product facts** once, then types a **topic brief**
(optionally with **source URLs** to react to) and gets ready-to-edit **social posts**
(LinkedIn + X) written in the brand voice, grounded in company facts and sources.

## Phase 1 core path
Brand profile saved → brief + optional URLs → N post variants per platform, each with a
short "why this works" note and a brand-voice self-check → copy to clipboard → stored in history.

## Assumptions (intake compressed for a 20-minute demo)
- Assumed: shared single brand profile, no login (small team, internal demo).
- Assumed: outputs are drafts; a human copies/edits before publishing (no auto-posting).
- Assumed: platforms = LinkedIn and X; blogs/newsletters deferred.
- Assumed: URLs fetched server-side and trimmed to ~6k chars each; failures flagged, not fatal.
- Assumed: one LLM call per generation (cost-aware); token usage shown per generation.
- Assumed: history persisted locally in SQLite.
