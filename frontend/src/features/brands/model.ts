// Pure helpers for the brand editors: the neutral starting values, the option lists of the schema, JSON
// pointers, provenance grouping, contrast, and the draft a person edits before saving a version.
//
// The neutral defaults mirror `src/content0/design/defaults.py` (structure only: no colour, no family).
// The API has no route that returns them, so "Set up by hand" builds them here.
import type {
  Align,
  AnatomyPart,
  BrandProfile,
  Channel,
  ColorRole,
  ColorRule,
  DesignSystem,
  Flow,
  PreflightRule,
  Proposal,
  ProvenanceEntry,
  ProvenanceMap,
  Region,
  Slot,
  TextCase,
  TextRole,
  TextRoleName,
  VisualType,
} from "../../api/types";

export const COLOR_ROLES: ColorRole[] = [
  "ground",
  "text",
  "highlight",
  "muted_text",
  "line",
  "on_highlight",
  "card_ground",
  "card_border",
  "neutral_mark",
  "empty_mark",
  "positive_mark",
  "negative_mark",
  "pending_mark",
];
export const REQUIRED_COLOR_ROLES: ColorRole[] = ["ground", "text", "highlight"];
export const TEXT_ROLES: TextRoleName[] = [
  "headline",
  "label",
  "body",
  "footer",
  "caption",
  "hero_number",
  "stat_number",
  "step_number",
  "axis",
  "quote",
];
export const REQUIRED_TEXT_ROLES: TextRoleName[] = ["headline", "label", "body", "footer"];
export const ANATOMY_PARTS: AnatomyPart[] = ["logo", "series_label", "headline", "subhead", "hero_visual", "cta", "footer", "page_indicator"];
export const SLOTS: Slot[] = ["top", "upper", "middle", "lower", "bottom"];
export const ALIGNS: Align[] = ["left", "center", "right"];
export const FLOWS: Flow[] = ["stack", "split"];
export const CHANNELS: Channel[] = ["linkedin", "x", "instagram"];
export const TEXT_CASES: TextCase[] = ["as_given", "sentence", "upper", "title"];
export const VISUAL_TYPES: VisualType[] = ["hero_number", "stat_rows", "compare_bars", "ranked_bars", "steps", "quote"];
export const PREFLIGHT_RULES: PreflightRule[] = [
  "canvas_size",
  "safe_margin",
  "fonts",
  "logo",
  "color_mode",
  "approved_colors",
  "contrast",
  "numbers_match",
  "source_footer",
  "question_marks",
  "max_words",
  "anatomy",
  "headline",
  "text_fits",
  "mark_share",
  "effects",
  "text_case",
  "label_not_tagline",
  "visual_allowed",
  "render_clean",
  "motion",
];

/** "muted_text" -> "Muted text". */
export function words(key: string): string {
  const text = key.replace(/[_-]+/g, " ").trim();
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : key;
}

export const CHANNEL_LABELS: Record<Channel, string> = { linkedin: "LinkedIn", x: "X", instagram: "Instagram" };

// --- visual options (mirrors VISUAL_OPTIONS of design/defaults.py) ---------------------------------------

export type OptionSpec =
  | { kind: "number"; fallback: number; min: number; max: number }
  | { kind: "choice"; fallback: string; choices: string[] }
  | { kind: "flag"; fallback: boolean }
  | { kind: "role"; fallback: ColorRole }
  | { kind: "roles"; fallback: ColorRole[] };

const num = (fallback: number, min: number, max: number): OptionSpec => ({ kind: "number", fallback, min, max });
const choice = (fallback: string, choices: string[]): OptionSpec => ({ kind: "choice", fallback, choices });
const flag = (fallback: boolean): OptionSpec => ({ kind: "flag", fallback });

export const VISUAL_OPTIONS: Record<VisualType, Record<string, OptionSpec>> = {
  hero_number: { caption_lines: num(1, 0, 3) },
  stat_rows: { min_rows: num(2, 1, 6), max_rows: num(3, 1, 6), dots: num(5, 3, 10) },
  compare_bars: {
    card: flag(true),
    labels: choice("above", ["above", "below"]),
    axis: choice("below", ["below", "none"]),
    changed_roles: { kind: "roles", fallback: ["positive_mark", "highlight"] },
    unchanged_role: { kind: "role", fallback: "neutral_mark" },
    dashed_arrow_if_moved: flag(true),
  },
  ranked_bars: { min_bars: num(3, 2, 12), max_bars: num(6, 2, 12), sort: choice("desc", ["desc", "asc", "as_given"]), highlight_key: flag(true) },
  steps: { min_steps: num(2, 1, 10), max_steps: num(5, 1, 10), numbered: flag(true), rule_between: flag(true) },
  quote: { attribution: flag(true) },
};

const VISUAL_WHEN: Record<VisualType, string> = {
  hero_number: "One number carries the whole point.",
  stat_rows: "Two or three figures that belong together.",
  compare_bars: "A before and an after, or two values compared.",
  ranked_bars: "Several values ranked against each other.",
  steps: "A short sequence of steps.",
  quote: "A sentence worth quoting, with no numbers.",
};

export function visualOptionDefaults(type: VisualType): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  for (const [name, spec] of Object.entries(VISUAL_OPTIONS[type])) {
    result[name] = Array.isArray(spec.fallback) ? [...spec.fallback] : spec.fallback;
  }
  return result;
}

export function defaultAllowedVisual(type: VisualType) {
  return { type, when: VISUAL_WHEN[type], options: visualOptionDefaults(type) };
}

// --- neutral defaults ---------------------------------------------------------------------------------

export function defaultProfile(name: string): BrandProfile {
  return {
    name,
    tagline: null,
    summary: "",
    language: "en",
    voice: { description: "", traits: [], do: [], dont: [] },
    audience: [],
    offerings: [],
    pillars: [],
    series: [],
    channels: [],
    example_posts: [],
    hashtags: { always: [], never: [], max_per_post: 5 },
    logo_rules: [],
    goals: [],
  };
}

export function emptyRegion(part: AnatomyPart): Region {
  return {
    part,
    slot: "middle",
    align: "left",
    required: false,
    text_role: null,
    height_ratio: null,
    min_height_px: null,
    clear_space_ratio: null,
    forbid_tagline: null,
    max_lines: null,
    highlight: null,
    template: null,
    missing_text: null,
  };
}

export function defaultTextRole(family: string, weight = 400): TextRole {
  return { family, weight, style: "normal", tracking_em: 0, case: "as_given", size: { start: 0.03, min: 0.022 }, line_height: 1.3, max_lines: 3 };
}

const DEFAULT_TEXT_ROLES: [TextRoleName, number, TextCase, number, number, number, number, number][] = [
  ["headline", 700, "as_given", 0, 0.085, 0.045, 1.1, 3],
  ["label", 600, "upper", 0.08, 0.024, 0.018, 1.2, 1],
  ["body", 400, "as_given", 0, 0.03, 0.022, 1.35, 4],
  ["footer", 400, "as_given", 0, 0.02, 0.016, 1.3, 2],
  ["caption", 400, "as_given", 0, 0.026, 0.02, 1.3, 2],
];

const DEFAULT_SIZES: [string, string, Channel, number, number, Flow, boolean][] = [
  ["linkedin_portrait", "LinkedIn portrait", "linkedin", 1080, 1350, "stack", true],
  ["linkedin_square", "LinkedIn square", "linkedin", 1080, 1080, "stack", false],
  ["linkedin_landscape", "LinkedIn landscape", "linkedin", 1200, 627, "split", false],
  ["instagram_feed", "Instagram feed", "instagram", 1080, 1350, "stack", true],
  ["instagram_story", "Instagram story", "instagram", 1080, 1920, "stack", false],
  ["x_landscape", "X landscape", "x", 1600, 900, "split", true],
];

const OFF_BY_DEFAULT: PreflightRule[] = ["label_not_tagline", "question_marks", "max_words", "source_footer", "text_case"];

export function defaultDesignSystem(): DesignSystem {
  const text_roles: Partial<Record<TextRoleName, TextRole>> = {};
  for (const [role, weight, textCase, tracking, start, min, lineHeight, maxLines] of DEFAULT_TEXT_ROLES) {
    text_roles[role] = { family: "", weight, style: "normal", tracking_em: tracking, case: textCase, size: { start, min }, line_height: lineHeight, max_lines: maxLines };
  }
  return {
    schema_version: 1,
    palette: [],
    modes: {},
    default_mode: null,
    color_rules: [],
    effects: { gradients: false, shadows: false, outlines: false, photos: false },
    shapes: { card: { border_width_px: 1, radius_px: 0 }, rule_width_px: 1, bar_radius_px: 0, dot: { shape: "circle", size_ratio: 0.022 } },
    fonts: { families: [], on_missing: "fail", fallback_family: null },
    text_roles,
    sizes: DEFAULT_SIZES.map(([key, label, channel, width, height, flow, default_for_channel]) => ({ key, label, channel, width, height, flow, default_for_channel })),
    default_size: "linkedin_portrait",
    margins: { safe_px: 48, gutter_px: 24 },
    anatomy: {
      regions: [
        { ...emptyRegion("logo"), slot: "top", align: "center", required: true, height_ratio: 0.05, min_height_px: 24, clear_space_ratio: 0.5 },
        { ...emptyRegion("series_label"), slot: "top", align: "center", text_role: "label", forbid_tagline: true },
        { ...emptyRegion("headline"), slot: "upper", required: true, text_role: "headline", max_lines: 3, highlight: { min: 0, max: 1, role: "highlight" } },
        { ...emptyRegion("hero_visual"), slot: "middle", required: true },
        { ...emptyRegion("footer"), slot: "bottom", align: "center", text_role: "footer", template: "Source: {source} · Data: {basis}", missing_text: "Source: [source not provided]" },
      ],
      carousel: { page_indicator: false },
    },
    visuals: { allowed: VISUAL_TYPES.map(defaultAllowedVisual), rules: { chart_when_numbers: true, only_numbers_from_copy: true, max_hero_visuals: 1 } },
    copy_rules: {
      max_words: null,
      max_words_parts: ["headline", "hero_visual"],
      forbid_question_marks: false,
      case: "as_given",
      one_idea: true,
      never_add_claims: true,
      numbers_verbatim: true,
      forbidden_words: [],
    },
    preflight: PREFLIGHT_RULES.filter((rule) => !OFF_BY_DEFAULT.includes(rule)).map((rule) => ({ rule, severity: rule === "contrast" ? "warn" : "fail", params: {} })),
    process: { design_options: 1, ask_mode: false, design_note: true },
  };
}

// --- small utilities ----------------------------------------------------------------------------------

/** A changed deep copy: `edit(value, (copy) => { copy.a.b = 1; })`. */
export function edit<T>(value: T, change: (copy: T) => void): T {
  const copy = structuredClone(value);
  change(copy);
  return copy;
}

export function same(a: unknown, b: unknown): boolean {
  return canonical(a) === canonical(b);
}

function canonical(value: unknown): string {
  return JSON.stringify(value, (_key, item: unknown) => {
    if (item && typeof item === "object" && !Array.isArray(item)) {
      const sorted: Record<string, unknown> = {};
      for (const key of Object.keys(item as Record<string, unknown>).sort()) sorted[key] = (item as Record<string, unknown>)[key];
      return sorted;
    }
    return item;
  }) ?? "null";
}

/** A token for a palette colour made from its name: "Deep Blue" -> "deep-blue", unique among `taken`. */
export function tokenFor(name: string, taken: string[]): string {
  const base = name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 36) || "colour";
  let token = base;
  for (let n = 2; taken.includes(token); n += 1) token = `${base}-${n}`;
  return token;
}

export function keyFor(label: string, taken: string[]): string {
  const base = label.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 36) || "item";
  let key = base;
  for (let n = 2; taken.includes(key); n += 1) key = `${base}_${n}`;
  return key;
}

export function isHex(value: string): boolean {
  return /^#[0-9A-Fa-f]{6}$/.test(value);
}

function luminance(hex: string): number {
  const channel = (offset: number) => {
    const value = parseInt(hex.slice(offset, offset + 2), 16) / 255;
    return value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5);
}

/** WCAG contrast ratio of two "#RRGGBB" colours, or null when either is not a colour. */
export function contrast(a: string | undefined, b: string | undefined): number | null {
  if (!a || !b || !isHex(a) || !isHex(b)) return null;
  const [light, dark] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (light + 0.05) / (dark + 0.05);
}

export function hexOf(design: DesignSystem, token: string | undefined): string | undefined {
  if (!token) return undefined;
  return design.palette.find((color) => color.token === token)?.hex;
}

/** The ground colour a logo for this ground sits on: the ground role of the first mode that uses it. */
export function groundColor(design: DesignSystem | null, ground: "light" | "dark"): string | undefined {
  if (!design) return undefined;
  for (const mode of Object.values(design.modes)) {
    if (mode.logo_ground === ground) {
      const hex = hexOf(design, mode.roles.ground);
      if (hex && isHex(hex)) return hex;
    }
  }
  return undefined;
}

/** Every family the design system names: the allowed list, the fallback and each text role's family. */
export function namedFamilies(design: DesignSystem): string[] {
  const names = [...design.fonts.families];
  for (const role of Object.values(design.text_roles)) if (role?.family) names.push(role.family);
  return [...new Set(names.map((name) => name.trim()).filter(Boolean))];
}

export function describeColorRule(rule: ColorRule): string {
  const roles = (list: string[]) => list.map(words).join(", ");
  switch (rule.kind) {
    case "roles_only_on":
      return `${roles(rule.roles)} only on: ${rule.parts.join(", ") || "nothing"}`;
    case "max_area_share":
      return `${roles(rule.roles)} cover at most ${Math.round(rule.max_share * 100)}% of the image`;
    case "text_color_min_role":
      return `${roles(rule.text_roles)} text is at least as strong as ${words(rule.role)}${rule.modes.length ? ` in ${rule.modes.join(", ")}` : ""}`;
    case "text_on_role":
      return `Text on ${words(rule.on)} uses ${words(rule.use)}`;
  }
}

// --- JSON pointers ------------------------------------------------------------------------------------

function tokens(pointer: string): string[] {
  return pointer
    .split("/")
    .slice(1)
    .map((token) => token.replace(/~1/g, "/").replace(/~0/g, "~"));
}

export type BrandDocument = { profile: BrandProfile; design_system: DesignSystem };

export function getPointer(document: unknown, pointer: string): unknown {
  let current: unknown = document;
  for (const token of tokens(pointer)) {
    if (Array.isArray(current)) current = current[Number(token)];
    else if (current && typeof current === "object") current = (current as Record<string, unknown>)[token];
    else return undefined;
  }
  return current;
}

/** A copy of `document` with `value` at `pointer`. `undefined` removes the key or the list item. */
export function setPointer<T>(document: T, pointer: string, value: unknown): T {
  const copy = structuredClone(document);
  const path = tokens(pointer);
  const last = path.pop();
  if (last === undefined) return copy;
  let current: unknown = copy;
  for (const token of path) {
    if (Array.isArray(current)) current = current[Number(token)];
    else if (current && typeof current === "object") current = (current as Record<string, unknown>)[token];
    else return copy;
  }
  if (Array.isArray(current)) {
    const index = Number(last);
    if (value === undefined) current.splice(index, 1);
    else if (index >= current.length) current.push(value);
    else current[index] = value;
  } else if (current && typeof current === "object") {
    if (value === undefined) delete (current as Record<string, unknown>)[last];
    else (current as Record<string, unknown>)[last] = value;
  }
  return copy;
}

// --- provenance ---------------------------------------------------------------------------------------

export type ChipStatus = "source" | "inferred" | "default" | "manual";
export type GroupProvenance = { status: ChipStatus; quotes: ProvenanceEntry[] };

/**
 * The origin of a group of fields. `prefixes` are JSON pointers ("/profile/voice", "/design_system/palette");
 * every provenance entry at or under one of them counts. A group the person changed since it was loaded
 * reads "Edited" whatever the entries say.
 */
export function groupProvenance(provenance: ProvenanceMap, prefixes: string[], edited: boolean): GroupProvenance {
  const entries = Object.entries(provenance)
    .filter(([pointer]) => prefixes.some((prefix) => pointer === prefix || pointer.startsWith(`${prefix}/`)))
    .map(([, entry]) => entry);
  const quotes = entries.filter((entry) => entry.status === "source" && entry.quote);
  if (edited) return { status: "manual", quotes };
  if (entries.some((entry) => entry.status === "source")) return { status: "source", quotes };
  if (entries.some((entry) => entry.status === "manual")) return { status: "manual", quotes };
  if (entries.some((entry) => entry.status === "inferred")) return { status: "inferred", quotes };
  return { status: "default", quotes };
}

// --- the draft ----------------------------------------------------------------------------------------

export type Draft = {
  profile: BrandProfile;
  design: DesignSystem;
  /** What the person started from: the proposal, the saved version or the neutral defaults. */
  base: BrandDocument;
  provenance: ProvenanceMap;
  origin: "default" | "proposal" | "version";
  proposalId?: string;
  /** Sentences from the sources the schema does not cover (from the proposal). */
  unmapped?: string[];
};

export function makeDraft(profile: BrandProfile, design: DesignSystem, provenance: ProvenanceMap, origin: Draft["origin"], proposalId?: string): Draft {
  return {
    profile: structuredClone(profile),
    design: structuredClone(design),
    base: { profile: structuredClone(profile), design_system: structuredClone(design) },
    provenance,
    origin,
    proposalId,
  };
}

export function proposalDraft(proposal: Proposal): Draft {
  return { ...makeDraft(proposal.profile, proposal.design_system, proposal.provenance, "proposal", proposal.id), unmapped: proposal.unmapped };
}

export function defaultDraft(name: string): Draft {
  return makeDraft(defaultProfile(name), defaultDesignSystem(), {}, "default");
}

export function draftDocument(draft: Draft): BrandDocument {
  return { profile: draft.profile, design_system: draft.design };
}

/** True when any of the groups at `prefixes` differs from what the draft started from. */
export function editedSince(draft: Draft, prefixes: string[]): boolean {
  const now = draftDocument(draft);
  return prefixes.some((prefix) => !same(getPointer(now, prefix), getPointer(draft.base, prefix)));
}

export function draftChanged(draft: Draft): boolean {
  return !same(draftDocument(draft), draft.base);
}

/** The values as the API wants them: empty optional strings become null, numbers are finite. */
export function cleanProfile(profile: BrandProfile): BrandProfile {
  return edit(profile, (copy) => {
    copy.name = copy.name.trim();
    copy.tagline = copy.tagline && copy.tagline.trim() ? copy.tagline.trim() : null;
  });
}

export function cleanDesign(design: DesignSystem): DesignSystem {
  return edit(design, (copy) => {
    copy.fonts.fallback_family = copy.fonts.fallback_family && copy.fonts.fallback_family.trim() ? copy.fonts.fallback_family.trim() : null;
    copy.fonts.families = copy.fonts.families.map((family) => family.trim()).filter(Boolean);
    if (copy.default_mode !== null && !(copy.default_mode in copy.modes)) copy.default_mode = Object.keys(copy.modes)[0] ?? null;
    for (const mode of Object.values(copy.modes)) {
      for (const role of COLOR_ROLES) if (!mode.roles[role]) delete mode.roles[role];
    }
  });
}

const DRAFT_PREFIX = "content0.brandDraft.";

export type StoredDraft = { draft: Draft | null; step?: number; jobId?: string | null };

export function readStoredDraft(brandId: string): StoredDraft | null {
  try {
    const raw = window.localStorage.getItem(DRAFT_PREFIX + brandId);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredDraft;
    if (!parsed || typeof parsed !== "object") return null;
    const draft = parsed.draft;
    if (draft && !(draft.profile && draft.design && draft.base && draft.provenance)) return { ...parsed, draft: null };
    return parsed;
  } catch {
    return null;
  }
}

export function writeStoredDraft(brandId: string, stored: StoredDraft | null): void {
  try {
    if (stored) window.localStorage.setItem(DRAFT_PREFIX + brandId, JSON.stringify(stored));
    else window.localStorage.removeItem(DRAFT_PREFIX + brandId);
  } catch {
    // storage unavailable: the draft lasts for this page only
  }
}

export function formatBytes(chars: number): string {
  if (chars < 1000) return `${chars} characters`;
  return `${(chars / 1000).toFixed(chars < 10_000 ? 1 : 0)}k characters`;
}

export function formatWhen(iso: string): string {
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
