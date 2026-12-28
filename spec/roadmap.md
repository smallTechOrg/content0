# Roadmap: content0

What is built, in which order, by which parallel slices, and how each step is proven. The product is described
in `vision.md`; the binding input is `brief.md`.

## History

The repo held a single-tenant prototype before this plan. It is the source of reusable parts, not the structure.

| Earlier phase | What it shipped | What is carried over |
|---|---|---|
| Phase 1: text generation | one profile, one LLM call per request | the OpenAI-compatible gateway settings `CONTENT0_LLM_*` |
| Phase 2: brands, knowledge, multi-step agent, refine and approve | brands with a knowledge base, the pipeline context → plan → draft → review → save with live progress, refine, edit, approve, library | batches of 3-4 with split-and-retry and "review never fails the run" (`app/agent.py`); tolerant JSON parsing and truncation handling (`app/llm.py`); chunking and search (`app/db.py`, `app/sources.py`); the fake-LLM tests; the self-hosting real-browser smoke test |
| Phase 3: branded graphics | four Pillow templates, colours, font, logo, footer | the text-fitting rule and the contrast logic (`app/graphics.py`) |

The numbering below starts again at Phase 1 for the multi-tenant product.

## Success criteria (MVP = Phases 1 to 5)

- A new tenant can set up a brand from its own documents and website in one sitting and get posts whose images
  pass every check derived from its own guidelines.
- A content head can plan a week, direct, review and approve posts for a team in one place, with no spreadsheet.
- No request, job or file access can reach another tenant's data (proven by tests with two tenants).
- Everything works without Zer0 connections by upload and paste; with them, setup and refresh are faster. "Not
  connected" is always a clean state.
- Every approved post can be posted by hand from its ready-to-post pack and marked as published with its live
  link. With a Zernio key, approved posts are posted and the page's posts and numbers are read through Zernio
  behind one interface (SMA-253); "No publisher connected" stays a clean state.
- content0 meets the Zer0 agent standard and is in the registry.

## Out of scope for the MVP

- Channels other than the LinkedIn company page, X and Instagram; personal LinkedIn profiles.
- Any integration of our own with a network's API (LinkedIn, X, Instagram or other), and any network connection
  lent by Zer0 (A52, A60). Posting and reading go through Zernio (A222); the LinkedIn page publisher stays dormant
  (A221).
- scraper0 (Linear SMA-187) as the posting or reading route; its `recent_activity` is at most an optional extra
  reader. An Ayrshare provider (the fallback) is not built.
- The Content Board: parked.
- Paid advertising, comment moderation, social inbox, influencer tools.
- AI-generated photos or illustrations, stock imagery, video with footage or audio, voice-over.
- Long-form writing (blog articles, newsletters) as outputs. Long content is an input to repurpose.
- X threads (A15), captions in several languages per post (A24), A/B variants beyond the two image options.
- Billing, per-tenant plans and quotas. The usage ledger records what a future quota would need.
- A design tool: content0 renders from a design system; it does not replace Figma.

## Phases of Development

Order as in the brief. Every phase ends with its gate green, the tree committed, the README updated, and a
person testing the hand-off before the next phase starts.

Run and test commands are given from the repo root. Node commands carry `ASDF_NODEJS_VERSION=22.16.0`.
The app's run command is `uv run content0 serve` (http://127.0.0.1:8010/).

---

### Scaffold: runnable skeleton with every shared contract

**Goal.** The new tree boots, migrates, serves the built SPA shell and answers `/health`; every contract that
Phase 1 slices share is in place so they only fill in their own modules.

**One slice (serial, before anything else). It owns:**

- Root: `pyproject.toml`, `uv.lock`, `.python-version`, `.tool-versions`, `alembic.ini`, `.env.example`,
  `.gitignore`, `README.md`.
- `migrations/**` with `0001_baseline.py` creating every Phase 1 table of `data.md`.
- `src/content0/`: `__init__.py`, `__main__.py`, `cli.py`, `config.py`, `logging.py`, `ids.py`, `clock.py`,
  `errors.py`, `deps.py`, `channels.py`, `contracts/**`, `tenancy/**`, `db/**`, `storage/files.py`, `llm/**`, `jobs/**`,
  `providers/base.py` (with the `Publisher` and `PerformanceSource` protocols and their models),
  `providers/registry.py`, `providers/not_connected.py` (with `NoPublisher` and `NoPerformanceSource`, selected
  by `CONTENT0_PUBLISHER=none` and `CONTENT0_PERFORMANCE_SOURCE=none`), `fonts/**` (catalogue, the six
  bundled families as variable TTF files, each with its `OFL.txt`, and `manifest.json`), `design/**`,
  `posts/revisions.py`, `api/app.py`, `api/envelope.py`, `api/errors.py`, `api/spa.py`, and the complete routes
  `api/routes/health.py`, `session.py`, `jobs.py`, `files.py`, `usage.py`.
- The bundled font files are downloaded once from each family's official open-source repository and committed
  with their licence files; nothing is fetched at run time.
- Stubs that Phase 1 slices take over (created here with the signatures of `architecture.md`, bodies raising
  `NotImplementedError`, routers empty but mounted): `brands/*.py`, `providers/standalone.py`, `render/*.py`,
  `preflight/runner.py`, `preflight/spec_check.py`, `agent/*.py`, `posts/service.py`, `posts/status.py`, `posts/library.py`,
  `posts/pack.py`,
  `api/routes/brands.py`, `sources.py`, `brand_assets.py`, `extraction.py`, `posts.py`, `references.py`.
- `frontend/`: `package.json`, `package-lock.json`, `tsconfig.json`, `vite.config.ts`, `eslint.config.js`,
  `index.html`, `src/main.tsx`, `src/app/**`, `src/api/**` (client, every type of `api.md`, job polling),
  `src/ui/**`, `src/styles/**`, `src/features/stubs/**` (the labelled stub pages), and one placeholder entry
  component per Phase 1 feature (`features/setup/index.tsx`, `brands/index.tsx`, `create/index.tsx`,
  `posts/index.tsx`, `library/index.tsx`) that the router already imports.
- `tests/conftest.py`, `tests/fakes/fake_llm.py`, `tests/unit/core/**` (settings, ids, contracts round-trips,
  design-system validation, colour maths, JSON tools, job runner, the "no brand values in code" scan, the
  session-import guard, the registry returning `NoPublisher` and `NoPerformanceSource` in state `not_connected`
  and start-up refusing an unknown `CONTENT0_PUBLISHER`), `tests/integration/core/**` (health, session, files, jobs, tenant isolation at the
  session, file and job layers with tenants `alpha` and `beta`), `tests/live/test_llm_live.py`.
- `scripts/boot_check.py`.
- The move of `app/`, `tests/test_app.py`, `tests/ui_smoke.py` and the old `tests/conftest.py` to `legacy/` (A31).

**Gate (all must pass):**

```
uv sync
ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend ci
ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend run typecheck
ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend run lint
ASDF_NODEJS_VERSION=22.16.0 npm --prefix frontend run build
uv run ruff check src tests scripts
uv run alembic upgrade head && uv run alembic current
uv run python -m content0.llm.check
uv run pytest -q
uv run pytest -q -m live
uv run python scripts/boot_check.py
```

- `uv run alembic current` prints `0001 (head)`.
- `content0.llm.check` makes one minimal real call per configured model and prints
  `LLM OK model=<slug> latency_ms=<n>`; it never prints the key.
- `scripts/boot_check.py` starts the documented command (`uv run content0 serve`) as a subprocess on a free
  port with a throwaway database and file directory, waits for `GET /health` to answer
  `{"status": "ok", "version": "dev"}`, checks that `/` returns the built page and that its linked JS and CSS
  return 200 and are not empty, checks that a log line `http_request` was written, checks that
  `data/content0.db` (when present) has the same size and modification time as before, then stops the server.

**How a person tests it.** Run `uv run content0 serve`, open http://127.0.0.1:8010/ : the shell with the
navigation, "Developer mode · tenant local", and placeholder pages. Nothing else works yet.

---

### Phase 1: Brand setup and great posts (local developer mode)

**Goal.** In developer mode, a person sets up a brand by import, reviews and saves its profile and design
system, and produces posts for LinkedIn, X and Instagram as a single image, a carousel or a short motion video,
with every check shown per asset, and with edit, refine, history and the first statuses. An approved post
offers its ready-to-post pack: copy the caption and hashtags, download the files.

**Delivers exactly:**

1. Brand setup by import (`capabilities/brand-setup.md`): create a brand; add sources by paste, upload (PDF, TXT,
   MD), URL and website; Google Doc and Figma source kinds exist with a clean "Needs a Zer0 connection" state;
   run the extraction; review and edit the proposed profile and design system; save. Fonts: uploads plus the
   bundled open-licence set by name (Montserrat included, with its licence). Logos: uploads per brand for light
   and dark grounds (SVG and PNG).
2. Production (`capabilities/production.md`): topic, optional creative direction and references → a caption per
   chosen channel → single image, carousel or motion video, chosen or requested. Renderer and preflight driven
   only by the brand's design system data.
3. Preflight (`capabilities/preflight.md`) per asset with pass or fail per rule; failures flagged, never hidden.
4. Review basics (`capabilities/review-workflow.md`, Phase 1 part): edit, refine by instruction, version
   history, statuses `draft → in_review → approved`, creative-direction overrides (layout, mode, size, angle).
   With it, the ready-to-post pack of an approved post (`capabilities/publishing-performance.md`, Phase 1 part;
   `api.md` › Ready-to-post pack): per channel the caption, hashtags and files, one-click copy, download of each
   file and of the pack as one archive. "Mark as published" is a labelled stub until Phase 4 (A59).
5. Web app (`ui.md`): setup wizard, brand page, create flow with live step progress, post page with assets
   (image, carousel slides, video player) and the pack panel, library. Phone width without horizontal scroll,
   no blocking dialogs, all model and user text escaped. Calendar, Review, Properties, Performance and
   Connections are labelled stubs.
6. Demo input, not a seed: the smallTech guidelines and logo files are test fixtures. A test and the live gate
   import them through the normal path and assert that the produced graphics pass the checks derived from that
   document.

**Independent slices.** Disjoint paths. All start from the scaffold's contracts; "depends on" names the
contracts a slice consumes from another slice (stubbed by the scaffold, faked in the slice's own tests), so A
to H build concurrently. Slice I integrates and runs last.

| Slice | Owns (only these paths) | Builds | Depends on |
|---|---|---|---|
| **P1-A Brands, sources, knowledge, assets** | `src/content0/brands/service.py`, `sources.py`, `website.py`, `textio.py`, `knowledge.py`, `assets.py`; `src/content0/providers/standalone.py`; `src/content0/api/routes/brands.py`, `sources.py`, `brand_assets.py`; `tests/unit/brands/**`; `tests/integration/brands/**` | Brand CRUD, versions (save, list, restore), readiness, `load_bundle`; source creation and ingestion (paste, upload, URL, website crawl with colour and font harvest, the needs-connection kinds); chunking and BM25 search; font upload and bundled attach; logo upload with SVG sanitising; the validate and preview routes | Renderer and preflight contracts for the preview route (C, D) |
| **P1-B Brand extraction** | `src/content0/brands/extract.py`, `provenance.py`, `jobs.py`; `src/content0/prompts/brand/**`; `src/content0/api/routes/extraction.py`; `tests/fakes/replies_brand.py`; `tests/unit/extraction/**`; `tests/integration/extraction/**`; `tests/fixtures/extraction/**` | The `brand_extract` job (`agent.md` › Brand import): digest, profile, tokens, rules, validate and repair, evidence verification, font resolution, proposals, refresh diff with manual edits kept | `brands.sources.ingest_pending` (A) |
| **P1-C Renderer** | `src/content0/render/**`; `tests/unit/render/**`; `tests/integration/render/**`; `tests/fixtures/render/**` | Document builder and templates for the anatomy and the six visual types in both flows; in-page fitting and DOM report; offline request routing for fonts and logos; image and carousel rendering; video timeline, frame stepping, motion CSS validation, preset motion, render check; MP4, GIF and PDF export | — |
| **P1-D Preflight** | `src/content0/preflight/**`; `tests/unit/preflight/**`; `tests/fixtures/preflight/**` | `run_preflight` and every rule of `capabilities/preflight.md` over `DomReport` and PNG; `fixable_failures`; `check_spec` (brand rules a spec breaks, before rendering) | — (tests use recorded `DomReport`s) |
| **P1-E Agent pipeline** | `src/content0/agent/**`; `src/content0/prompts/production/**`; `tests/fakes/replies_production.py`, `tests/fakes/fake_renderer.py`; `tests/unit/agent/**`; `tests/integration/agent/**` | `run_production`, `run_refine`, `rerender`, the three job handlers, batching with split-and-retry, the design-fix and motion loops, persistence of captions, assets, renditions, exports | `load_bundle`, `knowledge.search` (A); renderer (C); preflight (D) |
| **P1-F Posts service and API** | `src/content0/posts/service.py`, `status.py`, `library.py`, `pack.py`; `src/content0/api/routes/posts.py`, `references.py`; `tests/unit/posts/**`; `tests/integration/posts/**` | Create (row and job), detail assembly, caption edit, spec edit, option select, refine and restore submission, status rules with roles and the approval override, references, library filters; the ready-to-post pack: `GET /api/posts/{id}/pack` and `GET /api/posts/{id}/pack.zip` (`build_pack`, `build_pack_zip`, `extract_hashtags`), tested over posts whose captions, assets, renditions and exports are inserted as rows and files by F's own fixtures | `check_spec` (D); job kinds handled by E (submitted, not executed, in F's tests) |
| **P1-G Web: setup wizard and brand page** | `frontend/src/features/setup/**`, `frontend/src/features/brands/**` | The wizard's seven steps, the profile and design-system editors with provenance chips and live validation, the preview panel, fonts and logos, the brand page tabs, proposal diff | API contract only (`api.md`) |
| **P1-H Web: create, post, library** | `frontend/src/features/create/**`, `frontend/src/features/posts/**`, `frontend/src/features/library/**` | The create form with creative direction and references, live run progress, plan, captions with edit and refine, the asset panel for image options, carousel and video, the checks list, spec editor, history, status actions, the pack panel (`frontend/src/features/posts/pack/**`: copy caption, copy hashtags, file downloads, archive links, the labelled "Mark as published" stub), library | API contract only (`api.md`) |
| **P1-I Demo, end-to-end, contact sheet, clean-up** (after A to H) | `tests/fixtures/smalltech/**`; `tests/support/oracle.py`; `tests/integration/demo/**`; `tests/integration/test_isolation_http.py`; `tests/live/test_brand_live.py`, `tests/live/test_production_live.py`; `tests/e2e/ui_smoke.py`; `scripts/contact_sheet.py`; `README.md`; deletion of `legacy/` | The fixture copies (guidelines, both logos, recorded extraction replies, sample specs); the independent oracle; the demo tests; the two-tenant HTTP walk over every route; live tests; the browser journey; the contact sheet; README for Phase 1; removing the old structure | everything above |

Rules for the slices:

- A slice edits only its paths. A needed change to a scaffold contract is raised to the orchestrator, made in
  the spec first, then in the contract, and the affected slices are re-run.
- Shared front-end code (`src/api`, `src/ui`, `src/app`) is scaffold-owned. A component only one feature needs
  lives in that feature's directory.
- Each slice ships tests for its own module against fakes; no slice's tests need another slice's code.

**What the demo tests assert (slice I).** `tests/support/oracle.py` reads
`tests/fixtures/smalltech/guidelines.md` itself (the colour table, the mode lines, the sizes line, the margin)
and checks renders without using content0's preflight, so the two can disagree:

- every text layer's family is the guideline's font and that font really loaded;
- every colour in the DOM report, and every dominant colour of the PNG outside the logo box, is one of the
  listed hex values;
- every text, shape and logo box is at least 48 px inside the canvas;
- the anatomy is in order: logo, series label, headline, one hero visual, source footer; logo and footer centred,
  headline left; the footer starts with "Source:";
- no "?" on the image; at most 35 words in headline plus visual; headline at most 3 lines;
- the PNG is exactly one of the listed platform sizes;
- and content0's own preflight report passes for the same asset.

`tests/integration/demo/` does this with the fake LLM replaying recorded replies (import through the HTTP API:
create brand, upload the guidelines file, upload both logos, extract, save; then produce one image per visual
type in both modes, one carousel, one video). `tests/live/` does it with the real LLM: it also asserts the
extracted design system itself (the listed hex values present, exactly one font family, weights 800, 600 and
400 on headline, label and body, safe margin 48, the six sizes with exact dimensions and flows, the six visual
types, `max_words` 35, question marks forbidden, a footer template starting "Source:"), then produces one image
for LinkedIn and X and one carousel and checks them with the oracle.

**Gate (all must pass, in this order):**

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

What each proves:

- `uv run pytest -q`: unit and integration tests with the fake LLM, real database, real Chromium and ffmpeg;
  includes tenant isolation with two tenants at the session, file, job and HTTP layers, the demo import, the
  ported failure cases (bad JSON once, truncated multi-item replies, broken review), XSS payloads in every text
  field, the "no brand values in code" scan, the ready-to-post pack (contents, archive layout, refusal before
  approval and after an edit), and the check that `data/content0.db` is untouched.
- `uv run pytest -q -m live`: the real LLM through `.env`; fails, not skips, when `CONTENT0_LLM_*` are missing.
- `tests/e2e/ui_smoke.py`: starts its own server (`uv run content0 serve`) on a free port with a throwaway
  database and file directory, drives the installed Chrome through the whole journey below with the real LLM,
  and exits non-zero on any JS console error, page error, `dialog` event, failed step, or horizontal overflow at
  390 px on any visited page. It saves screenshots to the directory given as its first argument (a temporary
  one by default). Journey: wizard (name; upload the guidelines; add a pasted source; add a Google Doc link and
  see "Needs a Zer0 connection"; extract with live steps; edit one profile field; see the palette and render a
  preview; attach the bundled font; upload both logos; save) → brand page shows version 1 → create an image post
  for LinkedIn and X with a topic that contains numbers and an `<img onerror>` payload, mode chosen, an angle
  given → live steps to the end → captions for both channels, two image options, a size tab per size, the check
  list with every rule passed → edit a caption → refine it ("shorter") → change the mode in the spec editor and
  re-render → history shows the revisions → the pack panel says "Approve this post to get its ready-to-post
  pack." → submit for review → approve → the pack panel shows a block for LinkedIn and for X, each caption
  equal to the caption shown above it; "Copy caption" raises the toast "Caption copied" and the clipboard
  (read through the browser's granted clipboard permission) equals that caption; each listed file answers 200
  with a non-empty body; the "whole pack" archive answers 200, opens as a zip and contains
  `linkedin/caption.txt`, `x/caption.txt` and one PNG in each folder; "Mark as published" is disabled and
  labelled "Coming in phase 4" → library shows the post as approved and the status filter works → create a
  carousel (slides visible, PDF link) → create a video (the player's duration is greater than zero, GIF link)
  → the five stub pages show their labels, and the Connections stub lists no network.
- `scripts/contact_sheet.py`: imports the fixture through the normal path with the real LLM, then renders, with
  the imported design system and the sample specs in `tests/fixtures/smalltech/specs/`, every allowed visual
  type in light and in dark, one carousel, and six evenly spaced frames of one motion video; runs preflight and
  the oracle on each; writes each file and `contact-sheet.png` to the output directory; prints a pass/fail
  table; exits non-zero on any failure. A person looks at the sheet before the phase is declared done.
- `scripts/boot_check.py`: the documented run command boots and serves the built app (as in the scaffold).
- The last line proves the old structure is gone.

**How a person tests it.** `uv run content0 serve`, open http://127.0.0.1:8010/.

1. The wizard opens. Name a brand, add your guidelines (upload or paste) and your website, press Extract and
   watch the steps.
2. Review the profile and the design system; change something; render a preview; attach fonts; upload the two
   logos; save.
3. Create: give a topic with a number or two, pick LinkedIn and X, leave format on Auto, add an angle. Watch the
   steps. On the post: read the plan, the captions, the two image options, the checks.
4. Edit a caption, refine it, change the mode, re-render, restore an older revision.
5. Submit for review, approve. Find the post in the library.
6. On the approved post, open "Ready-to-post pack": copy the LinkedIn caption and paste it somewhere, copy the
   hashtags, download one image, download the whole pack and open the archive.
7. Create a carousel and a video for the same brand.
8. Resize the window to phone width on each page.

Real: everything above. Labelled stubs: Calendar, Review, Properties, Performance, Connections, and the "Mark
as published" button on the pack ("Coming in phase 4"). Google Doc and Figma sources say "Needs a Zer0
connection". Nothing is posted to any network by content0: you post from the pack.

---

### Phase 2: Calendar, backlog, weekly batch, review and approval, properties

**Goal.** The content head runs the week inside content0: themes and cadence on a calendar, a backlog of ideas,
a weekly batch the agent proposes and the content head curates, a review queue with comments and final
approval, and properties that feed repurposing and show gaps.

**Capabilities:** `calendar-planning.md`, `review-workflow.md` (full), `properties.md`, and learning from
approvals and edits (`agent.md` › Learning).

> **Assumed (A46):** every phase after the first starts with a small contracts slice that runs alone: the
> migration, the models, the contract and API types, empty routers and placeholders. The other slices then run
> concurrently on disjoint paths, and an integration slice runs last.

**Slices.** `P2-0` runs first and alone; the others run concurrently after it; `P2-I` runs last.

| Slice | Owns | Builds | Depends on |
|---|---|---|---|
| **P2-0 Contracts** | `migrations/versions/0002_*.py`; additions to `src/content0/db/models.py`, `contracts/**`, `jobs/registry.py`; `frontend/src/api/types.ts`; empty routers and feature placeholders for this phase; `spec/api.md` Phase 2 shapes | Tables of `data.md` › Phase 2, status additions, job kinds `weekly_batch`, `repurpose_item`, `property_refresh`, `learn_notes`, API types | — |
| **P2-A Calendar and backlog** | `src/content0/calendar/**`; `api/routes/calendar.py`, `ideas.py`; tests | Themes, cadence rules, slot generation, idea backlog with priority and pinning, slot ↔ post links, time zone per tenant | P2-0 |
| **P2-B Planning agent** | `src/content0/agent/planning/**`; `prompts/planning/**`; `api/routes/weekly_batches.py`; tests | `weekly_batch` (collect, coverage, candidates, rank, assign), curation state, produce through `run_production`; gap suggestions | P2-0; calendar and properties read through their models |
| **P2-C Review workflow** | `src/content0/review/**`; `src/content0/posts/status.py` (taken over from Phase 1); `api/routes/review.py`, `notifications.py`; tests | `changes_requested`, comments with anchors, the queue, bulk approve of fully passing posts, in-app notifications, audit | P2-0 |
| **P2-D Properties and repurposing** | `src/content0/properties/**`; `prompts/repurpose/**`; `api/routes/properties.py`; tests | Property registry, ingestion (sitemap, RSS, URL, pasted or CSV post history), item index in the knowledge search, `repurpose_item`, "already said" links | P2-0 |
| **P2-E Learning** | `src/content0/agent/learning/**`; `prompts/learning/**`; `api/routes/memory.py`; tests | `learn_notes` job, `brand_memory` with evidence and switches, notes and approved examples in the direction block | P2-0 |
| **P2-F Web: calendar and backlog** | `frontend/src/features/calendar/**` | Month and week views, themes, cadence editor, backlog panel, weekly batch curation | API contract |
| **P2-G Web: review** | `frontend/src/features/review/**`; additions inside `features/posts/review/**` | Queue, comment threads, request changes, approve, notifications | API contract |
| **P2-H Web: properties and learned notes** | `frontend/src/features/properties/**`, `features/brands/memory/**` | Properties, items, repurpose picker, coverage matrix, learned notes | API contract |
| **P2-I End-to-end and live** | `tests/e2e/ui_smoke.py` (journey `phase2`), `tests/live/test_planning_live.py`, `tests/integration/test_isolation_http.py`, `README.md` | The Phase 2 journey, live planning test, isolation walk over the new routes | all |

**Gate:**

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
uv run python scripts/boot_check.py
```

`alembic current` prints `0002 (head)`. The live planning test uses a fixture brand with 40 past posts, 12
ideas (2 pinned) and 3 property items, and asserts computed values: both pinned ideas are in the batch, no slot
is left open, no two accepted topics share a pillar-and-topic pair, and the coverage matrix equals the value
computed in the test from the fixture.

**How a person tests it.** Set the cadence (for example LinkedIn Tuesday and Thursday, X daily), add a theme
and a few ideas, add the website and blog as properties, press "Propose next week", swap one topic, add
direction to another, produce, then review from the queue: comment, request changes on one, approve the rest.
Open a blog item and repurpose it into a carousel. Stubs left: Performance, Connections, scheduling and "Mark
as published" (the pack itself is real since Phase 1).

> **Assumed (A125):** history import is for social accounts only (A68; a website or blog is read from its pages)
> and the browser journey must not depend on the public internet, so the `phase2` journey's property is a
> LinkedIn account given its items by a pasted history (`tests/fixtures/e2e/linkedin_history.txt`). Reading a
> blog is covered by `tests/integration/properties/` with a stand-in web.

> **Assumed (A126):** developer mode is one person (`dev`) and nobody is notified of their own action (A71), so
> the browser cannot show the author's "changes requested" notification. The journey checks that the review
> page's notifications panel matches the API (its empty state when there is nothing), the change request on the
> post and the queue's "changes requested" filter; the author's notification is asserted with two people in
> `tests/integration/review/test_review_journey.py`.

> **Assumed (A127):** the journey's server runs the weekly tick (A66) every 5 minutes. So that "Propose next
> week" makes the only batch, the journey switches the weekly run off in Calendar › Settings when it sets the
> time zone. Scheduled learning cannot be switched off and may run once a post is approved: the learned-notes
> check expects the clean empty state when the brand has no note, else every note with its evidence; the journey
> never presses "Learn now".

> **Assumed (A128):** `--journey all` runs `phase1`, then `phase2` on phase1's brand; `--journey phase2` first
> sets up a brand through the same wizard steps (no post); no flag keeps `phase1`. To bound time and cost the
> batch is curated as two accepted slots (the alternative on one, a rewritten topic with an angle on another)
> and the other slots skipped; the browser runs in the `Europe/Berlin` zone so "Use my time zone" is fixed.

> **Assumed (A136):** `--journey quickstart` (also the last part of `--journey all`) uses brands of its own
> (pasted text, then "Start with defaults"), so it never changes phase1's or phase2's brand; the review screen
> counts as showing "no error text" when it has no alert, no issue item, no failed check and no word "error" in
> the profile and design panes (a passed check's own wording, "no script error", is not error text).

> **Assumed (A129):** the HTTP isolation walk seeds alpha's Phase 2 world through the API where the API makes it
> (time zone, theme, cadence, a slot, ideas, a proposed batch with the fake LLM, a caption comment, a social
> property with a pasted history) and stores directly what a model job or another person would make (a
> repurpose candidate, a memory note, a notification to alpha). Tenant-wide routes answer beta with beta's own
> data only: `PUT /calendar/settings` changes beta's zone, `notifications/read` marks nothing of alpha's, and
> `bulk-approve` with alpha's post id skips it.

> **Assumed (A130):** the owner cut Phase 2's scope on 2026-12-21 to save usage. Learning (P2-E) and its
> learned-notes panel were already built, tested and committed when the cut arrived. They stay in, because
> hiding the panel while notes still reach prompts would break A55, which says a person can see and switch off
> every note. The gate's e2e journey only checks the panel's state; "Learn now" is not driven in the browser.
> Deferred to a later phase: a notifications bell in the shell (notifications are on the Review page), the
> "read these pages" form and property rename on the Properties screen, and these review findings, all minor:
> whole-body DTD scan in `properties/reading.py`, 404 for another tenant's brand filter on the review queue, a
> blank rewrite topic giving 422, the `pick_candidate` race, moving property-job database calls off the event
> loop, http/https-only idea links, and a SQL pre-filter for `already_said`.

---

### Phase 3 (revised 2026-12-22): simpler UX, creative video, Zer0 wiring, staging

**Why revised.** Owner feedback on 2026-12-22 (vision.md › Phase 3, A140 on): the product felt over-engineered;
setting a brand up by hand is not realistic, so brand details should come from Figma and other connections, and
the creative side (animation video) matters most. Nothing is removed; steps are cut. This phase absorbs the
Zer0 wiring planned below, Figma styles (formerly P5-B), the cross-repo work in zer0 and infra (formerly Phase 5)
and the deploy files, so the owner can test on staging signed in through the real Zer0.

| Slice | Repo | Builds |
|---|---|---|
| **P3-A Simpler UX** | content0 | Navigation with five primary items and "More"; import-first quick start (Figma, Google, website, upload, paste); Brand settings with sections, in-place editing, live preview and one save bar; create screen as one prompt box with format chips and optional creative direction; plain labels; one primary action per screen; post page reordered (A140-A145). `scripts/screens.py` screenshots every page. |
| **P3-B Creative video** | content0 | Motion tokens in the design system; brand motion written by code (count-up numbers, growing bars, popping dots, staggered steps, scene transitions); "Make a video" from any image or carousel post; prompt to custom looping animation constrained to the brand with render checks and self-repair; video editor (scenes, text, duration, order, speed, three variants, live preview, export per platform size, poster). Contact sheet for the smallTech fixture; live LLM test. |
| **P3-C Zer0 wiring** | content0 | Sign-in through Zer0 (OIDC code + PKCE), tenant and role from identity; `POST /mcp` with identity verification and role checks; token exchange client (person and background subjects); Google Drive/Docs and Figma providers behind the existing provider interfaces; fakes for issuer, JWKS, token endpoint and Figma API. |
| **P3-D zer0** | zer0 (PR) | content0 in the registry; Figma as a lendable connection (`audience=figma`, `figma:read`, admin-stored personal access token); content0 → google link with `google:drive.read`. |
| **P3-E CI, infra, staging** | content0, infra (PR) | Dockerfile (Chromium, ffmpeg, bundled fonts), CI with Postgres, deploy workflow; content0 in `ai-agent-boilerplate0` (service, secrets, database, bucket, queue, tick). Go-live steps below. |

**Gate per slice:** `uv run ruff check .`, `uv run pytest -q` (temp database), frontend typecheck, lint and build,
`alembic upgrade head` on a temp database. At the end: `uv run pytest -m live`, the e2e journey and
`scripts/boot_check.py`.

#### Focus since 2026-12-28: premade posts from Figma, scheduled (A232-A236)

The owner's order: scheduling first; posts are made in Figma, not here; making posts with the agent comes back later
(`CONTENT0_CREATE_ENABLED=true`). Built: connect Figma with a pasted token, read a file, choose frames, captions and
days, schedule them all in one step; the Calendar as home with the line-up; a post deleted on LinkedIn is noticed.
Proven with `uv run python tests/e2e/ui_smoke.py --journey figma` against a fake Figma and a fake Zernio. Still to
be seen with a real Figma token: the owner's own file.

#### Go live on staging (needs the owner's yes)

In this order. `P=ai-agent-boilerplate0`; every secret value is added with
`printf %s "$V" | gcloud secrets versions add <name> --data-file=- --project ai-agent-boilerplate0` and never echoed.

1. **Merge smallTechOrg/infra#103.** Merging it runs `tofu apply` in the infra repo's CI: the merge is the apply.
   It creates the runtime accounts `content0-{staging,production}-run`, databases `content0_<stage>` on
   `ai-agent-db`, buckets `content0-<stage>-files`, queues `content0-<stage>-jobs`, scheduler jobs
   `content0-<stage>-tick` (paused), the empty secrets, the Workload Identity provider `content0-github`, the services
   and their public access. Check the apply job is green. It does not create the database users (Cloud SQL refuses a
   user without a password: step 2) or the domain mapping (only an owner of smalltech.in may: "Production later").
2. **Fill the secrets** (each pair holds the same value):
   ```
   add() { printf %s "$2" | gcloud secrets versions add "$1" --data-file=- --project ai-agent-boilerplate0; }
   V=$(openssl rand -base64 36 | tr -d '\n'); add content0-zer0-client-secret "$V"; add zer0-oidc-secret-content0 "$V"
   V=$(openssl rand -base64 36 | tr -d '\n'); add content0-mcp-token "$V"; add zer0-mcp-token-content0 "$V"
   S=staging
   add content0-$S-secret-key "$(uv run content0 gen-secret-key)"
   add content0-$S-internal-token "$(openssl rand -base64 36 | tr -d '\n')"
   add content0-$S-router0-api-key "<a router0 service token for content0-$S>"
   add content0-$S-zernio-api-key "<the Zernio API key>"   # optional, see below
   PW="$(openssl rand -hex 12)-Aa1.$(openssl rand -hex 8)"
   gcloud sql users create content0_$S --instance ai-agent-db --project ai-agent-boilerplate0 --password "$PW"
   add content0-$S-db-url "postgresql+psycopg://content0_$S:$PW@10.110.112.7:5432/content0_$S"
   unset V PW
   ```
   The Zernio key (posting and reading LinkedIn pages, X and Instagram) comes from the secret
   `content0-<stage>-zernio-api-key` (infra#103): `deploy/deploy.sh` mounts it as `CONTENT0_ZERNIO_API_KEY` only
   once the secret has a value, so a deploy without it still works. Without it, paste the key on content0's
   Connections page (posting card) instead. Adding the value later takes effect on the next deploy.
3. **Database ownership** (as `postgres`, e.g. Cloud SQL Studio on `content0_staging`):
   `GRANT content0_staging TO postgres; ALTER DATABASE content0_staging OWNER TO content0_staging;`
   `ALTER SCHEMA public OWNER TO content0_staging;` The first start of the service runs the migrations as
   `content0_staging`.
4. **Merge smallTechOrg/zer0#51** and let Zer0 deploy: content0 in the registry with the callbacks
   `https://content0.smalltech.in/auth/zer0/callback` and
   `https://content0-staging-a23rjysfbq-uc.a.run.app/auth/zer0/callback`, Figma lending. Zer0 reads
   `zer0-oidc-secret-content0` and `zer0-mcp-token-content0` filled in step 2.
5. **GitHub, in smallTechOrg/content0:**
   ```
   R=smallTechOrg/content0
   gh variable set GCP_PROJECT --repo $R --body ai-agent-boilerplate0
   gh variable set GCP_REGION --repo $R --body us-central1
   gh variable set GCP_WORKLOAD_IDENTITY_PROVIDER --repo $R --body projects/870371939888/locations/global/workloadIdentityPools/github/providers/content0-github
   gh variable set GCP_DEPLOYER_SA --repo $R --body zer0-deployer@ai-agent-boilerplate0.iam.gserviceaccount.com
   gh api -X PUT repos/$R/environments/staging
   gh api -X PUT repos/$R/environments/production   # add required reviewers there
   ```
6. **Merge content0 PR #2.** The push to `main` runs `deploy-staging.yml`: CI, image to
   `us-central1-docker.pkg.dev/ai-agent-boilerplate0/content0/app:<sha>-<run>`, `deploy/deploy.sh` (settings,
   secrets) and `/health` until it reports the commit. Again by hand:
   `gh workflow run deploy-staging.yml --repo smallTechOrg/content0 --ref main`.
   Then start the every-minute tick, once per stage, as a project owner: `STAGE=staging deploy/deploy.sh --tick`.
7. **Zer0 admin** (https://zer0.smalltech.in, tenant `smalltech`): agent links: enable `content0 → google` with
   `google:drive.read` and `content0 → figma` with `figma:read`; connections: store the Figma personal access
   token; roles: give people a role on content0 (the owner `admin`, others `editor` or `viewer`). Then on
   content0's Connections page, check the posting card shows Zernio connected (key from the secret, or paste it
   there).
8. **Verify:**
   - `curl -fsS https://content0-staging-a23rjysfbq-uc.a.run.app/health` answers `{"status": "ok", "version": "<sha>"}`.
   - Open the URL: "Sign in" goes to Zer0 and back, landing in tenant `smalltech` with your role.
   - Import a brand (Figma or website), make an image post, then "Make a video" on it: the MP4 plays and downloads
     (Cloud Tasks, the bucket, Chromium and ffmpeg all worked).
   - `gcloud scheduler jobs run content0-staging-tick --location us-central1 --project ai-agent-boilerplate0`, then
     `gcloud logging read 'resource.labels.service_name="content0-staging" AND httpRequest.requestUrl:"/internal/tick"' --limit 3 --project ai-agent-boilerplate0`
     shows status 200; the same query with `severity>=ERROR` shows nothing new.

Until the variables of step 5 exist, a push to `main` runs CI and skips the staging deploy.

Production later: step 2 and 3 with `S=production`; an owner of smalltech.in adds the CNAME `content0` ->
`ghs.googlehosted.com.` and the mapping (`gcloud beta run domain-mappings create --service content0-production
--domain content0.smalltech.in --region us-central1 --project ai-agent-boilerplate0`); Run workflow
`deploy-production.yml` from `main`; `STAGE=production deploy/deploy.sh --tick`. Then adopt the users and the mapping in
the infra repo with import blocks, as mail0's were.

### Phase 3 (original plan, kept for reference): Zer0 wiring

**Goal.** content0 is a Zer0 agent: sign-in only through Zer0, tenant and role from the verified identity, MCP
tools for Slack and Claude, Drive and Figma borrowed through token exchange, company activity in planning.

**Capability:** `zer0-integration.md`.

| Slice | Owns | Builds | Depends on |
|---|---|---|---|
| **P3-0 Contracts** | `migrations/versions/0003_*.py`; model and contract additions; MCP tool schemas in `contracts/mcp.py`; `tests/fakes/fake_issuer.py` (keys, discovery, JWKS, code and token-exchange grants, revocation) | Tables of `data.md` › Phase 3 | — |
| **P3-A Sign-in and sessions** | `src/content0/auth/**`; `api/routes/auth.py`; `tenancy/deps.py` Zer0 branch; tests | OIDC code + PKCE, ID-token verification, own session cookie, logout, delegation exchange at sign-in, the start-up rule, tenant allow-list | P3-0 |
| **P3-B MCP server** | `src/content0/mcp/**`; `api/routes/mcp.py`; tests | `POST /mcp` (streamable HTTP), bearer and identity verification, role checks, the tools of `zer0-integration.md` with the standard's list, date and `url` conventions | P3-0 |
| **P3-C Borrowed connections and Drive** | `src/content0/providers/zer0/exchange.py`, `connections.py`, `drive.py`; tests | Token exchange client (person and background subjects), `ConnectionProvider`, Google Doc and Drive file sources, refresh on demand and on schedule | P3-0 |
| **P3-D Figma text and company activity** | `src/content0/providers/zer0/agents.py`, `figma.py`, `activity.py`; tests | Delegated identity for another agent, MCP client calls, Figma frames' text as a source through tools0, `ActivityProvider` feeding the weekly batch | P3-0 |
| **P3-E Web: sign-in and connections** | `frontend/src/features/auth/**`, `features/connections/**` | Sign-in page, session expiry handling, connections page with real states | API contract |
| **P3-F Postgres, end-to-end, live** | `tests/integration/zer0/**`, `tests/e2e/ui_smoke.py` (journey `phase3` against the fake issuer), `README.md` | The identity test matrix of `identity.md` ("Testing without Zer0", v1 and v1.1), the Postgres run, isolation with two tenants coming from two identities | all |

**Gate:** the Phase 2 gate commands, plus

```
uv run pytest -q --require-postgres
```

which fails unless `CONTENT0_TEST_DATABASE_URL` points at a Postgres server and the whole suite passes on it
(A30). `alembic current` prints `0003 (head)`.

**How a person tests it.** Against a local Zer0 (or the staging one): open content0, get sent to "Sign in with
Google", land in your tenant with your role; a viewer cannot edit, an editor cannot approve. Add a Google Doc as
a brand source and refresh from it. In Slack or Claude through Zer0: list posts in review, add an idea, start a
post, approve as admin with the confirm card.

---

### Phase 4 (revised 2026-12-22): ready-to-post pack, publishing, performance, clean-ups, ease of use

**Why revised.** Owner direction of 2026-12-22 (vision.md › Phase 4, A190 on): keep every feature but make it easy
for a solo founder: approve → see the pack → copy, post, paste the link; numbers by hand; plain words; one primary
action per screen. The original plan below is kept for reference; this is what was built.

| Slice | Builds |
|---|---|
| **P4-A Pack and publishing** | Migration `0004` (`channel_account`, `publication`, `metric_snapshot`, `calendar_slot.published_url`); post statuses `scheduled` and `published`; approval schedules a slot's post at the slot's time (A190); the pack's caption fitted per channel (A191); "Mark as published" with the live link per channel, undo, the link on the calendar slot (A192); published posts read-only (A193); schedule and unschedule by hand; "Due today" on Calendar and Library (A199); the due tick and the hand-off to the one `Publisher` with retries and the same key (A200); channel accounts under Connections (A201); `FakePublisher` stand-in in `tests/fakes/fake_publisher.py`; the "Coming in phase 4" stubs removed. |
| **P4-U Upload content made elsewhere** (added 2026-12-22) | A person uploads finished content (one image; several images or a PDF as a carousel; an MP4) with caption, channels and an optional date or slot; it becomes a post that goes through the same review → approval → slot → pack → publish flow, with no re-render; the checks that apply (size or ratio per channel, caption and hashtag limits) shown as warnings. MCP tools `submit_post` and `attach_asset` (role-checked, assets as URLs or base64 within a size cap) so Claude can push content through Zer0. "Upload a post" next to Create, and drag-and-drop of files onto a calendar slot. |
| **P4-L LinkedIn page publisher** (added 2026-12-22; DORMANT since A221: committed, switched off by default in both repos) | zer0 (PR #51 branch): the tenant's own LinkedIn app (client id and secret) in Zer0 admin, OAuth connect by a page admin, organisation pick, token refresh or 60-day expiry warning, token exchange `audience=linkedin` (identity.md C.7). content0: `LinkedInPagePublisher` behind `Publisher` (Images, Documents, Videos and Posts APIs, text only), "Publish to LinkedIn page" with a confirm step, scheduled posting at the slot time through the tick, plain errors, the page's recent posts into Properties, honest "not connected" state; tests against a fake LinkedIn and the fake Zer0 (A208-A210). |
| **P4-X LinkedIn page export** (added 2026-12-22) | "Import LinkedIn page export" on Properties: XLS, XLSX or CSV from the page's Analytics → Content → Export into a LinkedIn property (chosen or new); tolerant headers, columns found and not used listed; posts as "already said" items with their numbers (migration `0005`, `property_item.metrics`); re-import updates by link; errors per row; synthetic fixture tests (A220). |
| **P4-Z Posting through Zernio** (added 2026-12-24, SMA-253) | Zernio behind the one `Publisher` and `PerformanceSource` interfaces (A222-A229, `integrations/zernio.md`): API key on Connections (per tenant, encrypted; `CONTENT0_ZERNIO_API_KEY` deployment-wide), per-brand page connection by OAuth, publish now or schedule with `scheduledFor`, edit and delete, never twice (idempotency key), result by webhook or polling; reading every page post with its numbers into Properties and the post. The pack stays the fallback. Ayrshare is the fallback provider (`CONTENT0_AYRSHARE_API_KEY` placeholder, not built). Tests against a fake Zernio; one live check by hand. |
| **P4-C Clean-ups** | The seven deferred review findings (A130), the safe-margin failure with no logo place and a tight line height, gap ideas for brands with no pillars, the notifications bell, `--update-env-vars` in the deploy, a role change in Zer0 applying within a short window, Figma styles and components through their own endpoints. Each with a test. |

**Parked: the Content Board.** Not built in this phase.

**Parked (owner, 2026-12-22): P4-B performance and P4-D ease-of-use pass.** What was already built when the scope
changed stays, tested, and is not extended: the `MetricsSource` protocol (= `PerformanceSource`) with its stand-in,
numbers typed on a published post and pasted as CSV, `GET /api/performance` with per-channel totals, weeks, top
posts and plain-word "what works", the learned "what works" notes and the weekly batch's performance weight
(A194-A198), and a basic Performance screen. Not done: polish of the Performance screen, the counted before/after
founder journey and the friction cuts it would find. The browser journey `--journey phase4` still runs the founder's
path end to end as the Phase 4 e2e check.

**Gate per slice:** `uv run ruff check src tests scripts`, `uv run pytest -q` (temp database), frontend typecheck,
lint and build, `alembic upgrade head` on a temp database (`0004 (head)`). At the end: `uv run pytest -m live`,
`uv run pytest -q --require-postgres`, `uv run python tests/e2e/ui_smoke.py --journey phase4` (no JS errors, no 390 px
overflow) and `scripts/boot_check.py`.

**How a person tests it.** Approve a post: its pack shows each channel's caption (fitted) and files, with "Mark as
published". Copy the caption, post it yourself, paste the live link, press "Mark as published" for each channel: the
post becomes "Published" in the library and on its calendar slot. With a Zernio key on Connections and the page
connected, "Publish now" or "Schedule" hands the same pack to Zernio and the live link comes back. On the post, type its numbers under "Results"; or
paste a CSV on Performance. Performance shows per channel numbers, weeks, top posts and what works. A post made for
a calendar slot is scheduled when approved and shows in "Due today" on its day. Without a Zernio key, Connections
says "No publisher is connected": a clean state.

### Phase 4 (original plan, kept for reference): Publishing and performance

**Goal.** Approved posts get scheduled, become "ready to post" at their time, and are marked as published with
the live link by the person who posted them from the pack. One `Publisher` interface is in place for a
publisher to post the same pack (since SMA-253: Zernio); until one is connected "no publisher connected" is a
clean state. Results are typed in or imported per post, behind one `PerformanceSource` interface, and feed planning.
No network API is called and none is planned (A52).

**Capabilities (`publishing-performance.md`, Phase 4 part):** scheduling and the publication record with "mark
as published"; the publisher hand-off through the single interface; performance (manual entry, CSV import,
aggregates); learning from performance (`agent.md` › Learning).

| Slice | Owns | Builds | Depends on |
|---|---|---|---|
| **P4-0 Contracts** | `migrations/versions/0004_*.py`; additions to `src/content0/db/models.py`, `contracts/**`, `jobs/registry.py`; `frontend/src/api/types.ts`; empty routers and feature placeholders for this phase; `spec/api.md` Phase 4 shapes; `tests/fakes/fake_publisher.py` (`FakePublisher`, `FakePerformanceSource`: in-process, scripted, recording; `architecture.md` › Publishing and performance) | Tables of `data.md` › Phase 4; statuses `scheduled`, `published`; `Session.publisher` and `Session.performance_source`; job kinds `publish_due`, `performance_refresh` | — |
| **P4-A Publishing core** | `src/content0/publishing/**`; `api/routes/publications.py`, `channel_accounts.py`; tests | Channel accounts (handle, page address, mode); schedule and cancel; the due-publication tick; "ready to post"; mark as published with the live link; hand-off of the channel's pack to `deps.providers.publisher` when it is connected and the channel's mode is `publisher`, with the idempotency key, retries, "retry" and "post by hand instead"; limits reported before scheduling; audit | P4-0; `posts.pack.build_pack` (Phase 1) |
| **P4-B Performance** | `src/content0/performance/**`; `api/routes/performance.py`; tests | Manual entry and CSV import with origins; refresh through `deps.providers.performance` when connected; snapshots; aggregates by pillar, format, visual type and channel; best and weakest posts; totals per property | P4-0 |
| **P4-C Learning from performance** | `src/content0/agent/learning/performance.py`; `prompts/learning/what_works.md`; tests | `what_works` notes; ranking weight in the weekly batch | P4-0 (reads `metric_snapshot` through the models) |
| **P4-D MCP tools** | `src/content0/mcp/tools_publishing.py`; tests | `schedule_post`, `mark_published`, `get_performance` (`zer0-integration.md`) | P4-0 |
| **P4-E Web: publish and performance** | `frontend/src/features/publish/**`, `features/performance/**`; `features/posts/pack/**` (taken over from Phase 1, to mount the publish controls); the Phase 4 rows in `features/connections/**` | Schedule, publication rows and "Mark as published" on the pack panel (replacing the Phase 1 stub), channel accounts, publisher and performance-source state, performance views with manual entry and CSV import | API contract |
| **P4-F End-to-end** | `tests/e2e/ui_smoke.py` (journey `phase4`), `tests/integration/publishing_e2e/**`, `tests/unit/test_no_network_api.py`, `README.md` | By hand end to end (schedule → ready to post → mark as published with a link → numbers → Performance); the hand-off end to end with `FakePublisher` installed through `reset_deps`; the source scan that fails on any network API host name | all |

**Gate:** the Phase 3 gate commands, with the smoke run as `uv run python tests/e2e/ui_smoke.py --journey all`
(now including `phase4`). `alembic current` prints `0004 (head)`. What the suite proves here:

- with `CONTENT0_PUBLISHER=none` (the only value), a scheduled publication becomes `ready_to_post` at its time
  and the post becomes `published` only after every channel was marked with a live link;
- with `FakePublisher` installed, a channel in mode `publisher` is handed its `ChannelPack` exactly once per
  publication (same idempotency key across a scripted retryable failure), the returned link is stored, a
  permanent failure ends in `failed` and can be switched to `ready_to_post`;
- performance totals per pillar, format and channel equal values computed in the test from a fixture of at
  least 40 publications with typed and imported numbers (asserting the values, not the shape);
- `tests/unit/test_no_network_api.py` finds no network API host in `src/`.

The automatic path is proven only against the in-process stand-in. The real publisher became Zernio (SMA-253,
A222; slice P4-Z above), with its own module, registry value and tests.

**How a person tests it.** Approve a post and schedule it for LinkedIn and X a minute ahead: at the time both
rows read "Ready to post". Open the pack, copy the caption, post it yourself, come back and press "Mark as
published" with the live link; do the same for the second channel and see the post become "Published" in the
library and the calendar. Enter its numbers by hand, import a CSV for older posts, open Performance. On
Connections, "Publisher" reads "No publisher is connected" with what to do: that is the expected state.

---

### Phase 5: Cross-repo: registry, Figma as a lendable connection, infrastructure, deploy

**Goal.** content0 runs in production as a registered Zer0 agent, and Figma is a connection Zer0 lends. Written
so another session can execute it. The owner approved work in these repos.

> **Assumed (A60):** Zer0 lends no social-network connections. The owner's decision of 2026-12-20 overrides the
> brief's build-order line 5: the work in zer0 is only the registry entry and Figma as a lendable connection.
> Social networks connect through Zernio (A222), not through Zer0; scraper0 (SMA-187) is not the posting route.

> **Assumed (A54):** production is one Cloud Run service (API, web app and MCP on one origin) with Cloud SQL
> Postgres, a private GCS bucket for files, Cloud Tasks for jobs and a scheduler tick, in the project and region
> the other agents use; staging first, then `content0.smalltech.in`.

**In `/Users/sai/workspace/code/zer0`**

1. `src/main/resources/agents.json`: add
   ```json
   {
     "name": "content0",
     "title": "content0: content operations",
     "url": "https://content0.smalltech.in",
     "mcp": "https://content0.smalltech.in/mcp",
     "redirect_uris": ["https://content0.smalltech.in/auth/zer0/callback", "<staging URL>/auth/zer0/callback"]
   }
   ```
2. `spec/agent-standard.md`: add the content0 row to "Agents against this page".
3. Figma as a lendable connection (the only new one), following contract C.5 (GitHub) and E (Google) in
   `spec/identity.md`: update the spec first (a new section for Figma), then `com.zer0.connections` and the
   page `/admin/t/<tenant>/connections`.

   | Audience | Scopes (role needed on the calling agent) | Held by Zer0 | Token-exchange answer |
   |---|---|---|---|
   | `figma` | `figma:read` (viewer) | Figma OAuth app tokens per tenant, encrypted like Google connections | `{access_token, token_type: "Bearer", expires_in, scope, figma_account}` |

   Same rules as GitHub: `requested_token_type` = access token; issued only when the subject is valid, the
   person has the role, the tenant admin enabled the link `content0 → figma` with the requested scope, and the
   tenant connected Figma; errors `invalid_target` ("Figma is not connected for <tenant>…"), `invalid_scope`,
   `temporarily_unavailable`. Background subject (E.4 style) for refresh.
4. `ZER0_AGENT_LINK_SCOPES`: add `figma:read`, and for company activity the scopes the target agents offer
   (`offers_scopes` in their registry entries, e.g. `tools0:knowledge.read`); enable links per tenant on the
   agent-links page.
5. Gate in that repo: `./mvnw -q test`.

**In `/Users/sai/workspace/code/infra/gcp/ai-agent-boilerplate0`**

1. `platform_runtime_accounts.tf`: add `"content0"` to `zer0_agents` and `zer0_mcp_agents` (creates
   `zer0-oidc-secret-content0` and `zer0-mcp-token-content0`); add `runtime_secrets.content0` with
   `content0-zer0-client-secret`, `content0-mcp-token`, `content0-secret-key`, `content0-internal-token`,
   `content0-router0-api-key`, `content0-db-url`.
2. New `product_content0.tf`, modelled on `product_scraper0.tf`: runtime service account, database and user on
   the shared Cloud SQL instance, a private GCS bucket for files, a Cloud Tasks queue, a scheduler tick to
   `/internal/tick`, the domain mapping `content0.smalltech.in`.
3. `platform_deployers.tf` and `monitoring_alerts.tf`: deployer rights and an uptime check on `/health`.
4. Gate in that repo: `terraform -chdir=gcp/ai-agent-boilerplate0 validate` and a reviewed `plan`.

**Here**

| Slice | Owns | Builds |
|---|---|---|
| **P5-A Production runtime** | `src/content0/storage/gcs.py`, `jobs/cloud_tasks.py`, `api/routes/internal.py`; tests | GCS `FileStore`, Cloud Tasks dispatch, `/internal/jobs/{id}/run`, `/internal/tick` |
| **P5-B Figma styles** | `src/content0/providers/zer0/figma_styles.py`; tests | The `figma` target of `ConnectionProvider`; Figma styles and variables into the `tokens` step as stated values |
| **P5-C Deploy** | `Dockerfile`, `deploy/deploy.sh`, `deploy/README.md`, `README.md`, the `selfcheck` command in `src/content0/cli.py` | Image: Node build stage for `frontend/dist`, Python runtime with Playwright Chromium, ffmpeg and the bundled fonts, non-root user, `CONTENT0_BROWSER_CHANNEL=chromium`; deploy script in the shape of scraper0's (one Cloud Run service, secrets mounted, `CONTENT0_VERSION` = short commit) |

**Gate:**

```
uv run pytest -q --require-postgres
docker build -t content0:gate .
docker run --rm -e CONTENT0_ENV=test content0:gate content0 selfcheck
STAGE=staging ./deploy/deploy.sh
curl -fsS "$(gcloud run services describe content0-staging --region us-central1 --format 'value(status.url)')/health"
```

`content0 selfcheck` (added by P5-C) renders one neutral sample
image and a two-second video inside the container and exits non-zero unless Chromium, ffmpeg and the fonts work.
The health answer carries the deployed commit as `version`.

**How a person tests it.** Open the staging URL, sign in through Zer0, see content0 on Zer0's registry page with
status and version, run the Phase 1 journey there, connect Figma on Zer0's connections page and see it turn
"Connected" in content0; refresh a brand from a Figma file and see its colours and text styles proposed.
Publishing on staging works as in Phase 4: from the pack, by hand, with "No publisher is connected" shown.
