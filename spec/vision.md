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
   the files to download, and "mark as published" with the live link. content0 has no integration with any
   network's API. One publisher interface lets a browser-automation tool post the same pack later; until one is
   connected, "no publisher connected" is a normal state and a person posts.
7. **Measure and learn.** Results per post are typed in or imported, later supplied by the same automation tool
   through one interface, and feed the next plan. What the team approves and how it edits shapes what the agent
   proposes, as notes the content head can read and switch off.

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

From the brief itself (not a new decision): Assumed: match the Zer0 stack's Python agents (Python, FastAPI,
SQLAlchemy + Alembic, Postgres in production and SQLite on a laptop, a background job runner, LLM through
router0).
