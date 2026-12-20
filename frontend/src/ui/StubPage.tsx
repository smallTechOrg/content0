import type { ReactNode } from "react";

import { Badge } from "./Badge";

type StubProps = { title: string; text: string; phase: number; children?: ReactNode };

/** A page that arrives in a later phase. A stub is never mistaken for a bug: it says what will be here and when. */
export function StubPage({ title, text, phase, children }: StubProps) {
  return (
    <section data-testid="stub-page" className="mx-auto max-w-2xl rounded-lg border border-dashed border-slate-300 bg-white p-6 sm:p-8">
      <Badge tone="info" data-testid="stub-phase">{`Coming in phase ${phase}`}</Badge>
      <h1 className="mt-3 text-xl font-semibold text-slate-900">{title}</h1>
      <p className="mt-2 text-sm text-slate-600">{text}</p>
      {children ? <div className="mt-5">{children}</div> : null}
    </section>
  );
}

type PlaceholderProps = { feature: string; title: string; text: string };

/**
 * The entry of a phase 1 feature before its slice lands. The router already imports the feature's
 * `index.tsx`; the slice replaces this placeholder with the real screen.
 */
export function FeaturePlaceholder({ feature, title, text }: PlaceholderProps) {
  return (
    <section data-testid="feature-placeholder" data-feature={feature} className="mx-auto max-w-2xl rounded-lg border border-dashed border-slate-300 bg-white p-6 sm:p-8">
      <Badge tone="warning">Being built in phase 1</Badge>
      <h1 className="mt-3 text-xl font-semibold text-slate-900">{title}</h1>
      <p className="mt-2 text-sm text-slate-600">{text}</p>
    </section>
  );
}
