// Performance (/performance; phase 4): how published posts did, per channel and over time, the best posts and
// what works. Numbers are typed in on the post page or pasted here as CSV; a metrics source is optional.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { api } from "../../api/client";
import type { ChannelTotals, CsvImportResult, PerformanceSummary } from "../../api/types";
import { keys } from "../../app/query";
import { useBrands, useSession } from "../../app/session";
import { Button, ErrorNote, Select, TextArea, useToast } from "../../ui";
import { channelName, Loading } from "../posts/shared";

const PERIODS = [30, 90, 365] as const;
const ALL = "all";
const CSV_HEADER = "url,impressions,reactions,comments,shares,clicks,saves";

function number(value: number): string {
  return value.toLocaleString();
}

function percent(rate: number | null): string {
  if (rate === null || rate === undefined) return "–";
  return `${(rate * 100).toFixed(1)}%`;
}

function weekLabel(iso: string): string {
  const date = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

function ChannelCard({ totals }: { totals: ChannelTotals }) {
  const rows: [string, string][] = [
    ["Posts", number(totals.posts)],
    ["Views", number(totals.impressions)],
    ["Engagements", number(totals.engagements)],
    ["Engagement rate", percent(totals.engagement_rate)],
    ["Link clicks", number(totals.clicks)],
  ];
  return (
    <article data-testid={`perf-channel-${totals.channel}`} className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
      <h3 className="text-sm font-semibold text-slate-900">{channelName(totals.channel)}</h3>
      <dl className="mt-2 grid grid-cols-2 gap-x-3 gap-y-1 text-sm">
        {rows.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-slate-600">{label}</dt>
            <dd className="text-right font-medium tabular-nums text-slate-900">{value}</dd>
          </div>
        ))}
      </dl>
    </article>
  );
}

function Weeks({ summary }: { summary: PerformanceSummary }) {
  const max = Math.max(1, ...summary.weeks.map((week) => week.impressions));
  return (
    <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
      <h2 className="text-base font-semibold text-slate-900">Over time</h2>
      <p className="text-xs text-slate-500">Views per week</p>
      {summary.weeks.length === 0 ? (
        <p className="mt-2 text-sm text-slate-600">No weeks with numbers in this period.</p>
      ) : (
        <ul data-testid="perf-weeks" className="mt-3 grid gap-1.5">
          {summary.weeks.map((week) => (
            <li key={week.week_start} className="grid min-w-0 grid-cols-[4rem_minmax(0,1fr)_auto] items-center gap-2 text-xs">
              <span className="text-slate-600">{weekLabel(week.week_start)}</span>
              <span className="h-3 min-w-0 rounded bg-slate-100">
                <span className="block h-3 rounded bg-indigo-500" style={{ width: `${Math.round((week.impressions / max) * 100)}%` }} />
              </span>
              <span className="tabular-nums text-slate-700" title={`${week.posts} posts, ${week.engagements} engagements`}>
                {number(week.impressions)}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function CsvImport() {
  const client = useQueryClient();
  const [text, setText] = useState("");
  const importCsv = useMutation({
    mutationFn: () => api.post<CsvImportResult>("/performance/import", { text }),
    onSuccess: (result) => {
      if (result.imported > 0) setText("");
      void client.invalidateQueries({ queryKey: keys.performanceAll });
      void client.invalidateQueries({ queryKey: ["post"] });
    },
  });
  const result = importCsv.data;
  return (
    <details data-testid="perf-csv-details" className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
      <summary className="cursor-pointer text-sm font-semibold text-slate-900">Add numbers from a CSV</summary>
      <div className="mt-3 grid min-w-0 gap-2">
        <p className="text-sm text-slate-600">Paste rows with this first line. The url is the live link of the post; post_id and channel columns also work instead of url. Leave a number empty when you don't know it.</p>
        <code className="block overflow-x-auto whitespace-pre rounded bg-slate-50 p-2 text-xs text-slate-800">{CSV_HEADER}</code>
        <TextArea data-testid="perf-csv" rows={6} value={text} onChange={(event) => setText(event.target.value)} placeholder={`${CSV_HEADER}\nhttps://www.linkedin.com/feed/update/…,1200,34,5,2,18,`} aria-label="CSV rows" />
        <div>
          <Button variant="secondary" data-testid="perf-csv-import" disabled={!text.trim()} loading={importCsv.isPending} onClick={() => importCsv.mutate()}>
            Import numbers
          </Button>
        </div>
        {importCsv.error ? <ErrorNote error={importCsv.error} testId="perf-csv-error" /> : null}
        {result ? (
          <div data-testid="perf-csv-result" className="text-sm text-slate-800">
            <p>{`Imported ${result.imported} ${result.imported === 1 ? "row" : "rows"}.`}</p>
            {result.errors.length > 0 ? (
              <ul className="mt-1 list-disc pl-5 text-rose-700">
                {result.errors.map((error, index) => (
                  <li key={index}>{`Line ${error.line}: ${error.message}`}</li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}
      </div>
    </details>
  );
}

function SourceLine({ summary }: { summary: PerformanceSummary }) {
  const client = useQueryClient();
  const toast = useToast();
  const { can } = useSession();
  const connected = summary.source.state === "connected";
  const refresh = useMutation({
    mutationFn: () => api.post<CsvImportResult>("/performance/refresh"),
    onSuccess: (result) => {
      toast.show(`Updated ${result.imported} ${result.imported === 1 ? "post" : "posts"}`, "success");
      void client.invalidateQueries({ queryKey: keys.performanceAll });
      void client.invalidateQueries({ queryKey: ["post"] });
    },
  });
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-2">
      <p data-testid="perf-source" data-state={summary.source.state} className="text-sm text-slate-600">
        {connected ? `Numbers also come from the connected metrics source.${summary.source.reason ? ` ${summary.source.reason}` : ""}` : "Numbers are typed in or pasted. No metrics source is connected."}
      </p>
      {connected && can("editor") ? (
        <Button size="sm" variant="secondary" data-testid="perf-refresh" loading={refresh.isPending} onClick={() => refresh.mutate()}>
          Refresh numbers
        </Button>
      ) : null}
      {refresh.error ? <ErrorNote error={refresh.error} testId="perf-refresh-error" /> : null}
    </div>
  );
}

export default function PerformancePage() {
  const { brands, current } = useBrands();
  const { can } = useSession();
  const [days, setDays] = useState<number>(90);
  const [chosen, setChosen] = useState<string | null>(null); // null: follow the current brand
  const brandId = chosen ?? current?.id ?? ALL;
  const query = useQuery({
    queryKey: keys.performance(brandId, days),
    queryFn: () => api.get<PerformanceSummary>("/performance", { brand_id: brandId === ALL ? undefined : brandId, days }),
  });
  const summary = query.data;
  const empty = summary ? summary.with_numbers === 0 : false;

  return (
    <div data-testid="performance-page" className="mx-auto grid w-full min-w-0 max-w-5xl gap-5">
      <div className="flex min-w-0 flex-wrap items-center gap-x-4 gap-y-2">
        <h1 className="text-xl font-semibold text-slate-900">Performance</h1>
        <div className="flex min-w-0 flex-wrap gap-2">
          {brands.length > 0 ? (
            <Select aria-label="Brand" data-testid="perf-brand" className="!w-auto max-w-full" value={brandId} onChange={(event) => setChosen(event.target.value)}>
              <option value={ALL}>All brands</option>
              {brands.map((brand) => (
                <option key={brand.id} value={brand.id}>
                  {brand.name}
                </option>
              ))}
            </Select>
          ) : null}
          <Select aria-label="Period" data-testid="perf-days" className="!w-auto" value={String(days)} onChange={(event) => setDays(Number(event.target.value))}>
            {PERIODS.map((value) => (
              <option key={value} value={value}>
                {value === 365 ? "Last year" : `Last ${value} days`}
              </option>
            ))}
          </Select>
        </div>
      </div>

      {query.isPending ? (
        <Loading label="Adding up the numbers…" />
      ) : query.error || !summary ? (
        <ErrorNote error={query.error} onRetry={() => void query.refetch()} testId="perf-error" />
      ) : (
        <>
          <SourceLine summary={summary} />
          {empty ? (
            <div data-testid="perf-empty" className="rounded-lg border border-dashed border-slate-300 bg-white p-6 text-center">
              <h2 className="text-base font-semibold text-slate-900">No numbers yet</h2>
              <p className="mx-auto mt-1 max-w-prose text-sm text-slate-600">
                No numbers yet. Mark a post as published with its live link, then add its numbers on the post page, or paste a CSV below.
              </p>
            </div>
          ) : (
            <>
              <p className="text-sm text-slate-600">
                {summary.with_numbers} of {summary.published} published {summary.published === 1 ? "post has" : "posts have"} numbers in this period.
              </p>
              <div className="grid min-w-0 grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {summary.totals.map((totals) => (
                  <ChannelCard key={totals.channel} totals={totals} />
                ))}
              </div>
              <Weeks summary={summary} />
              <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
                <h2 className="text-base font-semibold text-slate-900">Top posts</h2>
                {summary.top_posts.length === 0 ? (
                  <p className="mt-1 text-sm text-slate-600">No posts with views yet.</p>
                ) : (
                  <ol className="mt-2 divide-y divide-slate-100">
                    {summary.top_posts.map((post) => (
                      <li key={`${post.post_id}-${post.channel}`} data-testid="perf-top-post" className="min-w-0 py-2">
                        <Link to={`/posts/${post.post_id}`} className="break-words text-sm font-medium text-indigo-700 hover:underline">
                          {post.title}
                        </Link>
                        <p className="text-xs text-slate-600">
                          {channelName(post.channel)} · {number(post.impressions)} views · {number(post.engagements)} engagements · {percent(post.engagement_rate)}
                        </p>
                      </li>
                    ))}
                  </ol>
                )}
              </section>
              <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
                <h2 className="text-base font-semibold text-slate-900">What works</h2>
                {summary.insights.length === 0 ? (
                  <p className="mt-1 text-sm text-slate-600">Once a few posts have numbers, this says what works best.</p>
                ) : (
                  <ul className="mt-2 grid gap-2">
                    {summary.insights.map((insight, index) => (
                      <li key={index} data-testid="perf-insight" className="min-w-0 break-words">
                        <p className="text-sm text-slate-900">{insight.text}</p>
                        <p className="text-xs text-slate-500">{insight.evidence}</p>
                      </li>
                    ))}
                  </ul>
                )}
              </section>
            </>
          )}
          {can("editor") ? <CsvImport /> : null}
        </>
      )}
    </div>
  );
}
