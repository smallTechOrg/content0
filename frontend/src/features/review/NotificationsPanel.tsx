// The caller's notifications (in-app, A48): unread count, the list newest first, mark one or all as read.
// The full list lives on the review page; the shell's bell (NotificationsBell) shows the count and the latest.
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import { Link } from "react-router";

import { api } from "../../api/client";
import type { MarkRead, MarkedRead, Notification, Page, UnreadCount } from "../../api/types";
import { Badge, Button, ErrorNote } from "../../ui";
import { formatWhen, Loading } from "../posts/shared";
import { reviewKeys } from "./keys";

const PAGE = 20;
const UNREAD_POLL_MS = 30_000;
const KIND_WORDS: Record<Notification["kind"], string> = {
  submitted: "Submitted for review",
  changes_requested: "Changes requested",
  approved: "Approved",
  commented: "Comment",
  batch_proposed: "Weekly batch",
};

function subjectLink(item: Notification): string {
  return item.subject_type === "post" ? `/posts/${encodeURIComponent(item.subject_id)}` : "/calendar";
}

export function NotificationsPanel() {
  const client = useQueryClient();
  const toggleId = useId();
  const [unreadOnly, setUnreadOnly] = useState(false);
  const count = useQuery({
    queryKey: reviewKeys.unreadCount,
    queryFn: () => api.get<UnreadCount>("/notifications/unread-count"),
    refetchInterval: UNREAD_POLL_MS,
  });
  const list = useInfiniteQuery({
    queryKey: reviewKeys.notifications(unreadOnly),
    initialPageParam: 0,
    queryFn: ({ pageParam }) => api.get<Page<Notification>>("/notifications", { unread: unreadOnly, limit: PAGE, offset: pageParam }),
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((sum, page) => sum + page.items.length, 0);
      return last.items.length > 0 && loaded < last.total ? loaded : undefined;
    },
  });
  const mark = useMutation({
    mutationFn: (body: MarkRead) => api.post<MarkedRead>("/notifications/read", body),
    onSuccess: () => void client.invalidateQueries({ queryKey: reviewKeys.notificationsAll }),
  });
  const items = list.data?.pages.flatMap((page) => page.items) ?? [];
  const unread = count.data?.unread ?? 0;

  return (
    <section data-testid="notifications-panel" aria-labelledby="notifications-title" className="grid min-w-0 gap-3 rounded-lg border border-slate-200 bg-white p-4 sm:p-5">
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
        <h2 id="notifications-title" className="flex items-center gap-2 text-base font-semibold text-slate-900">
          Notifications
          <Badge tone={unread > 0 ? "info" : "neutral"} data-testid="notifications-unread" data-count={unread}>
            {count.data ? `${unread} unread` : "…"}
          </Badge>
        </h2>
        <Button size="sm" variant="secondary" data-testid="notifications-mark-all" disabled={unread === 0} loading={mark.isPending && mark.variables?.all === true} onClick={() => mark.mutate({ all: true })}>
          Mark all as read
        </Button>
      </div>
      <label htmlFor={toggleId} className="flex items-center gap-2 text-sm text-slate-700">
        <input id={toggleId} type="checkbox" data-testid="notifications-unread-only" checked={unreadOnly} onChange={(event) => setUnreadOnly(event.target.checked)} />
        Unread only
      </label>
      {count.error ? <ErrorNote error={count.error} onRetry={() => void count.refetch()} /> : null}
      {mark.error ? <ErrorNote error={mark.error} testId="notifications-mark-error" /> : null}

      {list.isPending ? (
        <Loading label="Loading notifications…" />
      ) : list.error && items.length === 0 ? (
        <ErrorNote error={list.error} onRetry={() => void list.refetch()} testId="notifications-error" />
      ) : items.length === 0 ? (
        <p className="text-sm text-slate-600" data-testid="notifications-empty">
          {unreadOnly ? "No unread notifications." : "No notifications yet. Submissions, comments, change requests and approvals that concern you appear here."}
        </p>
      ) : (
        <>
          <ul className="grid min-w-0 gap-2" data-testid="notification-list">
            {items.map((item) => (
              <li
                key={item.id}
                data-testid="notification-row"
                data-notification-id={item.id}
                data-read={item.read}
                data-kind={item.kind}
                className={`min-w-0 rounded-md border p-3 text-sm ${item.read ? "border-slate-200 bg-white" : "border-indigo-200 bg-indigo-50/50"}`}
              >
                <div className="flex min-w-0 flex-wrap items-center gap-2">
                  <Badge tone={item.kind === "changes_requested" ? "warning" : item.kind === "approved" ? "success" : "info"}>{KIND_WORDS[item.kind] ?? item.kind}</Badge>
                  {!item.read ? <span className="text-xs font-medium text-indigo-700">New</span> : null}
                  <span className="text-xs text-slate-500">{formatWhen(item.created_at)}</span>
                </div>
                <Link
                  to={subjectLink(item)}
                  data-testid="notification-open"
                  className="mt-1 block min-w-0 break-words font-medium text-slate-900 hover:text-indigo-700 hover:underline"
                  onClick={() => {
                    if (!item.read) mark.mutate({ ids: [item.id], all: false });
                  }}
                >
                  {item.title}
                </Link>
                {item.body ? <p className="mt-1 line-clamp-3 whitespace-pre-wrap break-words text-slate-700">{item.body}</p> : null}
                {!item.read ? (
                  <Button size="sm" variant="ghost" className="mt-1" data-testid="notification-mark-read" disabled={mark.isPending} onClick={() => mark.mutate({ ids: [item.id], all: false })}>
                    Mark as read
                  </Button>
                ) : null}
              </li>
            ))}
          </ul>
          {list.error ? <ErrorNote error={list.error} onRetry={() => void list.refetch()} /> : null}
          {list.hasNextPage ? (
            <div className="flex justify-center">
              <Button variant="secondary" size="sm" data-testid="notifications-load-more" loading={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
                Load more
              </Button>
            </div>
          ) : null}
        </>
      )}
    </section>
  );
}
