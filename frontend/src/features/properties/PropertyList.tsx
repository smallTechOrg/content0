// The brand's properties: kind, address, name, status, last read, and why the last read failed (with the time of
// the last good read). "Read now" (editor) shows the live progress of the read; delete (admin) asks in place.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useSearchParams } from "react-router";

import type { JobView, Property } from "../../api/types";
import { useSession } from "../../app/session";
import { Badge, Button, EmptyState, ErrorNote, useToast } from "../../ui";
import { formatWhen, Loading } from "../posts/shared";
import { AddPropertyForm } from "./AddPropertyForm";
import { propertyApi, propertyKeys, useProperties } from "./api";
import { LinkedInExportPanel } from "./LinkedInExport";
import { InlineConfirm, isSocial, JobPanel, KIND_NAMES, PropertyStatusBadge, safeHref } from "./parts";

type RowProps = { property: Property; selected: boolean; onSelect: () => void; onDeleted: () => void };

function PropertyRow({ property, selected, onSelect, onDeleted }: RowProps) {
  const { can } = useSession();
  const client = useQueryClient();
  const toast = useToast();
  const [startedJob, setStartedJob] = useState<string | null>(null);
  const [finishedJob, setFinishedJob] = useState<string | null>(null);
  const runningJob = startedJob ?? property.job_id ?? null;
  const jobId = runningJob && runningJob !== finishedJob ? runningJob : null;
  const href = safeHref(property.url);

  const read = useMutation({
    mutationFn: () => propertyApi.read(property.id),
    onSuccess: (started) => setStartedJob(started.job_id),
  });
  const readService = useMutation({
    mutationFn: () => propertyApi.readService(property.id),
    onSuccess: (result) => {
      const later = result.scheduled ? `, ${result.scheduled} scheduled in Zernio` : "";
      toast.show(`${property.name} read from Zernio: ${result.imported} new, ${result.updated} updated${later}. They are on the Calendar too.`, "success");
      void client.invalidateQueries({ queryKey: ["calendar"] });
      void client.invalidateQueries({ queryKey: propertyKeys.list(property.brand_id) });
      void client.invalidateQueries({ queryKey: propertyKeys.itemsAll(property.id) });
      void client.invalidateQueries({ queryKey: propertyKeys.coverage(property.brand_id) });
    },
  });
  const fromService = isSocial(property.kind) && Boolean(property.service_account);
  const remove = useMutation({
    mutationFn: () => propertyApi.remove(property.id),
    onSuccess: () => {
      toast.show(`${property.name} deleted`, "success");
      void client.invalidateQueries({ queryKey: propertyKeys.list(property.brand_id) });
      void client.invalidateQueries({ queryKey: propertyKeys.coverage(property.brand_id) });
      onDeleted();
    },
  });

  const onDone = (job: JobView) => {
    void client.invalidateQueries({ queryKey: propertyKeys.list(property.brand_id) });
    void client.invalidateQueries({ queryKey: propertyKeys.itemsAll(property.id) });
    void client.invalidateQueries({ queryKey: propertyKeys.coverage(property.brand_id) });
    if (job.status === "succeeded") {
      const result = job.result as { added?: number; updated?: number } | undefined;
      toast.show(`${property.name} read: ${result?.added ?? 0} new, ${result?.updated ?? 0} updated`, "success");
    } else {
      toast.show(job.error?.message ?? `Reading ${property.name} failed`, "error");
    }
  };

  return (
    <li
      data-testid="property-row"
      data-property-id={property.id}
      data-status={property.status}
      data-kind={property.kind}
      aria-current={selected || undefined}
      className={`grid min-w-0 gap-2 rounded-lg border bg-white p-3 ${selected ? "border-indigo-400 ring-1 ring-indigo-200" : "border-slate-200"}`}
    >
      <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
        <div className="grid min-w-0 flex-1 gap-0.5">
          <button
            type="button"
            onClick={onSelect}
            data-testid="property-open"
            className="min-w-0 break-words text-left text-sm font-semibold text-indigo-700 hover:underline"
          >
            {property.name}
          </button>
          <p className="min-w-0 break-all text-xs text-slate-600">
            {KIND_NAMES[property.kind]} ·{" "}
            {href ? (
              <a href={href} target="_blank" rel="noopener noreferrer" className="hover:underline" data-testid="property-address">
                {property.url}
              </a>
            ) : (
              <span data-testid="property-address">{property.url}</span>
            )}
          </p>
          <div className="flex min-w-0 flex-wrap items-center gap-1.5 text-xs text-slate-600">
            <PropertyStatusBadge status={property.status} />
            <Badge data-testid="property-item-count">{property.item_count === 1 ? "1 item" : `${property.item_count} items`}</Badge>
            {fromService ? (
              <span data-testid="property-service-account" className="min-w-0 break-words">
                Read from Zernio ({property.service_account})
              </span>
            ) : isSocial(property.kind) ? (
              <span>History is imported, not read.</span>
            ) : (
              <span data-testid="property-last-read">{property.last_read_at ? `Last read ${formatWhen(property.last_read_at)}` : "Never read"}</span>
            )}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-1">
          {!isSocial(property.kind) && can("editor") ? (
            <Button size="sm" variant="secondary" loading={read.isPending || Boolean(jobId)} onClick={() => read.mutate()} data-testid="property-read">
              Read now
            </Button>
          ) : null}
          {fromService && can("editor") ? (
            <Button size="sm" variant="secondary" loading={readService.isPending} onClick={() => readService.mutate()} data-testid="property-read-service">
              Read from Zernio
            </Button>
          ) : null}
          {can("admin") ? (
            <InlineConfirm label="Delete" question="Delete this property and its items?" confirmLabel="Delete" testId="property-delete" busy={remove.isPending} onConfirm={() => remove.mutate()} />
          ) : null}
        </div>
      </div>
      {property.status === "failed" && property.error ? (
        <div className="min-w-0 break-words rounded-md border border-amber-200 bg-amber-50 p-2 text-xs text-amber-900" data-testid="property-error">
          <p>{property.error}</p>
          <p className="mt-0.5" data-testid="property-last-good">
            {property.last_good_read_at ? `Last good read ${formatWhen(property.last_good_read_at)}. Earlier items are kept.` : "It has never been read successfully."}
          </p>
        </div>
      ) : null}
      {read.isError ? <ErrorNote error={read.error} testId="property-read-error" /> : null}
      {readService.isError ? <ErrorNote error={readService.error} testId="property-read-service-error" /> : null}
      {remove.isError ? <ErrorNote error={remove.error} /> : null}
      {jobId ? (
        <JobPanel
          jobId={jobId}
          testId="property-progress"
          onDone={(job) => {
            onDone(job);
            setFinishedJob(job.id);
            setStartedJob(null);
          }}
        />
      ) : null}
    </li>
  );
}

type Props = { brandId: string; selectedId: string; onSelect: (propertyId: string) => void };

export function PropertyList({ brandId, selectedId, onSelect }: Props) {
  const { can } = useSession();
  const query = useProperties(brandId);
  const [adding, setAdding] = useState(false);
  const [params] = useSearchParams();
  const [exporting, setExporting] = useState(params.get("export") === "1"); // "Fix the dates" on the Calendar opens it
  const properties = query.data?.items ?? [];

  return (
    <section className="grid min-w-0 content-start gap-3" data-testid="property-list" aria-labelledby="property-list-title">
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
        <h2 id="property-list-title" className="text-base font-semibold text-slate-900">
          Properties
        </h2>
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {can("editor") && !exporting ? (
            <Button size="sm" variant="secondary" onClick={() => setExporting(true)} data-testid="linkedin-export-open">
              Import LinkedIn page export
            </Button>
          ) : null}
          {can("admin") && !adding ? (
            <Button size="sm" onClick={() => setAdding(true)} data-testid="property-add">
              Add property
            </Button>
          ) : null}
        </div>
      </div>
      {exporting && can("editor") && !query.isPending ? (
        <LinkedInExportPanel brandId={brandId} properties={properties} onImported={onSelect} onClose={() => setExporting(false)} />
      ) : null}
      {adding ? (
        <AddPropertyForm
          brandId={brandId}
          onCancel={() => setAdding(false)}
          onAdded={(property) => {
            setAdding(false);
            onSelect(property.id);
          }}
        />
      ) : null}
      {query.isPending ? <Loading label="Loading the properties…" /> : null}
      {query.isError ? <ErrorNote error={query.error} onRetry={() => void query.refetch()} /> : null}
      {query.isSuccess && properties.length === 0 && !adding ? (
        <EmptyState
          testId="properties-empty"
          title="No properties yet"
          text={
            can("admin")
              ? "Add the brand's website, blog or social accounts so content0 knows what was already said."
              : "An admin adds the brand's website, blog or social accounts here."
          }
        />
      ) : null}
      {properties.length > 0 ? (
        <ul className="grid min-w-0 gap-2">
          {properties.map((property) => (
            <PropertyRow
              key={property.id}
              property={property}
              selected={property.id === selectedId}
              onSelect={() => onSelect(property.id)}
              onDeleted={() => {
                if (property.id === selectedId) onSelect("");
              }}
            />
          ))}
        </ul>
      ) : null}
    </section>
  );
}
