// The cadence editor: per brand, which channel posts on which weekday at what time, in which format, with an
// optional pillar. Admins edit; editors and viewers see it read-only.
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../../api/client";
import type { CadenceRule, CadenceRuleCreate, CadenceRuleUpdate, Channel, Deleted, RequestFormat, Weekday } from "../../api/types";
import { useSession } from "../../app/session";
import { Badge, Button, ConfirmDialog, EmptyState, ErrorNote, Field, Select, TextInput, useToast } from "../../ui";
import { ALL_CHANNELS, channelName, formatName, Loading, Section } from "../posts/shared";
import { useBrandPillars, useCadence } from "./api";
import { TIME_RE, WEEKDAYS, weekdayName } from "./model";
import { PillarInput, ReadOnlyNote, REQUEST_FORMATS, useErrorToast, useRefreshCalendar } from "./parts";

type RuleForm = { channel: Channel; weekday: Weekday; time: string; format: RequestFormat; pillar: string };

const EMPTY: RuleForm = { channel: "linkedin", weekday: 1, time: "09:00", format: "auto", pillar: "" };

function RuleEditor({ initial, pillars, busy, error, onSave, onCancel }: { initial: RuleForm; pillars: string[]; busy: boolean; error: unknown; onSave: (form: RuleForm) => void; onCancel: () => void }) {
  const [form, setForm] = useState<RuleForm>(initial);
  const timeError = TIME_RE.test(form.time) ? undefined : "Use HH:MM, for example 09:00.";
  return (
    <form
      data-testid="cadence-form"
      className="grid min-w-0 gap-3 rounded-md border border-indigo-200 bg-indigo-50/40 p-3 sm:grid-cols-5"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        if (!timeError) onSave(form);
      }}
    >
      <Field label="Channel">
        {(id) => (
          <Select id={id} data-testid="cadence-channel" value={form.channel} onChange={(event) => setForm({ ...form, channel: event.target.value as Channel })}>
            {ALL_CHANNELS.map((channel) => (
              <option key={channel} value={channel}>
                {channelName(channel)}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <Field label="Weekday">
        {(id) => (
          <Select id={id} data-testid="cadence-weekday" value={form.weekday} onChange={(event) => setForm({ ...form, weekday: Number(event.target.value) as Weekday })}>
            {WEEKDAYS.map((day) => (
              <option key={day.key} value={day.key}>
                {day.long}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <Field label="Time" error={timeError}>
        {(id) => <TextInput id={id} type="time" data-testid="cadence-time" value={form.time} onChange={(event) => setForm({ ...form, time: event.target.value })} />}
      </Field>
      <Field label="Format">
        {(id) => (
          <Select id={id} data-testid="cadence-format" value={form.format} onChange={(event) => setForm({ ...form, format: event.target.value as RequestFormat })}>
            {REQUEST_FORMATS.map((format) => (
              <option key={format} value={format}>
                {formatName(format)}
              </option>
            ))}
          </Select>
        )}
      </Field>
      <Field label="Pillar (optional)">
        {(id) => <PillarInput id={id} testId="cadence-pillar" value={form.pillar} pillars={pillars} onChange={(pillar) => setForm({ ...form, pillar })} />}
      </Field>
      {error ? (
        <div className="sm:col-span-5">
          <ErrorNote error={error} />
        </div>
      ) : null}
      <div className="flex flex-wrap gap-2 sm:col-span-5">
        <Button type="submit" size="sm" data-testid="cadence-save" loading={busy} disabled={Boolean(timeError)}>
          Save rule
        </Button>
        <Button variant="secondary" size="sm" data-testid="cadence-cancel" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

export function CadencePanel({ brandId }: { brandId: string }) {
  const { can } = useSession();
  const admin = can("admin");
  const toast = useToast();
  const showError = useErrorToast();
  const refresh = useRefreshCalendar();
  const pillars = useBrandPillars(brandId);
  const query = useCadence(brandId);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<CadenceRule | null>(null);

  const create = useMutation({
    mutationFn: (body: CadenceRuleCreate) => api.post<CadenceRule>("/calendar/cadence", body),
    onSuccess: () => {
      setAdding(false);
      toast.show("Cadence rule added", "success");
      void refresh();
    },
  });
  const update = useMutation({
    mutationFn: ({ id, body }: { id: string; body: CadenceRuleUpdate }) => api.patch<CadenceRule>(`/calendar/cadence/${encodeURIComponent(id)}`, body),
    onSuccess: () => {
      setEditing(null);
      toast.show("Cadence rule saved", "success");
      void refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.delete<Deleted>(`/calendar/cadence/${encodeURIComponent(id)}`),
    onSuccess: () => {
      setDeleting(null);
      toast.show("Cadence rule deleted", "success");
      void refresh();
    },
    onError: (error) => {
      setDeleting(null);
      showError(error);
    },
  });

  const toBody = (form: RuleForm) => ({ channel: form.channel, weekday: form.weekday, time: form.time, format: form.format, ...(form.pillar.trim() ? { pillar: form.pillar.trim() } : {}) });
  const rules = query.data?.items ?? [];

  return (
    <Section
      title="Cadence"
      testId="cadence-panel"
      note="Each rule makes an open slot every week. Times are in the calendar's time zone."
      actions={
        admin && !adding ? (
          <Button
            size="sm"
            data-testid="cadence-add"
            onClick={() => {
              create.reset();
              setEditing(null);
              setAdding(true);
            }}
          >
            Add rule
          </Button>
        ) : null
      }
    >
      {!admin ? <ReadOnlyNote testId="cadence-readonly" text="Only an admin changes the cadence." /> : null}
      {adding ? (
        <div className="mt-3">
          <RuleEditor initial={EMPTY} pillars={pillars} busy={create.isPending} error={create.error} onCancel={() => setAdding(false)} onSave={(form) => create.mutate({ brand_id: brandId, ...toBody(form) })} />
        </div>
      ) : null}
      <div className="mt-3">
        {query.isPending ? (
          <Loading label="Loading the cadence…" />
        ) : query.error ? (
          <ErrorNote error={query.error} onRetry={() => void query.refetch()} />
        ) : rules.length === 0 ? (
          <EmptyState testId="cadence-empty" title="No cadence yet" text={admin ? "Add a rule such as LinkedIn, Tuesday, 09:00 to get open slots every week." : "An admin sets the cadence; the calendar then shows open slots every week."} />
        ) : (
          <ul className="divide-y divide-slate-100 rounded-md border border-slate-200" data-testid="cadence-list">
            {rules.map((rule) =>
              editing === rule.id ? (
                <li key={rule.id} className="p-2">
                  <RuleEditor
                    initial={{ channel: rule.channel, weekday: rule.weekday, time: rule.time, format: rule.format, pillar: rule.pillar ?? "" }}
                    pillars={pillars}
                    busy={update.isPending}
                    error={update.error}
                    onCancel={() => setEditing(null)}
                    onSave={(form) => update.mutate({ id: rule.id, body: toBody(form) })}
                  />
                </li>
              ) : (
                <li key={rule.id} data-testid="cadence-row" data-rule-id={rule.id} data-channel={rule.channel} data-weekday={rule.weekday} data-time={rule.time} className="flex flex-wrap items-center gap-x-3 gap-y-2 px-3 py-2 text-sm">
                  <span className="min-w-0 flex-1">
                    <span className="font-medium text-slate-900">{channelName(rule.channel)}</span> · {weekdayName(rule.weekday)} {rule.time} · {formatName(rule.format)}
                    {rule.pillar ? <span className="text-slate-600"> · {rule.pillar}</span> : null}
                  </span>
                  {!rule.active ? <Badge tone="neutral">Paused</Badge> : null}
                  {admin ? (
                    <span className="flex flex-wrap gap-1">
                      <Button
                        variant="ghost"
                        size="sm"
                        data-testid="cadence-active"
                        loading={update.isPending && update.variables?.id === rule.id && update.variables.body.active !== undefined}
                        onClick={() => update.mutate({ id: rule.id, body: { active: !rule.active } }, { onError: showError })}
                      >
                        {rule.active ? "Pause" : "Resume"}
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        data-testid="cadence-edit"
                        onClick={() => {
                          update.reset();
                          setAdding(false);
                          setEditing(rule.id);
                        }}
                      >
                        Edit
                      </Button>
                      <Button variant="ghost" size="sm" data-testid="cadence-delete" onClick={() => setDeleting(rule)}>
                        Delete
                      </Button>
                    </span>
                  ) : null}
                </li>
              ),
            )}
          </ul>
        )}
      </div>
      <ConfirmDialog
        open={deleting !== null}
        title="Delete this cadence rule?"
        confirmLabel="Delete rule"
        danger
        busy={remove.isPending}
        onCancel={() => setDeleting(null)}
        onConfirm={() => deleting && remove.mutate(deleting.id)}
      >
        Its open future slots are removed. Slots with a topic or a post stay.
      </ConfirmDialog>
    </Section>
  );
}
