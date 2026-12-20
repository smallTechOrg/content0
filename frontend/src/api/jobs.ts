// Live progress is polling GET /api/jobs/{id} once a second until the job ends (spec A34).
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import { api } from "./client";
import type { JobView } from "./types";

export const JOB_POLL_MS = 1000;

export function isJobDone(status: JobView["status"] | undefined): boolean {
  return status === "succeeded" || status === "failed" || status === "cancelled";
}

export function jobKey(jobId: string | null | undefined) {
  return ["job", jobId ?? ""] as const;
}

export function fetchJob(jobId: string): Promise<JobView> {
  return api.get<JobView>(`/jobs/${encodeURIComponent(jobId)}`);
}

export function cancelJob(jobId: string): Promise<JobView> {
  return api.post<JobView>(`/jobs/${encodeURIComponent(jobId)}/cancel`);
}

/**
 * Poll a job until it ends. `onDone` runs once per job id when the status becomes
 * succeeded, failed or cancelled (use it to refetch the brand or post the job worked on).
 */
export function useJob(jobId: string | null | undefined, onDone?: (job: JobView) => void) {
  const query = useQuery({
    queryKey: jobKey(jobId),
    queryFn: () => fetchJob(jobId as string),
    enabled: Boolean(jobId),
    refetchInterval: (current) => (isJobDone(current.state.data?.status) ? false : JOB_POLL_MS),
    refetchIntervalInBackground: true,
    staleTime: 0,
  });

  const notified = useRef<string | null>(null);
  const callback = useRef(onDone);
  useEffect(() => {
    callback.current = onDone;
  }, [onDone]);
  const job = query.data;
  useEffect(() => {
    if (job && isJobDone(job.status) && notified.current !== job.id) {
      notified.current = job.id;
      callback.current?.(job);
    }
  }, [job]);

  return { job, running: Boolean(jobId) && !isJobDone(job?.status), error: query.error, refetch: query.refetch };
}
