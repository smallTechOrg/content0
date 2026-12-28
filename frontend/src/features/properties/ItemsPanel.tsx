// The items of one property, newest first: title, date, link, topics, and the posts already made from it.
// "Repurpose" (editor) starts the split at once and shows its live progress, then the candidates to pick.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";

import type { JobView, Property, PropertyItem, RepurposeRequest } from "../../api/types";
import { useMaking, useSession } from "../../app/session";
import { Badge, Button, EmptyState, ErrorNote, TextArea, TextInput, useToast } from "../../ui";
import { formatName, Loading } from "../posts/shared";
import { propertyApi, propertyKeys, useCandidates, useItems } from "./api";
import { CandidateList } from "./Candidates";
import { formatDay, isSocial, JobPanel, safeHref } from "./parts";

const ORIGIN_NAMES: Record<PropertyItem["origin"], string> = {
  sitemap: "From the sitemap",
  feed: "From the feed",
  link: "Read from a link",
  paste: "Pasted",
  csv: "From a CSV",
  publication: "Published through content0",
  export: "From a LinkedIn export",
  service: "from Zernio",
};

// Order and names of the numbers a LinkedIn page export carries; ctr and engagement_rate are 0..1.
const METRIC_LABELS: [key: string, one: string, many: string][] = [
  ["impressions", "impression", "impressions"],
  ["views", "view", "views"],
  ["clicks", "click", "clicks"],
  ["reactions", "reaction", "reactions"],
  ["comments", "comment", "comments"],
  ["shares", "repost", "reposts"],
  ["follows", "follow", "follows"],
];

function percent(value: number): string {
  return `${(value * 100).toLocaleString(undefined, { maximumFractionDigits: 1 })}%`;
}

/** "1,840 impressions · 96 reactions · 4 comments · 1 repost · CTR 0.7%", or "" when there are none. */
function formatMetrics(metrics: Record<string, number> | undefined): string {
  if (!metrics) return "";
  const parts: string[] = [];
  for (const [key, one, many] of METRIC_LABELS) {
    const value = metrics[key];
    if (typeof value === "number" && Number.isFinite(value)) parts.push(`${value.toLocaleString()} ${value === 1 ? one : many}`);
  }
  if (typeof metrics.ctr === "number" && Number.isFinite(metrics.ctr)) parts.push(`CTR ${percent(metrics.ctr)}`);
  if (typeof metrics.engagement_rate === "number" && Number.isFinite(metrics.engagement_rate)) parts.push(`Engagement ${percent(metrics.engagement_rate)}`);
  return parts.join(" · ");
}

function RepurposeOptions({ busy, onStart }: { busy: boolean; onStart: (body: RepurposeRequest) => void }) {
  const [notes, setNotes] = useState("");
  const [video, setVideo] = useState(false);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    onStart({ allow_video: video, ...(notes.trim() ? { notes: notes.trim() } : {}) });
  };
  return (
    <details className="min-w-0 rounded-md border border-slate-200 bg-white p-2 text-sm" data-testid="repurpose-options">
      <summary className="cursor-pointer font-medium text-slate-800">Repurpose again with notes</summary>
      <form onSubmit={submit} className="mt-2 grid min-w-0 gap-2">
        <label className="grid min-w-0 gap-1">
          <span className="text-slate-700">What to look for (optional)</span>
          <TextArea rows={2} maxLength={1000} data-testid="repurpose-notes" value={notes} onChange={(event) => setNotes(event.target.value)} />
        </label>
        <label className="inline-flex items-center gap-1.5">
          <input type="checkbox" data-testid="repurpose-video" checked={video} onChange={(event) => setVideo(event.target.checked)} />
          Video may be suggested
        </label>
        <div>
          <Button type="submit" size="sm" loading={busy} data-testid="repurpose-start">
            Repurpose
          </Button>
        </div>
      </form>
    </details>
  );
}

function ItemRow({ brandId, item }: { brandId: string; item: PropertyItem }) {
  const { can } = useSession();
  const making = useMaking();
  const client = useQueryClient();
  const toast = useToast();
  // A230: arriving from the Calendar's "Make a new post from this" (?item=): this item is picked out and in view
  const [params] = useSearchParams();
  const picked = params.get("item") === item.id;
  const row = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (picked) row.current?.scrollIntoView?.({ block: "center" });
  }, [picked]);
  const [open, setOpen] = useState(false);
  const [jobId, setJobId] = useState<string | null>(null);
  const candidates = useCandidates(item.property_id, item.id, open);
  const href = safeHref(item.url);
  const numbers = formatMetrics(item.metrics);

  const repurpose = useMutation({
    mutationFn: (body: RepurposeRequest) => propertyApi.repurpose(item.property_id, item.id, body),
    onSuccess: (started) => {
      setOpen(true);
      setJobId(started.job_id);
    },
  });
  const onDone = (job: JobView) => {
    void client.invalidateQueries({ queryKey: propertyKeys.candidates(item.id) });
    void client.invalidateQueries({ queryKey: propertyKeys.itemsAll(item.property_id) });
    if (job.status === "succeeded") {
      const count = ((job.result as { candidate_ids?: string[] } | undefined)?.candidate_ids ?? []).length;
      toast.show(count === 1 ? "1 candidate found" : `${count} candidates found`, "success");
      setJobId(null);
    } else {
      toast.show(job.error?.message ?? "Repurposing failed", "error");
    }
  };

  return (
    <li ref={row} data-testid="item-row" data-item-id={item.id} data-picked={picked ? "true" : undefined} className={`grid min-w-0 gap-2 rounded-lg border bg-white p-3 ${picked ? "border-indigo-400 ring-2 ring-indigo-300" : "border-slate-200"}`}>
      <div className="grid min-w-0 gap-1">
        {href ? (
          <a href={href} target="_blank" rel="noopener noreferrer" className="min-w-0 break-words text-sm font-semibold text-indigo-700 hover:underline" data-testid="item-title">
            {item.title}
          </a>
        ) : (
          <p className="min-w-0 break-words text-sm font-semibold text-slate-900" data-testid="item-title">
            {item.title}
          </p>
        )}
        <p className="min-w-0 break-words text-xs text-slate-600">
          <span data-testid="item-date">{item.published_at ? formatDay(item.published_at) : "No date"}</span> · {ORIGIN_NAMES[item.origin] ?? item.origin}
          {item.format ? ` · ${formatName(item.format)}` : ""} · {item.chars.toLocaleString()} characters
        </p>
        {numbers ? (
          <p className="min-w-0 break-words text-xs font-medium text-slate-700" data-testid="item-metrics">
            {numbers}
          </p>
        ) : null}
        {item.preview ? <p className="line-clamp-2 min-w-0 break-words text-sm text-slate-700">{item.preview}</p> : null}
        {item.topics.length > 0 ? (
          <div className="flex min-w-0 flex-wrap gap-1" data-testid="item-topics">
            {item.topics.map((topic) => (
              <Badge key={topic} className="max-w-full break-all">
                {topic}
              </Badge>
            ))}
          </div>
        ) : null}
        {item.post_ids.length > 0 ? (
          <p className="min-w-0 break-words text-xs text-slate-700" data-testid="item-used-in">
            Already used in:{" "}
            {item.post_ids.map((postId, index) => (
              <span key={postId}>
                {index > 0 ? ", " : ""}
                <Link to={`/posts/${postId}`} className="font-medium text-indigo-700 hover:underline" data-testid="item-post-link">
                  Post {index + 1}
                </Link>
              </span>
            ))}
          </p>
        ) : null}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {can("editor") && making ? (
          <Button size="sm" variant="secondary" loading={repurpose.isPending || Boolean(jobId)} onClick={() => repurpose.mutate({ allow_video: false })} data-testid="item-repurpose">
            Repurpose
          </Button>
        ) : null}
        {making && (item.candidate_count > 0 || open) ? (
          <Button size="sm" variant="ghost" onClick={() => setOpen(!open)} aria-expanded={open} data-testid="item-candidates">
            {open ? "Hide candidates" : item.candidate_count === 1 ? "1 candidate" : `${item.candidate_count} candidates`}
          </Button>
        ) : null}
      </div>
      {repurpose.isError ? <ErrorNote error={repurpose.error} testId="repurpose-error" /> : null}
      {jobId ? <JobPanel jobId={jobId} testId="repurpose-progress" onDone={onDone} onClose={() => setJobId(null)} /> : null}
      {open && !jobId ? (
        <div className="grid min-w-0 gap-2 border-t border-slate-100 pt-2">
          {candidates.isPending ? <Loading label="Loading the candidates…" /> : null}
          {candidates.isError ? <ErrorNote error={candidates.error} onRetry={() => void candidates.refetch()} /> : null}
          {candidates.data ? <CandidateList brandId={brandId} item={item} candidates={candidates.data.items} /> : null}
          {can("editor") ? <RepurposeOptions busy={repurpose.isPending} onStart={(body) => repurpose.mutate(body)} /> : null}
        </div>
      ) : null}
    </li>
  );
}

export function ItemsPanel({ property }: { property: Property }) {
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => {
    const timer = window.setTimeout(() => setQ(search.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [search]);
  const query = useItems(property.id, q);

  return (
    <section className="grid min-w-0 gap-3" data-testid="item-list" aria-label={`Items of ${property.name}`}>
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-900">
          Items {query.isSuccess ? <span className="font-normal text-slate-500">({query.total})</span> : null}
        </h3>
        <TextInput
          type="search"
          aria-label="Search the items"
          placeholder="Search the items"
          data-testid="item-search"
          className="sm:max-w-xs"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
      </div>
      {query.isPending ? <Loading label="Loading the items…" /> : null}
      {query.isError ? <ErrorNote error={query.error} onRetry={() => void query.refetch()} /> : null}
      {query.isSuccess && query.items.length === 0 ? (
        <EmptyState
          testId="items-empty"
          title={q ? "No item matches" : "No items yet"}
          text={q ? "Try other words." : isSocial(property.kind) ? "Import the account's past posts below." : "Read the property to list its pages and posts."}
        />
      ) : null}
      {query.items.length > 0 ? (
        <ul className="grid min-w-0 gap-2">
          {query.items.map((item) => (
            <ItemRow key={item.id} brandId={property.brand_id} item={item} />
          ))}
        </ul>
      ) : null}
      {query.hasNextPage ? (
        <div>
          <Button variant="secondary" size="sm" loading={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()} data-testid="items-more">
            Load more
          </Button>
        </div>
      ) : null}
    </section>
  );
}
