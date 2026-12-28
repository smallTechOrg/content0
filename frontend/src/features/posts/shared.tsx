// Small pieces shared by the create, post and library screens (slice P1-H).
import type { ReactNode } from "react";
import { useEffect, useRef, useState } from "react";

import { ApiError } from "../../api/client";
import type { Channel, CreateFormat, Format, PostStatus, PreflightSummary } from "../../api/types";
import { useSession } from "../../app/session";
import type { BadgeTone } from "../../ui";
import { Badge, Spinner, useToast } from "../../ui";

const CHANNEL_NAMES: Record<Channel, string> = { linkedin: "LinkedIn", x: "X", instagram: "Instagram" };
export const ALL_CHANNELS: Channel[] = ["linkedin", "x", "instagram"];
const FORMAT_NAMES: Record<CreateFormat, string> = { auto: "Auto", image: "Image", carousel: "Carousel", video: "Video", animation: "Animation" };
const STATUS_NAMES: Record<PostStatus, string> = {
  draft: "Draft",
  in_review: "In review",
  changes_requested: "Changes requested",
  approved: "Approved",
  scheduled: "Scheduled",
  published: "Published",
  archived: "Archived",
};
const STATUS_TONES: Record<PostStatus, BadgeTone> = {
  draft: "neutral",
  in_review: "info",
  changes_requested: "warning",
  approved: "success",
  scheduled: "info",
  published: "success",
  archived: "neutral",
};
// The library's status filter; archived posts are listed only when this filter asks for them (A70).
export const ALL_STATUSES: PostStatus[] = ["draft", "in_review", "changes_requested", "approved", "scheduled", "published", "archived"];
export const ALL_FORMATS: Format[] = ["image", "carousel", "video"];

export function channelName(channel: Channel): string {
  return CHANNEL_NAMES[channel] ?? channel;
}

export function formatName(format: CreateFormat): string {
  return FORMAT_NAMES[format] ?? format;
}

export function statusName(status: PostStatus): string {
  return STATUS_NAMES[status] ?? status;
}

/** The caption limit per channel from the session, for forms that count characters before a save. */
export function useCaptionLimits(): Partial<Record<Channel, number>> {
  const { session } = useSession();
  const limits: Partial<Record<Channel, number>> = {};
  for (const info of session?.channels ?? []) limits[info.key] = info.caption_limit;
  return limits;
}

export function StatusBadge({ status, testId }: { status: PostStatus; testId?: string }) {
  return (
    <Badge tone={STATUS_TONES[status] ?? "neutral"} data-testid={testId} data-status={status}>
      {statusName(status)}
    </Badge>
  );
}

export function checkSummaryText(summary: PreflightSummary): string {
  if (summary.failed > 0) return summary.failed === 1 ? "1 check failed" : `${summary.failed} checks failed`;
  return "All checks passed";
}

/** "All checks passed" or "N checks failed"; a failure is always red and never hidden. */
export function CheckChip({ summary, testId }: { summary: PreflightSummary | null; testId?: string }) {
  if (!summary) {
    return (
      <Badge tone="neutral" data-testid={testId}>
        Not checked yet
      </Badge>
    );
  }
  return (
    <Badge tone={summary.failed > 0 ? "danger" : "success"} data-testid={testId} data-passed={summary.failed === 0}>
      {checkSummaryText(summary)}
      {summary.failed === 0 && summary.warned > 0 ? ` · ${summary.warned} ${summary.warned === 1 ? "warning" : "warnings"}` : ""}
    </Badge>
  );
}

export function formatWhen(iso: string | undefined | null): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <p className="flex items-center gap-2 text-sm text-slate-600" data-testid="loading">
      <Spinner /> {label}
    </p>
  );
}

type SectionProps = { title: string; testId?: string; actions?: ReactNode; children: ReactNode; note?: string; id?: string };

export function Section({ title, testId, actions, children, note, id }: SectionProps) {
  return (
    <section id={id} data-testid={testId} className="min-w-0 rounded-lg border border-slate-200 bg-white p-4 sm:p-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h2 className="text-base font-semibold text-slate-900">{title}</h2>
          {note ? <p className="text-xs text-slate-500">{note}</p> : null}
        </div>
        {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
      </div>
      {children}
    </section>
  );
}

export type Issue = { path: string; message: string };

/** `details.issues` of a structural 422 (posts/service.py): [{path, message}]. */
export function issuesOf(error: unknown): Issue[] {
  if (!(error instanceof ApiError)) return [];
  const details = error.details as { issues?: unknown } | undefined;
  if (!details || !Array.isArray(details.issues)) return [];
  const issues: Issue[] = [];
  for (const item of details.issues) {
    if (item && typeof item === "object" && typeof (item as Issue).message === "string") {
      issues.push({ path: String((item as Issue).path ?? ""), message: (item as Issue).message });
    }
  }
  return issues;
}

export function IssueList({ issues, testId = "issue-list" }: { issues: Issue[]; testId?: string }) {
  if (issues.length === 0) return null;
  return (
    <ul data-testid={testId} role="alert" className="list-disc space-y-1 rounded-md border border-rose-200 bg-rose-50 py-2 pl-7 pr-3 text-sm text-rose-900">
      {issues.map((issue, index) => (
        <li key={`${issue.path}-${index}`}>
          {issue.message}
          {issue.path ? <span className="ml-1 break-all text-xs text-rose-700">({issue.path})</span> : null}
        </li>
      ))}
    </ul>
  );
}

/**
 * Copy text from a click handler. When the browser refuses, `fallback` holds the text: render
 * `<CopyFallback text={fallback} />` so the person can copy it by hand. Never a blocking dialog.
 */
export function useCopy() {
  const toast = useToast();
  const [fallback, setFallback] = useState<string | null>(null);
  const copy = (text: string, done: string) => {
    const refuse = () => {
      setFallback(text);
      toast.show("Press Ctrl or Cmd + C to copy", "info");
    };
    try {
      if (!navigator.clipboard?.writeText) {
        refuse();
        return;
      }
      navigator.clipboard.writeText(text).then(
        () => {
          setFallback(null);
          toast.show(done, "success");
        },
        refuse,
      );
    } catch {
      refuse();
    }
  };
  return { copy, fallback, clear: () => setFallback(null) };
}

export function CopyFallback({ text, onClose }: { text: string | null; onClose: () => void }) {
  const field = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (text !== null) {
      field.current?.focus();
      field.current?.select();
    }
  }, [text]);
  if (text === null) return null;
  return (
    <div className="mt-2 min-w-0">
      <label className="mb-1 block text-xs text-slate-600">
        Press Ctrl or Cmd + C to copy
        <textarea
          ref={field}
          readOnly
          value={text}
          rows={3}
          data-testid="copy-fallback"
          className="mt-1 block w-full min-w-0 rounded-md border border-slate-300 bg-slate-50 px-2 py-1.5 text-sm text-slate-900"
        />
      </label>
      <button type="button" className="text-xs font-medium text-indigo-700 hover:underline" onClick={onClose}>
        Close
      </button>
    </div>
  );
}

export function linkButtonClass(variant: "primary" | "secondary" = "secondary"): string {
  const tone =
    variant === "primary" ? "bg-indigo-600 text-white hover:bg-indigo-700" : "border border-slate-300 bg-white text-slate-800 hover:bg-slate-50";
  return `inline-flex min-h-9 items-center justify-center rounded-md px-2.5 py-1.5 text-sm font-medium ${tone}`;
}
