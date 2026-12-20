All commands run from the repo root.

# content0

content0 is the content operations agent of the Zer0 stack. A tenant sets up a brand from its own documents
and website, and gets posts for LinkedIn, X and Instagram (single image, carousel or short motion video) whose
graphics are rendered from the brand's own design system and checked against it. A content head directs,
reviews and approves; approved posts are posted by hand from a ready-to-post pack.

The product and the build plan are in `spec/` (`vision.md`, `roadmap.md`, `architecture.md`).

## Where the build is

**Phase 1: brand setup and great posts, in local developer mode.**

| Real now | Labelled stub (says so on screen) |
|---|---|
| Brand setup by import: sources by paste, upload (PDF, TXT, MD), link and whole website; extraction with live steps; review and edit of the profile and the design system with provenance; bundled and uploaded fonts; logos for light and dark grounds; versions and restore; refresh from sources as a diff | Calendar, Review, Properties ("Coming in phase 2") |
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
   Verify: `uv run alembic current` prints `0001 (head)`.

## Run

```
uv run content0 serve
```

Open http://127.0.0.1:8010/. With no brand yet the setup wizard opens. Verify from a second terminal:
`curl -s http://127.0.0.1:8010/health` prints `{"status":"ok","version":"dev"}`.

Try it:

1. Name a brand, add your guidelines (upload or paste) and your website, press Extract and watch the steps
   (about a minute).
2. Review the profile and the design system, change something, attach the fonts, upload the two logos, render
   a preview, save. The brand page shows "Version 1" and "Ready for posts".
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

## Test: the Phase 1 gate

Run in this order; all must pass.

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
uv run python tests/e2e/ui_smoke.py
uv run python scripts/contact_sheet.py --out data/contact-sheet
uv run python scripts/boot_check.py
test ! -e app && test ! -e legacy
```

- `uv run pytest -q` (about three minutes): unit and integration tests on a throwaway database with a fake LLM,
  the real Chrome and the real ffmpeg. It never reads `.env`. It includes tenant isolation with two tenants at
  the session, file, job and HTTP layers (`tests/integration/test_isolation_http.py` walks every mounted
  `/api` route; a new route without a probe fails it), the demo import and renders
  (`tests/integration/demo/`), the pack, XSS payloads, the "no brand values in code" scan, and the proof that
  `data/content0.db` is untouched.
- `uv run pytest -q -m live` (about five minutes): the real LLM through `.env`: a real import of the demo
  guidelines whose design system is asserted value by value, a real image for LinkedIn and X, a real
  carousel. It fails, it does not skip, when `CONTENT0_LLM_*` are missing.
- `uv run python tests/e2e/ui_smoke.py [screenshot_dir]` (about five minutes): starts its own server on a free
  port with a throwaway database and file directory and drives Chrome through the whole journey with the real
  LLM, from the wizard to the pack, a carousel and a video, then every visited page at 390 px. It exits
  non-zero on any JS console error, page error, blocking dialog, failed step or horizontal overflow.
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
| `src/content0/` | The Python package: `config`, `contracts/`, `tenancy/`, `db/`, `storage/`, `llm/`, `jobs/`, `providers/`, `fonts/`, `design/`, `api/`, and the Phase 1 modules `brands/` (setup, sources, extraction), `render/`, `preflight/`, `agent/` (the production pipeline), `posts/` (posts, status, library, pack), `prompts/` |
| `migrations/` | Alembic migrations (`0001` creates every Phase 1 table) |
| `frontend/` | React + TypeScript + Vite + Tailwind web app, built to `frontend/dist` and served by the API process |
| `tests/` | `unit/`, `integration/`, `live/`, `e2e/ui_smoke.py`, `fakes/` (the fake LLM and renderer), `fixtures/`, `support/` (the oracle) |
| `scripts/` | `boot_check.py`, `contact_sheet.py` |
| `spec/` | The specification: the source of truth |

The bundled fonts in `src/content0/fonts/bundled/` are under the SIL Open Font License 1.1; each family's
`OFL.txt` is next to its files and `manifest.json` records where each file came from.
