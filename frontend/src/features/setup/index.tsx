// Brand setup (spec/ui.md › Setup wizard). /setup opens the quick start (one screen: name, one source, "Build
// my brand"; or "Start with defaults"); /setup/:brandId?quick=1 is its review. The 7-step wizard stays behind
// "Advanced setup" (/setup?advanced=1, then /setup/:brandId): name, sources, extract, review the profile, review
// the design system, fonts and logos, save. Nothing is brand truth until a version is saved; until then the
// wizard's work is a draft kept in this browser, so leaving and returning resumes where the person was.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { api } from "../../api/client";
import type { BrandDetail, Proposal } from "../../api/types";
import { keys } from "../../app/query";
import { setCurrentBrandId, useSession } from "../../app/session";
import { Button, ErrorNote, Field, Spinner, TextInput, useToast } from "../../ui";
import { brandApi, useBrand, useDesignValidation, useSources, useSourceTitles, useStarter } from "../brands/api";
import { ExtractPanel } from "../brands/ExtractPanel";
import { FontsLogos, ReadinessList } from "../brands/FontsLogos";
import type { Draft } from "../brands/model";
import { cleanDesign, cleanProfile, defaultDraft, draftChanged, makeDraft, proposalDraft, readStoredDraft, writeStoredDraft } from "../brands/model";
import { ProfileEditor } from "../brands/ProfileEditor";
import { DesignPane, SaveForm } from "../brands/ReviewPanes";
import { SourcesPanel, usableSources } from "../brands/SourcesPanel";
import { QuickReview, QuickStart } from "./QuickStart";

const STEPS = ["Name", "Sources", "Extract", "Profile", "Design system", "Fonts and logos", "Save"] as const;

function Stepper({ current, reachable, onGo }: { current: number; reachable: (step: number) => boolean; onGo: (step: number) => void }) {
  return (
    <nav aria-label="Setup steps" className="min-w-0">
      <ol data-testid="wizard-steps" className="flex min-w-0 flex-wrap gap-1.5">
        {STEPS.map((label, index) => {
          const step = index + 1;
          const active = step === current;
          return (
            <li key={label} className="min-w-0">
              <button
                type="button"
                data-testid={`wizard-step-${step}`}
                data-current={active ? "true" : "false"}
                aria-current={active ? "step" : undefined}
                disabled={!reachable(step)}
                onClick={() => onGo(step)}
                className={`flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-sm font-medium disabled:cursor-not-allowed disabled:text-slate-400 ${
                  active ? "border-indigo-600 bg-indigo-600 text-white" : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50 disabled:hover:bg-white"
                }`}
              >
                <span className={`flex h-5 w-5 items-center justify-center rounded-full text-xs ${active ? "bg-white text-indigo-700" : "bg-slate-100 text-slate-600"}`}>{step}</span>
                <span className={active ? "" : "hidden sm:inline"}>{label}</span>
              </button>
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

function Frame({ current, reachable, onGo, title, intro, children }: { current: number; reachable: (step: number) => boolean; onGo: (step: number) => void; title: string; intro?: string; children: ReactNode }) {
  return (
    <div data-testid="setup-wizard" data-step={current} className="mx-auto min-w-0 max-w-6xl space-y-5">
      <div className="min-w-0">
        <p className="text-sm font-medium text-slate-500">Set up a brand</p>
        <h1 className="mt-0.5 break-words text-xl font-semibold text-slate-900" data-testid="wizard-title">
          {title}
        </h1>
        {intro ? <p className="mt-1 max-w-prose text-sm text-slate-600">{intro}</p> : null}
      </div>
      <Stepper current={current} reachable={reachable} onGo={onGo} />
      <div className="min-w-0">{children}</div>
    </div>
  );
}

function Footer({ onBack, children }: { onBack?: () => void; children?: ReactNode }) {
  return (
    <div className="mt-5 flex min-w-0 flex-wrap items-center justify-between gap-3 border-t border-slate-200 pt-4">
      {onBack ? (
        <Button variant="ghost" data-testid="wizard-back" onClick={onBack}>
          Back
        </Button>
      ) : (
        <span />
      )}
      <div className="flex min-w-0 flex-wrap items-center gap-3">{children}</div>
    </div>
  );
}

// --- step 1 -------------------------------------------------------------------------------------------

function NameStep({ brand, onDone }: { brand?: BrandDetail; onDone: (brand: BrandDetail) => void }) {
  const { can } = useSession();
  const client = useQueryClient();
  const [name, setName] = useState(brand?.name ?? "");
  const trimmed = name.trim();
  const save = useMutation({
    mutationFn: () => (brand ? api.patch<BrandDetail>(`/brands/${encodeURIComponent(brand.id)}`, { name: trimmed }) : brandApi.create(trimmed)),
    onSuccess: (saved) => {
      client.setQueryData(keys.brand(saved.id), saved);
      void client.invalidateQueries({ queryKey: keys.brands });
      onDone(saved);
    },
  });
  const unchanged = Boolean(brand) && trimmed === brand?.name;
  const allowed = brand ? can("admin") : can("editor");
  const submit = () => {
    if (!trimmed) return;
    if (brand && (unchanged || !allowed)) onDone(brand);
    else save.mutate();
  };
  return (
    <form
      className="min-w-0 max-w-xl space-y-4 rounded-lg border border-slate-200 bg-white p-4"
      onSubmit={(event) => {
        event.preventDefault();
        submit();
      }}
    >
      <Field label="Brand name" hint={brand ? "The name is already saved. An admin can change it here." : "1 to 80 characters. You can change it later."}>
        {(id) => <TextInput id={id} data-testid="brand-name" value={name} maxLength={80} autoComplete="off" disabled={brand ? !can("admin") : !allowed} placeholder="Your brand" onChange={(event) => setName(event.target.value)} />}
      </Field>
      {save.isError ? <ErrorNote error={save.error} testId="brand-create-error" /> : null}
      {!brand && !allowed ? <p className="text-sm text-slate-600">Only editors and admins create brands.</p> : null}
      <Button type="submit" data-testid="brand-create" loading={save.isPending} disabled={!trimmed || (!brand && !allowed)}>
        {brand ? (unchanged || !allowed ? "Continue" : "Save the name and continue") : "Create brand"}
      </Button>
    </form>
  );
}

// --- steps 2 to 7 -------------------------------------------------------------------------------------

function initialDraft(brand: BrandDetail): Draft | null {
  if (brand.profile && brand.design_system) return makeDraft(brand.profile, brand.design_system, brand.provenance, "version");
  return null;
}

function WizardBody({ brand }: { brand: BrandDetail }) {
  const { can } = useSession();
  const navigate = useNavigate();
  const client = useQueryClient();
  const toast = useToast();
  const sources = useSources(brand.id);
  const sourceTitle = useSourceTitles(brand.id);

  const [stored] = useState(() => readStoredDraft(brand.id));
  const [draft, setDraft] = useState<Draft | null>(() => stored?.draft ?? initialDraft(brand));
  const [jobId, setJobId] = useState<string | null>(stored?.jobId ?? null);
  // Leaving and returning resumes at the first incomplete step.
  const [step, setStep] = useState<number>(() => {
    const first = draft ? 4 : brand.source_count > 0 ? 3 : 2;
    return stored?.step && stored.step >= 1 && stored.step <= 7 && (stored.step <= 3 || draft) ? stored.step : first;
  });
  const [note, setNote] = useState("");

  useEffect(() => {
    writeStoredDraft(brand.id, { draft, step, jobId });
  }, [brand.id, draft, step, jobId]);

  // A proposal that finished while the person was away opens as the draft.
  const pendingId = !draft && !jobId ? brand.pending_proposal_id : null;
  const pending = useQuery({
    queryKey: keys.proposal(brand.id, pendingId ?? ""),
    queryFn: () => brandApi.proposal(brand.id, pendingId as string),
    enabled: Boolean(pendingId),
    staleTime: Infinity,
  });
  useEffect(() => {
    if (pending.data && pending.data.status === "ready") {
      setDraft((current) => current ?? proposalDraft(pending.data));
    }
  }, [pending.data]);

  const canEdit = can("editor");
  const admin = can("admin");
  const starter = useStarter(step === 3 && !draft);
  const validation = useDesignValidation(brand.id, draft?.design, canEdit && step >= 6);
  const readiness = validation.readiness;

  const reachable = (target: number) => target <= 3 || Boolean(draft);
  const go = (target: number) => {
    if (!reachable(target)) return;
    setStep(target);
    window.scrollTo({ top: 0 });
  };
  const byHand = () => {
    if (!draft) {
      if (!starter.data) return;
      setDraft(defaultDraft(brand.name, starter.data.design_system));
    }
    setStep(4);
    window.scrollTo({ top: 0 });
  };
  // A finished extraction becomes the draft, unless the person already has edits: those are only replaced
  // when they say so.
  const takeProposal = (proposal: Proposal) => {
    setDraft((current) => (!current || (current.proposalId !== proposal.id && !draftChanged(current)) ? proposalDraft(proposal) : current));
  };

  const save = useMutation({
    mutationFn: (current: Draft) =>
      brandApi.saveVersion(brand.id, {
        profile: cleanProfile(current.profile),
        design_system: cleanDesign(current.design),
        provenance: current.provenance,
        ...(current.proposalId ? { proposal_id: current.proposalId } : {}),
        ...(note.trim() ? { note: note.trim() } : {}),
      }),
    onSuccess: (saved) => {
      writeStoredDraft(brand.id, null);
      client.setQueryData(keys.brand(saved.id), saved);
      void client.invalidateQueries({ queryKey: keys.brands });
      setCurrentBrandId(saved.id);
      toast.show("Brand saved", "success");
      navigate(`/brands/${saved.id}`);
    },
  });

  const usable = usableSources(sources.data?.items);
  const frame = (title: string, intro: string | undefined, children: ReactNode) => (
    <Frame current={step} reachable={reachable} onGo={go} title={title} intro={intro}>
      {children}
    </Frame>
  );
  const needDraft = (
    <div className="rounded-lg border border-slate-200 bg-white p-4 text-sm text-slate-700">
      <p>Run the extraction or set the brand up by hand first.</p>
      <Button className="mt-3" onClick={() => go(3)}>
        Go to step 3
      </Button>
    </div>
  );

  if (step === 1) {
    return frame(brand.name, "The brand exists. Change its name here, or go on.", <NameStep brand={brand} onDone={() => go(2)} />);
  }

  if (step === 2) {
    return frame(
      `Sources for ${brand.name}`,
      undefined,
      <>
        <SourcesPanel brandId={brand.id} intro="Add what describes your brand: guidelines, strategy, your website." />
        <Footer onBack={() => go(1)}>
          {usable === 0 ? (
            <button type="button" className="text-sm font-medium text-indigo-700 hover:underline" data-testid="sources-skip" onClick={() => go(3)}>
              No material at hand? Set up by hand
            </button>
          ) : null}
          <Button data-testid="sources-next" disabled={usable === 0} onClick={() => go(3)}>
            Next: extract
          </Button>
        </Footer>
        {usable === 0 && !sources.isPending ? <p className="mt-2 text-right text-xs text-slate-500">Add at least one source that can be read to go on.</p> : null}
      </>,
    );
  }

  if (step === 3) {
    return frame(
      "Extract the brand from your sources",
      "The agent reads your sources and proposes a profile and a design system. You review and edit everything before anything is saved.",
      <>
        <div className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
          <ExtractPanel
            brandId={brand.id}
            jobId={jobId}
            onJobId={setJobId}
            onProposal={takeProposal}
            startLabel="Extract from sources"
            blocked={sources.isPending || usable > 0 ? undefined : "There is no source that can be read. Add one in step 2, or set the brand up by hand."}
            sourceTitle={sourceTitle}
            actions={
              <Button variant="secondary" data-testid="extract-skip" loading={!draft && starter.isPending} disabled={!draft && !starter.data} onClick={byHand}>
                {draft ? "Continue with what I have" : "Set up by hand"}
              </Button>
            }
          >
            {(proposal) =>
              draft && draft.proposalId !== proposal.id ? (
                <div className="min-w-0 space-y-2 rounded-md border border-slate-200 bg-slate-50 p-3">
                  <p className="text-sm text-slate-700">You already have edits that are not saved. The proposal does not replace them unless you choose so.</p>
                  <div className="flex flex-wrap gap-2">
                    <Button
                      data-testid="extract-use-proposal"
                      onClick={() => {
                        setDraft(proposalDraft(proposal));
                        go(4);
                      }}
                    >
                      Replace my edits with the proposal
                    </Button>
                    <Button variant="secondary" data-testid="extract-next" onClick={() => go(4)}>
                      Keep my edits
                    </Button>
                  </div>
                </div>
              ) : (
                <Button data-testid="extract-next" onClick={() => go(4)}>
                  Review the profile
                </Button>
              )
            }
          </ExtractPanel>
          {pending.isFetching ? (
            <p className="mt-3 flex items-center gap-2 text-sm text-slate-600">
              <Spinner /> Loading the last proposal…
            </p>
          ) : null}
          {starter.isError ? <ErrorNote error={starter.error} onRetry={() => void starter.refetch()} /> : null}
          <p className="mt-3 text-xs text-slate-500">Setting up by hand starts from a complete starter design system (neutral colours, a bundled font, every size): it can be saved as it is, and every group is marked “Default” until you change it.</p>
        </div>
        <Footer onBack={() => go(2)} />
      </>,
    );
  }

  if (!draft) return frame(STEPS[step - 1] ?? "Setup", undefined, needDraft);

  if (step === 4) {
    return frame(
      "Review the profile",
      "Who the brand is and how it sounds. Each group shows where its values came from.",
      <>
        <ProfileEditor draft={draft} disabled={!canEdit} sourceTitle={sourceTitle} onChange={(profile) => setDraft({ ...draft, profile })} />
        <Footer onBack={() => go(3)}>
          <Button data-testid="wizard-next" onClick={() => go(5)}>
            Next: design system
          </Button>
        </Footer>
      </>,
    );
  }

  if (step === 5) {
    return frame(
      "Review the design system",
      "The colours, type, sizes and rules every image is drawn from. Issues update as you type.",
      <>
        <DesignPane brand={brand} draft={draft} disabled={!canEdit} canCheck={canEdit} sourceTitle={sourceTitle} onChange={(design) => setDraft({ ...draft, design })} />
        <Footer onBack={() => go(4)}>
          <Button data-testid="wizard-next" onClick={() => go(6)}>
            Next: fonts and logos
          </Button>
        </Footer>
      </>,
    );
  }

  if (step === 6) {
    return frame(
      "Fonts and logos",
      "The files images are drawn with.",
      <>
        <FontsLogos brand={brand} design={draft.design} />
        <Footer onBack={() => go(5)}>
          <Button data-testid="wizard-next" onClick={() => go(7)}>
            Next: save
          </Button>
        </Footer>
      </>,
    );
  }

  return frame(
    `Save ${brand.name}`,
    "Saving creates a numbered version. Every post made after it uses this version; earlier versions are kept.",
    <>
      <div className="min-w-0 max-w-2xl space-y-4 rounded-lg border border-slate-200 bg-white p-4">
        {readiness ? (
          <ReadinessList readiness={readiness} saving />
        ) : validation.error ? (
          <ErrorNote error={validation.error} onRetry={() => void validation.refetch()} />
        ) : canEdit ? (
          <p className="flex items-center gap-2 text-sm text-slate-600">
            <Spinner /> Checking the brand…
          </p>
        ) : (
          <ReadinessList readiness={brand.readiness} saving />
        )}
        {readiness && readiness.fonts_missing.length > 0 ? (
          <p className="text-sm text-slate-600">
            A missing font is fixed in{" "}
            <button type="button" className="font-medium text-indigo-700 hover:underline" onClick={() => go(6)}>
              step 6
            </button>
            .
          </p>
        ) : null}
        <SaveForm note={note} onNote={setNote} onSave={() => save.mutate(draft)} saving={save.isPending} error={save.error} canSave={admin} readiness={readiness} label="Save brand" draft={draft} />
      </div>
      <Footer onBack={() => go(6)}>
        {brand.version !== null ? (
          <Link to={`/brands/${brand.id}`} className="text-sm font-medium text-indigo-700 hover:underline">
            Back to the brand page without saving
          </Link>
        ) : null}
      </Footer>
    </>,
  );
}

export default function SetupPage() {
  const { brandId } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const brand = useBrand(brandId);

  if (!brandId && params.get("advanced") === null) return <QuickStart />;
  if (!brandId) {
    return (
      <Frame current={1} reachable={(step) => step === 1} onGo={() => undefined} title="Name your brand" intro="A brand holds the profile, the design system, the fonts and the logos your posts are made from.">
        <NameStep
          onDone={(created) => {
            setCurrentBrandId(created.id);
            navigate(`/setup/${created.id}`);
          }}
        />
        <p className="mt-4 text-sm text-slate-600">
          In a hurry?{" "}
          <Link to="/setup" data-testid="setup-quick" className="font-medium text-indigo-700 hover:underline">
            Use the quick start
          </Link>
        </p>
      </Frame>
    );
  }
  if (brand.isPending) {
    return (
      <p className="flex items-center gap-2 text-sm text-slate-600" data-testid="wizard-loading">
        <Spinner /> Loading the brand…
      </p>
    );
  }
  if (brand.isError) {
    return (
      <div className="mx-auto max-w-xl space-y-3">
        <ErrorNote error={brand.error} onRetry={() => void brand.refetch()} />
        <Link to="/setup" className="text-sm font-medium text-indigo-700 hover:underline">
          Start a new brand instead
        </Link>
      </div>
    );
  }
  if (params.get("quick") !== null) return <QuickReview key={brand.data.id} brand={brand.data} jobId={params.get("job")} />;
  return <WizardBody key={brand.data.id} brand={brand.data} />;
}
