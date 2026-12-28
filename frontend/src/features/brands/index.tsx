// Brand settings (/brands/:id): import and sources, voice, colours, fonts, logos, layout, rules, versions and
// learned notes, each edited in place with a live preview; one save bar for every change (Phase 3, P3-A).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { ReactNode } from "react";
import { Link, useParams, useSearchParams } from "react-router";

import { describeError } from "../../api/client";
import type { BrandDetail, BrandVersionSummary, Proposal, SaveVersionRequest } from "../../api/types";
import { keys } from "../../app/query";
import { useSession } from "../../app/session";
import { Badge, Button, ConfirmDialog, EmptyState, ErrorNote, Spinner, TextInput, useToast } from "../../ui";
import { brandApi, useBrand, useDesignValidation, useSources, useSourceTitles, useVersions } from "./api";
import { DesignEditor } from "./DesignEditor";
import type { DesignSectionKey } from "./DesignEditor";
import { ExtractPanel } from "./ExtractPanel";
import { FontsLogos, ReadinessList } from "./FontsLogos";
import type { Draft } from "./model";
import { BrandMemory } from "./memory";
import { cleanDesign, cleanProfile, draftChanged, formatWhen, makeDraft } from "./model";
import { ProfileEditor } from "./ProfileEditor";
import { PreviewPanel } from "./PreviewPanel";
import { ProposalDiff } from "./ProposalDiff";
import { DesignPane, SaveForm } from "./ReviewPanes";
import { SourcesPanel, usableSources } from "./SourcesPanel";


function Loading({ text }: { text: string }) {
  return (
    <p className="flex items-center gap-2 text-sm text-slate-600">
      <Spinner /> {text}
    </p>
  );
}

// --- knowledge search ---------------------------------------------------------------------------------

function KnowledgeSearch({ brandId }: { brandId: string }) {
  const [text, setText] = useState("");
  const [asked, setAsked] = useState("");
  const search = useQuery({
    queryKey: ["brands", brandId, "knowledge", asked],
    queryFn: () => brandApi.search(brandId, asked),
    enabled: asked !== "",
  });
  return (
    <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
      <h3 className="text-base font-semibold text-slate-900">Search the sources</h3>
      <p className="mt-0.5 text-sm text-slate-600">What the agent can look up when it writes a post.</p>
      <form
        className="mt-3 flex min-w-0 gap-2"
        role="search"
        onSubmit={(event) => {
          event.preventDefault();
          setAsked(text.trim());
        }}
      >
        <label htmlFor="kb-search-input" className="sr-only">
          Search the sources
        </label>
        <TextInput id="kb-search-input" type="search" data-testid="kb-search-input" value={text} placeholder="pricing, tone of voice, a product name…" onChange={(event) => setText(event.target.value)} />
        <Button type="submit" variant="secondary" className="shrink-0" data-testid="kb-search-submit" loading={search.isFetching} disabled={!text.trim()}>
          Search
        </Button>
      </form>
      {asked === "" ? null : search.isPending ? (
        <div className="mt-3">
          <Loading text="Searching…" />
        </div>
      ) : search.isError ? (
        <div className="mt-3">
          <ErrorNote error={search.error} onRetry={() => void search.refetch()} />
        </div>
      ) : (
        <ul data-testid="kb-search-results" data-count={search.data.items.length} className="mt-3 min-w-0 space-y-2">
          {search.data.items.length === 0 ? <li className="text-sm text-slate-600">Nothing in the sources matches “{asked}”.</li> : null}
          {search.data.items.map((hit, index) => (
            <li key={`${hit.source_id}-${index}`} data-testid="kb-search-hit" className="min-w-0 rounded-md border border-slate-200 bg-slate-50 p-2">
              <p className="break-words text-xs font-semibold text-slate-700">{hit.title}</p>
              <p className="mt-0.5 line-clamp-4 whitespace-pre-line break-words text-sm text-slate-800">{hit.text}</p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

// --- sources tab: refresh and the proposal diff -------------------------------------------------------

function SourcesTab({ brand }: { brand: BrandDetail }) {
  const { can } = useSession();
  const client = useQueryClient();
  const toast = useToast();
  const sources = useSources(brand.id);
  const sourceTitle = useSourceTitles(brand.id);
  const [jobId, setJobId] = useState<string | null>(null);
  const [fresh, setFresh] = useState<Proposal | null>(null);
  const [dismissed, setDismissed] = useState<string | null>(null);

  // A proposal left open earlier (GET /proposals/{id}) is shown again until it is saved or discarded.
  const pendingId = !jobId && !fresh && brand.pending_proposal_id !== dismissed ? brand.pending_proposal_id : null;
  const pending = useQuery({
    queryKey: keys.proposal(brand.id, pendingId ?? ""),
    queryFn: () => brandApi.proposal(brand.id, pendingId as string),
    enabled: Boolean(pendingId) && brand.version !== null,
    staleTime: Infinity,
  });
  const proposal = fresh ?? (pending.data?.status === "ready" ? pending.data : null);

  const save = useMutation({
    mutationFn: (body: SaveVersionRequest) => brandApi.saveVersion(brand.id, body),
    onSuccess: (saved) => {
      client.setQueryData(keys.brand(saved.id), saved);
      void client.invalidateQueries({ queryKey: keys.brands });
      toast.show("Brand saved", "success");
    },
  });
  const discard = useMutation({
    mutationFn: (proposalId: string) => brandApi.discardProposal(brand.id, proposalId),
    onSuccess: (_result, proposalId) => {
      setDismissed(proposalId);
      setFresh(null);
      setJobId(null);
      void client.invalidateQueries({ queryKey: keys.brands });
      toast.show("Proposal discarded", "info");
    },
    onError: (error) => toast.show(describeError(error).message, "error"),
  });
  const usable = usableSources(sources.data?.items);

  return (
    <div className="min-w-0 space-y-4">
      <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
        <h3 className="text-base font-semibold text-slate-900">Refresh from sources</h3>
        {brand.version === null ? (
          <p className="mt-1 text-sm text-slate-600">
            This brand has no saved version yet.{" "}
            <Link to={`/setup/${brand.id}`} className="font-medium text-indigo-700 hover:underline">
              Finish the setup
            </Link>{" "}
            to extract and save it.
          </p>
        ) : (
          <>
            <p className="mb-3 mt-0.5 text-sm text-slate-600">Reads the sources again and shows what changed against the current version. Nothing is saved until you say so.</p>
            <ExtractPanel
              brandId={brand.id}
              jobId={jobId}
              onJobId={(next) => {
                setJobId(next);
                if (next === null) setFresh(null);
              }}
              onProposal={setFresh}
              startLabel="Refresh from sources"
              blocked={sources.isPending || usable > 0 ? undefined : "There is no source that can be read. Add one below first."}
              sourceTitle={sourceTitle}
            />
          </>
        )}
      </section>
      {pending.isFetching ? <Loading text="Loading the open proposal…" /> : null}
      {proposal ? (
        <ProposalDiff proposal={proposal} canSave={can("admin")} saving={save.isPending} error={save.error} onSave={(body) => save.mutate(body)} onDiscard={() => discard.mutate(proposal.id)} discarding={discard.isPending} />
      ) : null}
      <SourcesPanel brandId={brand.id} />
      <KnowledgeSearch brandId={brand.id} />
    </div>
  );
}

// --- versions tab -------------------------------------------------------------------------------------

function VersionView({ brandId, version, sourceTitle, onClose }: { brandId: string; version: BrandVersionSummary; sourceTitle: (id: string | undefined) => string; onClose: () => void }) {
  const detail = useQuery({ queryKey: [...keys.brandVersions(brandId), version.id], queryFn: () => brandApi.version(brandId, version.id), staleTime: Infinity });
  return (
    <section data-testid="version-view" className="min-w-0 space-y-4 rounded-lg border border-slate-200 bg-slate-50 p-3 sm:p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-base font-semibold text-slate-900">Version {version.number}</h3>
        <Button variant="secondary" size="sm" onClick={onClose}>
          Close
        </Button>
      </div>
      {detail.isPending ? (
        <Loading text="Loading the version…" />
      ) : detail.isError ? (
        <ErrorNote error={detail.error} onRetry={() => void detail.refetch()} />
      ) : (
        <VersionContent draft={makeDraft(detail.data.profile, detail.data.design_system, detail.data.provenance, "version")} sourceTitle={sourceTitle} />
      )}
    </section>
  );
}

function VersionContent({ draft, sourceTitle }: { draft: Draft; sourceTitle: (id: string | undefined) => string }) {
  return (
    <div className="min-w-0 space-y-4">
      <ProfileEditor draft={draft} disabled sourceTitle={sourceTitle} onChange={() => undefined} />
      <DesignEditor draft={draft} disabled sourceTitle={sourceTitle} familySuggestions={[]} onChange={() => undefined} />
    </div>
  );
}

function VersionsTab({ brand }: { brand: BrandDetail }) {
  const { can } = useSession();
  const client = useQueryClient();
  const toast = useToast();
  const versions = useVersions(brand.id);
  const sourceTitle = useSourceTitles(brand.id);
  const [viewing, setViewing] = useState<BrandVersionSummary | null>(null);
  const [restoring, setRestoring] = useState<BrandVersionSummary | null>(null);
  const restore = useMutation({
    mutationFn: (version: BrandVersionSummary) => brandApi.restore(brand.id, version.id),
    onSuccess: (saved, version) => {
      client.setQueryData(keys.brand(saved.id), saved);
      void client.invalidateQueries({ queryKey: keys.brands });
      toast.show(`Version ${version.number} restored as version ${saved.version ?? ""}`.trim(), "success");
    },
    onError: (error) => toast.show(describeError(error).message, "error"),
    onSettled: () => setRestoring(null),
  });

  if (versions.isPending) return <Loading text="Loading the versions…" />;
  if (versions.isError) return <ErrorNote error={versions.error} onRetry={() => void versions.refetch()} />;
  if (versions.data.items.length === 0) {
    return (
      <EmptyState
        testId="versions-empty"
        title="No version yet"
        text="A version is created each time the brand is saved."
        action={
          <Link to={`/setup/${brand.id}`} className="rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700">
            Continue the setup
          </Link>
        }
      />
    );
  }
  return (
    <div className="min-w-0 space-y-4">
      <ul data-testid="version-list" className="min-w-0 divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white">
        {versions.data.items.map((version) => (
          <li key={version.id} data-testid="version-item" data-number={version.number} className="flex min-w-0 flex-wrap items-center justify-between gap-2 px-3 py-2.5">
            <div className="min-w-0">
              <p className="text-sm font-semibold text-slate-900">
                Version {version.number} {version.current ? <Badge tone="success">Current</Badge> : null}
              </p>
              <p className="break-words text-sm text-slate-700">{version.note || "No note"}</p>
              <p className="break-words text-xs text-slate-500">
                {version.created_by} · {formatWhen(version.created_at)}
              </p>
            </div>
            <div className="flex shrink-0 gap-2">
              <Button variant="secondary" size="sm" data-testid="version-view-button" onClick={() => setViewing(version)}>
                View
              </Button>
              {can("admin") && !version.current ? (
                <Button variant="secondary" size="sm" data-testid="version-restore" onClick={() => setRestoring(version)}>
                  Restore
                </Button>
              ) : null}
            </div>
          </li>
        ))}
      </ul>
      {viewing ? <VersionView key={viewing.id} brandId={brand.id} version={viewing} sourceTitle={sourceTitle} onClose={() => setViewing(null)} /> : null}
      <ConfirmDialog open={restoring !== null} title={`Restore version ${restoring?.number ?? ""}?`} confirmLabel="Restore" busy={restore.isPending} onConfirm={() => restoring && restore.mutate(restoring)} onCancel={() => setRestoring(null)}>
        A new version is created with the content of version {restoring?.number}. The versions in between are kept.
      </ConfirmDialog>
    </div>
  );
}

// --- the page: Brand settings ---------------------------------------------------------------------------

type SectionKey = "import" | "voice" | "colours" | "fonts" | "logos" | "layout" | "rules" | "motion" | "versions" | "notes";
const SECTIONS: { key: SectionKey; label: string; hint: string }[] = [
  { key: "import", label: "Import and sources", hint: "Where the brand comes from. Add a Figma file, a document or your website, then refresh." },
  { key: "voice", label: "Voice and profile", hint: "How the brand sounds, who it talks to and what it posts about." },
  { key: "colours", label: "Colours", hint: "The palette and which colour plays which role in each look." },
  { key: "fonts", label: "Fonts", hint: "The font families and how each kind of text is set." },
  { key: "logos", label: "Logos", hint: "One logo for light grounds and one for dark grounds." },
  { key: "layout", label: "Layout and sizes", hint: "Image sizes, margins, the parts of an image and the allowed visuals." },
  { key: "rules", label: "Rules and checks", hint: "Rules for the words on an image and the brand checks every image must pass." },
  { key: "motion", label: "Motion", hint: "How the brand moves in every video. Open a video's editor to see it play." },
  { key: "versions", label: "Versions", hint: "Every save is a version you can look at or restore." },
  { key: "notes", label: "Learned notes", hint: "What the agent learned from approvals and edits." },
];
/** Links from before Phase 3 (`?tab=`) still land on the right section. */
const LEGACY: Record<string, SectionKey> = { profile: "voice", design: "colours", sources: "import", fonts: "fonts", versions: "versions" };
const DESIGN_ONLY: Partial<Record<SectionKey, DesignSectionKey[]>> = {
  colours: ["colours", "modes"],
  fonts: ["type"],
  layout: ["sizes", "margins", "anatomy", "visuals"],
  rules: ["copy", "checks", "unmapped"],
  motion: ["motion"],
};
const EDITABLE = new Set<SectionKey>(["voice", "colours", "fonts", "layout", "rules", "motion"]);

function BrandBody({ brand }: { brand: BrandDetail }) {
  const { can } = useSession();
  const client = useQueryClient();
  const toast = useToast();
  const sourceTitle = useSourceTitles(brand.id);
  const [params, setParams] = useSearchParams();
  const requested = params.get("section") ?? params.get("tab") ?? "";
  const section: SectionKey = SECTIONS.some((item) => item.key === requested) ? (requested as SectionKey) : (LEGACY[requested] ?? (brand.version === null ? "import" : "voice"));
  const admin = can("admin");
  const canCheck = can("editor");

  const [draft, setDraft] = useState<Draft | null>(() => (brand.profile && brand.design_system ? makeDraft(brand.profile, brand.design_system, brand.provenance, "version") : null));
  const [note, setNote] = useState("");
  const changed = draft ? draftChanged(draft) : false;
  const validation = useDesignValidation(brand.id, draft?.design, canCheck && changed);

  const save = useMutation({
    mutationFn: (current: Draft) =>
      brandApi.saveVersion(brand.id, {
        profile: cleanProfile(current.profile),
        design_system: cleanDesign(current.design),
        provenance: current.provenance,
        ...(note.trim() ? { note: note.trim() } : {}),
      }),
    onSuccess: (saved) => {
      // The page is keyed by the version: the new version remounts it with a fresh draft.
      client.setQueryData(keys.brand(saved.id), saved);
      void client.invalidateQueries({ queryKey: keys.brands });
      toast.show("Brand saved", "success");
    },
  });
  const discard = () => {
    if (brand.profile && brand.design_system) setDraft(makeDraft(brand.profile, brand.design_system, brand.provenance, "version"));
    save.reset();
  };
  const go = (key: SectionKey) => setParams({ section: key }, { replace: true });
  const info = SECTIONS.find((item) => item.key === section) ?? { key: section, label: "", hint: "" };

  const noVersion = (
    <EmptyState
      testId="brand-no-version"
      title="Nothing is saved for this brand yet"
      text="Import it from a Figma file, a document or your website, or start with defaults and edit it here."
      action={
        <Link to="/setup" data-testid="brand-continue-setup" className="rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700">
          Import the brand
        </Link>
      }
    />
  );

  let body: ReactNode = null;
  if (section === "import") body = <SourcesTab brand={brand} />;
  else if (section === "versions") body = <VersionsTab brand={brand} />;
  else if (section === "notes") body = <BrandMemory brand={brand} />;
  else if (!draft) body = noVersion;
  else if (section === "voice") body = <ProfileEditor draft={draft} disabled={!admin} sourceTitle={sourceTitle} onChange={(profile) => setDraft({ ...draft, profile })} />;
  else if (section === "logos")
    body = (
      <div className="grid min-w-0 gap-4 xl:grid-cols-[minmax(0,1fr)_24rem] xl:items-start">
        <FontsLogos brand={brand} design={brand.design_system} part="logos" />
        {canCheck ? <PreviewPanel brandId={brand.id} design={draft.design} live /> : null}
      </div>
    );
  else
    body = (
      <div className="min-w-0 space-y-4">
        <DesignPane brand={brand} draft={draft} disabled={!admin} canCheck={canCheck} sourceTitle={sourceTitle} only={DESIGN_ONLY[section]} live onChange={(design) => setDraft({ ...draft, design })} />
        {section === "fonts" ? <FontsLogos brand={brand} design={brand.design_system} part="fonts" /> : null}
      </div>
    );

  return (
    <div data-testid="brand-page" className="mx-auto min-w-0 max-w-6xl space-y-4">
      <header className="flex min-w-0 flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <p className="text-sm font-medium text-slate-500">Brand settings</p>
          <div className="flex min-w-0 flex-wrap items-center gap-2">
            <h1 className="min-w-0 break-words text-xl font-semibold text-slate-900" data-testid="brand-title">
              {brand.name}
            </h1>
            <Badge tone={brand.version === null ? "warning" : "info"} data-testid="brand-version">
              {brand.version === null ? "No version yet" : `Version ${brand.version}`}
            </Badge>
            <Badge tone={brand.readiness.ready ? "success" : "warning"} data-testid="brand-readiness">
              {brand.readiness.ready ? "Ready for posts" : "Not ready for posts"}
            </Badge>
          </div>
        </div>
        {brand.version === null ? (
          <Link to="/setup" data-testid="brand-primary" className="shrink-0 rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700">
            Import the brand
          </Link>
        ) : (
          <Button data-testid="brand-primary" className="shrink-0" variant={section === "import" ? "secondary" : "primary"} onClick={() => go("import")}>
            Refresh from a source
          </Button>
        )}
      </header>
      {brand.readiness.ready ? null : (
        <details className="min-w-0 rounded-md border border-amber-200 bg-amber-50 p-2 text-sm" open={brand.version !== null}>
          <summary className="cursor-pointer font-medium text-amber-900">What is missing</summary>
          <div className="mt-2">
            <ReadinessList readiness={brand.readiness} />
          </div>
        </details>
      )}

      <div className="grid min-w-0 gap-4 lg:grid-cols-[12rem_minmax(0,1fr)] lg:items-start">
        <nav aria-label="Brand settings sections" className="flex min-w-0 flex-wrap gap-1 lg:sticky lg:top-16 lg:flex-col">
          {SECTIONS.map((item) => (
            <button
              key={item.key}
              type="button"
              data-testid={`brand-tab-${item.key}`}
              aria-current={item.key === section ? "page" : undefined}
              onClick={() => go(item.key)}
              className={`rounded-md px-3 py-1.5 text-left text-sm font-medium ${item.key === section ? "bg-indigo-50 text-indigo-700" : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"}`}
            >
              {item.label}
            </button>
          ))}
        </nav>
        <div className="min-w-0 space-y-4" data-testid={`brand-panel-${section}`}>
          <div className="min-w-0">
            <h2 className="text-lg font-semibold text-slate-900">{info.label}</h2>
            <p className="text-sm text-slate-600">
              {info.hint} {EDITABLE.has(section) ? (admin ? "Edit any field; the preview follows, and nothing is saved until you choose Save." : "Only admins change a brand.") : ""}
            </p>
          </div>
          {body}
        </div>
      </div>

      {draft && changed ? (
        <div data-testid="brand-save-bar" className="sticky bottom-0 z-20 -mx-3 min-w-0 border-t border-slate-200 bg-white/95 px-3 py-3 shadow-[0_-4px_12px_rgba(15,23,42,0.06)] backdrop-blur sm:-mx-6 sm:px-6">
          <SaveForm note={note} onNote={setNote} onSave={() => save.mutate(draft)} saving={save.isPending} error={save.error} canSave={admin} readiness={validation.readiness} label="Save changes" draft={draft}>
            <Button variant="secondary" data-testid="brand-edit-cancel" onClick={discard}>
              Discard changes
            </Button>
          </SaveForm>
        </div>
      ) : null}
    </div>
  );
}

export default function BrandPage() {
  const { id } = useParams();
  const brand = useBrand(id);
  if (brand.isPending) return <Loading text="Loading the brand…" />;
  if (brand.isError) {
    return (
      <div className="mx-auto max-w-xl" data-testid="brand-error">
        <ErrorNote error={brand.error} onRetry={() => void brand.refetch()} />
      </div>
    );
  }
  return <BrandBody key={`${brand.data.id}:${brand.data.version_id ?? "none"}`} brand={brand.data} />;
}
