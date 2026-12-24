// Runs the extraction over the brand's sources and shows its live progress (POST /api/brands/{id}/extract,
// then GET /api/jobs/{id} once a second). The result is a proposal: nothing is saved here.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useEffect, useRef } from "react";

import { describeError } from "../../api/client";
import { cancelJob, useJob } from "../../api/jobs";
import type { JobView, Proposal } from "../../api/types";
import { keys } from "../../app/query";
import { useSession } from "../../app/session";
import { Button, ErrorNote, Spinner, StepProgress } from "../../ui";
import { brandApi } from "./api";

type Props = {
  brandId: string;
  /** The job being followed; the owner keeps it so that leaving and returning shows the same run. */
  jobId: string | null;
  onJobId: (jobId: string | null) => void;
  /** Called once per finished run with its proposal. */
  onProposal: (proposal: Proposal) => void;
  startLabel: string;
  /** Why extraction cannot start (no usable source); the button is disabled and the reason shown. */
  blocked?: string;
  sourceTitle: (id: string | undefined) => string;
  /** Shown under the result of a finished run. */
  children?: (proposal: Proposal) => ReactNode;
  /** Extra actions next to the start button ("Set up by hand"). */
  actions?: ReactNode;
};

function proposalIdOf(job: JobView | undefined): string | null {
  const value = job?.status === "succeeded" ? job.result?.["proposal_id"] : undefined;
  return typeof value === "string" ? value : null;
}

export function ExtractPanel({ brandId, jobId, onJobId, onProposal, startLabel, blocked, sourceTitle, children, actions }: Props) {
  const { session, can } = useSession();
  const client = useQueryClient();
  const start = useMutation({
    mutationFn: () => brandApi.extract(brandId),
    onSuccess: (started) => onJobId(started.job_id),
  });
  const { job, running, error: jobError, refetch } = useJob(jobId, () => {
    void client.invalidateQueries({ queryKey: keys.brands });
  });
  const cancel = useMutation({ mutationFn: () => cancelJob(jobId as string), onSuccess: () => void refetch() });

  const proposalId = proposalIdOf(job);
  const proposal = useQuery({
    queryKey: keys.proposal(brandId, proposalId ?? ""),
    queryFn: () => brandApi.proposal(brandId, proposalId as string),
    enabled: Boolean(proposalId),
    staleTime: Infinity,
  });
  const delivered = useRef<string | null>(null);
  const deliver = useRef(onProposal);
  useEffect(() => {
    deliver.current = onProposal;
  }, [onProposal]);
  useEffect(() => {
    if (proposal.data && delivered.current !== proposal.data.id) {
      delivered.current = proposal.data.id;
      deliver.current(proposal.data);
    }
  }, [proposal.data]);

  const restart = () => {
    start.reset();
    start.mutate();
  };
  const canRun = can("editor");
  const llmMissing = session ? !session.llm_configured : false;
  const idle = !jobId;
  const failed = job?.status === "failed";
  const cancelled = job?.status === "cancelled";
  const lost = Boolean(jobId) && !job && Boolean(jobError);

  return (
    <div data-testid="extract-panel" className="min-w-0 space-y-3">
      {(idle && !start.isError) || (actions && !proposal.data) ? (
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          {idle && !start.isError ? (
            <Button data-testid="extract-start" loading={start.isPending} disabled={!canRun || Boolean(blocked)} onClick={() => start.mutate()}>
              {startLabel}
            </Button>
          ) : null}
          {actions}
        </div>
      ) : null}
      {idle && !canRun ? <p className="text-sm text-slate-600">Only editors and admins can run the extraction.</p> : null}
      {idle && canRun && blocked ? (
        <p data-testid="extract-blocked" className="text-sm text-slate-600">
          {blocked}
        </p>
      ) : null}
      {idle && canRun && !blocked && llmMissing && !start.isError ? <p className="text-sm text-amber-800">The AI model is not set up, so your sources cannot be read yet. You can still start with defaults and edit the brand settings.</p> : null}

      {idle && start.isError ? (
        <div data-testid="extract-error">
          <ErrorNote error={start.error} onRetry={restart} retryTestId="extract-retry" />
        </div>
      ) : null}

      {jobId && !job && !jobError ? (
        <p className="flex items-center gap-2 text-sm text-slate-600">
          <Spinner /> Starting the extraction…
        </p>
      ) : null}
      {lost ? (
        <div data-testid="extract-error">
          <ErrorNote
            error={jobError}
            onRetry={() => {
              onJobId(null);
              restart();
            }}
            retryTestId="extract-retry"
          />
        </div>
      ) : null}

      {job ? <StepProgress steps={job.steps} /> : null}
      {job && running ? (
        <div className="flex flex-wrap items-center gap-3">
          <p className="text-sm text-slate-600">Reading your sources. This can take a few minutes; you can leave this page and come back.</p>
          {canRun ? (
            <Button variant="ghost" size="sm" loading={cancel.isPending} onClick={() => cancel.mutate()}>
              Cancel
            </Button>
          ) : null}
        </div>
      ) : null}
      {cancel.isError ? <p className="text-sm text-rose-800">{describeError(cancel.error).message}</p> : null}

      {failed || cancelled ? (
        <div role="alert" data-testid="extract-error" className="rounded-md border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900">
          <p className="font-medium">{cancelled ? "The extraction was cancelled." : (job?.error?.message ?? "The extraction did not finish.")}</p>
          {failed && job?.error?.hint ? <p className="mt-1 text-rose-800">{job.error.hint}</p> : null}
          <Button
            variant="secondary"
            size="sm"
            className="mt-2"
            data-testid="extract-retry"
            loading={start.isPending}
            onClick={() => {
              onJobId(null);
              restart();
            }}
          >
            Try again
          </Button>
        </div>
      ) : null}

      {proposalId && proposal.isPending ? (
        <p className="flex items-center gap-2 text-sm text-slate-600">
          <Spinner /> Loading the proposal…
        </p>
      ) : null}
      {proposalId && proposal.isError ? <ErrorNote error={proposal.error} onRetry={() => void proposal.refetch()} /> : null}
      {job?.status === "succeeded" && !proposalId ? <p className="text-sm text-rose-800">The extraction finished without a proposal. Run it again.</p> : null}
      {proposal.data ? (
        <div data-testid="extract-done" className="min-w-0 space-y-3">
          <p className="text-sm font-medium text-emerald-800">The extraction is done. Nothing is saved until you review and save it.</p>
          {proposal.data.skipped_sources.length > 0 ? (
            <div className="min-w-0 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
              <p className="font-medium">Sources that were skipped</p>
              <ul data-testid="skipped-sources" className="mt-1 list-disc space-y-0.5 pl-5">
                {proposal.data.skipped_sources.map((skipped) => (
                  <li key={skipped.source_id} data-testid="skipped-source" className="break-words">
                    {sourceTitle(skipped.source_id)}: {skipped.reason}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          {children?.(proposal.data)}
          <div>
            <Button variant="ghost" size="sm" data-testid="extract-again" onClick={() => onJobId(null)}>
              Run the extraction again
            </Button>
          </div>
        </div>
      ) : null}
    </div>
  );
}
