// A refresh proposal shown as a diff against the current version: per changed group, before and after. Where
// the current value was edited by hand the person chooses "Keep mine" or "Take new"; then saves a new version.
import { useMemo, useState } from "react";

import type { Proposal, ProposalChange, SaveVersionRequest } from "../../api/types";
import { Badge, Button } from "../../ui";
import type { BrandDocument } from "./model";
import { cleanDesign, cleanProfile, setPointer, words } from "./model";
import { SaveForm } from "./ReviewPanes";

type Choice = "mine" | "new";

/** "/design_system/palette/2" -> "Design system › Palette › 3". */
function describePath(path: string): string {
  return path
    .split("/")
    .slice(1)
    .map((token) => (/^\d+$/.test(token) ? String(Number(token) + 1) : words(token.replace(/~1/g, "/").replace(/~0/g, "~"))))
    .join(" › ");
}

function show(value: unknown): string {
  if (value === null || value === undefined) return "Nothing";
  if (typeof value === "string") return value === "" ? "Empty" : value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return JSON.stringify(value, null, 2);
}

/** The document to save: the proposal with `after` put at every path the person took the new value for. */
export function applyChoices(proposal: Proposal, choices: Record<string, Choice>): BrandDocument {
  let document: BrandDocument = { profile: proposal.profile, design_system: proposal.design_system };
  // Later list items first, so removing one does not move the others.
  const taken = proposal.changes.filter((change) => change.kept_manual && choices[change.path] === "new").sort((a, b) => b.path.localeCompare(a.path, undefined, { numeric: true }));
  for (const change of taken) {
    const depth = change.path.split("/").length - 1;
    const gone = change.after === null || change.after === undefined;
    // A top-level field is never removed: it is emptied.
    document = setPointer(document, change.path, gone && depth > 2 ? undefined : (change.after ?? null));
  }
  return document;
}

type Props = {
  proposal: Proposal;
  canSave: boolean;
  saving: boolean;
  error: unknown;
  onSave: (body: SaveVersionRequest) => void;
  onDiscard: () => void;
  discarding: boolean;
};

function ChangeRow({ change, choice, onChoice }: { change: ProposalChange; choice: Choice; onChoice: (choice: Choice) => void }) {
  return (
    <li data-testid="proposal-change" data-path={change.path} data-kept-manual={change.kept_manual ? "true" : "false"} className="min-w-0 rounded-md border border-slate-200 bg-white p-3">
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
        <p className="min-w-0 break-words text-sm font-semibold text-slate-900">{describePath(change.path)}</p>
        {change.kept_manual ? <Badge tone="info">Edited by hand</Badge> : <Badge tone="success">Will be updated</Badge>}
      </div>
      <div className="mt-2 grid min-w-0 gap-2 md:grid-cols-2">
        <div className="min-w-0">
          <p className="text-xs font-medium text-slate-500">{change.kept_manual ? "Yours (current version)" : "Before"}</p>
          <pre data-testid="proposal-before" className="mt-0.5 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded bg-slate-50 p-2 text-xs text-slate-800">
            {show(change.before)}
          </pre>
        </div>
        <div className="min-w-0">
          <p className="text-xs font-medium text-slate-500">{change.kept_manual ? "From the sources now" : "After"}</p>
          <pre data-testid="proposal-after" className="mt-0.5 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded bg-emerald-50 p-2 text-xs text-slate-800">
            {show(change.after)}
          </pre>
        </div>
      </div>
      {change.kept_manual ? (
        <div className="mt-2 flex flex-wrap gap-2" role="group" aria-label={`What to do with ${describePath(change.path)}`}>
          <Button size="sm" variant={choice === "mine" ? "primary" : "secondary"} aria-pressed={choice === "mine"} data-testid="proposal-keep-mine" onClick={() => onChoice("mine")}>
            Keep mine
          </Button>
          <Button size="sm" variant={choice === "new" ? "primary" : "secondary"} aria-pressed={choice === "new"} data-testid="proposal-take-new" onClick={() => onChoice("new")}>
            Take new
          </Button>
        </div>
      ) : null}
    </li>
  );
}

export function ProposalDiff({ proposal, canSave, saving, error, onSave, onDiscard, discarding }: Props) {
  const [choices, setChoices] = useState<Record<string, Choice>>({});
  const [note, setNote] = useState("");
  const errors = useMemo(() => proposal.issues.filter((issue) => issue.severity === "error"), [proposal.issues]);
  const save = () => {
    const document = applyChoices(proposal, choices);
    onSave({
      profile: cleanProfile(document.profile),
      design_system: cleanDesign(document.design_system),
      provenance: proposal.provenance,
      proposal_id: proposal.id,
      note: note.trim() || "Refreshed from sources",
    });
  };
  return (
    <section data-testid="proposal-panel" className="min-w-0 space-y-3 rounded-lg border border-indigo-200 bg-indigo-50/40 p-4">
      <div className="min-w-0">
        <h3 className="text-base font-semibold text-slate-900">What the sources say now</h3>
        <p className="mt-0.5 text-sm text-slate-600">Compared with the current version. Values you edited by hand stay as they are unless you take the new one.</p>
      </div>
      {proposal.changes.length === 0 ? (
        <p data-testid="proposal-changes" data-count="0" className="rounded-md bg-white p-3 text-sm text-slate-700">
          Nothing changed: the sources say what the current version says.
        </p>
      ) : (
        <ul data-testid="proposal-changes" data-count={proposal.changes.length} className="min-w-0 space-y-2">
          {proposal.changes.map((change) => (
            <ChangeRow key={change.path} change={change} choice={choices[change.path] ?? "mine"} onChoice={(choice) => setChoices((current) => ({ ...current, [change.path]: choice }))} />
          ))}
        </ul>
      )}
      {proposal.unmapped.length > 0 ? (
        <div className="min-w-0 rounded-md bg-white p-3">
          <p className="text-sm font-medium text-slate-800">Could not be expressed</p>
          <ul data-testid="unmapped-list" className="mt-1 list-disc space-y-0.5 pl-5 text-sm text-slate-700">
            {proposal.unmapped.map((sentence, index) => (
              <li key={index} className="break-words">
                {sentence}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {errors.length > 0 ? (
        <ul className="list-disc space-y-0.5 rounded-md bg-rose-50 p-3 pl-8 text-sm text-rose-900">
          {errors.map((issue, index) => (
            <li key={index} className="break-words">
              {issue.message}
            </li>
          ))}
        </ul>
      ) : null}
      <div className="min-w-0 rounded-md bg-white p-3">
        <SaveForm note={note} onNote={setNote} onSave={save} saving={saving} error={error} canSave={canSave} label="Save as new version">
          <Button variant="ghost" loading={discarding} data-testid="proposal-discard" onClick={onDiscard}>
            Discard this proposal
          </Button>
        </SaveForm>
      </div>
    </section>
  );
}
