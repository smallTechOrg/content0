// The review queue: posts in review (or with changes requested), oldest submission first, with their check
// summary, author and open-comment count; filters by brand, channel and author; select the fully passing posts
// and approve them together (admin), with every skipped post listed with its reason.
import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { api } from "../../api/client";
import type { BulkApprove, BulkApproveResult, Channel, Page, ReviewQueueItem, ReviewQueueStatus } from "../../api/types";
import { keys } from "../../app/query";
import { useBrands, useSession } from "../../app/session";
import { Badge, Button, EmptyState, ErrorNote, Select, useToast } from "../../ui";
import { ALL_CHANNELS, channelName, CheckChip, formatName, formatWhen, Loading, StatusBadge } from "../posts/shared";
import { reviewKeys } from "./keys";

const PAGE = 20;
const BULK_MAX = 50;
const STATUSES: { key: ReviewQueueStatus; label: string }[] = [
  { key: "in_review", label: "In review" },
  { key: "changes_requested", label: "Changes requested" },
];

function notApprovableReason(item: ReviewQueueItem): string {
  if (item.status !== "in_review") return "Not in review";
  if (item.working) return "The agent is working on it";
  if (!item.preflight) return "Not checked yet";
  if (item.preflight.failed > 0) return "A check failed: approve it on its own page with a reason";
  return "Cannot be approved in bulk";
}

type RowProps = { item: ReviewQueueItem; selectable: boolean; selected: boolean; onToggle: () => void };

function QueueRow({ item, selectable, selected, onToggle }: RowProps) {
  const checkboxId = `queue-select-${item.id}`;
  return (
    <li
      data-testid="queue-row"
      data-post-id={item.id}
      data-status={item.status}
      data-bulk-approvable={item.bulk_approvable}
      className="flex min-w-0 gap-3 rounded-lg border border-slate-200 bg-white p-3"
    >
      {selectable ? (
        <div className="pt-1">
          <input
            id={checkboxId}
            type="checkbox"
            data-testid="queue-select"
            aria-label={`Select ${item.title}`}
            className="h-4 w-4"
            checked={selected}
            disabled={!item.bulk_approvable}
            title={item.bulk_approvable ? undefined : notApprovableReason(item)}
            onChange={onToggle}
          />
        </div>
      ) : null}
      {item.thumbnail ? <img src={item.thumbnail.url} alt="" loading="lazy" className="hidden h-16 w-16 shrink-0 rounded object-contain sm:block" /> : null}
      <div className="grid min-w-0 flex-1 gap-1">
        <Link to={`/posts/${item.id}`} data-testid="queue-open" className="min-w-0 break-words text-sm font-semibold text-indigo-700 hover:underline">
          {item.title}
        </Link>
        <p className="min-w-0 break-words text-xs text-slate-600">
          {item.brand_name} · {formatName(item.format)} · {item.channels.map(channelName).join(", ")}
        </p>
        <p className="min-w-0 break-words text-xs text-slate-600">
          <span data-testid="queue-author">{item.author_name || item.author_sub || "Unknown author"}</span>
          {item.submitted_at ? ` · submitted ${formatWhen(item.submitted_at)}` : ` · created ${formatWhen(item.created_at)}`}
        </p>
        <div className="flex min-w-0 flex-wrap items-center gap-1.5">
          <StatusBadge status={item.status} testId="queue-status" />
          <CheckChip summary={item.preflight} testId="queue-checks" />
          <Badge tone={item.open_comments > 0 ? "warning" : "neutral"} data-testid="queue-open-comments" data-count={item.open_comments}>
            {item.open_comments === 1 ? "1 open comment" : `${item.open_comments} open comments`}
          </Badge>
          {item.flags_count > 0 ? <Badge tone="warning">{item.flags_count === 1 ? "1 caption flag" : `${item.flags_count} caption flags`}</Badge> : null}
          {item.working ? <Badge tone="info">Working</Badge> : null}
        </div>
        {selectable && !item.bulk_approvable && item.status === "in_review" ? (
          <p className="text-xs text-slate-500" data-testid="queue-not-approvable">
            {notApprovableReason(item)}
          </p>
        ) : null}
      </div>
    </li>
  );
}

function BulkResult({ result, titles, onClose }: { result: BulkApproveResult; titles: Map<string, string>; onClose: () => void }) {
  return (
    <div data-testid="bulk-result" role="status" className="min-w-0 rounded-md border border-slate-200 bg-white p-3 text-sm">
      <p className="font-medium text-slate-900" data-testid="bulk-approved-count">
        {result.approved.length === 1 ? "1 post approved." : `${result.approved.length} posts approved.`}
        {result.skipped.length > 0 ? ` ${result.skipped.length} skipped:` : ""}
      </p>
      {result.skipped.length > 0 ? (
        <ul className="mt-2 grid gap-1" data-testid="bulk-skipped">
          {result.skipped.map((skip) => (
            <li key={skip.post_id} data-testid="bulk-skipped-row" data-post-id={skip.post_id} className="min-w-0 break-words text-rose-900">
              <span className="font-medium">{titles.get(skip.post_id) ?? skip.post_id}</span>: {skip.reason}
            </li>
          ))}
        </ul>
      ) : null}
      <Button size="sm" variant="ghost" className="mt-2" onClick={onClose}>
        Close
      </Button>
    </div>
  );
}

export function ReviewQueue() {
  const { can } = useSession();
  const isAdmin = can("admin");
  const { brands } = useBrands();
  const client = useQueryClient();
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  const brandId = params.get("brand") ?? "";
  const channelParam = params.get("channel") ?? "";
  const channel = (ALL_CHANNELS as string[]).includes(channelParam) ? (channelParam as Channel) : "";
  const author = params.get("author") ?? "";
  const status: ReviewQueueStatus = params.get("status") === "changes_requested" ? "changes_requested" : "in_review";
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [result, setResult] = useState<BulkApproveResult | null>(null);
  // the authors seen in the queue so far: there is no people list route, so the filter offers who appeared (A116)
  const [authors, setAuthors] = useState<Map<string, string>>(new Map());

  const setFilter = (key: string, value: string) => {
    setSelected(new Set());
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        if (value) next.set(key, value);
        else next.delete(key);
        return next;
      },
      { replace: true },
    );
  };

  const filters = { brand_id: brandId, channel, author, status };
  const query = useInfiniteQuery({
    queryKey: reviewKeys.queue(filters),
    initialPageParam: 0,
    queryFn: ({ pageParam }) => api.get<Page<ReviewQueueItem>>("/review/queue", { ...filters, limit: PAGE, offset: pageParam }),
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((sum, page) => sum + page.items.length, 0);
      return last.items.length > 0 && loaded < last.total ? loaded : undefined;
    },
  });
  const items = useMemo(() => query.data?.pages.flatMap((page) => page.items) ?? [], [query.data]);
  const total = query.data?.pages[0]?.total ?? 0;
  useEffect(() => {
    setAuthors((known) => {
      const fresh = items.filter((item) => item.author_sub && known.get(item.author_sub) !== (item.author_name || item.author_sub));
      if (fresh.length === 0) return known;
      const next = new Map(known);
      for (const item of fresh) next.set(item.author_sub, item.author_name || item.author_sub);
      return next;
    });
  }, [items]);
  const titles = useMemo(() => new Map(items.map((item) => [item.id, item.title])), [items]);
  const approvable = items.filter((item) => item.bulk_approvable);
  const chosen = items.filter((item) => selected.has(item.id)).map((item) => item.id);
  const selectable = isAdmin && status === "in_review";
  const filtered = Boolean(brandId || channel || author);

  const bulk = useMutation({
    mutationFn: (body: BulkApprove) => api.post<BulkApproveResult>("/review/bulk-approve", body),
    onSuccess: (answer) => {
      setResult(answer);
      setSelected(new Set());
      void client.invalidateQueries({ queryKey: reviewKeys.queueAll });
      void client.invalidateQueries({ queryKey: keys.posts() });
      for (const id of answer.approved) void client.invalidateQueries({ queryKey: keys.post(id) });
      toast.show(answer.approved.length === 1 ? "1 post approved" : `${answer.approved.length} posts approved`, answer.skipped.length > 0 ? "info" : "success");
    },
  });

  const toggle = (id: string) =>
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const allPassingChosen = approvable.length > 0 && approvable.every((item) => selected.has(item.id));

  const authorOptions = [...authors.entries()];
  if (author && !authors.has(author)) authorOptions.push([author, author]);

  return (
    <section className="grid min-w-0 gap-4" data-testid="review-queue" aria-labelledby="review-queue-title">
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h2 id="review-queue-title" className="text-base font-semibold text-slate-900">
            Queue
          </h2>
          {query.data ? (
            <p className="text-sm text-slate-600" data-testid="queue-total">
              {total === 1 ? "1 post" : `${total} posts`}, oldest submission first
            </p>
          ) : null}
        </div>
      </div>

      <details className="min-w-0" open={Boolean(brandId || channel || author || status !== "in_review")} data-testid="queue-filters-toggle">
      <summary className="cursor-pointer text-sm font-medium text-slate-700">Filter{brandId || channel || author || status !== "in_review" ? " (on)" : ""}</summary>
      <div className="mt-2 grid min-w-0 grid-cols-2 gap-2 md:grid-cols-4" data-testid="queue-filters">
        <Select aria-label="Status" data-testid="queue-filter-status" value={status} onChange={(event) => setFilter("status", event.target.value === "in_review" ? "" : event.target.value)}>
          {STATUSES.map((item) => (
            <option key={item.key} value={item.key}>
              {item.label}
            </option>
          ))}
        </Select>
        <Select aria-label="Brand" data-testid="queue-filter-brand" value={brandId} onChange={(event) => setFilter("brand", event.target.value)}>
          <option value="">All brands</option>
          {brands.map((brand) => (
            <option key={brand.id} value={brand.id}>
              {brand.name}
            </option>
          ))}
        </Select>
        <Select aria-label="Channel" data-testid="queue-filter-channel" value={channel} onChange={(event) => setFilter("channel", event.target.value)}>
          <option value="">Any channel</option>
          {ALL_CHANNELS.map((key) => (
            <option key={key} value={key}>
              {channelName(key)}
            </option>
          ))}
        </Select>
        <Select aria-label="Author" data-testid="queue-filter-author" value={author} onChange={(event) => setFilter("author", event.target.value)}>
          <option value="">Any author</option>
          {authorOptions.map(([sub, name]) => (
            <option key={sub} value={sub}>
              {name}
            </option>
          ))}
        </Select>
      </div>
      </details>

      {selectable && items.length > 0 ? (
        <div className="flex min-w-0 flex-wrap items-center gap-2" data-testid="bulk-bar">
          <Button
            size="sm"
            variant="secondary"
            data-testid="queue-select-all"
            disabled={approvable.length === 0 || bulk.isPending}
            onClick={() => setSelected(allPassingChosen ? new Set() : new Set(approvable.map((item) => item.id)))}
          >
            {allPassingChosen ? "Clear the selection" : `Select all passing (${approvable.length})`}
          </Button>
          <Button
            size="sm"
            data-testid="bulk-approve"
            disabled={chosen.length === 0 || chosen.length > BULK_MAX}
            loading={bulk.isPending}
            onClick={() => {
              setResult(null);
              bulk.mutate({ post_ids: chosen });
            }}
          >
            {chosen.length === 0 ? "Approve selected" : `Approve ${chosen.length} selected`}
          </Button>
          {chosen.length > BULK_MAX ? <span className="text-xs text-rose-700">Up to {BULK_MAX} posts at a time.</span> : null}
          {approvable.length === 0 ? <span className="text-xs text-slate-500">Only posts whose checks all pass can be approved together.</span> : null}
        </div>
      ) : null}
      {bulk.error ? <ErrorNote error={bulk.error} testId="bulk-error" /> : null}
      {result ? <BulkResult result={result} titles={titles} onClose={() => setResult(null)} /> : null}

      {query.isPending ? (
        <Loading label="Loading the queue…" />
      ) : query.error && items.length === 0 ? (
        <ErrorNote error={query.error} onRetry={() => void query.refetch()} testId="queue-error" />
      ) : items.length === 0 ? (
        filtered ? (
          <EmptyState
            testId="queue-no-match"
            title="No post matches these filters"
            text="Change a filter or clear them all."
            action={
              <Button variant="secondary" data-testid="queue-clear" onClick={() => setParams(status === "in_review" ? {} : { status }, { replace: true })}>
                Clear filters
              </Button>
            }
          />
        ) : (
          <EmptyState
            testId="queue-empty"
            title={status === "in_review" ? "Nothing waits for review" : "No post has changes requested"}
            text={status === "in_review" ? "When someone submits a post for review it shows up here, the oldest first." : "Posts sent back with a comment appear here until they are submitted again."}
            action={
              status === "in_review" ? (
                <Link to="/create" data-testid="queue-empty-create" className="rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700">
                  Create a post
                </Link>
              ) : undefined
            }
          />
        )
      ) : (
        <>
          <ul className="grid min-w-0 gap-2" data-testid="queue-list">
            {items.map((item) => (
              <QueueRow key={item.id} item={item} selectable={selectable} selected={selected.has(item.id)} onToggle={() => toggle(item.id)} />
            ))}
          </ul>
          {query.error ? <ErrorNote error={query.error} onRetry={() => void query.refetch()} /> : null}
          {query.hasNextPage ? (
            <div className="flex justify-center">
              <Button variant="secondary" data-testid="queue-load-more" loading={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
                Load more
              </Button>
            </div>
          ) : null}
        </>
      )}
    </section>
  );
}
