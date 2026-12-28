// Captions per channel: read, edit by hand, refine by instruction, copy.
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../../api/client";
import type { Caption, PostDetail, QuickInstruction } from "../../api/types";
import { useMaking } from "../../app/session";
import { Badge, Button, ErrorNote, TextArea } from "../../ui";
import type { PostPanelProps } from "./context";
import { channelName, CopyFallback, Section, useCopy } from "./shared";

const QUICK: { key: QuickInstruction; label: string }[] = [
  { key: "shorter", label: "Shorter" },
  { key: "punchier", label: "Punchier" },
  { key: "proof", label: "More proof" },
  { key: "cta", label: "Clearer call to action" },
  { key: "less_salesy", label: "Less salesy" },
  { key: "story", label: "Tell it as a story" },
];

function Count({ chars, limit }: { chars: number; limit: number }) {
  const over = chars > limit;
  return (
    <span data-testid="caption-count" data-over={over} className={`text-xs ${over ? "font-semibold text-rose-700" : "text-slate-500"}`}>
      {chars} / {limit} characters{over ? ` (${chars - limit} over)` : ""}
    </span>
  );
}

function CaptionCard({ caption, post, editable, canEdit, onDetail, refine }: PostPanelProps & { caption: Caption }) {
  const making = useMaking();
  const [mode, setMode] = useState<"read" | "edit" | "refine">("read");
  const [text, setText] = useState(caption.text);
  const [instruction, setInstruction] = useState("");
  const [everyChannel, setEveryChannel] = useState(false);
  const { copy, fallback, clear } = useCopy();

  const save = useMutation({
    mutationFn: () => api.put<PostDetail>(`/posts/${post.id}/captions/${caption.channel}`, { text }),
    onSuccess: (detail) => {
      onDetail(detail);
      setMode("read");
    },
  });
  const send = useMutation({
    mutationFn: (quick: QuickInstruction | null) =>
      refine(
        everyChannel
          ? { target: "captions", instruction: quick ? "" : instruction.trim(), ...(quick ? { quick } : {}) }
          : { target: "caption", channel: caption.channel, instruction: quick ? "" : instruction.trim(), ...(quick ? { quick } : {}) },
      ),
    onSuccess: () => {
      setInstruction("");
      setMode("read");
    },
  });
  const empty = !text.trim();

  return (
    <article data-testid={`caption-${caption.channel}`} className="min-w-0 rounded-md border border-slate-200 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-900">{channelName(caption.channel)}</h3>
        <div className="flex flex-wrap items-center gap-2">
          {caption.score !== null ? (
            <Badge tone="info" data-testid="caption-score">
              Editor score {caption.score} / 10{caption.draft_score !== null && caption.draft_score !== caption.score ? ` (draft ${caption.draft_score})` : ""}
            </Badge>
          ) : null}
          <Count chars={mode === "edit" ? text.length : caption.chars} limit={caption.limit} />
        </div>
      </div>

      {caption.flags.length > 0 ? (
        <ul className="mt-2 space-y-1">
          {caption.flags.map((flag, index) => (
            <li key={index} data-testid="caption-flag" className="rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-sm text-amber-900">
              {flag}
            </li>
          ))}
        </ul>
      ) : null}

      {mode === "edit" ? (
        <div className="mt-2 grid gap-2">
          <TextArea aria-label={`${channelName(caption.channel)} caption`} data-testid="caption-text" rows={8} value={text} disabled={save.isPending} onChange={(event) => setText(event.target.value)} />
          {empty ? <p className="text-xs text-rose-700">A caption cannot be empty.</p> : null}
          {save.error ? <ErrorNote error={save.error} /> : null}
          <div className="flex flex-wrap gap-2">
            <Button size="sm" data-testid="caption-save" loading={save.isPending} disabled={empty || !editable} onClick={() => save.mutate()}>
              Save caption
            </Button>
            <Button
              size="sm"
              variant="secondary"
              data-testid="caption-cancel"
              disabled={save.isPending}
              onClick={() => {
                setText(caption.text);
                save.reset();
                setMode("read");
              }}
            >
              Cancel
            </Button>
          </div>
        </div>
      ) : caption.text ? (
        <p data-testid="caption-body" className="mt-2 whitespace-pre-wrap break-words text-sm text-slate-800">
          {caption.text}
        </p>
      ) : (
        <p data-testid="caption-body" className="mt-2 text-sm text-slate-500">
          No caption was written for this channel yet.
        </p>
      )}

      {caption.review_notes ? (
        <p className="mt-2 break-words text-xs text-slate-600" data-testid="caption-notes">
          <span className="font-medium">Editor notes:</span> {caption.review_notes}
        </p>
      ) : null}

      {mode === "refine" ? (
        <div className="mt-3 grid gap-2 rounded-md bg-slate-50 p-3" data-testid="refine-panel">
          <div className="flex flex-wrap gap-2">
            {QUICK.map((quick) => (
              <Button key={quick.key} size="sm" variant="secondary" data-testid={`refine-quick-${quick.key}`} disabled={send.isPending || !editable} onClick={() => send.mutate(quick.key)}>
                {quick.label}
              </Button>
            ))}
          </div>
          <TextArea aria-label="Instruction" data-testid="refine-instruction" rows={2} maxLength={1000} placeholder="Or say what to change, for example: open with the number." value={instruction} disabled={send.isPending} onChange={(event) => setInstruction(event.target.value)} />
          {post.captions.length > 1 ? (
            <label className="flex items-center gap-2 text-sm text-slate-700">
              <input type="checkbox" data-testid="refine-all-channels" checked={everyChannel} onChange={(event) => setEveryChannel(event.target.checked)} />
              Apply to the captions of every channel
            </label>
          ) : null}
          {send.error ? <ErrorNote error={send.error} /> : null}
          <div className="flex flex-wrap gap-2">
            <Button size="sm" data-testid="refine-submit" loading={send.isPending} disabled={instruction.trim().length < 2 || !editable} onClick={() => send.mutate(null)}>
              Refine
            </Button>
            <Button size="sm" variant="secondary" disabled={send.isPending} onClick={() => setMode("read")}>
              Cancel
            </Button>
          </div>
        </div>
      ) : null}

      {mode === "read" ? (
        <div className="mt-3 flex flex-wrap gap-2">
          {canEdit ? (
            <>
              <Button
                size="sm"
                variant="secondary"
                data-testid="caption-edit"
                disabled={!editable}
                onClick={() => {
                  setText(caption.text);
                  setMode("edit");
                }}
              >
                Edit
              </Button>
              {making ? (
                <Button size="sm" variant="secondary" data-testid="caption-refine" disabled={!editable} onClick={() => setMode("refine")}>
                  Refine
                </Button>
              ) : null}
            </>
          ) : null}
          <Button size="sm" variant="ghost" data-testid="caption-copy" disabled={!caption.text} onClick={() => copy(caption.text, "Caption copied")}>
            Copy
          </Button>
        </div>
      ) : null}
      <CopyFallback text={fallback} onClose={clear} />
    </article>
  );
}

export function CaptionsPanel(props: PostPanelProps) {
  const { post } = props;
  return (
    <Section title="Captions" testId="captions-panel">
      {post.captions.length === 0 ? (
        <p className="text-sm text-slate-600" data-testid="captions-empty">
          No captions yet.
        </p>
      ) : (
        <div className="grid min-w-0 gap-3 lg:grid-cols-2">
          {post.captions.map((caption) => (
            <CaptionCard key={caption.channel} caption={caption} {...props} />
          ))}
        </div>
      )}
    </Section>
  );
}
