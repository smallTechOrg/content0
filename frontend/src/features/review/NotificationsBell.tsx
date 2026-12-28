// The bell in the shell's header: the unread count, and a small list of the latest notifications that opens
// from it. Opening one marks it read; "Mark all as read" clears the count. The full list is on the Review page.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useId, useRef, useState } from "react";
import { Link, useLocation } from "react-router";

import { api } from "../../api/client";
import type { MarkRead, MarkedRead, Notification, Page, UnreadCount } from "../../api/types";
import { ErrorNote } from "../../ui";
import { formatWhen } from "../posts/shared";
import { reviewKeys } from "./keys";

const LATEST = 8;
const UNREAD_POLL_MS = 30_000;

function subjectLink(item: Notification): string {
  return item.subject_type === "post" ? `/posts/${encodeURIComponent(item.subject_id)}` : "/calendar";
}

export function NotificationsBell() {
  const client = useQueryClient();
  const panelId = useId();
  const [open, setOpen] = useState(false);
  const wrapper = useRef<HTMLDivElement>(null);
  const location = useLocation();
  const count = useQuery({
    queryKey: reviewKeys.unreadCount,
    queryFn: () => api.get<UnreadCount>("/notifications/unread-count"),
    refetchInterval: UNREAD_POLL_MS,
  });
  const latest = useQuery({
    queryKey: [...reviewKeys.notificationsAll, "latest"],
    queryFn: () => api.get<Page<Notification>>("/notifications", { limit: LATEST, offset: 0 }),
    enabled: open,
  });
  const mark = useMutation({
    mutationFn: (body: MarkRead) => api.post<MarkedRead>("/notifications/read", body),
    onSuccess: () => void client.invalidateQueries({ queryKey: reviewKeys.notificationsAll }),
  });

  useEffect(() => setOpen(false), [location.pathname]);
  useEffect(() => {
    if (!open) return undefined;
    function onPointer(event: MouseEvent) {
      if (wrapper.current && !wrapper.current.contains(event.target as Node)) setOpen(false);
    }
    function onKey(event: KeyboardEvent) {
      if (event.key === "Escape") setOpen(false);
    }
    document.addEventListener("mousedown", onPointer);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onPointer);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const unread = count.data?.unread ?? 0;
  const items = latest.data?.items ?? [];

  return (
    <div ref={wrapper} className="relative shrink-0">
      <button
        type="button"
        data-testid="bell"
        aria-label={unread > 0 ? `Notifications, ${unread} unread` : "Notifications"}
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((value) => !value)}
        className="relative rounded-md p-1.5 text-slate-600 hover:bg-slate-100 hover:text-slate-900"
      >
        <svg aria-hidden="true" viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="1.8">
          <path d="M6 9a6 6 0 1 1 12 0c0 4 1.5 6 2.5 7H3.5C4.5 15 6 13 6 9Z" strokeLinejoin="round" />
          <path d="M10 19a2 2 0 0 0 4 0" strokeLinecap="round" />
        </svg>
        {unread > 0 ? (
          <span data-testid="bell-count" data-count={unread} className="absolute -right-1 -top-1 min-w-[1.1rem] rounded-full bg-indigo-600 px-1 text-center text-[0.65rem] font-semibold leading-[1.1rem] text-white">
            {unread > 99 ? "99+" : unread}
          </span>
        ) : null}
      </button>
      {open ? (
        <div id={panelId} data-testid="bell-panel" role="dialog" aria-label="Notifications" className="absolute right-0 z-40 mt-2 grid w-[min(22rem,calc(100vw-1.5rem))] gap-2 rounded-lg border border-slate-200 bg-white p-3 shadow-lg">
          <div className="flex items-center justify-between gap-2">
            <p className="text-sm font-semibold text-slate-900">Notifications</p>
            <button
              type="button"
              data-testid="bell-mark-all"
              disabled={unread === 0 || mark.isPending}
              onClick={() => mark.mutate({ all: true })}
              className="text-xs font-medium text-indigo-700 hover:underline disabled:text-slate-400 disabled:no-underline"
            >
              Mark all as read
            </button>
          </div>
          {mark.error ? <ErrorNote error={mark.error} /> : null}
          {latest.isPending ? (
            <p className="text-sm text-slate-600">Loading…</p>
          ) : latest.error ? (
            <ErrorNote error={latest.error} onRetry={() => void latest.refetch()} />
          ) : items.length === 0 ? (
            <p className="text-sm text-slate-600" data-testid="bell-empty">
              No notifications yet.
            </p>
          ) : (
            <ul className="grid max-h-80 min-w-0 gap-1 overflow-y-auto">
              {items.map((item) => (
                <li key={item.id} data-testid="bell-row" data-read={item.read}>
                  <Link
                    to={subjectLink(item)}
                    onClick={() => {
                      if (!item.read) mark.mutate({ ids: [item.id], all: false });
                    }}
                    className={`block min-w-0 rounded-md px-2 py-1.5 text-sm hover:bg-slate-100 ${item.read ? "text-slate-600" : "font-medium text-slate-900"}`}
                  >
                    <span className="flex items-center gap-1.5">
                      {!item.read ? <span aria-label="unread" className="h-1.5 w-1.5 shrink-0 rounded-full bg-indigo-600" /> : null}
                      <span className="min-w-0 truncate">{item.title}</span>
                    </span>
                    <span className="block text-xs font-normal text-slate-500">{formatWhen(item.created_at)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
          <Link to="/review" data-testid="bell-see-all" className="text-xs font-medium text-indigo-700 hover:underline">
            See all on the Review page
          </Link>
        </div>
      ) : null}
    </div>
  );
}
