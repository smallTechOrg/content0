// The design-system review as one pane: the editor with the live issues and the preview beside it (below it
// on a phone), and the save form. Shared by the wizard and the brand page.
import type { ReactNode } from "react";

import { ApiError } from "../../api/client";
import type { BrandDetail, DesignIssue, DesignSystem, Readiness } from "../../api/types";
import { Button, ErrorNote, Field, TextInput } from "../../ui";
import { useBundledFonts, useDesignValidation } from "./api";
import { DesignEditor, DesignIssues } from "./DesignEditor";
import type { Draft } from "./model";
import { PreviewPanel } from "./PreviewPanel";

type DesignPaneProps = {
  brand: BrandDetail;
  draft: Draft;
  onChange: (design: DesignSystem) => void;
  disabled?: boolean;
  /** Validate and preview need the editor role. */
  canCheck: boolean;
  sourceTitle: (id: string | undefined) => string;
};

export function DesignPane({ brand, draft, onChange, disabled = false, canCheck, sourceTitle }: DesignPaneProps) {
  const bundled = useBundledFonts();
  const validation = useDesignValidation(brand.id, draft.design, canCheck);
  const suggestions = [...new Set([...(bundled.data?.items ?? []).map((font) => font.family), ...brand.fonts.map((font) => font.family)])];
  return (
    <div className="grid min-w-0 gap-4 xl:grid-cols-[minmax(0,1fr)_24rem] xl:items-start">
      <DesignEditor draft={draft} onChange={onChange} disabled={disabled} sourceTitle={sourceTitle} familySuggestions={suggestions} unmapped={draft.unmapped} />
      {canCheck ? (
        <div className="min-w-0 space-y-4 xl:sticky xl:top-4 xl:max-h-[calc(100vh-2rem)] xl:overflow-y-auto">
          <DesignIssues issues={validation.issues} pending={validation.pending} error={validation.error} onRetry={() => void validation.refetch()} />
          <PreviewPanel brandId={brand.id} design={draft.design} />
        </div>
      ) : null}
    </div>
  );
}

/** The issues the server sent back with a refused save (422 `details.issues`). */
export function issuesOf(error: unknown): DesignIssue[] {
  if (!(error instanceof ApiError) || !error.details || typeof error.details !== "object") return [];
  const issues = (error.details as { issues?: unknown }).issues;
  if (!Array.isArray(issues)) return [];
  return issues.filter((issue): issue is DesignIssue => Boolean(issue) && typeof issue === "object" && typeof (issue as DesignIssue).message === "string");
}

type SaveFormProps = {
  note: string;
  onNote: (note: string) => void;
  onSave: () => void;
  saving: boolean;
  error: unknown;
  canSave: boolean;
  /** Known before asking the server: the live validation found errors. */
  readiness?: Readiness;
  label: string;
  children?: ReactNode;
};

export function SaveForm({ note, onNote, onSave, saving, error, canSave, readiness, label, children }: SaveFormProps) {
  const blocking = (readiness?.issues ?? []).filter((issue) => issue.severity === "error");
  const refused = issuesOf(error);
  return (
    <div data-testid="save-form" className="min-w-0 space-y-3">
      <Field label="Note (optional)" hint="What changed in this version, for the people who look at the history later.">
        {(id) => <TextInput id={id} data-testid="brand-note" value={note} maxLength={200} disabled={!canSave} placeholder="First version" onChange={(event) => onNote(event.target.value)} />}
      </Field>
      {blocking.length > 0 ? (
        <div data-testid="save-blocked" className="min-w-0 rounded-md border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900">
          <p className="font-medium">{blocking.length === 1 ? "One error has to be fixed before saving:" : `${blocking.length} errors have to be fixed before saving:`}</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-5">
            {blocking.map((issue, index) => (
              <li key={index} className="break-words">
                {issue.message}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {error ? (
        <div data-testid="save-error" className="min-w-0 space-y-2">
          <ErrorNote error={error} />
          {refused.length > 0 ? (
            <ul className="list-disc space-y-0.5 pl-5 text-sm text-rose-900">
              {refused.map((issue, index) => (
                <li key={index} className="break-words">
                  {issue.message}
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}
      <div className="flex flex-wrap items-center gap-3">
        <Button data-testid="brand-save" loading={saving} disabled={!canSave || blocking.length > 0} onClick={onSave}>
          {label}
        </Button>
        {children}
      </div>
      {canSave ? null : <p className="text-sm text-slate-600">Only admins save versions. Ask an admin to review and save this.</p>}
    </div>
  );
}
