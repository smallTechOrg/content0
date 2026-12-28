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
import { setCurrentBrandId, useMaking, useSession } from "../../app/session";
import type { ConnState } from "../../api/types";
import { Badge, Button, ErrorNote, Field, fullLink, TextArea, TextInput, useToast } from "../../ui";
import { brandApi, useSourceTitles } from "../brands/api";
import { ExtractPanel } from "../brands/ExtractPanel";
import { defaultProfile, words } from "../brands/model";
import { PreviewPanel } from "../brands/PreviewPanel";

type SourceTab = "figma" | "google" | "website" | "upload" | "paste";
type SourceCard = { key: SourceTab; label: string; text: string; target?: "figma" | "google" };
const SOURCE_CARDS: SourceCard[] = [
  { key: "figma", label: "Figma file", text: "Colours, text styles, logos and frames from your design file.", target: "figma" },
  { key: "google", label: "Google Doc or Drive", text: "Brand guidelines or a strategy document.", target: "google" },
  { key: "website", label: "Website", text: "Your site's words, colours and fonts." },
  { key: "upload", label: "Upload a file", text: "A guidelines PDF, TXT or MD." },
  { key: "paste", label: "Paste text", text: "An about page or a few lines on how you sound." },
];

function looksLikeFigma(text: string): boolean {
  return /^https:\/\/([\w-]+\.)?figma\.com\/(file|design|board|proto)\/[A-Za-z0-9]+/i.test(fullLink(text));
}

function looksLikeGoogle(text: string): boolean {
  return /^https:\/\/(docs|drive)\.google\.com\//i.test(fullLink(text));
}

function looksLikeLink(text: string): boolean {
  return /^https?:\/\/\S+\.\S+/i.test(fullLink(text));
}

const starterQuery = { queryKey: ["design-system", "starter"], queryFn: brandApi.starter, staleTime: Infinity };

export function QuickStart() {
  const { can, session } = useSession();
  const making = useMaking();
  const navigate = useNavigate();
  const client = useQueryClient();
  const toast = useToast();
  const [name, setName] = useState("");
  const conn = (target: "figma" | "google" | undefined): ConnState | undefined => (target ? session?.connections[target] : undefined);
  const [tab, setTab] = useState<SourceTab>(() =>
    session?.connections.figma.state === "connected" ? "figma" : session?.connections.google.state === "connected" ? "google" : "website",
  );
  const [link, setLink] = useState("");
  const [url, setUrl] = useState("");
  const [text, setText] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [phase, setPhase] = useState("");
  // A brand made by a try that stopped later (the source could not be read) is reused by the next try.
  const made = useRef<{ name: string; brand: BrandDetail } | null>(null);
  const trimmed = name.trim();
  const editor = can("editor");
  const admin = can("admin");

  const card: SourceCard = SOURCE_CARDS.find((item) => item.key === tab) ?? { key: "website", label: "Website", text: "" };
  const cardState = conn(card.target);
  const connected = !card.target || cardState?.state === "connected";
  const sourceReady =
    tab === "figma" ? looksLikeFigma(link) : tab === "google" ? looksLikeGoogle(link) : tab === "website" ? looksLikeLink(url) : tab === "upload" ? file !== null : text.trim().length > 0;
  const missing = !trimmed
    ? "Give the brand a name."
    : !connected
      ? `${card.label} needs a Zer0 connection first, or pick another source.`
      : !sourceReady
        ? tab === "figma"
          ? "Paste the link of your Figma file (https://www.figma.com/design/…)."
          : tab === "google"
            ? "Paste the link of the Google Doc or Drive file."
            : tab === "website"
              ? "Write the address of your website, starting with https://"
              : tab === "upload"
                ? "Choose a document to upload."
                : "Paste some text about your brand."
        : "";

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
      if (tab === "figma") source = await brandApi.addSource(created.id, { kind: "figma", url: fullLink(link) });
      else if (tab === "google") source = await brandApi.addSource(created.id, { kind: "google_doc", url: fullLink(link) });
      else if (tab === "website") source = await brandApi.addSource(created.id, { kind: "website", url: fullLink(url) });
      else if (tab === "upload" && file) source = await brandApi.uploadSource(created.id, file);
      else source = await brandApi.addSource(created.id, { kind: "paste", title: "About the brand", text });
      if (source.status === "failed" || source.status === "needs_connection") {
        throw new ApiError(422, "source_unreadable", `Your source could not be read${source.error ? `: ${source.error}` : "."}`, "Try another link, upload a document, or paste the text instead.");
      }
      setPhase("Reading your source…");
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
      navigate(making ? `/brands/${saved.id}` : "/calendar");
    },
    onSettled: () => setPhase(""),
  });

  const busy = build.isPending || defaults.isPending;
  const error = build.error ?? defaults.error;

  // Voice, colours and fonts only matter to posts made here: while that is switched off, a name is enough (A239).
  if (!making) {
    return (
      <div data-testid="quickstart" className="mx-auto min-w-0 max-w-xl space-y-5">
        <div className="min-w-0">
          <h1 className="text-xl font-semibold text-slate-900">Whose posts are these?</h1>
          <p className="mt-1 text-sm text-slate-600">Name the company or brand. Next you connect its LinkedIn page and see what went out and what goes out next.</p>
        </div>
        <form
          className="min-w-0 space-y-4 rounded-lg border border-slate-200 bg-white p-4"
          onSubmit={(event) => {
            event.preventDefault();
            if (trimmed && admin && !busy) defaults.mutate();
          }}
        >
          <Field label="Name" hint="You can change it later.">
            {(id) => <TextInput id={id} data-testid="quickstart-name" value={name} maxLength={80} autoComplete="off" placeholder="Your company" disabled={busy} onChange={(event) => setName(event.target.value)} />}
          </Field>
          {error ? <ErrorNote error={error} testId="quickstart-error" /> : null}
          {!admin ? <p className="text-sm text-slate-600">An admin of your organisation sets this up.</p> : null}
          <Button type="submit" data-testid="quickstart-defaults" loading={defaults.isPending} disabled={!trimmed || !admin || busy}>
            Continue
          </Button>
        </form>
      </div>
    );
  }

  return (
    <div data-testid="quickstart" className="mx-auto min-w-0 max-w-3xl space-y-5">
      <div className="min-w-0">
        <p className="text-sm font-medium text-slate-500">Set up a brand</p>
        <h1 className="mt-0.5 text-xl font-semibold text-slate-900">Import your brand</h1>
        <p className="mt-1 max-w-prose text-sm text-slate-600">Point us at your design file, guidelines or website. The agent reads it and proposes your voice, colours, fonts and logos; you look it over and save. Anything it cannot find starts from sensible defaults.</p>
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

        <fieldset className="min-w-0">
          <legend className="text-sm font-medium text-slate-800">Where should we read your brand from?</legend>
          <p className="mt-0.5 text-sm text-slate-600">One source is enough. You can add more and edit everything later in Brand settings.</p>
          <div className="mt-3 grid min-w-0 gap-2 sm:grid-cols-2 lg:grid-cols-3" role="radiogroup" aria-label="Kinds of source">
            {SOURCE_CARDS.map((item) => {
              const state = conn(item.target);
              const active = tab === item.key;
              return (
                <button
                  key={item.key}
                  type="button"
                  role="radio"
                  aria-checked={active}
                  data-testid={`quickstart-tab-${item.key}`}
                  data-state={item.target ? (state?.state ?? "not_connected") : "ready"}
                  disabled={busy}
                  onClick={() => setTab(item.key)}
                  className={`min-w-0 rounded-lg border p-3 text-left transition ${active ? "border-indigo-600 bg-indigo-50 ring-1 ring-indigo-600" : "border-slate-200 bg-white hover:border-slate-400"}`}
                >
                  <span className="flex flex-wrap items-center justify-between gap-1">
                    <span className="text-sm font-semibold text-slate-900">{item.label}</span>
                    {item.target ? <Badge tone={state?.state === "connected" ? "success" : "neutral"}>{state?.state === "connected" ? "Connected" : "Through Zer0"}</Badge> : null}
                  </span>
                  <span className="mt-1 block text-xs text-slate-600">{item.text}</span>
                </button>
              );
            })}
          </div>
          <div className="mt-4 min-w-0">
            {card.target && !connected ? (
              <div data-testid="quickstart-needs-connection" className="min-w-0 rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
                <p className="font-medium">{card.target === "figma" ? "Figma" : "Google Drive"} is not connected for this workspace.</p>
                <p className="mt-0.5">{cardState?.reason || "Connections come through Zer0."}</p>
                <p className="mt-2 flex flex-wrap gap-x-3 gap-y-1">
                  {cardState?.action_url ? (
                    <a href={cardState.action_url} target="_blank" rel="noreferrer" data-testid="quickstart-connect" className="font-medium text-indigo-700 underline">
                      Connect through Zer0
                    </a>
                  ) : null}
                  <button type="button" className="font-medium text-indigo-700 underline" onClick={() => setTab("upload")}>
                    Upload a file instead
                  </button>
                  <button type="button" className="font-medium text-indigo-700 underline" onClick={() => setTab("paste")}>
                    Paste text instead
                  </button>
                </p>
              </div>
            ) : null}
            {card.target && connected ? (
              <Field label={tab === "figma" ? "Figma file link" : "Google Doc or Drive link"} hint={tab === "figma" ? "We read colour and text styles, variables, logos and frames." : "Docs, PDFs and text files in Drive can be read."}>
                {(id) => <TextInput id={id} type="url" inputMode="url" data-testid="quickstart-link" value={link} placeholder={tab === "figma" ? "https://www.figma.com/design/…" : "https://docs.google.com/document/d/…"} disabled={busy} onChange={(event) => setLink(event.target.value)} />}
              </Field>
            ) : null}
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
        </fieldset>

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

      <p className="text-xs text-slate-500">
        Prefer to fill in every field yourself? Start with defaults, then open Brand settings. The{" "}
        <Link to="/setup?advanced=1" data-testid="setup-advanced" className="text-indigo-700 hover:underline">
          step-by-step setup
        </Link>{" "}
        is still there too.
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
