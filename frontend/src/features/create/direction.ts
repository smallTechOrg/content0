// The creative-direction form state and its translation to the API's `Direction`.
import type { Channel, DesignSystem, Direction, Reference, RequestFormat, Size } from "../../api/types";

export type DirectionForm = {
  angle: string;
  notes: string;
  visual_type: string; // "" = auto
  mode: string; // "" = auto (not allowed when the design system says to ask)
  sizes: Partial<Record<Channel, string>>; // "" or missing = the channel's default
  slide_count: string;
  duration_s: string;
  series_label: string;
  source: string;
  basis: string;
  references: Reference[]; // added in this session
  kept_reference_ids: string[]; // already attached to the post (regenerate)
};

export const SLIDES_MIN = 3;
export const SLIDES_MAX = 10;
export const DURATION_MIN = 6;
export const DURATION_MAX = 20;

export function emptyDirection(): DirectionForm {
  return {
    angle: "",
    notes: "",
    visual_type: "",
    mode: "",
    sizes: {},
    slide_count: "",
    duration_s: "",
    series_label: "",
    source: "",
    basis: "",
    references: [],
    kept_reference_ids: [],
  };
}

export function directionToForm(direction: Direction): DirectionForm {
  return {
    angle: direction.angle ?? "",
    notes: direction.notes ?? "",
    visual_type: direction.visual_type ?? "",
    mode: direction.mode ?? "",
    sizes: { ...(direction.sizes ?? {}) },
    slide_count: direction.slide_count ? String(direction.slide_count) : "",
    duration_s: direction.duration_s ? String(direction.duration_s) : "",
    series_label: direction.series_label ?? "",
    source: direction.source ?? "",
    basis: direction.basis ?? "",
    references: [],
    kept_reference_ids: [...(direction.reference_ids ?? [])],
  };
}

/** Only what was filled in: the server reads a missing field as "the agent decides". */
export function formToDirection(form: DirectionForm, channels: Channel[], format: RequestFormat): Direction {
  const direction: Direction = {};
  const text = (value: string) => value.trim();
  if (text(form.angle)) direction.angle = text(form.angle);
  if (text(form.notes)) direction.notes = text(form.notes);
  if (form.visual_type) direction.visual_type = form.visual_type;
  if (form.mode) direction.mode = form.mode;
  const sizes: Partial<Record<Channel, string>> = {};
  for (const channel of channels) {
    const key = form.sizes[channel];
    if (key) sizes[channel] = key;
  }
  if (Object.keys(sizes).length > 0) direction.sizes = sizes;
  if (format === "carousel" && form.slide_count) direction.slide_count = Number(form.slide_count);
  if (format === "video" && form.duration_s) direction.duration_s = Number(form.duration_s);
  if (text(form.series_label)) direction.series_label = text(form.series_label);
  if (text(form.source)) direction.source = text(form.source);
  if (text(form.basis)) direction.basis = text(form.basis);
  const ids = [...form.kept_reference_ids, ...form.references.map((reference) => reference.id)];
  if (ids.length > 0) direction.reference_ids = [...new Set(ids)];
  return direction;
}

/** What stops the form from being sent, as sentences. */
export function directionProblems(form: DirectionForm, design: DesignSystem | null, format: RequestFormat): string[] {
  const problems: string[] = [];
  if (design?.process.ask_mode && !form.mode) problems.push("Choose a mode: this brand asks for it on every post.");
  if (format === "carousel" && form.slide_count) {
    const count = Number(form.slide_count);
    if (!Number.isInteger(count) || count < SLIDES_MIN || count > SLIDES_MAX) problems.push(`Slides must be a whole number from ${SLIDES_MIN} to ${SLIDES_MAX}.`);
  }
  if (format === "video" && form.duration_s) {
    const seconds = Number(form.duration_s);
    if (!Number.isInteger(seconds) || seconds < DURATION_MIN || seconds > DURATION_MAX) {
      problems.push(`Length must be a whole number of seconds from ${DURATION_MIN} to ${DURATION_MAX}.`);
    }
  }
  return problems;
}

export function defaultSizeFor(design: DesignSystem, channel: Channel): Size | undefined {
  return (
    design.sizes.find((size) => size.channel === channel && size.default_for_channel) ??
    design.sizes.find((size) => size.channel === channel) ??
    design.sizes.find((size) => size.key === design.default_size) ??
    design.sizes[0]
  );
}

const VISUAL_NAMES: Record<string, string> = {
  hero_number: "One big number",
  stat_rows: "Rows of numbers",
  compare_bars: "Two bars compared",
  ranked_bars: "Ranked bars",
  steps: "Steps",
  quote: "Quote",
};

export function visualName(type: string): string {
  return VISUAL_NAMES[type] ?? type.replace(/_/g, " ");
}
