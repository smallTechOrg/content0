// The checks of one rendered slide: one row per rule, failures first and red, never hidden.
import type { PreflightReport, RuleResult } from "../../api/types";
import { Badge } from "../../ui";
import type { BadgeTone } from "../../ui";

const ORDER: Record<RuleResult["status"], number> = { fail: 0, warn: 1, pass: 2, skipped: 3 };
const WORDS: Record<RuleResult["status"], string> = { fail: "Failed", warn: "Warning", pass: "Passed", skipped: "Skipped" };
const TONES: Record<RuleResult["status"], BadgeTone> = { fail: "danger", warn: "warning", pass: "success", skipped: "neutral" };

function detailText(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

export function sortedResults(report: PreflightReport): RuleResult[] {
  return report.results.map((result, index) => ({ result, index })).sort((a, b) => (ORDER[a.result.status] ?? 9) - (ORDER[b.result.status] ?? 9) || a.index - b.index).map((item) => item.result);
}

export function failedCount(report: PreflightReport): number {
  return report.results.filter((result) => result.status === "fail").length;
}

export function ChecksList({ report }: { report: PreflightReport }) {
  const results = sortedResults(report);
  const failed = failedCount(report);
  // a report can say "not passed" without a failing row only when it is damaged: say so, do not show green
  const passed = failed === 0 && report.passed;
  return (
    <div className="min-w-0">
      <div className="mb-2 flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold text-slate-900">Brand checks</h3>
        <Badge tone={passed ? "success" : "danger"} data-testid="preflight-summary" data-passed={passed}>
          {passed ? "All checks passed" : failed === 1 ? "1 check failed" : failed === 0 ? "Checks did not pass" : `${failed} checks failed`}
        </Badge>
      </div>
      {results.length === 0 ? (
        <p className="text-sm text-slate-600" data-testid="preflight-list">
          This brand has no checks switched on.
        </p>
      ) : (
        <ul data-testid="preflight-list" className="divide-y divide-slate-100 rounded-md border border-slate-200">
          {results.map((result) => {
            const details = Object.entries(result.details ?? {});
            const failedRow = result.status === "fail";
            return (
              <li key={result.rule} data-testid={`preflight-rule-${result.rule}`} data-status={result.status} className={`min-w-0 px-3 py-2 text-sm ${failedRow ? "bg-rose-50" : ""}`}>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone={TONES[result.status] ?? "neutral"}>{WORDS[result.status] ?? result.status}</Badge>
                  <span className={`font-medium ${failedRow ? "text-rose-900" : "text-slate-900"}`}>{result.label || result.rule}</span>
                </div>
                {result.message ? <p className={`mt-1 break-words ${failedRow ? "text-rose-900" : "text-slate-600"}`}>{result.message}</p> : null}
                {details.length > 0 ? (
                  <details className="mt-1">
                    <summary className="cursor-pointer text-xs text-slate-500">Details</summary>
                    <dl className="mt-1 grid gap-x-3 gap-y-0.5 text-xs text-slate-600 sm:grid-cols-[auto_1fr]">
                      {details.map(([key, value]) => (
                        <div key={key} className="contents">
                          <dt className="font-medium">{key.replace(/_/g, " ")}</dt>
                          <dd className="min-w-0 break-all">{detailText(value)}</dd>
                        </div>
                      ))}
                    </dl>
                  </details>
                ) : null}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
