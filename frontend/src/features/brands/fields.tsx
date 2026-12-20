// Small form pieces shared by the profile and design-system editors.
import type { ReactNode } from "react";
import { useId, useState } from "react";

import type { ProvenanceEntry } from "../../api/types";
import { Badge, Button, TextInput } from "../../ui";
import type { BadgeTone } from "../../ui";
import type { ChipStatus, GroupProvenance } from "./model";

const CHIP_LABELS: Record<ChipStatus, string> = { source: "From source", inferred: "Inferred", default: "Default", manual: "Edited" };
const CHIP_TONES: Record<ChipStatus, BadgeTone> = { source: "success", inferred: "warning", default: "neutral", manual: "info" };

type ChipProps = { provenance: GroupProvenance; sourceTitle: (id: string | undefined) => string };

/** Where a group of fields came from. "From source" opens the quoted passages and their source titles. */
export function ProvenanceChip({ provenance, sourceTitle }: ChipProps) {
  const [open, setOpen] = useState(false);
  const { status, quotes } = provenance;
  const expandable = quotes.length > 0;
  return (
    <span className="inline-flex min-w-0 flex-col items-end gap-1">
      {expandable ? (
        <button type="button" data-testid="provenance-chip" data-status={status} aria-expanded={open} onClick={() => setOpen((value) => !value)} className="rounded-full">
          <Badge tone={CHIP_TONES[status]}>
            {CHIP_LABELS[status]} <span aria-hidden="true" className="ml-1">{open ? "▴" : "▾"}</span>
          </Badge>
        </button>
      ) : (
        <Badge tone={CHIP_TONES[status]} data-testid="provenance-chip" data-status={status}>
          {CHIP_LABELS[status]}
        </Badge>
      )}
      {open ? <QuoteList quotes={quotes} sourceTitle={sourceTitle} /> : null}
    </span>
  );
}

function QuoteList({ quotes, sourceTitle }: { quotes: ProvenanceEntry[]; sourceTitle: (id: string | undefined) => string }) {
  return (
    <ul data-testid="provenance-quotes" className="w-full max-w-md space-y-2 rounded-md border border-slate-200 bg-slate-50 p-2 text-left text-xs text-slate-700">
      {quotes.slice(0, 12).map((entry, index) => (
        <li key={index} className="break-words">
          <q>{entry.quote}</q>
          <span className="mt-0.5 block text-slate-500">{sourceTitle(entry.source_id)}</span>
        </li>
      ))}
      {quotes.length > 12 ? <li className="text-slate-500">and {quotes.length - 12} more</li> : null}
    </ul>
  );
}

type SectionProps = { title: string; hint?: string; chip?: ReactNode; children: ReactNode; testId?: string };

export function Section({ title, hint, chip, children, testId }: SectionProps) {
  return (
    <section data-testid={testId} className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-base font-semibold text-slate-900">{title}</h3>
          {hint ? <p className="mt-0.5 text-sm text-slate-600">{hint}</p> : null}
        </div>
        {chip}
      </div>
      <div className="mt-3 min-w-0 space-y-3">{children}</div>
    </section>
  );
}

/** A small labelled control for dense editors (the label sits above, in small type). */
export function Mini({ label, children, className = "" }: { label: string; children: (id: string) => ReactNode; className?: string }) {
  const id = useId();
  return (
    <div className={`min-w-0 ${className}`}>
      <label htmlFor={id} className="mb-0.5 block text-xs font-medium text-slate-600">
        {label}
      </label>
      {children(id)}
    </div>
  );
}

type NumberProps = {
  id?: string;
  value: number | null;
  onChange: (value: number | null) => void;
  min?: number;
  max?: number;
  step?: number;
  nullable?: boolean;
  disabled?: boolean;
  testId?: string;
};

/** A number field that never yields NaN: an empty field is null when `nullable`, else the old value stays. */
export function NumberInput({ id, value, onChange, min, max, step, nullable = false, disabled, testId }: NumberProps) {
  return (
    <TextInput
      id={id}
      type="number"
      inputMode="decimal"
      value={value ?? ""}
      min={min}
      max={max}
      step={step ?? "any"}
      disabled={disabled}
      data-testid={testId}
      onChange={(event) => {
        const text = event.target.value;
        if (text === "") {
          if (nullable) onChange(null);
          return;
        }
        const parsed = Number(text);
        if (Number.isFinite(parsed)) onChange(parsed);
      }}
    />
  );
}

type CheckProps = { label: string; checked: boolean; onChange: (checked: boolean) => void; disabled?: boolean; testId?: string };

export function Check({ label, checked, onChange, disabled, testId }: CheckProps) {
  return (
    <label className="flex min-w-0 items-start gap-2 text-sm text-slate-800">
      <input type="checkbox" className="mt-0.5 h-4 w-4 shrink-0" checked={checked} disabled={disabled} data-testid={testId} onChange={(event) => onChange(event.target.checked)} />
      <span className="min-w-0">{label}</span>
    </label>
  );
}

type StringListProps = {
  label: string;
  items: string[];
  onChange: (items: string[]) => void;
  placeholder?: string;
  disabled?: boolean;
  addLabel?: string;
  /** Suggestions offered while typing a new item. */
  suggestions?: string[];
  testId?: string;
};

/** A list of short texts with add and remove. */
export function StringList({ label, items, onChange, placeholder, disabled, addLabel = "Add", suggestions, testId }: StringListProps) {
  const [text, setText] = useState("");
  const id = useId();
  const add = () => {
    const value = text.trim();
    if (!value || items.includes(value)) return;
    onChange([...items, value]);
    setText("");
  };
  return (
    <div className="min-w-0" data-testid={testId}>
      <label htmlFor={id} className="mb-1 block text-sm font-medium text-slate-800">
        {label}
      </label>
      {items.length > 0 ? (
        <ul className="mb-2 flex flex-wrap gap-1.5">
          {items.map((item, index) => (
            <li key={`${item}-${index}`} className="inline-flex max-w-full items-center gap-1 rounded-md bg-slate-100 py-1 pl-2 pr-1 text-sm text-slate-800">
              <span className="min-w-0 break-words">{item}</span>
              {disabled ? null : (
                <button type="button" aria-label={`Remove ${item}`} className="rounded px-1 text-slate-500 hover:bg-slate-200 hover:text-slate-900" onClick={() => onChange(items.filter((_, at) => at !== index))}>
                  ×
                </button>
              )}
            </li>
          ))}
        </ul>
      ) : disabled ? (
        <p className="text-sm text-slate-500">None</p>
      ) : null}
      {disabled ? null : (
        <div className="flex gap-2">
          <TextInput
            id={id}
            value={text}
            placeholder={placeholder}
            list={suggestions ? `${id}-list` : undefined}
            onChange={(event) => setText(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter") {
                event.preventDefault();
                add();
              }
            }}
          />
          {suggestions ? (
            <datalist id={`${id}-list`}>
              {suggestions.map((suggestion) => (
                <option key={suggestion} value={suggestion} />
              ))}
            </datalist>
          ) : null}
          <Button variant="secondary" onClick={add} disabled={!text.trim()} className="shrink-0">
            {addLabel}
          </Button>
        </div>
      )}
    </div>
  );
}

/** A row of an editable list: the fields, and a remove button that stays on screen at any width. */
export function Row({ children, onRemove, removeLabel, disabled, testId }: { children: ReactNode; onRemove?: () => void; removeLabel?: string; disabled?: boolean; testId?: string }) {
  return (
    <div data-testid={testId} className="flex min-w-0 items-start gap-2 rounded-md border border-slate-200 bg-slate-50 p-2">
      <div className="min-w-0 flex-1">{children}</div>
      {onRemove && !disabled ? (
        <button type="button" aria-label={removeLabel ?? "Remove"} title={removeLabel ?? "Remove"} onClick={onRemove} className="shrink-0 rounded px-2 py-1 text-slate-500 hover:bg-slate-200 hover:text-slate-900">
          ×
        </button>
      ) : null}
    </div>
  );
}
