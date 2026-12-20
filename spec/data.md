# Data: content0

Entities, fields, relationships and lifecycle. ORM models live in `src/content0/db/models.py`; the Phase 1
tables are created by migration `0001`. JSON columns hold the contract models named in the "Shape" column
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
| `settings` | JSON | `{"timezone": null}`; used from Phase 2 |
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
| `status` | text | `draft`, `in_review`, `approved` (Phase 2 adds `changes_requested` and `archived`; Phase 4 adds `scheduled` and `published`) |
| `job_id` | text, null | the latest job working on it |
| `revision` | int | current revision number |
| `override_reason` | text, null | why it was approved with a failed check |
| `created_by`, `approved_by` | text | actor `sub` |
| `approved_at` | datetime, null | |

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
```

## Later phases (added by their own migrations; specified in the capability files)

| Phase | Tables |
|---|---|
| 2 | `calendar_theme` (name, pillar, date range, notes), `cadence_rule` (brand, channel, weekday, time, format, pillar), `calendar_slot` (brand, date-time, channel, format, theme, status `open/proposed/accepted/produced/skipped`, post_id, idea_id), `idea` (brand, text, source `person/agent/activity/property/gap`, priority, pinned, status `new/shortlisted/used/dismissed`), `review_comment` (post, author, body, anchor, resolved), `notification` (recipient sub, kind, subject, read_at), `property` (brand, kind `website/blog/linkedin/x/instagram`, url, status), `property_item` (property, url, title, published_at, text, topics, repurposed post ids), `brand_memory` (brand, kind `preference/what_works`, text, evidence, enabled) |
| 3 | `web_session` (cookie hash, tenant, sub, role, expires_at), `login_state`, `delegation` (tenant, sub, encrypted token, expires_at), `connection_cache` (tenant, target, state, checked_at) |
| 4 | `channel_account` (brand, channel, handle, page address, display name, mode `manual/publisher`; unique per brand and channel; it holds no credential and no token), `publication` (post, channel, account, scheduled_at, status `scheduled/ready_to_post/publishing/published/failed/cancelled`, live URL, external id, published_at, marked_by `person sub` or `publisher`, idempotency key, error, attempts), `metric_snapshot` (publication, captured_at, impressions, reactions, comments, shares, clicks, follows, each nullable, origin `manual/csv/source`, entered_by) |

The ready-to-post pack has no table: it is assembled on request from `post_caption`, `asset`, `asset_rendition`
and `asset_export` (A58). No table in any phase stores a network credential, token or API identifier of a
network account (A52, A60).
