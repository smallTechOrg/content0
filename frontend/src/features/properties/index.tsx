// Properties (/properties; spec/ui.md › Later phases › Properties; slice P2-H): the brand's website, blog and
// social accounts with their last read; the items of one property with the posts made from them; history import
// for a social account; "Repurpose" into candidates to pick; and the coverage matrix with suggested gap ideas.
// The brand and the open property live in the page address (?brand=…&property=…).
import { useSearchParams } from "react-router";

import { useBrands, useMaking, useSession } from "../../app/session";
import { EmptyState, ErrorNote, Select } from "../../ui";
import { Loading, Section } from "../posts/shared";
import { useProperties } from "./api";
import { CoveragePanel } from "./CoveragePanel";
import { HistoryImport, ReadLinkedIn } from "./HistoryImport";
import { ItemsPanel } from "./ItemsPanel";
import { isSocial, KIND_NAMES } from "./parts";
import { PropertyList } from "./PropertyList";

function PropertyDetail({ brandId, propertyId }: { brandId: string; propertyId: string }) {
  const { can, session } = useSession();
  const query = useProperties(brandId);
  const property = query.data?.items.find((entry) => entry.id === propertyId);
  if (!property) return null;
  return (
    <div className="grid min-w-0 gap-4" data-testid="property-detail" data-property-id={property.id}>
      <Section title={property.name} note={KIND_NAMES[property.kind]} testId="property-items">
        <ItemsPanel property={property} />
      </Section>
      {isSocial(property.kind) && can("editor") ? (
        <Section title="Import past posts" testId="history-panel" note="Paste them or upload a CSV export. Duplicates are skipped.">
          <div className="grid min-w-0 gap-4">
            {property.kind === "linkedin" && session?.capabilities.linkedin_api ? <ReadLinkedIn property={property} /> : null}
            <HistoryImport property={property} />
          </div>
        </Section>
      ) : null}
    </div>
  );
}

export default function PropertiesPage() {
  const making = useMaking();
  const { brands, current, loading, error, refetch } = useBrands();
  const [params, setParams] = useSearchParams();
  const brandParam = params.get("brand") ?? "";
  const brand = brands.find((entry) => entry.id === brandParam) ?? current;
  const brandId = brand?.id ?? "";
  const properties = useProperties(brandId);
  const list = properties.data?.items ?? [];
  const propertyParam = params.get("property") ?? "";
  const propertyId = list.some((entry) => entry.id === propertyParam) ? propertyParam : (list[0]?.id ?? "");

  const setParam = (changes: Record<string, string>) =>
    setParams(
      (now) => {
        const next = new URLSearchParams(now);
        for (const [key, value] of Object.entries(changes)) {
          if (value) next.set(key, value);
          else next.delete(key);
        }
        return next;
      },
      { replace: true },
    );

  return (
    <div className="mx-auto grid w-full min-w-0 max-w-6xl gap-5" data-testid="properties-page">
      <div className="flex min-w-0 flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-xl font-semibold text-slate-900">Properties</h1>
          <p className="text-sm text-slate-600">{making ? "Your website, blog and social accounts: what was said, what to repurpose." : "Your website, blog and social accounts: what was published and how it did."}</p>
        </div>
        {brands.length > 0 ? (
          <label className="grid min-w-0 gap-1 text-sm">
            <span className="font-medium text-slate-800">Brand</span>
            <Select data-testid="properties-brand" value={brandId} onChange={(event) => setParam({ brand: event.target.value, property: "" })} className="sm:w-56">
              {brands.map((entry) => (
                <option key={entry.id} value={entry.id}>
                  {entry.name}
                </option>
              ))}
            </Select>
          </label>
        ) : null}
      </div>
      {loading ? <Loading label="Loading the brands…" /> : null}
      {error ? <ErrorNote error={error} onRetry={() => void refetch()} /> : null}
      {!loading && !error && !brand ? (
        <EmptyState testId="properties-no-brand" title="No brand yet" text="Create a brand first; its properties are listed here." />
      ) : null}
      {brand ? (
        <>
          <div className="grid min-w-0 gap-5 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
            <PropertyList brandId={brandId} selectedId={propertyId} onSelect={(id) => setParam({ property: id })} />
            {propertyId ? <PropertyDetail brandId={brandId} propertyId={propertyId} /> : null}
          </div>
          {making ? <CoveragePanel brandId={brandId} /> : null}
        </>
      ) : null}
    </div>
  );
}
