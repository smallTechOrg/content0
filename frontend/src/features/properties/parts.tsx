// Small pieces shared by the properties screen: names, a live job panel, and an inline confirm.
import { useState } from "react";

import { useJob } from "../../api/jobs";
import type { JobView, PropertyKind, PropertyStatus } from "../../api/types";
import type { BadgeTone } from "../../ui";
import { Badge, Button, StepProgress } from "../../ui";

export const KIND_NAMES: Record<PropertyKind, string> = {
  website: "Website",
  blog: "Blog",
  linkedin: "LinkedIn account",
  x: "X account",
  instagram: "Instagram account",
};
export const ALL_KINDS: PropertyKind[] = ["website", "blog", "linkedin", "x", "instagram"];

export function isSocial(kind: PropertyKind): boolean {
  return kind === "linkedin" || kind === "x" || kind === "instagram";
}

const STATUS: Record<PropertyStatus, { label: string; tone: BadgeTone }> = {
  pending: { label: "Not read yet", tone: "neutral" },
  reading: { label: "Reading", tone: "info" },
  ready: { label: "Ready", tone: "success" },
  failed: { label: "Last read failed", tone: "danger" },
};

export function PropertyStatusBadge({ status }: { status: PropertyStatus }) {
  const { label, tone } = STATUS[status] ?? { label: status, tone: "neutral" as BadgeTone };
  return (
    <Badge tone={tone} data-testid="property-status" data-status={status}>
      {label}
    </Badge>
  );
}

export function formatDay(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleDateString(undefined, { dateStyle: "medium" });
}

/** Only http(s) addresses become links; anything else is shown as text. */
export function safeHref(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : null;
  } catch {
    return null;
  }
}

type JobPanelProps = {
  jobId: string;
  testId: string;
  onDone: (job: JobView) => void;
  onClose?: () => void;
};

/** Live step progress of one job; on failure the job's message and hint, never a code. */
export function JobPanel({ jobId, testId, onDone, onClose }: JobPanelProps) {
  const { job, running } = useJob(jobId, onDone);
  const failed = job?.status === "failed" || job?.status === "cancelled";
  return (
    <div className="grid min-w-0 gap-2" data-testid={testId} data-status={job?.status ?? "queued"} role="status">
      <StepProgress steps={job?.steps ?? []} testId={`${testId}-steps`} />
      {failed ? (
        <div className="rounded-md border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900" data-testid={`${testId}-error`} role="alert">
          <p className="font-medium">{job?.error?.message ?? (job?.status === "cancelled" ? "The job was cancelled." : "The job failed.")}</p>
          {job?.error?.hint ? <p className="mt-1 text-rose-800">{job.error.hint}</p> : null}
        </div>
      ) : null}
      {!running && onClose ? (
        <div>
          <Button size="sm" variant="ghost" onClick={onClose} data-testid={`${testId}-close`}>
            Close
          </Button>
        </div>
      ) : null}
    </div>
  );
}

type InlineConfirmProps = {
  label: string;
  question: string;
  confirmLabel: string;
  testId: string;
  busy?: boolean;
  onConfirm: () => void;
};

/** A delete that asks in place ("Delete this note?" Yes / Cancel): no browser dialog. */
export function InlineConfirm({ label, question, confirmLabel, testId, busy = false, onConfirm }: InlineConfirmProps) {
  const [asking, setAsking] = useState(false);
  if (!asking) {
    return (
      <Button size="sm" variant="ghost" onClick={() => setAsking(true)} data-testid={testId}>
        {label}
      </Button>
    );
  }
  return (
    <span className="inline-flex min-w-0 flex-wrap items-center gap-2 text-sm text-slate-700" role="group" aria-label={question}>
      <span>{question}</span>
      <Button size="sm" variant="danger" loading={busy} onClick={onConfirm} data-testid={`${testId}-confirm`}>
        {confirmLabel}
      </Button>
      <Button size="sm" variant="secondary" onClick={() => setAsking(false)} data-testid={`${testId}-cancel`}>
        Cancel
      </Button>
    </span>
  );
}
