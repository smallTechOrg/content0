// A slot's details (topic, status, post, failure and retry; admin edits and removal) and the "Add slot" form.
import { useMutation } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link } from "react-router";

import { api, ApiError } from "../../api/client";
import type { BatchProduced, CalendarSlot, Channel, Deleted, Idea, RequestFormat, SlotCreate, SlotUpdate, Theme, WeeklyBatch } from "../../api/types";
import { useMaking, useSession } from "../../app/session";
import { Badge, Button, Dialog, ErrorNote, Field, Select, TextArea, TextInput, useToast } from "../../ui";
import { ALL_CHANNELS, channelName, formatName, linkButtonClass } from "../posts/shared";
import { useBrandPillars, useIdeas } from "./api";
import { dayLabel, isDate, shownLabel, shownStatus, shownTone, TIME_RE } from "./model";
import { PillarInput, REQUEST_FORMATS, useErrorToast, useRefreshCalendar } from "./parts";

const TOPIC_MAX = 2000;

/** Produce one failed slot again: the item of its batch is produced on its own (A77). */
export function useRetrySlot(onStarted: (jobId: string) => void) {
  const toast = useToast();
  const showError = useErrorToast();
  const refresh = useRefreshCalendar();
  return useMutation({
    mutationFn: async (slot: CalendarSlot) => {
      const missing = new ApiError(404, "not_found", "This slot is not part of a weekly batch any more.", "Open the Weekly batch tab and produce it from there.");
      if (!slot.batch_id) throw missing;
      const batch = await api.get<WeeklyBatch>(`/weekly-batches/${encodeURIComponent(slot.batch_id)}`);
      const item = batch.items.find((entry) => entry.slot_id === slot.id);
      if (!item) throw missing;
      return api.post<BatchProduced>(`/weekly-batches/${encodeURIComponent(slot.batch_id)}/produce`, { item_ids: [item.id] });
    },
    onSuccess: (started) => {
      toast.show("Producing the slot again", "info");
      onStarted(started.job_id);
      void refresh();
    },
    onError: showError,
  });
}

type DetailProps = {
  slot: CalendarSlot;
  themes: Theme[];
  timezone: string;
  onClose: () => void;
  onRetryStarted: (jobId: string) => void;
};

export function SlotDialog({ slot, themes, timezone, onClose, onRetryStarted }: DetailProps) {
  const { can } = useSession();
  const admin = can("admin");
  const making = useMaking(); // topics are for posts the agent makes
  const canUpload = can("editor") && !slot.post_id;
  const toast = useToast();
  const refresh = useRefreshCalendar();
  const pillars = useBrandPillars(slot.brand_id);
  const ideas = useIdeas(admin ? slot.brand_id : "", "", "");
  // the parent keys this dialog by slot id, so these start from the slot each time it opens
  const [topic, setTopic] = useState(slot.topic ?? "");
  const [pillar, setPillar] = useState(slot.pillar ?? "");
  const [format, setFormat] = useState<RequestFormat>(slot.format);
  const [ideaId, setIdeaId] = useState("");
  const [confirmRemove, setConfirmRemove] = useState(false);
  const retry = useRetrySlot((jobId) => {
    onRetryStarted(jobId);
    onClose();
  });

  const save = useMutation({
    mutationFn: (body: SlotUpdate) => api.patch<CalendarSlot>(`/calendar/slots/${encodeURIComponent(slot.id)}`, body),
    onSuccess: () => {
      toast.show("Slot saved", "success");
      void refresh();
      onClose();
    },
  });
  const remove = useMutation({
    mutationFn: () => api.delete<Deleted>(`/calendar/slots/${encodeURIComponent(slot.id)}`),
    onSuccess: () => {
      toast.show("Slot removed", "success");
      void refresh();
      onClose();
    },
  });

  const status = shownStatus(slot);
  const theme = themes.find((item) => item.id === slot.theme_id);
  const removable = admin && !slot.post_id;
  const editable = removable && making;
  const usable: Idea[] = (ideas.data?.items ?? []).filter((idea) => idea.status === "new" || idea.status === "shortlisted");
  const topicTrim = topic.trim();
  const topicError = topicTrim && topicTrim.length < 3 ? "At least 3 characters." : topic.length > TOPIC_MAX ? `At most ${TOPIC_MAX} characters.` : undefined;

  const submit = () => {
    if (topicError) return;
    const body: SlotUpdate = {};
    if (topicTrim && topicTrim !== (slot.topic ?? "")) body.topic = topicTrim;
    if (pillar.trim() && pillar.trim() !== (slot.pillar ?? "")) body.pillar = pillar.trim();
    if (format !== slot.format) body.format = format;
    if (Object.keys(body).length === 0) {
      onClose();
      return;
    }
    save.mutate(body);
  };

  return (
    <Dialog open title={`${dayLabel(slot.local_date, true)}, ${slot.local_time} · ${channelName(slot.channel)}`} onClose={onClose} testId="slot-dialog">
      <div className="grid min-w-0 gap-3" data-slot-id={slot.id}>
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge tone={shownTone(status)} data-testid="slot-status" data-status={status}>
            {shownLabel(status)}
          </Badge>
          <Badge tone="neutral">{formatName(slot.format)}</Badge>
          <Badge tone="neutral">{slot.origin === "manual" ? "Added by hand" : "From the cadence"}</Badge>
          {slot.pillar ? <Badge tone="neutral">{slot.pillar}</Badge> : null}
          {theme ? <Badge tone="info">Theme: {theme.name}</Badge> : null}
        </div>
        <p className="text-xs text-slate-500">Times are in {timezone}.</p>
        {slot.topic ? (
          <div>
            <p className="text-xs font-medium uppercase tracking-wide text-slate-500">Topic</p>
            <p className="whitespace-pre-wrap break-words text-slate-900" data-testid="slot-topic-shown">
              {slot.topic}
            </p>
          </div>
        ) : making ? (
          <p className="text-slate-600">No topic yet. The weekly proposal fills open slots.</p>
        ) : slot.post_id ? null : (
          <p className="text-slate-600">Nothing is planned for this time yet.</p>
        )}
        {slot.direction.angle || slot.direction.notes ? (
          <div className="text-xs text-slate-600">
            {slot.direction.angle ? <p className="break-words">Angle: {slot.direction.angle}</p> : null}
            {slot.direction.notes ? <p className="whitespace-pre-wrap break-words">Notes: {slot.direction.notes}</p> : null}
          </div>
        ) : null}
        {slot.post_id ? (
          <Link to={`/posts/${slot.post_id}`} data-testid="slot-post-link" className={linkButtonClass("primary")}>
            Open the post
          </Link>
        ) : canUpload ? (
          <p className="text-sm text-slate-700">
            Made the post elsewhere?{" "}
            <Link
              to={`/add?tab=upload&slot=${encodeURIComponent(slot.id)}&date=${encodeURIComponent(slot.local_date)}&channel=${encodeURIComponent(slot.channel)}`}
              data-testid="slot-upload"
              className="font-medium text-indigo-700 underline"
            >
              Upload
            </Link>{" "}
            it for this slot.
          </p>
        ) : null}
        {slot.error ? (
          <div data-testid="slot-error" className="rounded-md border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900" role="alert">
            <p className="font-medium">{slot.error.message}</p>
            {slot.error.hint ? <p className="mt-1">{slot.error.hint}</p> : null}
            {admin && slot.batch_id ? (
              <Button size="sm" variant="secondary" className="mt-2" data-testid="slot-retry" loading={retry.isPending} onClick={() => retry.mutate(slot)}>
                Try again
              </Button>
            ) : null}
          </div>
        ) : null}

        {editable ? (
          <form
            className="grid min-w-0 gap-3 border-t border-slate-200 pt-3"
            noValidate
            onSubmit={(event) => {
              event.preventDefault();
              submit();
            }}
          >
            <Field label="Topic" error={topicError}>
              {(id) => <TextArea id={id} rows={3} data-testid="slot-topic" value={topic} placeholder="What should this post be about?" onChange={(event) => setTopic(event.target.value)} />}
            </Field>
            <div className="grid min-w-0 grid-cols-2 gap-3">
              <Field label="Pillar">
                {(id) => <PillarInput id={id} testId="slot-pillar" value={pillar} pillars={pillars} onChange={setPillar} />}
              </Field>
              <Field label="Format">
                {(id) => (
                  <Select id={id} data-testid="slot-format" value={format} onChange={(event) => setFormat(event.target.value as RequestFormat)}>
                    {REQUEST_FORMATS.map((key) => (
                      <option key={key} value={key}>
                        {formatName(key)}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
            </div>
            {save.error ? <ErrorNote error={save.error} /> : null}
            <div className="flex flex-wrap gap-2">
              <Button type="submit" size="sm" data-testid="slot-save" loading={save.isPending && save.variables?.idea_id === undefined}>
                Save slot
              </Button>
            </div>
            {usable.length > 0 ? (
              <div className="flex min-w-0 flex-wrap items-end gap-2">
                <div className="min-w-0 flex-1">
                  <Field label="Or use a backlog idea">
                    {(id) => (
                      <Select id={id} data-testid="slot-idea" value={ideaId} onChange={(event) => setIdeaId(event.target.value)}>
                        <option value="">Choose an idea…</option>
                        {usable.map((idea) => (
                          <option key={idea.id} value={idea.id}>
                            {idea.pinned ? "Pinned: " : ""}
                            {idea.text.length > 90 ? `${idea.text.slice(0, 90)}…` : idea.text}
                          </option>
                        ))}
                      </Select>
                    )}
                  </Field>
                </div>
                <Button size="sm" variant="secondary" data-testid="slot-idea-use" disabled={!ideaId} loading={save.isPending && save.variables?.idea_id !== undefined} onClick={() => save.mutate({ idea_id: ideaId })}>
                  Use idea
                </Button>
              </div>
            ) : null}
          </form>
        ) : null}
        {removable ? (
          <>
            <div className="flex flex-wrap items-center gap-2 border-t border-slate-200 pt-3">
              {confirmRemove ? (
                <>
                  <span className="text-sm text-slate-700">Remove this slot from the calendar?</span>
                  <Button size="sm" variant="danger" data-testid="slot-remove-confirm" loading={remove.isPending} onClick={() => remove.mutate()}>
                    Remove
                  </Button>
                  <Button size="sm" variant="secondary" onClick={() => setConfirmRemove(false)}>
                    Keep it
                  </Button>
                </>
              ) : (
                <Button size="sm" variant="ghost" data-testid="slot-remove" onClick={() => setConfirmRemove(true)}>
                  Remove slot
                </Button>
              )}
            </div>
            {remove.error ? <ErrorNote error={remove.error} /> : null}
          </>
        ) : null}
        <div className="flex justify-end">
          <Button variant="secondary" size="sm" data-testid="slot-close" onClick={onClose}>
            Close
          </Button>
        </div>
      </div>
    </Dialog>
  );
}

export function AddSlotDialog({ open, brandId, date, onClose }: { open: boolean; brandId: string; date: string; onClose: () => void }) {
  const toast = useToast();
  const refresh = useRefreshCalendar();
  const pillars = useBrandPillars(brandId);
  const [form, setForm] = useState({ date, time: "09:00", channel: "linkedin" as Channel, format: "auto" as RequestFormat, pillar: "", topic: "" });

  useEffect(() => {
    if (open) setForm((value) => ({ ...value, date, pillar: "", topic: "" }));
  }, [open, date]);

  const create = useMutation({
    mutationFn: (body: SlotCreate) => api.post<CalendarSlot>("/calendar/slots", body),
    onSuccess: () => {
      toast.show("Slot added", "success");
      void refresh();
      onClose();
    },
  });

  const dateError = isDate(form.date) ? undefined : "Choose a date.";
  const timeError = TIME_RE.test(form.time) ? undefined : "Use HH:MM.";
  const topic = form.topic.trim();
  const topicError = topic && topic.length < 3 ? "At least 3 characters." : undefined;
  const invalid = Boolean(dateError || timeError || topicError);

  return (
    <Dialog open={open} title="Add a slot" onClose={onClose} testId="slot-add-dialog">
      <form
        className="grid min-w-0 gap-3 sm:grid-cols-2"
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          if (invalid) return;
          create.mutate({
            brand_id: brandId,
            date: form.date,
            time: form.time,
            channel: form.channel,
            format: form.format,
            ...(form.pillar.trim() ? { pillar: form.pillar.trim() } : {}),
            ...(topic ? { topic } : {}),
          });
        }}
      >
        <Field label="Date" error={dateError}>
          {(id) => <TextInput id={id} type="date" data-testid="slot-add-date" value={form.date} onChange={(event) => setForm({ ...form, date: event.target.value })} />}
        </Field>
        <Field label="Time" error={timeError}>
          {(id) => <TextInput id={id} type="time" data-testid="slot-add-time" value={form.time} onChange={(event) => setForm({ ...form, time: event.target.value })} />}
        </Field>
        <Field label="Channel">
          {(id) => (
            <Select id={id} data-testid="slot-add-channel" value={form.channel} onChange={(event) => setForm({ ...form, channel: event.target.value as Channel })}>
              {ALL_CHANNELS.map((channel) => (
                <option key={channel} value={channel}>
                  {channelName(channel)}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Format">
          {(id) => (
            <Select id={id} data-testid="slot-add-format" value={form.format} onChange={(event) => setForm({ ...form, format: event.target.value as RequestFormat })}>
              {REQUEST_FORMATS.map((key) => (
                <option key={key} value={key}>
                  {formatName(key)}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <div className="sm:col-span-2">
          <Field label="Pillar (optional)">
            {(id) => <PillarInput id={id} testId="slot-add-pillar" value={form.pillar} pillars={pillars} onChange={(pillar) => setForm({ ...form, pillar })} />}
          </Field>
        </div>
        <div className="sm:col-span-2">
          <Field label="Topic (optional)" error={topicError}>
            {(id) => <TextArea id={id} rows={2} data-testid="slot-add-topic" value={form.topic} maxLength={TOPIC_MAX} onChange={(event) => setForm({ ...form, topic: event.target.value })} />}
          </Field>
        </div>
        {create.error ? (
          <div className="sm:col-span-2">
            <ErrorNote error={create.error} />
          </div>
        ) : null}
        <div className="flex flex-wrap justify-end gap-2 sm:col-span-2">
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" data-testid="slot-add-save" loading={create.isPending} disabled={invalid}>
            Add slot
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
