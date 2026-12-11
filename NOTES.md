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
