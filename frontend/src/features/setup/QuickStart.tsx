// The quick start (spec/ui.md › Setup wizard): one screen with the brand name and one source (a website, an
// uploaded document or pasted text). "Build my brand" creates the brand, adds the source, runs the extraction
// with live steps and lands on one review screen (QuickReview: profile, palette and fonts, a sample image) with
// "Save". "Start with defaults" saves the starter design system as version 1 in one click. The 7-step wizard
// stays behind "Advanced setup".
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link, useNavigate } from "react-router";

import { ApiError } from "../../api/client";
import type { BrandDetail, Proposal, Source } from "../../api/types";
import { keys } from "../../app/query";
import { setCurrentBrandId, useSession } from "../../app/session";
import { Badge, Button, ErrorNote, Field, Tabs, TextArea, TextInput, useToast } from "../../ui";
import type { TabItem } from "../../ui";
import { brandApi, useSourceTitles } from "../brands/api";
import { ExtractPanel } from "../brands/ExtractPanel";
import { defaultProfile, words } from "../brands/model";
import { PreviewPanel } from "../brands/PreviewPanel";

type SourceTab = "website" | "upload" | "paste";
const SOURCE_TABS: TabItem<SourceTab>[] = [
  { key: "website", label: "Website" },
  { key: "upload", label: "Upload" },
  { key: "paste", label: "Paste" },
];

function looksLikeLink(text: string): boolean {
  return /^https?:\/\/\S+\.\S+/i.test(text.trim());
}

const starterQuery = { queryKey: ["design-system", "starter"], queryFn: brandApi.starter, staleTime: Infinity };

export function QuickStart() {
  const { can } = useSession();
  const navigate = useNavigate();
  const client = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState("");
  const [tab, setTab] = useState<SourceTab>("website");
  const [url, setUrl] = useState("");
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [phase, setPhase] = useState("");
  // A brand made by a try that stopped later (the source could not be read) is reused by the next try.
  const made = useRef<{ name: string; brand: BrandDetail } | null>(null);
  const trimmed = name.trim();
  const editor = can("editor");
  const admin = can("admin");

  const sourceReady = tab === "website" ? looksLikeLink(url) : tab === "upload" ? file !== null : text.trim().length > 0;
  const missing = !trimmed ? "Give the brand a name." : !sourceReady ? (tab === "website" ? "Write the address of your website, starting with https://" : tab === "upload" ? "Choose a document to upload." : "Paste some text about your brand.") : "";

  async function brand(): Promise<BrandDetail> {
    if (made.current && made.current.name === trimmed) return made.current.brand;
    setPhase("Creating the brand…");
    const created = await brandApi.create(trimmed);
    made.current = { name: trimmed, brand: created };
    setCurrentBrandId(created.id);
    void client.invalidateQueries({ queryKey: keys.brands });
    return created;
  }

  const build = useMutation({
    mutationFn: async () => {
      const created = await brand();
      setPhase("Adding your source…");
      let source: Source;
      if (tab === "website") source = await brandApi.addSource(created.id, { kind: "website", url: url.trim() });
      else if (tab === "upload" && file) source = await brandApi.uploadSource(created.id, file);
      else source = await brandApi.addSource(created.id, { kind: "paste", title: "About the brand", text });
      if (source.status === "failed" || source.status === "needs_connection") {
        throw new ApiError(422, "source_unreadable", `Your source could not be read${source.error ? `: ${source.error}` : "."}`, "Try another address, upload a document, or paste the text instead.");
      }
      setPhase("Starting the extraction…");
      const started = await brandApi.extract(created.id);
      return { brand: created, jobId: started.job_id };
    },
    onSuccess: ({ brand: created, jobId }) => navigate(`/setup/${created.id}?quick=1&job=${encodeURIComponent(jobId)}`),
    onSettled: () => setPhase(""),
  });

  const defaults = useMutation({
    mutationFn: async () => {
      const created = await brand();
      setPhase("Saving the starter design system…");
      const starter = await client.fetchQuery(starterQuery);
      return brandApi.saveVersion(created.id, { profile: defaultProfile(created.name), design_system: starter.design_system, note: "Started with defaults" });
    },
    onSuccess: (saved) => {
      client.setQueryData(keys.brand(saved.id), saved);
      void client.invalidateQueries({ queryKey: keys.brands });
      toast.show("Brand saved", "success");
      navigate(`/brands/${saved.id}`);
    },
    onSettled: () => setPhase(""),
  });

  const busy = build.isPending || defaults.isPending;
  const error = build.error ?? defaults.error;

  return (
    <div data-testid="quickstart" className="mx-auto min-w-0 max-w-2xl space-y-5">
      <div className="min-w-0">
        <p className="text-sm font-medium text-slate-500">Set up a brand</p>
        <h1 className="mt-0.5 text-xl font-semibold text-slate-900">Quick start</h1>
        <p className="mt-1 max-w-prose text-sm text-slate-600">Name your brand and point us at one thing that describes it. The agent reads it and proposes your voice, colours and fonts; you look it over and save. Anything it cannot find starts from sensible defaults.</p>
      </div>

      <form
        className="min-w-0 space-y-5 rounded-lg border border-slate-200 bg-white p-4"
        onSubmit={(event) => {
          event.preventDefault();
          if (!missing && editor && !busy) build.mutate();
        }}
      >
        <Field label="Brand name" hint="1 to 80 characters. You can change it later.">
          {(id) => <TextInput id={id} data-testid="quickstart-name" value={name} maxLength={80} autoComplete="off" placeholder="Your brand" disabled={busy} onChange={(event) => setName(event.target.value)} />}
        </Field>

        <div className="min-w-0">
          <p className="text-sm font-medium text-slate-800">Add a source</p>
          <p className="mt-0.5 text-sm text-slate-600">Your website, brand guidelines or an about page. One is enough; you can add more later.</p>
          <div className="mt-2 min-w-0">
            <Tabs tabs={SOURCE_TABS} active={tab} onChange={setTab} testIdPrefix="quickstart-tab" label="Kinds of source" />
            <div className="mt-3 min-w-0">
              {tab === "website" ? (
                <Field label="Website address" hint="The start page and up to 8 more pages of the same site are read." error={url && !looksLikeLink(url) ? "Write the full address, starting with https://" : undefined}>
                  {(id) => <TextInput id={id} type="url" inputMode="url" data-testid="quickstart-url" value={url} placeholder="https://example.com" disabled={busy} onChange={(event) => setUrl(event.target.value)} />}
                </Field>
              ) : null}
              {tab === "upload" ? (
                <Field label="A document" hint="PDF, TXT or MD, up to 20 MB.">
                  {(id) => (
                    <input
                      id={id}
                      type="file"
                      accept=".pdf,.txt,.md,application/pdf,text/plain,text/markdown"
                      data-testid="quickstart-file"
                      disabled={busy}
                      className="block w-full min-w-0 max-w-full text-sm text-slate-700 file:mr-3 file:rounded-md file:border file:border-slate-300 file:bg-white file:px-3 file:py-1.5 file:text-sm file:font-medium"
                      onChange={(event) => setFile(event.target.files?.[0] ?? null)}
                    />
                  )}
                </Field>
              ) : null}
              {tab === "paste" ? (
                <Field label="Text" hint="Paste your guidelines, strategy or about page.">
                  {(id) => <TextArea id={id} data-testid="quickstart-text" rows={7} value={text} disabled={busy} placeholder="Who you are, who you serve, how you sound, your colours and fonts…" onChange={(event) => setText(event.target.value)} />}
                </Field>
              ) : null}
            </div>
          </div>
        </div>

        {error ? <ErrorNote error={error} testId="quickstart-error" /> : null}
        {phase ? (
          <p data-testid="quickstart-phase" className="text-sm text-slate-600">
            {phase}
          </p>
        ) : null}
        {!editor ? <p className="text-sm text-slate-600">Only editors and admins create brands.</p> : null}

        <div className="flex min-w-0 flex-wrap items-center gap-3">
          <Button type="submit" data-testid="quickstart-build" loading={build.isPending} disabled={Boolean(missing) || !editor || busy}>
            Build my brand
          </Button>
          <Button
            type="button"
            variant="secondary"
            data-testid="quickstart-defaults"
            loading={defaults.isPending}
            disabled={!trimmed || !admin || busy}
            title={admin ? "Save a brand with neutral colours and a bundled font now; change anything later." : "Only admins save brands."}
            onClick={() => defaults.mutate()}
          >
            Start with defaults
          </Button>
        </div>
        {missing && trimmed ? <p className="text-xs text-slate-500">{missing}</p> : null}
        {!trimmed ? <p className="text-xs text-slate-500">No material at hand? Name the brand and choose “Start with defaults”: neutral colours, a bundled font and every size, ready for posts.</p> : null}
      </form>

      <p className="text-sm text-slate-600">
        Want to add several sources, edit every field and upload fonts and logos first?{" "}
        <Link to="/setup?advanced=1" data-testid="setup-advanced" className="font-medium text-indigo-700 hover:underline">
          Advanced setup
        </Link>
      </p>
    </div>
  );
}

// --- the review --------------------------------------------------------------------------------------------

function Swatch({ hex, name }: { hex: string; name: string }) {
  return (
    <li data-testid="quick-swatch" className="flex min-w-0 items-center gap-2">
      <span aria-hidden="true" className="h-8 w-8 shrink-0 rounded-md border border-slate-200" style={{ backgroundColor: hex }} />
      <span className="min-w-0 text-sm">
        <span className="block truncate font-medium text-slate-900">{name}</span>
        <span className="block font-mono text-xs text-slate-500">{hex}</span>
      </span>
    </li>
  );
}

function Review({ brand, proposal }: { brand: BrandDetail; proposal: Proposal }) {
  const { can } = useSession();
  const navigate = useNavigate();
  const client = useQueryClient();
  const toast = useToast();
  const profile = proposal.profile;
  const design = proposal.design_system;
  const families = [...new Set(design.fonts.families)];
  const fallback = design.fonts.on_missing === "fallback" ? design.fonts.fallback_family : null;
  const roles = (["headline", "label", "body"] as const).flatMap((role) => {
    const found = design.text_roles[role];
    return found ? [{ role, family: found.family, weight: found.weight }] : [];
  });
  const errors = proposal.issues.filter((issue) => issue.severity === "error").length;

  const save = useMutation({
    mutationFn: () => brandApi.saveVersion(brand.id, { profile, design_system: design, provenance: proposal.provenance, proposal_id: proposal.id }),
    onSuccess: (saved) => {
      client.setQueryData(keys.brand(saved.id), saved);
      void client.invalidateQueries({ queryKey: keys.brands });
      setCurrentBrandId(saved.id);
      toast.show("Brand saved", "success");
      navigate(`/brands/${saved.id}`);
    },
  });

  return (
    <div data-testid="quick-review" className="min-w-0 space-y-4">
      <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4" data-testid="quick-profile">
        <h2 className="text-base font-semibold text-slate-900">Who {profile.name || brand.name} is</h2>
        {profile.tagline ? <p className="mt-1 text-sm font-medium text-slate-700">{profile.tagline}</p> : null}
        <p className="mt-2 max-w-prose whitespace-pre-line break-words text-sm text-slate-700">{profile.summary || "No summary was found. You can write one on the brand page."}</p>
        {profile.voice.description || profile.voice.traits.length ? (
          <div className="mt-3 min-w-0">
            <p className="text-sm font-medium text-slate-800">Voice</p>
            {profile.voice.description ? <p className="mt-0.5 break-words text-sm text-slate-700">{profile.voice.description}</p> : null}
            {profile.voice.traits.length ? (
              <ul className="mt-1.5 flex flex-wrap gap-1.5">
                {profile.voice.traits.map((trait) => (
                  <li key={trait}>
                    <Badge tone="neutral">{trait}</Badge>
                  </li>
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}
        {profile.audience.length ? (
          <div className="mt-3 min-w-0">
            <p className="text-sm font-medium text-slate-800">Audience</p>
            <ul className="mt-0.5 list-disc space-y-0.5 pl-5 text-sm text-slate-700">
              {profile.audience.slice(0, 4).map((item) => (
                <li key={item.name} className="break-words">
                  {item.name}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
        {profile.pillars.length ? (
          <div className="mt-3 min-w-0">
            <p className="text-sm font-medium text-slate-800">Content pillars</p>
            <ul className="mt-0.5 list-disc space-y-0.5 pl-5 text-sm text-slate-700">
              {profile.pillars.slice(0, 5).map((item) => (
                <li key={item.name} className="break-words">
                  {item.name}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </section>

      <div className="grid min-w-0 gap-4 lg:grid-cols-[minmax(0,1fr)_24rem] lg:items-start">
        <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4" data-testid="quick-design">
          <h2 className="text-base font-semibold text-slate-900">How it looks</h2>
          <p className="mt-2 text-sm font-medium text-slate-800">Colours</p>
          <ul className="mt-1.5 grid min-w-0 grid-cols-2 gap-2 sm:grid-cols-3">
            {design.palette.map((color) => (
              <Swatch key={color.token} hex={color.hex} name={color.name} />
            ))}
          </ul>
          <p className="mt-4 text-sm font-medium text-slate-800">Modes</p>
          <ul className="mt-1 flex flex-wrap gap-1.5">
            {Object.entries(design.modes).map(([key, mode]) => (
              <li key={key}>
                <Badge tone="neutral">{mode.label || words(key)}</Badge>
              </li>
            ))}
          </ul>
          <p className="mt-4 text-sm font-medium text-slate-800">Fonts</p>
          <p data-testid="quick-fonts" className="mt-0.5 break-words text-sm text-slate-700">
            {families.join(", ")}
            {fallback ? ` (images use ${fallback} until you upload the font files)` : ""}
          </p>
          <ul className="mt-1 space-y-0.5 text-sm text-slate-600">
            {roles.map((item) => (
              <li key={item.role}>
                {words(item.role)}: {item.family}, weight {item.weight}
              </li>
            ))}
          </ul>
        </section>
        <PreviewPanel brandId={brand.id} design={design} autoRender />
      </div>

      <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
        {errors > 0 ? <p className="mb-2 text-sm text-slate-700">A few values need a look before this can be saved. Open the advanced setup to finish them.</p> : null}
        {save.isError ? (
          <div className="mb-2">
            <ErrorNote error={save.error} testId="quick-save-error" />
          </div>
        ) : null}
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          <Button data-testid="quick-save" loading={save.isPending} disabled={!can("admin") || errors > 0} onClick={() => save.mutate()}>
            Save
          </Button>
          <Link to={`/setup/${brand.id}`} data-testid="quick-advanced" className="text-sm font-medium text-indigo-700 hover:underline">
            Edit every field in the advanced setup
          </Link>
        </div>
        {can("admin") ? <p className="mt-2 text-xs text-slate-500">Saving makes version 1. Logos and your own font files can be added on the brand page at any time; until then the brand name is drawn as text where the logo goes.</p> : <p className="mt-2 text-sm text-slate-600">Only admins save brands. Ask an admin to save this.</p>}
      </section>
    </div>
  );
}

export function QuickReview({ brand, jobId: initialJob }: { brand: BrandDetail; jobId: string | null }) {
  const [jobId, setJobId] = useState<string | null>(initialJob);
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const sourceTitle = useSourceTitles(brand.id);
  const pending = !jobId && brand.pending_proposal_id;

  return (
    <div data-testid="quickstart-review" className="mx-auto min-w-0 max-w-6xl space-y-5">
      <div className="min-w-0">
        <p className="text-sm font-medium text-slate-500">Quick start</p>
        <h1 className="mt-0.5 break-words text-xl font-semibold text-slate-900">{proposal ? `Review ${brand.name}` : `Building ${brand.name}`}</h1>
        <p className="mt-1 max-w-prose text-sm text-slate-600">{proposal ? "This is what the agent proposes. Nothing is saved until you choose Save; you can change everything later." : "The agent is reading your source. This takes about a minute."}</p>
      </div>
      {!proposal ? (
        <div className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
          <ExtractPanel brandId={brand.id} jobId={jobId} onJobId={setJobId} onProposal={setProposal} startLabel="Build my brand" sourceTitle={sourceTitle} blocked={brand.source_count > 0 ? undefined : "This brand has no source yet. Add one in the advanced setup."} />
          {pending ? (
            <p className="mt-3 text-sm text-slate-600">
              A proposal from an earlier run is waiting.{" "}
              <Link to={`/setup/${brand.id}`} className="font-medium text-indigo-700 hover:underline">
                Open it in the advanced setup
              </Link>
            </p>
          ) : null}
        </div>
      ) : (
        <Review brand={brand} proposal={proposal} />
      )}
    </div>
  );
}
