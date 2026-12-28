// Sources of a brand: add by paste, upload, link, Google Doc or Figma; the list with refresh and delete.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link } from "react-router";

import { describeError } from "../../api/client";
import type { Page, Source, SourceCreate, SourceKind, SourceStatus } from "../../api/types";
import { keys } from "../../app/query";
import { useMaking, useSession } from "../../app/session";
import { Badge, Button, ConfirmDialog, EmptyState, ErrorNote, Field, fullLink, Spinner, Tabs, TextArea, TextInput, useToast } from "../../ui";
import type { BadgeTone, TabItem } from "../../ui";
import { brandApi, useSources } from "./api";
import { formatBytes } from "./model";

type AddTab = "paste" | "upload" | "link" | "gdoc" | "figma";
const ADD_TABS: TabItem<AddTab>[] = [
  { key: "paste", label: "Paste" },
  { key: "upload", label: "Upload" },
  { key: "link", label: "Link" },
  { key: "gdoc", label: "Google Doc" },
  { key: "figma", label: "Figma" },
];
const KIND_LABELS: Record<SourceKind, string> = { paste: "Pasted text", upload: "Uploaded file", url: "Web page", website: "Website", google_doc: "Google Doc", figma: "Figma" };
const STATUS_LABELS: Record<SourceStatus, string> = { pending: "Waiting to be read", ready: "Ready", failed: "Could not be read", needs_connection: "Needs a Zer0 connection" };
const STATUS_TONES: Record<SourceStatus, BadgeTone> = { pending: "info", ready: "success", failed: "danger", needs_connection: "warning" };
const ALTERNATIVE = "Download it as PDF and upload it, or paste the text.";

function looksLikeLink(text: string): boolean {
  return /^https?:\/\/\S+\.\S+/i.test(fullLink(text));
}

export function usableSources(sources: Source[] | undefined): number {
  return (sources ?? []).filter((source) => source.status === "ready" || source.status === "pending").length;
}

function AddSource({ brandId }: { brandId: string }) {
  const [tab, setTab] = useState<AddTab>("paste");
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [url, setUrl] = useState("");
  const [scope, setScope] = useState<"url" | "website">("url");
  const [gdoc, setGdoc] = useState("");
  const [figma, setFigma] = useState("");
  const making = useMaking();
  const fileInput = useRef<HTMLInputElement>(null);
  const toast = useToast();
  const client = useQueryClient();

  const added = (source: Source) => {
    client.setQueryData<Page<Source>>(keys.brandSources(brandId), (current) => (current ? { items: [...current.items.filter((item) => item.id !== source.id), source], total: current.total + 1 } : current));
    void client.invalidateQueries({ queryKey: keys.brands });
    toast.show(source.status === "needs_connection" ? "Source added. It needs a Zer0 connection to be read." : source.status === "failed" ? "The source was added but could not be read." : "Source added", source.status === "failed" ? "error" : "success");
  };
  const create = useMutation({ mutationFn: (body: SourceCreate) => brandApi.addSource(brandId, body), onSuccess: added });
  const upload = useMutation({
    mutationFn: async (files: File[]) => {
      const results: Source[] = [];
      for (const file of files) results.push(await brandApi.uploadSource(brandId, file));
      return results;
    },
    onSuccess: (sources) => sources.forEach(added),
    onSettled: () => {
      if (fileInput.current) fileInput.current.value = "";
      void client.invalidateQueries({ queryKey: keys.brandSources(brandId) });
    },
  });
  const error = tab === "upload" ? upload.error : create.error;
  const switchTab = (next: AddTab) => {
    create.reset();
    upload.reset();
    setTab(next);
  };

  return (
    <div className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
      <Tabs tabs={ADD_TABS} active={tab} onChange={switchTab} testIdPrefix="source-tab" label="Ways to add a source" />
      <div className="mt-3 min-w-0 space-y-3">
        {tab === "paste" ? (
          <>
            <Field label="Title">{(id) => <TextInput id={id} data-testid="source-paste-title" value={title} maxLength={200} placeholder="Brand guidelines" onChange={(event) => setTitle(event.target.value)} />}</Field>
            <Field label="Text">{(id) => <TextArea id={id} data-testid="source-paste-text" rows={6} value={text} placeholder="Paste the text of your guidelines, strategy or about page." onChange={(event) => setText(event.target.value)} />}</Field>
            <Button
              data-testid="source-paste-add"
              loading={create.isPending}
              disabled={!title.trim() || !text.trim()}
              onClick={() =>
                create.mutate(
                  { kind: "paste", title: title.trim(), text },
                  {
                    onSuccess: () => {
                      setTitle("");
                      setText("");
                    },
                  },
                )
              }
            >
              Add text
            </Button>
          </>
        ) : null}
        {tab === "upload" ? (
          <Field label="A document" hint="PDF, TXT or MD, up to 20 MB each. The text is read as soon as the file arrives.">
            {(id) => (
              <div className="flex min-w-0 flex-wrap items-center gap-3">
                <input
                  id={id}
                  ref={fileInput}
                  type="file"
                  multiple
                  accept=".pdf,.txt,.md,application/pdf,text/plain,text/markdown"
                  data-testid="source-upload-input"
                  disabled={upload.isPending}
                  className="block w-full min-w-0 max-w-full text-sm text-slate-700 file:mr-3 file:rounded-md file:border file:border-slate-300 file:bg-white file:px-3 file:py-1.5 file:text-sm file:font-medium"
                  onChange={(event) => {
                    const files = Array.from(event.target.files ?? []);
                    if (files.length > 0) upload.mutate(files);
                  }}
                />
                {upload.isPending ? (
                  <span data-testid="source-uploading" className="flex items-center gap-2 text-sm text-slate-600">
                    <Spinner label="Uploading" /> Uploading and reading…
                  </span>
                ) : null}
              </div>
            )}
          </Field>
        ) : null}
        {tab === "link" ? (
          <>
            <Field label="Link" error={url && !looksLikeLink(url) ? "Write the address of a page, for example example.com/about" : undefined}>
              {(id) => <TextInput id={id} type="text" inputMode="url" data-testid="source-url-input" value={url} placeholder="https://example.com/about" onChange={(event) => setUrl(event.target.value)} />}
            </Field>
            <fieldset className="min-w-0">
              <legend className="mb-1 text-sm font-medium text-slate-800">What to read</legend>
              <div className="flex flex-wrap gap-x-5 gap-y-1 text-sm text-slate-800">
                <label className="flex items-center gap-2">
                  <input type="radio" name="source-url-scope" data-testid="source-url-scope-url" checked={scope === "url"} onChange={() => setScope("url")} /> One page
                </label>
                <label className="flex items-center gap-2">
                  <input type="radio" name="source-url-scope" data-testid="source-url-scope-website" checked={scope === "website"} onChange={() => setScope("website")} /> Whole website
                </label>
              </div>
              <p className="mt-1 text-xs text-slate-500">{scope === "website" ? "The start page and up to 8 more pages of the same site." : "Only this page."} Links are read when you run the extraction.</p>
            </fieldset>
            <Button data-testid="source-url-add" loading={create.isPending} disabled={!looksLikeLink(url)} onClick={() => create.mutate({ kind: scope, url: fullLink(url) }, { onSuccess: () => setUrl("") })}>
              Add link
            </Button>
          </>
        ) : null}
        {tab === "gdoc" ? (
          <>
            <Field label="Google Doc link" hint="Reading a Google Doc needs a Zer0 connection. Without one the link is kept and you are shown what to do instead.">
              {(id) => <TextInput id={id} type="text" inputMode="url" data-testid="source-gdoc-input" value={gdoc} placeholder="https://docs.google.com/document/d/…" onChange={(event) => setGdoc(event.target.value)} />}
            </Field>
            <Button data-testid="source-gdoc-add" loading={create.isPending} disabled={!looksLikeLink(gdoc)} onClick={() => create.mutate({ kind: "google_doc", url: fullLink(gdoc) }, { onSuccess: () => setGdoc("") })}>
              Add Google Doc
            </Button>
          </>
        ) : null}
        {tab === "figma" ? (
          <>
            {making ? null : (
              <p className="rounded-md border border-indigo-200 bg-indigo-50 p-2 text-sm text-slate-800" data-testid="source-figma-posts">
                This reads colours, fonts and logos only, with the AI model.{" "}
                <Link to="/add" className="font-medium text-indigo-700 hover:underline">
                  To schedule finished posts from Figma, use Add posts
                </Link>
                .
              </p>
            )}
            <Field label="Figma link" hint="Reading a Figma file needs Figma connected once, under More › Connections. Without it the link is kept and you are shown what to do instead.">
              {(id) => <TextInput id={id} type="text" inputMode="url" data-testid="source-figma-input" value={figma} placeholder="https://www.figma.com/design/…" onChange={(event) => setFigma(event.target.value)} />}
            </Field>
            <Button data-testid="source-figma-add" loading={create.isPending} disabled={!looksLikeLink(figma)} onClick={() => create.mutate({ kind: "figma", url: fullLink(figma) }, { onSuccess: () => setFigma("") })}>
              Add Figma file
            </Button>
          </>
        ) : null}
        {error ? <ErrorNote error={error} testId="source-add-error" /> : null}
      </div>
    </div>
  );
}

function SourceItem({ brandId, source, canEdit }: { brandId: string; source: Source; canEdit: boolean }) {
  const [confirming, setConfirming] = useState(false);
  const client = useQueryClient();
  const toast = useToast();
  const reload = () => {
    void client.invalidateQueries({ queryKey: keys.brands });
  };
  const refresh = useMutation({
    mutationFn: () => brandApi.refreshSource(brandId, source.id),
    onSuccess: () => {
      reload();
      toast.show("Source read again", "success");
    },
    onError: (error) => toast.show(describeError(error).message, "error"),
  });
  const remove = useMutation({
    mutationFn: () => brandApi.deleteSource(brandId, source.id),
    onSuccess: () => {
      setConfirming(false);
      reload();
      toast.show("Source deleted", "success");
    },
    onError: (error) => {
      setConfirming(false);
      toast.show(describeError(error).message, "error");
    },
  });
  const needsConnection = source.status === "needs_connection";
  return (
    <li data-testid="source-item" data-status={source.status} data-kind={source.kind} className="min-w-0 rounded-md border border-slate-200 bg-white p-3">
      <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="break-words text-sm font-semibold text-slate-900" data-testid="source-title">
            {source.title}
          </p>
          <p className="mt-0.5 text-xs text-slate-600">
            {KIND_LABELS[source.kind]}
            {source.status === "ready" ? ` · ${formatBytes(source.chars)}` : ""}
          </p>
          {source.locator ? <p className="mt-0.5 break-all text-xs text-slate-500">{source.locator}</p> : null}
        </div>
        <Badge tone={STATUS_TONES[source.status]} data-testid={needsConnection ? "source-needs-connection" : "source-status"}>
          {STATUS_LABELS[source.status]}
        </Badge>
      </div>
      {needsConnection ? (
        <p data-testid="source-alternative" className="mt-2 rounded-md bg-amber-50 px-2 py-1.5 text-sm text-amber-900">
          {source.connection?.state.reason ? `${source.connection.state.reason.replace(/\.$/, "")}. ` : ""}
          {source.connection?.alternatives || ALTERNATIVE} This does not stop you from going on.
          {source.connection?.state.action_url ? (
            <>
              {" "}
              <a data-testid="source-connect" className="font-medium underline" href={source.connection.state.action_url} target="_blank" rel="noreferrer">
                Open Zer0 connections
              </a>
            </>
          ) : null}
        </p>
      ) : null}
      {source.status === "pending" && source.error ? <p className="mt-2 break-words rounded-md bg-amber-50 px-2 py-1.5 text-sm text-amber-900">{source.error}</p> : null}
      {source.status === "failed" ? <p className="mt-2 break-words rounded-md bg-rose-50 px-2 py-1.5 text-sm text-rose-900">{source.error || "This source could not be read."}</p> : null}
      {source.status === "ready" && source.preview ? <p className="mt-2 line-clamp-2 break-words text-xs text-slate-500">{source.preview}</p> : null}
      {canEdit ? (
        <div className="mt-2 flex flex-wrap gap-2">
          {source.kind === "paste" || (needsConnection && !source.connection?.state.action_url) ? null : (
            <Button variant="secondary" size="sm" loading={refresh.isPending} data-testid="source-refresh" onClick={() => refresh.mutate()}>
              Read again
            </Button>
          )}
          <Button variant="ghost" size="sm" data-testid="source-delete" onClick={() => setConfirming(true)}>
            Delete
          </Button>
        </div>
      ) : null}
      <ConfirmDialog open={confirming} title="Delete this source?" confirmLabel="Delete" danger busy={remove.isPending} onConfirm={() => remove.mutate()} onCancel={() => setConfirming(false)}>
        “{source.title}” is removed from the brand&apos;s knowledge. Saved versions keep what was taken from it.
      </ConfirmDialog>
    </li>
  );
}

type Props = { brandId: string; intro?: string };

export function SourcesPanel({ brandId, intro }: Props) {
  const { can } = useSession();
  const canEdit = can("editor");
  const sources = useSources(brandId);
  return (
    <div className="min-w-0 space-y-4">
      {intro ? <p className="text-sm text-slate-700">{intro}</p> : null}
      {canEdit ? <AddSource brandId={brandId} /> : null}
      {sources.isPending ? (
        <p className="flex items-center gap-2 text-sm text-slate-600">
          <Spinner /> Loading the sources…
        </p>
      ) : sources.isError ? (
        <ErrorNote error={sources.error} onRetry={() => void sources.refetch()} />
      ) : sources.data.items.length === 0 ? (
        <EmptyState testId="sources-empty" title="No sources yet" text={canEdit ? "Paste text, upload a document or add a link above." : "Nobody has added a source to this brand yet."} />
      ) : (
        <ul data-testid="source-list" className="min-w-0 space-y-2">
          {sources.data.items.map((source) => (
            <SourceItem key={source.id} brandId={brandId} source={source} canEdit={canEdit} />
          ))}
        </ul>
      )}
    </div>
  );
}
