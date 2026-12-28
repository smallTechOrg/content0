// The weekly batch: "Propose next week" with live progress, the curation view per slot (accept, take the
// alternative, pick a backlog idea, rewrite the topic, add creative direction, skip), then "Produce accepted"
// with live progress; produced slots link to their post, failed ones show the reason and a retry.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router";

import { api } from "../../api/client";
import { useJob } from "../../api/jobs";
import type { BatchCreate, BatchProduce, BatchProduced, BatchStarted, CurateAction, JobView, TopicCandidate, WeeklyBatch, WeeklyBatchItem } from "../../api/types";
import { keys } from "../../app/query";
import { useSession } from "../../app/session";
import { Badge, Button, EmptyState, ErrorNote, Field, Select, StepProgress, TextArea, TextInput, useToast } from "../../ui";
import { channelName, formatName, linkButtonClass, Loading, Section, StatusBadge } from "../posts/shared";
import { calendarKeys, useBatch, useBatches, useIdeas } from "./api";
import { addDays, dayLabel, instantLabel, ITEM_STATES, mondayOf, ORIGIN_NAMES } from "./model";
import { useErrorToast } from "./parts";

const TOPIC_MIN = 3;
const TOPIC_MAX = 2000;

function JobError({ job, onRetry, retryTestId }: { job: JobView; onRetry?: () => void; retryTestId: string }) {
  const error = job.error ?? { code: "failed", message: job.status === "cancelled" ? "The run was cancelled." : "The run failed.", hint: undefined };
  return (
    <div role="alert" data-testid="batch-job-error" className="rounded-md border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900">
      <p className="font-medium">{error.message}</p>
      {error.hint ? <p className="mt-1">{error.hint}</p> : null}
      {onRetry ? (
        <Button size="sm" variant="secondary" className="mt-2" data-testid={retryTestId} onClick={onRetry}>
          Try again
        </Button>
      ) : null}
    </div>
  );
}

function Candidate({ candidate, label, testId }: { candidate: TopicCandidate; label: string; testId: string }) {
  return (
    <div data-testid={testId} className="min-w-0 rounded-md border border-slate-200 bg-slate-50 p-2.5">
      <p className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">{label}</p>
      <p className="mt-0.5 whitespace-pre-wrap break-words font-medium text-slate-900" data-testid={`${testId}-topic`}>
        {candidate.topic}
      </p>
      {candidate.why_now ? (
        <p className="mt-1 break-words text-xs text-slate-700" data-testid={`${testId}-why`}>
          Why now: {candidate.why_now}
        </p>
      ) : null}
      <p className="mt-1 flex flex-wrap gap-1.5 text-xs text-slate-600">
        <Badge tone="neutral" data-testid={`${testId}-origin`} data-origin={candidate.origin.kind}>
          {ORIGIN_NAMES[candidate.origin.kind] ?? candidate.origin.kind}
          {candidate.origin.title ? `: ${candidate.origin.title}` : ""}
        </Badge>
        {candidate.pillar ? <Badge tone="neutral">{candidate.pillar}</Badge> : null}
        <Badge tone="neutral">Suggested: {formatName(candidate.format)}</Badge>
      </p>
    </div>
  );
}

type Editor = null | "idea" | "rewrite" | "direction";

type ItemProps = {
  batch: WeeklyBatch;
  item: WeeklyBatchItem;
  timezone: string;
  admin: boolean;
  frozen: boolean;
  onCurate: (item: WeeklyBatchItem, action: CurateAction, done?: () => void) => void;
  curating: string | null;
  onRetry: (item: WeeklyBatchItem) => void;
  retrying: string | null;
};

function BatchItem({ batch, item, timezone, admin, frozen, onCurate, curating, onRetry, retrying }: ItemProps) {
  const ideas = useIdeas(admin ? batch.brand_id : "", "", "");
  const [editor, setEditor] = useState<Editor>(null);
  const [ideaId, setIdeaId] = useState("");
  const [topic, setTopic] = useState(item.topic ?? item.candidate?.topic ?? "");
  const [angle, setAngle] = useState(item.direction.angle ?? "");
  const [notes, setNotes] = useState(item.direction.notes ?? "");
  const state = ITEM_STATES[item.state] ?? { label: item.state, tone: "neutral" as const };
  const busy = curating === item.id;
  const locked = frozen || item.state === "producing" || item.state === "produced";
  const editable = admin && !locked;
  const usable = (ideas.data?.items ?? []).filter((idea) => idea.status === "new" || idea.status === "shortlisted");
  const topicTrim = topic.trim();
  const topicError = topicTrim.length < TOPIC_MIN ? "At least 3 characters." : topic.length > TOPIC_MAX ? `At most ${TOPIC_MAX} characters.` : undefined;
  const chosen = item.topic && (item.choice === "idea" || item.choice === "custom" || item.decision !== "pending");
  const run = (action: CurateAction) => onCurate(item, action, () => setEditor(null));
  const toggle = (next: Editor) => setEditor((value) => (value === next ? null : next));

  useEffect(() => {
    setTopic(item.topic ?? item.candidate?.topic ?? "");
    setAngle(item.direction.angle ?? "");
    setNotes(item.direction.notes ?? "");
  }, [item]);

  return (
    <li
      data-testid="batch-slot"
      data-item-id={item.id}
      data-slot-id={item.slot_id}
      data-state={item.state}
      data-decision={item.decision}
      data-choice={item.choice ?? ""}
      className={`min-w-0 rounded-lg border bg-white p-3 sm:p-4 ${item.decision === "accepted" ? "border-indigo-300" : item.state === "failed" ? "border-rose-300" : "border-slate-200"}`}
    >
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <p className="text-sm font-semibold text-slate-900">
          {instantLabel(item.starts_at, timezone)} · {channelName(item.channel)}
        </p>
        <Badge tone="neutral">{formatName(item.format)}</Badge>
        <Badge tone={state.tone} data-testid="batch-item-state">
          {state.label}
        </Badge>
        {item.decision === "accepted" && item.state === "curating" ? (
          <Badge tone="success" data-testid="batch-item-accepted">
            Accepted
          </Badge>
        ) : null}
        {item.post_status ? <StatusBadge status={item.post_status} testId="batch-post-status" /> : null}
      </div>

      {chosen ? (
        <div className="mt-2 rounded-md border border-indigo-200 bg-indigo-50 p-2.5" data-testid="batch-chosen">
          <p className="text-[11px] font-semibold uppercase tracking-wide text-indigo-700">
            {item.choice === "alternative" ? "Alternative taken" : item.choice === "idea" ? "Backlog idea" : item.choice === "custom" ? "Rewritten topic" : "Topic"}
          </p>
          <p className="whitespace-pre-wrap break-words font-medium text-slate-900" data-testid="batch-topic">
            {item.topic}
          </p>
          {item.pillar ? <p className="text-xs text-slate-600">{item.pillar}</p> : null}
        </div>
      ) : null}

      <div className="mt-2 grid min-w-0 gap-2 md:grid-cols-2">
        {item.candidate ? (
          <Candidate candidate={item.candidate} label="Proposed" testId="batch-candidate" />
        ) : (
          <p className="rounded-md border border-dashed border-amber-300 bg-amber-50 p-2.5 text-sm text-amber-900" data-testid="batch-unfilled">
            No topic was found for this slot; it stays open. Pick a backlog idea or write a topic.
          </p>
        )}
        {item.alternative ? <Candidate candidate={item.alternative} label="Alternative" testId="batch-alt" /> : null}
      </div>

      {item.direction.angle || item.direction.notes ? (
        <div className="mt-2 text-xs text-slate-700" data-testid="batch-direction-shown">
          {item.direction.angle ? <p className="break-words">Angle: {item.direction.angle}</p> : null}
          {item.direction.notes ? <p className="whitespace-pre-wrap break-words">Direction: {item.direction.notes}</p> : null}
        </div>
      ) : null}
      {item.note ? <p className="mt-2 break-words text-xs text-slate-600">{item.note}</p> : null}

      {item.post_id ? (
        <div className="mt-2">
          <Link to={`/posts/${item.post_id}`} data-testid="batch-post-link" className={linkButtonClass("secondary")}>
            Open the post
          </Link>
        </div>
      ) : null}

      {item.state === "failed" && item.error ? (
        <div role="alert" data-testid="batch-item-error" className="mt-2 rounded-md border border-rose-200 bg-rose-50 p-2.5 text-sm text-rose-900">
          <p className="font-medium">{item.error.message}</p>
          {item.error.hint ? <p className="mt-1">{item.error.hint}</p> : null}
          {admin && !frozen ? (
            <Button size="sm" variant="secondary" className="mt-2" data-testid="batch-retry" loading={retrying === item.id} onClick={() => onRetry(item)}>
              Try again
            </Button>
          ) : null}
        </div>
      ) : null}

      {editable ? (
        <div className="mt-3 flex flex-wrap gap-1.5">
          <Button size="sm" data-testid="batch-accept" disabled={busy || (!item.candidate && !item.topic) || (item.decision === "accepted" && item.choice === "candidate")} onClick={() => run({ action: "accept" })}>
            Accept
          </Button>
          {item.alternative ? (
            <Button size="sm" variant="secondary" data-testid="batch-alternative" disabled={busy || item.choice === "alternative"} onClick={() => run({ action: "alternative" })}>
              Take alternative
            </Button>
          ) : null}
          <Button size="sm" variant="secondary" data-testid="batch-idea" aria-expanded={editor === "idea"} disabled={busy} onClick={() => toggle("idea")}>
            Pick an idea
          </Button>
          <Button size="sm" variant="secondary" data-testid="batch-rewrite" aria-expanded={editor === "rewrite"} disabled={busy} onClick={() => toggle("rewrite")}>
            Rewrite topic
          </Button>
          <Button size="sm" variant="secondary" data-testid="batch-direction" aria-expanded={editor === "direction"} disabled={busy} onClick={() => toggle("direction")}>
            Add direction
          </Button>
          {item.decision !== "skipped" ? (
            <Button size="sm" variant="ghost" data-testid="batch-skip" disabled={busy} onClick={() => run({ action: "skip" })}>
              Skip
            </Button>
          ) : null}
          {item.decision !== "pending" || item.choice ? (
            <Button size="sm" variant="ghost" data-testid="batch-reset" disabled={busy} onClick={() => run({ action: "reset" })}>
              Back to proposal
            </Button>
          ) : null}
          {busy ? <span className="self-center text-xs text-slate-500">Saving…</span> : null}
        </div>
      ) : null}

      {editable && editor === "idea" ? (
        <div className="mt-2 flex min-w-0 flex-wrap items-end gap-2" data-testid="batch-idea-panel">
          {ideas.isPending ? (
            <Loading label="Loading ideas…" />
          ) : usable.length === 0 ? (
            <p className="text-xs text-slate-600">The backlog has no open idea. Add one in the backlog panel.</p>
          ) : (
            <>
              <div className="min-w-0 flex-1">
                <Field label="Backlog idea">
                  {(id) => (
                    <Select id={id} data-testid="batch-idea-select" value={ideaId} onChange={(event) => setIdeaId(event.target.value)}>
                      <option value="">Choose an idea…</option>
                      {usable.map((idea) => (
                        <option key={idea.id} value={idea.id}>
                          {idea.pinned ? "Pinned: " : ""}
                          {idea.text.length > 100 ? `${idea.text.slice(0, 100)}…` : idea.text}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
              </div>
              <Button size="sm" data-testid="batch-idea-use" disabled={!ideaId || busy} onClick={() => run({ action: "idea", idea_id: ideaId })}>
                Use this idea
              </Button>
            </>
          )}
        </div>
      ) : null}

      {editable && editor === "rewrite" ? (
        <form
          className="mt-2 grid min-w-0 gap-2"
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            if (!topicError) run({ action: "rewrite", topic: topicTrim });
          }}
        >
          <Field label="Topic" error={topicError} hint={`${topic.length} / ${TOPIC_MAX}`}>
            {(id) => <TextArea id={id} rows={3} data-testid="batch-rewrite-text" value={topic} onChange={(event) => setTopic(event.target.value)} />}
          </Field>
          <div>
            <Button type="submit" size="sm" data-testid="batch-rewrite-save" disabled={Boolean(topicError) || busy}>
              Use this topic
            </Button>
          </div>
        </form>
      ) : null}

      {editable && editor === "direction" ? (
        <form
          className="mt-2 grid min-w-0 gap-2"
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            const direction = { ...item.direction };
            if (angle.trim()) direction.angle = angle.trim();
            else delete direction.angle;
            if (notes.trim()) direction.notes = notes.trim();
            else delete direction.notes;
            run({ action: "direct", direction });
          }}
        >
          <Field label="Angle">
            {(id) => <TextInput id={id} data-testid="batch-direction-angle" value={angle} maxLength={300} placeholder="For example: lead with the number" onChange={(event) => setAngle(event.target.value)} />}
          </Field>
          <Field label="Notes" hint="Anything you want the agent to follow for this post.">
            {(id) => <TextArea id={id} rows={3} data-testid="batch-direction-notes" value={notes} maxLength={2000} onChange={(event) => setNotes(event.target.value)} />}
          </Field>
          <div>
            <Button type="submit" size="sm" data-testid="batch-direction-save" disabled={busy}>
              Save direction
            </Button>
          </div>
        </form>
      ) : null}
    </li>
  );
}

function Summary({ batch }: { batch: WeeklyBatch }) {
  const summary = batch.summary;
  if (!summary) return null;
  return (
    <div data-testid="batch-summary" className="rounded-md border border-slate-200 bg-slate-50 p-3 text-sm text-slate-700">
      <p>
        <span className="font-medium text-slate-900">
          {summary.proposed} of {summary.open_slots} open slots
        </span>{" "}
        have a proposed topic{summary.unfilled > 0 ? `; ${summary.unfilled} stay open` : ""}.
        {summary.pinned_ideas > 0 ? ` ${summary.pinned_ideas} pinned ${summary.pinned_ideas === 1 ? "idea is" : "ideas are"} included.` : ""}
      </p>
      {summary.sources_used.length > 0 ? <p className="mt-1 break-words text-xs">Drew on: {summary.sources_used.join(", ")}.</p> : null}
      {summary.not_connected.length > 0 ? (
        <p className="mt-1 break-words text-xs text-amber-800" data-testid="batch-not-connected">
          Not connected: {summary.not_connected.join(", ")}. The proposal was made without it.
        </p>
      ) : null}
      {summary.notes.map((note, index) => (
        <p key={index} className="mt-1 break-words text-xs">
          {note}
        </p>
      ))}
    </div>
  );
}

type PanelProps = { brandId: string; timezone: string; today: string };

export function BatchPanel({ brandId, timezone, today }: PanelProps) {
  const { can } = useSession();
  const admin = can("admin");
  const client = useQueryClient();
  const toast = useToast();
  const showError = useErrorToast();
  const comingWeek = addDays(mondayOf(today), 7);
  const batches = useBatches(brandId);
  const [chosenId, setChosenId] = useState<string | null>(null);
  const [proposeJobId, setProposeJobId] = useState<string | null>(null);
  const [produceJobId, setProduceJobId] = useState<string | null>(null);

  const list = useMemo(() => batches.data?.items ?? [], [batches.data]);
  const defaultId = list.find((batch) => batch.week_start === comingWeek)?.id ?? list[0]?.id ?? null;
  const batchId = chosenId && list.some((batch) => batch.id === chosenId) ? chosenId : defaultId;
  const batchQuery = useBatch(batchId);
  const batch = batchQuery.data ?? null;

  // after a reload, a run still going on is picked up from the batch
  const liveProposeJob = proposeJobId ?? (batch?.status === "proposing" ? batch.job_id : null);
  const liveProduceJob = produceJobId ?? (batch?.status === "producing" ? batch.produce_job_id : null);

  const refreshAll = () => {
    void client.invalidateQueries({ queryKey: calendarKeys.all });
    void client.invalidateQueries({ queryKey: keys.posts() });
  };

  const propose = useJob(liveProposeJob, (job) => {
    refreshAll();
    if (job.status === "succeeded") toast.show("The week is proposed. Curate each slot, then produce.", "success");
  });
  const produce = useJob(liveProduceJob, (job) => {
    refreshAll();
    if (job.status === "succeeded") toast.show("Accepted slots are produced", "success");
    else toast.show("Production ended with problems. See each slot.", "error");
  });

  useEffect(() => {
    setChosenId(null);
    setProposeJobId(null);
    setProduceJobId(null);
  }, [brandId]);

  const start = useMutation({
    mutationFn: (body: BatchCreate) => api.post<BatchStarted>("/weekly-batches", body),
    onSuccess: (started) => {
      setChosenId(started.batch_id);
      setProposeJobId(started.job_id);
      void client.invalidateQueries({ queryKey: calendarKeys.batches(brandId) });
    },
  });

  const curate = useMutation({
    mutationFn: ({ item, action }: { item: WeeklyBatchItem; action: CurateAction; done?: () => void }) =>
      api.post<WeeklyBatchItem>(`/weekly-batches/${encodeURIComponent(batch?.id ?? "")}/items/${encodeURIComponent(item.id)}/curate`, action),
    onSuccess: (saved, variables) => {
      client.setQueryData<WeeklyBatch>(calendarKeys.batch(batch?.id ?? ""), (current) =>
        current ? { ...current, items: current.items.map((entry) => (entry.id === saved.id ? saved : entry)) } : current,
      );
      variables.done?.();
      void client.invalidateQueries({ queryKey: calendarKeys.slots(brandId) });
      void client.invalidateQueries({ queryKey: calendarKeys.batches(brandId) });
    },
    onError: showError,
  });

  const startProduce = useMutation({
    mutationFn: ({ body }: { body: BatchProduce; itemId?: string }) => api.post<BatchProduced>(`/weekly-batches/${encodeURIComponent(batch?.id ?? "")}/produce`, body),
    onSuccess: (started) => {
      setProduceJobId(started.job_id);
      refreshAll();
    },
    onError: showError,
  });

  if (batches.isPending) return <Loading label="Loading weekly batches…" />;
  if (batches.error) return <ErrorNote error={batches.error} onRetry={() => void batches.refetch()} />;

  const proposing = propose.running || batch?.status === "proposing";
  const producing = produce.running || batch?.status === "producing";
  const ready = (batch?.items ?? []).filter((item) => item.decision === "accepted" && item.state === "curating");
  const comingBatch = list.find((entry) => entry.week_start === comingWeek);
  const comingLocked = comingBatch ? comingBatch.status === "producing" || comingBatch.status === "produced" || (comingBatch.counts.produced ?? 0) > 0 : false;

  return (
    <div className="grid min-w-0 gap-4" data-testid="batch-panel">
      <Section
        title="Weekly batch"
        testId="batch-header"
        note={`The coming week is ${dayLabel(comingWeek, true)} to ${dayLabel(addDays(comingWeek, 6), true)}. Nothing is produced until you confirm.`}
        actions={
          admin ? (
            <Button
              data-testid="propose-week"
              loading={start.isPending || proposing}
              disabled={producing || comingLocked}
              title={comingLocked ? "The coming week already has produced posts." : undefined}
              onClick={() => start.mutate({ brand_id: brandId })}
            >
              {comingBatch ? "Propose next week again" : "Propose next week"}
            </Button>
          ) : null
        }
      >
        {!admin ? <p className="mb-3 rounded-md bg-slate-50 px-3 py-2 text-xs text-slate-600">Only an admin proposes, curates and produces the weekly batch.</p> : null}
        {start.error ? <ErrorNote error={start.error} onRetry={() => start.mutate({ brand_id: brandId })} retryTestId="propose-retry" /> : null}
        {list.length > 1 ? (
          <div className="max-w-xs">
            <Field label="Week">
              {(id) => (
                <Select id={id} data-testid="batch-week" value={batchId ?? ""} onChange={(event) => setChosenId(event.target.value)}>
                  {list.map((entry) => (
                    <option key={entry.id} value={entry.id}>
                      {dayLabel(entry.week_start, true)} – {dayLabel(entry.week_end)}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          </div>
        ) : null}
        {propose.job && (proposing || propose.job.status !== "succeeded") ? (
          <div className="mt-3 grid gap-2">
            <p className="text-sm font-medium text-slate-800">Proposing the week</p>
            <StepProgress steps={propose.job.steps} testId="batch-progress" />
            {propose.job.status === "failed" || propose.job.status === "cancelled" ? (
              <JobError job={propose.job} retryTestId="propose-retry" onRetry={admin ? () => start.mutate({ brand_id: brandId }) : undefined} />
            ) : null}
          </div>
        ) : liveProposeJob && proposing ? (
          <div className="mt-3">
            <StepProgress steps={[]} testId="batch-progress" />
          </div>
        ) : null}
      </Section>

      {!batch ? (
        batchQuery.isPending && batchId ? (
          <Loading label="Loading the batch…" />
        ) : batchQuery.error ? (
          <ErrorNote error={batchQuery.error} onRetry={() => void batchQuery.refetch()} />
        ) : (
          <EmptyState
            testId="batch-empty"
            title="No weekly batch yet"
            text={admin ? "“Propose next week” suggests a topic for every open slot of the coming week from your backlog, your properties and the brand's strategy." : "An admin proposes the coming week; it shows here for curation."}
          />
        )
      ) : (
        <Section
          title={`Week of ${dayLabel(batch.week_start, true)}`}
          testId="batch-view"
          note={`Status: ${batch.status}. Times in ${timezone}.`}
          actions={
            admin ? (
              <Button
                data-testid="batch-produce"
                disabled={ready.length === 0 || producing || proposing}
                loading={startProduce.isPending && !startProduce.variables?.itemId}
                onClick={() => startProduce.mutate({ body: {} })}
              >
                {ready.length > 0 ? `Produce accepted (${ready.length})` : "Produce accepted"}
              </Button>
            ) : null
          }
        >
          <div data-batch-id={batch.id} data-status={batch.status} className="grid min-w-0 gap-3">
            <Summary batch={batch} />
            {produce.job && (producing || produce.job.status !== "succeeded") ? (
              <div className="grid gap-2">
                <p className="text-sm font-medium text-slate-800">Producing the accepted slots</p>
                <StepProgress steps={produce.job.steps} testId="batch-produce-progress" />
                {produce.job.status === "failed" || produce.job.status === "cancelled" ? <JobError job={produce.job} retryTestId="produce-retry" /> : null}
              </div>
            ) : null}
            {batch.items.length === 0 ? (
              proposing ? (
                <Loading label="Waiting for the proposal…" />
              ) : (
                <EmptyState testId="batch-no-items" title="No open slot in this week" text="Add a cadence rule or a slot, then propose the week again." />
              )
            ) : (
              <ol className="grid min-w-0 gap-3" data-testid="batch-items">
                {batch.items.map((item) => (
                  <BatchItem
                    key={item.id}
                    batch={batch}
                    item={item}
                    timezone={timezone}
                    admin={admin}
                    frozen={producing || proposing}
                    curating={curate.isPending ? (curate.variables?.item.id ?? null) : null}
                    onCurate={(entry, action, done) => curate.mutate({ item: entry, action, done })}
                    retrying={startProduce.isPending ? (startProduce.variables?.itemId ?? null) : null}
                    onRetry={(entry) => startProduce.mutate({ body: { item_ids: [entry.id] }, itemId: entry.id })}
                  />
                ))}
              </ol>
            )}
          </div>
        </Section>
      )}
    </div>
  );
}
