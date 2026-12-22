// The idea backlog, the calendar's side panel. Editors add ideas; admins set priority, pin, status, dismiss, and
// put an idea on a slot (drag it onto a slot, or "Use for slot").
import { useMutation } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link } from "react-router";

import { api } from "../../api/client";
import type { CalendarSlot, Deleted, Format, Idea, IdeaCreate, IdeaPriority, IdeaStatus, IdeaUpdate } from "../../api/types";
import { useSession } from "../../app/session";
import { Badge, Button, ConfirmDialog, EmptyState, ErrorNote, Field, Select, TextArea, TextInput, useToast } from "../../ui";
import { ALL_FORMATS, channelName, formatName, Loading } from "../posts/shared";
import type { IdeaFilter } from "./api";
import { useBrandPillars, useIdeas } from "./api";
import { dayLabel, IDEA_DRAG_TYPE, IDEA_SOURCES, IDEA_STATUSES, PRIORITIES } from "./model";
import { PillarInput, useErrorToast, useRefreshCalendar } from "./parts";

const TEXT_MIN = 3;
const TEXT_MAX = 2000;

function safeLink(link: string | null): string | null {
  if (!link) return null;
  try {
    const url = new URL(link);
    return url.protocol === "http:" || url.protocol === "https:" ? url.toString() : null;
  } catch {
    return null;
  }
}

function IdeaForm({ brandId, onDone }: { brandId: string; onDone: () => void }) {
  const { can } = useSession();
  const admin = can("admin");
  const toast = useToast();
  const refresh = useRefreshCalendar();
  const pillars = useBrandPillars(brandId);
  const [text, setText] = useState("");
  const [link, setLink] = useState("");
  const [priority, setPriority] = useState<IdeaPriority>("normal");
  const [pinned, setPinned] = useState(false);
  const [pillar, setPillar] = useState("");
  const [format, setFormat] = useState<Format | "">("");
  const [touched, setTouched] = useState(false);
  const create = useMutation({
    mutationFn: (body: IdeaCreate) => api.post<Idea>("/ideas", body),
    onSuccess: () => {
      toast.show("Idea added", "success");
      void refresh();
      onDone();
    },
  });
  const trimmed = text.trim();
  const textError = trimmed.length < TEXT_MIN ? "Write the idea (at least 3 characters)." : text.length > TEXT_MAX ? `At most ${TEXT_MAX} characters.` : undefined;
  const linkError = link.trim() && !safeLink(link.trim()) ? "Use a full web address starting with https://" : undefined;
  return (
    <form
      data-testid="idea-form"
      className="grid min-w-0 gap-3 rounded-md border border-indigo-200 bg-indigo-50/40 p-3"
      noValidate
      onSubmit={(event) => {
        event.preventDefault();
        setTouched(true);
        if (textError || linkError) return;
        create.mutate({
          brand_id: brandId,
          text: trimmed,
          priority: admin ? priority : "normal",
          pinned: admin ? pinned : false,
          ...(link.trim() ? { link: link.trim() } : {}),
          ...(pillar.trim() ? { pillar: pillar.trim() } : {}),
          ...(format ? { format } : {}),
        });
      }}
    >
      <Field label="Idea" error={touched ? textError : undefined} hint={`${text.length} / ${TEXT_MAX}`}>
        {(id) => <TextArea id={id} rows={3} data-testid="idea-text" value={text} placeholder="A topic, a fact, a question customers ask…" onChange={(event) => setText(event.target.value)} />}
      </Field>
      <Field label="Link (optional)" error={linkError}>
        {(id) => <TextInput id={id} type="url" data-testid="idea-link" value={link} placeholder="https://" onChange={(event) => setLink(event.target.value)} />}
      </Field>
      <div className="grid min-w-0 grid-cols-2 gap-3">
        <Field label="Pillar">
          {(id) => <PillarInput id={id} testId="idea-pillar" value={pillar} pillars={pillars} onChange={setPillar} />}
        </Field>
        <Field label="Format">
          {(id) => (
            <Select id={id} data-testid="idea-format" value={format} onChange={(event) => setFormat(event.target.value as Format | "")}>
              <option value="">Any</option>
              {ALL_FORMATS.map((key) => (
                <option key={key} value={key}>
                  {formatName(key)}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </div>
      {admin ? (
        <div className="flex flex-wrap items-end gap-3">
          <Field label="Priority">
            {(id) => (
              <Select id={id} data-testid="idea-priority" value={priority} onChange={(event) => setPriority(event.target.value as IdeaPriority)}>
                {(Object.keys(PRIORITIES) as IdeaPriority[]).map((key) => (
                  <option key={key} value={key}>
                    {PRIORITIES[key].label}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <label className="flex min-h-9 items-center gap-2 text-sm text-slate-800">
            <input type="checkbox" data-testid="idea-pinned" checked={pinned} onChange={(event) => setPinned(event.target.checked)} />
            Pin: always propose it
          </label>
        </div>
      ) : null}
      {create.error ? <ErrorNote error={create.error} /> : null}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="sm" data-testid="idea-save" loading={create.isPending}>
          Add idea
        </Button>
        <Button variant="secondary" size="sm" data-testid="idea-cancel" onClick={onDone}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

type RowProps = {
  idea: Idea;
  slots: CalendarSlot[];
  onAssign: (slotId: string, ideaId: string) => void;
  assigning: boolean;
  onDelete: (idea: Idea) => void;
};

function IdeaRow({ idea, slots, onAssign, assigning, onDelete }: RowProps) {
  const { session, can } = useSession();
  const admin = can("admin");
  const showError = useErrorToast();
  const toast = useToast();
  const refresh = useRefreshCalendar();
  const [using, setUsing] = useState(false);
  const [slotId, setSlotId] = useState("");
  const update = useMutation({
    mutationFn: (body: IdeaUpdate) => api.patch<Idea>(`/ideas/${encodeURIComponent(idea.id)}`, body),
    onSuccess: () => void refresh(),
    onError: showError,
  });
  const link = safeLink(idea.link);
  const usable = idea.status !== "used" && idea.status !== "dismissed";
  const free = slots.filter((slot) => !slot.post_id && slot.status !== "skipped");
  const own = session?.user.sub === idea.created_by;
  const canDelete = idea.status !== "used" && (admin || (can("editor") && own));

  useEffect(() => {
    if (slotId && !free.some((slot) => slot.id === slotId)) setSlotId("");
  }, [free, slotId]);

  return (
    <li
      data-testid="idea-row"
      data-idea-id={idea.id}
      data-status={idea.status}
      data-pinned={idea.pinned}
      data-priority={idea.priority}
      draggable={admin && usable}
      onDragStart={(event) => {
        event.dataTransfer.setData(IDEA_DRAG_TYPE, idea.id);
        event.dataTransfer.setData("text/plain", idea.text);
        event.dataTransfer.effectAllowed = "copy";
      }}
      className={`min-w-0 rounded-md border bg-white p-3 text-sm ${idea.pinned ? "border-indigo-300" : "border-slate-200"} ${admin && usable ? "cursor-grab" : ""}`}
    >
      <div className="flex flex-wrap items-center gap-1.5">
        {idea.pinned ? (
          <Badge tone="info" data-testid="idea-pinned-badge">
            Pinned
          </Badge>
        ) : null}
        <Badge tone={PRIORITIES[idea.priority].tone}>{PRIORITIES[idea.priority].label} priority</Badge>
        <Badge tone={idea.status === "dismissed" ? "neutral" : idea.status === "used" ? "success" : "neutral"} data-testid="idea-status-badge">
          {IDEA_STATUSES[idea.status]}
        </Badge>
        <span className="text-xs text-slate-500">{IDEA_SOURCES[idea.source]}</span>
      </div>
      <p className="mt-2 whitespace-pre-wrap break-words text-slate-900" data-testid="idea-text-shown">
        {idea.text}
      </p>
      {idea.reason ? <p className="mt-1 break-words text-xs text-slate-600">Why: {idea.reason}</p> : null}
      {idea.pillar || idea.format ? (
        <p className="mt-1 text-xs text-slate-600">
          {[idea.pillar, idea.format ? formatName(idea.format) : null].filter(Boolean).join(" · ")}
        </p>
      ) : null}
      {link ? (
        <a href={link} target="_blank" rel="noopener noreferrer" className="mt-1 block truncate text-xs font-medium text-indigo-700 hover:underline">
          {idea.link}
        </a>
      ) : idea.link ? (
        <p className="mt-1 truncate text-xs text-slate-500">{idea.link}</p>
      ) : null}
      {idea.post_ids.length > 0 ? (
        <p className="mt-1 flex flex-wrap gap-x-2 text-xs">
          Used in:
          {idea.post_ids.map((postId, index) => (
            <Link key={postId} to={`/posts/${postId}`} data-testid="idea-post-link" className="font-medium text-indigo-700 hover:underline">
              post {index + 1}
            </Link>
          ))}
        </p>
      ) : null}

      {admin || canDelete ? (
        <div className="mt-2 flex flex-wrap items-center gap-1">
          {admin ? (
            <>
              <Button variant="ghost" size="sm" data-testid="idea-pin" disabled={update.isPending} onClick={() => update.mutate({ pinned: !idea.pinned })}>
                {idea.pinned ? "Unpin" : "Pin"}
              </Button>
              <Select
                aria-label="Priority"
                data-testid="idea-priority-select"
                className="!w-auto py-1"
                value={idea.priority}
                disabled={update.isPending}
                onChange={(event) => update.mutate({ priority: event.target.value as IdeaPriority })}
              >
                {(Object.keys(PRIORITIES) as IdeaPriority[]).map((key) => (
                  <option key={key} value={key}>
                    {PRIORITIES[key].label}
                  </option>
                ))}
              </Select>
              {idea.status === "new" || idea.status === "shortlisted" ? (
                <Select
                  aria-label="Status"
                  data-testid="idea-status"
                  className="!w-auto py-1"
                  value={idea.status}
                  disabled={update.isPending}
                  onChange={(event) => update.mutate({ status: event.target.value as IdeaStatus })}
                >
                  <option value="new">New</option>
                  <option value="shortlisted">Shortlisted</option>
                </Select>
              ) : null}
              {idea.status === "dismissed" ? (
                <Button variant="ghost" size="sm" data-testid="idea-restore" disabled={update.isPending} onClick={() => update.mutate({ status: "new" }, { onSuccess: () => toast.show("Idea back in the backlog", "success") })}>
                  Restore
                </Button>
              ) : idea.status !== "used" ? (
                <Button variant="ghost" size="sm" data-testid="idea-dismiss" disabled={update.isPending} onClick={() => update.mutate({ status: "dismissed" }, { onSuccess: () => toast.show("Idea dismissed", "success") })}>
                  Dismiss
                </Button>
              ) : null}
              {usable ? (
                <Button variant="ghost" size="sm" data-testid="idea-use" onClick={() => setUsing((value) => !value)}>
                  Use for slot
                </Button>
              ) : null}
            </>
          ) : null}
          {canDelete ? (
            <Button variant="ghost" size="sm" data-testid="idea-delete" onClick={() => onDelete(idea)}>
              Delete
            </Button>
          ) : null}
        </div>
      ) : null}

      {using ? (
        <div className="mt-2 flex min-w-0 flex-wrap items-center gap-2" data-testid="idea-use-panel">
          {free.length === 0 ? (
            <p className="text-xs text-slate-600">No free slot in the dates shown. Move the calendar, or add a slot.</p>
          ) : (
            <>
              <Select aria-label="Slot" data-testid="idea-use-slot" className="min-w-0 flex-1" value={slotId} onChange={(event) => setSlotId(event.target.value)}>
                <option value="">Choose a slot…</option>
                {free.map((slot) => (
                  <option key={slot.id} value={slot.id}>
                    {dayLabel(slot.local_date)} {slot.local_time} · {channelName(slot.channel)}
                    {slot.topic ? " (has a topic)" : ""}
                  </option>
                ))}
              </Select>
              <Button
                size="sm"
                data-testid="idea-use-confirm"
                disabled={!slotId}
                loading={assigning}
                onClick={() => {
                  onAssign(slotId, idea.id);
                  setUsing(false);
                }}
              >
                Put on slot
              </Button>
            </>
          )}
        </div>
      ) : null}
    </li>
  );
}

type PanelProps = { brandId: string; slots: CalendarSlot[]; onAssign: (slotId: string, ideaId: string) => void; assigning: boolean };

export function BacklogPanel({ brandId, slots, onAssign, assigning }: PanelProps) {
  const { can } = useSession();
  const toast = useToast();
  const showError = useErrorToast();
  const refresh = useRefreshCalendar();
  const [filter, setFilter] = useState<IdeaFilter>("");
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  const [adding, setAdding] = useState(false);
  const [deleting, setDeleting] = useState<Idea | null>(null);
  const query = useIdeas(brandId, filter, q);

  useEffect(() => {
    const timer = window.setTimeout(() => setQ(search.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [search]);

  const remove = useMutation({
    mutationFn: (id: string) => api.delete<Deleted>(`/ideas/${encodeURIComponent(id)}`),
    onSuccess: () => {
      setDeleting(null);
      toast.show("Idea deleted", "success");
      void refresh();
    },
    onError: (error) => {
      setDeleting(null);
      showError(error);
    },
  });

  const ideas = query.data?.items ?? [];

  return (
    <aside data-testid="backlog-panel" className="min-w-0 rounded-lg border border-slate-200 bg-slate-50 p-3 sm:p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h2 className="text-base font-semibold text-slate-900">Idea backlog</h2>
          <p className="text-xs text-slate-500">{can("admin") ? "Drag an idea onto a slot, or use “Use for slot”." : "Ideas the weekly proposal draws from."}</p>
        </div>
        {can("editor") && !adding ? (
          <Button size="sm" variant="secondary" data-testid="idea-add" onClick={() => setAdding(true)}>
            Add idea
          </Button>
        ) : null}
      </div>
      {adding ? (
        <div className="mt-3">
          <IdeaForm brandId={brandId} onDone={() => setAdding(false)} />
        </div>
      ) : null}
      <div className="mt-3 grid min-w-0 grid-cols-2 gap-2">
        <TextInput type="search" aria-label="Search ideas" placeholder="Search" data-testid="backlog-search" value={search} maxLength={200} onChange={(event) => setSearch(event.target.value)} />
        <Select aria-label="Which ideas" data-testid="backlog-filter" value={filter} onChange={(event) => setFilter(event.target.value as IdeaFilter)}>
          <option value="">Open and used</option>
          <option value="new">New</option>
          <option value="shortlisted">Shortlisted</option>
          <option value="used">Used</option>
          <option value="dismissed">Dismissed</option>
        </Select>
      </div>
      <div className="mt-3">
        {query.isPending ? (
          <Loading label="Loading ideas…" />
        ) : query.error ? (
          <ErrorNote error={query.error} onRetry={() => void query.refetch()} />
        ) : ideas.length === 0 ? (
          <EmptyState testId="backlog-empty" title={filter || q ? "No idea matches" : "No ideas yet"} text={filter || q ? "Change the search or the filter." : "Ideas you add here are proposed for open slots."} />
        ) : (
          <ul className="grid min-w-0 gap-2" data-testid="idea-list">
            {ideas.map((idea) => (
              <IdeaRow key={idea.id} idea={idea} slots={slots} onAssign={onAssign} assigning={assigning} onDelete={setDeleting} />
            ))}
          </ul>
        )}
        {query.data && query.data.total > ideas.length ? <p className="mt-2 text-xs text-slate-500">Showing {ideas.length} of {query.data.total}. Search to narrow the list.</p> : null}
      </div>
      <ConfirmDialog
        open={deleting !== null}
        title="Delete this idea?"
        confirmLabel="Delete idea"
        danger
        busy={remove.isPending}
        onCancel={() => setDeleting(null)}
        onConfirm={() => deleting && remove.mutate(deleting.id)}
      >
        Slots that held it keep their topic.
      </ConfirmDialog>
    </aside>
  );
}
