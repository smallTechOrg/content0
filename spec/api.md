# HTTP API: content0

The contract between the server and the web app. Request and response bodies are the models in
`src/content0/contracts/api.py`; `frontend/src/api/types.ts` mirrors them. Types below are written in TypeScript
notation. Phase 1 and Phase 2 routes are specified in full (Phase 2 shapes live in `contracts/calendar.py`,
`planning.py`, `review.py`, `properties.py` and `memory.py`); later phases are listed at the end and detailed
when their contracts slice lands.

## Conventions

- Base path `/api`. JSON in, JSON out (`multipart/form-data` for uploads). `GET /health` is outside `/api`.
- **Envelope.** Success: HTTP 2xx with `{"data": T}`. Failure: HTTP 4xx or 5xx with
  `{"error": {"code": string, "message": string, "hint"?: string, "details"?: unknown}}`. `message` is a plain
  sentence fit to show to a person. `/health`, `/api/files/*` and `/api/posts/{id}/pack.zip` are the exceptions
  (raw bodies on success; `pack.zip` still answers errors in the envelope).

  > **Assumed (A40):** one envelope for every API answer, so the web app has one success path and one error path.

- **Tenant.** Never in a URL, header or body. It comes from the resolved `TenantContext`
  (`architecture.md` › Tenancy). An id that belongs to another tenant answers 404 `not_found`.
- **Roles.** Each route names its minimum role. Lower role: 403 `forbidden`.
- **Lists.** `limit` (default 20, maximum 50) and `offset`; answer `{"items": T[], "total": number}`.
- **Ids** are opaque strings. **Timestamps** are ISO 8601 UTC ending in `Z`.
- **Unknown fields** in a request body are rejected: 422 `validation_error` with the field path in `message`.
- **Jobs.** A route that starts background work answers 202 with a `job_id`; the client polls
  `GET /api/jobs/{id}` once a second until `status` is `succeeded`, `failed` or `cancelled`.

Common error codes: `validation_error` (422), `not_found` (404), `forbidden` (403), `conflict` (409),
`brand_not_ready` (409), `llm_not_configured` (409), `unsupported_file` (415), `file_too_large` (413),
`source_blocked` (422), `needs_connection` (409), `video_unavailable` (409), `pack_not_available` (409),
`not_built` (501: a route whose contract is fixed but whose slice has not landed yet; Phase 2 only),
`internal_error` (500).

## Shared types

```ts
type Role = "viewer" | "editor" | "admin";
type Channel = "linkedin" | "x" | "instagram";
type Format = "image" | "carousel" | "video";
type PostStatus = "draft" | "in_review" | "changes_requested" | "approved" | "archived";   // Phase 2 adds the 2nd and 5th

type FileRef = { id: string; url: string; mime: string; bytes: number; width?: number; height?: number };
//   url = "/api/files/<id>"; add "?download=1" for an attachment

type ConnState = { state: "connected" | "not_connected" | "unavailable"; reason: string; action_url?: string };

type Step = { key: string; label: string; hint: string;
              status: "pending" | "running" | "done" | "skipped" | "error"; detail: string; seconds?: number };
type JobView = {
  id: string; kind: string; status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  steps: Step[]; error?: { code: string; message: string; hint?: string }; result?: Record<string, unknown>;
  usage: { llm_calls: number; prompt_tokens: number; completion_tokens: number };
  subject?: { type: "brand" | "post" | "weekly_batch" | "property" | "property_item"; id: string };
  created_at: string; started_at?: string; finished_at?: string;
};

type DesignIssue = { path: string; code: string; severity: "error" | "warning"; message: string };
type ProvenanceEntry = { status: "source" | "inferred" | "default" | "manual"; source_id?: string;
                         quote?: string; note?: string; updated_at: string };
type ProvenanceMap = Record<string, ProvenanceEntry>;          // key = JSON pointer

type RuleResult = { rule: string; label: string; status: "pass" | "fail" | "warn" | "skipped";
                    severity: "fail" | "warn"; message: string; details?: Record<string, unknown> };
type PreflightReport = { passed: boolean; results: RuleResult[]; checked_at: string };
```

`BrandProfile`: `data.md`. `DesignSystem`, `ImageSpec`, `CarouselSpec`, `VideoSpec`: `agent.md`.

## Service

### `GET /health` (public)
200 `{"status": "ok", "version": "dev"}`; 503 `{"status": "error", "version": "…"}` when the database is down.
No envelope.

### `GET /api/session` (viewer)
```ts
type Session = {
  tenant: string;
  user: { sub: string; email: string; name: string };
  role: Role;
  mode: "dev" | "zer0";
  llm_configured: boolean;
  capabilities: { video: { available: boolean; reason?: string } };
  connections: { google: ConnState; figma: ConnState };
  channels: { key: Channel; label: string; caption_limit: number }[];
};
```
In Phase 1 every connection is `not_connected` with reason "Connections come through Zer0 (phase 3)".
There is no connection per network: content0 integrates with no network API (A52). Phase 4 adds
`publisher: ConnState` and `performance_source: ConnState` (the states of the two interfaces of
`architecture.md` › Publishing and performance).
Zer0 mode without a session: 401 `{"error": {"code": "unauthenticated", "message": "...", "details": {"login_url": "/auth/zer0/start"}}}`.

### `GET /api/jobs/{job_id}` (viewer) → `JobView`
### `POST /api/jobs/{job_id}/cancel` (editor) → `JobView`
A queued job is cancelled at once; a running job stops at the next step boundary.

### `GET /api/files/{file_id}` (viewer)
Raw bytes with the stored `Content-Type`, `ETag` (sha256), `Cache-Control: private, max-age=31536000, immutable`,
HTTP Range support (video). `?download=1` adds `Content-Disposition: attachment`. SVG is served with
`Content-Security-Policy: sandbox`. Files of kind `source_upload` and `llm_failure` need `admin`.

### `GET /api/usage` (admin)
`{ "llm_calls": number, "prompt_tokens": number, "completion_tokens": number, "jobs": number, "since": string }`
(totals for the tenant; optional `from`, `to`).

## Brands

```ts
type Readiness = {
  ready: boolean;                      // a post can be produced
  has_version: boolean;
  fonts_missing: string[];             // families named by the design system with no file
  logos: { light: boolean; dark: boolean };
  logos_missing: ("light" | "dark")[]; // grounds some mode needs and has no logo for
  issues: DesignIssue[];
};
type BrandSummary = { id: string; name: string; status: "draft" | "active"; version: number | null;
                      post_count: number; source_count: number; updated_at: string; readiness: Readiness };
type BrandFont = { id: string; family: string; style: "normal" | "italic"; weight_min: number; weight_max: number;
                   source: "bundled" | "upload"; file?: FileRef };
type BrandLogo = { ground: "light" | "dark"; format: "svg" | "png"; width: number; height: number; file: FileRef };
type BrandDetail = BrandSummary & {
  version_id: string | null;
  profile: BrandProfile | null; design_system: DesignSystem | null; provenance: ProvenanceMap;
  fonts: BrandFont[]; logos: BrandLogo[];
  pending_proposal_id: string | null;
};
type BrandVersionSummary = { id: string; number: number; note: string; created_by: string; created_at: string;
                             current: boolean };
```

| Route | Role | Request | Response |
|---|---|---|---|
| `GET /api/brands` | viewer | | `{items: BrandSummary[], total}` |
| `POST /api/brands` | editor | `{name: string}` (1-80 characters) | 201 `BrandDetail`; 409 `conflict` on a duplicate name |
| `GET /api/brands/{id}` | viewer | | `BrandDetail` |
| `PATCH /api/brands/{id}` | admin | `{name: string}` | `BrandDetail` |
| `DELETE /api/brands/{id}` | admin | | 200 `{archived: true}` |
| `GET /api/brands/{id}/versions` | viewer | | `{items: BrandVersionSummary[], total}` |
| `GET /api/brands/{id}/versions/{vid}` | viewer | | `{profile, design_system, provenance, number, note}` |
| `POST /api/brands/{id}/versions` | admin | `SaveVersionRequest` | 201 `BrandDetail`; 422 `validation_error` with `details.issues: DesignIssue[]` when any issue has severity `error` |
| `POST /api/brands/{id}/versions/{vid}/restore` | admin | | 201 `BrandDetail` (a new version with the old content) |

```ts
type SaveVersionRequest = {
  profile: BrandProfile; design_system: DesignSystem;
  provenance?: ProvenanceMap;          // as shown; the server marks every changed group "manual"
  proposal_id?: string;                // marks that proposal applied
  note?: string;
};
```
Saving attaches every bundled font family the design system names and the brand does not have yet.

### `POST /api/design-system/validate` (editor)
Request `{brand_id: string, design_system: DesignSystem}` → `{issues: DesignIssue[], readiness: Readiness}`.
Used by the editor while a person types; never saves.

### `POST /api/brands/{id}/preview` (editor)
Renders one sample image from an unsaved design system so a person can see what they are about to save.
Request `{design_system?: DesignSystem, visual_type: string, mode: string, size_key: string}` (the saved design
system when omitted). Response `{image: FileRef, preflight: PreflightReport}` (file kind `preview`). Sample copy
is neutral placeholder text built from the brand profile's name and series; it contains no claims.
409 `brand_not_ready` when a font is missing. A mode with no logo for its ground renders with the brand name as a
wordmark (A132).

### `GET /api/design-system/starter` (viewer)
`{design_system: DesignSystem}`: the neutral starter design system (A131), the same for every tenant. It
validates with no error; "Set up by hand" and "Start with defaults" begin from it.

### `GET /api/brands/{id}/knowledge/search?q=…&k=6` (viewer)
`{items: {source_id: string; title: string; text: string; score: number}[], total}`.

## Sources

```ts
type SourceKind = "paste" | "upload" | "url" | "website" | "google_doc" | "figma";
type Source = {
  id: string; kind: SourceKind; title: string; locator?: string;
  status: "pending" | "ready" | "failed" | "needs_connection";
  error?: string; chars: number; preview: string;          // first 300 characters
  connection?: { target: "google" | "figma"; state: ConnState; alternatives: string };
  fetched_at?: string; created_at: string;
};
type SourceCreate =
  | { kind: "paste"; title: string; text: string }
  | { kind: "url" | "website"; url: string; title?: string }
  | { kind: "google_doc"; url: string; title?: string }
  | { kind: "figma"; url: string; title?: string };
```

| Route | Role | Request | Response |
|---|---|---|---|
| `GET /api/brands/{id}/sources` | viewer | | `{items: Source[], total}` |
| `POST /api/brands/{id}/sources` | editor | `SourceCreate` | 201 `Source` |
| `POST /api/brands/{id}/sources/upload` | editor | multipart: `file` (PDF, TXT, MD; ≤ `CONTENT0_MAX_UPLOAD_MB`), optional `title` | 201 `Source`; 415 `unsupported_file`; 413 `file_too_large` |
| `POST /api/brands/{id}/sources/{sid}/refresh` | editor | | `Source` (status `pending`; ingested by the next extraction or at once for paste and upload) |
| `DELETE /api/brands/{id}/sources/{sid}` | editor | | 200 `{deleted: true}` |

Paste and upload sources are parsed in the request and come back `ready` or `failed`. `url` and `website`
sources come back `pending` and are fetched by the extraction job. `google_doc` and `figma` sources come back
`needs_connection` when the connection state is not `connected`; `connection.alternatives` says what to do
instead ("Download the document as PDF and upload it, or paste its text."). That is a 201, not an error.

## Extraction and proposals

```ts
type Proposal = {
  id: string; brand_id: string; status: "ready" | "applied" | "discarded";
  profile: BrandProfile; design_system: DesignSystem; provenance: ProvenanceMap;
  issues: DesignIssue[];
  font_resolution: { family: string; status: "bundled" | "uploaded" | "missing" }[];
  unmapped: string[];
  changes: { path: string; before: unknown; after: unknown; kept_manual: boolean }[];
  skipped_sources: { source_id: string; reason: string }[];
  base_version_id?: string; created_at: string;
};
```

| Route | Role | Request | Response |
|---|---|---|---|
| `POST /api/brands/{id}/extract` | editor | `{source_ids?: string[]}` (all usable sources when omitted) | 202 `{job_id}`; 409 `conflict` when the brand has no usable source; 409 `llm_not_configured` |
| `GET /api/brands/{id}/proposals/latest` | viewer | | `Proposal`; 404 when none |
| `GET /api/brands/{id}/proposals/{pid}` | viewer | | `Proposal` |
| `POST /api/brands/{id}/proposals/{pid}/discard` | editor | | `Proposal` |

The job's `result` is `{"proposal_id": "bp_…"}`. Job steps: `gather`, `profile`, `tokens`, `rules`, `validate`.

## Fonts and logos

| Route | Role | Request | Response |
|---|---|---|---|
| `GET /api/fonts/bundled` | viewer | | `{items: {key: string; family: string; styles: ("normal"|"italic")[]; weight_min: number; weight_max: number; licence: string}[], total}` |
| `GET /api/brands/{id}/fonts` | viewer | | `{items: BrandFont[], total}` |
| `POST /api/brands/{id}/fonts/bundled` | admin | `{key: string}` | 201 `{items: BrandFont[]}` (every style of the family) |
| `POST /api/brands/{id}/fonts/upload` | admin | multipart: `file` (TTF, OTF, WOFF2) | 201 `BrandFont` (family, style and weights read from the file); 415 when it does not parse |
| `DELETE /api/brands/{id}/fonts/{fid}` | admin | | 200 `{deleted: true}` |
| `PUT /api/brands/{id}/logos/{ground}` | admin | multipart: `file` (SVG or PNG); `ground` = `light` or `dark` | 200 `BrandLogo` (replaces) |
| `DELETE /api/brands/{id}/logos/{ground}` | admin | | 200 `{deleted: true}` |

## References

| Route | Role | Request | Response |
|---|---|---|---|
| `POST /api/references` | editor | `{brand_id, kind: "text", title, text}` or `{brand_id, kind: "url", url}` | 201 `Reference` |
| `POST /api/references/upload` | editor | multipart: `brand_id`, `file` (PDF, TXT, MD, PNG, JPG) | 201 `Reference` |

`type Reference = { id: string; kind: "text" | "url" | "file"; title: string; locator?: string; file?: FileRef;
chars: number; readable: boolean }` (`readable` is false for images: stored and shown, not read by the agent).

## Posts

```ts
type Direction = {
  angle?: string; notes?: string; visual_type?: string; mode?: string;
  sizes?: Partial<Record<Channel, string>>;      // size key per channel
  slide_count?: number; duration_s?: number;
  series_label?: string; source?: string; basis?: string;
  reference_ids?: string[];
};
type PostCreate = {
  brand_id: string; topic: string;               // 3-2000 characters
  channels: Channel[];                           // 1-3, no duplicates
  format: "auto" | Format;
  direction?: Direction;
};
type Caption = { channel: Channel; text: string; chars: number; limit: number;
                 score: number | null; draft_score: number | null; review_notes: string; flags: string[] };
type Slide = { index: number; image: FileRef; preflight: PreflightReport };
type Rendition = {
  size_key: string; label: string; width: number; height: number; channels: Channel[];
  slides: Slide[];                               // 1 for an image; n slides; n scene frames for a video
  video?: { mp4: FileRef; gif: FileRef; poster: FileRef; duration_ms: number; fps: number;
            motion_source: "llm" | "preset"; notes: string[] };
  pdf?: FileRef;                                 // carousel
  preflight: { passed: boolean; failed: number; warned: number };
};
type Asset = {
  id: string; kind: Format; option_index: number; selected: boolean; mode: string;
  spec: ImageSpec | CarouselSpec | VideoSpec; design_note: string;
  status: "ready" | "flagged" | "failed"; error?: { code: string; message: string; hint?: string };
  version: number; renditions: Rendition[];
};
type Plan = { key_message: string; angle: string; audience_insight: string; format_reason: string;
              assumptions: string[]; gaps: string[];
              facts: { ref: string; title: string; text: string }[];
              attribution: { source: string | null; basis: string | null };
              direction_conflicts: string[]; source_warnings: string[];
              already_said?: { item_id: string; title: string; url?: string }[] };   // Phase 2 (A69)
type PostOrigin = { slot_id?: string; idea_id?: string; property_item_id?: string };     // Phase 2
type PostSummary = {
  id: string; brand_id: string; brand_name: string; title: string; topic: string;
  format: Format; channels: Channel[]; status: PostStatus;
  thumbnail?: FileRef; preflight: { passed: boolean; failed: number; warned: number } | null;
  flags_count: number; working: boolean;         // a job is running on it
  origin?: PostOrigin;                           // Phase 2; left out for a post made from the create form
  created_at: string; updated_at: string;
};
type PostDetail = PostSummary & {
  direction: Direction; plan: Plan | null; captions: Caption[]; assets: Asset[];
  job: { id: string; kind: string; status: JobView["status"] } | null;
  brand_version: number; revision: number;
  allowed_transitions: PostStatus[];
  approval: { by: string; at: string; override_reason?: string } | null;
};
type Revision = { number: number; kind: string; summary: string; created_by: string; created_at: string };
```

| Route | Role | Request | Response |
|---|---|---|---|
| `POST /api/posts` | editor | `PostCreate` | 202 `{post_id, job_id}`; 409 `brand_not_ready` (`details` is the `Readiness` object itself: its fields sit directly in `details`, not under a `readiness` key); 409 `llm_not_configured`; 409 `video_unavailable`; 422 when `direction` names a visual type, mode or size the brand does not have |
| `GET /api/posts` | viewer | query: `brand_id?`, `status?`, `channel?`, `format?`, `q?` (searches title, topic and captions), `limit`, `offset` | `{items: PostSummary[], total}` newest first; `archived` posts only when `status=archived` (A70) |
| `GET /api/posts/{id}` | viewer | | `PostDetail` |
| `PATCH /api/posts/{id}` | editor | `{title?: string}` | `PostDetail` |
| `DELETE /api/posts/{id}` | editor (own drafts) / admin | | 200 `{deleted: true}` |
| `PUT /api/posts/{id}/captions/{channel}` | editor | `{text: string}` | `PostDetail` (new revision `edit`; flags recomputed from platform limits) |
| `POST /api/posts/{id}/assets/{asset_id}/check` | editor | `AssetSpecUpdate` | `{violations: {rule: string; message: string}[]}`: the brand rules the edited spec would break (no save, no render) |
| `PUT /api/posts/{id}/assets/{asset_id}/spec` | editor | `AssetSpecUpdate` | 202 `{job_id}` (job `render_post`; new revision `rerender`); 422 with `details.issues` when the spec is structurally invalid (schema, unknown visual type, mode or size, counts outside the schema). Brand-rule violations do not block: the render is checked and flagged |
| `POST /api/posts/{id}/assets/{asset_id}/select` | editor | | `PostDetail` |
| `POST /api/posts/{id}/refine` | editor | `RefineBody` | 202 `{job_id}` (job `refine_post`) |
| `POST /api/posts/{id}/regenerate` | editor | `{direction: Direction, format?: "auto" \| Format, channels?: Channel[]}` | 202 `{job_id}` (job `produce_post` for this post with the new direction; new revision `generated`) |
| `POST /api/posts/{id}/status` | see below | `StatusChange` | `PostDetail`; 409 `conflict` when the transition is not allowed |
| `GET /api/posts/{id}/revisions` | viewer | | `{items: Revision[], total}` newest first |
| `GET /api/posts/{id}/revisions/{n}` | viewer | | `{number, kind, summary, captions: {channel, text}[], assets: {id, mode, spec}[]}` |
| `POST /api/posts/{id}/revisions/{n}/restore` | editor | | 202 `{job_id}` (captions restored at once; assets re-rendered) |

```ts
type AssetSpecUpdate = {
  spec?: ImageSpec | CarouselSpec | VideoSpec;   // edited on-image text and data
  mode?: string;                                 // creative-direction override
  sizes?: Partial<Record<Channel, string>>;
};
type RefineBody = {
  target: "captions" | "caption" | "asset";
  channel?: Channel;                             // required for "caption"
  asset_id?: string;                             // required for "asset"
  instruction: string;                           // 2-1000 characters, or a quick key
  quick?: "shorter" | "punchier" | "proof" | "cta" | "less_salesy" | "story";
};
type StatusChange = { status: PostStatus; override_reason?: string };
```

Status rules (`posts/status.py`):

| From → to | Minimum role | Condition |
|---|---|---|
| `draft` → `in_review` | editor | no job running; a selected asset exists with status `ready` or `flagged` |
| `in_review` → `draft` | editor | |
| `in_review` → `approved` | admin | every slide of the selected asset passes preflight, or `override_reason` (10-500 characters) is given; the reason is stored and shown on the post (A14) |
| `approved` → `draft` | editor | also happens automatically on any content change (A13) |
| `in_review` → `changes_requested` | admin | Phase 2: only through `POST /api/review/posts/{id}/request-changes` (a comment is required); this route answers 409 |
| `changes_requested` → `in_review` | editor | Phase 2: as `draft` → `in_review` |
| `changes_requested` → `draft` | editor | Phase 2 |
| any but `archived` → `archived` | admin | Phase 2 (A70); no job running |
| `archived` → `draft` | admin | Phase 2 |

The Phase 2 rows are implemented by slice P2-C, which owns `posts/status.py` from Phase 2 on. Until it lands a
post can only be moved along the Phase 1 rows.

While a job is running on a post, write routes for that post answer 409 `conflict`
("The agent is still working on this post.").

## Ready-to-post pack (Phase 1; routes in `api/routes/posts.py`, slice P1-F)

Everything a person needs to post an approved post by hand, per chosen channel. Built on request from the stored
captions and the selected asset; nothing is generated, rendered or stored (A58).

```ts
type PackFile = {
  name: string;                 // file name inside the pack: "image.png", "slide-01.png", "carousel.pdf", "video.mp4", "video.gif"
  role: "image" | "slide" | "document" | "video" | "gif";
  index: number;                // posting order within the channel, from 1
  file: FileRef;                // download with file.url + "?download=1"
};
type ChannelPack = {
  channel: Channel; label: string;          // "LinkedIn company page", "X", "Instagram"
  caption: string;              // exactly the approved caption, hashtags included
  hashtags: string[];           // read from the caption by code: in order, each once, with the leading "#"
  chars: number; limit: number; // caption length and the channel's limit
  size_key: string; width: number; height: number;   // the rendition this channel uses
  files: PackFile[];
  notes: string[];              // plain sentences, e.g. "X takes up to 4 images per post; this carousel has 7 slides."
  zip_url: string;              // "/api/posts/<id>/pack.zip?channel=<channel>"
};
type PostPack = {
  post_id: string; title: string; format: Format; status: PostStatus; revision: number;
  approved_at: string; approved_by: string;
  channels: ChannelPack[];      // one per chosen channel, in the post's channel order
  zip_url: string;              // "/api/posts/<id>/pack.zip"
};
```

| Route | Role | Request | Response |
|---|---|---|---|
| `GET /api/posts/{id}/pack` | viewer | | 200 `{"data": PostPack}`; 409 `pack_not_available` when the post is not approved ("Approve this post to get its ready-to-post pack."), when a job is running on it, or when its selected asset has status `failed`; 404 `not_found` |
| `GET /api/posts/{id}/pack.zip` | viewer | query `channel?: Channel` (one of the post's channels; omitted = all) | 200 raw `application/zip` with `Content-Disposition: attachment; filename="<post id>-pack.zip"` (`"<post id>-<channel>-pack.zip"` with `channel`) and `Cache-Control: no-store`; 409 `pack_not_available` as above; 422 `validation_error` when `channel` is not one of the post's channels; 404 `not_found` |

Files per channel, from the selected asset's rendition for that channel (A06), in this order:

| Format | `files` |
|---|---|
| image | `image.png` (role `image`) |
| carousel | `slide-01.png` … `slide-NN.png` (role `slide`, slide order); for `linkedin` also `carousel.pdf` (role `document`, last) |
| video | `video.mp4` (role `video`), `video.gif` (role `gif`) |

`notes` are written by code from `channels.py`: a caption over the channel's limit; more than four slides for
`x`; "Post the PDF as a document." for a `linkedin` carousel; more than 30 hashtags for `instagram`; the
one-pixel padding of a video (A09); "Approved with a failed check: <reason>" when the approval carries an
override reason.

Zip layout (UTF-8 text files, `\n` line ends; with `channel` only that folder):

```
<channel>/caption.txt          # the caption exactly as approved
<channel>/hashtags.txt         # the hashtags on one line, separated by spaces; absent when there are none
<channel>/notes.txt            # one note per line; absent when there are none
<channel>/<PackFile.name>      # every file of that channel's pack
```

Phase 4 extends `PostStatus` with `scheduled` and `published`; the pack stays available in those statuses.
`ChannelPack.caption` is the approved caption fitted to the channel (A191) and `approved_caption?: string` carries
the approved one when they differ. "Mark as published" lives on the publication routes (A59).

## Phase 2: calendar, backlog, weekly batch, review, notifications, properties, learned notes

Every route below is mounted by the contracts slice P2-0 with its final method, path, role dependency and
response model; until its slice lands it answers 501 `not_built` ("<Part> is not built yet.", hint "It arrives
with a later part of phase 2."). The role is checked first (403), then the request (422), then the body runs.
Lists follow the conventions (`limit`, `offset`, `{items, total}`) unless said otherwise. Dates (`YYYY-MM-DD`)
and times of day (`HH:MM`) are in the tenant's time zone (A63); instants are UTC ending in `Z`. A `brand_id`,
or any other id, of another tenant answers 404 `not_found`, as does an archived brand for write routes.

### Calendar (`api/routes/calendar.py`, slice P2-A)

```ts
type Weekday = 0 | 1 | 2 | 3 | 4 | 5 | 6;                       // Monday = 0
type WeeklyRun = { enabled: boolean; weekday: Weekday; time: string };   // default true, 4, "09:00" (A49)
type CalendarSettings = { timezone: string | null; effective_timezone: string; weekly_run: WeeklyRun };
type CalendarSettingsUpdate = { timezone?: string; weekly_run?: WeeklyRun };   // fields left out stay
type Theme = { id: string; brand_id: string; name: string; pillar: string | null; starts_on: string;
               ends_on: string; notes: string; created_at: string };
type ThemeCreate = { brand_id: string; name: string; pillar?: string; starts_on: string; ends_on: string; notes?: string };
type ThemeUpdate = Partial<Omit<ThemeCreate, "brand_id">>;
type CadenceRule = { id: string; brand_id: string; channel: Channel; weekday: Weekday; time: string;
                     format: "auto" | Format; pillar: string | null; active: boolean };
type CadenceRuleCreate = { brand_id: string; channel: Channel; weekday: Weekday; time: string;
                           format: "auto" | Format /* default "auto" */; pillar?: string };
type CadenceRuleUpdate = { channel?: Channel; weekday?: Weekday; time?: string; format?: "auto" | Format;
                           pillar?: string; active?: boolean };
type SlotStatus = "open" | "proposed" | "accepted" | "produced" | "skipped";
type CalendarSlot = {
  id: string; brand_id: string; starts_at: string; local_date: string; local_time: string;
  channel: Channel; format: "auto" | Format; pillar: string | null; origin: "cadence" | "manual";
  status: SlotStatus; theme_id: string | null; topic: string | null; direction: Direction;
  idea_id: string | null; post_id: string | null;
  post_status: PostStatus | null;                // the post's status from production on
  batch_id: string | null; error?: ErrorInfo;    // why production failed for this slot
};
type SlotList = { items: CalendarSlot[]; total: number; timezone: string };
type SlotCreate = { brand_id: string; date: string; time: string; channel: Channel; format: "auto" | Format;
                    pillar?: string; topic?: string; idea_id?: string };
type SlotUpdate = { format?: "auto" | Format; pillar?: string; topic?: string; idea_id?: string;
                    post_id?: string; direction?: Direction };
```

| Route | Role | Request | Response |
|---|---|---|---|
| `GET /api/calendar/settings` | viewer | | `CalendarSettings` |
| `PUT /api/calendar/settings` | admin | `CalendarSettingsUpdate` | `CalendarSettings`; 422 `validation_error` for a zone that is not a known IANA name or a `time` that is not `HH:MM` |
| `GET /api/calendar/themes` | viewer | query `brand_id`, `from?`, `to?` (themes overlapping the range) | `{items: Theme[], total}` by `starts_on` |
| `POST /api/calendar/themes` | admin | `ThemeCreate` (name 1-120, notes ≤ 2,000; `ends_on` ≥ `starts_on`) | 201 `Theme` |
| `PATCH /api/calendar/themes/{theme_id}` | admin | `ThemeUpdate` | `Theme`; 422 when the result ends before it starts |
| `DELETE /api/calendar/themes/{theme_id}` | admin | | `{deleted: true}`; slots keep no reference |
| `GET /api/calendar/cadence` | viewer | query `brand_id` | `{items: CadenceRule[], total}` by weekday, time |
| `POST /api/calendar/cadence` | admin | `CadenceRuleCreate` | 201 `CadenceRule` |
| `PATCH /api/calendar/cadence/{rule_id}` | admin | `CadenceRuleUpdate` | `CadenceRule`; open future slots of the rule are re-made, slots with a topic or a post stay |
| `DELETE /api/calendar/cadence/{rule_id}` | admin | | `{deleted: true}`; its open future slots are removed |
| `GET /api/calendar/slots` | viewer | query `brand_id`, `from`, `to` (dates, both included, at most 62 days) | `SlotList` earliest first; reading materialises the cadence slots of the range (A65); 422 for a longer or reversed range |
| `GET /api/calendar/entries` | viewer | query `brand_id`, `from`, `to` (as `/calendar/slots`) | A230 `CalendarEntries`: the `SlotList` of the range plus `published` (`PublishedEntry`: page posts read from the posting service with their numbers, and content0's own published publications, each once) and `scheduled_external` (`ExternalScheduled`: posts scheduled in Zernio outside content0), and `planned` (`PlannedEntry`, A235: added posts with a planned time that nobody approved yet); a published entry has `missing` when the page no longer lists it (A236); 404 for another tenant's brand |
| `GET /api/calendar/lineup` | viewer | query `brand_id`, `free` (how many free days, at most 60) | A235 `Lineup {scheduled, scheduled_external, next_at, last_at, drafts, in_review, approved_unscheduled, free_times[], problems[]}`; a problem (`{post_id, title, channel, message}`, A237) is a post whose publication failed, waits, or whose earlier version may still go out |
| `POST /api/calendar/slots` | admin | `SlotCreate` | 201 `CalendarSlot` (origin `manual`) |
| `PATCH /api/calendar/slots/{slot_id}` | admin | `SlotUpdate` (drag a backlog idea onto a slot = `{idea_id}`; its text becomes the topic unless one is given) | `CalendarSlot`; 409 `conflict` once the slot has a post |
| `DELETE /api/calendar/slots/{slot_id}` | admin | | `{deleted: true}` (a cadence slot becomes `removed`, A65); 409 `conflict` when it has a post |

### Ideas (`api/routes/ideas.py`, slice P2-A)

```ts
type Idea = {
  id: string; brand_id: string; text: string; link: string | null;
  source: "person" | "agent" | "activity" | "property" | "gap"; source_ref: string | null;
  reason: string;                                // why the agent suggests it; "" for a person's idea
  priority: "high" | "normal" | "low"; pinned: boolean;
  status: "new" | "shortlisted" | "used" | "dismissed";
  pillar: string | null; format: Format | null;
  post_ids: string[];                            // posts made from it
  created_by: string; created_at: string; updated_at: string;
};
type IdeaCreate = { brand_id: string; text: string /* 3-2000 */; link?: string; priority: "high" | "normal" | "low";
                    pinned: boolean; pillar?: string; format?: Format };
type IdeaUpdate = { text?: string; link?: string; priority?: ...; pinned?: boolean; status?: ...; pillar?: string;
                    format?: Format };
```

| Route | Role | Request | Response |
|---|---|---|---|
| `GET /api/ideas` | viewer | query `brand_id`, `status?`, `source?`, `pinned?`, `q?` (text), `limit`, `offset` | `{items: Idea[], total}`: pinned first, then priority, then newest; `dismissed` only when `status=dismissed` |
| `POST /api/ideas` | editor | `IdeaCreate` (source `person`) | 201 `Idea`; `pinned` and `priority` other than `normal` need admin (403) |
| `GET /api/ideas/{idea_id}` | viewer | | `Idea` |
| `PATCH /api/ideas/{idea_id}` | editor | `IdeaUpdate` | `Idea`; changing `pinned`, `priority` or `status` needs admin (403); an editor edits the text only of ideas they created (403 otherwise) |
| `DELETE /api/ideas/{idea_id}` | editor (own) / admin | | `{deleted: true}`; 409 `conflict` for a `used` idea (dismiss it instead) |

### Weekly batches (`api/routes/weekly_batches.py`, slice P2-B)

```ts
type TopicCandidate = { topic: string; pillar: string | null; why_now: string;
                        origin: { kind: "idea" | "property_item" | "activity" | "strategy" | "knowledge";
                                  id: string | null; title: string };
                        format: Format; score: number };
type WeeklyBatchItem = {
  id: string; slot_id: string; starts_at: string; channel: Channel; slot_format: "auto" | Format;
  candidate: TopicCandidate | null; alternative: TopicCandidate | null;   // null: nothing found, the slot stays open
  decision: "pending" | "accepted" | "skipped";
  choice: "candidate" | "alternative" | "idea" | "custom" | null;
  topic: string | null; pillar: string | null; format: "auto" | Format; idea_id: string | null;
  direction: Direction;
  state: "open" | "curating" | "producing" | "produced" | "failed" | "skipped";
  post_id: string | null; post_status: PostStatus | null; error?: ErrorInfo; note?: string;
};
type BatchSummary = { open_slots: number; proposed: number; unfilled: number; pinned_ideas: number;
                      sources_used: string[]; not_connected: string[]; notes: string[] };
type WeeklyBatchSummary = { id: string; brand_id: string; week_start: string; week_end: string;
                            status: "proposing" | "proposed" | "producing" | "produced" | "failed";
                            job_id: string | null; produce_job_id: string | null;
                            counts: Record<string, number>; created_at: string; updated_at: string };
type WeeklyBatch = WeeklyBatchSummary & { summary: BatchSummary | null; coverage: CoverageMatrix | null;
                                          items: WeeklyBatchItem[] };
type BatchCreate = { brand_id: string; week_start?: string };          // a Monday; the coming week when omitted
type CurateAction = { action: "accept" | "alternative" | "idea" | "rewrite" | "direct" | "skip" | "reset";
                      idea_id?: string /* "idea" */; topic?: string /* "rewrite", 3-2000 */;
                      direction?: Direction /* "direct"; also with accept and rewrite */; format?: "auto" | Format };
type BatchProduce = { item_ids?: string[] };                            // every accepted item not produced yet
```

| Route | Role | Request | Response |
|---|---|---|---|
| `POST /api/weekly-batches` | admin | `BatchCreate` | 202 `{batch_id, job_id}` (job `weekly_batch`); the week's batch is reused when it has no produced item; 409 `conflict` when it is `producing` or has produced items; 409 `brand_not_ready`; 409 `llm_not_configured`; 422 when `week_start` is not a Monday |
| `GET /api/weekly-batches` | viewer | query `brand_id`, `limit`, `offset` | `{items: WeeklyBatchSummary[], total}` newest week first |
| `GET /api/weekly-batches/{batch_id}` | viewer | | `WeeklyBatch` (items by slot time) |
| `POST /api/weekly-batches/{batch_id}/items/{item_id}/curate` | admin | `CurateAction` | `WeeklyBatchItem`; 422 when the action lacks its field; 409 `conflict` once the item is producing or produced; 404 for an idea of another brand |
| `POST /api/weekly-batches/{batch_id}/produce` | admin | `BatchProduce` | 202 `{job_id, post_ids}`: one `produce_post` job for all accepted items (subject `weekly_batch`); each post is a `draft` linked to its slot and idea; 409 `conflict` when nothing is accepted; 409 `llm_not_configured` |

Curation per item: `accept` takes the candidate (or keeps the current topic), `alternative` takes the
alternative, `idea` puts a backlog idea on the slot, `rewrite` sets the topic, `direct` sets creative direction,
`skip` skips the slot, `reset` returns to the proposal. Nothing is produced before `produce`.

### Review (`api/routes/review.py`, slice P2-C)

```ts
type CommentAnchor = { kind: "post" | "caption" | "slide"; channel?: Channel /* caption */;
                       asset_id?: string /* slide */; slide_index?: number /* slide, 0-20 */ };   // A64
type Comment = { id: string; post_id: string; parent_id: string | null; kind: "comment" | "change_request";
                 anchor: CommentAnchor; body: string; author_sub: string; author_name: string;
                 revision: number; resolved: boolean; resolved_by: string | null; resolved_at: string | null;
                 created_at: string };
type CommentCreate = { body: string /* 1-2000 */; anchor: CommentAnchor /* default {kind: "post"} */; parent_id?: string };
type RequestChanges = { comment: string /* 3-2000 */; anchor: CommentAnchor };
type ReviewQueueItem = PostSummary & { author_sub: string; author_name: string; submitted_at: string | null;
                                       open_comments: number;
                                       bulk_approvable: boolean };   // in review, every slide passes, no job running
type BulkApprove = { post_ids: string[] /* 1-50 */ };
type BulkApproveResult = { approved: string[]; skipped: { post_id: string; reason: string }[] };
```

| Route | Role | Request | Response |
|---|---|---|---|
| `GET /api/review/queue` | viewer | query `brand_id?`, `channel?`, `author?` (a `sub`), `status?` (`in_review` default, or `changes_requested`), `limit`, `offset` | `{items: ReviewQueueItem[], total}` oldest submission first; only the caller's tenant |
| `GET /api/review/posts/{post_id}/comments` | viewer | query `include_resolved?` (default true) | `{items: Comment[], total}` oldest first (replies after their parent) |
| `POST /api/review/posts/{post_id}/comments` | viewer | `CommentCreate` | 201 `Comment`; 422 for an anchor that names a channel the post does not have or an asset of another post; notifies (A71) |
| `POST /api/review/comments/{comment_id}/resolve` | editor | `{resolved: boolean}` (default true; false reopens) | `Comment` |
| `POST /api/review/posts/{post_id}/request-changes` | admin | `RequestChanges` | `PostDetail` (status `changes_requested`; the comment stored as `change_request`; audit and revision `status`); 409 `conflict` unless `in_review` or while a job runs; 422 without a comment; notifies the author |
| `POST /api/review/bulk-approve` | admin | `BulkApprove` | `BulkApproveResult`: each post is approved through the same rules as `POST /api/posts/{id}/status` without an override; a post that is not in review, has a failed check or a running job is skipped with the reason; other tenants' ids are skipped as "not found" |

Approving one post stays `POST /api/posts/{id}/status` with `{"status": "approved"}`.

### Notifications (`api/routes/notifications.py`, slice P2-C)

```ts
type Notification = { id: string; kind: "submitted" | "changes_requested" | "approved" | "commented" | "batch_proposed";
                      subject_type: "post" | "weekly_batch"; subject_id: string; title: string; body: string;
                      actor_name: string; read: boolean; created_at: string };
type MarkRead = { ids?: string[] /* 1-100 */; all: boolean };          // exactly one of the two
```

| Route | Role | Request | Response |
|---|---|---|---|
| `GET /api/notifications` | viewer | query `unread?` (default false = all), `limit`, `offset` | `{items: Notification[], total}` of the caller only, newest first |
| `GET /api/notifications/unread-count` | viewer | | `{unread: number}` |
| `POST /api/notifications/read` | viewer | `MarkRead` | `{marked: number}`; ids of other people's notifications are ignored |

> **Assumed (A71):** recipients: `submitted` → every admin seen in the tenant (`app_user` with role admin);
> `changes_requested` and `approved` → the post's author (`created_by`); `commented` → the author and everyone
> who commented on the post before; `batch_proposed` → every admin. The actor is never notified of their own
> action. Recipients are resolved when the event happens.

### Properties (`api/routes/properties.py`, slice P2-D)

```ts
type Property = { id: string; brand_id: string; kind: "website" | "blog" | "linkedin" | "x" | "instagram";
                  name: string; url: string; feed_url: string | null;
                  status: "pending" | "reading" | "ready" | "failed"; error: string | null;
                  last_read_at: string | null; last_good_read_at: string | null; item_count: number;
                  job_id?: string /* a read in progress */; created_at: string };
type PropertyCreate = { brand_id: string; kind: Property["kind"]; url: string; name?: string; feed_url?: string };
type PropertyUpdate = { name?: string; url?: string; feed_url?: string };
type PropertyItem = { id: string; property_id: string; url: string | null; title: string;
                      published_at: string | null;
                      origin: "sitemap" | "feed" | "link" | "paste" | "csv" | "publication";
                      chars: number; preview: string; topics: string[]; pillar: string | null;
                      format: Format | null; post_ids: string[] /* posts made from it */; candidate_count: number };
type PropertyItemDetail = PropertyItem & { text: string };
type HistoryImport = { format: "paste" | "csv"; text: string };                        // A68
type ImportResult = { imported: number; skipped_duplicates: number; errors: { line: number; message: string }[] };
type RepurposeRequest = { notes?: string; allow_video: boolean /* default false */ };
type RepurposeCandidate = { id: string; item_id: string; point: string; passage: string /* verbatim */;
                            format: Format; slide_points: string[]; status: "new" | "picked" | "dismissed";
                            idea_id: string | null; post_id: string | null; created_at: string };
type CandidatePick = { to: "idea" | "post"; format?: Format; channels?: Channel[] /* required for "post" */;
                       direction?: Direction };
type CandidatePicked = { candidate: RepurposeCandidate; idea_id?: string; post_id?: string; job_id?: string };
type CoverageCell = { pillar: string | null; channel: Channel; format: Format; count_30: number; count_90: number;
                      target_30: number; target_90: number };
type CoverageGap = { pillar: string; channel: Channel; format: Format; window: 30 | 90; count: number;
                     target: number; missing: number };
type CoverageMatrix = { brand_id: string; as_of: string; pillars: string[]; cells: CoverageCell[];
                        gaps: CoverageGap[] /* largest first */ };
type GapIdeasRequest = { brand_id: string; max_ideas: number /* 1-5, default 5 */ };
```

| Route | Role | Request | Response |
|---|---|---|---|
| `GET /api/properties/coverage` | viewer | query `brand_id`, `as_of?` (a date; today when omitted) | `CoverageMatrix` (A67), counted by code |
| `POST /api/properties/gaps` | editor | `GapIdeasRequest` | 202 `{job_id}` (job `gap_ideas`): at most `max_ideas` ideas of source `gap` enter the backlog; 409 `llm_not_configured`; 409 `conflict` when there is no gap |
| `GET /api/properties` | viewer | query `brand_id` | `{items: Property[], total}` |
| `POST /api/properties` | admin | `PropertyCreate` | 201 `Property`; a website or blog starts its first read (`job_id`); 409 `conflict` on a duplicate address for the brand; 422 `source_blocked` for a private address |
| `GET /api/properties/{property_id}` | viewer | | `Property` |
| `PATCH /api/properties/{property_id}` | admin | `PropertyUpdate` | `Property` |
| `DELETE /api/properties/{property_id}` | admin | | `{deleted: true}` (items, chunks and candidates go with it; posts keep their link id) |
| `POST /api/properties/{property_id}/read` | editor | | 202 `{job_id}` (job `property_refresh`); 409 `conflict` for a social account ("Social accounts are not read. Import their history instead.") or while a read runs |
| `POST /api/properties/{property_id}/links` | editor | `{urls: string[]}` (1-50, same site) | 202 `{job_id}`: reads exactly these pages; 409 for a social account |
| `POST /api/properties/{property_id}/history` | editor | `HistoryImport` | 200 `ImportResult`: synchronous; a malformed line is reported with its line number and the rest is imported; duplicates (same hash) are counted, not added; 409 `conflict` for a website or blog |
| `GET /api/properties/{property_id}/items` | viewer | query `q?`, `limit`, `offset` | `{items: PropertyItem[], total}` newest first |
| `GET /api/properties/{property_id}/items/{item_id}` | viewer | | `PropertyItemDetail` |
| `PATCH /api/properties/{property_id}/items/{item_id}` | editor | `ItemDate` | `PropertyItem`: the day a post really went out, by hand (A239); 409 `conflict` when LinkedIn already gave it; 422 for a time in the future |
| `DELETE /api/properties/{property_id}/items/{item_id}` | editor | | `{deleted: true}` |
| `POST /api/properties/{property_id}/items/{item_id}/repurpose` | editor | `RepurposeRequest` | 202 `{job_id}` (job `repurpose_item`); 409 `llm_not_configured`; 409 `conflict` for an item with no text |
| `GET /api/properties/{property_id}/items/{item_id}/candidates` | viewer | query `status?` | `{items: RepurposeCandidate[], total}` |
| `POST /api/properties/{property_id}/items/{item_id}/candidates/{candidate_id}/pick` | editor | `CandidatePick` | `CandidatePicked`: `to: "idea"` adds an idea (source `property`, `source_ref` the item); `to: "post"` creates a post linked to the item (its only fact source, A69) and starts `produce_post` (`job_id`); 409 when already picked; 409 `brand_not_ready`, `llm_not_configured` |
| `POST /api/properties/{property_id}/items/{item_id}/candidates/{candidate_id}/dismiss` | editor | | `RepurposeCandidate` |

`GET /api/properties/coverage` and `POST /api/properties/gaps` are declared before `/api/properties/{property_id}`
so their literal paths win.

> **Assumed (A67):** coverage and gap suggestions belong to properties (slice P2-D); planning reads the same
> function. Counts per (pillar, channel, format) over the last 30 and 90 days (tenant zone, `as_of` included):
> every post of the brand that is not archived and not a failed draft, by `created_at` and `post.pillar` (no
> pillar → `null` row), plus social history items (`property_item` with a `format`, by `published_at`).
> Targets: for each active cadence rule, the slots it yields in the window (format `auto` counts as `image`,
> A04), split over the profile's pillars by their `share` (pillars without a share split the rest evenly). A gap
> is a cell with a pillar whose count is below its target; `missing = target − count`; gaps are sorted by
> `missing`, then the 30-day window first.

> **Assumed (A68):** pasted history separates posts with a line holding only `---`; a post whose first line is a
> date (`YYYY-MM-DD`) takes it as its date, and a line that is only a URL is its link. CSV needs a header with
> `date` and `text` and may have `link` and `format`; line numbers count the header as line 1. Each property
> keeps at most 2,000 history items.

### Brand memory (`api/routes/memory.py`, slice P2-E)

```ts
type MemoryNote = { id: string; brand_id: string; kind: "preference" | "what_works"; text: string;
                    evidence: { summary: string; count: number; total: number; post_ids: string[] };
                    enabled: boolean; origin: "learned" | "edited"; created_at: string; updated_at: string };
type MemoryNoteUpdate = { text?: string /* 3-500 */; enabled?: boolean };
```

| Route | Role | Request | Response |
|---|---|---|---|
| `GET /api/brands/{brand_id}/memory` | viewer | query `kind?`, `enabled?` | `{items: MemoryNote[], total}` (enabled first, newest first) |
| `PATCH /api/brands/{brand_id}/memory/{note_id}` | admin | `MemoryNoteUpdate` | `MemoryNote`; a new text sets `origin` to `edited` |
| `DELETE /api/brands/{brand_id}/memory/{note_id}` | admin | | `{deleted: true}` |
| `POST /api/brands/{brand_id}/memory/learn` | admin | | 202 `{job_id}` (job `learn_notes`); 409 `conflict` when the brand has no approved post or a learning run is in progress; 409 `llm_not_configured` |

A note learned again with the same text keeps its switch; an `edited` note is never overwritten by learning.

### Phase 2 jobs

| Kind | Input | Result | Subject | Steps |
|---|---|---|---|---|
| `weekly_batch` | `{"batch_id": str}` | `{"batch_id", "proposed", "unfilled"}` | `weekly_batch` | collect, coverage, candidates, rank, assign |
| `gap_ideas` | `{"brand_id": str, "max_ideas": int}` | `{"idea_ids": [str]}` | `brand` | coverage, gaps |
| `property_refresh` | `{"property_id": str, "urls": [str] \| null}` | `{"property_id", "added", "updated", "unchanged"}` | `property` | fetch, extract, index |
| `repurpose_item` | `{"item_id": str, "notes": str \| null, "allow_video": bool}` | `{"item_id", "candidate_ids": [str]}` | `property_item` | read, atomise, verify |
| `learn_notes` | `{"brand_id": str}` | `{"note_ids": [str], "pairs": int}` | `brand` | collect, learn, save |

A batch is produced by the ordinary `produce_post` job (`{"post_ids": [...]}`, subject `weekly_batch`); a post
it produces counts as "working" through `post.job_id`.

## Phase 4: publishing and performance (`api/routes/publications.py`, `performance.py`)

Shapes: `contracts/publishing.py` and `contracts/performance.py`, mirrored at the end of `frontend/src/api/types.ts`.

| Method and path | Role | Body → answer |
|---|---|---|
| `GET /api/posts/{id}/publishing` | viewer | → `PublishingState` (publisher state, one `Publication` per scheduled or marked channel, the slot's time, limit warnings, and `notices` `{channel, message, url, removable}`: an earlier version still on Zernio's schedule or already out, A237) |
| `PUT /api/posts/{id}/schedule` | editor | `ScheduleRequest {at, channels?}` → `PublishingState`; 409 unless approved, scheduled or published, when it is already out, and when Zernio holds the post and did not move it (the answer to the next read is the time Zernio has, A237) |
| `POST /api/posts/{id}/approve-and-schedule` | admin | `ApproveAndSchedule {at}` → `PublishingState`: submit, approve and schedule every channel in one step (A235); 422 for a time that has passed or a missing caption, 409 as for the three steps |
| `DELETE /api/posts/{id}/schedule` | editor | → `PublishingState` (pending channels become "ready to post"); 409 when Zernio has not confirmed that it is off its schedule |
| `POST /api/posts/{id}/publications/{channel}/published` | editor | `MarkPublished {url, published_at?}` (http or https, else 422) → `PublishingState` |
| `DELETE /api/posts/{id}/publications/{channel}/published` | editor | undo → `PublishingState` |
| `POST /api/posts/{id}/publications/{channel}/deleted` | editor | the live post was deleted on the channel (A236) → `PublishingState`, ready to post again; 409 unless published |
| `POST /api/posts/{id}/publications/{channel}/removed` | editor | a person deleted the scheduled copy in Zernio, whose account content0 cannot reach any more (A237) → `PublishingState`; a copy within reach is removed by content0 itself; 409 when it has gone out, when Zernio does not answer clearly, or when Zernio holds nothing of the post |
| `POST /api/publications/{id}/retry`, `.../by-hand` | editor | → `PublishingState` |
| `GET /api/publishing/due` | viewer | → `DueToday {date, items: DueItem[], unscheduled}` |
| `GET /api/brands/{id}/channel-accounts` | viewer | → `ChannelAccount[]` (one per channel; default "by hand") |
| `PUT /api/brands/{id}/channel-accounts/{channel}` | admin | `ChannelAccountUpdate` → `ChannelAccount[]` |
| `GET /api/posts/{id}/metrics` | viewer | → `PostMetrics` (per published channel: latest and history, newest first) |
| `POST /api/posts/{id}/metrics` | editor | `MetricEntry {channel, impressions?, reactions?, comments?, shares?, clicks?, saves?}` → `PostMetrics`; 409 unless that channel is published |
| `POST /api/performance/import` | editor | `CsvImport {text}` → `CsvImportResult {imported, errors: [{line, message}]}` |
| `GET /api/performance?brand_id=&days=90` | viewer | → `PerformanceSummary` |
| `POST /api/performance/refresh` | editor | 409 with the source's reason unless a metrics source is connected |

`GET /api/session` → `connections` gains `publisher` and `performance` (`ConnState`).

## Premade posts from Figma (`api/routes/figma.py`; A232, A234, A235)

Shapes: `contracts/figma.py`. Only the routes marked "calls Figma" do.

| Method and path | Role | Body → answer |
|---|---|---|
| `GET /api/figma/connection` | viewer | → `FigmaConnection {state, source, account, token_hint, reason}` |
| `PUT /api/figma/connection` | admin | `FigmaTokenUpdate {token}` → `FigmaConnection`; checked with Figma first (calls Figma) |
| `DELETE /api/figma/connection` | admin | removes the pasted token → `FigmaConnection` (Zer0's or the deployment's may take over) |
| `GET /api/figma/posts?brand_id=` | viewer | → `FigmaPosts {connection, files: FigmaFileView[]}` as last read; a frame already added carries its `post` |
| `POST /api/figma/files` | editor | `FigmaFileAdd {brand_id, url}` → 201 `FigmaFileView` (calls Figma) |
| `POST /api/figma/files/{id}/read` | editor | `FigmaFileRead {page_id?}`: refresh, or show another page (calls Figma) → `FigmaFileView` |
| `DELETE /api/figma/files/{id}` | editor | takes the file off the list; its posts stay |
| `POST /api/figma/import` | editor | `FigmaImport {file_id, posts: [{node_ids 1-10, title, caption, channels, publish_at?}] 1-30}` → 201 `FigmaImportResult {results: [{node_ids, title, post_id?, error?}]}`; one that cannot be added does not stop the others (calls Figma) |
| `POST /api/posts/{id}/figma-refresh` | editor | exports the post's frames again → `PostDetail`; an approved post returns to draft (calls Figma) |

`PostDetail` gains `figma?` (file name, link, frame names) and `publish_at?`; `GET /api/session` gains
`capabilities.create` (A233).

## Later phases (route groups; shapes fixed by each phase's contracts slice)

| Phase | Routes |
|---|---|
| 3 | `/auth/zer0/start`, `/auth/zer0/callback`, `/auth/logout`, `POST /mcp`, `/api/connections` (states, refresh) |
| 4 | `/api/channel-accounts` (handle, page address and posting mode `manual` or `publisher` per brand and channel), `/api/publications` (schedule, cancel, mark as published with the live URL, retry a failed hand-off, switch to ready-to-post), `/api/performance` (per post, per channel, manual entry, CSV import, refresh from the performance source); `Session` gains `publisher` and `performance_source`. No route talks to a network: automatic posting goes only through the `Publisher` interface |
| 5 | `/internal/jobs/{id}/run`, `/internal/tick` (bearer `CONTENT0_INTERNAL_TOKEN`) |
