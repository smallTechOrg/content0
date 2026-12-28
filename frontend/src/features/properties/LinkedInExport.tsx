// Import a LinkedIn page analytics export (editor; P4-X): the XLS, XLSX or CSV file LinkedIn gives a page admin,
// into an existing LinkedIn property or a new one. Each post becomes an item with its numbers; importing again
// updates the same posts. The answer says how many were new, how many updated, which columns were used, and
// every row that could not be read with its line number.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { useState } from "react";

import type { LinkedInExportResult, Property } from "../../api/types";
import { Button, ErrorNote, Field, Select, TextInput, useToast } from "../../ui";
import { propertyApi, propertyKeys } from "./api";

const NEW = "new";
const ACCEPT = ".xls,.xlsx,.csv";

function ExportReport({ result }: { result: LinkedInExportResult }) {
  return (
    <div data-testid="linkedin-export-result" role="status" className="grid min-w-0 gap-1 rounded-md border border-slate-200 bg-white p-3 text-sm">
      <p className="font-medium text-slate-900" data-imported={result.imported} data-updated={result.updated}>
        Imported {result.imported} new {result.imported === 1 ? "post" : "posts"}, updated {result.updated}.
        {result.dates_fixed ? ` ${result.dates_fixed} moved to the day ${result.dates_fixed === 1 ? "it" : "they"} went live on LinkedIn.` : ""}
      </p>
      {result.columns_found.length > 0 ? (
        <p className="min-w-0 break-words text-xs text-slate-600">Columns found: {result.columns_found.join(", ")}</p>
      ) : null}
      {result.columns_ignored.length > 0 ? (
        <p className="min-w-0 break-words text-xs text-slate-600">Not used: {result.columns_ignored.join(", ")}</p>
      ) : null}
      {result.errors.length > 0 ? (
        <ul className="mt-1 grid gap-1">
          {result.errors.map((error, index) => (
            <li key={`${error.line}-${index}`} data-testid="linkedin-export-error-row" data-line={error.line} className="min-w-0 break-words text-rose-900">
              <span className="font-medium">Line {error.line}:</span> {error.message}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

type Props = { brandId: string; properties: Property[]; onImported: (propertyId: string) => void; onClose: () => void };

export function LinkedInExportPanel({ brandId, properties, onImported, onClose }: Props) {
  const client = useQueryClient();
  const toast = useToast();
  const linkedin = properties.filter((property) => property.kind === "linkedin");
  const [target, setTarget] = useState<string>(linkedin[0]?.id ?? NEW);
  const [pageUrl, setPageUrl] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [inputKey, setInputKey] = useState(0);
  // A target that was deleted meanwhile falls back to a new property.
  const chosen = target !== NEW && linkedin.some((property) => property.id === target) ? target : NEW;

  const run = useMutation({
    mutationFn: (picked: File) =>
      propertyApi.linkedinExport(picked, chosen === NEW ? { brandId, pageUrl: pageUrl.trim() || undefined } : { propertyId: chosen }),
    onSuccess: (answer) => {
      void client.invalidateQueries({ queryKey: ["calendar"] });
      void client.invalidateQueries({ queryKey: propertyKeys.list(brandId) });
      void client.invalidateQueries({ queryKey: propertyKeys.itemsAll(answer.property_id) });
      void client.invalidateQueries({ queryKey: propertyKeys.coverage(brandId) });
      toast.show(`Imported ${answer.imported} new, updated ${answer.updated}`, answer.errors.length > 0 ? "info" : "success");
      setTarget(answer.property_id);
      setFile(null);
      setInputKey((key) => key + 1);
      onImported(answer.property_id);
    },
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!file) return;
    run.mutate(file);
  };

  return (
    <form onSubmit={submit} noValidate data-testid="linkedin-export-panel" className="grid min-w-0 gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3">
      <h3 className="text-sm font-semibold text-slate-900">Import LinkedIn page export</h3>
      <p className="min-w-0 break-words text-sm text-slate-700" data-testid="linkedin-export-help">
        On LinkedIn, open your page as an admin → Analytics → Content → Export, pick the period and download the file. Upload it here as it is (XLS,
        XLSX or CSV). Each post is kept as something your page already said, with its numbers. Importing again updates the same posts, and
        corrects the date of posts that were scheduled on LinkedIn.
      </p>
      <Field label="Import into">
        {(id) => (
          <Select id={id} data-testid="linkedin-export-target" value={chosen} onChange={(event) => setTarget(event.target.value)}>
            {linkedin.map((property) => (
              <option key={property.id} value={property.id}>
                {property.name}
              </option>
            ))}
            <option value={NEW}>New LinkedIn page property</option>
          </Select>
        )}
      </Field>
      {chosen === NEW ? (
        <Field label="Page address (optional)" hint="Your LinkedIn page, e.g. https://www.linkedin.com/company/example.">
          {(id) => (
            <TextInput
              id={id}
              type="url"
              inputMode="url"
              data-testid="linkedin-export-page-url"
              value={pageUrl}
              placeholder="https://www.linkedin.com/company/example"
              onChange={(event) => setPageUrl(event.target.value)}
            />
          )}
        </Field>
      ) : null}
      <Field label="Export file" hint="XLS, XLSX or CSV, as downloaded from LinkedIn.">
        {(id) => (
          <input
            key={inputKey}
            id={id}
            type="file"
            accept={ACCEPT}
            data-testid="linkedin-export-file"
            className="block min-w-0 max-w-full text-sm"
            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
          />
        )}
      </Field>
      {run.isError ? <ErrorNote error={run.error} testId="linkedin-export-error" /> : null}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={!file} loading={run.isPending} data-testid="linkedin-export-submit">
          Import
        </Button>
        <Button variant="secondary" onClick={onClose} data-testid="linkedin-export-close">
          Close
        </Button>
        {!file && !run.data ? (
          <p className="self-center text-sm text-slate-600" data-testid="linkedin-export-waiting">
            Choose the file from LinkedIn first.
          </p>
        ) : null}
      </div>
      {run.data ? <ExportReport result={run.data} /> : null}
    </form>
  );
}
