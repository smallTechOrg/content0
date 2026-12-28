// The line-up (A235), on top of the Calendar: how much is scheduled and until when, and what still waits for a
// person. Counts link to the posts behind them.
import { Link } from "react-router";

import type { PostStatus } from "../../api/types";
import { ErrorNote } from "../../ui";
import { useLineup } from "../figma/api";
import { channelName } from "../posts/shared";
import { instantLabel } from "./model";

function Count({ n, one, many, brandId, status, testId }: { n: number; one: string; many: string; brandId: string; status: PostStatus; testId: string }) {
  if (n === 0) return null;
  return (
    <Link to={`/library?brand=${encodeURIComponent(brandId)}&status=${status}`} data-testid={testId} data-count={n} className="font-medium text-indigo-700 hover:underline">
      {n} {n === 1 ? one : many}
    </Link>
  );
}

export function LineupStrip({ brandId, timeZone }: { brandId: string; timeZone: string }) {
  const query = useLineup(brandId);
  if (query.error) return <ErrorNote error={query.error} onRetry={() => void query.refetch()} />;
  const lineup = query.data;
  if (!lineup) return <div className="h-14 rounded-lg border border-slate-200 bg-white" aria-hidden="true" />;
  const total = lineup.scheduled + lineup.scheduled_external;
  const waiting = lineup.drafts + lineup.in_review + lineup.approved_unscheduled;
  return (
    <section data-testid="lineup" className="grid min-w-0 gap-1 rounded-lg border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700" aria-label="What is lined up">
      <p className="break-words" data-testid="lineup-scheduled" data-count={total}>
        <span className="text-base font-semibold text-slate-900">{total === 0 ? "Nothing scheduled" : `${total} scheduled`}</span>
        {lineup.next_at ? <span> · next {instantLabel(lineup.next_at, timeZone)}</span> : null}
        {lineup.last_at && total > 1 ? <span> · last {instantLabel(lineup.last_at, timeZone)}</span> : null}
        {lineup.scheduled_external > 0 ? <span className="text-slate-500"> · {lineup.scheduled_external} of them made in Zernio</span> : null}
      </p>
      {waiting > 0 ? (
        <p className="flex min-w-0 flex-wrap gap-x-3 gap-y-1" data-testid="lineup-waiting">
          <Count n={lineup.approved_unscheduled} one="approved without a date" many="approved without a date" brandId={brandId} status="approved" testId="lineup-approved" />
          <Count n={lineup.in_review} one="waits for approval" many="wait for approval" brandId={brandId} status="in_review" testId="lineup-in-review" />
          <Count n={lineup.drafts} one="draft" many="drafts" brandId={brandId} status="draft" testId="lineup-drafts" />
        </p>
      ) : null}
      {lineup.problems.length > 0 ? (
        <ul data-testid="lineup-problems" className="grid min-w-0 gap-1 rounded-md border border-amber-300 bg-amber-50 p-2 text-amber-950">
          {lineup.problems.map((problem) => (
            <li key={`${problem.post_id}-${problem.channel}`} className="min-w-0 break-words">
              <Link to={`/posts/${problem.post_id}`} className="font-semibold text-indigo-700 hover:underline">
                {problem.title}
              </Link>{" "}
              on {channelName(problem.channel)}: {problem.message}
            </li>
          ))}
        </ul>
      ) : null}
      <p className="text-xs text-slate-500">Posts scheduled inside LinkedIn itself do not show here until they are out.</p>
    </section>
  );
}
