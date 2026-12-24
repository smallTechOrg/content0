import type { ReactNode } from "react";

type Props = { title: string; text?: string; action?: ReactNode; testId?: string };

export function EmptyState({ title, text, action, testId = "empty-state" }: Props) {
  return (
    <div data-testid={testId} className="rounded-lg border border-dashed border-slate-300 bg-white p-8 text-center">
      <h2 className="text-base font-semibold text-slate-900">{title}</h2>
      {text ? <p className="mx-auto mt-1 max-w-prose text-sm text-slate-600">{text}</p> : null}
      {action ? <div className="mt-4 flex justify-center">{action}</div> : null}
    </div>
  );
}
