// Coverage: posts and history items per pillar × channel × format over the last 30 or 90 days, against the
// target from the cadence and the pillars' shares (counted by code). Cells under target are highlighted; the
// largest gaps are listed, and "Suggest ideas for gaps" asks the agent for backlog ideas that fill them.
import { useMutation, useQueries, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import type { Channel, CoverageCell, CoverageGap, CoverageMatrix, Format, JobView } from "../../api/types";
import { useSession } from "../../app/session";
import { Badge, Button, ErrorNote, Select, useToast } from "../../ui";
import { ALL_CHANNELS, ALL_FORMATS, channelName, formatName, Loading, Section } from "../posts/shared";
import { propertyApi, propertyKeys, useCoverage } from "./api";
import { JobPanel } from "./parts";

type Period = 30 | 90;
const NO_PILLAR = "\u0000none";

function number(value: number): string {
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

function cellKey(pillar: string | null, channel: Channel, format: Format): string {
  return `${(pillar ?? NO_PILLAR).toLowerCase()}|${channel}|${format}`;
}

function Matrix({ matrix, period }: { matrix: CoverageMatrix; period: Period }) {
  const cells = new Map<string, CoverageCell>();
  for (const cell of matrix.cells) cells.set(cellKey(cell.pillar, cell.channel, cell.format), cell);
  const gaps = new Set(matrix.gaps.filter((gap) => gap.window === period).map((gap) => cellKey(gap.pillar, gap.channel, gap.format)));
  const rows: (string | null)[] = [...matrix.pillars];
  if (matrix.cells.some((cell) => cell.pillar === null)) rows.push(null);
  const columns = ALL_CHANNELS.flatMap((channel) => ALL_FORMATS.map((format) => ({ channel, format })));

  if (rows.length === 0) {
    return <p className="text-sm text-slate-600">No pillars and no posts yet: there is nothing to count.</p>;
  }
  return (
    <div className="max-w-full overflow-x-auto rounded-md border border-slate-200" data-testid="coverage-matrix" data-period={period} tabIndex={0} aria-label="Coverage matrix">
      <table className="min-w-max border-collapse text-xs">
        <thead>
          <tr className="bg-slate-50">
            <th scope="col" rowSpan={2} className="sticky left-0 z-10 border-b border-r border-slate-200 bg-slate-50 px-2 py-1 text-left font-semibold text-slate-800">
              Pillar
            </th>
            {ALL_CHANNELS.map((channel) => (
              <th key={channel} scope="colgroup" colSpan={ALL_FORMATS.length} className="border-b border-r border-slate-200 px-2 py-1 text-center font-semibold text-slate-800">
                {channelName(channel)}
              </th>
            ))}
          </tr>
          <tr className="bg-slate-50">
            {columns.map(({ channel, format }) => (
              <th key={`${channel}-${format}`} scope="col" className="border-b border-r border-slate-200 px-2 py-1 text-center font-medium text-slate-600">
                {formatName(format)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((pillar) => (
            <tr key={pillar ?? NO_PILLAR}>
              <th scope="row" className="sticky left-0 z-10 max-w-40 border-b border-r border-slate-200 bg-white px-2 py-1 text-left font-medium text-slate-800">
                <span className="block truncate" title={pillar ?? "No pillar"}>
                  {pillar ?? "No pillar"}
                </span>
              </th>
              {columns.map(({ channel, format }) => {
                const key = cellKey(pillar, channel, format);
                const cell = cells.get(key);
                const count = cell ? (period === 30 ? cell.count_30 : cell.count_90) : 0;
                const target = cell ? (period === 30 ? cell.target_30 : cell.target_90) : 0;
                const gap = gaps.has(key);
                return (
                  <td
                    key={key}
                    data-testid="coverage-cell"
                    data-pillar={pillar ?? ""}
                    data-channel={channel}
                    data-format={format}
                    data-count={count}
                    data-target={target}
                    data-gap={gap}
                    className={`border-b border-r border-slate-200 px-2 py-1 text-center tabular-nums ${gap ? "bg-amber-100 font-semibold text-amber-900" : target > 0 ? "text-slate-900" : "text-slate-400"}`}
                    title={`${count} of ${number(target)}${gap ? ": below target" : ""}`}
                  >
                    {count}
                    <span className="text-slate-500"> / {number(target)}</span>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function GapList({ gaps, hasPillars }: { gaps: CoverageGap[]; hasPillars: boolean }) {
  if (gaps.length === 0) {
    // gaps are counted per pillar (or per derived theme when the profile has none): with neither there are none
    return hasPillars ? (
      <p className="text-sm text-emerald-800" data-testid="coverage-no-gaps">
        No gaps: every pillar meets its target.
      </p>
    ) : (
      <p className="text-sm text-slate-600" data-testid="coverage-no-gaps">
        No gaps to list: gaps are counted per content pillar, or per calendar theme and past post topic when the brand has no pillars, and this brand has none of these. Add pillars to its profile or a theme to the calendar.
      </p>
    );
  }
  return (
    <ul className="grid min-w-0 gap-1 text-sm" data-testid="coverage-gaps">
      {gaps.slice(0, 8).map((gap) => (
        <li key={`${gap.window}-${gap.pillar}-${gap.channel}-${gap.format}`} data-testid="coverage-gap" className="min-w-0 break-words text-slate-800">
          <span className="font-medium">{gap.pillar}</span> · {channelName(gap.channel)} · {formatName(gap.format)}: {gap.count} of {number(gap.target)} in{" "}
          {gap.window} days <Badge tone="warning">{number(gap.missing)} missing</Badge>
        </li>
      ))}
      {gaps.length > 8 ? <li className="text-xs text-slate-500">and {gaps.length - 8} more</li> : null}
    </ul>
  );
}

function SuggestedIdeas({ ideaIds }: { ideaIds: string[] }) {
  const ideas = useQueries({
    queries: ideaIds.map((id) => ({ queryKey: propertyKeys.idea(id), queryFn: () => propertyApi.idea(id) })),
  });
  return (
    <div className="grid min-w-0 gap-2 rounded-md border border-slate-200 bg-slate-50 p-3" data-testid="gap-ideas">
      <p className="text-sm font-medium text-slate-900">
        {ideaIds.length === 1 ? "1 idea added to the backlog." : `${ideaIds.length} ideas added to the backlog.`} They wait for the content head there.
      </p>
      <ul className="grid min-w-0 gap-2">
        {ideas.map((query, index) => (
          <li key={ideaIds[index]} data-testid="gap-idea" className="min-w-0 break-words text-sm">
            {query.data ? (
              <>
                <p className="font-medium text-slate-900">{query.data.text}</p>
                {query.data.reason ? <p className="text-xs text-slate-600">{query.data.reason}</p> : null}
              </>
            ) : query.isError ? (
              <span className="text-slate-600">This idea could not be loaded.</span>
            ) : (
              <span className="text-slate-500">Loading…</span>
            )}
          </li>
        ))}
      </ul>
      <div>
        <Link to="/calendar" className="text-sm font-medium text-indigo-700 hover:underline" data-testid="gap-backlog-link">
          Open the backlog in the calendar
        </Link>
      </div>
    </div>
  );
}

export function CoveragePanel({ brandId }: { brandId: string }) {
  const { can } = useSession();
  const client = useQueryClient();
  const toast = useToast();
  const query = useCoverage(brandId);
  const [period, setPeriod] = useState<Period>(30);
  const [max, setMax] = useState(5);
  const [jobId, setJobId] = useState<string | null>(null);
  const [ideaIds, setIdeaIds] = useState<string[] | null>(null);

  const suggest = useMutation({
    mutationFn: () => propertyApi.gaps({ brand_id: brandId, max_ideas: max }),
    onSuccess: (started) => {
      setIdeaIds(null);
      setJobId(started.job_id);
    },
  });
  const onDone = (job: JobView) => {
    if (job.status === "succeeded") {
      const ids = (job.result as { idea_ids?: string[] } | undefined)?.idea_ids ?? [];
      setIdeaIds(ids);
      setJobId(null);
      void client.invalidateQueries({ queryKey: ["ideas"] });
      toast.show(ids.length === 1 ? "1 idea added to the backlog" : `${ids.length} ideas added to the backlog`, "success");
    } else {
      toast.show(job.error?.message ?? "Suggesting ideas failed", "error");
    }
  };
  const matrix = query.data;
  const hasGaps = (matrix?.gaps.length ?? 0) > 0;

  return (
    <Section
      title="Coverage"
      testId="coverage-panel"
      note={matrix ? `Posts and imported history up to ${matrix.as_of}, against the target from the cadence and pillar shares.` : undefined}
      actions={
        <div role="radiogroup" aria-label="Period" className="inline-flex overflow-hidden rounded-md border border-slate-300 text-sm">
          {([30, 90] as const).map((days) => (
            <button
              key={days}
              type="button"
              role="radio"
              aria-checked={period === days}
              data-testid={`coverage-window-${days}`}
              onClick={() => setPeriod(days)}
              className={`px-3 py-1.5 ${period === days ? "bg-indigo-600 text-white" : "bg-white text-slate-700 hover:bg-slate-50"}`}
            >
              {days} days
            </button>
          ))}
        </div>
      }
    >
      <div className="grid min-w-0 gap-3">
        {query.isPending ? <Loading label="Counting the coverage…" /> : null}
        {query.isError ? <ErrorNote error={query.error} onRetry={() => void query.refetch()} /> : null}
        {matrix ? (
          <>
            <Matrix matrix={matrix} period={period} />
            <p className="text-xs text-slate-500">Each cell: posts / target. Highlighted cells are below target.</p>
            <GapList gaps={matrix.gaps} hasPillars={matrix.pillars.length > 0} />
          </>
        ) : null}
        {matrix && can("editor") ? (
          <div className="flex min-w-0 flex-wrap items-end gap-2">
            <label className="grid gap-1 text-sm">
              <span className="font-medium text-slate-800">Ideas</span>
              <Select data-testid="gap-max" value={String(max)} onChange={(event) => setMax(Number(event.target.value))} className="w-20">
                {[1, 2, 3, 4, 5].map((value) => (
                  <option key={value} value={value}>
                    {value}
                  </option>
                ))}
              </Select>
            </label>
            <Button loading={suggest.isPending || Boolean(jobId)} disabled={!hasGaps} onClick={() => suggest.mutate()} data-testid="gap-suggest" title={hasGaps ? undefined : "There is no gap to fill"}>
              Suggest ideas for gaps
            </Button>
          </div>
        ) : null}
        {suggest.isError ? <ErrorNote error={suggest.error} testId="gap-error" /> : null}
        {jobId ? <JobPanel jobId={jobId} testId="gap-progress" onDone={onDone} onClose={() => setJobId(null)} /> : null}
        {ideaIds ? <SuggestedIdeas ideaIds={ideaIds} /> : null}
      </div>
    </Section>
  );
}
