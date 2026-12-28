// Month and week views of the slots, with themes as bands. Below 768 px the week view becomes a list of days;
// the month view keeps seven narrow columns and shows each slot as a small chip.
import type { DragEvent, ReactNode } from "react";
import { useState } from "react";
import { Link } from "react-router";

import type { CalendarSlot, ExternalScheduled, PlannedEntry, PublishedEntry, Theme, UpcomingItem } from "../../api/types";
import { channelName, statusName } from "../posts/shared";
import { cellClass, dayLabel, IDEA_DRAG_TYPE, shownLabel, shownStatus, WEEKDAYS } from "./model";
import { ExternalScheduledChip, formatNumbers, PublishedChip } from "./PageEntries";

export type CalendarView = "month" | "week";

const CHANNEL_SHORT: Record<CalendarSlot["channel"], string> = { linkedin: "in", x: "X", instagram: "IG" };

type CellProps = {
  slot: CalendarSlot;
  compact: boolean;
  droppable: boolean;
  onOpen: (slot: CalendarSlot) => void;
  onDropIdea: (slotId: string, ideaId: string) => void;
  /** Files from the desktop may be dropped on an open slot: they become an uploaded post (P4-U). */
  fileDroppable: boolean;
  onDropFiles: (slot: CalendarSlot, files: File[]) => void;
  /** The slot whose dropped files are being uploaded now. */
  uploadingId: string | null;
  /** A230: the slot's post is on the page: its numbers. */
  numbers?: Record<string, number>;
};

function hasFiles(event: DragEvent<HTMLElement>): boolean {
  return Array.from(event.dataTransfer.types).includes("Files");
}

function SlotCell({ slot, compact, droppable, onOpen, onDropIdea, fileDroppable, onDropFiles, uploadingId, numbers }: CellProps) {
  const shownNumbers = formatNumbers(numbers, ["impressions", "reactions"]);
  const [over, setOver] = useState(false);
  const [fileOver, setFileOver] = useState(false);
  const status = shownStatus(slot);
  const accepts = droppable && !slot.post_id;
  const acceptsFiles = fileDroppable && !slot.post_id && uploadingId === null;
  const uploading = uploadingId === slot.id;
  const label = `${slot.local_time} ${channelName(slot.channel)}: ${shownLabel(status)}${slot.topic ? `, ${slot.topic}` : ""}`;
  return (
    <button
      type="button"
      data-testid="slot-cell"
      data-slot-id={slot.id}
      data-status={status}
      data-date={slot.local_date}
      data-time={slot.local_time}
      data-channel={slot.channel}
      title={label}
      aria-label={label}
      onClick={() => onOpen(slot)}
      onDragOver={(event) => {
        if (hasFiles(event)) {
          if (!acceptsFiles) return;
          event.preventDefault();
          event.dataTransfer.dropEffect = "copy";
          setFileOver(true);
          return;
        }
        if (!accepts || !event.dataTransfer.types.includes(IDEA_DRAG_TYPE)) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "copy";
        setOver(true);
      }}
      onDragLeave={() => {
        setOver(false);
        setFileOver(false);
      }}
      onDrop={(event) => {
        setOver(false);
        setFileOver(false);
        if (event.dataTransfer.files.length > 0) {
          event.preventDefault();
          if (acceptsFiles) onDropFiles(slot, Array.from(event.dataTransfer.files));
          return;
        }
        const ideaId = event.dataTransfer.getData(IDEA_DRAG_TYPE);
        if (!accepts || !ideaId) return;
        event.preventDefault();
        onDropIdea(slot.id, ideaId);
      }}
      className={`block w-full min-w-0 rounded border text-left text-xs text-slate-800 hover:ring-2 hover:ring-indigo-300 focus-visible:outline-2 focus-visible:outline-indigo-600 ${cellClass(status)} ${over ? "ring-2 ring-indigo-500" : ""} ${fileOver ? "ring-2 ring-emerald-500 bg-emerald-50" : ""} ${compact ? "px-1 py-0.5" : "px-2 py-1.5"}`}
    >
      {fileOver || uploading ? (
        <span data-testid={fileOver ? "slot-drop-hint" : "slot-uploading"} className="pointer-events-none block min-w-0 break-words text-[11px] font-semibold text-emerald-800">
          {fileOver ? "Drop to upload a post here" : "Uploading…"}
        </span>
      ) : null}
      {compact ? (
        <span className="flex min-w-0 items-center gap-1">
          <span className="shrink-0 font-semibold">{CHANNEL_SHORT[slot.channel]}</span>
          <span className="hidden shrink-0 sm:inline">{slot.local_time}</span>
          <span className="hidden min-w-0 truncate lg:inline">{slot.topic ?? shownLabel(status)}</span>
        </span>
      ) : (
        <span className="block min-w-0">
          <span className="flex min-w-0 flex-wrap items-center gap-x-1.5">
            <span className="font-semibold">{slot.local_time}</span>
            <span>{channelName(slot.channel)}</span>
            <span className="ml-auto text-[11px] font-medium" data-testid="slot-cell-status">
              {shownLabel(status)}
            </span>
          </span>
          <span className="mt-0.5 line-clamp-3 block break-words text-slate-700">{slot.topic ?? (slot.status === "open" ? "No topic yet" : "")}</span>
          {slot.error ? <span className="mt-0.5 block truncate text-rose-700">{slot.error.message}</span> : null}
          {shownNumbers ? <span className="mt-0.5 block truncate text-[11px] font-medium text-emerald-800" data-testid="slot-cell-numbers">{shownNumbers}</span> : null}
        </span>
      )}
    </button>
  );
}

/** "YYYY-MM-DD" and "HH:MM" of an instant in the calendar's time zone. */
export function zonedParts(iso: string, timeZone: string): { date: string; time: string } {
  const at = new Date(iso);
  try {
    const parts = new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(at);
    const get = (type: string) => parts.find((part) => part.type === type)?.value ?? "";
    return { date: `${get("year")}-${get("month")}-${get("day")}`, time: `${get("hour")}:${get("minute")}` };
  } catch {
    return { date: iso.slice(0, 10), time: iso.slice(11, 16) };
  }
}

/** The MIME type a dragged scheduled post carries (its publication id). */
const POST_DRAG_TYPE = "application/x-content0-scheduled";

/** A scheduled publication on its day (A229): channel · title · time, linking to the post; "Zernio" when handed over.
 * It can be dragged to another day; the calendar asks before moving it (A235). */
function UpcomingChip({ item, timeZone, compact, movable }: { item: UpcomingItem; timeZone: string; compact: boolean; movable: boolean }) {
  const { time } = zonedParts(item.scheduled_at, timeZone);
  const label = `${channelName(item.channel)} · ${item.title} · ${time}${item.handed_over ? " · Zernio" : ""}`;
  return (
    <Link
      to={`/posts/${item.post_id}`}
      data-testid={`calendar-upcoming-${item.publication_id}`}
      data-handed-over={item.handed_over ? "true" : "false"}
      title={movable ? `${label}. Drag it to another day to move it` : label}
      draggable={movable}
      onDragStart={(event) => {
        event.dataTransfer.setData(POST_DRAG_TYPE, item.publication_id);
        event.dataTransfer.effectAllowed = "move";
      }}
      aria-label={`Scheduled: ${label}`}
      className="block min-w-0 rounded border border-indigo-200 bg-indigo-50 px-1 py-0.5 text-[11px] text-indigo-900 hover:ring-2 hover:ring-indigo-300"
    >
      <span className="flex min-w-0 items-center gap-1">
        <span className="shrink-0 font-semibold">{CHANNEL_SHORT[item.channel]}</span>
        <span className={`${compact ? "hidden lg:inline" : "inline"} min-w-0 truncate`}>{item.title}</span>
        <span className={`${compact ? "hidden sm:inline" : "inline"} shrink-0`}>{time}</span>
        {item.handed_over ? <span className={`${compact ? "hidden md:inline" : "inline"} shrink-0 rounded bg-indigo-600 px-1 text-[10px] font-semibold text-white`}>Zernio</span> : null}
      </span>
    </Link>
  );
}

/** An added post with a planned time that is not approved yet: it does not go out by itself (A235). */
function PlannedChip({ entry, compact }: { entry: PlannedEntry; compact: boolean }) {
  const label = `${entry.title} · planned for ${entry.local_time} · ${statusName(entry.status)}, not approved yet`;
  return (
    <Link
      to={`/posts/${entry.post_id}`}
      data-testid="calendar-planned"
      data-post-id={entry.post_id}
      data-date={entry.local_date}
      data-status={entry.status}
      title={label}
      aria-label={label}
      className="block min-w-0 rounded border border-dashed border-violet-400 bg-white px-1 py-0.5 text-[11px] text-violet-900 hover:ring-2 hover:ring-violet-300"
    >
      <span className="flex min-w-0 items-center gap-1">
        <span className="shrink-0 font-semibold">{entry.channels.map((channel) => CHANNEL_SHORT[channel]).join(" ")}</span>
        <span className={`${compact ? "hidden lg:inline" : "inline"} min-w-0 truncate`}>{entry.title}</span>
        <span className={`${compact ? "hidden sm:inline" : "inline"} shrink-0`}>{entry.local_time}</span>
      </span>
      <span className={`${compact ? "hidden lg:block" : "block"} truncate text-[10px]`}>{entry.status === "in_review" ? "Waits for approval" : "Draft, not approved"}</span>
    </Link>
  );
}

/** One day: the "+" that adds a post on it, and a drop target for a scheduled post (never a day that has passed). */
function DayBox({ day, today, canAdd, onMove, className, head, children, ...rest }: { day: string; today: string; canAdd: boolean; onMove?: (publicationId: string, day: string) => void; className: string; head: ReactNode; children: ReactNode; as?: "li" | "div" }) {
  const [over, setOver] = useState(false);
  const Tag = rest.as ?? "div";
  const open = Boolean(onMove) && day >= today;
  return (
    <Tag
      data-testid="calendar-day"
      data-date={day}
      className={`${className} ${over ? "ring-2 ring-indigo-500" : ""}`}
      onDragOver={(event: DragEvent<HTMLElement>) => {
        if (!open || !event.dataTransfer.types.includes(POST_DRAG_TYPE)) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "move";
        setOver(true);
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(event: DragEvent<HTMLElement>) => {
        setOver(false);
        const id = event.dataTransfer.getData(POST_DRAG_TYPE);
        if (!open || !id) return;
        event.preventDefault();
        onMove?.(id, day);
      }}
    >
      <div className="flex min-w-0 items-center justify-between gap-1">
        {head}
        {canAdd && day >= today ? (
          <Link
            to={`/add?date=${day}`}
            data-testid="calendar-day-add"
            aria-label={`Add a post on ${dayLabel(day)}`}
            title="Add a post on this day"
            className="inline-flex h-4 min-w-4 shrink-0 items-center justify-center rounded text-sm leading-none text-slate-400 hover:bg-indigo-100 hover:text-indigo-700"
          >
            +
          </Link>
        ) : null}
      </div>
      {children}
    </Tag>
  );
}

/** The themes that touch a week, as bands spanning their days (columns 1-7). */
function ThemeBands({ week, themes, className = "" }: { week: string[]; themes: Theme[]; className?: string }) {
  const first = week[0] ?? "";
  const last = week[week.length - 1] ?? "";
  const touching = themes.filter((theme) => theme.starts_on <= last && theme.ends_on >= first);
  if (touching.length === 0) return null;
  return (
    <div className={`grid min-w-0 grid-cols-7 gap-x-1 gap-y-0.5 ${className}`}>
      {touching.map((theme) => {
        const start = Math.max(0, week.findIndex((day) => day >= theme.starts_on));
        const endIndex = week.findIndex((day) => day > theme.ends_on);
        const end = endIndex === -1 ? week.length : endIndex;
        return (
          <div
            key={theme.id}
            data-testid="theme-band"
            data-theme-id={theme.id}
            title={theme.notes ? `${theme.name}: ${theme.notes}` : theme.name}
            style={{ gridColumn: `${start + 1} / ${end + 1}` }}
            className="min-w-0 truncate rounded bg-amber-100 px-1.5 py-0.5 text-[11px] font-medium text-amber-900"
          >
            {theme.name}
            {theme.pillar ? <span className="font-normal"> · {theme.pillar}</span> : null}
          </div>
        );
      })}
    </div>
  );
}

type GridProps = {
  view: CalendarView;
  days: string[]; // whole weeks, Monday first
  month: string; // first of the shown month (month view)
  today: string;
  slots: CalendarSlot[];
  themes: Theme[];
  droppable: boolean;
  onOpen: (slot: CalendarSlot) => void;
  onDropIdea: (slotId: string, ideaId: string) => void;
  fileDroppable: boolean;
  onDropFiles: (slot: CalendarSlot, files: File[]) => void;
  uploadingId: string | null;
  /** Scheduled publications of the range and the calendar's time zone (A229). */
  upcoming?: UpcomingItem[];
  timeZone?: string;
  /** A230: posts already on the pages, and posts scheduled in Zernio outside content0. */
  published?: PublishedEntry[];
  scheduledExternal?: ExternalScheduled[];
  /** A235: posts with a planned time that nobody approved yet. */
  planned?: PlannedEntry[];
  /** Editors: "+" on each day from today, and moving a scheduled post by dragging it to another day. */
  canAdd?: boolean;
  onMove?: (publicationId: string, day: string) => void;
  onOpenPublished?: (entry: PublishedEntry) => void;
  onOpenExternal?: (entry: ExternalScheduled) => void;
};

function groupByDay<T extends { local_date: string }>(list: T[]): Map<string, T[]> {
  const map = new Map<string, T[]>();
  for (const entry of list) {
    const day = map.get(entry.local_date) ?? [];
    day.push(entry);
    map.set(entry.local_date, day);
  }
  return map;
}

export function CalendarGrid({ view, days, month, today, slots, themes, droppable, onOpen, onDropIdea, fileDroppable, onDropFiles, uploadingId, upcoming = [], timeZone = "UTC", published = [], scheduledExternal = [], planned = [], canAdd = false, onMove, onOpenPublished = () => {}, onOpenExternal = () => {} }: GridProps) {
  // content0's own published post whose slot is shown: its numbers go on the slot, no second chip (A230)
  const slotPosts = new Set(slots.map((slot) => slot.post_id).filter(Boolean));
  const numbersByPost = new Map<string, Record<string, number>>();
  for (const entry of published) if (entry.post_id && slotPosts.has(entry.post_id)) numbersByPost.set(entry.post_id, entry.numbers);
  const publishedByDay = groupByDay(published.filter((entry) => !(entry.post_id && slotPosts.has(entry.post_id))));
  const externalByDay = groupByDay(scheduledExternal);
  const plannedByDay = groupByDay(planned.filter((entry) => !slotPosts.has(entry.post_id)));
  const upcomingByDay = new Map<string, UpcomingItem[]>();
  for (const item of upcoming) {
    const { date } = zonedParts(item.scheduled_at, timeZone);
    const list = upcomingByDay.get(date) ?? [];
    list.push(item);
    upcomingByDay.set(date, list);
  }
  const byDay = new Map<string, CalendarSlot[]>();
  for (const slot of slots) {
    const list = byDay.get(slot.local_date) ?? [];
    list.push(slot);
    byDay.set(slot.local_date, list);
  }
  for (const list of byDay.values()) list.sort((a, b) => a.starts_at.localeCompare(b.starts_at));
  const weeks: string[][] = [];
  for (let index = 0; index < days.length; index += 7) weeks.push(days.slice(index, index + 7));

  if (view === "week") {
    const week = weeks[0] ?? [];
    return (
      <div data-testid="calendar-week" className="min-w-0">
        <ThemeBands week={week} themes={themes} className="mb-1 hidden md:grid" />
        <ol className="grid min-w-0 grid-cols-1 gap-2 md:grid-cols-7 md:gap-1">
          {week.map((day) => {
            const list = byDay.get(day) ?? [];
            const dayThemes = themes.filter((theme) => theme.starts_on <= day && theme.ends_on >= day);
            return (
              <DayBox
                key={day}
                as="li"
                day={day}
                today={today}
                canAdd={canAdd}
                onMove={onMove}
                className={`min-w-0 rounded-md border p-2 ${day === today ? "border-indigo-400 bg-indigo-50/40" : "border-slate-200 bg-white"}`}
                head={<p className={`text-xs font-semibold ${day === today ? "text-indigo-700" : "text-slate-700"}`}>{dayLabel(day)}</p>}
              >
                {dayThemes.length > 0 ? (
                  <p className="mt-1 flex flex-wrap gap-1 md:hidden">
                    {dayThemes.map((theme) => (
                      <span key={theme.id} className="min-w-0 truncate rounded bg-amber-100 px-1.5 py-0.5 text-[11px] font-medium text-amber-900">
                        {theme.name}
                      </span>
                    ))}
                  </p>
                ) : null}
                <div className="mt-1.5 grid min-w-0 gap-1">
                  {list.length === 0 && !upcomingByDay.has(day) && !publishedByDay.has(day) && !externalByDay.has(day) && !plannedByDay.has(day) ? <p className="text-xs text-slate-400">Nothing yet</p> : null}
                  {(publishedByDay.get(day) ?? []).map((entry) => (
                    <PublishedChip key={entry.id} entry={entry} compact={false} onOpen={onOpenPublished} />
                  ))}
                  {list.map((slot) => (
                    <SlotCell key={slot.id} slot={slot} compact={false} droppable={droppable} onOpen={onOpen} onDropIdea={onDropIdea} fileDroppable={fileDroppable} onDropFiles={onDropFiles} uploadingId={uploadingId} numbers={slot.post_id ? numbersByPost.get(slot.post_id) : undefined} />
                  ))}
                  {(upcomingByDay.get(day) ?? []).map((item) => (
                    <UpcomingChip key={item.publication_id} item={item} timeZone={timeZone} compact={false} movable={Boolean(onMove)} />
                  ))}
                  {(plannedByDay.get(day) ?? []).map((entry) => (
                    <PlannedChip key={entry.post_id} entry={entry} compact={false} />
                  ))}
                  {(externalByDay.get(day) ?? []).map((entry) => (
                    <ExternalScheduledChip key={entry.id} entry={entry} compact={false} onOpen={onOpenExternal} />
                  ))}
                </div>
              </DayBox>
            );
          })}
        </ol>
      </div>
    );
  }

  const monthKey = month.slice(0, 7);
  return (
    <div data-testid="calendar-month" className="min-w-0">
      <div className="grid min-w-0 grid-cols-7 gap-1 pb-1 text-center text-[11px] font-semibold uppercase tracking-wide text-slate-500">
        {WEEKDAYS.map((day) => (
          <span key={day.key} className="min-w-0 truncate">
            {day.short}
          </span>
        ))}
      </div>
      <div className="grid min-w-0 gap-1">
        {weeks.map((week) => (
          <div key={week[0]} className="min-w-0">
            <ThemeBands week={week} themes={themes} className="mb-0.5" />
            <div className="grid min-w-0 grid-cols-7 gap-1">
              {week.map((day) => {
                const list = byDay.get(day) ?? [];
                const inMonth = day.slice(0, 7) === monthKey;
                return (
                  <DayBox
                    key={day}
                    day={day}
                    today={today}
                    canAdd={canAdd}
                    onMove={onMove}
                    className={`min-h-16 min-w-0 rounded border p-0.5 sm:min-h-24 sm:p-1 ${day === today ? "border-indigo-400" : "border-slate-200"} ${inMonth ? "bg-white" : "bg-slate-50 text-slate-400"}`}
                    head={<p className={`text-[11px] font-semibold ${day === today ? "text-indigo-700" : ""}`}>{Number(day.slice(8))}</p>}
                  >
                    <div className="mt-0.5 grid min-w-0 gap-0.5">
                      {(publishedByDay.get(day) ?? []).map((entry) => (
                        <PublishedChip key={entry.id} entry={entry} compact onOpen={onOpenPublished} />
                      ))}
                      {list.map((slot) => (
                        <SlotCell key={slot.id} slot={slot} compact droppable={droppable} onOpen={onOpen} onDropIdea={onDropIdea} fileDroppable={fileDroppable} onDropFiles={onDropFiles} uploadingId={uploadingId} numbers={slot.post_id ? numbersByPost.get(slot.post_id) : undefined} />
                      ))}
                      {(upcomingByDay.get(day) ?? []).map((item) => (
                        <UpcomingChip key={item.publication_id} item={item} timeZone={timeZone} compact movable={Boolean(onMove)} />
                      ))}
                      {(plannedByDay.get(day) ?? []).map((entry) => (
                        <PlannedChip key={entry.post_id} entry={entry} compact />
                      ))}
                      {(externalByDay.get(day) ?? []).map((entry) => (
                        <ExternalScheduledChip key={entry.id} entry={entry} compact onOpen={onOpenExternal} />
                      ))}
                    </div>
                  </DayBox>
                );
              })}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
