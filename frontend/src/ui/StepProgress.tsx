import type { Step } from "../api/types";
import { Spinner } from "./Spinner";

const LABELS: Record<Step["status"], string> = {
  pending: "Waiting",
  running: "Working",
  done: "Done",
  skipped: "Skipped",
  error: "Failed",
};
const TONES: Record<Step["status"], string> = {
  pending: "text-slate-400",
  running: "text-indigo-700",
  done: "text-emerald-700",
  skipped: "text-slate-500",
  error: "text-rose-700",
};
const MARKS: Record<Exclude<Step["status"], "running">, string> = { pending: "○", done: "✓", skipped: "–", error: "✕" };

/**
 * Live progress of a job: one row per step (`data-testid="step-<key>"`) with its status, detail and seconds.
 * Feed it `job.steps` from `useJob`.
 */
export function StepProgress({ steps, testId = "step-progress" }: { steps: Step[]; testId?: string }) {
  if (steps.length === 0) {
    return (
      <p data-testid={testId} className="flex items-center gap-2 text-sm text-slate-600">
        <Spinner /> Starting…
      </p>
    );
  }
  return (
    <ol data-testid={testId} className="divide-y divide-slate-100 rounded-md border border-slate-200 bg-white">
      {steps.map((step) => (
        <li key={step.key} data-testid={`step-${step.key}`} data-status={step.status} className="flex items-start gap-3 px-3 py-2 text-sm">
          <span className={`mt-0.5 w-4 shrink-0 text-center ${TONES[step.status]}`} aria-hidden="true">
            {step.status === "running" ? <Spinner /> : MARKS[step.status]}
          </span>
          <div className="min-w-0 flex-1">
            <p className="font-medium text-slate-900">
              {step.label} <span className={`ml-1 text-xs font-normal ${TONES[step.status]}`}>{LABELS[step.status]}</span>
            </p>
            <p className="text-slate-600">{step.detail || (step.status === "running" || step.status === "pending" ? step.hint : "")}</p>
          </div>
          {typeof step.seconds === "number" ? <span className="shrink-0 text-xs text-slate-500">{step.seconds.toFixed(1)} s</span> : null}
        </li>
      ))}
    </ol>
  );
}
