# Build journal — run started 2026-12-11 13:10 (local)

- Intake compressed: user needed a demo in 20 minutes after Round 1. Skipped rounds 2–5, kept a
  minimal technical round; defaults recorded as `Assumed:` in spec/vision.md.
  Lesson: the harness should have an explicit "demo-fast" path when the user signals time pressure.
- Built inline (no project-builder fan-out) for speed. Lesson: inline is the right default for tiny phases.
- Custom OpenAI-compatible gateway wasn't in the provider list → env vars invented (CONTENT0_LLM_*).
  The key wasn't in .env at build time, so config re-reads .env on each request — no restart needed when it lands.
- pytest couldn't import `app` with `package = false` → added `pythonpath = ["."]`.
- UI script had a SyntaxError (`a ?? b || c` without parens) → whole page script dead, Generate did nothing.
  Backend tests + curl smoke were green, so the gate passed for the wrong reason. Lesson: the UI gate must
  include `node --check` on inline scripts (or a headless browser load); curl on `/` only proves the HTML is served.

## Phase 2 — 2026-12-11 (user: "below average job — build to where it makes sense, don't ask questions")
- Root cause of the poor v0.1: intake collapsed to one round under time pressure, and the gate never loaded the UI in a browser.
  Lesson: time pressure may shrink Phase 1's scope but never its gate. A real-browser load is mandatory for any web UI.
- The Chrome extension wasn't connected. Fell back to Playwright driving the installed Chrome (`channel="chrome"`), so no browser download was needed.
  Lesson: the harness should ship a self-hosting UI smoke script pattern (free port, throwaway DB, zero console errors, mobile overflow check).
- The first UI smoke failure was a stale reused DB. Fixed by having the script spawn its own server on a temp DB.
- Model output review: editor scores initially described the pre-revision draft, which was misleading. Split into draft_score and final_score.
- Live failure from the user: "The model did not return valid JSON after a retry" at Editorial review, on a run with 4 platforms × 2 variants = 8 posts.
  The editor's single reply (rewrite all 8 posts) hit the gateway's default output cap (~4k tokens), so the JSON was truncated, and
  the "repair" retry asked for the same oversized reply. Fix: explicit max_tokens (with fallback), detect finish_reason=length,
  draft/review in batches of 3 run in parallel with split-and-retry, review failures degrade to flagged
  unreviewed drafts, strict=False JSON parsing, and raw failures logged to data/llm_failures.log.
  Lesson: any "one batched call per artifact" rule needs an upper bound. Size batches so the reply fits the output cap,
  and live-test the maximum fan-out the UI allows, not just the default.

## Phase 3 — images (2026-12-11)
- Probed the gateway before designing: no /images/generations (404), gpt-5-image-mini not served, and gpt-5-image returns
  finish_reason=error with no image in every request shape. Asked the user (a real product decision) and they chose
  locally rendered branded graphics. Lesson: probe provider capabilities with one cheap call before building on them.
- Pillow font discovery: .ttc collections need the face index looked up by style name. Avenir Next has no "→" glyph,
  so the arrow is drawn. Curly quotes look wrong in Avenir Bold, so the quote mark uses Georgia.
- I reviewed the rendered images visually; several layout bugs (a dot overlapping text, cramped landscape tips) were only visible that way.
  Lesson: for generated visuals, the gate includes looking at a contact sheet, not just asserting PNG dimensions.
