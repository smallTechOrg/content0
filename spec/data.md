# Data: content0

Entities, fields, relationships and lifecycle. ORM models live in `src/content0/db/models.py`; the Phase 1
tables are created by migration `0001`, the Phase 2 tables and columns by migration `0002`. JSON columns hold the contract models named in the "Shape" column
(`architecture.md` › Layout › `contracts/`; the design-system schema is in `agent.md`).

Rules for every table:

- Primary key `id`: text, `new_id(prefix)` (prefix + 20 random base32 characters). Prefixes are listed per table.
- `tenant`: text, not null, on every table except `tenant`. It is the first column of every index and unique
  constraint. It is set and filtered only by `tenant_session` (`architecture.md` › Tenancy).
- `created_at`, `updated_at`: timezone-aware UTC.
- Deleting a parent deletes its children (`ON DELETE CASCADE`) and their files through the service layer.

> **Assumed (A39):** ids are prefixed random strings, not integers: they are safe in URLs and file names and do
> not leak counts across tenants.

## Phase 1 tables (migration `0001`)

### `tenant`
| Field | Type | Notes |
|---|---|---|
| `slug` | text, pk | Zer0 tenant slug; `CONTENT0_DEFAULT_TENANT` in developer mode |
| `name` | text | display name; defaults to the slug |
| `settings` | JSON | `TenantSettings`: `{"timezone": null, "weekly_run": {...}}`; used from Phase 2 (below) |
| `created_at` | datetime | row is created on first use of the tenant |

### `app_user` (prefix `usr_`)
People seen in this tenant, keyed by Zer0 `sub`. Developer mode has one row with `sub = "dev"`.
| Field | Type | Notes |
|---|---|---|
| `sub` | text | unique with `tenant` |
| `email`, `name` | text | from the identity; never used to match people |
| `role` | text | last role seen: `viewer`, `editor`, `admin` |
| `last_seen_at` | datetime | |

### `brand` (prefix `br_`)
> **Assumed (A02):** a tenant may have several brands (for example the company page and a product line). Each has
> its own profile, design system, sources, library and, from Phase 2, calendar.

| Field | Type | Notes |
|---|---|---|
| `name` | text | unique with `tenant` among brands that are not archived |
| `status` | text | `draft` (no saved version) or `active` |
| `current_version_id` | text, null | → `brand_version.id` |
| `archived_at` | datetime, null | archived brands are hidden; their posts stay readable |

### `brand_version` (prefix `bv_`)
A saved, immutable profile and design system. Posts remember the version they were made with.
| Field | Type | Shape / notes |
|---|---|---|
| `brand_id` | text | |
| `number` | int | 1, 2, 3 … per brand; unique with `brand_id` |
| `profile` | JSON | `BrandProfile` |
| `design_system` | JSON | `DesignSystem` |
| `provenance` | JSON | `{json_pointer: ProvenanceEntry}` |
| `note` | text | what changed, written by the person or "Imported from N sources" |
| `proposal_id` | text, null | the proposal it was saved from |
| `created_by` | text | actor `sub` |

`BrandProfile`:

```json
{
  "name": "string",
  "tagline": "string | null",
  "summary": "what the organisation does, 1-3 sentences",
  "language": "en",
  "voice": {"description": "string", "traits": ["calm", "practical"], "do": ["..."], "dont": ["..."]},
  "audience": [{"name": "string", "description": "string"}],
  "offerings": [{"name": "string", "description": "string", "priority": 1}],
  "pillars": [{"name": "string", "description": "string", "share": 0.4}],
  "series": [{"label": "string", "description": "string"}],
  "channels": [{"channel": "linkedin | x | instagram", "status": "active | planned", "notes": "string"}],
  "example_posts": [{"channel": "linkedin", "text": "string"}],
  "hashtags": {"always": ["#..."], "never": ["#..."], "max_per_post": 5},
  "logo_rules": ["plain sentences from the guidelines"],
  "goals": ["thought leadership in ..."]
}
```

`ProvenanceEntry`: `{"status": "source | inferred | default | manual", "source_id": "string | null",
"quote": "string | null", "note": "string | null", "updated_at": "…Z"}`. Keys are JSON pointers into
`{"profile": …, "design_system": …}`, at the level of one editable group, e.g. `/design_system/palette/0`,
`/design_system/text_roles/headline`, `/design_system/margins`, `/profile/voice`.

### `brand_source` (prefix `src_`)
| Field | Type | Notes |
|---|---|---|
| `brand_id` | text | |
| `kind` | text | `paste`, `upload`, `url`, `website`, `google_doc`, `figma` |
| `title` | text | |
| `locator` | text, null | URL, document link or Figma link; null for paste and upload |
| `file_id` | text, null | the uploaded original → `asset_file.id` |
| `status` | text | `pending`, `ready`, `failed`, `needs_connection` |
| `error` | text, null | plain sentence when `failed` |
| `text` | text | extracted text, at most 200,000 characters |
| `harvest` | JSON | website finds: `{"colors": [{"hex","count","where"}], "font_families": [{"family","count"}], "pages": [url]}` |
| `content_hash` | text, null | sha256 of `text`; a refresh that yields the same hash changes nothing |
| `added_by_email` | text | used by background refresh through Zer0 (Phase 3) |
| `fetched_at` | datetime, null | |

Lifecycle: created `pending` (or `needs_connection` for `google_doc` and `figma` without a connection) →
`ready` or `failed` after ingestion. Refresh sets it back to `pending`.

### `knowledge_chunk` (prefix `kc_`)
| Field | Type | Notes |
|---|---|---|
| `brand_id`, `source_id` | text | deleted with the source |
| `ordinal` | int | order within the source |
| `title` | text | source title, copied for display |
| `text` | text | about 900 characters, 150 overlap (ported chunking) |
| `terms` | text | normalised terms, space-separated, stop words removed: the search index |

### `brand_proposal` (prefix `bp_`)
The output of an extraction, waiting for a person.
| Field | Type | Notes |
|---|---|---|
| `brand_id`, `job_id` | text | |
| `status` | text | `ready`, `applied`, `discarded`; a new proposal discards older `ready` ones of the brand |
| `base_version_id` | text, null | the version it was compared with (refresh) |
| `profile`, `design_system`, `provenance` | JSON | as `brand_version` |
| `issues` | JSON | `[DesignIssue]`: `{path, code, severity: "error"|"warning", message}` |
| `font_resolution` | JSON | `[{family, status: "bundled" | "uploaded" | "missing"}]` |
| `unmapped` | JSON | sentences of guidance the schema could not express |
| `changes` | JSON | on refresh: `[{path, before, after, kept_manual: bool}]` |
| `skipped_sources` | JSON | `[{source_id, reason}]`, e.g. needs a connection |

### `asset_file` (prefix `f_`)
One row per stored file. The bytes live in the `FileStore` under `<tenant>/<kind>/<id>.<ext>`.
| Field | Type | Notes |
|---|---|---|
| `brand_id` | text, null | |
| `kind` | text | `logo`, `font`, `source_upload`, `reference`, `preview`, `render_png`, `render_html`, `render_mp4`, `render_gif`, `render_pdf`, `llm_failure` |
| `storage_key` | text | never returned by the API |
| `mime`, `bytes`, `sha256` | | |
| `width`, `height` | int, null | images and video |
| `meta` | JSON | e.g. `{"original_name": "..."}` |

`preview` files are deleted after 24 hours by the stale-job sweep.

### `brand_font` (prefix `bf_`)
| Field | Type | Notes |
|---|---|---|
| `brand_id` | text | |
| `family` | text | as read from the font file (name id 16, else 1) |
| `style` | text | `normal` or `italic` |
| `weight_min`, `weight_max` | int | equal for a static font; the `wght` axis range for a variable font |
| `source` | text | `bundled` or `upload` |
| `bundled_key` | text, null | key in `fonts/bundled/manifest.json` |
| `file_id` | text, null | → `asset_file`; set for uploads and for bundled fonts too (a bundled family's files are copied into the tenant's file store when it is attached, so the renderer reads every font the same way) |

Unique: (`tenant`, `brand_id`, `family`, `style`, `weight_min`, `weight_max`).

### `brand_logo` (prefix `bl_`)
| Field | Type | Notes |
|---|---|---|
| `brand_id` | text | |
| `ground` | text | `light` (for light grounds) or `dark` (the reversed logo, for dark grounds); unique with `brand_id` |
| `file_id` | text | sanitised SVG or PNG |
| `format` | text | `svg` or `png` |
| `width`, `height` | int | intrinsic size; the ratio is what preflight checks |

### `post` (prefix `po_`)
| Field | Type | Notes |
|---|---|---|
| `brand_id`, `brand_version_id` | text | the version used for the latest render |
| `title` | text | short label; from the plan, editable |
| `topic` | text | what the person asked for |
| `format` | text | `image`, `carousel`, `video` (the resolved format; the request may say `auto`) |
| `requested_format` | text, default `auto` | what the request asked for: `auto`, `image`, `carousel` or `video`; kept so a regenerate without a format repeats the request |
| `channels` | JSON | list of `linkedin`, `x`, `instagram` |
| `direction` | JSON | `Direction` (below) |
| `plan` | JSON, null | `Plan`: key message, angle, assumptions, gaps, facts used, attribution |
| `status` | text | `draft`, `in_review`, `approved`; Phase 2 adds `changes_requested` and `archived` (below); Phase 4 adds `scheduled` and `published` |
| `job_id` | text, null | the latest job working on it |
| `revision` | int | current revision number |
| `override_reason` | text, null | why it was approved with a failed check |
| `created_by`, `approved_by` | text | actor `sub` |
| `approved_at` | datetime, null | |
| `slot_id`, `idea_id`, `property_item_id` | text, null | Phase 2: where the post came from (below) |
| `pillar` | text(120), null | Phase 2: the content pillar it serves, for coverage |

`Direction` (creative direction, first-class input):

```json
{
  "angle": "string | null",
  "notes": "free text from the content head | null",
  "visual_type": "one of the brand's allowed visual types | null",
  "mode": "one of the brand's modes | null",
  "sizes": {"linkedin": "size key", "x": "size key"},
  "slide_count": "3-10 | null",
  "duration_s": "6-20 | null",
  "series_label": "string | null",
  "source": "string | null",
  "basis": "string | null",
  "reference_ids": ["ref_..."]
}
```

Status lifecycle (Phase 1):

```
draft ──submit (editor)──▶ in_review ──approve (admin)──▶ approved
  ▲                           │                               │
  └──── back to draft (editor)┘◀── any content edit or re-render (editor) ──┘
```

> **Assumed (A13):** changing the content of an approved post (caption, asset spec, refine, restore) returns it
> to `draft` and records it; an approval always refers to exactly what was approved.

### `post_caption` (prefix `pc_`)
> **Assumed (A16):** one caption per chosen channel. Variants are made with refine and kept in the history.

| Field | Type | Notes |
|---|---|---|
| `post_id` | text | |
| `channel` | text | unique with `post_id` |
| `text` | text | exactly what would be published, hashtags included; the ready-to-post pack copies it unchanged and reads the hashtags from it (A58) |
| `score` | int, null | editor's 1-10 for the shipped version; null when the review did not complete |
| `draft_score` | int, null | score of the first draft |
| `review_notes` | text | |
| `flags` | JSON | list of plain sentences: unsupported claims, platform limit breaks, "the editor review did not complete" |

### `asset` (prefix `as_`)
A designed visual for a post: one image option, the carousel, or the video.
| Field | Type | Notes |
|---|---|---|
| `post_id` | text | |
| `kind` | text | `image`, `carousel`, `video` |
| `option_index` | int | 0 or 1 for image options; 0 otherwise |
| `selected` | bool | exactly one selected asset per post |
| `mode` | text | a mode key of the design system |
| `spec` | JSON | `ImageSpec`, `CarouselSpec` or `VideoSpec` |
| `design_note` | text | two lines: layout choice and why; anything changed |
| `status` | text | `ready`, `flagged` (a failed check or default motion), `failed` |
| `error` | JSON, null | `{code, message, hint}` when `failed` |
| `version` | int | increments on every re-render |

### `asset_rendition` (prefix `ar_`)
One rendered output of an asset at one size. Sizes with identical width and height are rendered once and shared
by their channels (A06).
| Field | Type | Notes |
|---|---|---|
| `asset_id` | text | |
| `size_key` | text | key in the design system's `sizes` |
| `channels` | JSON | the channels that use this rendition |
| `width`, `height` | int | |
| `slide_index` | int | 0 for an image; slide number for a carousel; scene number for a video |
| `png_file_id` | text | the still (image, slide, or the scene's composed frame) |
| `preflight` | JSON | `PreflightReport` |
| `dom` | JSON | `DomReport`, kept for audit and re-checks |

Unique: (`tenant`, `asset_id`, `size_key`, `slide_index`).

### `asset_export` (prefix `ax_`)
Whole-asset files per size.
| Field | Type | Notes |
|---|---|---|
| `asset_id`, `size_key` | text | unique together with `kind` |
| `kind` | text | `mp4`, `gif`, `poster`, `html`, `pdf` |
| `file_id` | text | |
| `meta` | JSON | `{"duration_ms", "fps", "frame_count", "padded": bool, "notes": [..], "motion_source": "llm|preset"}` |

### `post_revision` (prefix `pr_`)
| Field | Type | Notes |
|---|---|---|
| `post_id` | text | |
| `number` | int | unique with `post_id` |
| `kind` | text | `generated`, `edit`, `refine`, `redesign`, `rerender`, `restore`, `status` |
| `summary` | text | e.g. "Refined LinkedIn caption: made shorter" |
| `snapshot` | JSON | captions (channel, text), asset specs, modes, selected asset, status, brand version |
| `created_by` | text | |

At most 50 revisions are kept per post; older ones are dropped, never revision 1.

### `reference` (prefix `ref_`)
Material the content head attaches to one request.
| Field | Type | Notes |
|---|---|---|
| `brand_id` | text | |
| `kind` | text | `text`, `url`, `file` |
| `title`, `locator` | text | |
| `file_id` | text, null | |
| `text` | text | extracted text read by the agent; empty for images |

> **Assumed (A12):** the agent reads the text of references (pasted text, URLs, PDF, TXT, MD). Image references
> are stored and shown to reviewers; the model does not look at them.

### `job` (prefix `job_`)
| Field | Type | Notes |
|---|---|---|
| `kind` | text | `JobKind` |
| `status` | text | `queued`, `running`, `succeeded`, `failed`, `cancelled` |
| `input`, `result` | JSON | |
| `steps` | JSON | `[StepState]` |
| `usage` | JSON | `{llm_calls, prompt_tokens, completion_tokens}` |
| `error` | JSON, null | `{code, message, hint}` |
| `subject_type`, `subject_id` | text, null | e.g. `post` / `po_…`, `brand` / `br_…` |
| `created_by_sub`, `created_by_email`, `created_by_name`, `created_by_role` | text | the context the job runs with |
| `cancel_requested` | bool | |
| `attempts` | int | |
| `started_at`, `heartbeat_at`, `finished_at` | datetime, null | |

### `llm_call` (prefix `lc_`)
The usage ledger. One row per attempt.
`job_id`, `purpose`, `model`, `prompt_tokens`, `completion_tokens`, `latency_ms`, `ok`, `error_code`, `created_at`.

### `audit_event` (prefix `au_`)
Who did what. Written for: brand version saved or restored, post status changes, approval overrides, deletions.
`actor_sub`, `action`, `subject_type`, `subject_id`, `data` (JSON), `created_at`.

## Phase 2 tables (migration `0002`)

Migration `0002` adds thirteen tables and four `post` columns; every table follows the rules at the top
(`tenant` first in every index and unique constraint, `ON DELETE CASCADE` from its parent). It changes no
column type: the new post statuses fit the existing 20-character `status`. Its downgrade returns posts in
`changes_requested` or `archived` to `draft` before dropping the columns, so Phase 1 code can read them. A
downgrade of the developer database is refused (A62).

### Additions to Phase 1 tables

`tenant.settings` holds `TenantSettings` (`contracts/calendar.py`), read and written only by
`tenancy/settings.py`:

```json
{"timezone": "Europe/Berlin | null", "weekly_run": {"enabled": true, "weekday": 4, "time": "09:00"}}
```

> **Assumed (A63):** the time zone is a tenant setting (IANA name), unset until an admin sets it; while it is
> unset every date is computed in UTC and the web app offers the browser's zone to the admin. The weekly run
> defaults to Friday 09:00 in that zone (A49) and can be switched off. Weekdays are numbered Monday = 0.

`post` gains (all nullable, set when the row is created and never changed afterwards):

| Field | Type | Notes |
|---|---|---|
| `slot_id` | text(40) | → `calendar_slot.id`: the post was produced for this slot. Index (`tenant`, `slot_id`) |
| `idea_id` | text(40) | → `idea.id`: the post was made from this backlog idea. Index (`tenant`, `idea_id`) |
| `property_item_id` | text(40) | → `property_item.id`: the item is the post's only fact source (A69). Index (`tenant`, `property_item_id`) |
| `pillar` | text(120) | the pillar the post serves: from the request, else the slot's, the idea's or the item's |

These are plain ids, not foreign keys: deleting a slot, idea or item leaves the post as it is.

Post statuses from Phase 2 (`posts/status.py`, owned by slice P2-C from Phase 2 on):

```
draft ──submit (editor)──▶ in_review ──approve (admin)──▶ approved
  ▲  ▲                       │    │                         │
  │  └── back to draft ──────┘    └─request changes (admin, with a comment)─▶ changes_requested
  │                                                                              │
  └───────────── back to draft (editor) ◀────────────────────────────────────────┤
                                     in_review ◀── resubmit (editor) ────────────┘
any status except archived ──archive (admin)──▶ archived ──restore (admin)──▶ draft
```

> **Assumed (A70):** Phase 2 adds `in_review → changes_requested` (admin; needs a comment, which is stored as a
> `change_request` comment), `changes_requested → in_review` and `changes_requested → draft` (editor),
> `* → archived` and `archived → draft` (admin). An archived post is read-only and hidden from the library unless
> the status filter asks for `archived`; nothing is deleted. Any content edit of a `changes_requested` post keeps
> it `changes_requested` (A13 applies to `approved` only).

### `calendar_theme` (prefix `th_`)
| Field | Type | Notes |
|---|---|---|
| `brand_id` | text | → `brand` |
| `name` | text(120) | |
| `pillar` | text(120), null | a pillar of the brand's profile, or free text |
| `starts_on`, `ends_on` | date | tenant-zone dates, both included; `ends_on >= starts_on` |
| `notes` | text | default `""` |

Index (`tenant`, `brand_id`, `starts_on`). Themes inform proposals for dates in their range; they force nothing.

### `cadence_rule` (prefix `cr_`)
| Field | Type | Notes |
|---|---|---|
| `brand_id` | text | → `brand` |
| `channel` | text(20) | `linkedin`, `x`, `instagram` |
| `weekday` | int | 0 = Monday … 6 = Sunday |
| `time` | text(5) | `HH:MM` in the tenant's zone |
| `format` | text(20) | `auto` (default), `image`, `carousel`, `video` |
| `pillar` | text(120), null | |
| `active` | bool | default true; an inactive rule makes no new slots |

Index (`tenant`, `brand_id`).

### `calendar_slot` (prefix `sl_`)
| Field | Type | Notes |
|---|---|---|
| `brand_id` | text | → `brand` |
| `starts_at` | datetime | UTC instant of the slot's local date and time |
| `channel`, `format`, `pillar` | | as `cadence_rule` (copied when the slot is made) |
| `origin` | text(10) | `cadence` or `manual` |
| `cadence_rule_id` | text, null | the rule that made it; null for a slot added by hand |
| `theme_id` | text, null | the theme in effect, if any |
| `status` | text(20) | `open`, `proposed`, `accepted`, `produced`, `skipped`; `removed` (never shown, A65) |
| `topic` | text, null | the accepted or hand-set topic |
| `direction` | JSON | `Direction` set on the slot (default `{}`) |
| `idea_id`, `post_id`, `batch_id` | text, null | the idea on it, the post produced for it, the batch that proposed it |
| `error` | JSON, null | `ErrorInfo` when production for the slot failed |

Unique (`tenant`, `brand_id`, `cadence_rule_id`, `starts_at`): a rule makes one slot per instant. Index
(`tenant`, `brand_id`, `starts_at`). Lifecycle: `open` → `proposed` (batch) → `accepted` (curation) →
`produced` (a post is linked; the slot shows the post's status from then on); `skipped` from `open`,
`proposed` or `accepted`.

> **Assumed (A65):** slots are materialised from the active cadence rules when a date range is read or a batch
> is proposed, idempotently. Removing a cadence slot by hand marks it `removed` so it is never made again;
> removing a manual slot deletes it. A slot with a post cannot be removed (409).

### `idea` (prefix `idea_`)
| Field | Type | Notes |
|---|---|---|
| `brand_id` | text | → `brand` |
| `text` | text | 3-2,000 characters |
| `link` | text, null | |
| `source` | text(20) | `person`, `agent`, `activity`, `property`, `gap` |
| `source_ref` | text(40), null | the property item, activity or candidate it came from |
| `reason` | text | why the agent suggests it; `""` for a person's idea |
| `priority` | text(10) | `high`, `normal` (default), `low` |
| `pinned` | bool | pinned ideas are always proposed |
| `status` | text(20) | `new`, `shortlisted`, `used` (a post was made from it), `dismissed` (never proposed again) |
| `pillar` | text(120), null | |
| `format` | text(20), null | suggested `image`, `carousel` or `video` |
| `created_by` | text | actor `sub` (`system` for the agent's ideas) |

Index (`tenant`, `brand_id`, `status`). The posts made from an idea are the posts with that `idea_id`.

### `weekly_batch` (prefix `wb_`)
| Field | Type | Notes |
|---|---|---|
| `brand_id` | text | → `brand` |
| `week_start` | date | the Monday of the week, tenant zone |
| `status` | text(20) | `proposing`, `proposed`, `producing`, `produced`, `failed` |
| `job_id` | text, null | the `weekly_batch` job |
| `produce_job_id` | text, null | the `produce_post` job of the accepted items |
| `summary` | JSON, null | `BatchSummary` |
| `coverage` | JSON, null | `CoverageMatrix` the proposal was ranked with |
| `created_by` | text | actor `sub` (`system` for the weekly run) |

Unique (`tenant`, `brand_id`, `week_start`): one batch per brand and week; proposing again reuses it.

### `weekly_batch_item` (prefix `bi_`)
One per open slot of the batch's week: the proposal and its curation.
| Field | Type | Notes |
|---|---|---|
| `batch_id` | text | → `weekly_batch` |
| `slot_id` | text | → `calendar_slot` |
| `candidate`, `alternative` | JSON, null | `TopicCandidate`; null when none was found (the slot stays open) |
| `decision` | text(20) | `pending`, `accepted`, `skipped` |
| `choice` | text(20), null | `candidate`, `alternative`, `idea`, `custom` |
| `topic` | text, null | the topic that will be produced |
| `pillar` | text(120), null | |
| `format` | text(20) | the format to produce (default the slot's) |
| `idea_id` | text, null | a backlog idea picked for this slot |
| `direction` | JSON | `Direction` added by the content head |
| `state` | text(20) | `open`, `curating`, `producing`, `produced`, `failed`, `skipped` |
| `post_id` | text, null | |
| `error` | JSON, null | `ErrorInfo` when production failed |
| `note` | text, null | e.g. why there is no candidate |

Unique (`tenant`, `batch_id`, `slot_id`).

### `review_comment` (prefix `cm_`)
| Field | Type | Notes |
|---|---|---|
| `post_id` | text | → `post` |
| `parent_id` | text, null | the comment it answers (one level of threads) |
| `kind` | text(20) | `comment` or `change_request` (written by "request changes") |
| `anchor` | JSON | `CommentAnchor` (A64) |
| `body` | text | 1-2,000 characters |
| `author_sub`, `author_name` | text | |
| `revision` | int | the post revision it was written on |
| `resolved_at`, `resolved_by` | datetime / text, null | set when resolved |

Index (`tenant`, `post_id`, `created_at`).

> **Assumed (A64):** a comment is anchored to the whole post, to one channel's caption
> (`{"kind": "caption", "channel": "x"}`), or to one slide of one asset
> (`{"kind": "slide", "asset_id": "as_…", "slide_index": 2}`; 0 for an image, the scene number for a video).
> An anchor stays valid when the post changes; the comment shows the revision it was written on.

### `notification` (prefix `nt_`)
| Field | Type | Notes |
|---|---|---|
| `recipient_sub` | text | the person it is for |
| `kind` | text(30) | `submitted`, `changes_requested`, `approved`, `commented`, `batch_proposed` |
| `subject_type`, `subject_id` | text | `post` / `po_…` or `weekly_batch` / `wb_…` |
| `title` | text | one plain sentence |
| `body` | text | the comment, when there is one; else `""` |
| `actor_sub`, `actor_name` | text | who caused it |
| `read_at` | datetime, null | |
| `created_at` | datetime | |

Index (`tenant`, `recipient_sub`, `read_at`). No `updated_at`.

### `property` (prefix `pp_`)
| Field | Type | Notes |
|---|---|---|
| `brand_id` | text | → `brand` |
| `kind` | text(20) | `website`, `blog`, `linkedin`, `x`, `instagram` |
| `name` | text(200) | display name; defaults to the host or handle |
| `url` | text(2000) | the site, blog or account page address |
| `feed_url` | text, null | RSS or Atom address (blog) |
| `status` | text(20) | `pending`, `reading`, `ready`, `failed` |
| `error` | text, null | why the last read failed |
| `last_read_at`, `last_good_read_at` | datetime, null | last attempt; last success |

Unique (`tenant`, `brand_id`, `url`). Social kinds are never read (A47): their items come from pasted or imported
history only.

### `property_item` (prefix `pi_`)
| Field | Type | Notes |
|---|---|---|
| `property_id` | text | → `property` |
| `brand_id` | text | → `brand` (copied for brand-wide queries) |
| `url` | text, null | |
| `title` | text(300) | |
| `published_at` | datetime, null | |
| `origin` | text(20) | `sitemap`, `feed`, `link`, `paste`, `csv`, `publication` (Phase 4) |
| `text` | text | the readable text, at most 200,000 characters |
| `content_hash` | text(64) | sha256 of URL and text: a re-read or re-import of the same content changes nothing |
| `topics` | JSON | list of short topic strings |
| `pillar` | text(120), null | |
| `format` | text(20), null | social history: what the post was |

Indexes (`tenant`, `property_id`, `published_at`), (`tenant`, `brand_id`), (`tenant`, `property_id`,
`content_hash`). The posts made from an item are the posts with that `property_item_id`.

### `property_item_chunk` (prefix `pic_`)
The search index of property items ("already said"; A69): chunked and termed like `knowledge_chunk`.
| Field | Type | Notes |
|---|---|---|
| `item_id` | text | → `property_item` |
| `brand_id` | text | → `brand` |
| `ordinal` | int | order within the item |
| `text`, `terms` | text | as `knowledge_chunk` |

Indexes (`tenant`, `brand_id`), (`tenant`, `item_id`, `ordinal`).

### `repurpose_candidate` (prefix `rc_`)
| Field | Type | Notes |
|---|---|---|
| `item_id` | text | → `property_item` |
| `job_id` | text, null | the `repurpose_item` job that wrote it |
| `point` | text | the post's point in one sentence |
| `passage` | text | quoted verbatim from the item (checked by code) |
| `format` | text(20) | suggested: `carousel` for a sequence, `image` for a figure, `video` only on request |
| `slide_points` | JSON | for a carousel: the sequence, in order |
| `status` | text(20) | `new`, `picked`, `dismissed` |
| `idea_id`, `post_id` | text, null | what it was picked into |

Index (`tenant`, `item_id`, `status`).

### `brand_memory` (prefix `bm_`)
| Field | Type | Notes |
|---|---|---|
| `brand_id` | text | → `brand` |
| `kind` | text(20) | `preference` (from approvals and edits); `what_works` (Phase 4, from performance) |
| `text` | text | one short statement, 3-500 characters |
| `evidence` | JSON | `MemoryEvidence`: `{"summary": "7 of 9 posts", "count": 7, "total": 9, "post_ids": [...]}` |
| `enabled` | bool | only enabled notes reach prompts (A55) |
| `origin` | text(20) | `learned`, or `edited` once a person changed the text |
| `job_id` | text, null | the `learn_notes` job that wrote it |
| `edited_by` | text, null | |

Index (`tenant`, `brand_id`, `enabled`).

## Relationships

```
tenant 1─* brand 1─* brand_version
              ├─* brand_source 1─* knowledge_chunk
              ├─* brand_proposal
              ├─* brand_font, brand_logo ─▶ asset_file
              └─* post 1─* post_caption
                       ├─* asset 1─* asset_rendition ─▶ asset_file
                       │         └─* asset_export    ─▶ asset_file
                       ├─* post_revision
                       └─▶ brand_version
tenant 1─* job 1─* llm_call          tenant 1─* audit_event          tenant 1─* reference

Phase 2:
brand 1─* calendar_theme, cadence_rule 1─* calendar_slot ─▶ post, idea
      1─* idea ◀── post.idea_id
      1─* weekly_batch 1─* weekly_batch_item ─▶ calendar_slot
      1─* property 1─* property_item 1─* property_item_chunk
                                    1─* repurpose_candidate ─▶ idea, post
      1─* brand_memory
post 1─* review_comment              tenant 1─* notification (per recipient)
post ─▶ calendar_slot, idea, property_item (slot_id, idea_id, property_item_id)
```

## Premade posts from Figma (migration `0009`; A232, A234, A236)

- `tool_connection` (prefix `tc_`): a tool's token pasted by the tenant: `tool` (`figma`; one row per tenant and
  tool), `token_enc` (encrypted with the deployment's secret key), `token_hint` (last 4 characters), `account`,
  `created_by`. Never returned by the API.
- `figma_file` (prefix `ff_`): a brand's Figma file as last read: `file_key` (unique per brand), `name`, `url`,
  `version`, `page_id`, `pages` and `frames` (JSON: id, name, section, size, preview file), `read_at`.
- `publication.missing_since`: when the page's live list first lacked this published post.
- `post.upload` gains `figma` for a post added from Figma: file key, name and link, node ids, names and widths.

## Later phases (added by their own migrations; specified in the capability files)

Phase 2 is specified in full above.

| Phase | Tables |
|---|---|
| 3 | `web_session` (cookie hash, tenant, sub, role, expires_at), `login_state`, `delegation` (tenant, sub, encrypted token, expires_at), `connection_cache` (tenant, target, state, checked_at) |
| 4 | `channel_account` (brand, channel, handle, page address, display name, mode `manual/publisher`; unique per brand and channel; it holds no credential and no token), `publication` (post, channel, account, scheduled_at, status `scheduled/ready_to_post/publishing/published/failed/cancelled`, live URL, external id, published_at, marked_by `person sub` or `publisher`, idempotency key, error, attempts), `metric_snapshot` (publication, captured_at, impressions, reactions, comments, shares, clicks, follows, each nullable, origin `manual/csv/source`, entered_by) |

The ready-to-post pack has no table: it is assembled on request from `post_caption`, `asset`, `asset_rendition`
and `asset_export` (A58). No table in any phase stores a network credential, token or API identifier of a
network account (A52, A60).
