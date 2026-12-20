// References attached to one request: pasted text, a link, or a file (PDF, TXT, MD, PNG, JPG).
import { useMutation } from "@tanstack/react-query";
import { useRef, useState } from "react";

import { api } from "../../api/client";
import type { Reference, ReferenceCreate } from "../../api/types";
import { Button, ErrorNote, TextArea, TextInput } from "../../ui";

type Props = {
  brandId: string;
  references: Reference[];
  keptCount: number;
  onDropKept: () => void;
  onChange: (references: Reference[]) => void;
  disabled?: boolean;
};

const IMAGE_NOTE = "Shown to reviewers; not read by the agent.";

export function ReferencesField({ brandId, references, keptCount, onDropKept, onChange, disabled = false }: Props) {
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [url, setUrl] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);
  const latest = useRef(references);
  latest.current = references;
  const added = (reference: Reference) => onChange([...latest.current, reference]);

  const addText = useMutation({
    mutationFn: () => api.post<Reference>("/references", { brand_id: brandId, kind: "text", title: title.trim(), text } satisfies ReferenceCreate),
    onSuccess: (reference) => {
      added(reference);
      setTitle("");
      setText("");
    },
  });
  const addUrl = useMutation({
    mutationFn: () => api.post<Reference>("/references", { brand_id: brandId, kind: "url", url: url.trim() } satisfies ReferenceCreate),
    onSuccess: (reference) => {
      added(reference);
      setUrl("");
    },
  });
  const upload = useMutation({
    mutationFn: (file: File) => {
      const form = new FormData();
      form.append("brand_id", brandId);
      form.append("file", file);
      return api.upload<Reference>("/references/upload", form);
    },
    onSuccess: added,
    onSettled: () => {
      if (fileInput.current) fileInput.current.value = "";
    },
  });
  const error = addText.error ?? addUrl.error ?? upload.error;
  const off = disabled || !brandId;

  return (
    <fieldset className="min-w-0 rounded-md border border-slate-200 p-3" data-testid="references">
      <legend className="px-1 text-sm font-medium text-slate-800">References</legend>
      <p className="mb-3 text-xs text-slate-500">Material for this post only: facts, a brief, a page to read. Text, PDF, TXT and MD files are read by the agent.</p>

      {keptCount > 0 ? (
        <p className="mb-3 flex flex-wrap items-center gap-2 text-sm text-slate-700" data-testid="reference-kept">
          {keptCount === 1 ? "1 reference is already attached to this post." : `${keptCount} references are already attached to this post.`}
          <button type="button" className="text-xs font-medium text-indigo-700 hover:underline" onClick={onDropKept} disabled={disabled}>
            Leave them out
          </button>
        </p>
      ) : null}

      {references.length > 0 ? (
        <ul className="mb-3 divide-y divide-slate-100 rounded-md border border-slate-200" data-testid="reference-list">
          {references.map((reference) => (
            <li key={reference.id} data-testid="reference-item" className="flex min-w-0 items-start justify-between gap-2 px-3 py-2 text-sm">
              <div className="min-w-0">
                <p className="break-words font-medium text-slate-900">{reference.title}</p>
                <p className="text-xs text-slate-500">
                  {reference.kind === "text" ? `Text, ${reference.chars} characters` : reference.kind === "url" ? "Link, read when the post is made" : reference.readable ? `File, ${reference.chars} characters read` : "Image"}
                </p>
                {!reference.readable ? (
                  <p className="text-xs text-amber-800" data-testid="reference-image-note">
                    {IMAGE_NOTE}
                  </p>
                ) : null}
              </div>
              <button
                type="button"
                data-testid="reference-remove"
                className="shrink-0 text-xs font-medium text-rose-700 hover:underline"
                disabled={disabled}
                onClick={() => onChange(references.filter((item) => item.id !== reference.id))}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      ) : null}

      <div className="grid min-w-0 gap-4 md:grid-cols-3">
        <div className="grid min-w-0 content-start gap-2">
          <p className="text-xs font-medium text-slate-700">Paste text</p>
          <TextInput aria-label="Reference title" placeholder="Title" data-testid="reference-text-title" value={title} disabled={off} maxLength={200} onChange={(event) => setTitle(event.target.value)} />
          <TextArea aria-label="Reference text" placeholder="Text" rows={3} data-testid="reference-text" value={text} disabled={off} onChange={(event) => setText(event.target.value)} />
          <div>
            <Button variant="secondary" size="sm" data-testid="reference-add-text" loading={addText.isPending} disabled={off || !title.trim() || !text.trim()} onClick={() => addText.mutate()}>
              Add text
            </Button>
          </div>
        </div>
        <div className="grid min-w-0 content-start gap-2">
          <p className="text-xs font-medium text-slate-700">Add a link</p>
          <TextInput aria-label="Reference link" type="url" placeholder="https://…" data-testid="reference-url" value={url} disabled={off} onChange={(event) => setUrl(event.target.value)} />
          <div>
            <Button variant="secondary" size="sm" data-testid="reference-add-url" loading={addUrl.isPending} disabled={off || !url.trim()} onClick={() => addUrl.mutate()}>
              Add link
            </Button>
          </div>
        </div>
        <div className="grid min-w-0 content-start gap-2">
          <label className="text-xs font-medium text-slate-700" htmlFor="reference-upload-input">
            Upload a file
          </label>
          <input
            id="reference-upload-input"
            ref={fileInput}
            type="file"
            accept=".pdf,.txt,.md,.markdown,.png,.jpg,.jpeg"
            data-testid="reference-upload-input"
            disabled={off || upload.isPending}
            className="block w-full min-w-0 text-sm text-slate-700 file:mr-2 file:rounded-md file:border file:border-slate-300 file:bg-white file:px-2.5 file:py-1.5 file:text-sm file:font-medium"
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) upload.mutate(file);
            }}
          />
          <p className="text-xs text-slate-500">PDF, TXT, MD, PNG or JPG. Images: {IMAGE_NOTE.charAt(0).toLowerCase() + IMAGE_NOTE.slice(1)}</p>
          {upload.isPending ? <p className="text-xs text-slate-600">Uploading…</p> : null}
        </div>
      </div>
      {error ? (
        <div className="mt-3">
          <ErrorNote error={error} testId="reference-error" />
        </div>
      ) : null}
    </fieldset>
  );
}
