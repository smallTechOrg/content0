// Due today (phase 4): what to post today across brands, each with a link straight to its pack.
import { Link } from "react-router";

import type { DueItem } from "../../api/types";
import { Badge } from "../../ui";
import { channelName } from "../posts/shared";
import { publicationLabel, publicationTone, useDueToday } from "./api";

function timeOf(item: DueItem, now: number): string {
  if (!item.scheduled_at) return "Today";
  const at = new Date(item.scheduled_at);
  if (Number.isNaN(at.getTime())) return item.scheduled_at;
  if (at.getTime() < now && item.status !== "published") return "Overdue";
  return at.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}

/** `hideWhenEmpty`: render nothing when there is nothing to post (the library); else say so (the calendar). */
export function DueToday({ hideWhenEmpty = false }: { hideWhenEmpty?: boolean }) {
  const query = useDueToday();
  const due = query.data;
  if (!due) return null; // loading or unreadable: this is a helper strip, never a blocker
  const items = due.items;
  if (hideWhenEmpty && items.length === 0) return null;
  const now = Date.now();
  const brands = new Set(items.map((item) => item.brand_id));

  return (
    <section data-testid="due-today" className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
      <h2 className="text-base font-semibold text-slate-900">To post today</h2>
      {items.length === 0 ? (
        <p className="mt-1 text-sm text-slate-600">Nothing to post today.</p>
      ) : (
        <ul className="mt-2 divide-y divide-slate-100">
          {items.map((item) => {
            const when = timeOf(item, now);
            return (
              <li key={item.publication_id} data-testid="due-item" data-status={item.status} className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 py-2">
                <div className="min-w-0 flex-1">
                  <p className="break-words text-sm font-medium text-slate-900">{item.title}</p>
                  <p className="text-xs text-slate-600">
                    {channelName(item.channel)}
                    {brands.size > 1 ? ` · ${item.brand_name}` : ""} ·{" "}
                    <span className={when === "Overdue" ? "font-semibold text-rose-700" : ""}>{when}</span>
                  </p>
                </div>
                <Badge tone={publicationTone(item.status)}>{publicationLabel(item.status)}</Badge>
                <Link to={`/posts/${item.post_id}#pack`} data-testid="due-open-pack" className="shrink-0 text-sm font-medium text-indigo-700 hover:underline">
                  Open pack
                </Link>
              </li>
            );
          })}
        </ul>
      )}
      {due.unscheduled > 0 ? (
        <p className="mt-2 text-sm">
          <Link to="/library?status=approved" data-testid="due-unscheduled" className="font-medium text-indigo-700 hover:underline">
            {due.unscheduled === 1 ? "1 approved post has no time yet" : `${due.unscheduled} approved posts have no time yet`}
          </Link>
        </p>
      ) : null}
    </section>
  );
}
