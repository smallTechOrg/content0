# Vision: content0

Binding input: `brief.md` (2026-12-20). This file says what the product is and for whom, and holds the one
complete list of decisions made without the owner. HOW it is built: `architecture.md` and `agent.md`. The plan:
`roadmap.md`.

## What it is

content0 is a multi-tenant content operations product in the Zer0 stack. It is the place where an organisation
plans, produces, approves, publishes and measures its social content.

It fits two ends of one scale:

- a solo founder who is their own content head and wants a week of on-brand posts with little effort;
- a medium business or enterprise where a content head oversees a team producing at high volume and needs
  control: one calendar, clear direction, checks that cannot be skipped, final approval.

## Principles (from the brief, binding)

1. **Standalone and complete.** content0 owns its brand profile, design system, calendar, library and
   approvals. Nothing is hardcoded for any tenant. The smallTech guidelines are a test fixture and a demo input,
   never a seed.
2. **Zer0 is a convenience, not a dependency.** Zer0 is the master of sign-in, tenants, roles, integrations and
   external access. Where a tenant has Zer0 connections, content0 borrows them to set up fast and stay fresh.
   Without them the same work is done by hand, upload or paste. The core never knows where data came from.
3. **Multi-tenant from the start.** A tenant is a Zer0 tenant slug. No request may read or write another
   tenant's data. Files are namespaced per tenant.
4. **Posts that stand out.** The agent proposes; the content head's creativity leads. Creative direction,
   references and overrides are first-class on every post.
5. **Start clean, reuse parts.** A new structure for the above; the parts of the old app that work are ported.

## Who uses it and where

| Person | Zer0 role | Does |
|---|---|---|
| Content head | admin | Owns brand setup and the calendar, gives creative direction, curates the weekly batch, gives final approval, manages connections |
| Content producer | editor | Adds sources and ideas, creates posts, edits and refines, submits for review, schedules |
| Stakeholder | viewer | Reads the calendar, library and results; comments |

In a small tenant one person holds every role.

Surfaces: the content0 web app (setup, calendar, production, review, approval, library, performance); Slack and
Claude through Zer0 (MCP tools).

## The journey

1. **Set up a brand by import.** Add what describes the brand: guidelines, strategy, the website; through Zer0
   also Drive documents and Figma. The agent proposes a brand profile and a design system. A person reviews,
   edits and saves. Every field shows where it came from. Refresh when the sources change.
2. **Plan.** Themes, cadence and slots on a calendar; a backlog of ideas. Each week the agent proposes the coming
   week from the strategy, past posts, the tenant's properties, company activity and the backlog. The content
   head curates.
3. **Produce.** A topic and creative direction become a caption per channel (LinkedIn company page, X,
   Instagram) and a visual: single image, carousel or short motion video, rendered only from the brand's design
   system.
4. **Check.** Every visual is checked against the brand's own rules. Each rule passes or fails in plain sight.
5. **Review and approve.** Edit, refine by instruction, compare versions, comment, request changes, approve.
6. **Publish.** Every approved post has a ready-to-post pack: the caption and hashtags to copy with one click,
   the files to download, and "mark as published" with the live link. A posting service the tenant connects
   (Zernio, A222) posts the same pack to its LinkedIn company page, X and Instagram, now or at the scheduled time;
   the pack stays the fallback whenever no service is connected or a hand-off fails.
7. **Measure and learn.** Results per post come from the connected posting service (with the page's other
   posts read in as "already said"), or are typed in or imported, and feed the next plan. What the team approves
   and how it edits shapes what the agent proposes, as notes the content head can read and switch off.

## What makes it different

- **The design system is data.** Palette roles, modes, fonts and weights per text role, sizes per platform,
  margins, layout anatomy, allowed visual types, copy rules and checks live in the tenant's own design system.
  The renderer and the checks read nothing else.
- **Checks are not optional and not hidden.** A failure is fixed or disclosed.
- **The model writes words and motion, never layout or brand.** Colours, fonts, positions and sizes are applied
  by code from the design system.
- **Direction first.** The content head's angle, notes and overrides outrank the agent's defaults; brand rules
  outrank both, and conflicts are shown.

## Scope by phase

| Phase | Delivers |
|---|---|
| 1 | Brand setup by import and by hand; production of image, carousel and motion video with captions; preflight; edit, refine, history, first statuses; the ready-to-post pack (copy and download) on every approved post; the web app in local developer mode |
| 2 | Calendar, backlog, weekly batch, review queue with comments and final approval, properties with repurposing and gaps, learning from approvals and edits |
| 3 | Zer0 wiring: sign-in, tenants and roles from identity, MCP tools, borrowed Drive and Figma text, company activity |
| 4 | Scheduling, "mark as published" with the live link, the single publisher interface with its "none" implementation and a test stand-in, performance by manual entry and CSV behind one interface, learning from performance |
| 5 | Cross-repo: Zer0 registry entry, Figma as a lendable connection, infrastructure, deploy |

Out of scope: `roadmap.md` › Out of scope for the MVP.

## Decisions made without the owner

The owner asked for decisions rather than questions. Each line below is one decision; the same decision is
marked where it applies with its number.

### Product

- Assumed: [A01] the developer-mode tenant defaults to `local` (`CONTENT0_DEFAULT_TENANT`); no real tenant's slug is a default.
- Assumed: [A02] a tenant can have several brands; each has its own profile, design system, sources, library and calendar.
- Assumed: [A03] the create flow makes one post per run in Phase 1; the pipeline takes a list so the weekly batch reuses it.
- Assumed: [A04] format "auto" chooses between a single image and a carousel; video is made only when requested.
- Assumed: [A05] a single image gets up to two design options when the brand's design system asks for options (a forced visual type gives one); carousels and videos get one.
- Assumed: [A06] each chosen channel gets the size named in the direction, else the brand's default size for that channel; sizes with equal dimensions are rendered once and shared.
- Assumed: [A07] a carousel has 3 to 10 slides; the pack for LinkedIn also holds a PDF of the slides (posted as a document), Instagram takes the slides as a multi-image post, and X takes up to four images per post (the pack says so when there are more).
- Assumed: [A08] a motion video has 1 to 5 scenes, lasts 6 to 20 seconds, has no audio, and is exported as MP4 (30 fps) and GIF (540 px wide, 15 fps).
- Assumed: [A09] a video size with an odd dimension is exported with one pixel of padding in the ground colour, disclosed on the asset; stills are always exact.
- Assumed: [A10] the renderer has a library of six visual types (hero number, stat rows, compare bars, ranked bars, steps, quote); a design system chooses among them; guidance outside the library is listed for the reviewer.
- Assumed: [A11] the on-image word limit counts the headline and the hero visual, not the series label or the source footer.
- Assumed: [A12] the agent reads references that are text (pasted, links, PDF, TXT, MD); image references are stored and shown to reviewers but not read by the model.
- Assumed: [A13] changing the content of an approved post returns it to draft.
- Assumed: [A14] approving a post with a failed check needs an admin and a written reason, which is stored and shown.
- Assumed: [A15] X captions are single posts of at most 280 characters; threads are not in the MVP.
- Assumed: [A16] one caption per chosen channel; alternatives come from refine and stay in the history.
- Assumed: [A17] website import reads static HTML and CSS of the start page plus up to 8 pages of the same site, harvests colours and font names as candidates, and does not download logos.
- Assumed: [A18] where a guideline is qualitative, extraction proposes a number and marks it "Inferred" with the quoted phrase.
- Assumed: [A19] provenance is kept per editable group of fields; a "From source" mark requires that the quoted passage really occurs in the source.
- Assumed: [A20] a refresh keeps values a person edited unless the person takes the new value for that field.
- Assumed: [A21] the bundled fonts are Montserrat, Inter, Poppins, Source Sans 3, Lora and Playfair Display, each under the SIL Open Font License 1.1 and shipped with its licence.
- Assumed: [A22] when the sources are silent, a missing font stops the render and is flagged; nothing is substituted silently.
- Assumed: [A23] no AI-generated or stock imagery: the gateway serves no image model and visuals must obey a design system.
- Assumed: [A24] one language per post, the brand profile's language (English by default); the web app is in English.

### Technical

- Assumed: [A25] the web app is a React + TypeScript single-page app built with Vite and served by the API process on one origin (not a second Next.js server as in scraper0).
- Assumed: [A26] stills, carousel slides and video scenes are all rendered from the same HTML and CSS in headless Chromium; Pillow is used only to inspect PNGs, assemble the carousel PDF and build the contact sheet.
- Assumed: [A27] for motion video the document is built by code and the model writes only CSS animation over it, validated against an allow-list; if it never passes, a default motion is used and disclosed.
- Assumed: [A28] video frames are captured by stepping animation time frame by frame, then encoded with ffmpeg.
- Assumed: [A29] knowledge search is BM25 computed in Python over stored terms, identical on SQLite and Postgres; no embeddings.
- Assumed: [A30] the test suite runs on SQLite by default (the engine of developer mode) and on Postgres when `CONTENT0_TEST_DATABASE_URL` is set; the Postgres run is a required gate command from Phase 3.
- Assumed: [A31] the scaffold parks the old app and its tests in `legacy/` as the porting reference; the last Phase 1 slice deletes it and the gate checks it is gone.
- Assumed: [A32] the old database `data/content0.db` is left behind (no migration) and never opened; the new default is `data/local/content0.sqlite3`.
- Assumed: [A33] tenant isolation is enforced in one ORM session layer on both engines; Postgres row-level security is not used for now.
- Assumed: [A34] live progress is polling the job once a second, not a server-sent stream.
- Assumed: [A35] job modes are `thread` (local, default), `inline` (tests) and `cloud_tasks` (production).
- Assumed: [A36] no agent framework; fixed, bounded pipelines in plain `asyncio`.
- Assumed: [A37] one model through router0 (`CONTENT0_LLM_MODEL`), with an optional faster model for short structured steps (`CONTENT0_LLM_MODEL_FAST`).
- Assumed: [A38] the server listens on `127.0.0.1:8010`.
- Assumed: [A39] ids are prefixed random strings.
- Assumed: [A40] every API answer uses one envelope (`data` or `error`), except `/health` and file downloads.
- Assumed: [A41] developer mode (no login) is on only when the environment is `local` or `test`, no Zer0 issuer is set and the host is loopback; otherwise the server refuses to start without Zer0.
- Assumed: [A42] one deployment serves the Zer0 tenants listed in `CONTENT0_ZER0_TENANTS` (`*` for any); the content0 tenant is the Zer0 slug unchanged.
- Assumed: [A43] uploads are limited to 20 MB each; SVG logos are cleaned of scripts and external references and served sandboxed.
- Assumed: [A44] locally the renderer drives the installed Google Chrome; in the container it uses Playwright's Chromium (`CONTENT0_BROWSER_CHANNEL`).
- Assumed: [A45] ffmpeg is found through `CONTENT0_FFMPEG_PATH`, then `PATH`, then the usual install locations; without it video is offered as unavailable with the reason.
- Assumed: [A46] every phase after the first starts with a small contracts slice that runs alone, then parallel slices on disjoint paths, then an integration slice.
- Assumed: [A57] timestamps are stored and returned in UTC, ISO 8601 ending in `Z`; the tenant's time zone is used only for calendar display and scheduling.

### Later phases

- Assumed: [A47] website and blog content comes from the sitemap, RSS or given links, and social history from pasted text or CSV; content0 never reads from a network's API.
- Assumed: [A48] notifications are in-app only in Phase 2; Slack arrives with the Zer0 wiring.
- Assumed: [A49] weeks start on Monday; the time zone is a tenant setting; the weekly batch runs on demand and by itself on Friday 09:00 unless the admin changes it.
- Assumed: [A50] in Phase 3 a Figma source yields the text of chosen frames through tools0; colours and text styles from Figma need Figma as a connection Zer0 lends (Phase 5).
- Assumed: [A51] company activity is read from agents that offer a scope for it; Phase 3 builds it against a stand-in agent and the real links are enabled in Phase 5.
- Assumed: [A52] no per-network API integration is built for publishing or performance (owner decision, 2026-12-20). There is one `Publisher` interface and one `PerformanceSource` interface; each has a "none" implementation (the clean "no publisher connected" state, a person posts from the pack) and a stand-in kept in the test tree. The browser-automation implementation (Linear SMA-187, local browser automation in scraper0) is separate work and is not built here.
- Assumed: [A53] tracked numbers are impressions, reactions, comments, shares, clicks and follows; they are typed in or imported by CSV, and later supplied by the automation tool through `PerformanceSource`; a number nobody supplied stays empty.
- Assumed: [A54] production is one Cloud Run service with Cloud SQL Postgres, a private GCS bucket, Cloud Tasks and a scheduler tick; staging first, then `content0.smalltech.in`.
- Assumed: [A55] what the agent learns is stored as short notes with their evidence that the content head can read, edit, switch off or delete; learning never changes the design system or brand rules.
- Assumed: [A56] role capabilities are viewer = read (and comment from Phase 2), editor = create, edit, refine, submit, schedule, mark as published, admin = save brand versions, approve, override, calendar, connections and channel accounts; the content head is the admin.
- Assumed: [A58] the ready-to-post pack exists from Phase 1 for approved posts only; it is built on request from the approved captions and the selected visual and is never stored; a caption is copied exactly as approved, and its hashtags are read from the caption text by code (in order, without repeats).
- Assumed: [A59] "mark as published" with the live link stays in Phase 4, the phase that owns the scheduled and published statuses and the per-channel publication record; in Phase 1 the pack shows it as a labelled stub.
- Assumed: [A60] Zer0 lends no social-network connections. The owner's decision overrides the brief's build-order line 5: the cross-repo work in zer0 is only the content0 registry entry and Figma as a lendable connection (infrastructure and deploy files unchanged).
- Assumed: [A61] when a publisher is connected, a due publication on a channel whose account is set to "through the publisher" is handed to it once with a key that prevents double posting; in every other case it becomes "ready to post" for a person. A failed hand-off can be retried or switched to the pack.

### Phase 3: simpler, import-first, creative video (owner feedback 2026-12-22)

The owner: "It seems over engineered. Don't remove things but make things easier for the user to do things.
Setting up a brand by hand is impossible ... Our focus should be on sourcing these details from Figma and other
MCPs, and on the creative side, like making animation videos." Owner decisions: Figma is lent by Zer0 like
GitHub and Google; testing is on a staging deploy signed in through the real Zer0; video gets animated brand
posts, prompt to animation, and edit/remix.

- Assumed: [A140] the navigation has five primary items (Create, Calendar, Review, Library, Brand); Properties, Performance and Connections sit under "More", which opens by itself when one of them is the current page.
- Assumed: [A141] brand setup is import-first: the import screen offers five sources as cards (Figma file, Google Doc or Drive, website, upload, paste). Figma and Google show "Through Zer0" and, when not connected, the reason, "Connect through Zer0" when Zer0 gives an address, and one-click "Upload instead" / "Paste instead". The seven-step wizard stays reachable but is no longer offered as the main path.
- Assumed: [A142] the brand page becomes "Brand settings": sections (import and sources, voice and profile, colours, fonts, logos, layout and sizes, rules and checks, versions, learned notes), fields editable in place by admins with no separate Edit mode, a live preview that renders again 1.2 s after the last change, and one sticky save bar that appears only when something changed. Old `?tab=` links land on the matching section.
- Assumed: [A143] the create screen is one prompt box, format chips (agent picks, image, carousel, video) and an optional "creative direction" box (the direction's notes); channel, brand, visual, mode, sizes, labels, source and references are under "More options", whose summary line says what is set.
- Assumed: [A144] each screen has one primary action at the top; secondary actions are outlined buttons; empty states say what to do next and link to it. Labels avoid internal words: "brand checks" not "preflight", "Plan the week" not "weekly batch", "Posting schedule" not "cadence", "Layout" not "anatomy", "Why it looks like this" not "plan".
- Assumed: [A145] the post page shows what was made first (visual, captions), then what to do with it (review, pack), then how it was made (direction, plan, history).
- Assumed: [A146] the design system gains `motion` tokens (how parts arrive: rise, fade, wipe or scale; easing; stagger between items; scene transition: fade, slide or wipe; numbers count up). Brand motion is written by code from them; nothing about motion is hardcoded per tenant. Existing brands get the defaults.
- Assumed: [A147] "Make a video" turns any image or carousel post into a new draft video post (same brand, channels, topic, direction and captions; one scene per slide; a carousel longer than five slides keeps its first four and its last). It runs no model, so it is fast and always on-brand; its motion source is "brand", which is never disclosed as a fallback.
- Assumed: [A148] count-up numbers and the live preview use one code-written script in video pages, allowed by its hash in the page's content security policy. It reads each number's own animation progress, so capture and preview agree and the resting frame shows the exact number.
- Assumed: [A149] the brand motion uses fill mode `backwards`, so once a part has arrived nothing stays applied and the resting frame equals the still exactly (scale animations otherwise left text rasterised at the wrong scale). The motion validator accepts `both` or `backwards`.
- Assumed: [A150] prompt to animation is a format of its own on the create screen ("Animation from my idea") that makes a video post with an asset of kind `animation`. Code builds the page: canvas, ground, brand fonts and colours as CSS variables, logo or wordmark and footer from the anatomy, a clipped stage inside the margins, a content security policy with no network that allows exactly two scripts by hash, and one clock (`frame(t)` plus every CSS animation seeked to `t`). The model writes only the stage.
- Assumed: [A151] an animation is checked in the real browser at every size the post needs: forbidden code, script errors, blocked requests, motion, a clean loop (the frame at `loop_ms` equals the frame at 0 within 0.5% of the stage), palette (at most 3% of the stage's pixels off the lines between two brand colours), brand fonts on every visible text, text inside the stage, text clear of shapes it is not inside, the composition spanning at least 35% of the stage, and words on screen (a warning). Failures go back to the model at most twice; what still fails is flagged and goes through review like any failed check (A14).
- Assumed: [A152] the exported animation is whole loops, at least six seconds and at most twenty (A08), MP4 and GIF at every size, with a poster frame from the middle of the loop. Refining an animation remixes it; editing its speed exports it again without the model.
- Assumed: [A153] "Make 3 variants" shows three looks of a brand-motion video side by side at once (the brand's own and two contrasting style and transition pairs), playing live; choosing one saves it. For a custom animation it makes three new takes with different briefs, each its own draft post with its own checks, shown side by side as they finish.
- Assumed: [A154] the video editor edits per scene the headline, the label, the footer source and how long the scene holds; scene order; speed (0.5 to 2 times, applied when frames are captured, so the timeline and motion checks do not change); and the look. The data inside a scene's chart stays in the post page's visual editor. Export sizes are any of the brand's sizes, stored on the post's direction as `export_sizes`, and rendered with every later change.
- Assumed: [A160] content0's own web session after a Zer0 sign-in is stateless: the cookie `content0_session` is a Fernet value (key derived from `CONTENT0_SECRET_KEY` for the purpose "session") of tenant, sub, email, name, role, issued and expiry, living `CONTENT0_SESSION_HOURS` (12 h). Logout clears it; a role changed in Zer0 takes effect at the next sign-in or when the session ends. This replaces the `web_session` table lookup the architecture sketched.
- Assumed: [A161] sign-in asks Zer0 with `prompt=select_account` and no `tenant` parameter (content0 serves several tenants, so Zer0 picks or asks); the ID token's tenant must be served (`CONTENT0_ZER0_TENANTS`) and its role for content0 must be viewer or higher, otherwise a plain refusal page. The redirect URI is `<CONTENT0_PUBLIC_URL>/auth/zer0/callback`, or the browser's own host when the public URL is a loopback address.
- Assumed: [A162] at sign-in the ID token is exchanged for a 12-hour delegation, kept encrypted on `app_user`; a failed exchange is logged and never blocks the sign-in (connections then show as not connected until the next sign-in). Logout forgets the delegation.
- Assumed: [A163] when any API call answers 401 with `login_url`, the web app goes to `/auth/zer0/start?next=<current page>` once per page and not again within 30 s, so a browser that cannot keep the cookie never loops; `next` is honoured only for same-site paths outside `/auth`.
- Assumed: [A164] a laptop pointed at a Zer0 issuer (`CONTENT0_ENV=local` with `CONTENT0_ZER0_ISSUER`) must also set `CONTENT0_ZER0_CLIENT_SECRET` and `CONTENT0_SECRET_KEY`, so a session cookie is never sealed with the developer-mode key.
- Assumed: [A165] the P3-C MCP server ships seven tools named in the slice brief (`list_brands`, `create_post`, `list_calendar`, `propose_week`, `list_review_queue`, `review_post`, `get_ready_to_post_pack`); the rest of `zer0-integration.md`'s list (`get_brand`, `list_posts`, `get_post`, `list_ideas`, `add_idea`, `refine_post`, `submit_for_review`) comes later. Approve and request changes are one tool, `review_post`, with a `decision`.
- Assumed: [A166] an `X-Zer0-Identity` with an `act` claim (another agent calling for a person, contract C.3) is refused with a plain reason: content0 offers no tool to other agents yet, so no caller is allowed and no scope is defined. Identity is required on every `tools/call` whatever `CONTENT0_REQUIRE_IDENTITY` says.
- Assumed: [A167] each tool needs the role of the web route it wraps and is refused before any work with "… needs the <role> role in content0, and you are a <role>": `propose_week` and `review_post` need admin (A56: calendar and approval), `create_post` editor, the rest viewer. The service functions check the role again.
- Assumed: [A168] `review_post` approving uses `comment` as the override reason (A14): a failed check without a comment of at least 10 characters is refused with the web's sentence; with a passing post the comment is not stored.
- Assumed: [A169] the pack's file links are absolute `CONTENT0_PUBLIC_URL/api/files/<id>?download=1`; opening them needs a content0 sign-in (no signed or public links). `list_calendar` takes `from` and `to` (`to` excluded, at most 62 days) and lists every brand unless one is named.
- Assumed: [A180] Cloud Tasks and Cloud Scheduler call `/internal/*` with `Authorization: Bearer <CONTENT0_INTERNAL_TOKEN>` (constant-time compare), not an OIDC token for the runtime account: the service is public, the token is one Secret Manager secret per stage, and it is what scraper0 does. Without a configured token the routes answer 404.
- Assumed: [A181] content0 calls Cloud Storage and Cloud Tasks through their JSON APIs with an access token from the Cloud Run metadata server (no Google SDK, no new dependency), retrying 408, 429, 5xx and connection errors three times.
- Assumed: [A182] the GCS file store keeps the local store's keys and `asset_file` rows; `open_path` downloads into a local cache (`/tmp/content0-files`, 512 MB, least recently used removed first), since ffmpeg, the renderer and Range answers need a file.
- Assumed: [A183] each job is one Cloud Tasks HTTP task named after the job (a second dispatch is a no-op), with the maximum 30-minute deadline; `POST /internal/jobs/{id}/run` runs it inside the request (Cloud Run timeout 60 minutes) and answers 200 even when the job was already claimed. A task that cannot be created fails the job at once ("This run could not be queued"); the tick dispatches jobs queued for 10 minutes again and fails those queued for 2 hours.
- Assumed: [A184] `CONTENT0_FILES_BACKEND=gcs` needs `CONTENT0_FILES_BUCKET`; `CONTENT0_JOB_MODE=cloud_tasks` needs the queue, the internal token and (outside local and test) an https public URL; `CONTENT0_ENV=production` refuses SQLite, inline jobs, a non-https public URL and insecure cookies. Staging gets no extra rule beyond those.
- Assumed: [A185] migrations run when a new revision starts (`content0 serve` with `CONTENT0_AUTO_MIGRATE=true`), as sales0 and scraper0 deploy; there is no separate migration job.
- Assumed: [A186] the image is one Dockerfile: Node 22.16 builds `frontend/dist`, Python 3.12 slim runs the uv-locked environment with Playwright's Chromium (headless, no sandbox, Playwright's default), Debian's ffmpeg and the bundled fonts, as uid 10001. `content0 selfcheck` uses a throwaway SQLite database and file directory and renders at 10 fps.
- Assumed: [A187] CI runs the whole suite on SQLite and again on Postgres 17 with `--require-postgres`, plus `alembic upgrade head`, `check` and `downgrade base` on Postgres; browser and video tests run on the GitHub runner's Google Chrome (the suite's default channel) and apt's ffmpeg, as in sales0; the image's selfcheck runs in CI too.
- Assumed: [A188] staging deploys on every push to `main` (and on demand from any branch), production on demand from `main` or a `v*` tag, both after CI, through one shared `_deploy.yml` and `deploy/deploy.sh` (scraper0's shape). Staging has no MCP token (Zer0 calls only the registry's production `/mcp`), so MCP is off there; both stages sign in through the real Zer0 and serve the tenant `smalltech` (`CONTENT0_ZER0_TENANTS`, a repository variable can change it).
- Assumed: [A189] the hosted model is router0 at `https://api.router0.smalltech.in/v1` (sales0's) with `claude-sonnet-5-5` as `CONTENT0_LLM_MODEL` and `claude-haiku-5-5` as `CONTENT0_LLM_MODEL_FAST` (repository variables can change both); the service runs with 2 CPUs, 4 GiB, concurrency 8 and at most 2 instances.
- Assumed: [A170] Google Docs and Figma sources are read through Zer0 whenever `CONTENT0_ZER0_ISSUER` is set (developer mode keeps the "not connected" stand-ins). The subject of the exchange is the signed-in person's delegation; without one, a mailbox subject with the person's email; a job with no person uses the email of whoever added the source (`added_by_email`). Zer0 decides; content0 stores no Google or Figma credential.
- Assumed: [A171] a connection's state is kept per tenant, person and target for 10 minutes and probed with one fresh exchange at most that often ("unavailable" is kept for 60 s only); a lent token is kept in memory until a minute before its lease ends (Figma: 3600 s) and never written anywhere.
- Assumed: [A172] Zer0's refusals map to states: `invalid_target` and `invalid_scope` are "not connected" with Zer0's own sentence and `action_url` `<issuer>/admin/t/<tenant>/connections`; `invalid_grant` is "not connected" without a link (the person signs in again); `temporarily_unavailable` or no answer is "unavailable". A source whose borrow is refused ends `needs_connection` with Zer0's reason, never `failed`; "unavailable" leaves it waiting (`pending`, with the reason) so the next run tries again.
- Assumed: [A173] Drive links (docs.google.com document, spreadsheets, presentation; drive.google.com `file/d/…` or `?id=`) are read with Drive v3: Docs and Slides exported as plain text, Sheets as CSV (the first sheet only), PDF, Word, TXT and MD downloaded and read like uploads (Word from its document XML, no new dependency), anything else refused in plain words; a 403 or 404 says the file is not shared with the lent Google account. Answers are bounded at 20 MB.
- Assumed: [A174] a Figma file is read at depth 2 plus `/nodes` for its styles, logo components and frames: solid colour styles, text styles (family, weight, size, line height, letter spacing in px, case), local COLOR and FLOAT variables in each collection's default mode with aliases resolved; a 403 on variables (non-Enterprise plans) is a note, not an error. Effect and grid styles, gradients and string variables are left out. A node-id in the link narrows the frames to that page, section or frame.
- Assumed: [A175] Figma logos are components (else layers inside the frames) named with "logo", "wordmark", "logotype" or "brandmark", at most six, exported as SVG. The ground comes from the name ("reversed", "white", "negative", "inverse", "knockout", "dark", "on dark" mean the dark ground; "black", "positive", "light", "on light" the light one), else from the mean luminance of the logo's own fills (above 0.6: dark ground). A logo is attached through the same upload service (sanitised, A43) only to a ground the brand has no logo for; otherwise it is kept as a reference file. The same SVG read again counts as already attached.
- Assumed: [A176] up to 12 top-level frames are the visual references: PNG at scale 0.5, stored as `reference` files with the brand id, the text of their visible text layers added to the source's text. A new reading replaces them, deleting the source deletes them, attached logos stay with the brand.
- Assumed: [A177] the extraction prefers values a Figma file states over guesses: the tokens prompt lists them as the brand's own (website values stay "observed"), and after the model's answer, Figma colours it left out are added to the palette (by hex, up to 24), and a palette, fonts or text role it did not give comes from the Figma styles (a style named like a role: headline, body, label, caption, footer, quote; the largest headline style wins), each citing the line of the source that states it, so it is marked "From source".
- Assumed: [A178] a Google Doc or Figma source added without a title takes the file's own name once it is read, instead of showing its link.
- Assumed: [A179] borrowed access never crosses tenants: lent tokens and states are kept per tenant and person, a mailbox subject only uses an email recorded in that tenant, files read from Figma are stored in the reading tenant only, and Zer0 picks the tenant from the subject, so another tenant's link or connection never applies.

### Phase 4: publish from the pack, numbers by hand (owner direction 2026-12-22: keep it easy)

- Assumed: [A190] approving a post that was made for a calendar slot schedules every channel of it at the slot's time (the post becomes "scheduled"); a post with no slot stays "approved" and can be scheduled by hand or marked as published straight away. Scheduling is a secondary, tucked-away control; the primary action on an approved post is "Mark as published" after posting from the pack.
- Assumed: [A191] the pack's caption is fitted to the channel: unchanged when it fits; otherwise the text is cut at the last whole sentence (else word, with "…") that leaves room for the hashtags on one last line, and hashtags beyond the channel's limit (Instagram 30) are dropped. The approved caption on the post never changes; the pack shows it beside the fitted one with a note.
- Assumed: [A192] one publication per post and channel. The post's status follows them: "published" when every channel has a live link, "scheduled" when every channel has a time, else "approved". "Mark as published" needs an http or https link, records who and when, and puts the link on the calendar slot (slot status "published"); "Undo" reverses a mistaken mark.
- Assumed: [A193] a published post is read-only (like an archived one): it stays as it was posted. "Make a video" and new posts reuse it.
- Assumed: [A194] the tracked numbers are impressions (shown as "views"), reactions, comments, shares, link clicks and saves (saves replace A53's follows: follows are an account number, not a post's). Engagements = reactions + comments + shares + saves; engagement rate = engagements / impressions over posts that gave impressions. A number nobody typed stays empty and is never counted as zero.
- Assumed: [A195] "What works" compares groups by pooled engagement rate (summed engagements over summed impressions, so one small post cannot swing it), needs at least two posts in each group and a lead of 20% over the runner-up, and is said in plain words with the numbers behind it ("4 carousels vs 6 single images; engagement rate 5.2% vs 2.5%"). Dimensions: format, theme (pillar), visual type, video vs still, channel; the video-vs-still line is left out when the format line already says it.
- Assumed: [A196] numbers come in three ways stored the same: typed on the post page, a pasted CSV (header row; `url` = the live link, or `post_id` + `channel`; any of the six numbers; optional `date`; common column names such as "likes", "views", "link" are understood; bad rows are reported by line number and the rest imported), and a connected metrics source (none today). No sample or invented data is ever shown.
- Assumed: [A197] the owner's `MetricsSource` is the existing `PerformanceSource` protocol under a second name (`providers/base.py`), so there is still exactly one interface; `CONTENT0_PERFORMANCE_SOURCE=none` is the clean "not connected" state and the daily tick calls nothing.
- Assumed: [A198] results feed planning without a model call: every change of numbers rewrites the brand's learned "what works" notes from A195 (with their evidence; notes a person edited are left alone; notes the numbers no longer support are removed), and the weekly batch adds a ranking weight for a candidate's pillar and format equal to its lift over the brand's mean engagement rate (from -0.5 to +1, groups of two or more posts, the last 180 days).
- Assumed: [A199] "Due today" (what to post today or is overdue, in the tenant's zone, earliest first, plus how many approved posts have no time) sits at the top of the Calendar and, when something is due, of the Library (the home page). Each item opens the post at its pack. The server's sweep moves due times to "ready to post" every 5 minutes; the list shows a due time at once.
- Assumed: [A200] with a publisher connected (none today), a due publication goes to it only when the channel account says "through the publisher" and it is less than 24 hours late; a temporary failure is retried after 2, 4 and 8 minutes with the same key; then "failed" with "Retry" and "Post by hand instead".
- Assumed: [A201] channel accounts (handle, page link, posting mode, default "by hand") are an admin's advanced setting under Connections › Channel accounts; nothing asks for them on the way to posting.

- Assumed: [A202] content made elsewhere (owner, 2026-12-22: "upload the selected content which we are producing through claude and other means") is uploaded as files plus caption, channels and an optional time or calendar slot, and becomes an ordinary post with an image, carousel or video asset built from the files: one image is an image post; two to ten images, or a PDF with or without images, a carousel; one MP4 a video. Images are kept as PNG; a carousel gets a PDF for LinkedIn (the uploaded one, else made from the images); a video gets a poster frame and a GIF made by ffmpeg. It enters the same draft → review → approval → slot → pack → publish flow. Limits: images 320 px a side or more and at most 20 MB, a PDF 50 MB, an MP4 200 MB.
- Assumed: [A203] uploaded files are checked, not redrawn: size or ratio per channel (the platform's usual ratios plus the brand's sizes), slides of one size, the channel's number of images, a PDF for a channel that takes images, caption length and hashtags. All are warnings, never failures, so nothing an uploaded file breaks blocks approval; the person decides.
- Assumed: [A204] the visual of an uploaded post is only ever the files: regenerate, refine of the visual, the spec editor, "Make a video", the video editor and restoring a revision refuse it in plain words; "Replace files" and "Add slides" upload again (an approved post returns to draft). Captions stay editable and refinable.
- Assumed: [A205] a time given with an upload is kept on the post and schedules every channel when the post is approved (like a slot's time, A190); dropping files on an open calendar slot uploads a post for that slot (its channel, linked like a produced post). A slot that already has a post refuses a second one.
- Assumed: [A206] Claude pushes content through Zer0 with two MCP tools, `submit_post` (caption, assets, optional brand, channels, title, slot, time) and `attach_asset` (more files or a replacement for an uploaded post), both needing the editor role. Assets are given as base64 (at most 20 MB each) or a public http or https link read by the same guarded fetcher as sources (at most 5 MB, private addresses refused); at most 10 per call.
- Assumed: [A207] the owner parked P4-B (performance) and P4-D (ease-of-use pass) on 2026-12-22 after P4-B had been built: the built and tested parts (A194-A198) stay as they are and are not extended for now.

- Assumed: [A208] (DORMANT since A221) the owner's decision of 2026-12-22 narrows A52 for LinkedIn company pages only: each tenant connects its OWN LinkedIn app (Community Management API, Development tier) and its page in Zer0, and content0 borrows it like Figma and Google (token exchange `audience=linkedin`, scopes `linkedin:post` and `linkedin:read`, the answer naming `organization_urn`; identity.md C.7). `LinkedInPagePublisher` implements the one `Publisher` protocol; `CONTENT0_PUBLISHER=auto` (the default) means LinkedIn pages when content0 signs in through Zer0 and none in developer mode. X and Instagram stay by hand from the pack; the pack stays the fallback for every channel and every failure. Only `providers/zer0/linkedin.py` (and its base-address setting) may name LinkedIn's API host; the source scan enforces it.
- Assumed: [A209] what goes to LinkedIn is the pack's LinkedIn channel unchanged: an image post uploads the image (Images API), a carousel its PDF as a document (Documents API), a video its MP4 in the parts LinkedIn asks for (Videos API, finalized with the parts' ETags), and a post without files is text only. The commentary is the fitted caption in LinkedIn's little text format (reserved characters escaped, each hashtag written as LinkedIn's hashtag template so it stays a hashtag). The post's URN from `x-restli-id` becomes the live link `https://www.linkedin.com/feed/update/<urn>`. `LinkedIn-Version` is a setting (`CONTENT0_LINKEDIN_VERSION`, 202511).
- Assumed: [A210] "Publish to LinkedIn page" on an approved post first shows exactly the text and files that will go, then posts at once; a scheduled post goes at its time when the brand's LinkedIn account is set to "through the publisher" (a checkbox beside the schedule). A scheduled hand-off acts for the person who approved the post (else who made it), whose borrowed connection it uses; if that connection is missing at the time, the post waits as "ready to post" with the reason instead of failing. Errors are plain: an expired or revoked connection says to reconnect the page in Zer0 (no retry), a rate limit or LinkedIn being down is retried later with the same key, anything else names LinkedIn's reason. The page's recent posts (`linkedin:read`) can be read into a LinkedIn property as "already said" history. No live LinkedIn call is made in tests; a fake LinkedIn records every request.

- Assumed: [A211] (P4-C) a `<!DOCTYPE` or `<!ENTITY` anywhere in a feed or sitemap outside CDATA refuses it; inside CDATA it is the post's own content.
- Assumed: [A212] (P4-C) filtering the review queue by another tenant's or an unknown brand is 404 "This brand does not exist." (an archived brand still filters).
- Assumed: [A213] (P4-C) picking a repurpose candidate claims it first with a conditional update; a second pick at the same moment gets 409 "This candidate was already picked."; a pick that fails leaves it free. A blank rewrite topic is 422. Idea links are http or https addresses with a host (agent-made links come from items already limited to those).
- Assumed: [A214] (P4-C) "already said" ranks only chunks holding a term that starts with one of the query's first 20 terms, at most 2000 chunks, newest items first; BM25's IDF is computed over that set.
- Assumed: [A215] (P4-C) when glyphs overhang the line box at the slide's top or bottom safe edge (line height below ascent plus descent), the renderer pads that text layer by exactly the overhang; text inside visuals is not padded.
- Assumed: [A216] (P4-C) a brand without content pillars finds gaps by up to 5 equal-share themes: calendar themes running from 90 days back to 90 days ahead, then pillars of recent posts and property items, then the most frequent item topics; with none, there are no gaps as before. The weekly batch's coverage step uses the same.
- Assumed: [A217] (P4-C) a notifications bell in the shell shows the unread count (polled every 30 s) and the latest 8; the full list stays on the Review page.
- Assumed: [A218] (P4-C, revises A160) the session cookie records when Zer0 last confirmed the role; after `CONTENT0_SESSION_RECHECK_MINUTES` (10) the next page load goes through a silent sign-in (`prompt=none`) and the new role applies; "no access" ends the session; "login required" leads to the ordinary sign-in; when Zer0 cannot be reached the session is kept until its hard end. Zer0 has no userinfo endpoint, so the re-check is this redirect, never a server-side call. Deploys update env vars and secrets by key (`--update-env-vars`, `--update-secrets`), never replacing what Terraform set.
- Assumed: [A219] (P4-C, revises A174) Figma styles and components are listed through `/v1/files/:key/styles` and `/components` (plus any the depth-2 file names), their values read through `/nodes`, variables through `/variables/local`; a refusal from any of these is a note, not an error.

- Assumed: [A220] (P4-X) a LinkedIn page analytics export (Analytics → Content → Export; XLS, XLSX, or a CSV saved from it) is imported into a LinkedIn property chosen or made on the spot. The header row is the first one (in the first sheets) that names a post link, since LinkedIn puts a note above it; columns are matched by their normalised names, also when a header carries extra words ("Click through rate (CTR)"), and the answer lists the columns found and those not used. Each row becomes a property item (text, link, date, the post's format when its type says one), so it counts as "already said" and reaches planning like pasted history. Its numbers (impressions, views, clicks, CTR, likes as reactions, comments, reposts as shares, follows, engagement rate; a rate given as a percentage is stored as a share) are kept on the item, the minimal store the parked Performance screen can read later. Importing again updates the same posts in place, matched by link. A row without a link, a link twice, or a value that is not a number or a date is reported by its line. `openpyxl` and `xlrd` read the files.

- Decided: [A221] (owner, 2026-12-22) the LinkedIn Community Management API route is dropped: an earlier application was never approved and the process does not work for us. The LinkedIn page publisher of A208-A210 (content0) and the LinkedIn lending of identity.md C.7 (zer0) were already committed; they stay in the code but are DORMANT: content0's `CONTENT0_PUBLISHER` defaults to `none` (only `linkedin` switches the publisher on, and only then do "Publish to LinkedIn page", "Read from LinkedIn page" and the session's `capabilities.linkedin_api` appear), and Zer0's `ZER0_LINKEDIN_ENABLED` defaults to off (no admin page, no lending). The generic `Publisher` protocol and the "no publisher connected" state stay: browser automation (Linear SMA-187) is the future route. Posting today is the ready-to-post pack; reading the page today is the LinkedIn page export import (A220). A52 holds again in practice; the source scan still allows LinkedIn's host only in the dormant module.

- Decided: [A222] (owner, 2026-12-24; narrows A52 and replaces SMA-187 as the posting route) LinkedIn company pages, X and Instagram are posted and read through the posting service **Zernio** (formerly Late, zernio.com): one OAuth connection per page (the person connecting must be a page admin); text, images, PDF documents (carousels), video and polls; schedule, edit text, delete, webhooks; numbers for every page post, including posts not made through it; 2 accounts free, then $6 per account a month. Compared on 2026-12-24: Zernio about $6 a month for us; Ayrshare $149 a month ($299 with history); bundle.social $100 a month with 30 days of page analytics only; Lime Social has no confirmed company-page support and no reading; PostFast, Publora and Post for Me were also looked at. **Ayrshare is the documented fallback**: the posting-service registry takes a second provider without changing the core (`CONTENT0_AYRSHARE_API_KEY` exists as a placeholder; no Ayrshare provider is built). scraper0 (SMA-187) is no longer the company-page route; its `recent_activity` stays only a possible extra reader. API facts: `spec/integrations/zernio.md`.
- Assumed: [A223] (scope) a tenant connects a posting service once by pasting its API key on Connections (admin); one brand may override it with its own key (for an agency whose clients each hold an account). The key is stored encrypted at rest (Fernet, purpose `posting_key`, from `CONTENT0_SECRET_KEY`) and never shown again (only its last 4 characters). For a single-tenant deployment or local testing, `CONTENT0_ZERNIO_API_KEY` from the secret store is the fallback when the tenant has pasted none. `CONTENT0_PUBLISHER` stays the deployment default and now defaults to `zernio` ("not connected" until a key exists); `none` turns publishing off and `linkedin` is the dormant A208 publisher.
- Assumed: [A224] (scheduling, option b) a scheduled publication on a channel whose account is set to the posting service is handed to Zernio at once with `scheduledFor`, so it goes out even when content0 is down. content0 shows it as "scheduled with Zernio", can reschedule it (`PUT`) or cancel it (`DELETE`, refused within 2 minutes of the time), and syncs its status back by webhook and, as a fallback, by polling on the tick. A post more than 24 hours overdue is not handed over (A61 still applies to the by-hand path).
- Assumed: [A225] (never twice) every hand-off carries the publication's idempotency key as Zernio's `Idempotency-Key` header and as the post's `externalId`. The publication keeps a hand-off state (`none` → `submitting` → `accepted`, or `unknown` after a timeout or an unclear answer). Before any retry from `submitting` or `unknown`, content0 lists `GET /v1/posts?externalId=<key>` and adopts the post it finds; only when none exists does it send the create again, with the same key. A new key is made only after a cancel (a new post on purpose).
- Assumed: [A226] (webhooks) Zernio calls `POST /hooks/zernio/{connection_id}` with a lowercase hex HMAC-SHA256 of the raw body in `X-Zernio-Signature`, keyed with a secret content0 generates per connection; content0 registers the webhook itself when `CONTENT0_PUBLIC_URL` is an https address (not on a laptop), and dedupes on `X-Zernio-Event-Id`. Without a public URL, the tick polls handed-over publications that are due or overdue.
- Assumed: [A227] (reading) a social property (LinkedIn, X, Instagram) whose brand has a connected account is read from Zernio (`GET /v1/analytics?accountId=`, last 365 days): each page post becomes or updates an item ("already said", origin `service`) with its numbers; on demand ("Read from Zernio") and on the property's periodic refresh. Numbers are kept as history (`item_metric` per item; `metric_snapshot` with origin `source` when the post is one of content0's publications, matched by Zernio post id or live link). Tracked: impressions, reactions, comments, shares, clicks, saves, follows. There is no new Performance screen: numbers show on the post and on the property item.
- Assumed: [A228] content0 uses Zernio's v1 API (`https://zernio.com/api/v1`): its shapes are confirmed against the live account, and it gives the page's own posts with numbers in one call. v2 is Zernio's recommended version; v1 is fixed until 2027-03-07 and keeps working after. All Zernio calls live in one module, so the move to v2 is local.
- Assumed: [A229] (UI) Connections has a "Posting service" card: "Connect Zernio" (paste the key), then per brand "Connect LinkedIn page / X / Instagram" (Zernio's own connect screen in a new tab) and a picker of the connected accounts per channel, with a state per channel: not connected, connected, needs reconnecting, error. A LinkedIn personal profile cannot be picked for the company-page channel. An approved post offers "Publish now" and "Schedule", each with a confirm step listing exactly what goes where; the Calendar shows scheduled publications on their day. MCP: `publish_post` (editor) publishes now or schedules; `get_ready_to_post_pack` reports each channel's publishing status.
- Decided: [A230] (owner, 2026-12-28: "it's reading the posts, but I want them on the calendar too") the Calendar shows what is already on the brand's pages next to content0's own slots, in the week and month views. (1) Every post read from the posting service (property items with origin `service`, by `published_at`, in the tenant's time zone like the slots) is a green "Published" chip on its day with the channel mark, the first line and impressions and reactions; it opens a detail with the full text, every number, "Open on LinkedIn" and "Make a new post from this", which opens the item on Properties (picked out) where the existing Repurpose turns it into ideas; no new generation path. (2) A page post that is one of content0's publications (same live link, or its platform post id in the link) is shown once, as content0's: its numbers go on its slot, or, with no slot in the range, it is a "Published" chip that opens the post. (3) Posts scheduled in Zernio outside content0 (`GET /v1/posts?status=scheduled&accountId=`, leaving out any post whose id is on a publication or whose `externalId` is a content0 key) are kept in `external_post` and shown read-only as dashed "Scheduled in Zernio" chips; they are replaced on every "Read from Zernio" and on the daily tick, so a post published, moved or cancelled in Zernio is right after the next read (a failed listing keeps the last read). One endpoint, `GET /api/calendar/entries?brand_id&from&to` (viewer, at most 62 days), returns the slots plus `published` and `scheduled_external`, with empty fields left out to keep it small; the Calendar reads only this.

From the brief itself (not a new decision): Assumed: match the Zer0 stack's Python agents (Python, FastAPI,
SQLAlchemy + Alembic, Postgres in production and SQLite on a laptop, a background job runner, LLM through
router0).
