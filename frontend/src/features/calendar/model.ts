// Dates, labels and the shown status of a slot (slice P2-F). Dates are "YYYY-MM-DD" strings in the tenant's
// time zone (spec/api.md › Phase 2); arithmetic runs on UTC midnights so no local offset can shift a day.
import type { CalendarSlot, IdeaPriority, IdeaSource, IdeaStatus, ItemState, OriginKind, PostStatus, Weekday } from "../../api/types";
import type { BadgeTone } from "../../ui";

export const WEEKDAYS: { key: Weekday; short: string; long: string }[] = [
  { key: 0, short: "Mon", long: "Monday" },
  { key: 1, short: "Tue", long: "Tuesday" },
  { key: 2, short: "Wed", long: "Wednesday" },
  { key: 3, short: "Thu", long: "Thursday" },
  { key: 4, short: "Fri", long: "Friday" },
  { key: 5, short: "Sat", long: "Saturday" },
  { key: 6, short: "Sun", long: "Sunday" },
];

export function weekdayName(day: Weekday): string {
  return WEEKDAYS[day]?.long ?? String(day);
}

// --- dates ------------------------------------------------------------------------------------------------

const DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

export function isDate(value: string | null | undefined): value is string {
  return Boolean(value && DATE_RE.test(value) && !Number.isNaN(parse(value).getTime()));
}

function parse(date: string): Date {
  const [y, m, d] = date.split("-").map(Number);
  return new Date(Date.UTC(y ?? 1970, (m ?? 1) - 1, d ?? 1));
}

function format(date: Date): string {
  return date.toISOString().slice(0, 10);
}

export function addDays(date: string, days: number): string {
  const value = parse(date);
  value.setUTCDate(value.getUTCDate() + days);
  return format(value);
}

/** Monday = 0 … Sunday = 6. */
export function weekdayOf(date: string): Weekday {
  return ((parse(date).getUTCDay() + 6) % 7) as Weekday;
}

export function mondayOf(date: string): string {
  return addDays(date, -weekdayOf(date));
}

export function firstOfMonth(date: string): string {
  return `${date.slice(0, 7)}-01`;
}

export function addMonths(date: string, months: number): string {
  const value = parse(firstOfMonth(date));
  value.setUTCMonth(value.getUTCMonth() + months);
  return format(value);
}

export function lastOfMonth(date: string): string {
  return addDays(addMonths(date, 1), -1);
}

/** Every date from `from` to `to`, both included. */
export function daysBetween(from: string, to: string): string[] {
  const days: string[] = [];
  for (let day = from; day <= to && days.length < 400; day = addDays(day, 1)) days.push(day);
  return days;
}

/** Today in a time zone; the browser's own date when the zone is unknown. */
export function todayIn(timeZone: string): string {
  try {
    const parts = new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).formatToParts(new Date());
    const get = (type: string) => parts.find((part) => part.type === type)?.value ?? "";
    const value = `${get("year")}-${get("month")}-${get("day")}`;
    if (isDate(value)) return value;
  } catch {
    // an unknown zone: fall through
  }
  const now = new Date();
  return format(new Date(Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())));
}

export function browserTimeZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  } catch {
    return "UTC";
  }
}

export function knownTimeZones(): string[] {
  const intl = Intl as unknown as { supportedValuesOf?: (key: string) => string[] };
  try {
    return intl.supportedValuesOf ? intl.supportedValuesOf("timeZone") : [];
  } catch {
    return [];
  }
}

/** "Mon 21 Dec" */
export function dayLabel(date: string, withYear = false): string {
  return parse(date).toLocaleDateString(undefined, {
    timeZone: "UTC",
    weekday: "short",
    day: "numeric",
    month: "short",
    ...(withYear ? { year: "numeric" } : {}),
  });
}

/** "December 2026" */
export function monthLabel(date: string): string {
  return parse(date).toLocaleDateString(undefined, { timeZone: "UTC", month: "long", year: "numeric" });
}

/** The date and time of an instant in the tenant's zone: "Mon 28 Dec, 09:00". */
export function instantLabel(iso: string, timeZone: string): string {
  const value = new Date(iso);
  if (Number.isNaN(value.getTime())) return iso;
  try {
    return value.toLocaleString(undefined, { timeZone, weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  } catch {
    return value.toLocaleString();
  }
}

export const TIME_RE = /^([01]\d|2[0-3]):[0-5]\d$/;

// --- statuses ------------------------------------------------------------------------------------------------

/** What a slot shows: its own status until a post exists, then the post's status (capability › Outputs). */
export type ShownStatus = "open" | "proposed" | "accepted" | "produced" | "in_review" | "changes_requested" | "approved" | "scheduled" | "published" | "archived" | "skipped" | "failed";

const SHOWN: Record<ShownStatus, { label: string; tone: BadgeTone; cell: string }> = {
  open: { label: "Open", tone: "neutral", cell: "border-slate-300 bg-white" },
  proposed: { label: "Proposed", tone: "info", cell: "border-indigo-300 bg-indigo-50" },
  accepted: { label: "Accepted", tone: "info", cell: "border-indigo-500 bg-indigo-100" },
  produced: { label: "Produced", tone: "neutral", cell: "border-sky-400 bg-sky-50" },
  in_review: { label: "In review", tone: "info", cell: "border-violet-400 bg-violet-50" },
  changes_requested: { label: "Changes requested", tone: "warning", cell: "border-amber-400 bg-amber-50" },
  approved: { label: "Approved", tone: "success", cell: "border-emerald-500 bg-emerald-50" },
  scheduled: { label: "Scheduled", tone: "info", cell: "border-teal-500 bg-teal-50" },
  published: { label: "Published", tone: "success", cell: "border-emerald-700 bg-emerald-100" },
  archived: { label: "Archived", tone: "neutral", cell: "border-slate-300 bg-slate-100" },
  skipped: { label: "Skipped", tone: "neutral", cell: "border-dashed border-slate-300 bg-slate-50 text-slate-500" },
  failed: { label: "Failed", tone: "danger", cell: "border-rose-400 bg-rose-50" },
};

const FROM_POST: Record<PostStatus, ShownStatus> = {
  draft: "produced",
  in_review: "in_review",
  changes_requested: "changes_requested",
  approved: "approved",
  scheduled: "scheduled",
  published: "published",
  archived: "archived",
};

export function shownStatus(slot: CalendarSlot): ShownStatus {
  if (slot.error && !slot.post_status) return "failed";
  if (slot.post_status) return FROM_POST[slot.post_status] ?? "produced";
  if (slot.error) return "failed";
  return slot.status;
}

export function shownLabel(status: ShownStatus): string {
  return SHOWN[status]?.label ?? status;
}

export function shownTone(status: ShownStatus): BadgeTone {
  return SHOWN[status]?.tone ?? "neutral";
}

export function cellClass(status: ShownStatus): string {
  return SHOWN[status]?.cell ?? SHOWN.open.cell;
}

export const ITEM_STATES: Record<ItemState, { label: string; tone: BadgeTone }> = {
  open: { label: "No topic found", tone: "warning" },
  curating: { label: "To curate", tone: "info" },
  producing: { label: "Producing", tone: "info" },
  produced: { label: "Produced", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  skipped: { label: "Skipped", tone: "neutral" },
};

export const ORIGIN_NAMES: Record<OriginKind, string> = {
  idea: "Backlog idea",
  property_item: "Your website or blog",
  activity: "Company activity",
  strategy: "Brand strategy",
  knowledge: "Brand knowledge",
};

export const IDEA_SOURCES: Record<IdeaSource, string> = {
  person: "Added by a person",
  agent: "Suggested by the agent",
  activity: "Company activity",
  property: "From a property",
  gap: "Coverage gap",
};

export const IDEA_STATUSES: Record<IdeaStatus, string> = {
  new: "New",
  shortlisted: "Shortlisted",
  used: "Used",
  dismissed: "Dismissed",
};

export const PRIORITIES: Record<IdeaPriority, { label: string; tone: BadgeTone }> = {
  high: { label: "High", tone: "warning" },
  normal: { label: "Normal", tone: "neutral" },
  low: { label: "Low", tone: "neutral" },
};

/** The MIME type a dragged backlog idea carries. */
export const IDEA_DRAG_TYPE = "application/x-content0-idea";
