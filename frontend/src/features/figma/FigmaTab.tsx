// "From Figma" (A235): the brand's Figma file as a grid of finished posts. Choose frames, give each its caption and
// day, then schedule them all or keep them as drafts. A frame goes in exactly as it looks in Figma.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { useState } from "react";
import { Link } from "react-router";

import { api } from "../../api/client";
import type { BrandSummary, Deleted, FigmaFileAdd, FigmaFileRead, FigmaFileView, FigmaFrame } from "../../api/types";
import { Badge, Button, ConfirmDialog, ErrorNote, fullLink, Select, TextInput, useToast } from "../../ui";
import { formatWhen, Loading, StatusBadge } from "../posts/shared";
import { figmaKeys, shownFrames, useFigmaPosts } from "./api";
import { FigmaTokenForm } from "./ConnectFigma";
import { PreparePosts } from "./PreparePosts";
import type { Draft } from "./PreparePosts";

const MAX_POSTS = 30;
const MAX_SLIDES = 10;

function FileForm({ brandId, first, onAdded, onCancel }: { brandId: string; first: boolean; onAdded: (file: FigmaFileView) => void; onCancel?: () => void }) {
  const [url, setUrl] = useState("");
  const add = useMutation({
    mutationFn: (body: FigmaFileAdd) => api.post<FigmaFileView>("/figma/files", body),
    onSuccess: (file) => {
      setUrl("");
      onAdded(file);
    },
  });
  const value = fullLink(url);
  return (
    <form
      data-testid="figma-file-form"
      className="grid min-w-0 gap-2 rounded-lg border border-slate-200 bg-white p-4"
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        if (value) add.mutate({ brand_id: brandId, url: value });
      }}
    >
      <label className="grid min-w-0 gap-1 text-sm font-medium text-slate-800">
        {first ? "Link of the Figma file with your posts" : "Link of another Figma file"}
        <TextInput
          inputMode="url"
          autoComplete="off"
          data-testid="figma-file-url"
          placeholder="https://www.figma.com/design/…"
          value={url}
          disabled={add.isPending}
          onChange={(event) => setUrl(event.target.value)}
        />
      </label>
      <p className="text-xs text-slate-500">
        In Figma, open the page your posts are on and copy the address, or use Share › Copy link. content0 only reads the file, it never changes it.
      </p>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" data-testid="figma-file-add" disabled={!value} loading={add.isPending}>
          {add.isPending ? "Reading the file…" : "Show my posts"}
        </Button>
        {onCancel ? (
          <Button variant="ghost" disabled={add.isPending} onClick={onCancel}>
            Cancel
          </Button>
        ) : null}
      </div>
      {add.error ? <ErrorNote error={add.error} testId="figma-file-error" /> : null}
    </form>
  );
}

function FrameCard({ frame, order, disabled, onToggle }: { frame: FigmaFrame; order: number; disabled: boolean; onToggle: () => void }) {
  const chosen = order > 0;
  const picture = (
    <span className="relative flex aspect-[4/5] w-full items-center justify-center overflow-hidden bg-slate-100">
      {frame.thumbnail ? (
        <img src={frame.thumbnail.url} alt="" loading="lazy" className="h-full w-full object-contain" />
      ) : (
        <span className="px-2 text-center text-xs text-slate-500">No preview</span>
      )}
      {chosen ? (
        <span className="absolute left-2 top-2 inline-flex h-6 min-w-6 items-center justify-center rounded-full bg-indigo-600 px-1.5 text-xs font-semibold text-white">{order}</span>
      ) : null}
    </span>
  );
  const words = (
    <span className="grid min-w-0 gap-1 p-2">
      <span className="line-clamp-2 break-words text-xs font-medium text-slate-900">{frame.name}</span>
      <span className="truncate text-[11px] text-slate-500">
        {frame.width} × {frame.height}
        {frame.section ? ` · ${frame.section}` : ""}
      </span>
      {frame.post ? (
        <span className="flex flex-wrap items-center gap-1">
          <Badge tone="neutral">Added</Badge>
          <StatusBadge status={frame.post.status} />
        </span>
      ) : null}
    </span>
  );
  const box = "block h-full w-full min-w-0 overflow-hidden rounded-lg border text-left focus-visible:outline-2 focus-visible:outline-indigo-600";
  if (frame.post) {
    return (
      <Link
        to={`/posts/${frame.post.id}`}
        data-testid="figma-frame"
        data-frame-id={frame.id}
        data-added="true"
        title={`Already added: ${frame.post.title}. Open the post`}
        className={`${box} border-slate-200 bg-slate-50 opacity-70 hover:opacity-100`}
      >
        {picture}
        {words}
      </Link>
    );
  }
  return (
    <button
      type="button"
      data-testid="figma-frame"
      data-frame-id={frame.id}
      data-added="false"
      aria-pressed={chosen}
      disabled={disabled && !chosen}
      onClick={onToggle}
      className={`${box} bg-white disabled:opacity-50 ${chosen ? "border-indigo-600 ring-2 ring-indigo-500" : "border-slate-200 hover:border-indigo-400"}`}
    >
      {picture}
      {words}
    </button>
  );
}

function FileBoard({ file, busy, date, onRead, onRemoved, onDone }: { file: FigmaFileView; busy: boolean; date: string; onRead: (body: FigmaFileRead) => void; onRemoved: () => void; onDone: () => void }) {
  const [chosen, setChosen] = useState<string[]>([]);
  const [all, setAll] = useState(false);
  const [preparing, setPreparing] = useState<Draft[] | null>(null);
  const [removing, setRemoving] = useState(false);
  const toast = useToast();
  const remove = useMutation({
    mutationFn: () => api.delete<Deleted>(`/figma/files/${encodeURIComponent(file.id)}`),
    onSuccess: () => {
      setRemoving(false);
      toast.show("File taken off the list. Your posts stay.", "success");
      onRemoved();
    },
  });

  const frames = shownFrames(file.frames, all);
  const hidden = file.frames.length - shownFrames(file.frames, false).length;
  const byId = new Map(file.frames.map((frame) => [frame.id, frame]));
  // a frame that is gone or was added since (another tab) is dropped from the choice
  const picked = chosen.map((id) => byId.get(id)).filter((frame): frame is FigmaFrame => Boolean(frame) && !frame?.post);
  const toggle = (id: string) => setChosen((value) => (value.includes(id) ? value.filter((item) => item !== id) : [...value, id]));

  if (preparing) {
    return (
      <PreparePosts
        file={file}
        drafts={preparing}
        date={date}
        onBack={() => setPreparing(null)}
        onDone={() => {
          setPreparing(null);
          setChosen([]);
          onDone();
        }}
      />
    );
  }

  return (
    <div className="grid min-w-0 gap-3">
      <div className="flex min-w-0 flex-wrap items-end gap-3 rounded-lg border border-slate-200 bg-white p-3">
        <label className="grid min-w-0 flex-1 basis-48 gap-1 text-xs font-medium text-slate-700">
          Page
          <Select data-testid="figma-page" value={file.page_id ?? ""} disabled={busy} onChange={(event) => onRead({ page_id: event.target.value })}>
            {file.pages.map((page) => (
              <option key={page.id} value={page.id}>
                {page.name}
              </option>
            ))}
          </Select>
        </label>
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="secondary" data-testid="figma-refresh" loading={busy} onClick={() => onRead({})}>
            {busy ? "Reading Figma…" : "Refresh"}
          </Button>
          <a href={file.url} target="_blank" rel="noopener noreferrer" className="text-sm font-medium text-indigo-700 hover:underline">
            Open in Figma
          </a>
          <Button size="sm" variant="ghost" data-testid="figma-file-remove" onClick={() => setRemoving(true)}>
            Remove file
          </Button>
        </div>
        <p className="w-full text-xs text-slate-500" data-testid="figma-read-at">
          Read {formatWhen(file.read_at)}. Changed something in Figma? Press Refresh.
        </p>
      </div>

      {frames.length === 0 ? (
        <p className="rounded-lg border border-dashed border-slate-300 bg-white p-6 text-center text-sm text-slate-700" data-testid="figma-no-frames">
          {file.frames.length === 0 ? "This page has no frames. Choose the page your posts are on." : "No frame on this page has the size of a social post. Choose another page, or show all frames."}
        </p>
      ) : (
        <ul className="grid min-w-0 grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5" data-testid="figma-frames">
          {frames.map((frame) => (
            <li key={frame.id} className="min-w-0">
              <FrameCard frame={frame} order={picked.indexOf(frame) + 1} disabled={picked.length >= MAX_POSTS} onToggle={() => toggle(frame.id)} />
            </li>
          ))}
        </ul>
      )}
      {hidden > 0 ? (
        <button type="button" data-testid="figma-show-all" className="justify-self-start text-sm font-medium text-indigo-700 hover:underline" onClick={() => setAll((value) => !value)}>
          {all ? "Show only frames with a social post's size" : `Show ${hidden} more ${hidden === 1 ? "frame" : "frames"} of other sizes`}
        </button>
      ) : null}

      <div className="sticky bottom-0 z-10 -mx-3 flex min-w-0 flex-wrap items-center gap-2 border-t border-slate-200 bg-white/95 px-3 py-3 sm:mx-0 sm:rounded-lg sm:border" data-testid="figma-choice">
        <p className="mr-auto text-sm text-slate-800" data-testid="figma-chosen">
          {picked.length === 0 ? "Choose the posts to add." : `${picked.length} chosen`}
        </p>
        {picked.length > 0 ? (
          <Button size="sm" variant="ghost" onClick={() => setChosen([])}>
            Clear
          </Button>
        ) : null}
        {picked.length > 1 && picked.length <= MAX_SLIDES ? (
          <Button size="sm" variant="secondary" data-testid="figma-carousel" onClick={() => setPreparing([{ frames: picked }])}>
            Make one carousel
          </Button>
        ) : null}
        <Button size="sm" data-testid="figma-next" disabled={picked.length === 0} onClick={() => setPreparing(picked.map((frame) => ({ frames: [frame] })))}>
          {picked.length > 1 ? `Next: ${picked.length} posts` : "Next"}
        </Button>
      </div>

      <ConfirmDialog open={removing} title="Remove this Figma file?" confirmLabel="Remove" busy={remove.isPending} onConfirm={() => remove.mutate()} onCancel={() => setRemoving(false)}>
        <p>It leaves this list. Nothing changes in Figma, and the posts you added from it stay.</p>
        {remove.error ? <ErrorNote error={remove.error} /> : null}
      </ConfirmDialog>
    </div>
  );
}

export function FigmaTab({ brand, date }: { brand: BrandSummary; date: string }) {
  const client = useQueryClient();
  const query = useFigmaPosts(brand.id);
  const [fileId, setFileId] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const refresh = () => client.invalidateQueries({ queryKey: figmaKeys.all });
  const read = useMutation({
    mutationFn: ({ id, body }: { id: string; body: FigmaFileRead }) => api.post<FigmaFileView>(`/figma/files/${encodeURIComponent(id)}/read`, body),
    onSettled: refresh,
  });

  if (query.isPending) return <Loading label="Loading your Figma posts…" />;
  if (query.error || !query.data) return <ErrorNote error={query.error} onRetry={() => void query.refetch()} />;
  const { connection, files } = query.data;
  const file = files.find((item) => item.id === fileId) ?? files[0];

  return (
    <div className="grid min-w-0 gap-4" data-testid="figma-tab" data-state={connection.state}>
      {connection.state !== "connected" ? (
        <section className="grid min-w-0 gap-3 rounded-lg border border-slate-200 bg-white p-4" data-testid="figma-connect-card">
          <div>
            <h2 className="text-base font-semibold text-slate-900">Connect Figma once</h2>
            {connection.reason ? <p className="mt-1 break-words text-sm text-slate-700">{connection.reason}</p> : null}
          </div>
          <FigmaTokenForm onSaved={() => void refresh()} />
        </section>
      ) : null}

      {connection.state === "connected" && (files.length === 0 || adding) ? (
        <FileForm
          brandId={brand.id}
          first={files.length === 0}
          onAdded={(added) => {
            setAdding(false);
            setFileId(added.id);
            void refresh();
          }}
          onCancel={files.length > 0 ? () => setAdding(false) : undefined}
        />
      ) : null}

      {files.length > 0 && !adding ? (
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {files.length > 1 ? (
            <Select aria-label="Figma file" data-testid="figma-file" className="!w-auto max-w-full" value={file?.id ?? ""} onChange={(event) => setFileId(event.target.value)}>
              {files.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </Select>
          ) : (
            <h2 className="min-w-0 break-words text-base font-semibold text-slate-900" data-testid="figma-file-name">
              {file?.name}
            </h2>
          )}
          {connection.state === "connected" ? (
            <Button size="sm" variant="ghost" data-testid="figma-another" onClick={() => setAdding(true)}>
              Add another file
            </Button>
          ) : null}
        </div>
      ) : null}

      {read.error ? <ErrorNote error={read.error} testId="figma-read-error" /> : null}
      {file ? (
        <FileBoard
          key={`${file.id}-${file.page_id ?? ""}`}
          file={file}
          date={date}
          busy={read.isPending}
          onRead={(body) => read.mutate({ id: file.id, body })}
          onRemoved={() => {
            setFileId(null);
            void refresh();
          }}
          onDone={() => void refresh()}
        />
      ) : null}
    </div>
  );
}
