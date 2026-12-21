// Learned notes (spec/ui.md › Later phases › Brand › Learned notes; slice P2-H), below the brand page's tabs:
// what the agent learned from approvals and edits, each with its evidence ("7 of 9 posts") and the posts it was
// seen on. Only enabled notes reach prompts. An admin switches a note on or off, edits its text, deletes it (asked
// in place), and runs "Learn now" with live progress; everyone else reads.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { useState } from "react";
import { Link } from "react-router";

import type { BrandDetail, JobView, MemoryNote } from "../../../api/types";
import { useSession } from "../../../app/session";
import { Badge, Button, EmptyState, ErrorNote, TextArea, useToast } from "../../../ui";
import { formatWhen, Loading, Section } from "../../posts/shared";
import { InlineConfirm, JobPanel } from "../../properties/parts";
import { memoryApi, memoryKeys, NOTE_MAX, NOTE_MIN, useNotes } from "./api";

export type BrandMemoryProps = { brand: BrandDetail };

const KIND_NAMES: Record<MemoryNote["kind"], string> = { preference: "Preference", what_works: "What works" };

function NoteRow({ brandId, note, admin }: { brandId: string; note: MemoryNote; admin: boolean }) {
  const client = useQueryClient();
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(note.text);
  const [problem, setProblem] = useState<string | null>(null);
  const refresh = () => void client.invalidateQueries({ queryKey: memoryKeys.list(brandId) });

  const update = useMutation({
    mutationFn: (body: { text?: string; enabled?: boolean }) => memoryApi.update(brandId, note.id, body),
    onSuccess: (saved, body) => {
      client.setQueryData(memoryKeys.list(brandId), (old: { items: MemoryNote[]; total: number } | undefined) =>
        old ? { ...old, items: old.items.map((entry) => (entry.id === saved.id ? saved : entry)) } : old,
      );
      refresh();
      if (body.text !== undefined) {
        setEditing(false);
        toast.show("Note saved", "success");
      } else {
        toast.show(saved.enabled ? "Note switched on" : "Note switched off", "success");
      }
    },
  });
  const remove = useMutation({
    mutationFn: () => memoryApi.remove(brandId, note.id),
    onSuccess: () => {
      refresh();
      toast.show("Note deleted", "success");
    },
  });

  const save = (event: FormEvent) => {
    event.preventDefault();
    const value = text.trim();
    if (value.length < NOTE_MIN || value.length > NOTE_MAX) {
      setProblem(`A note has ${NOTE_MIN} to ${NOTE_MAX} characters.`);
      return;
    }
    setProblem(null);
    if (value === note.text) {
      setEditing(false);
      return;
    }
    update.mutate({ text: value });
  };

  const switchId = `memory-switch-${note.id}`;
  return (
    <li
      data-testid="memory-note"
      data-note-id={note.id}
      data-enabled={note.enabled}
      data-kind={note.kind}
      data-origin={note.origin}
      className={`grid min-w-0 gap-2 rounded-lg border p-3 ${note.enabled ? "border-slate-200 bg-white" : "border-slate-200 bg-slate-50"}`}
    >
      <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge tone={note.kind === "what_works" ? "success" : "info"} data-testid="memory-kind">
            {KIND_NAMES[note.kind] ?? note.kind}
          </Badge>
          {note.origin === "edited" ? <Badge data-testid="memory-edited">Edited</Badge> : null}
          {!admin ? <Badge tone={note.enabled ? "success" : "neutral"}>{note.enabled ? "On" : "Off"}</Badge> : null}
        </div>
        {admin ? (
          <label htmlFor={switchId} className="inline-flex cursor-pointer items-center gap-2 text-sm text-slate-700">
            <input
              id={switchId}
              type="checkbox"
              role="switch"
              aria-checked={note.enabled}
              data-testid="memory-toggle"
              checked={note.enabled}
              disabled={update.isPending}
              onChange={(event) => update.mutate({ enabled: event.target.checked })}
              className="h-4 w-4"
            />
            {note.enabled ? "On" : "Off"}
          </label>
        ) : null}
      </div>
      {editing ? (
        <form onSubmit={save} noValidate className="grid min-w-0 gap-2">
          <label className="sr-only" htmlFor={`memory-text-${note.id}`}>
            Note text
          </label>
          <TextArea id={`memory-text-${note.id}`} rows={3} maxLength={NOTE_MAX} data-testid="memory-edit-text" value={text} onChange={(event) => setText(event.target.value)} />
          <p className="text-xs text-slate-500">
            {text.trim().length} / {NOTE_MAX}. An edited note is never overwritten by learning.
          </p>
          {problem ? (
            <p className="text-sm text-rose-700" role="alert">
              {problem}
            </p>
          ) : null}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" size="sm" loading={update.isPending} data-testid="memory-edit-save">
              Save
            </Button>
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                setEditing(false);
                setText(note.text);
                setProblem(null);
              }}
              data-testid="memory-edit-cancel"
            >
              Cancel
            </Button>
          </div>
        </form>
      ) : (
        <p className={`min-w-0 whitespace-pre-wrap break-words text-sm ${note.enabled ? "text-slate-900" : "text-slate-500"}`} data-testid="memory-text">
          {note.text}
        </p>
      )}
      <div className="min-w-0 break-words text-xs text-slate-600" data-testid="memory-evidence">
        {note.evidence.summary ? <p>{note.evidence.summary}</p> : null}
        <p>
          Seen on {note.evidence.count} of {note.evidence.total} {note.evidence.total === 1 ? "post" : "posts"}
          {note.evidence.post_ids.length > 0 ? ": " : "."}
          {note.evidence.post_ids.map((postId, index) => (
            <span key={postId}>
              {index > 0 ? ", " : ""}
              <Link to={`/posts/${postId}`} className="text-indigo-700 hover:underline" data-testid="memory-evidence-post">
                post {index + 1}
              </Link>
            </span>
          ))}
        </p>
        <p className="text-slate-500">Updated {formatWhen(note.updated_at)}</p>
      </div>
      {admin && !editing ? (
        <div className="flex flex-wrap items-center gap-1">
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              setText(note.text);
              setEditing(true);
            }}
            data-testid="memory-edit"
          >
            Edit
          </Button>
          <InlineConfirm label="Delete" question="Delete this note? It may be learned again." confirmLabel="Delete" testId="memory-delete" busy={remove.isPending} onConfirm={() => remove.mutate()} />
        </div>
      ) : null}
      {update.isError ? <ErrorNote error={update.error} testId="memory-error" /> : null}
      {remove.isError ? <ErrorNote error={remove.error} testId="memory-error" /> : null}
    </li>
  );
}

export function BrandMemory({ brand }: BrandMemoryProps) {
  const { can } = useSession();
  const admin = can("admin");
  const client = useQueryClient();
  const toast = useToast();
  const query = useNotes(brand.id);
  const [jobId, setJobId] = useState<string | null>(null);
  const notes = query.data?.items ?? [];
  const enabled = notes.filter((note) => note.enabled).length;

  const learn = useMutation({
    mutationFn: () => memoryApi.learn(brand.id),
    onSuccess: (started) => setJobId(started.job_id),
  });
  const onDone = (job: JobView) => {
    void client.invalidateQueries({ queryKey: memoryKeys.list(brand.id) });
    if (job.status === "succeeded") {
      const added = ((job.result as { note_ids?: string[] } | undefined)?.note_ids ?? []).length;
      toast.show(added === 0 ? "Nothing new to learn" : added === 1 ? "1 note learned" : `${added} notes learned`, "success");
      setJobId(null);
    } else {
      toast.show(job.error?.message ?? "Learning failed", "error");
    }
  };

  return (
    <Section
      title="Learned notes"
      testId="brand-memory"
      note={
        query.data
          ? `What the agent learned from approvals and edits. ${enabled} of ${notes.length} switched on; only those reach the agent.`
          : "What the agent learned from approvals and edits."
      }
      actions={
        admin ? (
          <Button size="sm" variant="secondary" loading={learn.isPending || Boolean(jobId)} onClick={() => learn.mutate()} data-testid="memory-learn">
            Learn now
          </Button>
        ) : null
      }
    >
      <div className="grid min-w-0 gap-3">
        {learn.isError ? <ErrorNote error={learn.error} testId="memory-learn-error" /> : null}
        {jobId ? <JobPanel jobId={jobId} testId="memory-progress" onDone={onDone} onClose={() => setJobId(null)} /> : null}
        {query.isPending ? <Loading label="Loading the learned notes…" /> : null}
        {query.isError ? <ErrorNote error={query.error} onRetry={() => void query.refetch()} /> : null}
        {query.isSuccess && notes.length === 0 ? (
          <EmptyState
            testId="memory-empty"
            title="No learned notes yet"
            text="When posts are approved, the agent compares its drafts with what was approved and writes down what it learned. The notes appear here."
          />
        ) : null}
        {notes.length > 0 ? (
          <ul className="grid min-w-0 gap-2" data-testid="memory-list">
            {notes.map((note) => (
              <NoteRow key={note.id} brandId={brand.id} note={note} admin={admin} />
            ))}
          </ul>
        ) : null}
      </div>
    </Section>
  );
}
