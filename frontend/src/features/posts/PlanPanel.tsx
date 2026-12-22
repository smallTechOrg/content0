// The plan the agent made before writing: what it will say, why this format, and what it stands on.
import type { Plan } from "../../api/types";

function Lines({ title, items, tone = "plain", testId }: { title: string; items: string[]; tone?: "plain" | "warn"; testId?: string }) {
  if (items.length === 0) return null;
  return (
    <div className="min-w-0" data-testid={testId}>
      <h3 className={`text-xs font-semibold uppercase tracking-wide ${tone === "warn" ? "text-amber-800" : "text-slate-500"}`}>{title}</h3>
      <ul className={`mt-1 list-disc space-y-1 pl-5 text-sm ${tone === "warn" ? "text-amber-900" : "text-slate-700"}`}>
        {items.map((item, index) => (
          <li key={index} className="break-words">
            {item}
          </li>
        ))}
      </ul>
    </div>
  );
}

function Line({ title, text }: { title: string; text: string }) {
  if (!text) return null;
  return (
    <div className="min-w-0">
      <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">{title}</h3>
      <p className="mt-1 break-words text-sm text-slate-800">{text}</p>
    </div>
  );
}

export function PlanPanel({ plan }: { plan: Plan }) {
  const attribution = [plan.attribution?.source, plan.attribution?.basis].filter(Boolean).join(" · ");
  return (
    <details data-testid="post-plan" className="min-w-0 rounded-lg border border-slate-200 bg-white p-4 sm:p-5">
      <summary className="cursor-pointer text-base font-semibold text-slate-900">
        Why it looks like this
        {plan.key_message ? <span className="ml-2 text-sm font-normal text-slate-600">{plan.key_message}</span> : null}
      </summary>
      <div className="mt-4 grid min-w-0 gap-4">
        {plan.direction_conflicts.length > 0 ? (
          <div className="rounded-md border border-amber-200 bg-amber-50 p-3">
            <Lines title="Direction the brand rules did not allow" items={plan.direction_conflicts} tone="warn" testId="plan-conflicts" />
          </div>
        ) : null}
        {plan.source_warnings.length > 0 ? (
          <div className="rounded-md border border-amber-200 bg-amber-50 p-3">
            <Lines title="Source warnings" items={plan.source_warnings} tone="warn" testId="plan-source-warnings" />
          </div>
        ) : null}
        <Line title="Key message" text={plan.key_message} />
        <Line title="Angle" text={plan.angle} />
        <Line title="Audience insight" text={plan.audience_insight} />
        <Line title="Why this format" text={plan.format_reason} />
        {plan.facts.length > 0 ? (
          <div className="min-w-0" data-testid="plan-facts">
            <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">Facts used</h3>
            <ul className="mt-1 space-y-2 text-sm text-slate-700">
              {plan.facts.map((fact, index) => (
                <li key={`${fact.ref}-${index}`} className="min-w-0 break-words">
                  <span className="mr-1 rounded bg-slate-100 px-1.5 py-0.5 text-xs font-medium text-slate-700">{fact.ref}</span>
                  <span className="font-medium text-slate-900">{fact.title}</span>
                  {fact.text ? <span>: {fact.text}</span> : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        <Line title="Footer source and basis" text={attribution} />
        <Lines title="Assumptions" items={plan.assumptions} />
        <Lines title="Gaps" items={plan.gaps} />
      </div>
    </details>
  );
}
