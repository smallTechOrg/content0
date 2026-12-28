// Hand-written mirror of src/content0/contracts (spec/api.md, spec/data.md, spec/agent.md).
// A test (tests/unit/core/test_api_types_mirror.py) compares every object type here, field by field and
// optional mark by optional mark, with the pydantic model of the same name. Keep one field per line.
//
// `name?: T` = the server leaves the field out when it has no value. `name: T | null` = always present.

// --- shared -------------------------------------------------------------------------------------------

export type Role = "viewer" | "editor" | "admin";
export type Channel = "linkedin" | "x" | "instagram";
export type Format = "image" | "carousel" | "video";
export type RequestFormat = "auto" | Format;
export type CreateFormat = RequestFormat | "animation";
export type AssetKind = Format | "animation";
// Phase 2 adds "changes_requested" and "archived"; Phase 4 adds "scheduled" and "published".
export type PostStatus = "draft" | "in_review" | "changes_requested" | "approved" | "scheduled" | "published" | "archived";
export type JobStatus = "queued" | "running" | "succeeded" | "failed" | "cancelled";
export type StepStatus = "pending" | "running" | "done" | "skipped" | "error";

export type Page<T> = {
  items: T[];
  total: number;
};

export type Deleted = {
  deleted: boolean;
};

export type Archived = {
  archived: boolean;
};

export type JobStarted = {
  job_id: string;
};

export type ErrorInfo = {
  code: string;
  message: string;
  hint?: string;
};

export type FileRef = {
  id: string;
  url: string; // "/api/files/<id>"; add "?download=1" for an attachment
  mime: string;
  bytes: number;
  width?: number;
  height?: number;
};

export type ConnState = {
  state: "connected" | "not_connected" | "unavailable";
  reason: string;
  action_url?: string;
};

export type Step = {
  key: string;
  label: string;
  hint: string;
  status: StepStatus;
  detail: string;
  seconds?: number;
};

export type UsageView = {
  llm_calls: number;
  prompt_tokens: number;
  completion_tokens: number;
};

export type JobSubject = {
  type: "brand" | "post" | "weekly_batch" | "property" | "property_item";
  id: string;
};

export type JobView = {
  id: string;
  kind: string;
  status: JobStatus;
  steps: Step[];
  error?: ErrorInfo;
  result?: Record<string, unknown>;
  usage: UsageView;
  subject?: JobSubject;
  created_at: string;
  started_at?: string;
  finished_at?: string;
};

export type DesignIssue = {
  path: string;
  code: string;
  severity: "error" | "warning";
  message: string;
};

export type ProvenanceEntry = {
  status: "source" | "inferred" | "default" | "manual";
  source_id?: string;
  quote?: string;
  note?: string;
  updated_at: string;
};
export type ProvenanceMap = Record<string, ProvenanceEntry>; // key = JSON pointer

export type RuleResult = {
  rule: string;
  label: string;
  status: "pass" | "fail" | "warn" | "skipped";
  severity: "fail" | "warn";
  message: string;
  details: Record<string, unknown>;
};

export type PreflightReport = {
  passed: boolean;
  results: RuleResult[];
  checked_at: string;
};

export type PreflightSummary = {
  passed: boolean;
  failed: number;
  warned: number;
};

// --- service ------------------------------------------------------------------------------------------

export type SessionUser = {
  sub: string;
  email: string;
  name: string;
};

export type VideoCapability = {
  available: boolean;
  reason?: string;
};

export type Capabilities = {
  video: VideoCapability;
  linkedin_api: boolean; // the dormant LinkedIn page publisher is switched on (A221)
  create: boolean; // A233: making posts with AI is switched on (off: its screens are hidden)
};

export type Connections = {
  google: ConnState;
  figma: ConnState;
  publisher: ConnState; // Phase 4: "not connected" is the normal state
  performance: ConnState; // Phase 4: the metrics source
};

export type ChannelInfoView = {
  key: Channel;
  label: string;
  caption_limit: number;
};

export type Session = {
  tenant: string;
  user: SessionUser;
  role: Role;
  mode: "dev" | "zer0";
  llm_configured: boolean;
  capabilities: Capabilities;
  connections: Connections;
  channels: ChannelInfoView[];
};

export type UsageTotals = {
  llm_calls: number;
  prompt_tokens: number;
  completion_tokens: number;
  jobs: number;
  since: string;
};

// --- brand profile (spec/data.md) ---------------------------------------------------------------------

export type Voice = {
  description: string;
  traits: string[];
  do: string[];
  dont: string[];
};

export type Audience = {
  name: string;
  description: string;
};

export type Offering = {
  name: string;
  description: string;
  priority: number;
};

export type Pillar = {
  name: string;
  description: string;
  share: number;
};

export type Series = {
  label: string;
  description: string;
};

export type ProfileChannel = {
  channel: Channel;
  status: "active" | "planned";
  notes: string;
};

export type ExamplePost = {
  channel: Channel;
  text: string;
};

export type Hashtags = {
  always: string[];
  never: string[];
  max_per_post: number;
};

export type BrandProfile = {
  name: string;
  tagline: string | null;
  summary: string;
  language: string;
  voice: Voice;
  audience: Audience[];
  offerings: Offering[];
  pillars: Pillar[];
  series: Series[];
  channels: ProfileChannel[];
  example_posts: ExamplePost[];
  hashtags: Hashtags;
  logo_rules: string[];
  goals: string[];
};

// --- design system (spec/agent.md) --------------------------------------------------------------------

export type ColorRole =
  | "ground"
  | "text"
  | "highlight"
  | "muted_text"
  | "line"
  | "on_highlight"
  | "card_ground"
  | "card_border"
  | "neutral_mark"
  | "empty_mark"
  | "positive_mark"
  | "negative_mark"
  | "pending_mark";
export type TextRoleName =
  | "headline"
  | "label"
  | "body"
  | "footer"
  | "caption"
  | "hero_number"
  | "stat_number"
  | "step_number"
  | "axis"
  | "quote";
export type AnatomyPart =
  | "logo"
  | "series_label"
  | "headline"
  | "subhead"
  | "hero_visual"
  | "cta"
  | "footer"
  | "page_indicator";
export type Slot = "top" | "upper" | "middle" | "lower" | "bottom";
export type Flow = "stack" | "split";
export type Align = "left" | "center" | "right";
export type VisualType = "hero_number" | "stat_rows" | "compare_bars" | "ranked_bars" | "steps" | "quote";
export type PreflightRule =
  | "canvas_size"
  | "safe_margin"
  | "fonts"
  | "logo"
  | "color_mode"
  | "approved_colors"
  | "contrast"
  | "numbers_match"
  | "source_footer"
  | "question_marks"
  | "max_words"
  | "anatomy"
  | "headline"
  | "text_fits"
  | "mark_share"
  | "effects"
  | "text_case"
  | "label_not_tagline"
  | "visual_allowed"
  | "render_clean"
  | "motion";
export type LogoGround = "light" | "dark";
export type TextCase = "sentence" | "upper" | "title" | "as_given";

export type PaletteColor = {
  token: string;
  name: string;
  hex: string;
  usage: string;
};

export type Mode = {
  label: string;
  logo_ground: LogoGround;
  roles: Partial<Record<ColorRole, string>>;
};

export type ColorRule =
  | { kind: "roles_only_on"; roles: ColorRole[]; parts: string[] }
  | { kind: "max_area_share"; roles: ColorRole[]; max_share: number }
  | { kind: "text_color_min_role"; role: ColorRole; modes: string[]; text_roles: TextRoleName[] }
  | { kind: "text_on_role"; on: ColorRole; use: ColorRole };

export type Effects = {
  gradients: boolean;
  shadows: boolean;
  outlines: boolean;
  photos: boolean;
};

export type CardShape = {
  border_width_px: number;
  radius_px: number;
};

export type DotShape = {
  shape: "circle" | "square";
  size_ratio: number;
};

export type Shapes = {
  card: CardShape;
  rule_width_px: number;
  bar_radius_px: number;
  dot: DotShape;
};

export type Fonts = {
  families: string[];
  on_missing: "fail" | "fallback";
  fallback_family: string | null;
};

export type TextSize = {
  start: number;
  min: number;
};

export type TextRole = {
  family: string;
  weight: number;
  style: "normal" | "italic";
  tracking_em: number;
  case: TextCase;
  size: TextSize;
  line_height: number;
  max_lines: number;
};

export type Size = {
  key: string;
  label: string;
  channel: Channel;
  width: number;
  height: number;
  flow: Flow;
  default_for_channel: boolean;
};

export type Margins = {
  safe_px: number;
  gutter_px: number;
};

export type HighlightBounds = {
  min: number;
  max: number;
  role: ColorRole;
};

export type Region = {
  part: AnatomyPart;
  slot: Slot;
  align: Align;
  required: boolean;
  text_role: TextRoleName | null;
  height_ratio: number | null;
  min_height_px: number | null;
  clear_space_ratio: number | null;
  forbid_tagline: boolean | null;
  max_lines: number | null;
  highlight: HighlightBounds | null;
  template: string | null;
  missing_text: string | null;
};

export type CarouselAnatomy = {
  page_indicator: boolean;
};

export type Anatomy = {
  regions: Region[];
  carousel: CarouselAnatomy;
};

export type AllowedVisual = {
  type: VisualType;
  when: string;
  options: Record<string, unknown>;
};

export type VisualRules = {
  chart_when_numbers: boolean;
  only_numbers_from_copy: boolean;
  max_hero_visuals: number;
};

export type Visuals = {
  allowed: AllowedVisual[];
  rules: VisualRules;
};

export type CopyRules = {
  max_words: number | null;
  max_words_parts: AnatomyPart[];
  forbid_question_marks: boolean;
  case: "sentence" | "as_given";
  one_idea: boolean;
  never_add_claims: boolean;
  numbers_verbatim: boolean;
  forbidden_words: string[];
};

export type PreflightRuleConfig = {
  rule: PreflightRule;
  severity: "fail" | "warn";
  params: Record<string, unknown>;
};

export type Process = {
  design_options: number;
  ask_mode: boolean;
  design_note: boolean;
};

export type MotionStyle = "rise" | "fade" | "wipe" | "scale";
export type MotionEasing = "standard" | "gentle" | "snappy" | "linear";
export type SceneTransition = "fade" | "slide" | "wipe";

export type MotionTokens = {
  style: MotionStyle;
  easing: MotionEasing;
  stagger_ms: number;
  transition: SceneTransition;
  count_up: boolean;
};

export type DesignSystem = {
  schema_version: 1;
  palette: PaletteColor[];
  modes: Record<string, Mode>;
  default_mode: string | null;
  color_rules: ColorRule[];
  effects: Effects;
  shapes: Shapes;
  fonts: Fonts;
  text_roles: Partial<Record<TextRoleName, TextRole>>;
  sizes: Size[];
  default_size: string;
  margins: Margins;
  anatomy: Anatomy;
  visuals: Visuals;
  copy_rules: CopyRules;
  preflight: PreflightRuleConfig[];
  process: Process;
  motion: MotionTokens;
};

export type FontResolution = {
  family: string;
  status: "bundled" | "uploaded" | "missing";
};

// --- on-image content: the specs (spec/agent.md) ------------------------------------------------------

export type HeroNumberVisual = {
  type: "hero_number";
  value: string;
  caption: string;
};

export type StatRow = {
  value: string;
  percent: number;
  caption: string;
};

export type StatRowsVisual = {
  type: "stat_rows";
  rows: StatRow[];
};

export type CompareBar = {
  label: string;
  value_text: string;
  value: number;
};

export type CompareBarsVisual = {
  type: "compare_bars";
  bars: CompareBar[];
  changed_index: number;
  changed_role: string;
  moved: boolean;
  axis_label: string | null;
};

export type RankedBar = {
  label: string;
  value_text: string;
  value: number;
};

export type RankedBarsVisual = {
  type: "ranked_bars";
  bars: RankedBar[];
  key_index: number;
};

export type StepItem = {
  title: string;
  detail: string | null;
};

export type StepsVisual = {
  type: "steps";
  steps: StepItem[];
};

export type QuoteVisual = {
  type: "quote";
  text: string;
  attribution: string | null;
};

export type Visual = HeroNumberVisual | StatRowsVisual | CompareBarsVisual | RankedBarsVisual | StepsVisual | QuoteVisual;

export type Footer = {
  source: string | null;
  basis: string | null;
};

export type SlideSpec = {
  series_label: string;
  headline: string;
  highlight: string[];
  visual: Visual;
  footer: Footer;
};
export type ImageSpec = SlideSpec;

export type CarouselSpec = {
  slides: SlideSpec[];
};

export type Scene = {
  slide: SlideSpec;
  hold_ms: number;
};

export type Motion = {
  source: "llm" | "preset" | "brand";
  css: string;
  note: string;
};

export type VideoSpec = {
  scenes: Scene[];
  motion: Motion;
  speed: number;
  style: MotionStyle | null;
  transition: SceneTransition | null;
};

export type AnimationSpec = {
  prompt: string;
  title: string;
  html: string;
  css: string;
  js: string;
  loop_ms: number;
  footer: string;
  note: string;
  speed: number;
  attempts: number;
  issues: string[];
};

export type AnySpec = ImageSpec | CarouselSpec | VideoSpec | AnimationSpec;

// --- brands -------------------------------------------------------------------------------------------

export type LogoPresence = {
  light: boolean;
  dark: boolean;
};

export type Readiness = {
  ready: boolean; // a post can be produced
  has_version: boolean;
  fonts_missing: string[]; // families named by the design system with no file
  logos: LogoPresence;
  logos_missing: LogoGround[]; // grounds some mode needs and has no logo for
  issues: DesignIssue[];
};

export type BrandSummary = {
  id: string;
  name: string;
  status: "draft" | "active";
  version: number | null;
  post_count: number;
  source_count: number;
  updated_at: string;
  readiness: Readiness;
};

export type BrandFont = {
  id: string;
  family: string;
  style: "normal" | "italic";
  weight_min: number;
  weight_max: number;
  source: "bundled" | "upload";
  file?: FileRef;
};

export type BrandLogo = {
  ground: LogoGround;
  format: "svg" | "png";
  width: number;
  height: number;
  file: FileRef;
};

export type BrandDetail = BrandSummary & {
  version_id: string | null;
  profile: BrandProfile | null;
  design_system: DesignSystem | null;
  provenance: ProvenanceMap;
  fonts: BrandFont[];
  logos: BrandLogo[];
  pending_proposal_id: string | null;
};

export type BrandVersionSummary = {
  id: string;
  number: number;
  note: string;
  created_by: string;
  created_at: string;
  current: boolean;
};

export type BrandVersionDetail = {
  profile: BrandProfile;
  design_system: DesignSystem;
  provenance: ProvenanceMap;
  number: number;
  note: string;
};

export type BrandCreate = {
  name: string;
};

export type BrandRename = {
  name: string;
};

export type SaveVersionRequest = {
  profile: BrandProfile;
  design_system: DesignSystem;
  provenance?: ProvenanceMap; // as shown; the server marks every changed group "manual"
  proposal_id?: string; // marks that proposal applied
  note?: string;
};

export type ValidateRequest = {
  brand_id: string;
  design_system: DesignSystem;
};

// GET /api/design-system/starter: the neutral starter a new brand begins with (valid as it is).
export type StarterResponse = {
  design_system: DesignSystem;
};

export type ValidateResponse = {
  issues: DesignIssue[];
  readiness: Readiness;
};

export type PreviewRequest = {
  design_system?: DesignSystem; // the saved design system when omitted
  visual_type: string;
  mode: string;
  size_key: string;
};

export type PreviewResponse = {
  image: FileRef;
  preflight: PreflightReport;
};

export type KnowledgeHitView = {
  source_id: string;
  title: string;
  text: string;
  score: number;
};

// --- sources ------------------------------------------------------------------------------------------

export type SourceKind = "paste" | "upload" | "url" | "website" | "google_doc" | "figma";
export type SourceStatus = "pending" | "ready" | "failed" | "needs_connection";

export type SourceConnection = {
  target: "google" | "figma";
  state: ConnState;
  alternatives: string;
};

export type Source = {
  id: string;
  kind: SourceKind;
  title: string;
  locator?: string;
  status: SourceStatus;
  error?: string;
  chars: number;
  preview: string; // first 300 characters
  connection?: SourceConnection;
  fetched_at?: string;
  created_at: string;
};

export type SourceCreate =
  | { kind: "paste"; title: string; text: string }
  | { kind: "url" | "website"; url: string; title?: string }
  | { kind: "google_doc"; url: string; title?: string }
  | { kind: "figma"; url: string; title?: string };

// --- extraction and proposals -------------------------------------------------------------------------

export type ExtractRequest = {
  source_ids?: string[]; // all usable sources when omitted
};

export type ProposalChange = {
  path: string;
  before: unknown;
  after: unknown;
  kept_manual: boolean;
};

export type SkippedSource = {
  source_id: string;
  reason: string;
};

export type Proposal = {
  id: string;
  brand_id: string;
  status: "ready" | "applied" | "discarded";
  profile: BrandProfile;
  design_system: DesignSystem;
  provenance: ProvenanceMap;
  issues: DesignIssue[];
  font_resolution: FontResolution[];
  unmapped: string[];
  changes: ProposalChange[];
  skipped_sources: SkippedSource[];
  base_version_id?: string;
  created_at: string;
};

// --- fonts and logos ----------------------------------------------------------------------------------

export type BundledFont = {
  key: string;
  family: string;
  styles: ("normal" | "italic")[];
  weight_min: number;
  weight_max: number;
  licence: string;
};

export type BundledFontAttach = {
  key: string;
};

export type BrandFontList = {
  items: BrandFont[];
};

// --- references ---------------------------------------------------------------------------------------

export type Reference = {
  id: string;
  kind: "text" | "url" | "file";
  title: string;
  locator?: string;
  file?: FileRef;
  chars: number;
  readable: boolean; // false for images: stored and shown, not read by the agent
};

export type ReferenceCreate =
  | { brand_id: string; kind: "text"; title: string; text: string }
  | { brand_id: string; kind: "url"; url: string };

// --- posts --------------------------------------------------------------------------------------------

export type Direction = {
  angle?: string;
  notes?: string;
  visual_type?: string;
  mode?: string;
  sizes?: Partial<Record<Channel, string>>; // size key per channel
  slide_count?: number;
  duration_s?: number;
  series_label?: string;
  source?: string;
  basis?: string;
  reference_ids?: string[];
  export_sizes?: string[];
};

export type PostCreate = {
  brand_id: string;
  topic: string; // 3-2000 characters
  channels: Channel[]; // 1-3, no duplicates
  format: CreateFormat;
  direction?: Direction;
};

export type PostCreated = {
  post_id: string;
  job_id: string;
};

export type Caption = {
  channel: Channel;
  text: string;
  chars: number;
  limit: number;
  score: number | null;
  draft_score: number | null;
  review_notes: string;
  flags: string[];
};

export type Slide = {
  index: number;
  image: FileRef;
  preflight: PreflightReport;
};

export type VideoInfo = {
  mp4: FileRef;
  gif: FileRef;
  poster: FileRef;
  duration_ms: number;
  fps: number;
  motion_source: "llm" | "preset" | "brand" | "animation" | "upload";
  notes: string[];
};

export type Rendition = {
  size_key: string;
  label: string;
  width: number;
  height: number;
  channels: Channel[];
  slides: Slide[]; // 1 for an image; n slides; n scene frames for a video
  video?: VideoInfo;
  pdf?: FileRef; // carousel
  preflight: PreflightSummary;
};

export type Asset = {
  id: string;
  kind: AssetKind;
  option_index: number;
  selected: boolean;
  mode: string;
  spec: AnySpec;
  design_note: string;
  status: "ready" | "flagged" | "failed";
  error?: ErrorInfo;
  version: number;
  renditions: Rendition[];
};

export type PlanFact = {
  ref: string;
  title: string;
  text: string;
};

export type Attribution = {
  source: string | null;
  basis: string | null;
};

export type Plan = {
  key_message: string;
  angle: string;
  audience_insight: string;
  format_reason: string;
  assumptions: string[];
  gaps: string[];
  facts: PlanFact[];
  attribution: Attribution;
  direction_conflicts: string[];
  source_warnings: string[];
  already_said?: AlreadySaidRef[]; // Phase 2: earlier published content on the same subject
};

export type AlreadySaidRef = {
  item_id: string;
  title: string;
  url?: string;
};

// Where a post came from (Phase 2): its calendar slot, backlog idea or property item.
export type PostOrigin = {
  slot_id?: string;
  idea_id?: string;
  property_item_id?: string;
};

export type PostSummary = {
  id: string;
  brand_id: string;
  brand_name: string;
  title: string;
  topic: string;
  format: Format;
  channels: Channel[];
  status: PostStatus;
  thumbnail?: FileRef;
  preflight: PreflightSummary | null;
  flags_count: number;
  working: boolean; // a job is running on it
  origin?: PostOrigin; // Phase 2; left out for a post made from the create form
  uploaded?: boolean; // Phase 4 (P4-U): content made elsewhere
  created_at: string;
  updated_at: string;
};

export type PostJob = {
  id: string;
  kind: string;
  status: JobStatus;
};

export type Approval = {
  by: string;
  at: string;
  override_reason?: string;
};

/** A235: the Figma frames an added post was exported from. */
export type PostFigma = {
  file_name: string;
  url: string;
  frames: string[];
};

export type PostDetail = PostSummary & {
  direction: Direction;
  plan: Plan | null;
  captions: Caption[];
  assets: Asset[];
  job: PostJob | null;
  brand_version: number;
  revision: number;
  allowed_transitions: PostStatus[];
  approval: Approval | null;
  figma?: PostFigma; // only for a post added from Figma
  publish_at?: string; // the time an uploaded post is planned for (A205)
};

export type PostList = {
  items: PostSummary[];
  total: number;
};

export type PostFilters = {
  brand_id?: string;
  status?: PostStatus;
  channel?: Channel;
  format?: Format;
  q?: string; // searches title, topic and captions
  limit: number;
  offset: number;
};

export type PostPatch = {
  title?: string;
};

export type CaptionUpdate = {
  text: string;
};

export type Revision = {
  number: number;
  kind: string;
  summary: string;
  created_by: string;
  created_at: string;
};

export type RevisionCaption = {
  channel: Channel;
  text: string;
};

export type RevisionAsset = {
  id: string;
  mode: string;
  spec: AnySpec;
};

export type RevisionDetail = {
  number: number;
  kind: string;
  summary: string;
  captions: RevisionCaption[];
  assets: RevisionAsset[];
};

export type AssetSpecUpdate = {
  spec?: AnySpec; // edited on-image text and data
  mode?: string; // creative-direction override
  sizes?: Partial<Record<Channel, string>>;
};

export type CheckViolation = {
  rule: string;
  message: string;
};

export type CheckResult = {
  violations: CheckViolation[];
};

export type QuickInstruction = "shorter" | "punchier" | "proof" | "cta" | "less_salesy" | "story";

export type RefineBody = {
  target: "captions" | "caption" | "asset";
  channel?: Channel; // required for "caption"
  asset_id?: string; // required for "asset"
  instruction: string; // 2-1000 characters, or a quick key
  quick?: QuickInstruction;
};

export type RegenerateBody = {
  direction: Direction;
  format?: RequestFormat;
  channels?: Channel[];
};

export type StatusChange = {
  status: PostStatus;
  override_reason?: string;
};

// --- ready-to-post pack -------------------------------------------------------------------------------

export type PackFile = {
  name: string; // "image.png", "slide-01.png", "carousel.pdf", "video.mp4", "video.gif"
  role: "image" | "slide" | "document" | "video" | "gif";
  index: number; // posting order within the channel, from 1
  file: FileRef; // download with file.url + "?download=1"
};

export type ChannelPack = {
  channel: Channel;
  label: string; // "LinkedIn company page", "X", "Instagram"
  caption: string; // the approved caption, fitted to the channel's limits
  approved_caption?: string; // only when the caption had to be shortened to fit
  hashtags: string[]; // read from the caption by code: in order, each once, with the leading "#"
  chars: number;
  limit: number;
  size_key: string;
  width: number;
  height: number;
  files: PackFile[];
  notes: string[];
  zip_url: string; // "/api/posts/<id>/pack.zip?channel=<channel>"
};

export type PostPack = {
  post_id: string;
  title: string;
  format: Format;
  status: PostStatus;
  revision: number;
  approved_at: string;
  approved_by: string;
  channels: ChannelPack[]; // one per chosen channel, in the post's channel order
  zip_url: string; // "/api/posts/<id>/pack.zip"
};

// =========================================================================================================
// Phase 2 (spec/api.md › Phase 2). Mirrors contracts/calendar.py, planning.py, review.py, properties.py,
// memory.py. Dates are "YYYY-MM-DD" in the tenant's time zone; times of day "HH:MM" in that zone.
// =========================================================================================================

// --- calendar ---------------------------------------------------------------------------------------------

export type Weekday = 0 | 1 | 2 | 3 | 4 | 5 | 6; // Monday = 0
export type SlotStatus = "open" | "proposed" | "accepted" | "produced" | "skipped" | "published";
export type SlotOrigin = "cadence" | "manual";
export type IdeaSource = "person" | "agent" | "activity" | "property" | "gap";
export type IdeaStatus = "new" | "shortlisted" | "used" | "dismissed";
export type IdeaPriority = "high" | "normal" | "low";

export type WeeklyRun = {
  enabled: boolean;
  weekday: Weekday;
  time: string; // "HH:MM"
};

export type CalendarSettings = {
  timezone: string | null; // IANA name; null until an admin sets it
  effective_timezone: string; // timezone, else "UTC"
  weekly_run: WeeklyRun;
};

export type CalendarSettingsUpdate = {
  timezone?: string;
  weekly_run?: WeeklyRun;
};

export type Theme = {
  id: string;
  brand_id: string;
  name: string;
  pillar: string | null;
  starts_on: string;
  ends_on: string;
  notes: string;
  created_at: string;
};

export type ThemeCreate = {
  brand_id: string;
  name: string;
  pillar?: string;
  starts_on: string;
  ends_on: string;
  notes?: string;
};

export type ThemeUpdate = {
  name?: string;
  pillar?: string;
  starts_on?: string;
  ends_on?: string;
  notes?: string;
};

export type CadenceRule = {
  id: string;
  brand_id: string;
  channel: Channel;
  weekday: Weekday;
  time: string;
  format: RequestFormat;
  pillar: string | null;
  active: boolean;
};

export type CadenceRuleCreate = {
  brand_id: string;
  channel: Channel;
  weekday: Weekday;
  time: string;
  format: RequestFormat;
  pillar?: string;
};

export type CadenceRuleUpdate = {
  channel?: Channel;
  weekday?: Weekday;
  time?: string;
  format?: RequestFormat;
  pillar?: string;
  active?: boolean;
};

export type CalendarSlot = {
  id: string;
  brand_id: string;
  starts_at: string;
  local_date: string;
  local_time: string;
  channel: Channel;
  format: RequestFormat;
  pillar: string | null;
  origin: SlotOrigin;
  status: SlotStatus;
  theme_id: string | null;
  topic: string | null;
  direction: Direction;
  idea_id: string | null;
  post_id: string | null;
  post_status: PostStatus | null; // the post's status from production on
  batch_id: string | null;
  error?: ErrorInfo; // why production failed for this slot
};

export type SlotList = {
  items: CalendarSlot[];
  total: number;
  timezone: string;
};

/** A230: a post already on a page. post_id set: content0's own publication; else read from the posting service. */
export type PublishedEntry = {
  id: string;
  channel: Channel;
  published_at: string;
  local_date: string;
  local_time: string;
  text: string;
  url?: string | null;
  numbers: Record<string, number>;
  property_id?: string | null;
  item_id?: string | null;
  post_id?: string | null;
  publication_id?: string | null;
  /** A231: only LinkedIn's creation date is known; the post may have gone live later. */
  date_unconfirmed: boolean;
  /** A236: content0 published it and the page no longer lists it. */
  missing: boolean;
};

/** A230: a post scheduled in the posting service outside content0 (read-only). */
export type ExternalScheduled = {
  id: string;
  channel: Channel;
  service: string;
  scheduled_for: string;
  local_date: string;
  local_time: string;
  text: string;
};

/** A235: an uploaded post with a planned time that nobody approved yet, so it will not go out by itself. */
export type PlannedEntry = {
  post_id: string;
  title: string;
  channels: Channel[];
  status: PostStatus;
  publish_at: string;
  local_date: string;
  local_time: string;
};

/** GET /calendar/entries: the slots of a range plus what is on the brand's pages (A230). */
export type CalendarEntries = SlotList & {
  published: PublishedEntry[];
  scheduled_external: ExternalScheduled[];
  planned: PlannedEntry[];
};

/** GET /calendar/lineup (A235): what is scheduled and until when, what waits, and the next free days. */
/** A237: a post whose publication needs a look: it failed, waits, or an earlier version may still go out. */
export type LineupProblem = {
  post_id: string;
  title: string;
  channel: Channel;
  message: string;
};

export type Lineup = {
  scheduled: number;
  scheduled_external: number;
  next_at: string | null;
  last_at: string | null;
  drafts: number;
  in_review: number;
  approved_unscheduled: number;
  free_times: string[];
  problems: LineupProblem[];
};

export type SlotCreate = {
  brand_id: string;
  date: string;
  time: string;
  channel: Channel;
  format: RequestFormat;
  pillar?: string;
  topic?: string;
  idea_id?: string;
};

export type SlotUpdate = {
  format?: RequestFormat;
  pillar?: string;
  topic?: string;
  idea_id?: string;
  post_id?: string;
  direction?: Direction;
};

export type Idea = {
  id: string;
  brand_id: string;
  text: string;
  link: string | null;
  source: IdeaSource;
  source_ref: string | null;
  reason: string;
  priority: IdeaPriority;
  pinned: boolean;
  status: IdeaStatus;
  pillar: string | null;
  format: Format | null;
  post_ids: string[];
  created_by: string;
  created_at: string;
  updated_at: string;
};

export type IdeaCreate = {
  brand_id: string;
  text: string;
  link?: string;
  priority: IdeaPriority;
  pinned: boolean;
  pillar?: string;
  format?: Format;
};

export type IdeaUpdate = {
  text?: string;
  link?: string;
  priority?: IdeaPriority;
  pinned?: boolean;
  status?: IdeaStatus;
  pillar?: string;
  format?: Format;
};

// --- weekly batch and coverage ------------------------------------------------------------------------------

export type BatchStatus = "proposing" | "proposed" | "producing" | "produced" | "failed";
export type ItemDecision = "pending" | "accepted" | "skipped";
export type ItemChoice = "candidate" | "alternative" | "idea" | "custom";
export type ItemState = "open" | "curating" | "producing" | "produced" | "failed" | "skipped";
export type OriginKind = "idea" | "property_item" | "activity" | "strategy" | "knowledge";
export type CurateActionKind = "accept" | "alternative" | "idea" | "rewrite" | "direct" | "skip" | "reset";

export type CoverageCell = {
  pillar: string | null; // null: posts with no pillar
  channel: Channel;
  format: Format;
  count_30: number;
  count_90: number;
  target_30: number;
  target_90: number;
};

export type CoverageGap = {
  pillar: string;
  channel: Channel;
  format: Format;
  window: 30 | 90;
  count: number;
  target: number;
  missing: number;
};

export type CoverageMatrix = {
  brand_id: string;
  as_of: string;
  pillars: string[];
  cells: CoverageCell[];
  gaps: CoverageGap[]; // largest first
};

export type CandidateOrigin = {
  kind: OriginKind;
  id: string | null;
  title: string;
};

export type TopicCandidate = {
  topic: string;
  pillar: string | null;
  why_now: string;
  origin: CandidateOrigin;
  format: Format;
  score: number;
};

export type WeeklyBatchItem = {
  id: string;
  slot_id: string;
  starts_at: string;
  channel: Channel;
  slot_format: RequestFormat;
  candidate: TopicCandidate | null; // null: no candidate was found; the slot stays open
  alternative: TopicCandidate | null;
  decision: ItemDecision;
  choice: ItemChoice | null;
  topic: string | null;
  pillar: string | null;
  format: RequestFormat;
  idea_id: string | null;
  direction: Direction;
  state: ItemState;
  post_id: string | null;
  post_status: PostStatus | null;
  error?: ErrorInfo;
  note?: string;
};

export type BatchSummary = {
  open_slots: number;
  proposed: number;
  unfilled: number;
  pinned_ideas: number;
  sources_used: string[];
  not_connected: string[];
  notes: string[];
};

export type WeeklyBatchSummary = {
  id: string;
  brand_id: string;
  week_start: string; // Monday
  week_end: string; // Sunday
  status: BatchStatus;
  job_id: string | null;
  produce_job_id: string | null;
  counts: Record<string, number>; // by ItemState
  created_at: string;
  updated_at: string;
};

export type WeeklyBatch = WeeklyBatchSummary & {
  summary: BatchSummary | null;
  coverage: CoverageMatrix | null;
  items: WeeklyBatchItem[];
};

export type BatchCreate = {
  brand_id: string;
  week_start?: string;
};

export type BatchStarted = {
  batch_id: string;
  job_id: string;
};

export type CurateAction = {
  action: CurateActionKind;
  idea_id?: string;
  topic?: string;
  direction?: Direction;
  format?: RequestFormat;
};

export type BatchProduce = {
  item_ids?: string[];
};

export type BatchProduced = {
  job_id: string;
  post_ids: string[];
};

// --- review and notifications ---------------------------------------------------------------------------------

export type AnchorKind = "post" | "caption" | "slide";
export type CommentKind = "comment" | "change_request";
export type NotificationKind = "submitted" | "changes_requested" | "approved" | "commented" | "batch_proposed";
export type ReviewQueueStatus = "in_review" | "changes_requested";

export type CommentAnchor = {
  kind: AnchorKind;
  channel?: Channel; // "caption"
  asset_id?: string; // "slide"
  slide_index?: number; // "slide"
};

export type Comment = {
  id: string;
  post_id: string;
  parent_id: string | null;
  kind: CommentKind;
  anchor: CommentAnchor;
  body: string;
  author_sub: string;
  author_name: string;
  revision: number;
  resolved: boolean;
  resolved_by: string | null;
  resolved_at: string | null;
  created_at: string;
};

export type CommentCreate = {
  body: string;
  anchor: CommentAnchor;
  parent_id?: string;
};

export type CommentResolve = {
  resolved: boolean;
};

export type RequestChanges = {
  comment: string;
  anchor: CommentAnchor;
};

export type ReviewQueueItem = PostSummary & {
  author_sub: string;
  author_name: string;
  submitted_at: string | null;
  open_comments: number;
  bulk_approvable: boolean;
};

export type BulkApprove = {
  post_ids: string[];
};

export type BulkSkipped = {
  post_id: string;
  reason: string;
};

export type BulkApproveResult = {
  approved: string[];
  skipped: BulkSkipped[];
};

export type Notification = {
  id: string;
  kind: NotificationKind;
  subject_type: "post" | "weekly_batch";
  subject_id: string;
  title: string;
  body: string;
  actor_name: string;
  read: boolean;
  created_at: string;
};

export type UnreadCount = {
  unread: number;
};

export type MarkRead = {
  ids?: string[];
  all: boolean;
};

export type MarkedRead = {
  marked: number;
};

// --- properties -------------------------------------------------------------------------------------------------

export type PropertyKind = "website" | "blog" | "linkedin" | "x" | "instagram";
export type PropertyStatus = "pending" | "reading" | "ready" | "failed";
export type ItemOrigin = "sitemap" | "feed" | "link" | "paste" | "csv" | "publication" | "export" | "service"; // service: A227
export type CandidateStatus = "new" | "picked" | "dismissed";

export type Property = {
  id: string;
  brand_id: string;
  kind: PropertyKind;
  name: string;
  url: string;
  feed_url: string | null;
  status: PropertyStatus;
  error: string | null;
  last_read_at: string | null;
  last_good_read_at: string | null;
  item_count: number;
  job_id?: string; // a read in progress
  created_at: string;
  service_account?: string | null; // A227: the picked posting-service account a social property is read from
};

export type PropertyCreate = {
  brand_id: string;
  kind: PropertyKind;
  url: string;
  name?: string;
  feed_url?: string;
};

export type PropertyUpdate = {
  name?: string;
  url?: string;
  feed_url?: string;
};

export type PropertyLinks = {
  urls: string[];
};

export type PropertyItem = {
  id: string;
  property_id: string;
  url: string | null;
  title: string;
  published_at: string | null;
  origin: ItemOrigin;
  chars: number;
  preview: string;
  topics: string[];
  pillar: string | null;
  format: Format | null;
  post_ids: string[];
  candidate_count: number;
  metrics?: Record<string, number>; // P4-X: numbers from a LinkedIn page export
};

export type PropertyItemDetail = PropertyItem & {
  text: string;
};

/** A239: the day a post really went out, set by a person. */
export type ItemDate = {
  published_at: string;
};

export type HistoryImport = {
  format: "paste" | "csv";
  text: string;
};

export type ImportLineError = {
  line: number;
  message: string;
};

export type ImportResult = {
  imported: number;
  skipped_duplicates: number;
  errors: ImportLineError[];
};

export type RepurposeRequest = {
  notes?: string;
  allow_video: boolean;
};

export type RepurposeCandidate = {
  id: string;
  item_id: string;
  point: string;
  passage: string; // quoted verbatim from the item
  format: Format;
  slide_points: string[];
  status: CandidateStatus;
  idea_id: string | null;
  post_id: string | null;
  created_at: string;
};

export type CandidatePick = {
  to: "idea" | "post";
  format?: Format;
  channels?: Channel[]; // required for "post"
  direction?: Direction;
};

export type CandidatePicked = {
  candidate: RepurposeCandidate;
  idea_id?: string;
  post_id?: string;
  job_id?: string;
};

export type GapIdeasRequest = {
  brand_id: string;
  max_ideas: number;
};

// --- brand memory (learned notes) --------------------------------------------------------------------------------

export type MemoryKind = "preference" | "what_works";
export type MemoryOrigin = "learned" | "edited";

export type MemoryEvidence = {
  summary: string;
  count: number;
  total: number;
  post_ids: string[];
};

export type MemoryNote = {
  id: string;
  brand_id: string;
  kind: MemoryKind;
  text: string;
  evidence: MemoryEvidence;
  enabled: boolean;
  origin: MemoryOrigin;
  created_at: string;
  updated_at: string;
};

export type MemoryNoteUpdate = {
  text?: string;
  enabled?: boolean;
};

// --- Phase 4: publishing (contracts/publishing.py) ------------------------------------------------------------

export type PublicationStatus = "scheduled" | "ready_to_post" | "publishing" | "published" | "failed" | "cancelled";
export type PostingMode = "by_hand" | "publisher";

export type Publication = {
  id: string;
  post_id: string;
  channel: Channel;
  status: PublicationStatus;
  mode: PostingMode;
  scheduled_at: string | null;
  url: string | null;
  published_at: string | null;
  published_by: string | null;
  attempts: number;
  error: ErrorInfo | null;
  slot_id: string | null;
  service?: string | null; // A224: the posting service this channel goes through ("zernio")
  handed_over: boolean; // the service holds it: scheduled there, goes out even if content0 is down
  missing_since?: string; // A236: not on the page when it was last read (deleted there?)
};

/** A237: something the post itself does not show: an earlier version still on Zernio's schedule, or already out. */
export type PublicationNotice = {
  channel: Channel;
  message: string;
  url: string | null;
  removable: boolean; // content0 cannot look there: a person may say they deleted it in Zernio
};

export type PublishingState = {
  post_id: string;
  post_status: PostStatus;
  publisher: ConnState;
  publisher_channels: Channel[]; // where "Publish now" can post (LinkedIn pages); empty when none
  publications: Publication[];
  suggested_at: string | null;
  warnings: string[];
  notices: PublicationNotice[];
};

export type ScheduleRequest = {
  at: string;
  channels?: Channel[];
};

export type ApproveAndSchedule = {
  at: string;
};

export type MarkPublished = {
  url: string;
  published_at?: string;
};

export type DueItem = {
  publication_id: string;
  post_id: string;
  title: string;
  brand_id: string;
  brand_name: string;
  channel: Channel;
  status: PublicationStatus;
  scheduled_at: string | null;
  thumbnail?: FileRef;
};

export type DueToday = {
  date: string;
  items: DueItem[];
  unscheduled: number;
};

export type ChannelAccount = {
  brand_id: string;
  channel: Channel;
  handle: string;
  page_url: string;
  mode: PostingMode;
  service?: string | null; // A229: the posting-service account picked for this channel
  account_id?: string | null;
  account_name: string;
  account_kind?: string | null;
  account_state?: string | null; // connected | needs_reconnect | error
  account_reason?: string | null;
};

export type ChannelAccountUpdate = {
  handle?: string;
  page_url?: string;
  mode?: PostingMode;
};

// --- Phase 4: performance (contracts/performance.py) ----------------------------------------------------------

export type MetricOrigin = "typed" | "csv" | "source";
export type InsightDimension = "format" | "theme" | "visual" | "motion" | "channel";

export type MetricEntry = {
  channel: Channel;
  impressions?: number;
  reactions?: number;
  comments?: number;
  shares?: number;
  clicks?: number;
  saves?: number;
  follows?: number;
};

export type MetricSnapshot = {
  id: string;
  publication_id: string;
  post_id: string;
  channel: Channel;
  captured_at: string;
  origin: MetricOrigin;
  impressions: number | null;
  reactions: number | null;
  comments: number | null;
  shares: number | null;
  clicks: number | null;
  saves: number | null;
  follows?: number | null;
  entered_by: string | null;
};

export type ChannelMetrics = {
  channel: Channel;
  publication_id: string;
  url: string | null;
  latest: MetricSnapshot | null;
  history: MetricSnapshot[];
};

export type PostMetrics = {
  post_id: string;
  channels: ChannelMetrics[];
};

export type CsvImport = {
  text: string;
};

export type CsvRowError = {
  line: number;
  message: string;
};

export type CsvImportResult = {
  imported: number;
  errors: CsvRowError[];
};

export type ChannelTotals = {
  channel: Channel;
  posts: number;
  impressions: number;
  engagements: number; // reactions + comments + shares + saves
  clicks: number;
  engagement_rate: number | null;
};

export type WeekPoint = {
  week_start: string;
  posts: number;
  impressions: number;
  engagements: number;
};

export type TopPost = {
  post_id: string;
  title: string;
  channel: Channel;
  format: Format;
  url: string | null;
  impressions: number;
  engagements: number;
  engagement_rate: number | null;
};

export type Insight = {
  dimension: InsightDimension;
  text: string;
  evidence: string;
  post_ids: string[];
};

export type PerformanceSummary = {
  brand_id: string | null;
  days: number;
  published: number;
  with_numbers: number;
  totals: ChannelTotals[];
  weeks: WeekPoint[];
  top_posts: TopPost[];
  insights: Insight[];
  source: ConnState;
};

// --- Phase 4 (P4-X): LinkedIn page analytics export -------------------------------------------------------------

export type LinkedInExportResult = {
  property_id: string;
  imported: number;
  updated: number;
  /** A231: posts moved to the day they really went live. */
  dates_fixed: number;
  errors: ImportLineError[];
  columns_found: string[];
  columns_ignored: string[];
};

// --- A222-A229: the posting service (contracts/posting.py) ------------------------------------------------------

export type ServiceSource = "brand" | "tenant" | "deployment" | "none";
export type ServiceChannelState = "not_connected" | "connected" | "needs_reconnect" | "error";

export type PostingKeyUpdate = {
  service: "zernio";
  api_key: string;
  brand_id?: string | null; // a brand's own key; default: the tenant's
};

export type PostingServiceState = {
  service: "zernio";
  label: string; // "Zernio"
  state: "connected" | "not_connected" | "error";
  source: ServiceSource;
  key_hint: string; // the key's last 4 characters, or ""
  reason: string;
  webhook_url: string | null;
  webhook_registered: boolean;
  brand_overrides: string[];
};

export type ServiceAccountView = {
  id: string;
  channel: Channel | null; // null: a platform content0 does not post to
  platform: string;
  name: string;
  handle: string;
  url: string;
  kind: string; // organization | personal | profile
  state: "connected" | "needs_reconnect" | "error";
  reason: string | null;
  followers: number | null;
  pickable: boolean; // a LinkedIn personal profile cannot be the company page
  note: string | null;
};

export type ChannelConnection = {
  channel: Channel;
  state: ServiceChannelState;
  account_id: string | null;
  account_name: string;
  account_kind: string | null;
  reason: string | null;
};

export type BrandPosting = {
  brand_id: string;
  service: PostingServiceState;
  accounts: ServiceAccountView[];
  channels: ChannelConnection[]; // linkedin, x, instagram
  accounts_error?: string | null;
};

export type ConnectLinkRequest = {
  brand_id: string;
  channel: Channel;
  reconnect: boolean;
};

export type ConnectLink = {
  url: string;
};

export type PickAccount = {
  account_id?: string | null; // null: post this channel by hand again
};

export type ServiceReadResult = {
  property_id: string;
  imported: number;
  updated: number;
  numbers: number;
  account_name: string;
  scheduled: number; // A230: posts scheduled on the page outside content0
  missing: number; // A236: posts content0 published that the page no longer lists
};

export type UpcomingItem = {
  publication_id: string;
  post_id: string;
  title: string;
  brand_id: string;
  channel: Channel;
  status: PublicationStatus;
  scheduled_at: string;
  service: string | null; // "zernio" when handed over
  handed_over: boolean;
};

// --- premade posts from Figma (A232, A234, A235) -----------------------------------------------------------

export type FigmaTokenUpdate = {
  token: string;
};

export type FigmaConnection = {
  state: "connected" | "not_connected" | "unavailable";
  source: "tenant" | "zer0" | "deployment" | "none"; // where the token in use comes from
  account: string;
  token_hint: string; // the pasted token's last 4 characters
  reason: string;
};

export type FigmaPage = {
  id: string;
  name: string;
};

export type FigmaFramePost = {
  id: string;
  title: string;
  status: PostStatus;
};

export type FigmaFrame = {
  id: string;
  name: string;
  section?: string;
  width: number;
  height: number;
  post_like: boolean; // its size is one a social post has
  thumbnail?: FileRef;
  post?: FigmaFramePost; // already added as this post
};

export type FigmaFileView = {
  id: string;
  brand_id: string;
  name: string;
  url: string;
  page_id: string | null;
  pages: FigmaPage[];
  frames: FigmaFrame[];
  read_at: string;
};

export type FigmaPosts = {
  connection: FigmaConnection;
  files: FigmaFileView[];
};

export type FigmaFileAdd = {
  brand_id: string;
  url: string;
};

export type FigmaFileRead = {
  page_id?: string;
};

export type FigmaPostImport = {
  node_ids: string[]; // several frames: one carousel
  title: string;
  caption: string;
  channels: Channel[];
  publish_at?: string;
};

export type FigmaImport = {
  file_id: string;
  posts: FigmaPostImport[];
};

export type FigmaImported = {
  node_ids: string[];
  title: string;
  post_id?: string;
  error?: string;
};

export type FigmaImportResult = {
  results: FigmaImported[];
};
