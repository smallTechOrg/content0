All commands run from the repo root.

# content0

content0 is the content operations agent of the Zer0 stack. A tenant sets up a brand from its own documents
and website, and gets posts for LinkedIn, X and Instagram (single image, carousel or short motion video) whose
graphics are rendered from the brand's own design system and checked against it. A content head directs,
reviews and approves; approved posts go out through the posting service Zernio (LinkedIn company page, X,
Instagram), or by hand from a ready-to-post pack when no service is connected.

The product and the build plan are in `spec/` (`vision.md`, `roadmap.md`, `architecture.md`).

## What it is used for now: finished posts from Figma, on a schedule

1. **Connect Figma once.** Add posts › From Figma, and paste a Figma access token (steps on screen; it needs only
   "File content: read"). It is kept encrypted. `CONTENT0_FIGMA_TOKEN` does the same for a whole deployment, and Zer0
   can lend one instead.
2. **Paste the link of the Figma file.** The page with your posts is shown as pictures. Figma allows few reads on View
   seats, so content0 reads the file only when you add it, press Refresh or change the page.
3. **Choose posts, give each its caption and day, press Schedule.** The days are filled in with your next free ones.
   Several frames can become one carousel. One question shows what goes where and when; then every post is approved and
   handed to Zernio.
4. **The Calendar is the home screen**: how many posts are scheduled and until when, what still waits, "+" to add a post
   on a day, and drag a scheduled post to another day to move it.

Making posts with the agent (Create, videos, weekly planning) is hidden for now: set `CONTENT0_CREATE_ENABLED=true` and
restart to bring it back. The decisions are A232-A236 in `spec/vision.md`. Try the whole flow without Figma or Zernio:
`uv run python tests/e2e/ui_smoke.py --journey figma`.

## Where the build is

**Phase 2: calendar, backlog, weekly batch, review and approval, properties, on top of Phase 1, in local
developer mode.** What Phase 2 adds is in [Phase 2](#phase-2-calendar-weekly-batch-review-properties) below;
this table is Phase 1's.

| Real now | Labelled stub (says so on screen) |
|---|---|
| Brand setup by import: sources by paste, upload (PDF, TXT, MD), link and whole website; extraction with live steps; review and edit of the profile and the design system with provenance; bundled and uploaded fonts; logos for light and dark grounds; versions and restore; refresh from sources as a diff | Calendar, Review and Properties were stubs in Phase 1; they are real since Phase 2 |
| Production: topic, creative direction and references to a caption per channel and a single image, a carousel or a motion video, rendered in a real browser from the brand's design system data only | Connections ("Coming in phase 3"): Google Drive and Figma show "Not connected" |
| Preflight: every rule of the design system per slide, pass or fail, failures flagged and never hidden | |
| Review basics: edit, refine by instruction, change mode, size and on-image text, history and restore, `draft → in_review → approved` | (Phase 4: "Mark as published" and Performance are real; see [Phase 4](#phase-4-post-from-the-pack-numbers-by-hand)) |
| Ready-to-post pack of an approved post: caption, hashtags and files per channel, one-click copy, file and archive downloads | Google Doc and Figma sources: accepted, shown as "Needs a Zer0 connection" with what to do instead |
| Library with filters; phone width without horizontal scroll | Zer0 sign-in, MCP, publishing through a publisher, deployment (phases 3 to 5) |

content0 posts through Zernio once a key is set (see Phase 4 below); without one you post from the pack.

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

## Phase 4: post from the pack, numbers by hand

- **Approve → pack → post → paste the link.** An approved post's pack (on the post page) has, per channel, the
  caption fitted to that channel's limits with its hashtags, the files at the right size (PNG; a carousel as PDF for
  LinkedIn and numbered slides for Instagram; MP4 and GIF for a video), "Copy caption" and "Download the whole pack".
  Post it yourself, paste the live link and press **Mark as published** for each channel: the post becomes
  "Published" and the link is kept on its calendar slot. "Undo" fixes a mistake.
- **Scheduling.** A post made for a calendar slot is scheduled at the slot's time when it is approved; any approved
  post can be given a time from the pack. **Due today** (top of Calendar, and of Library when something is due)
  lists what to post now, one click from its pack.
- **Numbers.** On a published post, **Results** takes views, reactions, comments, shares, link clicks and saves per
  channel (blank means unknown). On **Performance** (under More) paste a CSV for many posts
  (`url,impressions,reactions,comments,shares,clicks,saves`; `url` is the live link). Performance shows per channel
  totals, weeks, top posts and what works in plain words with the numbers behind it; the same "what works" becomes
  learned notes and weighs the weekly batch.
- **Upload a post made elsewhere** (`/upload`, or "Made it elsewhere? Upload a post" on Create, or drop files on an
  open calendar slot): one image, several images or a PDF (a carousel), or one MP4, with the caption, channels and
  an optional time. It becomes a draft that goes through review, approval, the slot, the pack and publishing like
  any post; content0 does not redraw it but warns about sizes, slides and caption limits. Claude can push the same
  through Zer0 with the MCP tools `submit_post` and `attach_asset`.
- **Your page's LinkedIn history.** On Properties, "Import LinkedIn page export" takes the file from your page's
  Analytics → Content → Export (XLS, XLSX or CSV). Each post becomes something the page already said, with its
  numbers; importing again updates the same posts.
- **Posting through Zernio (SMA-253, A222).** LinkedIn company pages, X and Instagram are posted and read through
  the posting service Zernio (formerly Late) behind the one `Publisher` interface: one OAuth connection per page;
  text, images, PDF document carousels and video; schedule, edit, delete; webhooks; every page post read with its
  numbers through `PerformanceSource`. Key: `CONTENT0_ZERNIO_API_KEY` (deployment-wide) or the tenant's own key,
  stored encrypted. Ayrshare is the fallback provider (`CONTENT0_AYRSHARE_API_KEY` is a placeholder). Without a key
  "No publisher is connected" and the pack is the way to post; the pack stays the fallback when a hand-off fails.
  The LinkedIn API publisher stays in the code, switched off (A221). scraper0 (SMA-187) is not the posting route.
- The founder's journey, counted: `uv run python tests/e2e/ui_smoke.py --journey phase4 --tag after` (screens and
  `p4-after-effort.json` in `data/screens/`).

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

## Sign-in through Zer0

Without `CONTENT0_ZER0_ISSUER` on a loopback host, content0 runs in developer mode (no login, one tenant). Set these
to make "Sign in with Google" through Zer0 the only login (required outside `local`/`test`):

| Variable | Value |
|---|---|
| `CONTENT0_ZER0_ISSUER` | Zer0's public URL, e.g. `https://zer0.smalltech.in` |
| `CONTENT0_ZER0_CLIENT_ID` | `content0` (the default) |
| `CONTENT0_ZER0_CLIENT_SECRET` | the client secret Zer0 issued for content0 |
| `CONTENT0_ZER0_TENANTS` | the Zer0 tenants this deployment serves, comma-separated (`*` for any) |
| `CONTENT0_SECRET_KEY` | a long random value; seals the session cookie and the stored delegations |
| `CONTENT0_PUBLIC_URL` | content0's public address, e.g. `https://content0.smalltech.in` |
| `CONTENT0_SESSION_HOURS`, `CONTENT0_SESSION_RECHECK_MINUTES`, `CONTENT0_COOKIE_SECURE` | session length (12), minutes before the role is re-checked with Zer0 by a silent sign-in (10), and the Secure flag (on by itself for https) |

Register this redirect URI for the `content0` client in Zer0, exactly: `<CONTENT0_PUBLIC_URL>/auth/zer0/callback`
(on a laptop, the address you open, e.g. `http://127.0.0.1:8010/auth/zer0/callback`). Sign out is `/auth/logout`;
it ends content0's session only. A role changed in Zer0 applies at the next sign-in.

## Connections through Zer0

With `CONTENT0_ZER0_ISSUER` set, brand sources of kind Google Doc and Figma are read with access Zer0 lends for a
moment (token exchange); content0 stores no Google or Figma credentials. In Zer0, a tenant admin:

- enables the agent link `content0 → google` with the scope `google:drive.read` (Docs, Sheets and Slides are read
  through Drive's export; PDF, Word, TXT and MD files in Drive are downloaded). People are covered by the tenant's
  Google Workspace access, or connect Google on their own `/me` page;
- enables the agent link `content0 → figma` with the scope `figma:read`, and stores the tenant's Figma personal
  access token (read-only scopes) on `/admin/t/<tenant>/connections`. Files must be visible to that Figma account.

A Figma file gives the brand import its colour styles and colour variables (the palette), its text styles (fonts and
text roles), its logos (attached to an empty light or dark ground, never replacing one) and up to 12 frames as
references; each value is quoted in the source's text, so the proposal marks it "From source". Until a link or the
connection is in place, the source shows "Needs a Zer0 connection" with Zer0's reason and a link to the
connections page; download as PDF and upload, or paste, stays the way around it. In developer mode both stay "not
connected".

## MCP (Slack and Claude through Zer0)

`POST /mcp` is content0's MCP server (streamable HTTP, stateless, JSON answers) for Zer0. Every request needs
`Authorization: Bearer <CONTENT0_MCP_TOKEN>` (comma-separated tokens allowed, for rotation); with no token set the
endpoint answers 401 to everyone. Every `tools/call` also carries `X-Zer0-Identity`, verified against
`CONTENT0_ZER0_ISSUER` for a tenant in `CONTENT0_ZER0_TENANTS`, and runs as that person with their content0 role.
Links in the answers start with `CONTENT0_PUBLIC_URL`. The tools (`list_brands`, `create_post`, `list_calendar`,
`propose_week`, `list_review_queue`, `review_post`, `get_ready_to_post_pack`) and their roles are listed in
`spec/capabilities/zer0-integration.md`. In Zer0, put the same token in `zer0-mcp-token-content0`.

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

## Deploy

content0 runs as one Cloud Run service per stage in `ai-agent-boilerplate0` (us-central1): `content0-staging`
(https://content0-staging-a23rjysfbq-uc.a.run.app, not in use yet) and `content0-production`
(https://content0-production-a23rjysfbq-uc.a.run.app until `content0.smalltech.in` exists).
The cloud resources (runtime service account, database and user on `ai-agent-db`, bucket, Cloud Tasks queue,
scheduler tick, secrets, public access) are Terraform in smallTechOrg/infra; this repo only builds and rolls the
image. The go-live steps are in `spec/roadmap.md` › "Go live: production first".

- **Image** (`Dockerfile`): the web app built with Node 22, Python 3.12 with the locked dependencies, Playwright's
  Chromium with its system libraries, ffmpeg, the bundled fonts, a non-root user; `content0 serve` on `$PORT`.
  Migrations run when a new revision starts (`CONTENT0_AUTO_MIGRATE=true`).
- **Self-check**: `content0 selfcheck` renders a sample image and a two-second video on a throwaway database and
  exits non-zero unless the browser, ffmpeg and the fonts work.
  ```
  docker build -t content0:gate .
  docker run --rm -e CONTENT0_ENV=test content0:gate content0 selfcheck
  ```
- **Runtime settings**: `CONTENT0_FILES_BACKEND=gcs` with `CONTENT0_FILES_BUCKET` (private bucket, files cached
  locally for ffmpeg and downloads); `CONTENT0_JOB_MODE=cloud_tasks` with `CONTENT0_CLOUD_TASKS_QUEUE` and
  `CONTENT0_INTERNAL_TOKEN`: each job is a Cloud Tasks HTTP task to `POST /internal/jobs/{id}/run`, and Cloud
  Scheduler calls `POST /internal/tick` every minute (stale runs, previews, the weekly batch, property reads,
  learning). Both routes need `Authorization: Bearer <internal token>` and answer 404 when no token is set; the tick
  also takes Google's token of `CONTENT0_TICK_SERVICE_ACCOUNT`, which is how Cloud Scheduler signs in.
  `CONTENT0_ENV=production` refuses to start with SQLite, inline jobs, a non-https public URL or insecure cookies.
- **CI** (`.github/workflows/ci.yml`): ruff; web app typecheck, lint and build; pytest on SQLite and again on
  Postgres 17 (`--require-postgres`); `alembic upgrade head`, `check` and `downgrade base` on Postgres; the image
  build and `selfcheck` inside it.
- **Deploy**: `deploy-staging.yml` on Run workflow from any branch;
  `deploy-production.yml` on Run workflow from `main` or a `v*` tag. Both run CI, build and push
  `us-central1-docker.pkg.dev/ai-agent-boilerplate0/content0/app:<sha>-<run>`, then `deploy/deploy.sh`: settings
  and secrets on the service, and `/health` until it reports the deployed commit. By
  hand: `STAGE=staging deploy/deploy.sh --build` (or `--dry-run` to print the commands).
- **Rollback**: `gcloud run services update-traffic content0-<stage> --region us-central1 --to-revisions
  <revision>=100`. The database is not rolled back with it.

## Layout

| Path | What |
|---|---|
| `src/content0/` | The Python package: `config`, `contracts/`, `tenancy/`, `db/`, `storage/`, `llm/`, `jobs/`, `providers/`, `fonts/`, `design/`, `api/`, and the Phase 1 modules `brands/` (setup, sources, extraction), `render/`, `preflight/`, `agent/` (the production pipeline; Phase 2 adds `planning/` and `learning/`), `posts/` (posts, status, library, pack), `prompts/`, and the Phase 2 modules `calendar/`, `review/`, `properties/` |
| `migrations/` | Alembic migrations (`0001` creates every Phase 1 table, `0002` the Phase 2 tables) |
| `frontend/` | React + TypeScript + Vite + Tailwind web app, built to `frontend/dist` and served by the API process |
| `tests/` | `unit/`, `integration/`, `live/`, `e2e/ui_smoke.py`, `fakes/` (the fake LLM and renderer), `fixtures/`, `support/` (the oracle) |
| `scripts/` | `boot_check.py`, `contact_sheet.py`, `zernio_live_check.py` |
| `spec/` | The specification: the source of truth |

The bundled fonts in `src/content0/fonts/bundled/` are under the SIL Open Font License 1.1; each family's
`OFL.txt` is next to its files and `manifest.json` records where each file came from.

## Posting through Zernio

The decisions are A222-A229 in `spec/vision.md`; the real API is described in `spec/integrations/zernio.md`.

- **Connect.** Go to Connections › Posting service and paste the Zernio API key (admin only). content0 checks the
  key, keeps it encrypted and afterwards shows only its last 4 characters. A brand may use its own key. Then, per
  brand, "Connect LinkedIn page / X / Instagram" opens Zernio's own connect screen; the person connecting LinkedIn
  must be a page admin. After that, pick the account for each channel. A LinkedIn personal profile cannot be picked.
  Each channel shows one of: not connected, connected, needs reconnecting, error.
- **Publish.** An approved post offers "Publish now" and "Schedule", each with a confirm step listing what goes
  where. A scheduled post is handed to Zernio at once, so it goes out even if content0 is down. It shows on the
  Calendar and can be rescheduled or cancelled, but not within 2 minutes of its time. The ready-to-post pack stays
  the fallback.
- **Never twice.** Each hand-off carries the publication's key as `Idempotency-Key` and `externalId`. After a
  timeout, content0 looks the post up by that key before it tries again.
- **Webhook.** Zernio calls `POST /hooks/zernio/{tenant}/{connection_id}`, signed with HMAC-SHA256 of the body in
  `X-Zernio-Signature`. content0 registers it itself when `CONTENT0_PUBLIC_URL` is https. Otherwise, add the address
  shown on Connections in Zernio by hand. The tick polls as the fallback.
- **Read.** "Read from Zernio" on a LinkedIn, X or Instagram property, and the daily tick, bring in every post on the
  page as "already said", with numbers kept as history. The same read puts them on the Calendar as "Published"
  chips, and adds posts scheduled in Zernio outside content0 as read-only "Scheduled in Zernio" chips (A230). The
  MCP tool `publish_post` publishes now or schedules.
- **Settings.** `CONTENT0_PUBLISHER=zernio` is the default (`none` turns it off).
  - `CONTENT0_ZERNIO_API_KEY` is a deployment-wide key, kept in the secret store and never in the repo. It is used
    when a tenant has pasted none.
  - `CONTENT0_ZERNIO_WEBHOOK_SECRET` is optional.
  - `CONTENT0_ZERNIO_API_BASE` is pointed at the fake in tests.
  - `CONTENT0_AYRSHARE_API_KEY` is a placeholder: no Ayrshare provider is built.
- **Live check** (run by hand, once):
  1. `uv run python scripts/zernio_live_check.py --list` (read-only).
  2. `uv run python scripts/zernio_live_check.py --i-understand --account <page account id>`. This schedules one
     test post 48 hours ahead, reads it back, deletes it, then reads the page's posts and numbers.
- **Going live.** Create the Zernio account. Become an admin of the LinkedIn page. Connect the page in Zernio. Put
  the key in the secret store as `CONTENT0_ZERNIO_API_KEY`, or paste it on Connections. Run the live check. Pick the
  page on Connections.
