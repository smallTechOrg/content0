// The post page (/posts/:id): header with status actions, run progress, plan, direction, captions, the visual
// with its checks, the ready-to-post pack and the history (spec/ui.md › Post).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { api, ApiError } from "../../api/client";
import { cancelJob, useJob } from "../../api/jobs";
import type { Asset, BrandDetail, JobStarted, JobView, PostCreated, PostDetail, PostStatus, RefineBody, RegenerateBody, StatusChange } from "../../api/types";
import { keys } from "../../app/query";
import { useMaking, useSession } from "../../app/session";
import { Badge, Button, Dialog, EmptyState, ErrorNote, StepProgress, TextArea, TextInput, useToast } from "../../ui";
import { PostResults } from "../performance/PostResults";
import { PublicationNotices } from "../publish/Notices";
import { ScheduleDraft } from "../publish/ScheduleDraft";
import { AssetPanel } from "./AssetPanel";
import { CaptionsPanel } from "./CaptionsPanel";
import type { PostPanelProps } from "./context";
import { DirectionPanel } from "./DirectionPanel";
import { HistoryPanel } from "./HistoryPanel";
import { PackPanel } from "./pack/PackPanel";
import { PostReview } from "./review";
import { PlanPanel } from "./PlanPanel";
import { channelName, CheckChip, formatName, formatWhen, linkButtonClass, Loading, Section, StatusBadge } from "./shared";

const REASON_MIN = 10;
const REASON_MAX = 500;
const JOB_WORDS: Record<string, string> = {
  produce_post: "The agent is producing this post",
  refine_post: "The agent is refining this post",
  render_post: "The visual is being rendered",
};
const JOB_FAILED_WORDS: Record<string, string> = {
  produce_post: "The post could not be produced.",
  refine_post: "The refinement did not finish.",
  render_post: "The visual could not be rendered.",
};

type FailedRule = { key: string; label: string; message: string; where: string };

/** Every failed check of the selected visual, one line per rule and size, with the slides it failed on. */
function failedRulesOf(asset: Asset | undefined): FailedRule[] {
  if (!asset) return [];
  const unit = asset.kind === "carousel" ? "slide" : asset.kind === "video" ? "scene" : "";
  const found = new Map<string, FailedRule & { slides: number[] }>();
  for (const rendition of asset.renditions) {
    rendition.slides.forEach((slide, index) => {
      for (const result of slide.preflight.results) {
        if (result.status !== "fail") continue;
        const key = `${rendition.size_key}:${result.rule}`;
        const entry = found.get(key) ?? { key, label: result.label || result.rule, message: result.message, where: rendition.label, slides: [] };
        entry.slides.push(index + 1);
        found.set(key, entry);
      }
    });
  }
  return [...found.values()].map((entry) => ({
    key: entry.key,
    label: entry.label,
    message: entry.message,
    where: unit ? `${entry.where}, ${unit} ${entry.slides.join(", ")}` : entry.where,
  }));
}

function needsOverride(error: unknown): number | null {
  if (!(error instanceof ApiError) || error.status !== 409) return null;
  const details = error.details as { needs_override?: unknown; failed_slides?: unknown } | undefined;
  if (!details || details.needs_override !== true) return null;
  return typeof details.failed_slides === "number" ? details.failed_slides : 1;
}

// --- title --------------------------------------------------------------------------------------------

function Title({ post, editable, canEdit, onDetail }: Pick<PostPanelProps, "post" | "editable" | "canEdit" | "onDetail">) {
  const [editing, setEditing] = useState(false);
  const [text, setText] = useState(post.title);
  const save = useMutation({
    mutationFn: () => api.patch<PostDetail>(`/posts/${post.id}`, { title: text.trim() }),
    onSuccess: (detail) => {
      onDetail(detail);
      setEditing(false);
    },
  });
  if (!editing) {
    return (
      <div className="flex min-w-0 flex-wrap items-center gap-2">
        <h1 className="min-w-0 break-words text-xl font-semibold text-slate-900" data-testid="post-title">
          {post.title}
        </h1>
        {canEdit ? (
          <Button
            size="sm"
            variant="ghost"
            data-testid="post-title-edit"
            disabled={!editable}
            onClick={() => {
              setText(post.title);
              save.reset();
              setEditing(true);
            }}
          >
            Rename
          </Button>
        ) : null}
      </div>
    );
  }
  return (
    <form
      className="grid min-w-0 gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (text.trim()) save.mutate();
      }}
    >
      <TextInput aria-label="Post title" data-testid="post-title-input" value={text} maxLength={200} disabled={save.isPending} autoFocus onChange={(event) => setText(event.target.value)} />
      {save.error ? <ErrorNote error={save.error} /> : null}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="sm" data-testid="post-title-save" loading={save.isPending} disabled={!text.trim()}>
          Save title
        </Button>
        <Button size="sm" variant="secondary" disabled={save.isPending} onClick={() => setEditing(false)}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

// --- status actions -----------------------------------------------------------------------------------

function StatusActions({ post, onDetail }: { post: PostDetail; onDetail: (post: PostDetail) => void }) {
  const toast = useToast();
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState("");
  const [failedSlides, setFailedSlides] = useState<number | null>(null);
  const selected = post.assets.find((asset) => asset.selected);
  const failedRules = failedRulesOf(selected);
  const knownFailure = failedRules.length > 0 || (post.preflight !== null && !post.preflight.passed) || selected?.status === "flagged";

  const change = useMutation({
    mutationFn: (body: StatusChange) => api.post<PostDetail>(`/posts/${post.id}/status`, body),
    onSuccess: (detail, body) => {
      onDetail(detail);
      setAsking(false);
      setReason("");
      toast.show(body.status === "approved" ? "Post approved" : body.status === "in_review" ? "Submitted for review" : "Back to draft", "success");
    },
    onError: (error, body) => {
      const failed = needsOverride(error);
      if (body.status === "approved" && failed !== null) {
        setFailedSlides(failed);
        setAsking(true);
      }
    },
  });
  const can = (status: PostStatus) => post.allowed_transitions.includes(status);
  const text = reason.trim();
  const reasonOk = text.length >= REASON_MIN && text.length <= REASON_MAX;
  // the "a reason is needed" answer opens the dialog: it is not shown as an error of its own
  const error = change.error && !(needsOverride(change.error) !== null && !change.variables?.override_reason) ? change.error : null;

  const approve = () => {
    change.reset();
    if (knownFailure) {
      setFailedSlides(null);
      setAsking(true);
    } else {
      change.mutate({ status: "approved" });
    }
  };
  const close = () => {
    setAsking(false);
    change.reset();
  };

  if (post.allowed_transitions.length === 0 && !error) return null;
  return (
    <div className="grid min-w-0 gap-2" data-testid="post-actions">
      <div className="flex flex-wrap gap-2">
        {can("in_review") ? (
          <Button data-testid="post-submit" loading={change.isPending && change.variables?.status === "in_review"} disabled={change.isPending} onClick={() => change.mutate({ status: "in_review" })}>
            Submit for review
          </Button>
        ) : null}
        {can("approved") ? (
          <Button data-testid="post-approve" loading={change.isPending && change.variables?.status === "approved" && !asking} disabled={change.isPending} onClick={approve}>
            Approve
          </Button>
        ) : null}
        {can("draft") ? (
          <Button variant="secondary" data-testid="post-back-to-draft" loading={change.isPending && change.variables?.status === "draft"} disabled={change.isPending} onClick={() => change.mutate({ status: "draft" })}>
            Back to draft
          </Button>
        ) : null}
      </div>
      {error && !asking ? <ErrorNote error={error} testId="status-error" /> : null}

      <Dialog
        open={asking}
        title="Approve with a failed check?"
        onClose={close}
        testId="approve-override-dialog"
        footer={
          <>
            <Button variant="secondary" data-testid="approve-override-cancel" disabled={change.isPending} onClick={close}>
              Cancel
            </Button>
            <Button variant="danger" data-testid="approve-override-confirm" loading={change.isPending} disabled={!reasonOk} onClick={() => change.mutate({ status: "approved", override_reason: text })}>
              Approve anyway
            </Button>
          </>
        }
      >
        <div className="grid min-w-0 gap-3">
          <p>
            {failedRules.length > 0
              ? "These checks failed on the selected visual:"
              : failedSlides
                ? failedSlides === 1
                  ? "A check failed on one rendered size or slide of the selected visual."
                  : `Checks failed on ${failedSlides} rendered sizes or slides of the selected visual.`
                : "A check failed on the selected visual."}
          </p>
          {failedRules.length > 0 ? (
            <ul data-testid="approve-failed-rules" className="max-h-48 space-y-1 overflow-y-auto rounded-md border border-rose-200 bg-rose-50 p-2 text-rose-900">
              {failedRules.map((rule) => (
                <li key={rule.key} data-testid="approve-failed-rule" className="min-w-0 break-words">
                  <span className="font-medium">{rule.label}</span>
                  {rule.message ? `: ${rule.message}` : ""} <span className="text-xs text-rose-700">({rule.where})</span>
                </li>
              ))}
            </ul>
          ) : null}
          <label className="grid gap-1" htmlFor="approve-override-reason">
            <span className="font-medium text-slate-800">Why is it right to approve it anyway?</span>
            <TextArea id="approve-override-reason" data-testid="approve-override-reason" rows={3} maxLength={REASON_MAX} value={reason} disabled={change.isPending} onChange={(event) => setReason(event.target.value)} />
            <span className={`text-xs ${text.length > 0 && !reasonOk ? "text-rose-700" : "text-slate-500"}`}>
              {REASON_MIN} to {REASON_MAX} characters. {text.length} so far. The reason is shown on the post and kept in the audit trail.
            </span>
          </label>
          {error && asking ? <ErrorNote error={error} testId="approve-override-error" /> : null}
        </div>
      </Dialog>
    </div>
  );
}

// --- run progress -------------------------------------------------------------------------------------

type RunProps = {
  post: PostDetail;
  job: JobView | undefined;
  running: boolean;
  jobError: unknown;
  canEdit: boolean;
  retry: (() => Promise<void>) | null;
  onRefetch: () => void;
};

function RunPanel({ post, job, running, jobError, canEdit, retry, onRefetch }: RunProps) {
  const [dismissed, setDismissed] = useState<string | null>(null);
  const cancel = useMutation({ mutationFn: (id: string) => cancelJob(id) });
  const again = useMutation({ mutationFn: () => (retry ? retry() : Promise.resolve()) });
  const kind = job?.kind ?? post.job?.kind ?? "";

  if (post.working || running) {
    return (
      <Section
        title={JOB_WORDS[kind] ?? "The agent is working on this post"}
        testId="run-panel"
        note="Editing is paused until it ends."
        actions={
          canEdit && job && post.job ? (
            <Button variant="secondary" size="sm" data-testid="run-cancel" loading={cancel.isPending} disabled={cancel.isSuccess} onClick={() => cancel.mutate(job.id)}>
              {cancel.isSuccess ? "Stopping at the next step…" : "Cancel"}
            </Button>
          ) : null
        }
      >
        <div className="grid min-w-0 gap-2">
          <StepProgress steps={job?.steps ?? []} />
          {cancel.error ? <ErrorNote error={cancel.error} /> : null}
          {jobError && !job ? <ErrorNote error={jobError} onRetry={onRefetch} /> : null}
        </div>
      </Section>
    );
  }

  const status = job?.status ?? post.job?.status;
  const jobId = job?.id ?? post.job?.id ?? "";
  if ((status !== "failed" && status !== "cancelled") || dismissed === jobId) return null;
  const failed = status === "failed";
  return (
    <section data-testid="run-failed" data-status={status} role="alert" className="min-w-0 rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-900 sm:p-5">
      <h2 className="text-base font-semibold">{failed ? (JOB_FAILED_WORDS[kind] ?? "The last run failed.") : "The last run was cancelled."}</h2>
      {failed ? (
        <>
          <p className="mt-1 break-words font-medium" data-testid="run-error-message">
            {job?.error?.message ?? "It stopped before it finished."}
          </p>
          {job?.error?.hint ? (
            <p className="mt-1 break-words text-rose-800" data-testid="run-error-hint">
              {job.error.hint}
            </p>
          ) : null}
        </>
      ) : (
        <p className="mt-1">What the post had before is unchanged where the run had not reached it yet.</p>
      )}
      {job && job.steps.length > 0 ? (
        <details className="mt-3">
          <summary className="cursor-pointer text-xs font-medium text-rose-800">Steps of this run</summary>
          <div className="mt-2">
            <StepProgress steps={job.steps} testId="run-failed-steps" />
          </div>
        </details>
      ) : null}
      {again.error ? (
        <div className="mt-3">
          <ErrorNote error={again.error} />
        </div>
      ) : null}
      <div className="mt-3 flex flex-wrap items-center gap-2">
        {canEdit && retry ? (
          <Button data-testid="run-retry" loading={again.isPending} onClick={() => again.mutate()}>
            Try again
          </Button>
        ) : null}
        {canEdit && !retry ? <span className="text-rose-800">Give the instruction again to retry.</span> : null}
        <Button variant="secondary" data-testid="run-dismiss" disabled={again.isPending} onClick={() => setDismissed(jobId)}>
          Dismiss
        </Button>
      </div>
    </section>
  );
}

// --- page ---------------------------------------------------------------------------------------------

/** "Make a video" on an image or carousel post (its slides become scenes in the brand's motion); "Open the video
 * editor" on a video (P3-B). */
function MotionAction({ post }: { post: PostDetail }) {
  const navigate = useNavigate();
  const toast = useToast();
  const make = useMutation({
    mutationFn: () => api.post<PostCreated>(`/posts/${encodeURIComponent(post.id)}/video`),
    onSuccess: (made) => {
      toast.show("Making the video. It opens as a new draft.", "info");
      navigate(`/posts/${made.post_id}`);
    },
    onError: (error) => toast.show(error instanceof ApiError ? error.message : "The video could not be started.", "error"),
  });
  const selected = post.assets.find((asset) => asset.selected) ?? post.assets[0];
  if (!selected || selected.status === "failed") return null;
  if (selected.kind === "video" || selected.kind === "animation") {
    return (
      <Link to={`/posts/${post.id}/video`} data-testid="post-open-editor" className={linkButtonClass()}>
        Video editor
      </Link>
    );
  }
  return (
    <Button variant="secondary" data-testid="post-make-video" loading={make.isPending} onClick={() => make.mutate()}>
      Make a video
    </Button>
  );
}

export default function PostPage() {
  const { id = "" } = useParams();
  const client = useQueryClient();
  const { can } = useSession();
  const canEdit = can("editor");
  const making = useMaking();
  const [lastRefine, setLastRefine] = useState<{ jobId: string; body: RefineBody } | null>(null);

  const query = useQuery({
    queryKey: keys.post(id),
    queryFn: () => api.get<PostDetail>(`/posts/${encodeURIComponent(id)}`),
    enabled: Boolean(id),
    // a job the page did not start (another tab, another person) is noticed too
    refetchInterval: (current) => (current.state.data?.working && !current.state.data.job ? 2000 : false),
  });
  const post = query.data;
  const refetchPost = query.refetch;

  const refreshAround = useCallback(() => {
    void client.invalidateQueries({ queryKey: keys.postRevisions(id) });
    void client.invalidateQueries({ queryKey: keys.posts() });
  }, [client, id]);

  const { job, running, error: jobError, refetch: refetchJob } = useJob(post?.job?.id, () => {
    void refetchPost();
    refreshAround();
  });

  const brand = useQuery({
    queryKey: keys.brand(post?.brand_id ?? ""),
    queryFn: () => api.get<BrandDetail>(`/brands/${encodeURIComponent(post?.brand_id ?? "")}`),
    enabled: Boolean(post?.brand_id),
  });
  const design = brand.data?.design_system ?? null;

  const onDetail = useCallback(
    (detail: PostDetail) => {
      client.setQueryData(keys.post(id), detail);
      refreshAround();
    },
    [client, id, refreshAround],
  );
  const onJobStarted = useCallback(async () => {
    await refetchPost();
    refreshAround();
  }, [refetchPost, refreshAround]);
  const refine = useCallback(
    async (body: RefineBody) => {
      const started = await api.post<JobStarted>(`/posts/${encodeURIComponent(id)}/refine`, body);
      setLastRefine({ jobId: started.job_id, body });
      await onJobStarted();
    },
    [id, onJobStarted],
  );

  if (query.isPending) return <Loading label="Loading the post…" />;
  if (query.error || !post) {
    if (query.error instanceof ApiError && query.error.status === 404) {
      return (
        <EmptyState
          testId="post-not-found"
          title="This post does not exist"
          text="It may have been deleted, or the link is wrong."
          action={
            <Link to="/library" className={linkButtonClass("primary")}>
              Open the library
            </Link>
          }
        />
      );
    }
    return <ErrorNote error={query.error} onRetry={() => void refetchPost()} testId="post-error" />;
  }

  const working = post.working || running;
  const editable = canEdit && !working;
  const panel: PostPanelProps = { post, editable, canEdit, onDetail, onJobStarted, refine };
  const selected = post.assets.find((asset) => asset.selected) ?? post.assets[0];
  const failedChecks = post.preflight !== null && post.preflight.failed > 0;

  // what "Try again" does depends on what failed
  const lastKind = job?.kind ?? post.job?.kind ?? "";
  const lastId = job?.id ?? post.job?.id ?? "";
  let retry: (() => Promise<void>) | null = null;
  // the server refuses regenerate and render for an uploaded post: its visual is the files given
  if (lastKind === "produce_post" && !post.uploaded) {
    retry = async () => {
      const body: RegenerateBody = { direction: post.direction };
      await api.post<JobStarted>(`/posts/${post.id}/regenerate`, body);
      await onJobStarted();
    };
  } else if (lastKind === "refine_post" && lastRefine && lastRefine.jobId === lastId) {
    retry = () => refine(lastRefine.body);
  } else if (lastKind === "render_post" && selected && !post.uploaded) {
    retry = async () => {
      await api.put<JobStarted>(`/posts/${post.id}/assets/${selected.id}/spec`, {});
      await onJobStarted();
    };
  }

  return (
    <div className="mx-auto grid w-full min-w-0 max-w-6xl gap-5" data-testid="post-page" data-post-id={post.id} data-working={working}>
      <header className="grid min-w-0 gap-3" data-testid="post-header">
        <Link to="/library" className="text-sm font-medium text-indigo-700 hover:underline">
          ← Library
        </Link>
        <div className="flex min-w-0 flex-wrap items-start justify-between gap-3">
          <div className="grid min-w-0 flex-1 gap-2">
            <Title post={post} editable={editable} canEdit={canEdit} onDetail={onDetail} />
            <div className="flex min-w-0 flex-wrap items-center gap-2">
              <StatusBadge status={post.status} testId="post-status" />
              {post.uploaded ? (
                <Badge tone="info" data-testid="post-uploaded-badge" title="Made elsewhere and uploaded: its visual is the files given">
                  Uploaded
                </Badge>
              ) : null}
              {post.preflight ? <CheckChip summary={post.preflight} testId="post-checks" /> : null}
              {post.flags_count > 0 ? (
                <Badge tone="warning" data-testid="post-flags">
                  {post.flags_count === 1 ? "1 caption flag" : `${post.flags_count} caption flags`}
                </Badge>
              ) : null}
            </div>
            <p className="min-w-0 break-words text-sm text-slate-600" data-testid="post-meta">
              <Link to={`/brands/${post.brand_id}`} className="font-medium text-indigo-700 hover:underline">
                {post.brand_name}
              </Link>
              {post.brand_version > 0 ? ` version ${post.brand_version}` : ""} · {formatName(post.format)} · {post.channels.map(channelName).join(", ")} · <span data-testid="post-revision">Revision {post.revision}</span>
            </p>
          </div>
          {canEdit && !working ? (
            <div className="flex flex-wrap items-start gap-2">
              {post.uploaded || !making ? null : <MotionAction post={post} />}
              <StatusActions post={post} onDetail={onDetail} />
            </div>
          ) : null}
        </div>

        {post.approval ? (
          <div className="min-w-0 rounded-md border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900" data-testid="post-approval">
            <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
              <p>
                Approved by {post.approval.by || "an admin"} on {formatWhen(post.approval.at)}.
              </p>
              {post.status === "approved" || post.status === "scheduled" ? (
                <a
                  href="#pack"
                  data-testid="post-go-publish"
                  className="inline-flex min-h-9 items-center rounded-md bg-emerald-700 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-800"
                  onClick={(event) => {
                    event.preventDefault();
                    document.getElementById("pack")?.scrollIntoView({ behavior: "smooth", block: "start" });
                  }}
                >
                  Publish or schedule ↓
                </a>
              ) : null}
            </div>
            {post.approval.override_reason ? (
              <p className="mt-2 rounded-md border border-amber-300 bg-amber-50 p-2 text-amber-900">
                <span className="font-semibold">Approved with a failed check. Reason given: </span>
                <span data-testid="approval-override" className="whitespace-pre-wrap break-words">
                  {post.approval.override_reason}
                </span>
              </p>
            ) : null}
          </div>
        ) : null}

        {failedChecks && !post.approval?.override_reason ? (
          <p role="alert" data-testid="post-checks-failed" className="rounded-md border border-rose-300 bg-rose-50 p-3 text-sm font-medium text-rose-900">
            {post.preflight?.failed === 1 ? "1 check failed" : `${post.preflight?.failed} checks failed`} on the selected visual. See the brand checks under Visual: fix it there, or an admin can approve it with a written reason.
          </p>
        ) : null}
      </header>

      <RunPanel
        key={lastId}
        post={post}
        job={job}
        running={running}
        jobError={jobError}
        canEdit={canEdit}
        retry={retry}
        onRefetch={() => {
          void refetchJob();
          void refetchPost();
        }}
      />

      <PublicationNotices post={post} canEdit={canEdit} />
      {canEdit ? <ScheduleDraft post={post} /> : null}

      {/* what was made first, then what to do with it; how and why it was made last (P3-A) */}
      <AssetPanel {...panel} design={design} />
      <CaptionsPanel {...panel} />
      <PostReview post={post} onChanged={() => void refetchPost()} />
      <PackPanel post={post} />
      <PostResults post={post} />
      {making ? <DirectionPanel {...panel} design={design} /> : null}
      {post.plan ? <PlanPanel plan={post.plan} /> : null}
      <HistoryPanel {...panel} />
    </div>
  );
}
