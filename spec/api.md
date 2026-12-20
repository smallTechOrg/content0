# HTTP API: content0

The contract between the server and the web app. Request and response bodies are the models in
`src/content0/contracts/api.py`; `frontend/src/api/types.ts` mirrors them. Types below are written in TypeScript
notation. Phase 1 routes are specified in full; later phases are listed at the end and detailed when their
contracts slice lands.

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
`internal_error` (500).

## Shared types

```ts
type Role = "viewer" | "editor" | "admin";
type Channel = "linkedin" | "x" | "instagram";
type Format = "image" | "carousel" | "video";
type PostStatus = "draft" | "in_review" | "approved";

type FileRef = { id: string; url: string; mime: string; bytes: number; width?: number; height?: number };
//   url = "/api/files/<id>"; add "?download=1" for an attachment

type ConnState = { state: "connected" | "not_connected" | "unavailable"; reason: string; action_url?: string };

type Step = { key: string; label: string; hint: string;
              status: "pending" | "running" | "done" | "skipped" | "error"; detail: string; seconds?: number };
type JobView = {
  id: string; kind: string; status: "queued" | "running" | "succeeded" | "failed" | "cancelled";
  steps: Step[]; error?: { code: string; message: string; hint?: string }; result?: Record<string, unknown>;
  usage: { llm_calls: number; prompt_tokens: number; completion_tokens: number };
  subject?: { type: "brand" | "post"; id: string };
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
409 `brand_not_ready` when a font or the logo for that mode is missing.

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
              direction_conflicts: string[]; source_warnings: string[] };
type PostSummary = {
  id: string; brand_id: string; brand_name: string; title: string; topic: string;
  format: Format; channels: Channel[]; status: PostStatus;
  thumbnail?: FileRef; preflight: { passed: boolean; failed: number; warned: number } | null;
  flags_count: number; working: boolean;         // a job is running on it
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
| `GET /api/posts` | viewer | query: `brand_id?`, `status?`, `channel?`, `format?`, `q?` (searches title, topic and captions), `limit`, `offset` | `{items: PostSummary[], total}` newest first |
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

Phase 4 extends `PostStatus` with `scheduled` and `published`; the pack stays available in those statuses, and
`ChannelPack` gains nothing: "mark as published" lives on the publication routes (A59).

## Later phases (route groups; shapes fixed by each phase's contracts slice)

| Phase | Routes |
|---|---|
| 2 | `/api/calendar` (themes, cadence rules, slots by date range), `/api/ideas`, `/api/weekly-batches` (propose, curate, produce), `/api/review` (queue, comments, request changes), `/api/notifications`, `/api/properties` (and items, repurpose, gaps), `/api/brands/{id}/memory` |
| 3 | `/auth/zer0/start`, `/auth/zer0/callback`, `/auth/logout`, `POST /mcp`, `/api/connections` (states, refresh) |
| 4 | `/api/channel-accounts` (handle, page address and posting mode `manual` or `publisher` per brand and channel), `/api/publications` (schedule, cancel, mark as published with the live URL, retry a failed hand-off, switch to ready-to-post), `/api/performance` (per post, per channel, manual entry, CSV import, refresh from the performance source); `Session` gains `publisher` and `performance_source`. No route talks to a network: automatic posting goes only through the `Publisher` interface |
| 5 | `/internal/jobs/{id}/run`, `/internal/tick` (bearer `CONTENT0_INTERNAL_TOKEN`) |
