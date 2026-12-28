// Calendar and backlog (spec/ui.md › Later phases › Calendar; capability calendar-planning; slice P2-F).
// Month and week views of the slots with themes as bands, the idea backlog as a side panel, the weekly batch
// (propose, curate, produce), the cadence editor, themes and calendar settings. Role-aware: admins plan,
// editors add ideas, viewers look.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";

import { api } from "../../api/client";
import { useJob } from "../../api/jobs";
import type { CalendarSlot, ExternalScheduled, PublishedEntry, SlotUpdate, UpcomingItem } from "../../api/types";
import { useBrands, useMaking, useSession } from "../../app/session";
import { Button, EmptyState, ErrorNote, Select, StepProgress, Tabs, useToast } from "../../ui";
import type { TabItem } from "../../ui";
import { linkButtonClass, Loading } from "../posts/shared";
import { uploadPost } from "../upload/api";
import { DueToday } from "../publish/DueToday";
import { useUpcoming } from "../publish/posting";
import { ConnectPage } from "./ConnectPage";
import { calendarKeys, useCalendarSettings, useSlots, useThemes } from "./api";
import { BacklogPanel } from "./BacklogPanel";
import { BatchPanel } from "./BatchPanel";
import { CadencePanel } from "./CadencePanel";
import type { CalendarView } from "./CalendarGrid";
import { CalendarGrid, zonedParts } from "./CalendarGrid";
import { addDays, addMonths, dayLabel, daysBetween, firstOfMonth, isDate, lastOfMonth, mondayOf, monthLabel, shownLabel, todayIn } from "./model";
import type { ShownStatus } from "./model";
import { LineupStrip } from "./LineupStrip";
import { MoveDialog } from "./MoveDialog";
import { ExternalScheduledDialog, PublishedDialog } from "./PageEntries";
import { useErrorToast } from "./parts";
import { SettingsPanel, TimeZonePrompt } from "./SettingsPanel";
import { AddSlotDialog, SlotDialog } from "./SlotDialogs";
import { ThemesPanel } from "./ThemesPanel";

type TabKey = "calendar" | "batch" | "cadence" | "themes" | "settings";

const TABS: TabItem<TabKey>[] = [
  { key: "calendar", label: "Calendar" },
  { key: "batch", label: "Plan the week" },
  { key: "cadence", label: "Posting schedule" },
  { key: "themes", label: "Themes" },
  { key: "settings", label: "Settings" },
];

/** Planning with the agent and themes belong to making posts: hidden while that is switched off (A233). */
const MAKING_TABS: TabKey[] = ["batch", "themes"];

const LEGEND: ShownStatus[] = ["open", "proposed", "accepted", "produced", "in_review", "approved", "scheduled", "published", "skipped", "failed"];

function defaultView(): CalendarView {
  try {
    return window.matchMedia("(max-width: 767px)").matches ? "week" : "month";
  } catch {
    return "month";
  }
}

function CalendarTab({ brandId, timezone, today, anchor, view, making, setParam }: { brandId: string; making: boolean; timezone: string; today: string; anchor: string; view: CalendarView; setParam: (key: string, value: string) => void }) {
  const { can } = useSession();
  const admin = can("admin");
  const editor = can("editor");
  const toast = useToast();
  const showError = useErrorToast();
  const client = useQueryClient();
  const navigate = useNavigate();
  // files dropped from the desktop on an open slot: upload them at once as that slot's post (P4-U)
  const dropUpload = useMutation({
    mutationFn: ({ slot, files }: { slot: CalendarSlot; files: File[] }) => uploadPost({ brandId: slot.brand_id, files, caption: "", slotId: slot.id }),
    onSuccess: (post) => {
      void client.invalidateQueries({ queryKey: calendarKeys.all });
      toast.show("Post uploaded. Add its caption here.", "success");
      navigate(`/posts/${post.id}`);
    },
    onError: showError,
  });
  const [open, setOpen] = useState<CalendarSlot | null>(null);
  const [openPublished, setOpenPublished] = useState<PublishedEntry | null>(null);
  const [openExternal, setOpenExternal] = useState<ExternalScheduled | null>(null);
  const [adding, setAdding] = useState(false);
  const [move, setMove] = useState<{ item: UpcomingItem; day: string } | null>(null);
  const [retryJobId, setRetryJobId] = useState<string | null>(null);

  const from = view === "week" ? mondayOf(anchor) : mondayOf(firstOfMonth(anchor));
  const to = view === "week" ? addDays(from, 6) : addDays(mondayOf(lastOfMonth(anchor)), 6);
  const days = daysBetween(from, to);
  const retry = useJob(retryJobId, (job) => {
    void client.invalidateQueries({ queryKey: calendarKeys.all });
    toast.show(job.status === "succeeded" ? "The slot is produced" : "The slot could not be produced. See the slot for the reason.", job.status === "succeeded" ? "success" : "error");
  });
  const slots = useSlots(brandId, from, to, retry.running);
  const themes = useThemes(brandId);
  const planned = slots.data?.planned ?? [];
  const published = slots.data?.published ?? [];
  const scheduledExternal = slots.data?.scheduled_external ?? [];
  const unsure = published.filter((entry) => entry.date_unconfirmed && !entry.missing).length;
  // scheduled publications (A229): the API counts whole UTC days, so ask one day wider on each side
  const upcomingQuery = useUpcoming(addDays(from, -1), addDays(to, 2));
  const upcoming = (upcomingQuery.data ?? []).filter((item) => item.brand_id === brandId);
  // with making switched off a time slot only says when to post, so one whose day already has a post is not shown
  const taken = new Set([...upcoming.map((item) => zonedParts(item.scheduled_at, timezone).date), ...[...planned, ...published, ...scheduledExternal].map((entry) => entry.local_date)]);
  const items = (slots.data?.items ?? []).filter((slot) => making || slot.post_id || !(taken.has(slot.local_date) || slot.local_date < today));

  const assign = useMutation({
    mutationFn: ({ slotId, ideaId }: { slotId: string; ideaId: string }) => api.patch<CalendarSlot>(`/calendar/slots/${encodeURIComponent(slotId)}`, { idea_id: ideaId } satisfies SlotUpdate),
    onSuccess: () => {
      toast.show("Idea put on the slot", "success");
      void client.invalidateQueries({ queryKey: calendarKeys.all });
    },
    onError: showError,
  });

  const step = (direction: 1 | -1) => setParam("date", view === "week" ? addDays(mondayOf(anchor), 7 * direction) : addMonths(anchor, direction));
  const rangeLabel = view === "week" ? `${dayLabel(from)} – ${dayLabel(to, true)}` : monthLabel(anchor);

  return (
    <div className={`grid min-w-0 gap-4 ${making ? "lg:grid-cols-[minmax(0,1fr)_20rem]" : ""}`}>
      <section className="min-w-0" data-testid="calendar-main">
        <div className="flex flex-wrap items-center gap-2">
          <div className="inline-flex rounded-md border border-slate-300 bg-white p-0.5" role="group" aria-label="View">
            {(["month", "week"] as CalendarView[]).map((key) => (
              <button
                key={key}
                type="button"
                data-testid={`view-${key}`}
                aria-pressed={view === key}
                onClick={() => setParam("view", key)}
                className={`rounded px-3 py-1 text-sm font-medium ${view === key ? "bg-indigo-600 text-white" : "text-slate-700 hover:bg-slate-100"}`}
              >
                {key === "month" ? "Month" : "Week"}
              </button>
            ))}
          </div>
          <div className="inline-flex items-center gap-1">
            <Button variant="secondary" size="sm" data-testid="calendar-prev" aria-label={view === "week" ? "Previous week" : "Previous month"} onClick={() => step(-1)}>
              ‹
            </Button>
            <Button variant="secondary" size="sm" data-testid="calendar-today" onClick={() => setParam("date", "")}>
              Today
            </Button>
            <Button variant="secondary" size="sm" data-testid="calendar-next" aria-label={view === "week" ? "Next week" : "Next month"} onClick={() => step(1)}>
              ›
            </Button>
          </div>
          <h2 className="min-w-0 text-base font-semibold text-slate-900" data-testid="calendar-range">
            {rangeLabel}
          </h2>
          {admin && making ? (
            <Button size="sm" variant="secondary" className="ml-auto" data-testid="slot-add" onClick={() => setAdding(true)}>
              Add a time slot
            </Button>
          ) : null}
        </div>

        {retry.job && (retry.running || retry.job.status !== "succeeded") ? (
          <div className="mt-3 grid gap-2">
            <p className="text-sm font-medium text-slate-800">Producing the slot again</p>
            <StepProgress steps={retry.job.steps} testId="slot-retry-progress" />
          </div>
        ) : null}

        {unsure > 0 && editor ? (
          <div data-testid="calendar-unsure" data-count={unsure} className="mt-3 flex min-w-0 flex-wrap items-center justify-between gap-2 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-950">
            <p className="min-w-0 flex-1 basis-64">
              {unsure} {unsure === 1 ? "post" : "posts"} marked “Date?” may be on the wrong day. LinkedIn gives the real dates only in its own export file.
            </p>
            <Link to={`/properties?brand=${encodeURIComponent(brandId)}&export=1`} className={linkButtonClass()} data-testid="calendar-fix-dates">
              Fix the dates
            </Link>
          </div>
        ) : null}

        <div className="mt-3">
          {slots.isPending ? (
            <Loading label="Loading slots…" />
          ) : slots.error ? (
            <ErrorNote error={slots.error} onRetry={() => void slots.refetch()} />
          ) : (
            <>
              <CalendarGrid
                view={view}
                days={days}
                month={firstOfMonth(anchor)}
                today={today}
                slots={items}
                themes={themes.data?.items ?? []}
                droppable={admin}
                onOpen={setOpen}
                onDropIdea={(slotId, ideaId) => assign.mutate({ slotId, ideaId })}
                fileDroppable={editor}
                onDropFiles={(slot, files) => dropUpload.mutate({ slot, files })}
                uploadingId={dropUpload.isPending ? (dropUpload.variables?.slot.id ?? null) : null}
                upcoming={upcoming}
                timeZone={timezone}
                published={published}
                scheduledExternal={scheduledExternal}
                planned={planned}
                canAdd={editor}
                onMove={
                  editor
                    ? (publicationId, day) => {
                        const item = upcoming.find((entry) => entry.publication_id === publicationId);
                        if (item && zonedParts(item.scheduled_at, timezone).date !== day) setMove({ item, day });
                      }
                    : undefined
                }
                onOpenPublished={setOpenPublished}
                onOpenExternal={setOpenExternal}
              />
              {items.length === 0 && upcoming.length === 0 && published.length === 0 && scheduledExternal.length === 0 && planned.length === 0 ? (
                <p className="mt-3 text-sm text-slate-600" data-testid="calendar-no-slots">
                  Nothing is planned for these dates.{" "}
                  {making
                    ? admin
                      ? "Choose “Plan next week” and the agent proposes posts, or set your posting days under Posting schedule."
                      : "An admin sets the posting schedule."
                    : editor
                      ? "Choose “Add posts”, or the + on a day."
                      : ""}
                </p>
              ) : null}
            </>
          )}
          {themes.error ? (
            <div className="mt-2">
              <ErrorNote error={themes.error} onRetry={() => void themes.refetch()} />
            </div>
          ) : null}
        </div>
        <ul className="mt-3 flex flex-wrap gap-x-3 gap-y-1 text-xs text-slate-600" aria-label="Slot statuses" data-testid="calendar-legend">
          {making ? (
            LEGEND.map((key) => <li key={key}>{shownLabel(key)}</li>)
          ) : (
            <>
              <li className="text-indigo-800">Scheduled{editor ? " (drag it to another day to move it)" : ""}</li>
              <li className="text-violet-800">Dashed: planned, not approved yet, does not go out</li>
            </>
          )}
          <li className="text-emerald-800">Published on the page (read from Zernio)</li>
          <li>Scheduled in Zernio (outside content0)</li>
        </ul>
      </section>

      {making ? <BacklogPanel brandId={brandId} slots={items} assigning={assign.isPending} onAssign={(slotId, ideaId) => assign.mutate({ slotId, ideaId })} /> : null}

      {open ? <SlotDialog key={open.id} slot={items.find((slot) => slot.id === open.id) ?? open} themes={themes.data?.items ?? []} timezone={timezone} onClose={() => setOpen(null)} onRetryStarted={setRetryJobId} /> : null}
      {openPublished ? <PublishedDialog entry={openPublished} brandId={brandId} timeZone={timezone} onClose={() => setOpenPublished(null)} /> : null}
      {openExternal ? <ExternalScheduledDialog entry={openExternal} timeZone={timezone} onClose={() => setOpenExternal(null)} /> : null}
      {move ? <MoveDialog key={`${move.item.publication_id}-${move.day}`} item={move.item} day={move.day} timeZone={timezone} onClose={() => setMove(null)} /> : null}
      <AddSlotDialog open={adding} brandId={brandId} date={anchor < today ? today : anchor} onClose={() => setAdding(false)} />
    </div>
  );
}

export default function CalendarPage() {
  const { can } = useSession();
  const making = useMaking();
  const { brands, current, setCurrent, loading, error, refetch } = useBrands();
  const settings = useCalendarSettings();
  const [params, setParams] = useSearchParams();
  const brandId = current?.id ?? "";

  const tabParam = params.get("tab");
  const tabs = TABS.filter((item) => making || !MAKING_TABS.includes(item.key));
  const tab: TabKey = tabs.some((item) => item.key === tabParam) ? (tabParam as TabKey) : "calendar";
  const viewParam = params.get("view");
  const [initialView] = useState<CalendarView>(defaultView);
  const view: CalendarView = viewParam === "week" || viewParam === "month" ? viewParam : initialView;
  const timezone = settings.data?.effective_timezone ?? "UTC";
  const today = todayIn(timezone);
  const dateParam = params.get("date");
  const anchor = isDate(dateParam) ? dateParam : today;

  const setParam = (key: string, value: string) =>
    setParams(
      (currentParams) => {
        const next = new URLSearchParams(currentParams);
        if (value) next.set(key, value);
        else next.delete(key);
        return next;
      },
      { replace: true },
    );

  let body;
  if (loading || settings.isPending) {
    body = <Loading label="Loading the calendar…" />;
  } else if (error) {
    body = <ErrorNote error={error} onRetry={() => void refetch()} />;
  } else if (brands.length === 0) {
    body = (
      <EmptyState
        testId="calendar-no-brand"
        title="Set up a brand first"
        text="Each brand has its own calendar, cadence and backlog."
        action={
          <Link to="/setup" className={linkButtonClass("primary")}>
            Set up a brand
          </Link>
        }
      />
    );
  } else if (settings.error || !settings.data) {
    body = <ErrorNote error={settings.error} onRetry={() => void settings.refetch()} />;
  } else {
    body = (
      <div className="grid min-w-0 gap-4">
        <TimeZonePrompt settings={settings.data} />
        {tab === "calendar" && !making ? <ConnectPage brandId={brandId} /> : null}
        {tab === "calendar" ? <LineupStrip brandId={brandId} timeZone={timezone} /> : null}
        <Tabs tabs={tabs} active={tab} onChange={(key) => setParam("tab", key === "calendar" ? "" : key)} testIdPrefix="calendar-tab" label="Calendar sections" />
        {tab === "calendar" ? <CalendarTab brandId={brandId} making={making} timezone={timezone} today={today} anchor={anchor} view={view} setParam={setParam} /> : null}
        {tab === "batch" ? <BatchPanel brandId={brandId} timezone={timezone} today={today} /> : null}
        {tab === "cadence" ? <CadencePanel brandId={brandId} /> : null}
        {tab === "themes" ? <ThemesPanel brandId={brandId} today={today} /> : null}
        {tab === "settings" ? <SettingsPanel settings={settings.data} /> : null}
      </div>
    );
  }

  return (
    <div className="min-w-0" data-testid="calendar-page">
      <div className="mb-4 flex flex-wrap items-center gap-x-4 gap-y-2">
        <h1 className="text-xl font-semibold text-slate-900">Calendar</h1>
        {brands.length > 0 ? (
          <Select aria-label="Brand" data-testid="calendar-brand" className="!w-auto max-w-full" value={brandId} onChange={(event) => setCurrent(event.target.value || null)}>
            {brands.map((brand) => (
              <option key={brand.id} value={brand.id}>
                {brand.name}
              </option>
            ))}
          </Select>
        ) : null}
        {settings.data && brands.length > 0 ? (
          <p className="text-xs text-slate-500" data-testid="calendar-timezone">
            Time zone: {timezone}
          </p>
        ) : null}
        {brands.length > 0 ? (
          <div className="ml-auto flex flex-wrap gap-2">
            {making && tab !== "batch" ? (
              <Button variant="secondary" data-testid="calendar-plan-week" onClick={() => setParam("tab", "batch")}>
                Plan next week
              </Button>
            ) : null}
            {can("editor") ? (
              <Link to="/add" className={linkButtonClass("primary")} data-testid="calendar-add">
                Add posts
              </Link>
            ) : null}
          </div>
        ) : null}
      </div>
      {brands.length > 0 ? (
        <div className="mb-4">
          <DueToday hideWhenEmpty={!making} />
        </div>
      ) : null}
      {body}
    </div>
  );
}
