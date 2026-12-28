// Import a social account's past posts (editor): paste them (one post per block, blocks separated by a line
// holding only ---) or upload a CSV export (header with date and text, optional link and format). The answer
// lists how many were imported, how many were already there, and every malformed line with its number.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { ChangeEvent, FormEvent } from "react";
import { useState } from "react";

import type { ImportResult, Property } from "../../api/types";
import { describeError } from "../../api/client";
import { Button, ErrorNote, Field, TextArea, useToast } from "../../ui";
import { propertyApi, propertyKeys } from "./api";

const MAX_BYTES = 2_000_000;
type Mode = "paste" | "csv";

function ImportReport({ result }: { result: ImportResult }) {
  return (
    <div data-testid="history-result" role="status" className="min-w-0 rounded-md border border-slate-200 bg-white p-3 text-sm">
      <p className="font-medium text-slate-900" data-testid="history-imported" data-count={result.imported}>
        {result.imported === 1 ? "1 post imported" : `${result.imported} posts imported`}
        {result.skipped_duplicates > 0 ? `, ${result.skipped_duplicates} already there` : ""}
        {result.errors.length > 0 ? `, ${result.errors.length} ${result.errors.length === 1 ? "line" : "lines"} not imported:` : "."}
      </p>
      {result.errors.length > 0 ? (
        <ul className="mt-2 grid gap-1" data-testid="history-errors">
          {result.errors.map((error, index) => (
            <li key={`${error.line}-${index}`} data-testid="history-error-row" data-line={error.line} className="min-w-0 break-words text-rose-900">
              <span className="font-medium">Line {error.line}:</span> {error.message}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

/** A LinkedIn property: read the connected LinkedIn page's recent posts as history (through Zer0). */
export function ReadLinkedIn({ property }: { property: Property }) {
  const client = useQueryClient();
  const run = useMutation({
    mutationFn: () => propertyApi.readLinkedin(property.id),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: propertyKeys.itemsAll(property.id) });
      void client.invalidateQueries({ queryKey: propertyKeys.list(property.brand_id) });
      void client.invalidateQueries({ queryKey: propertyKeys.coverage(property.brand_id) });
    },
  });
  const result = run.data;
  const error = run.error ? describeError(run.error) : null;
  return (
    <div className="grid min-w-0 gap-2">
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        <Button variant="secondary" size="sm" loading={run.isPending} data-testid="property-read-linkedin" onClick={() => run.mutate()}>
          Read from LinkedIn page
        </Button>
        <span className="text-xs text-slate-500">Reads the connected page&apos;s recent posts.</span>
      </div>
      {result ? (
        <p role="status" data-testid="property-read-linkedin-result" data-count={result.imported} className="min-w-0 break-words text-sm text-slate-800">
          Read {result.imported} {result.imported === 1 ? "post" : "posts"}; {result.skipped_duplicates} already there
          {result.errors.length > 0 ? `; ${result.errors.length} could not be read: ${result.errors.map((item) => item.message).join(" ")}` : "."}
        </p>
      ) : error ? (
        <p role="alert" data-testid="property-read-linkedin-result" className="min-w-0 break-words text-sm text-rose-700">
          {error.message}
          {error.hint ? ` ${error.hint}` : ""}
        </p>
      ) : null}
    </div>
  );
}

export function HistoryImport({ property }: { property: Property }) {
  const client = useQueryClient();
  const toast = useToast();
  const [mode, setMode] = useState<Mode>("paste");
  const [text, setText] = useState("");
  const [fileName, setFileName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);

  const run = useMutation({
    mutationFn: () => propertyApi.history(property.id, { format: mode, text }),
    onSuccess: (answer) => {
      setResult(answer);
      void client.invalidateQueries({ queryKey: propertyKeys.itemsAll(property.id) });
      void client.invalidateQueries({ queryKey: propertyKeys.list(property.brand_id) });
      void client.invalidateQueries({ queryKey: propertyKeys.coverage(property.brand_id) });
      toast.show(answer.imported === 1 ? "1 post imported" : `${answer.imported} posts imported`, answer.errors.length > 0 ? "info" : "success");
      if (answer.errors.length === 0) {
        setText("");
        setFileName("");
      }
    },
  });

  const pickFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    if (file.size > MAX_BYTES) {
      setProblem("The file is larger than 2 MB. Split it and import the parts.");
      return;
    }
    try {
      setText(await file.text());
      setFileName(file.name);
      setProblem(null);
    } catch {
      setProblem("The file could not be read. Try again, or paste its contents.");
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!text.trim()) {
      setProblem(mode === "csv" ? "Choose a CSV file or paste its contents." : "Paste at least one post.");
      return;
    }
    setProblem(null);
    setResult(null);
    run.mutate();
  };

  return (
    <form onSubmit={submit} noValidate className="grid min-w-0 gap-3" data-testid="history-form">
      <div role="radiogroup" aria-label="Import from" className="flex flex-wrap gap-3 text-sm">
        {(["paste", "csv"] as const).map((key) => (
          <label key={key} className="inline-flex items-center gap-1.5">
            <input
              type="radio"
              name={`history-mode-${property.id}`}
              value={key}
              checked={mode === key}
              data-testid={`history-mode-${key}`}
              onChange={() => {
                setMode(key);
                setResult(null);
                setProblem(null);
              }}
            />
            {key === "paste" ? "Paste posts" : "CSV file"}
          </label>
        ))}
      </div>
      {mode === "csv" ? (
        <div className="grid min-w-0 gap-1 text-sm">
          <label className="font-medium text-slate-800" htmlFor={`history-file-${property.id}`}>
            CSV file
          </label>
          <input
            id={`history-file-${property.id}`}
            type="file"
            accept=".csv,text/csv,text/plain"
            data-testid="history-file"
            className="min-w-0 max-w-full text-sm"
            onChange={(event) => void pickFile(event)}
          />
          <p className="text-xs text-slate-500">
            A header with <span className="font-mono">date</span> and <span className="font-mono">text</span>; <span className="font-mono">link</span> and{" "}
            <span className="font-mono">format</span> are optional.{fileName ? ` Loaded: ${fileName}.` : ""}
          </p>
        </div>
      ) : null}
      <Field
        label={mode === "csv" ? "CSV contents" : "Posts"}
        hint={mode === "csv" ? "Loaded from the file; you can also paste it here." : "Separate posts with a line holding only ---. A first line YYYY-MM-DD is the post's date; a line that is only a web address is its link."}
        error={problem ?? undefined}
      >
        {(id) => <TextArea id={id} rows={mode === "csv" ? 5 : 7} data-testid="history-text" value={text} onChange={(event) => setText(event.target.value)} />}
      </Field>
      {run.isError ? <ErrorNote error={run.error} testId="history-error" /> : null}
      <div>
        <Button type="submit" loading={run.isPending} data-testid="history-import">
          Import
        </Button>
      </div>
      {result ? <ImportReport result={result} /> : null}
    </form>
  );
}
