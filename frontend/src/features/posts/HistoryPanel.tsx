// History: every revision of the post, with "View" (its captions and specs) and "Restore".
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../../api/client";
import type { JobStarted, Page, Revision, RevisionDetail } from "../../api/types";
import { keys } from "../../app/query";
import { Badge, Button, ConfirmDialog, ErrorNote, useToast } from "../../ui";
import type { PostPanelProps } from "./context";
import { channelName, formatWhen, Loading, Section } from "./shared";
import { slidesOfAny, visualSummary } from "./spec";

const KINDS: Record<string, string> = { generated: "Generated", edit: "Edited", refine: "Refined", rerender: "Rendered again", restore: "Restored", status: "Status" };

function RevisionView({ postId, number }: { postId: string; number: number }) {
  const query = useQuery({
    queryKey: [...keys.postRevisions(postId), number],
    queryFn: () => api.get<RevisionDetail>(`/posts/${postId}/revisions/${number}`),
    staleTime: 60_000,
  });
  if (query.isPending) return <Loading label="Loading this revision…" />;
  if (query.error) return <ErrorNote error={query.error} onRetry={() => void query.refetch()} />;
  const detail = query.data;
  return (
    <div data-testid="revision-detail" className="grid min-w-0 gap-3 rounded-md bg-slate-50 p-3 text-sm">
      {detail.captions.length === 0 && detail.assets.length === 0 ? <p className="text-slate-600">This revision holds no captions and no visual.</p> : null}
      {detail.captions.map((caption) => (
        <div key={caption.channel} className="min-w-0" data-testid="revision-caption">
          <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{channelName(caption.channel)} caption</p>
          <p className="mt-1 whitespace-pre-wrap break-words text-slate-800">{caption.text || "(empty)"}</p>
        </div>
      ))}
      {detail.assets.map((asset, assetIndex) => {
        const slides = slidesOfAny(asset.spec);
        return (
          <div key={asset.id || assetIndex} className="min-w-0" data-testid="revision-asset">
            <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">
              Visual {detail.assets.length > 1 ? assetIndex + 1 : ""} {asset.mode ? `· mode ${asset.mode}` : ""}
            </p>
            <ol className="mt-1 space-y-1">
              {slides.map((slide, index) => (
                <li key={index} className="min-w-0 break-words text-slate-800">
                  {slides.length > 1 ? <span className="mr-1 text-xs text-slate-500">{index + 1}.</span> : null}
                  <span className="font-medium">{slide.headline || "(no headline)"}</span>
                  {visualSummary(slide.visual) ? <span className="text-slate-600"> · {visualSummary(slide.visual)}</span> : null}
                  {slide.footer?.source ? <span className="text-slate-500"> · Source: {slide.footer.source}</span> : null}
                </li>
              ))}
            </ol>
          </div>
        );
      })}
    </div>
  );
}

export function HistoryPanel({ post, editable, canEdit, onJobStarted }: PostPanelProps) {
  const toast = useToast();
  const [viewing, setViewing] = useState<number | null>(null);
  const [restoring, setRestoring] = useState<Revision | null>(null);
  const query = useQuery({
    queryKey: keys.postRevisions(post.id),
    queryFn: () => api.get<Page<Revision>>(`/posts/${post.id}/revisions`, { limit: 50 }),
  });
  const restore = useMutation({
    mutationFn: (number: number) => api.post<JobStarted>(`/posts/${post.id}/revisions/${number}/restore`),
    onSuccess: async (_, number) => {
      setRestoring(null);
      toast.show(`Revision ${number} restored`, "success");
      await onJobStarted();
    },
  });
  const items = query.data?.items ?? [];

  return (
    <Section title="History" testId="history-panel" note={query.data && query.data.total > items.length ? `The latest ${items.length} of ${query.data.total} revisions` : undefined}>
      {query.isPending ? (
        <Loading label="Loading the history…" />
      ) : query.error ? (
        <ErrorNote error={query.error} onRetry={() => void query.refetch()} />
      ) : items.length === 0 ? (
        <p className="text-sm text-slate-600" data-testid="revision-list">
          No revisions yet. The first appears when the post has been produced.
        </p>
      ) : (
        <ol data-testid="revision-list" className="divide-y divide-slate-100 rounded-md border border-slate-200">
          {items.map((revision) => {
            const current = revision.number === post.revision;
            return (
              <li key={revision.number} data-testid="revision-item" data-number={revision.number} className="min-w-0 px-3 py-2 text-sm">
                <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0">
                    <p className="break-words text-slate-900">
                      <span className="mr-2 font-semibold">#{revision.number}</span>
                      {revision.summary || KINDS[revision.kind] || revision.kind}
                      {current ? (
                        <Badge tone="info" className="ml-2">
                          Current
                        </Badge>
                      ) : null}
                    </p>
                    <p className="text-xs text-slate-500">
                      {KINDS[revision.kind] ?? revision.kind} · {revision.created_by} · {formatWhen(revision.created_at)}
                    </p>
                  </div>
                  <div className="flex shrink-0 flex-wrap gap-2">
                    <Button size="sm" variant="ghost" data-testid="revision-view" aria-expanded={viewing === revision.number} onClick={() => setViewing(viewing === revision.number ? null : revision.number)}>
                      {viewing === revision.number ? "Hide" : "View"}
                    </Button>
                    {canEdit && !current && !post.uploaded ? (
                      <Button
                        size="sm"
                        variant="secondary"
                        data-testid="revision-restore"
                        disabled={!editable}
                        onClick={() => {
                          restore.reset();
                          setRestoring(revision);
                        }}
                      >
                        Restore
                      </Button>
                    ) : null}
                  </div>
                </div>
                {viewing === revision.number ? (
                  <div className="mt-2">
                    <RevisionView postId={post.id} number={revision.number} />
                  </div>
                ) : null}
              </li>
            );
          })}
        </ol>
      )}
      <ConfirmDialog
        open={restoring !== null}
        title={restoring ? `Restore revision ${restoring.number}?` : "Restore"}
        confirmLabel="Restore"
        busy={restore.isPending}
        onCancel={() => setRestoring(null)}
        onConfirm={() => {
          if (restoring) restore.mutate(restoring.number);
        }}
      >
        <p>The captions go back to this revision at once and the visual is rendered again. What the post has now stays in the history.</p>
        {restore.error ? (
          <div className="mt-3">
            <ErrorNote error={restore.error} />
          </div>
        ) : null}
      </ConfirmDialog>
    </Section>
  );
}
