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

## Scaffold of the multi-tenant product — 2026-12-20

- The gate's `alembic upgrade head` could not point at the owner's old database by accident only because the
  spec had already moved the default to `data/local/content0.sqlite3` and made `Settings` refuse the old path.
  Lesson: when a repo is restructured in place, the spec should name the files that must never be touched and
  the gate should assert it (here: size and mtime of `data/content0.db` before and after the test run and the
  boot check).
- The spec asks for "the six bundled families as variable TTF files". One of the six has no variable font in
  its official repository (google/fonts ships it as 18 static files), so the manifest describes files per
  family with a weight range each, and that family is shipped as static weights. Lesson: a stack line that
  names third-party assets should be probed (one listing of the upstream directory) before it becomes a
  contract.
- The static family's two lightest files report weights 250 and 275 in the font itself, not 100 and 200.
  The manifest records what the files say; anything that resolves a CSS weight to a file has to pick the
  nearest one.
- `api.md` writes optional fields as `name?: T` and nullable ones as `name: T | null`, but nothing in the
  harness says how a pydantic model should express the difference. Settled once in `contracts/base.py`
  (`ApiModel`: a `None` default means "left out", no default means "always present, may be null") and
  enforced by a test that compares `types.ts` with the models field by field. Lesson: the contract-mirror
  test belongs in the scaffold, before nine slices write against the types.
- The dependency list in the spec has no Brotli package, but the API accepts WOFF2 uploads and fontTools
  cannot open WOFF2 without it. Added `brotli` and reported it. Lesson: derive the dependency list from the
  API's accepted file types, not only from the component list.
- Newer FastAPI no longer exposes included routers as flat `app.routes` entries with a `path`; asserting on
  `app.openapi()["paths"]` is the stable way to check that routes are mounted.
- A scaffold whose list routes do not exist yet makes the browser log a 404 as a console error, which a
  "zero console errors" smoke run would count. The shell test excuses exactly that one request and nothing
  else, with a note that it stops applying once the route lands. Lesson: the scaffold's UI smoke needs an
  explicit, narrow allowance for routes that are still stubs, or the shell should not call them yet.
- A role file told the worker never to open `.env`; a habitual "which variables are set" grep (values
  redacted, names only) still read the file once at the start. No value was printed. Lesson: presence checks
  should go through the application (`settings.llm_configured`), never through a shell command on the file.

## Phase 1, slice I: demo, end-to-end, contact sheet, clean-up — 2026-12-21

- Renderer and preflight were built by two authors against one contract and disagreed on a detail the
  contract did not fix: the renderer draws an empty data mark as a ring (a border, no fill), the preflight
  counted every mark whose fill was not the empty colour as filled. Each slice's own tests passed; the first
  real stat-rows render through both failed `numbers_match` ("5 of 5 marks are filled"). Lesson: a contract
  that carries measured shapes has to say how "empty" looks, and the integration slice needs one real render
  of every visual type through both sides before anything else (the demo tests now are that).
- An independent oracle is only worth its name if it can fail. `tests/integration/demo/test_oracle.py` breaks
  one real render in one way at a time (font, colour in the page, colour in the pixels, margin, order,
  alignment, footer, question mark, word count, lines, size) and asserts the oracle names each. Writing those
  took less time than the oracle and caught a wrong condition in its own left-alignment check.
- The oracle reads the guidelines fixture with regular expressions and refuses to start when the colour table,
  the two mode lines or the six sizes are not found, so a reworded fixture fails loudly instead of checking
  nothing.
- "Every mounted route" cannot be read from `app.routes` on the current FastAPI (included routers are nested
  objects). The isolation walk takes the union of a recursive walk and the OpenAPI document and requires the
  probe table to equal it in both directions: a new route without a probe fails, and so does a probe for a
  route that no longer exists.
- A reported bug ("an extracted brand says every mode has its logo with no logo uploaded") did not reproduce
  on the server: validation and save both refuse. The wrong sentence came from the readiness of a brand with
  no saved version, which cannot know which grounds are needed. The test that now pins the server behaviour
  (`test_a_brand_whose_anatomy_has_a_logo_cannot_be_saved_or_used_without_one`) is the answer to the report.
  Lesson: reproduce a cross-slice report at the API before changing code.
- "Take new" on a refresh was saved as a hand edit because the save compared with the proposed document only.
  The fix keeps, beside the proposal's provenance, the entry of the value the sources now give for each
  hand-edited group (under a key that is not a JSON pointer and is never sent out), and the save uses it when
  the saved value equals that value.
- The provenance chip's text is "Edited ▾" (it is a button), not "Edited": the first browser run stopped
  there. Asserting on `data-status` is the stable check; exact text belongs to labels that are only text.
- A pipeline (`... | tail`) hides the exit code of a gate command. Gate runs here write to a log file and
  append the exit code.
- The browser journey found two bugs no slice test could: the wizard's "Render preview" ran preflight with
  no copy at all, so the sample's own placeholder number failed `numbers_match`; and the sample's changed bar
  (the long one) covered 5.7% of the canvas in a colour the brand limits to 5%. A slice test had even pinned
  the first one (`source_texts == []`). The renderer now caps bar thickness from the brand's own
  `max_area_share` rule. Lesson: sample content shown to a person must pass the same checks as real content,
  and that needs one test with the real renderer, the real preflight and a real imported brand.
- Dumping a failing test's full output into the terminal once cost a large amount of reading for three
  identical tracebacks. Failures are read through `grep -E "^E  |FAILED" | cut -c1-300` first.

## Phase 2, slice 0: contracts — 2026-12-21

- Incident: a worker chained `start-throwaway-postgres && export CONTENT0_DATABASE_URL=... ; uv run alembic ...`.
  Postgres failed to start (its socket path under the scratchpad exceeded the 103-byte Unix limit), the `export`
  never ran, and the commands after `;` ran against the default developer database: `alembic downgrade base`
  dropped every table and `upgrade head` recreated them empty. Only one tenant row and three `llm_call` rows were
  lost (no brands or posts existed); the files were copied before the server checkpointed the WAL, and a
  pre-incident copy was rebuilt from the WAL up to the last commit before the drop
  (`data/local-recovery-20261221/restored-pre-incident.sqlite3`). Lessons: set the database URL inline on every
  command that touches a database, never through `export` in a chain; use short socket paths (`/tmp/pg-x`); and
  the code now refuses: `migrations/env.py` rejects any downgrade of the developer database unless
  `CONTENT0_ALLOW_DEV_DOWNGRADE=1` (A62).
- The usage limit stopped the contracts worker mid-slice twice. The orchestrator finished it from the files left
  in the tree; the only gap was one Phase 1 test that pinned the list of mounted routers.

## Phase 2, slice A

- The cadence success criterion needs a fixed "now" and a DST week, but every clock in the code reads
  `content0.clock.utc_now` directly. The calendar reads "now" through `calendar/common.current_time()` so its
  tests fix it with one monkeypatch (`tests/unit/calendar/helpers.fix_now`).

## Phase 2, slice C

- A70 says an archived post is read-only, but the edit, refine, re-render and restore paths live in
  `posts/service.py` and `posts/revisions.py`, which this slice does not own; they still accept writes on an
  archived post. Only the status table (archive and restore, admin) is enforced here. A guard
  (`post.status == "archived"` -> 409 in `refuse_while_working` or beside it) belongs to whoever owns those files.
- `client_as(ctx)` switches the context of one shared client; a client kept in a variable follows the latest
  switch, so a test that asserts as two people must call `client_as` again before each request.
- Allowing `archived` from every status changed `allowed_transitions` of admins everywhere; four Phase 1 tests
  that pinned the Phase 1 lists were updated to the Phase 2 table.

## Phase 2, slice D

- `tests/integration/test_phase2_contracts.py::test_a_tick_asks_each_slice_once_and_a_second_tick_starts_nothing`
  pins the P2-0 placeholder (`"property_refresh" in first.not_built`). With P2-D landed the tick really starts the
  blog's read, and because that test installs no stand-in web, the inline job tries the real `example.com`. The
  test needs an owner's edit: patch `content0.properties.service.start_refresh` (or install `FakeWeb`) and assert
  one read for the blog and none for the LinkedIn account. P2-D did not edit it (not its file).
- `FakeLLM.count_items` counts lines starting with `### `, `1. ` or `- id:`; a long article holds numbered lists,
  so the truncation test of `atomise` sets its own counter on the `### WINDOW` headers.
- The clock: the tick compares `property.last_read_at` with the `now` it is given, so the read stores
  `content0.clock.utc_now()` (patchable) rather than `datetime.now`.

## Phase 2, slice E

- The refine instruction is not on the post revision (its summary holds a clipped change note), so learning reads
  it from the succeeded `refine_post` job rows of the post (`job.input.request`). If job rows are ever pruned,
  learning loses the instructions but keeps the caption and headline pairs.
- `gather_limited` runs every task to its end before raising, so a missing configuration or a rejected key still
  costs one call per remaining batch of a learning run (at most three). Not changed: `agent/batching.py` is a
  Phase 1 agent file.
- The live test `tests/integration/learning/test_learning_live.py` (one real call) was written but not run in
  this session: the environment refused the live run. Run it with `uv run pytest -q -m live tests/integration/learning`.
- Outside this slice, `tests/integration/agent/test_production.py::test_a_design_with_no_usable_shape...` fails
  because `allowed_transitions` now offers `archived` (slice C), and the tick contract test expects
  `property_refresh` to be not built (slice D has landed).

## Phase 2, slice G

- `StatusActions` of `features/posts/index.tsx` is not exported, so the review panel cannot reuse it; Approve stays
  the header action (A115). The header's status actions sit beside the title, which squeezes the title into a
  narrow column at 390 px (no overflow, but cramped): a Phase 1 layout, not changed here.
- No notifications mount in the shell (`app/shell.tsx`): the panel lives on `/review` (A117). A shell bell needs a
  shared change.
- `app/query.ts` has no review keys; the slice keeps its own in `features/review/keys.ts`. Other features that
  change a post's status (the header's Approve, Submit) do not invalidate the review queue; the queue's 5 s
  stale time covers it on the next visit.
- The queue's `open_comments` counts every unresolved comment, replies included (a thread with one reply counts 2).
- No frontend unit-test runner exists; checked with typecheck, lint, build, the shell browser test and a manual
  headless-Chrome run against a throwaway database (queue, bulk approve, notifications, comment, reply,
  resolve, reopen, request changes, 390 px with no overflow, no console errors or dialogs).

## Phase 2, slice B

- Picked up from a worker that stopped mid-way; the five red integration tests were four test bugs and one fake
  bug: `client_as()` switches the context of the one app, so a "beta" client turned alpha after a later
  `client_as(alpha)`; `WeeklyBatchItem.error` is optional and left out of the JSON when null; `LLMAuthError()`
  takes no message; a produced topic rightly reappears under "POSTED IN THE LAST 90 DAYS", so "not proposed
  again" is checked in the IDEAS section only; the fake's strategy topics ("What our Product work taught us
  this month, part 4/7") were one topic by the 80% word-overlap rule once numbers were dropped as short words.
- Code fixes found by the new tests: an alternative is taken from the slot's own candidates for every slot before
  any slot borrows another's (a displaced candidate went to the wrong slot); an activity origin carries the
  provider's id, not the prompt key `A1`; a pillar the model made up is dropped instead of kept.
- A rejected key still costs one call per group of 4 (the groups start together in `gather_limited`); none is
  retried slot by slot.
- The coverage test no longer tolerates the P2-0 empty matrix: P2-D's `compute_coverage` is in and matches the
  fixture's independently computed counts, targets and gaps.

## Phase 2, slice F

- There are no frontend component tests in the repo (no test runner in `frontend/package.json`), so the calendar
  slice is gated by typecheck, lint, build, the real-browser shell test, and a manual Playwright walk against a
  throwaway server (real calendar and ideas routes; weekly-batch routes mocked with `page.route` because a real
  proposal needs a ready brand and an LLM run).
- Playwright's `locator.drag_to()` did not fire the HTML5 `drop` on a slot (too few intermediate moves). A
  `page.mouse` drag with `steps` works, as does dispatching `dragstart`/`dragover`/`drop` with one shared
  `DataTransfer` handle. The e2e journey should use one of those, or the `idea-use` control.
- `ThemeUpdate.pillar` and `SlotUpdate.pillar` are `string`, with no way to clear a pillar once set; the UI only
  sends a pillar when one is given.

## Phase 2, slice H

- The repurpose and gap jobs are not exposed on any subject the page can read back (an item has no `job_id`,
  coverage has none), so their live progress is held in the page and a reload loses it (A120). A `job_id` on
  `PropertyItem` while a `repurpose_item` runs would fix that.
- `PropertyItem.post_ids` and `MemoryEvidence.post_ids` carry ids only; showing post titles would take a request
  per post (A122). A `{id, title}` pair in both shapes would read better.
- The calendar has no page address for its backlog panel, so "Open the backlog" links to `/calendar` (A121).
- A manual check at 390 px used a throwaway SQLite file, a LinkedIn account (no read, so no network), a CSV
  import, and candidates and notes seeded in the database; the repurpose, gap, learn and "produce" calls were
  answered by the browser with fake jobs so nothing reached the model. The 9-column matrix scrolls in its box
  (672 px in a 330 px box) with the page at 0 px overflow.

## Phase 2, slice I

- The isolation walk passed on its first run once the Phase 2 world was seeded. A green first run is not strong
  evidence, so each tenant-wide route also has a check of what beta gets back, not only its status:
  `PUT /calendar/settings` leaves alpha's zone alone, `notifications/read` marks 0, and `bulk-approve` skips
  alpha's post. Model outputs (a repurpose candidate, a memory note) and a notification from another person are
  stored directly, so the walk makes no model call beyond the fake batch proposal (A129).
- The roadmap's journey says "a blog property with items through the history import". The API refuses history
  import on a website or blog (409, A68), and reading a blog needs the internet (local addresses are blocked
  as `source_blocked`). The journey uses a LinkedIn account with a pasted history fixture instead (A125).
- Developer mode is one person, and `notify` never notifies the actor, so "the author's notification appears
  in the panel" cannot be seen in the browser. The journey checks that the panel matches the API, and the
  two-person case stays with the integration test (A126). A second developer identity (for example a
  dev-only header that is off outside `local`) would let the e2e cover it.
- The weekly tick (A66) runs in the e2e server every 5 minutes. It runs scheduled learning for any brand with
  an approved post, and nothing can switch that off, so after a long phase1 the learned-notes section may
  already hold notes. The journey accepts either state and never presses "Learn now" (A127). It turns the
  weekly batch run off so its own proposal is the only one.
- Phase 1's stub step still listed Calendar, Review and Properties as "Coming in phase 2". It would have failed
  on `--journey phase1` now that those pages are real; the step now covers only Performance and Connections.
- Found in the screenshots, fixed in the front end: the property list column stretched to the height of the
  open property (its header sat halfway down, the row box at the bottom; `content-start`). The coverage note
  said "No gaps: every pillar meets its target" for a brand with no pillars while its cells were below target
  (gaps are counted per pillar only, `coverage.py` skips the no-pillar row). It now says why there is nothing
  to list.
- The e2e server's throwaway directory follows `TMPDIR`, so gate runs here set `TMPDIR` inline to the
  scratchpad to keep every database under it.
- The first `--journey all` run failed at Phase 1's video step: the post stayed `working` at revision 0 for the
  full 15 minutes, then the desktop page closed and every later step failed. The server log was lost with its
  workdir, and the next run passed (video in 50 s), so the cause is unknown. ui_smoke now writes `server.log`
  into the screenshot directory on any failure, and phase2 opens a new page if phase1's page closed.

## Phase 2, slice J

- The spec rule "no hex value or font name in code" (and the Phase 1 source scan) left no place for a starter
  palette and family in `design/defaults.py`; they went into `design/starter.json` (data), which the scan does not
  read. `default_design_system()` stays the empty structure because extraction merges over it and provenance
  compares against it; `starter_design_system()` is the new complete one.
- Several Phase 1 tests pinned behaviour this slice reverses on purpose: "missing logo = error" (validation,
  save, readiness, preview 409, the smallTech import before its logos) and "a proposal shows the model's errors as
  they were" (three extraction API tests). They were rewritten to the new contract, not loosened.
- Text measured by `Range.getClientRects()` (the font's content area) sticks out of its line box when a role's
  line height is below the font's ascent plus descent (Lora at 1.1). At the top of the canvas with no logo above
  it, a headline then fails `safe_margin` by a few pixels. The quick start avoids it (the starter's logo place is
  filled in, and the wordmark has its own 1.3 line height), but the measurement itself is unchanged: a brand that
  removes the logo place on purpose can still hit it.
- The real model proposed `safe_px: 0` for a source that says nothing about margins; text touched the canvas
  edge and every check passed. A margin under 16 px is now treated as a gap (A133).
- The frontend kept a hand-written copy of the neutral design system for "Set up by hand"; it is gone, the
  starter comes from `GET /api/design-system/starter`, so there is one source of truth.
