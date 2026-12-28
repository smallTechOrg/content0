// The second step of "From Figma" (A235): one row per post with its caption, day and channels. Days are filled in
// from the next free ones. "Schedule" asks once, showing what goes where and when, then adds, approves and
// schedules each post; a post that could not be scheduled stays as a draft and says why.
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { api, describeError } from "../../api/client";
import type { ApproveAndSchedule, Channel, FigmaFileView, FigmaFrame, FigmaImport, FigmaImportResult, Lineup, PostDetail, PublishingState, StatusChange } from "../../api/types";
import { useSession } from "../../app/session";
import { Button, Dialog, ErrorNote, Spinner, TextArea, TextInput } from "../../ui";
import { ALL_CHANNELS, channelName, linkButtonClass, Loading, useCaptionLimits } from "../posts/shared";
import { localTime, notSettled, toLocalInput } from "../publish/api";
import { FREE_DAYS, useRefreshAfterAdding, useTargets } from "./api";

export type Draft = { frames: FigmaFrame[] };

type Goal = "schedule" | "review" | "draft";
type Row = {
  key: string;
  frames: FigmaFrame[];
  title: string;
  caption: string;
  when: string; // datetime-local, the person's own time
  channels: Channel[];
  postId?: string;
  done?: Goal;
  note?: string; // done, but Zernio has not confirmed it yet
  error?: string;
};

const DEFAULT_LIMITS: Record<Channel, number> = { linkedin: 3000, x: 280, instagram: 2200 };

/** The first post goes on the day asked for (from the Calendar), the others on the free days after it. */
export function firstTimes(count: number, freeTimes: string[], date: string): string[] {
  const free = freeTimes.map((iso) => toLocalInput(new Date(iso)));
  if (!date) return Array.from({ length: count }, (_, index) => free[index] ?? "");
  const time = free[0]?.slice(11) || "10:00";
  let first = `${date}T${time}`;
  if (new Date(first).getTime() <= Date.now()) {
    const soon = new Date(Date.now() + 60 * 60 * 1000);
    soon.setMinutes(0, 0, 0);
    soon.setHours(soon.getHours() + 1);
    if (toLocalInput(soon).slice(0, 10) === date) first = toLocalInput(soon);
  }
  const after = free.filter((value) => value.slice(0, 10) > date);
  return Array.from({ length: count }, (_, index) => (index === 0 ? first : (after[index - 1] ?? "")));
}

/** What stops this row from being scheduled, in plain words. */
function problemOf(row: Row, limits: Partial<Record<Channel, number>>): string | null {
  if (row.channels.length === 0) return "Choose a channel.";
  if (!row.caption.trim()) return "Write the caption.";
  for (const channel of row.channels) {
    const limit = limits[channel] ?? DEFAULT_LIMITS[channel];
    if (row.caption.length > limit) return `The caption is ${row.caption.length - limit} characters too long for ${channelName(channel)}.`;
  }
  const at = new Date(row.when);
  if (!row.when || Number.isNaN(at.getTime())) return "Choose a day and time.";
  if (at.getTime() <= Date.now()) return "This time has passed. Choose a later one.";
  return null;
}

const GOAL_WORDS: Record<Goal, string> = { schedule: "Scheduled", review: "Waiting for approval", draft: "Saved as a draft" };

function Pictures({ frames, small = false }: { frames: FigmaFrame[]; small?: boolean }) {
  const size = small ? "h-16 w-14" : "h-40 w-32";
  return (
    <div className={`flex shrink-0 gap-1 overflow-x-auto ${small ? "max-w-32" : "max-w-full sm:max-w-64"}`}>
      {frames.map((frame) =>
        frame.thumbnail ? (
          <img key={frame.id} src={frame.thumbnail.url} alt={frame.name} className={`${size} shrink-0 rounded border border-slate-200 bg-slate-100 object-contain`} />
        ) : (
          <span key={frame.id} className={`${size} flex shrink-0 items-center justify-center rounded border border-slate-200 bg-slate-100 p-1 text-center text-[10px] text-slate-500`}>
            {frame.name}
          </span>
        ),
      )}
    </div>
  );
}

function RowForm({ row, index, busy, working, problem, limits, onChange, onRemove }: { row: Row; index: number; busy: boolean; working: boolean; problem: string | null; limits: Partial<Record<Channel, number>>; onChange: (change: Partial<Row>) => void; onRemove?: () => void }) {
  const saved = Boolean(row.postId);
  if (row.done) {
    return (
      <li data-testid="prepare-row" data-state={row.done} className="flex min-w-0 flex-wrap items-center gap-3 rounded-lg border border-emerald-300 bg-emerald-50 p-3">
        <Pictures frames={row.frames} small />
        <div className="min-w-0 flex-1">
          <p className="break-words text-sm font-semibold text-slate-900">{row.title || row.frames[0]?.name}</p>
          <p className="text-sm text-emerald-900" data-testid="prepare-row-done">
            {GOAL_WORDS[row.done]}
            {row.when ? (row.done === "schedule" ? ` for ${localTime(row.when)}` : `, planned for ${localTime(row.when)}`) : ""}
          </p>
          {row.note ? (
            <p className="break-words text-sm text-amber-900" data-testid="prepare-row-note">
              {row.note}
            </p>
          ) : null}
        </div>
        <Link to={`/posts/${row.postId}`} className={linkButtonClass()} data-testid="prepare-row-open">
          Open
        </Link>
      </li>
    );
  }
  const limit = Math.min(...(row.channels.length > 0 ? row.channels : (["linkedin"] as Channel[])).map((channel) => limits[channel] ?? DEFAULT_LIMITS[channel]));
  return (
    <li data-testid="prepare-row" data-state={working ? "working" : row.error ? "error" : "open"} className="grid min-w-0 gap-3 rounded-lg border border-slate-200 bg-white p-3 sm:grid-cols-[auto_minmax(0,1fr)]">
      <div className="grid min-w-0 content-start gap-1">
        <Pictures frames={row.frames} />
        {row.frames.length > 1 ? <p className="text-xs text-slate-600">Carousel, {row.frames.length} slides</p> : null}
      </div>
      <div className="grid min-w-0 content-start gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <TextInput
            aria-label={`Name of post ${index + 1}`}
            data-testid={`prepare-title-${index}`}
            value={row.title}
            maxLength={300}
            disabled={busy || saved}
            className="!border-transparent !px-1 font-semibold hover:!border-slate-300 focus:!border-slate-300"
            onChange={(event) => onChange({ title: event.target.value })}
          />
          {onRemove ? (
            <Button size="sm" variant="ghost" className="shrink-0 whitespace-nowrap" aria-label={`Leave out post ${index + 1}`} data-testid={`prepare-remove-${index}`} disabled={busy} onClick={onRemove}>
              Leave out
            </Button>
          ) : null}
        </div>
        <label className="grid min-w-0 gap-1 text-xs font-medium text-slate-700">
          Caption
          <TextArea
            rows={5}
            data-testid={`prepare-caption-${index}`}
            placeholder="Paste the caption that goes with this picture"
            value={row.caption}
            disabled={busy || saved}
            onChange={(event) => onChange({ caption: event.target.value })}
          />
        </label>
        <p className={`text-xs ${row.caption.length > limit ? "text-rose-700" : "text-slate-500"}`}>
          {row.caption.length} / {limit}
        </p>
        <div className="flex min-w-0 flex-wrap items-end gap-x-4 gap-y-2">
          <label className="grid min-w-0 gap-1 text-xs font-medium text-slate-700">
            Goes out (your local time)
            <TextInput type="datetime-local" data-testid={`prepare-when-${index}`} value={row.when} disabled={busy} onChange={(event) => onChange({ when: event.target.value })} />
          </label>
          <fieldset className="flex min-w-0 flex-wrap gap-3 pb-2 text-sm text-slate-800" disabled={busy || saved}>
            <legend className="sr-only">Channels</legend>
            {ALL_CHANNELS.map((channel) => (
              <label key={channel} className="inline-flex items-center gap-1.5">
                <input
                  type="checkbox"
                  data-testid={`prepare-${channel}-${index}`}
                  checked={row.channels.includes(channel)}
                  onChange={(event) => onChange({ channels: ALL_CHANNELS.filter((item) => (item === channel ? event.target.checked : row.channels.includes(item))) })}
                />
                {channelName(channel)}
              </label>
            ))}
          </fieldset>
        </div>
        {working ? (
          <p role="status" className="flex items-center gap-2 text-sm text-slate-700">
            <Spinner /> Working on it…
          </p>
        ) : row.error ? (
          <p role="alert" data-testid="prepare-row-error" className="break-words rounded-md border border-rose-200 bg-rose-50 p-2 text-sm text-rose-900">
            {saved ? "Saved as a draft, but not scheduled. " : ""}
            {row.error}{" "}
            {saved ? (
              <Link to={`/posts/${row.postId}`} className="font-medium underline">
                Open the post
              </Link>
            ) : null}
          </p>
        ) : problem ? (
          <p data-testid="prepare-row-problem" className="text-xs text-amber-800">
            {problem}
          </p>
        ) : null}
      </div>
    </li>
  );
}

function ConfirmSchedule({ rows, targets, onCancel, onGo }: { rows: Row[]; targets: Partial<Record<string, string>>; onCancel: () => void; onGo: () => void }) {
  const byItself = rows.some((row) => row.channels.some((channel) => targets[channel]));
  return (
    <Dialog
      open
      title={rows.length === 1 ? "Schedule this post?" : `Schedule these ${rows.length} posts?`}
      onClose={onCancel}
      testId="prepare-confirm"
      footer={
        <>
          <Button variant="secondary" data-testid="prepare-confirm-cancel" onClick={onCancel}>
            Back
          </Button>
          <Button data-testid="prepare-confirm-go" onClick={onGo}>
            Approve and schedule
          </Button>
        </>
      }
    >
      <ul className="grid min-w-0 gap-3">
        {rows.map((row) => (
          <li key={row.key} data-testid="prepare-confirm-row" className="flex min-w-0 gap-3 border-b border-slate-100 pb-3 last:border-0">
            <Pictures frames={row.frames.slice(0, 1)} small />
            <div className="min-w-0 flex-1">
              <p className="font-semibold text-slate-900">{new Date(row.when).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" })}</p>
              <p className="line-clamp-2 break-words">{row.caption.trim()}</p>
              {row.channels.map((channel) => (
                <p key={channel} className="break-words text-xs text-slate-600">
                  {channelName(channel)}: {targets[channel] ? `posted to ${targets[channel]} through Zernio` : "you post it yourself, content0 reminds you that day"}
                </p>
              ))}
            </div>
          </li>
        ))}
      </ul>
      {byItself ? <p className="mt-3 text-xs text-slate-600">Zernio holds them from now on and posts them at these times by itself. You can move or cancel each one until 2 minutes before.</p> : null}
    </Dialog>
  );
}

function PrepareForm({ file, drafts, date, lineup, onBack, onDone }: { file: FigmaFileView; drafts: Draft[]; date: string; lineup: Lineup | undefined; onBack: () => void; onDone: () => void }) {
  const { can } = useSession();
  const admin = can("admin");
  const limits = useCaptionLimits();
  const targets = useTargets(file.brand_id);
  const refresh = useRefreshAfterAdding();
  const [rows, setRows] = useState<Row[]>(() => {
    const times = firstTimes(drafts.length, lineup?.free_times ?? [], date);
    return drafts.map((draft, index) => ({
      key: draft.frames.map((frame) => frame.id).join("+"),
      frames: draft.frames,
      title: draft.frames[0]?.name ?? "",
      caption: "",
      when: times[index] ?? "",
      channels: ["linkedin"],
    }));
  });
  const [confirming, setConfirming] = useState(false);
  const [showProblems, setShowProblems] = useState(false);
  const [workingKey, setWorkingKey] = useState<string | null>(null);

  const change = (key: string, part: Partial<Row>) => setRows((value) => value.map((row) => (row.key === key ? { ...row, ...part } : row)));
  const open = rows.filter((row) => !row.done);
  const finished = open.length === 0;
  const blocked = open.filter((row) => problemOf(row, limits) !== null);
  const planned = open.map((row) => row.when).filter(Boolean);
  const sameTime = new Set(planned).size < planned.length;

  const run = useMutation({
    mutationFn: async (goal: Goal) => {
      // 1. the pictures, in one call: Figma counts every request
      const toAdd = open.filter((row) => !row.postId);
      const ids = new Map(open.filter((row) => row.postId).map((row) => [row.key, row.postId as string]));
      if (toAdd.length > 0) {
        const body: FigmaImport = {
          file_id: file.id,
          posts: toAdd.map((row) => {
            const at = new Date(row.when);
            return {
              node_ids: row.frames.map((frame) => frame.id),
              title: row.title.trim(),
              caption: row.caption,
              channels: row.channels,
              ...(row.when && !Number.isNaN(at.getTime()) ? { publish_at: at.toISOString() } : {}),
            };
          }),
        };
        const { results } = await api.post<FigmaImportResult>("/figma/import", body);
        toAdd.forEach((row, index) => {
          const result = results[index];
          if (result?.post_id) {
            ids.set(row.key, result.post_id);
            change(row.key, { postId: result.post_id, error: undefined, ...(goal === "draft" ? { done: goal } : {}) });
          } else change(row.key, { error: result?.error ?? "This post could not be added." });
        });
      }
      if (goal === "draft") return;
      // 2. each post on its own, so one that is refused does not hold the others
      for (const row of open) {
        const postId = ids.get(row.key);
        if (!postId) continue;
        setWorkingKey(row.key);
        let note: string | undefined;
        try {
          if (goal === "review") {
            await api.post<PostDetail>(`/posts/${encodeURIComponent(postId)}/status`, { status: "in_review" } satisfies StatusChange);
          } else {
            const state = await api.post<PublishingState>(`/posts/${encodeURIComponent(postId)}/approve-and-schedule`, { at: new Date(row.when).toISOString() } satisfies ApproveAndSchedule);
            const failed = state.publications.find((item) => item.status === "failed");
            if (failed) throw new Error(failed.error?.message ?? "Zernio did not take the post.");
            note = notSettled(state) ?? undefined;
          }
          change(row.key, { postId, done: goal, note, error: undefined });
        } catch (error) {
          const { message, hint } = describeError(error);
          change(row.key, { postId, error: error instanceof Error && error.name === "Error" ? error.message : `${message}${hint ? ` ${hint}` : ""}` });
        }
      }
    },
    onSettled: () => {
      setWorkingKey(null);
      refresh();
    },
  });
  const busy = run.isPending;

  const start = () => {
    setShowProblems(true);
    if (blocked.length === 0) setConfirming(true);
  };

  return (
    <div className="grid min-w-0 gap-3" data-testid="prepare">
      <div className="flex min-w-0 flex-wrap items-center gap-3">
        <Button size="sm" variant="ghost" data-testid="prepare-back" disabled={busy} onClick={rows.some((row) => row.postId) ? onDone : onBack}>
          ← Back to the pictures
        </Button>
        <p className="min-w-0 text-sm text-slate-700">{finished ? "All done." : "Paste each caption and check the days. They are filled in with your next free days."}</p>
      </div>

      <ul className="grid min-w-0 gap-3">
        {rows.map((row, index) => (
          <RowForm
            key={row.key}
            row={row}
            index={index}
            busy={busy}
            working={busy && workingKey === row.key}
            problem={showProblems ? problemOf(row, limits) : null}
            limits={limits}
            onChange={(part) => change(row.key, { ...part, error: undefined })}
            onRemove={rows.length > 1 && !row.postId ? () => setRows((value) => value.filter((item) => item.key !== row.key)) : undefined}
          />
        ))}
      </ul>

      {run.error ? <ErrorNote error={run.error} testId="prepare-error" /> : null}
      {finished ? (
        <div className="flex flex-wrap gap-2" data-testid="prepare-finished">
          <Link to="/calendar" className={linkButtonClass("primary")} data-testid="prepare-calendar">
            See the calendar
          </Link>
          <Button variant="secondary" data-testid="prepare-more" onClick={onDone}>
            Add more posts
          </Button>
        </div>
      ) : (
        <div className="sticky bottom-0 z-10 -mx-3 flex min-w-0 flex-wrap items-center gap-2 border-t border-slate-200 bg-white/95 px-3 py-3 sm:mx-0 sm:rounded-lg sm:border" data-testid="prepare-actions">
          <p className="mr-auto min-w-0 text-sm text-slate-700" role="status">
            {busy ? (
              <span className="inline-flex items-center gap-2" data-testid="prepare-busy">
                <Spinner /> {workingKey ? "Scheduling…" : "Getting the pictures from Figma. This can take a minute."}
              </span>
            ) : showProblems && blocked.length > 0 ? (
              <span className="text-amber-800" data-testid="prepare-blocked">
                {blocked.length === 1 ? "One post is not ready yet." : `${blocked.length} posts are not ready yet.`}
              </span>
            ) : sameTime ? (
              "Two of these go out at the same time."
            ) : (
              ""
            )}
          </p>
          <Button size="sm" variant="secondary" data-testid="prepare-drafts" disabled={busy || open.every((row) => row.postId)} onClick={() => run.mutate("draft")}>
            {open.length === 1 ? "Save as draft" : "Save as drafts"}
          </Button>
          {admin ? (
            <Button size="sm" data-testid="prepare-schedule" loading={busy} onClick={start}>
              {open.length === 1 ? "Schedule" : `Schedule ${open.length} posts`}
            </Button>
          ) : (
            <Button size="sm" data-testid="prepare-review" loading={busy} disabled={open.some((row) => row.channels.length === 0)} onClick={() => run.mutate("review")}>
              Send for review
            </Button>
          )}
        </div>
      )}
      {!admin && !finished ? <p className="text-xs text-slate-500">An admin approves them; then they go out on the planned day.</p> : null}

      {confirming ? (
        <ConfirmSchedule
          rows={open}
          targets={targets}
          onCancel={() => setConfirming(false)}
          onGo={() => {
            setConfirming(false);
            run.mutate("schedule");
          }}
        />
      ) : null}
    </div>
  );
}

export function PreparePosts(props: { file: FigmaFileView; drafts: Draft[]; date: string; onBack: () => void; onDone: () => void }) {
  // asked for afresh each time the form opens and not again while it is open, so the days do not move while typing;
  // without an answer the person picks each day
  const [openedAt] = useState(() => Date.now());
  const lineup = useQuery({
    queryKey: ["figma-free-days", props.file.brand_id, openedAt],
    queryFn: () => api.get<Lineup>("/calendar/lineup", { brand_id: props.file.brand_id, free: FREE_DAYS }),
    staleTime: Infinity,
  });
  if (lineup.isPending) return <Loading label="Finding your next free days…" />;
  return <PrepareForm {...props} lineup={lineup.data} />;
}
