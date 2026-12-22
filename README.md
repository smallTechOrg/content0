All commands run from the repo root.

# content0

content0 is the content operations agent of the Zer0 stack. A tenant sets up a brand from its own documents
and website, and gets posts for LinkedIn, X and Instagram (single image, carousel or short motion video) whose
graphics are rendered from the brand's own design system and checked against it. A content head directs,
reviews and approves; approved posts are posted by hand from a ready-to-post pack.

The product and the build plan are in `spec/` (`vision.md`, `roadmap.md`, `architecture.md`).

## Where the build is

**Phase 2: calendar, backlog, weekly batch, review and approval, properties, on top of Phase 1, in local
developer mode.** What Phase 2 adds is in [Phase 2](#phase-2-calendar-weekly-batch-review-properties) below;
this table is Phase 1's.

| Real now | Labelled stub (says so on screen) |
|---|---|
| Brand setup by import: sources by paste, upload (PDF, TXT, MD), link and whole website; extraction with live steps; review and edit of the profile and the design system with provenance; bundled and uploaded fonts; logos for light and dark grounds; versions and restore; refresh from sources as a diff | Calendar, Review and Properties were stubs in Phase 1; they are real since Phase 2 |
| Production: topic, creative direction and references to a caption per channel and a single image, a carousel or a motion video, rendered in a real browser from the brand's design system data only | Connections ("Coming in phase 3"): Google Drive and Figma show "Not connected" |
| Preflight: every rule of the design system per slide, pass or fail, failures flagged and never hidden | Performance ("Coming in phase 4") |
| Review basics: edit, refine by instruction, change mode, size and on-image text, history and restore, `draft → in_review → approved` | "Mark as published" on the pack: a disabled button labelled "Coming in phase 4" |
| Ready-to-post pack of an approved post: caption, hashtags and files per channel, one-click copy, file and archive downloads | Google Doc and Figma sources: accepted, shown as "Needs a Zer0 connection" with what to do instead |
| Library with filters; phone width without horizontal scroll | Zer0 sign-in, MCP, publishing through a publisher, deployment (phases 3 to 5) |

content0 posts nothing to any network: you post from the pack.

The single-tenant prototype that was here before is gone (`app/` and `legacy/` are deleted). Its database
`data/content0.db` is left behind untouched: nothing opens, migrates or deletes it, the settings refuse to use
it, and the test run and the boot check prove its size and modification time did not change. The database of
this app is `data/local/content0.sqlite3`.

## Requirements

- Python 3.12 and [uv](https://docs.astral.sh/uv/)
- Node 22.16.0 through asdf (every npm command below carries `ASDF_NODEJS_VERSION=22.16.0`)
- Google Chrome (the renderer and the browser tests drive the installed Chrome)
- ffmpeg (video export; without it video is reported as unavailable and the video format is disabled)

## Setup

1. Install the Python dependencies.

   ```
   uv sync
   ```
   Verify: `uv run content0 --help` lists `serve`, `migrate`, `check-llm` and `gen-secret-key`.

2. Install and build the web app.

   ```
   ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend ci
   ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend run build
   ```
   Verify: `ls frontend/dist/index.html` prints the path.

3. Configure the LLM gateway (an OpenAI-compatible endpoint, router0).

   ```
   cp .env.example .env
   ```
   Set `CONTENT0_LLM_BASE_URL`, `CONTENT0_LLM_API_KEY` and `CONTENT0_LLM_MODEL` in `.env`. `.env` is gitignored.
   Verify: `uv run python -m content0.llm.check` prints `LLM OK model=<slug> latency_ms=<n>`.

4. Create the database.

   ```
   uv run alembic upgrade head
   ```
   Verify: `uv run alembic current` prints `0002 (head)`.

## Run

```
uv run content0 serve
```

Open http://127.0.0.1:8010/. With no brand yet the setup wizard opens. Verify from a second terminal:
`curl -s http://127.0.0.1:8010/health` prints `{"status":"ok","version":"dev"}`.

Try it:

1. Quick start (`/setup`): name a brand, add one source (your website, a document or pasted text) and press
   "Build my brand"; watch the steps (about a minute), look over the one review screen and press Save. Or press
   "Start with defaults" for a ready brand with neutral colours and a bundled font in one click. Logos are
   optional: until you upload one, the brand name is drawn as text where the logo goes.
2. Or "Advanced setup": several sources, review every field of the profile and the design system, attach the
   fonts, upload the two logos, render a preview, save. The brand page shows "Version 1" and "Ready for posts".
3. Create: a topic with a number or two, LinkedIn and X, format Auto, an angle. Watch the steps (about half a
   minute for an image). On the post: the plan, the captions, the image options, a tab per size, the checks.
4. Edit a caption, refine it, change the mode and re-render, restore an older revision.
5. Submit for review, approve, open "Ready-to-post pack": copy the caption, download a file, download the pack.
6. Create a carousel and a video for the same brand. Resize the window to phone width on any page.

Developer mode has no login and one tenant (`CONTENT0_DEFAULT_TENANT`, default `local`). It is on only when
`CONTENT0_ENV` is `local` or `test`, no Zer0 issuer is set and the host is a loopback address; otherwise the
server refuses to start without Zer0.

The server migrates the database at start (`CONTENT0_AUTO_MIGRATE=true`). Settings are read at start: restart
after changing `.env`.

## Phase 2: calendar, weekly batch, review, properties

What is new (all real, with the real LLM where a model is involved):

- **Calendar** (`/calendar`): the tenant's time zone (asked once, "Use my time zone"), month and week views,
  cadence rules per channel, weekday and time (each makes an open slot every week), themes over date ranges,
  slots added by hand, and the **idea backlog** beside the calendar (priority, pin, dismiss, "Use for slot").
- **Weekly batch** (Calendar › Weekly batch): "Propose next week" fills every open slot of the coming week with
  a topic and an alternative from the backlog (pinned ideas first), the properties and the brand's strategy, with
  live steps. Per slot: accept, take the alternative, pick a backlog idea, rewrite the topic, add direction, skip.
  "Produce accepted" makes the posts through the Phase 1 pipeline; each slot then links to its post.
- **Review** (`/review`): the queue of posts in review (filters, bulk approve of posts whose every check passes),
  comment threads on the post page anchored to the post, one caption or one slide (reply, resolve, reopen),
  "Request changes" with a required comment (`changes_requested`), and the caller's notifications.
- **Properties** (`/properties`): the brand's website, blog and social accounts. A website or blog is read from
  its pages (sitemap, feed, links given by hand); a social account takes its history by paste or CSV. Each item
  can be repurposed into candidates that quote the item verbatim; a candidate becomes a backlog idea or a post.
  The coverage matrix shows posts per pillar, channel and format against the brand's targets, with gap ideas.
- **Learned notes** (brand page, below the tabs): what the agent learned from approvals and edits, with the
  evidence, switchable on and off; only switched-on notes reach the agent.

How to run: as in [Run](#run), `uv run content0 serve` and open http://127.0.0.1:8010/. The server migrates the
database to `0002` at start.

How a person tests it:

1. Set up a brand as in Phase 1 (or use one you have).
2. Calendar: press "Use my time zone". Cadence: add LinkedIn Tuesday and Thursday and X every day. Themes: add
   one. In the backlog beside the calendar add a few ideas and pin one.
3. Weekly batch: "Propose next week" and watch the steps; every slot gets a topic, the pinned idea is in. Take
   the alternative on one slot, rewrite the topic or add direction on another, skip the rest, "Produce
   accepted". Each produced slot links to its post, and the calendar shows the posts on their slots.
4. Open each post and "Submit for review". `/review` lists them. On one, comment on a caption and "Request
   changes"; approve the other.
5. Properties: add the brand's blog (it is read from its pages) or a LinkedIn account and paste its past posts
   (posts separated by a line `---`, a first line `YYYY-MM-DD` is the date). Press "Repurpose" on an item,
   read the candidates and their quoted passages, "Make an idea" of one. Look at the coverage matrix.
6. Brand page: "Learned notes" shows what was learned once posts are approved (or "No learned notes yet").

Developer mode is one person (`dev`) and nobody is notified of their own action, so the notifications panel on
`/review` shows only what the weekly run sends (a proposed batch); notifications between people (submitted, changes requested, approved, commented)
are covered by `tests/integration/review/`.

Real and stub after Phase 2:

| Real | Labelled stub |
|---|---|
| Calendar, cadence, themes, slots, backlog, weekly batch and its production, review queue, comments, request changes, approval and bulk approval, in-app notifications, properties, reading, history import, repurposing, coverage and gap ideas, learned notes | Performance ("Coming in phase 4"); Connections ("Coming in phase 3", lists no social network); scheduling a post for a time (slots carry a time, nothing is posted at it); "Mark as published" on the pack ("Coming in phase 4") |

**The weekly run (A66).** While `uv run content0 serve` runs (job mode `thread`), a sweeper calls the schedule
every 5 minutes. As actor `system` it (1) proposes the coming week's batch for every brand with an active
cadence rule and no batch for that week, once the tenant's weekly run time has passed (Calendar › Settings;
Friday 09:00 by default, can be switched off); (2) reads every website and blog property not read in the last 24
hours; (3) runs learning for every brand with an approved post and no learning run in the last 7 days. Each run
calls the LLM. Nothing happens while no server runs: a batch that was due is made at the next tick of the same
week; after Sunday the admin proposes by hand. Tests never tick by themselves.

**The developer database is not downgraded (A62).** A migration downgrade drops tables with their rows, so
`migrations/env.py` refuses any downgrade of the default developer database or of any SQLite file under `data/`
unless `CONTENT0_ALLOW_DEV_DOWNGRADE=1` is set on that same command. Upgrades are never refused. Try migration
work on a throwaway file, with the setting on the command itself:

```
CONTENT0_DATABASE_URL=sqlite:////tmp/content0-try.sqlite3 uv run alembic upgrade head
CONTENT0_DATABASE_URL=sqlite:////tmp/content0-try.sqlite3 uv run alembic downgrade 0001
```

## Phase 3: simpler screens and creative video

- **Import first.** `/setup` offers a Figma file, a Google Doc or Drive file, a website, an upload or pasted text.
  Everything can be edited later in **Brand settings** (`/brands/<id>`), section by section with a live preview.
- **Make a video** on any image or carousel post makes a new draft video in the brand's motion (numbers count up,
  bars grow, dots fill, steps and quotes arrive, carousel slides become scenes). The motion comes from the brand's
  `motion` tokens (Brand settings › Motion); no model is called.
- **Animation from my idea** on the create screen: the model writes a looping animation inside a stage that code
  frames with the brand's colours, fonts, logo and footer; it is checked in a real browser at every size (loop,
  colours, fonts, safe area, overlaps, composition, errors), repaired at most twice, and goes to review like any
  post.
- **Video editor** (`/posts/<id>/video`): live preview of the real page, scenes (text, duration, order), speed and
  look, "Make 3 variants" side by side, export MP4 and GIF at any of the brand's sizes; remix for animations.
- Look at real output: `uv run python scripts/video_sheet.py --out data/video-sheet [--replay]` renders the demo
  brand's posts as videos and writes `video-sheet.png`; `uv run python scripts/screens.py data/screens/<name>`
  screenshots every page at 1280 and 390 px. The browser journey for this phase:
  `uv run python tests/e2e/ui_smoke.py --journey phase3 data/screens/p3-e2e`; the live model test:
  `uv run pytest -q -m live tests/live/test_animation_live.py`.

## Settings

Everything is an environment variable or a line in `.env`; `.env.example` documents every one. The ones that
matter in Phase 1:

| Setting | Default | What |
|---|---|---|
| `CONTENT0_LLM_BASE_URL`, `CONTENT0_LLM_API_KEY`, `CONTENT0_LLM_MODEL` | none (required) | The OpenAI-compatible gateway. Without them the app shows a banner and extraction and production answer `llm_not_configured` |
| `CONTENT0_LLM_MODEL_FAST` | the main model | A cheaper model for the small steps |
| `CONTENT0_LLM_MAX_TOKENS`, `CONTENT0_LLM_TIMEOUT_S`, `CONTENT0_LLM_PARALLEL` | 8000, 240, 3 | Output room per call (extraction and production ask for at least 24000 on their own), time limit, concurrent calls |
| `CONTENT0_HOST`, `CONTENT0_PORT` | `127.0.0.1`, `8010` | Where `uv run content0 serve` listens |
| `CONTENT0_DATABASE_URL` | `sqlite:///data/local/content0.sqlite3` | SQLite locally, PostgreSQL in production (`CONTENT0_TEST_DATABASE_URL` runs the tests on PostgreSQL) |
| `CONTENT0_FILES_DIR` | `data/local/files` | Where fonts, logos, sources and renders are stored, per tenant |
| `CONTENT0_JOB_MODE` | `thread` | Background jobs in worker threads; `inline` runs them inside the request (tests) |
| `CONTENT0_BROWSER_CHANNEL` | `chrome` | `chromium` uses Playwright's own browser (`uv run playwright install chromium`) |
| `CONTENT0_FFMPEG_PATH` | found on `PATH` | ffmpeg for MP4 and GIF |
| `CONTENT0_VIDEO_FPS`, `CONTENT0_VIDEO_MAX_SECONDS` | 30, 20 | Video frame rate and longest video |
| `CONTENT0_DESIGN_FIX_ROUNDS`, `CONTENT0_MOTION_FIX_ATTEMPTS` | 1, 2 | How often a failed check goes back to the designer; how often failed motion is corrected before the default motion is used |
| `CONTENT0_MAX_UPLOAD_MB`, `CONTENT0_FETCH_MAX_PAGES` | 20, 8 | Upload size limit; pages read from a website source |

## Test: the gate

Run in this order; all must pass (this is the Phase 2 gate; Phase 1's differs only in the e2e journey).

```
uv sync
ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend ci
ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend run typecheck
ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend run lint
ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend run build
uv run ruff check src tests scripts
uv run alembic upgrade head && uv run alembic current
uv run pytest -q
uv run pytest -q -m live
uv run python tests/e2e/ui_smoke.py --journey all
uv run python scripts/contact_sheet.py --out data/contact-sheet
uv run python scripts/boot_check.py
test ! -e app && test ! -e legacy
```

- `uv run pytest -q` (about three minutes): unit and integration tests on a throwaway database with a fake LLM,
  the real Chrome and the real ffmpeg. It never reads `.env`. It includes tenant isolation with two tenants at
  the session, file, job and HTTP layers (`tests/integration/test_isolation_http.py` walks every mounted
  `/api` route, Phase 2's calendar, ideas, batches, review, notifications, properties and memory included; a
  new route without a probe fails it), the demo import and renders
  (`tests/integration/demo/`), the pack, XSS payloads, the "no brand values in code" scan, and the proof that
  `data/content0.db` is untouched.
- `uv run pytest -q -m live` (about five minutes): the real LLM through `.env`: a real import of the demo
  guidelines whose design system is asserted value by value, a real image for LinkedIn and X, a real
  carousel, and a real weekly proposal for the planning fixture brand (`tests/live/test_planning_live.py`).
  It fails, it does not skip, when `CONTENT0_LLM_*` are missing.
- `uv run python tests/e2e/ui_smoke.py [screenshot_dir] --journey all` (about thirty minutes): starts its own
  server on a free port with a throwaway database and file directory and drives Chrome with the real LLM.
  `phase1` (the default when `--journey` is not given) goes from the wizard to the pack, a carousel and a
  video. `phase2` sets the time zone, the cadence (LinkedIn Tuesday and Thursday, X daily), a theme and ideas,
  proposes the week, curates two slots (the alternative; a rewritten topic with direction) and skips the rest,
  produces them, submits both, comments on a caption and requests changes on one, approves the other, adds a
  LinkedIn account with a pasted history (`tests/fixtures/e2e/linkedin_history.txt`, no public internet),
  repurposes an item and makes an idea of a candidate, and checks the coverage matrix, the learned notes and
  the stubs; run alone it sets up its own brand through the wizard first. `quickstart` builds a brand from
  pasted text with "Build my brand", checks the review screen has no error text, saves, makes an image post
  (the wordmark's `logo` check is a warning) and makes a second brand with "Start with defaults". `all` runs
  `phase1`, then `phase2` on its brand, then `quickstart`. Every visited page is checked again at 390 px, with a 1280 px and a 390 px screenshot of each
  Phase 2 screen. It exits non-zero on any JS console error, page error, blocking dialog, failed step or
  horizontal overflow.
- `uv run python scripts/contact_sheet.py --out data/contact-sheet` (about one minute): imports the demo input
  with the real LLM, renders every allowed visual type in light and in dark, each once more in the two-column
  landscape flow, one carousel and six frames of one video, runs preflight and the oracle on each, prints a
  pass/fail table and writes every picture, `video.mp4`, `report.json` and `contact-sheet.png`. Look at
  `data/contact-sheet/contact-sheet.png` before calling the phase done.
- `uv run python scripts/boot_check.py`: starts `uv run content0 serve` on a free port with a throwaway
  database, checks `/health`, the built page and its assets, and stops the server.

### The demo input and the oracle

The demo brand is a test fixture, not a seed: `tests/fixtures/smalltech/` holds a guidelines document, the two
logo files and sample specs for every visual type, a carousel and a video. Nothing about that brand is in
`src/` (a scan test enforces it); tests and the two gate scripts import it through the normal path.

`tests/support/oracle.py` is an independent checker. It reads the guidelines document itself (the colour
table, the mode lines, the sizes, the margin, the font, the copy limits) and checks a render without using
content0's preflight, so the two can disagree: font and font loading, every colour of the measured page and
every dominant colour of the PNG outside the logo, the 48 px margin, the order and alignment of the anatomy,
the footer, question marks, the word and line limits, and the exact platform size.

## Develop the web app

```
ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend run dev
```

Vite serves on http://127.0.0.1:5183 and proxies `/api`, `/health`, `/auth` and `/mcp` to the server on port
8010 (start it with `uv run content0 serve`). This is a convenience only: tests and the gate always use the
built app served by the API process.

## Layout

| Path | What |
|---|---|
| `src/content0/` | The Python package: `config`, `contracts/`, `tenancy/`, `db/`, `storage/`, `llm/`, `jobs/`, `providers/`, `fonts/`, `design/`, `api/`, and the Phase 1 modules `brands/` (setup, sources, extraction), `render/`, `preflight/`, `agent/` (the production pipeline; Phase 2 adds `planning/` and `learning/`), `posts/` (posts, status, library, pack), `prompts/`, and the Phase 2 modules `calendar/`, `review/`, `properties/` |
| `migrations/` | Alembic migrations (`0001` creates every Phase 1 table, `0002` the Phase 2 tables) |
| `frontend/` | React + TypeScript + Vite + Tailwind web app, built to `frontend/dist` and served by the API process |
| `tests/` | `unit/`, `integration/`, `live/`, `e2e/ui_smoke.py`, `fakes/` (the fake LLM and renderer), `fixtures/`, `support/` (the oracle) |
| `scripts/` | `boot_check.py`, `contact_sheet.py` |
| `spec/` | The specification: the source of truth |

The bundled fonts in `src/content0/fonts/bundled/` are under the SIL Open Font License 1.1; each family's
`OFL.txt` is next to its files and `manifest.json` records where each file came from.
