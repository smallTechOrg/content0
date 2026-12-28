# Web app: content0

Screens and interactions. Phase 1 screens are specified in full, with the `data-testid` values the end-to-end
run relies on. Later screens are listed with their phase; in Phase 1 they exist as labelled stubs.

## Rules for every screen

- Works from 360 px wide with no horizontal scroll; the shell's navigation collapses to a menu button below
  768 px.
- No blocking browser dialogs (`alert`, `confirm`, `prompt`). Confirmations use the in-app `ConfirmDialog`;
  messages use toasts (`data-testid="toast"`).
- All model and user text is shown as text. Nothing is injected as HTML.
- Every action that starts background work shows feedback at once (button spinner) and then live step progress.
- Errors show the API's `message` and `hint`, with a way to retry. No raw error codes or stack traces.
- A stub is never mistaken for a bug: stub pages use `StubPage` with the title, one sentence on what will be
  there, and "Coming in phase N" (`data-testid="stub-page"`).
- Plain words: "brand", "post", "image", "carousel", "video", "check", "approve".

## Shell

Since A233 and A235 the navigation is Calendar, Add posts, (Create, only when switched on), Review, Library, Brand,
and "More" (Properties, Performance, Connections), and `/` goes to the Calendar once a brand is saved. The table is
Phase 1's.

Left navigation (top bar menu on phones), `data-testid="nav-<key>"`:

| Item | Route | Phase 1 |
|---|---|---|
| Create | `/create` | real |
| Library | `/library` | real |
| Brand | `/brands/:id` (the current brand) | real |
| Calendar | `/calendar` | stub: "Themes, cadence, slots and the weekly batch. Coming in phase 2." |
| Review | `/review` | stub: "The review queue for the content head. Coming in phase 2." |
| Properties | `/properties` | stub: "Your website, blog and social accounts: what was said, what to repurpose. Coming in phase 2." |
| Performance | `/performance` | stub: "Results per post and channel. Coming in phase 4." |
| Connections | `/connections` | stub listing Google Drive and Figma, each "Not connected" with the reason from `GET /api/session`, "Connections come through Zer0 in phase 3."; and one fixed line "Publisher: none connected. Post from the ready-to-post pack on any approved post." There is no entry per network. |

Header: brand switcher (`data-testid="brand-switcher"`; "New brand" opens the wizard), and the identity line.
In developer mode it reads "Developer mode · tenant `<slug>`" (`data-testid="dev-mode-badge"`).

When `llm_configured` is false a banner says "The LLM gateway is not configured. Set CONTENT0_LLM_BASE_URL,
CONTENT0_LLM_API_KEY and CONTENT0_LLM_MODEL in .env and restart." (`data-testid="llm-banner"`).

`/` goes to `/setup` when the tenant has no brand, to `/setup/:brandId` when its only brand has no saved
version, else to `/library`.

## Setup wizard (`/setup`, `/setup/:brandId`)

### Quick start first (`/setup`)

`/setup` opens the quick start (`quickstart`), one screen:

- **Brand name** (`quickstart-name`).
- **Add a source**: tabs Website (`quickstart-url`, read as a whole website), Upload (`quickstart-file`; PDF,
  TXT, MD) and Paste (`quickstart-text`). One source is enough.
- **Build my brand** (`quickstart-build`): creates the brand, adds the source, starts the extraction and opens
  `/setup/:brandId?quick=1&job=<id>`, which shows the live steps (`step-progress`) and then one review screen
  (`quick-review`): the proposed profile (`quick-profile`: summary, voice, audience, pillars), the design system
  (`quick-design`: palette swatches `quick-swatch`, modes, fonts `quick-fonts`) and a sample image rendered at
  once with its check list (the preview route, `design-preview`), then **Save** (`quick-save`) → toast "Brand
  saved", `/brands/:id`, and a link to the advanced setup to edit every field. A source that cannot be read stops
  the build with a plain reason and an alternative; the brand already made is reused by the next try.
- **Start with defaults** (`quickstart-defaults`, admin): saves the starter design system (A131) as version 1
  with the name typed and lands on `/brands/:id`, ready for posts.
- **Advanced setup** (`setup-advanced`) → `/setup?advanced=1`: the 7-step wizard below.

The review screen never lists issues: extraction fills every gap from the starter (A133), so a proposal carries no
error, and fields that use a default show nothing.

> **Assumed (A134):** the quick start and its review live on the existing routes (`/setup`,
> `/setup?advanced=1`, `/setup/:brandId?quick=1&job=<id>`) instead of new paths, so the router is unchanged;
> without `?quick` `/setup/:brandId` is the wizard as before (and picks up the quick start's proposal as its draft).

### Advanced setup: the 7-step wizard (`/setup?advanced=1`, `/setup/:brandId`)

A stepper (`data-testid="wizard-step-<n>"`, current step marked). Leaving and returning resumes at the first
incomplete step. Steps:

1. **Name** — field `brand-name`, button `brand-create`. Creates the brand.
2. **Sources** — "Add what describes your brand: guidelines, strategy, your website."
   - Tabs: Paste (`source-paste-title`, `source-paste-text`, `source-paste-add`), Upload
     (`source-upload-input`; PDF, TXT, MD), Link (`source-url-input`, a choice "one page" or "whole website",
     `source-url-add`), Google Doc (`source-gdoc-input`, `source-gdoc-add`), Figma (`source-figma-input`,
     `source-figma-add`).
   - The list (`source-item`) shows title, kind, status and size. A Google Doc or Figma source without a
     connection shows the badge "Needs a Zer0 connection" (`source-needs-connection`) and the alternative
     ("Download it as PDF and upload it, or paste the text"). It is not an error and does not block the wizard.
   - `sources-next` is enabled when at least one source is `ready` or `pending`.
3. **Extract** — button `extract-start`. Live progress (`step-progress`, one row per step:
   `step-gather`, `step-profile`, `step-tokens`, `step-rules`, `step-validate`, each with its status and
   detail). On failure: the message, the hint and `extract-retry`. Skipped sources are listed with the reason.
4. **Review the profile** — a form over `BrandProfile`, grouped: Summary and tagline, Voice, Audience,
   Offerings, Pillars, Series, Channels, Examples, Hashtags, Goals. Each group has a provenance chip
   (`provenance-chip`): "From source" (opens the quote and the source title), "Inferred", "Default", "Edited".
   Fields are plain inputs and lists with add and remove.
5. **Review the design system** — sections, each editable, each with provenance chips:
   - Colours: swatch, name, hex input, usage (`palette-row`); add and remove.
   - Modes: per mode, a role → colour picker limited to the palette; live contrast figures for text and
     highlight on the ground.
   - Type: allowed families; per text role family, weight, tracking, case, size range, line limit.
   - Sizes: label, channel, width, height, flow, default per channel.
   - Margins and shapes.
   - Anatomy: the ordered regions with slot, alignment, required, and part options (headline line limit and
     highlight count; footer template and missing text).
   - Visuals: allowed types with their `when` sentence and options.
   - Copy rules and Checks (each preflight rule: on or off, fail or warn).
   - "Could not be expressed" (`unmapped-list`): sentences from the sources the schema does not cover.
   - Checks panel (`design-issues`): errors block saving; warnings do not. Messages name the field in plain
     words and offer a fix ("Light mode has no text colour. Pick one, or use the suggested #1A1A1A."). Only issues
     on groups the person edited are listed; everything else is one summary line (`design-issues-summary`) that
     opens to the list. The save step does the same (A135).
   - Preview panel (`design-preview`): choose visual type, mode and size; `preview-render` renders a sample with
     the unsaved values and shows the image (`preview-image`) and its check list (`preflight-list`).
6. **Fonts and logos**
   - Fonts: each family the design system names, with its state: "Bundled font attached", "Uploaded", or
     "Missing" with two actions: pick a bundled font by name (`font-bundled-select`, `font-bundled-add`) or
     upload a file (`font-upload-input`). The bundled list shows the licence.
   - Logos: two slots, "For light grounds" (`logo-light-input`) and "For dark grounds" (`logo-dark-input`); SVG
     or PNG; each shows the uploaded logo on the matching ground colour of the design system.
7. **Save** — the readiness checklist (`readiness-list`: version, fonts, logos, issues), an optional note, and
   `brand-save`. On success: toast "Brand saved", then `/brands/:id`.

Steps 4 to 7 work without step 3 too ("Set up by hand" on step 3, `extract-skip`): the forms start from the
starter design system (`GET /api/design-system/starter`, A131), which can be saved as it is, every group marked
"Default". A logo is never required: until one is uploaded the readiness row says the brand name is drawn as text
in its place (A132).

> **Assumed (A135):** "fields the user edited" means the provenance groups (A19) whose value differs from what the
> draft started from (the proposal, the saved version or the starter); an issue belongs to the group its path
> points into.

## Brand page (`/brands/:id`)

Tabs (`data-testid="brand-tab-<key>"`): Profile, Design system, Sources, Fonts and logos, Versions.

- Profile and Design system: the same editors as the wizard, read-only for viewers and editors, with "Edit" and
  "Save as new version" for admins (`brand-save`).
- Sources: the list with add, refresh, delete; "Refresh from sources" (`extract-start`) runs extraction again and
  opens the proposal as a diff (`proposal-changes`): per changed group, before and after, with "Keep mine" /
  "Take new" where the current value was edited by hand; then "Save as new version".
- Knowledge search box (`kb-search-input`, `kb-search-results`).
- Versions: number, note, who, when; "View" and (admin) "Restore" with confirmation.
- Header shows the version number (`brand-version`) and the readiness state.

## Create (`/create`)

One form (`data-testid="create-form"`):

- Brand (preselected), **Topic** (`create-topic`, multi-line: "What is this post about? Paste facts and numbers
  you want used.").
- **Channels** (`channel-linkedin`, `channel-x`, `channel-instagram`; at least one).
- **Format** (`format-auto`, `format-image`, `format-carousel`, `format-video`). Video is disabled with the
  reason when `capabilities.video.available` is false.
- **Creative direction** (open by default, `direction-panel`): Angle (`direction-angle`), Notes
  (`direction-notes`: "Anything you want the agent to follow"), Visual (`direction-visual`: Auto or one of the
  brand's allowed visuals), Mode (`direction-mode-<key>`; a choice is required when the brand's design system
  says to ask), Size per chosen channel (`direction-size-<channel>`), Slides (carousel), Length in seconds
  (video), Series label, Source and Data basis for the footer.
- **References** (`reference-add-text`, `reference-add-url`, `reference-upload-input`): listed with a note on
  image files: "Shown to reviewers; not read by the agent."
- `create-submit` ("Create post"). If the brand is not ready the button is replaced by the readiness checklist
  with links to fix each item.

On submit the app goes to `/posts/:id` with the run in progress.

## Post (`/posts/:id`)

- **Header:** title (editable), status badge (`post-status`), brand and version, channels, format, revision
  number, and the allowed status actions: `post-submit` ("Submit for review"), `post-back-to-draft`,
  `post-approve` (admin). Approving with a failed check opens a dialog that lists the failed rules and asks for a
  reason (`approve-override-reason`); the reason is then shown on the post (`approval-override`).
- **Run progress** (`step-progress`) while a job is running: `step-context`, `step-plan`, `step-draft`,
  `step-review`, `step-design`, `step-render`, `step-motion` (video), `step-preflight`, `step-save`, each with
  status, detail and seconds; a Cancel button. Editing is disabled until it ends. A failed run shows the
  message, the hint and `run-retry`.
- **Plan** (collapsible, `post-plan`): key message, angle, why this format, facts used with their source
  titles, assumptions, gaps, source warnings, and direction conflicts when present.
- **Direction** (`post-direction`): the creative direction given, with "Change direction and regenerate"
  (`post-regenerate`): the direction form of the create screen, prefilled; submitting runs production again for
  this post and keeps the earlier content in the history.
- **Captions** (`caption-<channel>`): the text, character count against the limit, editor score and notes,
  flags (`caption-flag`). Actions: Edit (`caption-edit`, textarea `caption-text`, `caption-save`), Refine
  (`caption-refine`: quick buttons `refine-quick-<key>` and a free instruction `refine-instruction`,
  `refine-submit`), Copy.
- **Visual** (`asset-panel`):
  - Image: the options side by side (`asset-option-<i>`), the selected one marked; `asset-select` picks one.
    Size tabs (`rendition-<size_key>`) with the channels each size serves; the image (`asset-image`);
    Download.
  - Carousel: a slide strip (`slide-<i>`) and the selected slide large; Download PNGs and PDF.
  - Video: a player (`asset-video`, the MP4 with its poster), duration, "Default motion was used" when so,
    Download MP4 and GIF, and the scene frames below (`scene-<i>`).
  - **Checks** (`preflight-list`) for the shown slide: one row per rule (`preflight-rule-<rule>`) with pass,
    fail, warning or skipped, the message, and details on expand. Failures are red and listed first. A summary
    chip (`preflight-summary`) reads "All checks passed" or "N checks failed".
  - Design note (`design-note`).
  - **Edit** (`asset-edit`): a form generated from the spec (series label, headline, highlight phrase, the
    visual's fields, footer source and basis), plus Mode, Size per channel and Visual type; `asset-save`
    re-renders. Brand rules the edit would break are listed inline as warnings (`asset-edit-violations`) before
    saving; the person may save anyway and the render is then checked and flagged. Structural errors block.
  - **Refine** (`asset-refine`): an instruction ("Make it a ranked chart", "Lead with the 68%").
- **Ready-to-post pack** (`pack-panel`, real in Phase 1; shown to every role):
  - Not approved: the panel shows one line, "Approve this post to get its ready-to-post pack."
    (`pack-locked`), and does not call the pack route.
  - Approved: loaded from `GET /api/posts/{id}/pack` and reloaded whenever the post's revision or status
    changes. One block per chosen channel (`pack-channel-<channel>`), in the post's channel order:
    - the caption as plain text with its character count against the limit; `pack-copy-caption` ("Copy
      caption") copies `caption` exactly; toast "Caption copied";
    - the hashtags as chips; `pack-copy-hashtags` ("Copy hashtags") copies them on one line separated by
      spaces; toast "Hashtags copied". With no hashtags the row reads "No hashtags in this caption" and has no
      button;
    - the files in posting order (`pack-file`): name, kind, size in pixels, and a Download link
      (`file.url` + `?download=1`); images and slides show a thumbnail;
    - the notes (`pack-note`), when any;
    - `pack-download-zip` ("Download <channel label> pack"): a plain link to the channel's `zip_url`.
  - `pack-download-all` ("Download the whole pack") links to the pack's `zip_url`.
  - Copying uses `navigator.clipboard.writeText` from the click handler; if the browser refuses, the text is
    shown selected in a read-only field with the toast "Press Ctrl or Cmd + C to copy". No blocking dialog.
  - A pack that cannot be built (409) shows the API's message in the panel.
  - A disabled button "Mark as published" (`pack-mark-published-stub`) with the label "Coming in phase 4" sits
    at the foot of the panel (A59): a labelled stub, not a control.
- **History** (`revision-list`): number, what happened, who, when; "View" shows that revision's captions and
  specs; "Restore" with confirmation.

## Add posts (`/add`; A232-A235)

`add-page`, two tabs `add-tab-figma` (default) and `add-tab-upload` (the upload form; also `/upload`). `?date=` is the
day of the first post, `?slot=` opens the upload tab for a time slot.

From Figma, one thing at a time:

1. Not connected: `figma-connect-card` with the three steps to make a token and one field (`figma-token`,
   `figma-connect`, `figma-token-error`). An editor is told to ask an admin (`figma-ask-admin`).
2. No file yet: `figma-file-form` (`figma-file-url`, `figma-file-add`).
3. The posts: `figma-page` (page picker), `figma-refresh`, `figma-read-at`, a grid of `figma-frame` (`data-frame-id`,
   `data-added`; an added one links to its post), `figma-show-all` for frames of other sizes, and a bar that stays in
   view: `figma-chosen`, `figma-carousel`, `figma-next`.
4. One `prepare-row` per post: `prepare-caption-N`, `prepare-when-N` (filled in with the next free days),
   `prepare-<channel>-N`, `prepare-title-N`, `prepare-remove-N`. `prepare-schedule` (admin) says what is missing
   (`prepare-blocked`, `prepare-row-problem`) or opens `prepare-confirm`, which lists every post with its time, caption
   and where it goes; `prepare-confirm-go` adds, approves and schedules them one by one. `prepare-drafts` keeps them as
   drafts; an editor has `prepare-review`. A row ends as `prepare-row-done` or keeps `prepare-row-error`.

On a post: `schedule-draft` (time, `schedule-draft-next`, `schedule-draft-confirm`, `schedule-draft-go`) approves and
schedules a finished post in one step; `post-figma` and `post-figma-refresh` for a post from Figma;
`publish-missing-<channel>` and `publish-deleted-<channel>` for a post no longer on the page (A236).

A scheduled channel that Zernio has not confirmed says why (`publish-waiting-<channel>`; `prepare-row-note` on Add posts),
and one the person posts themselves although an account is picked now says that (`publish-own-<channel>`) (A237).
`publication-notices` on top of a post's page names an earlier version that Zernio still holds or that went out during
an edit, with "I deleted it in Zernio" (`publication-removed-<channel>`) when content0 cannot reach that account; `lineup-problems` on the Calendar lists every post of the brand whose publication needs a look, with a link.

On the Calendar: `lineup` (`lineup-scheduled`, `lineup-approved`, `lineup-in-review`, `lineup-drafts`), `calendar-add`,
`calendar-day-add` on each day from today, `calendar-planned` chips, and dragging a scheduled chip to another day opens
`move-dialog` (`move-at`, `move-go`). With making posts off, the tabs are Calendar, Posting schedule and Settings, and
an open time slot is not shown on a day that already has a post.

## Library (`/library`)

A grid of post cards (`post-card`): thumbnail, title, brand, channels, format, status, check summary, flags
count, a "working" indicator. Filters: brand, status (`filter-status`), channel, format, search
(`library-search`). Empty state with a "Create your first post" button. Pagination: "Load more".

## Later phases (stubs in Phase 1)

| Screen | Phase | Contents |
|---|---|---|
| Calendar | 2 | Month and week views; themes as bands; cadence editor; slots with status; drag a backlog idea onto a slot; the idea backlog as a side panel; "Propose next week" and the curation view (accept, swap, edit, direct, skip), then "Produce accepted". |
| Review | 2 | Queue of posts in review, filters by brand, channel, author; open a post with comment threads anchored to a caption or a slide; "Request changes" and "Approve"; bulk approve for posts with all checks passed. |
| Properties | 2 | List of properties with last read time; items with "already used in" links; "Repurpose" (candidates to pick); coverage matrix and suggested gaps. |
| Brand › Learned notes | 2 | The notes the agent has learned, each with its evidence and an on/off switch. |
| Sign-in | 3 | "Sign in with Google" through Zer0; no other login. |
| Connections | 3-4 | Phase 3: Google Drive and Figma: state, what it is used for, a link to the Zer0 page where an admin connects it. Phase 4 adds two rows that are not Zer0 connections: Publisher and Performance source, each with its state and reason ("No publisher is connected. Post from the ready-to-post pack and mark the post as published."), and the channel accounts per brand (handle, page address, posting mode "by hand" or "through the publisher"; the second is selectable only while a publisher is connected). No entry per network. |
| Post › Publish | 4 | On the pack panel of an approved post: schedule per channel; per channel a publication row with its status (scheduled, ready to post, publishing, published, failed); "Mark as published" (replaces the Phase 1 stub) asks for the live link and the time and is the normal path; where a publisher is connected and the channel is set to it, the row shows the hand-off instead, with "Retry" and "Post by hand instead" on failure. |
| Performance | 4 | Per post and per channel; top and bottom posts; totals by pillar, format and visual type; manual entry per publication and CSV import, each number showing its origin; "Refresh" only while a performance source is connected. |

### Calendar (Phase 2, slice P2-F)

`/calendar` (`calendar-page`): brand picker `calendar-brand` (the shell's current brand), `calendar-timezone`,
the first-use prompt `tz-prompt` with `tz-use-browser` (admin), and tabs `calendar-tab-<key>` (calendar, batch,
cadence, themes, settings; the tab, `view` and `date` live in the URL). Calendar tab: `view-month`, `view-week`,
`calendar-prev`, `calendar-today`, `calendar-next`, `calendar-range`, `calendar-day` (`data-date`), `slot-cell`
(`data-slot-id`, `data-status`, `data-date`, `data-time`, `data-channel`), `theme-band`, `slot-add` (admin) and
its dialog `slot-add-dialog` (`slot-add-date`, `-time`, `-channel`, `-format`, `-pillar`, `-topic`, `-save`); a
slot opens `slot-dialog` (`slot-status`, `slot-post-link`, `slot-error`, `slot-retry`, `slot-topic`,
`slot-pillar`, `slot-format`, `slot-save`, `slot-idea`, `slot-idea-use`, `slot-remove`, `slot-remove-confirm`,
`slot-close`). Backlog `backlog-panel`: `idea-add`, form `idea-text`, `idea-link`, `idea-pillar`, `idea-format`,
`idea-priority`/`idea-pinned` (admin), `idea-save`; `backlog-search`, `backlog-filter`; `idea-row`
(`data-idea-id`, `data-status`, `data-pinned`, `data-priority`; draggable for admins) with `idea-pin`,
`idea-priority-select`, `idea-status`, `idea-dismiss`, `idea-restore`, `idea-use` → `idea-use-slot`,
`idea-use-confirm`, `idea-delete`, `idea-post-link`. Batch tab: `propose-week`, `batch-progress`, `propose-retry`,
`batch-week`, `batch-view`, `batch-summary`, `batch-not-connected`, `batch-produce`, `batch-produce-progress`,
`batch-slot` (`data-item-id`, `data-slot-id`, `data-state`, `data-decision`, `data-choice`) with
`batch-candidate`, `batch-alt`, `batch-chosen`/`batch-topic`, `batch-accept`, `batch-alternative`, `batch-idea` →
`batch-idea-select`, `batch-idea-use`, `batch-rewrite` → `batch-rewrite-text`, `batch-rewrite-save`,
`batch-direction` → `batch-direction-angle`, `batch-direction-notes`, `batch-direction-save`, `batch-skip`,
`batch-reset`, `batch-post-link`, `batch-post-status`, `batch-item-error`, `batch-retry`. Cadence:
`cadence-add`, `cadence-row`, `cadence-channel`, `-weekday`, `-time`, `-format`, `-pillar`, `cadence-save`,
`cadence-edit`, `cadence-active`, `cadence-delete`. Themes: `theme-add`, `theme-row`, `theme-name`, `-pillar`,
`theme-starts`, `theme-ends`, `theme-notes`, `theme-save`, `theme-edit`, `theme-delete`. Settings:
`settings-timezone`, `settings-use-browser-tz`, `settings-run-enabled`, `settings-run-weekday`,
`settings-run-time`, `settings-save`.

> **Assumed (A110):** a slot shows its own status until it has a post, then its post's status ("Produced" for a
> draft, "In review", "Changes requested", "Approved", "Archived"); a slot with a production error and no post
> shows "Failed". The slot status set of the API stays as it is.

> **Assumed (A111):** the calendar screen is one page with tabs (Calendar with the backlog beside it, Weekly
> batch, Cadence, Themes, Settings) rather than one long page; the month view stays seven narrow columns on a
> phone (slots as channel chips), the week view becomes a list of days below 768 px. Phones open on the week view.

> **Assumed (A112):** the batch tab shows the coming week's batch (else the newest) with a week picker for older
> ones; "Propose next week" always sends no `week_start` (the coming week). A run still going on after a reload
> is picked up from the batch's `job_id` / `produce_job_id`.

> **Assumed (A113):** retrying a failed slot (from the slot dialog or the batch item) is `produce` with that one
> item id (A77). Assigning an idea to a slot, by drag or "Use for slot", is admin only, because `PATCH` of a slot
> is admin; editors add ideas and delete their own unused ones.

> **Assumed (A114):** "Add creative direction" in curation edits angle and notes only (the other `Direction`
> fields are brand- and format-specific and stay on the post's own direction form); the rest of an item's
> direction is kept.

### Review (Phase 2, slice P2-G)

`/review` (`review-page`): the queue (`queue-row`, oldest submission first; filters `queue-filter-status`,
`queue-filter-brand`, `queue-filter-channel`, `queue-filter-author`; admin: `queue-select`, `queue-select-all`,
`bulk-approve`, result `bulk-result` with `bulk-skipped-row`), and the caller's notifications
(`notifications-panel`, `notifications-unread`, `notification-row`, `notification-mark-read`,
`notifications-mark-all`). On the post page, between the visual and the pack, `post-review`: the
`changes-requested-note` with its comment, `request-changes` (admin, post in review) and the comment threads
(`comment-thread`, `comment-anchor`, `comment-input`, `comment-submit`, `comment-reply-open`, `comment-resolve`,
`comment-reopen`, `comments-show-resolved`).

> **Assumed (A115):** "Approve" on a reviewed post is the Phase 1 header action (`post-approve`, with the
> override dialog when a check failed); the review panel adds no second Approve button. Bulk approve offers only
> rows with `bulk_approvable`; the other rows show why (a failed check, a running job), and the API's skip
> reasons are listed after the run.

> **Assumed (A116):** there is no route that lists the tenant's people, so the queue's author filter offers the
> authors seen in the queue so far (plus the one in the link). Filters live in the page address.

> **Assumed (A117):** the shell has no notifications mount point, so the notifications panel (unread count, list,
> mark one or all read, unread only) sits on the review page; opening a notification marks it read and goes to
> the post (a weekly batch opens the calendar). A shell bell with the unread count needs a change to the shell.

> **Assumed (A118):** "Request changes" is an inline form (comment of 3-2000 characters and what it is about),
> validated on submit with an inline message, never a dialog. The panel shows the latest change request while
> the post is in "changes requested". Comments of an earlier revision say "on revision N".

> **Assumed (A119):** "Show resolved" is off by default; all comments are loaded once (`include_resolved=true`) and
> resolved threads are hidden in the page, so the toggle needs no request. A new comment can point at the post,
> one caption of the post's channels, or one slide (image, scene) of the selected visual.

### Properties and learned notes (Phase 2, slice P2-H)

`/properties` (`properties-page`): a brand picker (`properties-brand`; the brand and the open property live in the
page address, `?brand=…&property=…`); the property list (`property-row` with `property-open`, `property-status`,
`property-last-read`, `property-error` and `property-last-good` after a failed read, `property-read` with its
progress `property-progress`, `property-delete` / `property-delete-confirm`); add (admin: `property-add`,
`property-kind`, `property-url`, `property-name`, `property-feed` for a blog, `property-save`); the open property's
items (`item-row`, `item-title`, `item-date`, `item-topics`, `item-used-in` with `item-post-link`, `item-search`,
`items-more`), "Repurpose" (`item-repurpose`, progress `repurpose-progress`, `item-candidates`, options
`repurpose-notes`, `repurpose-video`, `repurpose-start`), the candidates (`candidate-row` with `candidate-point`,
`candidate-passage`, `candidate-format`, `candidate-slides`; `candidate-make-idea`, `candidate-produce` →
`candidate-channel-<channel>`, `candidate-format-select`, `candidate-mode`, `candidate-angle`, `candidate-notes`,
`candidate-produce-start`; `candidate-dismiss`; afterwards `candidate-post-link` or `candidate-idea-link`); history
import for a social account (`history-mode-paste`, `history-mode-csv`, `history-file`, `history-text`,
`history-import`, `history-result`, `history-error-row`); and coverage (`coverage-matrix` with `coverage-cell`,
`coverage-window-30`, `coverage-window-90`, `coverage-gap`, `gap-max`, `gap-suggest`, progress `gap-progress`,
`gap-idea`, `gap-backlog-link`). Brand page, below the tabs: `brand-memory` with `memory-note` (`memory-kind`,
`memory-text`, `memory-evidence`, `memory-evidence-post`, `memory-toggle`, `memory-edit` → `memory-edit-text`,
`memory-edit-save`, `memory-edit-cancel`, `memory-delete` / `memory-delete-confirm`), `memory-learn` with
`memory-progress`, and `memory-empty`.

> **Assumed (A120):** "Repurpose" starts the split at once (no notes, no video) and opens the item's candidates
> when it ends; notes and "video may be suggested" sit in "Repurpose again with notes" inside the open item. The
> repurpose and gap jobs are not listed on any subject the page reads back, so their progress lives in the page
> and is lost on reload (the candidates and ideas they made are not). A read in progress comes back from
> `property.job_id`.

> **Assumed (A121):** "Produce now" is an inline form: channels (default: the profile's active channels, at most
> 3, else LinkedIn), format (default: the candidate's), mode (required when the brand asks for it), angle and notes.
> It links to the new post; the post page shows its production. "Make an idea" needs no form and links to the
> calendar, where the backlog lives (the calendar has no address for the backlog panel). Dismissed candidates are
> hidden behind "Show dismissed" and can still be picked (A97).

> **Assumed (A122):** "Already used in" and a note's evidence link to the posts as "Post 1", "Post 2"…: the item and
> the note carry only post ids, and asking for every post's title is a request per post (and a 404 for a post that
> is gone).

> **Assumed (A123):** the coverage matrix shows one period at a time (30 days by default, a switch for 90); each
> cell reads "posts / target"; a cell listed in that period's gaps is highlighted; the table scrolls inside its
> own box with the pillar column fixed, never the page. Every channel × format column is shown, so the layout does
> not move between brands. "Suggest ideas for gaps" (editor, 1-5 ideas, off when there is no gap) lists the ideas
> it added with their reason.

> **Assumed (A124):** history import offers "Paste posts" or "CSV file"; a chosen CSV is read in the browser (at
> most 2 MB) into the same text box, so it can be checked or fixed before the import. The report lists the
> imported count, duplicates and each refused line with its number; the text is kept when a line was refused.
> Learned notes: an admin sees an on/off switch, "Edit" (3-500 characters, inline) and "Delete" (asked in place);
> a viewer or editor sees "On" or "Off" and the evidence only.
