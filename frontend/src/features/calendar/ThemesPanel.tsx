// Themes: a name, an optional pillar, a date range and notes. Shown as bands on the calendar; admins edit.
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../../api/client";
import type { Deleted, Theme, ThemeCreate, ThemeUpdate } from "../../api/types";
import { useSession } from "../../app/session";
import { Button, ConfirmDialog, EmptyState, ErrorNote, Field, TextArea, TextInput, useToast } from "../../ui";
import { Loading, Section } from "../posts/shared";
import { useBrandPillars, useThemes } from "./api";
import { dayLabel, isDate } from "./model";
import { PillarInput, ReadOnlyNote, useErrorToast, useRefreshCalendar } from "./parts";

type ThemeForm = { name: string; pillar: string; starts_on: string; ends_on: string; notes: string };

function ThemeEditor({ initial, pillars, busy, error, onSave, onCancel }: { initial: ThemeForm; pillars: string[]; busy: boolean; error: unknown; onSave: (form: ThemeForm) => void; onCancel: () => void }) {
  const [form, setForm] = useState<ThemeForm>(initial);
  const problems: Partial<Record<keyof ThemeForm, string>> = {};
  if (!form.name.trim()) problems.name = "Give the theme a name.";
  if (!isDate(form.starts_on)) problems.starts_on = "Choose the first day.";
  if (!isDate(form.ends_on)) problems.ends_on = "Choose the last day.";
  else if (isDate(form.starts_on) && form.ends_on < form.starts_on) problems.ends_on = "The theme cannot end before it starts.";
  const invalid = Object.keys(problems).length > 0;
  return (
    <form
      data-testid="theme-form"
      className="grid min-w-0 gap-3 rounded-md border border-indigo-200 bg-indigo-50/40 p-3 sm:grid-cols-2"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        if (!invalid) onSave(form);
      }}
    >
      <Field label="Name" error={form.name ? problems.name : undefined}>
        {(id) => <TextInput id={id} data-testid="theme-name" value={form.name} maxLength={120} onChange={(event) => setForm({ ...form, name: event.target.value })} />}
      </Field>
      <Field label="Pillar (optional)">
        {(id) => <PillarInput id={id} testId="theme-pillar" value={form.pillar} pillars={pillars} onChange={(pillar) => setForm({ ...form, pillar })} />}
      </Field>
      <Field label="First day" error={form.starts_on ? problems.starts_on : undefined}>
        {(id) => <TextInput id={id} type="date" data-testid="theme-starts" value={form.starts_on} onChange={(event) => setForm({ ...form, starts_on: event.target.value })} />}
      </Field>
      <Field label="Last day" error={form.ends_on ? problems.ends_on : undefined}>
        {(id) => <TextInput id={id} type="date" data-testid="theme-ends" value={form.ends_on} onChange={(event) => setForm({ ...form, ends_on: event.target.value })} />}
      </Field>
      <div className="sm:col-span-2">
        <Field label="Notes (optional)" hint="What the agent should keep in mind on these dates.">
          {(id) => <TextArea id={id} rows={2} data-testid="theme-notes" value={form.notes} maxLength={2000} onChange={(event) => setForm({ ...form, notes: event.target.value })} />}
        </Field>
      </div>
      {error ? (
        <div className="sm:col-span-2">
          <ErrorNote error={error} />
        </div>
      ) : null}
      <div className="flex flex-wrap gap-2 sm:col-span-2">
        <Button type="submit" size="sm" data-testid="theme-save" loading={busy} disabled={invalid}>
          Save theme
        </Button>
        <Button variant="secondary" size="sm" data-testid="theme-cancel" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

export function ThemesPanel({ brandId, today }: { brandId: string; today: string }) {
  const { can } = useSession();
  const admin = can("admin");
  const toast = useToast();
  const showError = useErrorToast();
  const refresh = useRefreshCalendar();
  const pillars = useBrandPillars(brandId);
  const query = useThemes(brandId);
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<Theme | null>(null);

  const create = useMutation({
    mutationFn: (body: ThemeCreate) => api.post<Theme>("/calendar/themes", body),
    onSuccess: () => {
      setAdding(false);
      toast.show("Theme added", "success");
      void refresh();
    },
  });
  const update = useMutation({
    mutationFn: ({ id, body }: { id: string; body: ThemeUpdate }) => api.patch<Theme>(`/calendar/themes/${encodeURIComponent(id)}`, body),
    onSuccess: () => {
      setEditing(null);
      toast.show("Theme saved", "success");
      void refresh();
    },
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.delete<Deleted>(`/calendar/themes/${encodeURIComponent(id)}`),
    onSuccess: () => {
      setDeleting(null);
      toast.show("Theme deleted", "success");
      void refresh();
    },
    onError: (error) => {
      setDeleting(null);
      showError(error);
    },
  });

  const toBody = (form: ThemeForm) => ({
    name: form.name.trim(),
    starts_on: form.starts_on,
    ends_on: form.ends_on,
    notes: form.notes.trim(),
    ...(form.pillar.trim() ? { pillar: form.pillar.trim() } : {}),
  });
  const themes = query.data?.items ?? [];

  return (
    <Section
      title="Themes"
      testId="themes-panel"
      note="Themes inform the weekly proposal for dates inside their range; they do not force topics."
      actions={
        admin && !adding ? (
          <Button
            size="sm"
            data-testid="theme-add"
            onClick={() => {
              create.reset();
              setEditing(null);
              setAdding(true);
            }}
          >
            Add theme
          </Button>
        ) : null
      }
    >
      {!admin ? <ReadOnlyNote testId="themes-readonly" text="Only an admin changes themes." /> : null}
      {adding ? (
        <div className="mt-3">
          <ThemeEditor
            initial={{ name: "", pillar: "", starts_on: today, ends_on: today, notes: "" }}
            pillars={pillars}
            busy={create.isPending}
            error={create.error}
            onCancel={() => setAdding(false)}
            onSave={(form) => create.mutate({ brand_id: brandId, ...toBody(form) })}
          />
        </div>
      ) : null}
      <div className="mt-3">
        {query.isPending ? (
          <Loading label="Loading themes…" />
        ) : query.error ? (
          <ErrorNote error={query.error} onRetry={() => void query.refetch()} />
        ) : themes.length === 0 ? (
          <EmptyState testId="themes-empty" title="No themes yet" text="A theme such as a launch month or an event week shows as a band on the calendar." />
        ) : (
          <ul className="divide-y divide-slate-100 rounded-md border border-slate-200" data-testid="themes-list">
            {themes.map((theme) =>
              editing === theme.id ? (
                <li key={theme.id} className="p-2">
                  <ThemeEditor
                    initial={{ name: theme.name, pillar: theme.pillar ?? "", starts_on: theme.starts_on, ends_on: theme.ends_on, notes: theme.notes }}
                    pillars={pillars}
                    busy={update.isPending}
                    error={update.error}
                    onCancel={() => setEditing(null)}
                    onSave={(form) => update.mutate({ id: theme.id, body: toBody(form) })}
                  />
                </li>
              ) : (
                <li key={theme.id} data-testid="theme-row" data-theme-id={theme.id} className="flex flex-wrap items-start gap-x-3 gap-y-2 px-3 py-2 text-sm">
                  <div className="min-w-0 flex-1">
                    <p className="break-words font-medium text-slate-900">{theme.name}</p>
                    <p className="text-xs text-slate-600">
                      {dayLabel(theme.starts_on, true)} – {dayLabel(theme.ends_on, true)}
                      {theme.pillar ? ` · ${theme.pillar}` : ""}
                    </p>
                    {theme.notes ? <p className="mt-1 whitespace-pre-wrap break-words text-xs text-slate-600">{theme.notes}</p> : null}
                  </div>
                  {admin ? (
                    <span className="flex flex-wrap gap-1">
                      <Button
                        variant="ghost"
                        size="sm"
                        data-testid="theme-edit"
                        onClick={() => {
                          update.reset();
                          setAdding(false);
                          setEditing(theme.id);
                        }}
                      >
                        Edit
                      </Button>
                      <Button variant="ghost" size="sm" data-testid="theme-delete" onClick={() => setDeleting(theme)}>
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
        title="Delete this theme?"
        confirmLabel="Delete theme"
        danger
        busy={remove.isPending}
        onCancel={() => setDeleting(null)}
        onConfirm={() => deleting && remove.mutate(deleting.id)}
      >
        {deleting ? `"${deleting.name}" is removed from the calendar. Slots and posts stay.` : null}
      </ConfirmDialog>
    </Section>
  );
}
