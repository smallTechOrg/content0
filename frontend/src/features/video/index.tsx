// The video editor (/posts/:id/video, Phase 3 P3-B): a live preview that plays the real page, the scene list
// (text, duration, order), speed and look, three variants side by side, export at every platform size, and for a
// custom animation its brand checks, a remix box and three new takes.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { Link, useParams } from "react-router";

import { api, ApiError, downloadUrl } from "../../api/client";
import { useJob } from "../../api/jobs";
import type { AnimationSpec, Asset, BrandDetail, JobStarted, MotionStyle, PostDetail, SceneTransition, VideoSpec } from "../../api/types";
import { keys } from "../../app/query";
import { useSession } from "../../app/session";
import { Badge, Button, EmptyState, ErrorNote, Field, Select, Spinner, TextArea, TextInput, useToast } from "../../ui";
import { ChecksList } from "../posts/ChecksList";
import { linkButtonClass } from "../posts/shared";

type Preview = { html: string; width: number; height: number; duration_ms: number; style: string; transition: string; speed: number; label: string };
type Variant = { post_id: string; job_id: string; label: string };

const STYLES: { key: MotionStyle; label: string }[] = [
  { key: "rise", label: "Rise" },
  { key: "fade", label: "Fade" },
  { key: "wipe", label: "Wipe" },
  { key: "scale", label: "Scale" },
];
const TRANSITIONS: { key: SceneTransition; label: string }[] = [
  { key: "fade", label: "Fade" },
  { key: "slide", label: "Slide" },
  { key: "wipe", label: "Wipe" },
];
const HOLD_MIN = 1500;
const HOLD_MAX = 6000;

/** Plays the real page in a sandbox (scripts only, opaque origin), scaled to the width it is given. */
export function PreviewFrame({ preview, testId = "video-preview" }: { preview: Preview; testId?: string }) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const element = box.current;
    if (!element) return;
    const observer = new ResizeObserver((entries) => setWidth(entries[0]?.contentRect.width ?? 0));
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  const scale = width > 0 ? Math.min(1, width / preview.width) : 0;
  return (
    <div ref={box} className="w-full min-w-0 overflow-hidden rounded-md border border-slate-200 bg-slate-900" style={{ height: scale ? preview.height * scale : 200 }} data-testid={testId}>
      {scale ? (
        <iframe
          title={preview.label || "Video preview"}
          sandbox="allow-scripts"
          srcDoc={preview.html}
          style={{ width: preview.width, height: preview.height, transform: `scale(${scale})`, transformOrigin: "0 0", border: 0, display: "block" }}
        />
      ) : null}
    </div>
  );
}

function useDebounced<T>(value: T, ms: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(value), ms);
    return () => window.clearTimeout(timer);
  }, [value, ms]);
  return settled;
}

function JobLine({ jobId, onDone }: { jobId: string | null; onDone: () => void }) {
  const { job, running } = useJob(jobId, onDone);
  if (!jobId || !job) return null;
  if (running) {
    const step = job.steps.find((item) => item.status === "running");
    return (
      <p className="flex items-center gap-2 text-sm text-slate-600" data-testid="video-job" data-status={job.status}>
        <Spinner /> {step?.label ?? "Working"}…
      </p>
    );
  }
  return (
    <p className={`text-sm ${job.status === "succeeded" ? "text-emerald-700" : "text-rose-700"}`} data-testid="video-job" data-status={job.status}>
      {job.status === "succeeded" ? "Done. The files below are up to date." : (job.error?.message ?? "The run did not finish.")}
    </p>
  );
}

function Exports({ post, asset, brand, canEdit, onJob }: { post: PostDetail; asset: Asset; brand: BrandDetail | undefined; canEdit: boolean; onJob: (id: string) => void }) {
  const toast = useToast();
  const sizes = brand?.design_system?.sizes ?? [];
  const current = new Set(asset.renditions.map((rendition) => `${rendition.width}x${rendition.height}`));
  const [chosen, setChosen] = useState<string[]>(() => sizes.filter((size) => current.has(`${size.width}x${size.height}`)).map((size) => size.key));
  const exportSizes = useMutation({
    mutationFn: () => api.put<JobStarted>(`/posts/${post.id}/assets/${asset.id}/video/export-sizes`, { size_keys: chosen }),
    onSuccess: (started) => onJob(started.job_id),
    onError: (error) => toast.show(error instanceof ApiError ? error.message : "The export could not start.", "error"),
  });
  return (
    <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4" data-testid="video-exports">
      <h2 className="text-base font-semibold text-slate-900">Export</h2>
      <p className="mt-0.5 text-sm text-slate-600">MP4 and GIF at every size you tick. The poster frame is the thumbnail.</p>
      <ul className="mt-3 grid min-w-0 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {asset.renditions.map((rendition) => (
          <li key={rendition.size_key} className="min-w-0 rounded-md border border-slate-200 p-2" data-testid="video-export-row" data-size={rendition.size_key}>
            {rendition.video ? <img src={rendition.video.poster.url} alt={`Poster frame, ${rendition.label}`} className="h-28 w-full rounded object-contain bg-slate-100" /> : null}
            <p className="mt-1 text-sm font-medium text-slate-900">{rendition.label}</p>
            <p className="text-xs text-slate-500">
              {rendition.width} × {rendition.height}
              {rendition.video ? ` · ${(rendition.video.duration_ms / 1000).toFixed(1)} s` : ""}
            </p>
            {rendition.video ? (
              <p className="mt-1 flex flex-wrap gap-2">
                <a href={downloadUrl(rendition.video.mp4.url)} download className={linkButtonClass()} data-testid="video-download-mp4">
                  MP4
                </a>
                <a href={downloadUrl(rendition.video.gif.url)} download className={linkButtonClass()} data-testid="video-download-gif">
                  GIF
                </a>
              </p>
            ) : null}
          </li>
        ))}
      </ul>
      {canEdit && sizes.length > 0 ? (
        <fieldset className="mt-4 min-w-0">
          <legend className="text-sm font-medium text-slate-800">Sizes</legend>
          <div className="mt-1 flex flex-wrap gap-2">
            {sizes.map((size) => (
              <label key={size.key} className="flex min-h-9 cursor-pointer items-center gap-2 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm">
                <input
                  type="checkbox"
                  data-testid={`export-size-${size.key}`}
                  checked={chosen.includes(size.key)}
                  onChange={(event) => setChosen((value) => (event.target.checked ? [...value, size.key] : value.filter((key) => key !== size.key)))}
                />
                {size.label || size.key} <span className="text-xs text-slate-500">{size.width}×{size.height}</span>
              </label>
            ))}
          </div>
          <Button className="mt-3" variant="secondary" data-testid="video-export" loading={exportSizes.isPending} disabled={chosen.length === 0} onClick={() => exportSizes.mutate()}>
            Export these sizes
          </Button>
        </fieldset>
      ) : null}
    </section>
  );
}

function SceneEditor({ spec, onChange, disabled }: { spec: VideoSpec; onChange: (spec: VideoSpec) => void; disabled: boolean }) {
  const scenes = spec.scenes;
  const set = (index: number, patch: Partial<VideoSpec["scenes"][number]>) => onChange({ ...spec, scenes: scenes.map((scene, at) => (at === index ? { ...scene, ...patch } : scene)) });
  const move = (index: number, by: number) => {
    const next = [...scenes];
    const [item] = next.splice(index, 1);
    if (item) next.splice(index + by, 0, item);
    onChange({ ...spec, scenes: next });
  };
  return (
    <ol className="grid min-w-0 gap-3" data-testid="scene-list">
      {scenes.map((scene, index) => (
        <li key={index} className="min-w-0 rounded-md border border-slate-200 bg-white p-3" data-testid="scene-row">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-sm font-semibold text-slate-900">Scene {index + 1}</p>
            <div className="flex gap-1">
              <Button size="sm" variant="secondary" aria-label={`Move scene ${index + 1} up`} disabled={disabled || index === 0} onClick={() => move(index, -1)} data-testid="scene-up">
                ↑
              </Button>
              <Button size="sm" variant="secondary" aria-label={`Move scene ${index + 1} down`} disabled={disabled || index === scenes.length - 1} onClick={() => move(index, 1)} data-testid="scene-down">
                ↓
              </Button>
              <Button size="sm" variant="secondary" disabled={disabled || scenes.length <= 1} onClick={() => onChange({ ...spec, scenes: scenes.filter((_, at) => at !== index) })} data-testid="scene-remove">
                Remove
              </Button>
            </div>
          </div>
          <div className="mt-2 grid min-w-0 gap-2 sm:grid-cols-2">
            <Field label="Headline">
              {(id) => <TextInput id={id} data-testid="scene-headline" value={scene.slide.headline} maxLength={140} disabled={disabled} onChange={(event) => set(index, { slide: { ...scene.slide, headline: event.target.value } })} />}
            </Field>
            <Field label="Label above it">
              {(id) => <TextInput id={id} value={scene.slide.series_label} maxLength={40} disabled={disabled} onChange={(event) => set(index, { slide: { ...scene.slide, series_label: event.target.value } })} />}
            </Field>
            <Field label="Source in the footer">
              {(id) => <TextInput id={id} value={scene.slide.footer.source ?? ""} disabled={disabled} onChange={(event) => set(index, { slide: { ...scene.slide, footer: { ...scene.slide.footer, source: event.target.value || null } } })} />}
            </Field>
            <Field label={`Holds for ${(scene.hold_ms / 1000).toFixed(1)} s`}>
              {(id) => <input id={id} type="range" min={HOLD_MIN} max={HOLD_MAX} step={250} value={scene.hold_ms} disabled={disabled} data-testid="scene-hold" className="w-full" onChange={(event) => set(index, { hold_ms: Number(event.target.value) })} />}
            </Field>
          </div>
        </li>
      ))}
    </ol>
  );
}

type EditorProps = { post: PostDetail; asset: Asset; brand: BrandDetail | undefined; canEdit: boolean; setJobId: (id: string) => void; jobLine: ReactNode };

function BrandVideo({ post, asset, brand, canEdit, setJobId, jobLine }: EditorProps) {
  const toast = useToast();
  const stored = asset.spec as VideoSpec;
  const [spec, setSpec] = useState<VideoSpec>(stored);
  const [variants, setVariants] = useState<Preview[] | null>(null);
  const changed = JSON.stringify(spec) !== JSON.stringify(stored);
  const settled = useDebounced(spec, 600);
  const preview = useQuery({
    queryKey: ["video-preview", post.id, asset.id, JSON.stringify(settled)],
    queryFn: () => api.post<Preview>(`/posts/${post.id}/assets/${asset.id}/video/preview`, { spec: settled }),
    staleTime: Infinity,
  });
  const save = useMutation({
    mutationFn: () => api.put<JobStarted>(`/posts/${post.id}/assets/${asset.id}/spec`, { spec }),
    onSuccess: (started) => setJobId(started.job_id),
    onError: (error) => toast.show(error instanceof ApiError ? error.message : "The video could not be saved.", "error"),
  });
  const makeVariants = useMutation({
    mutationFn: () => api.post<{ items: Preview[] }>(`/posts/${post.id}/assets/${asset.id}/video/variants`, { spec }),
    onSuccess: (found) => setVariants(found.items),
  });
  const brandStyle = brand?.design_system?.motion;
  const busy = post.working;

  return (
    <div className="grid min-w-0 gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,24rem)] lg:items-start">
      <div className="min-w-0 space-y-4">
        <section className="min-w-0 space-y-2">
          {preview.data ? <PreviewFrame preview={preview.data} /> : preview.isError ? <ErrorNote error={preview.error} onRetry={() => void preview.refetch()} /> : <p className="flex items-center gap-2 text-sm text-slate-600"><Spinner /> Loading the preview…</p>}
          {preview.data ? (
            <p className="text-xs text-slate-500" data-testid="video-preview-info">
              Live preview · {(preview.data.duration_ms / 1000).toFixed(1)} s · {preview.data.style} · scenes {preview.data.transition}
              {changed ? " · not saved yet" : ""}
            </p>
          ) : null}
        </section>
        <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4" data-testid="video-variants">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold text-slate-900">Variants</h2>
              <p className="text-sm text-slate-600">Three looks of the same video, side by side. Pick one, then save.</p>
            </div>
            <Button variant="secondary" data-testid="video-make-variants" loading={makeVariants.isPending} onClick={() => makeVariants.mutate()}>
              Make 3 variants
            </Button>
          </div>
          {makeVariants.isError ? <ErrorNote error={makeVariants.error} /> : null}
          {variants ? (
            <div className="mt-3 grid min-w-0 gap-3 md:grid-cols-3">
              {variants.map((item, index) => (
                <div key={index} className="min-w-0 space-y-2" data-testid="video-variant">
                  <PreviewFrame preview={item} testId={`video-variant-preview-${index}`} />
                  <p className="text-xs text-slate-600">{item.label}</p>
                  <Button size="sm" variant="secondary" data-testid={`video-variant-use-${index}`} disabled={!canEdit} onClick={() => setSpec({ ...spec, style: item.style as MotionStyle, transition: item.transition as SceneTransition })}>
                    Use this look
                  </Button>
                </div>
              ))}
            </div>
          ) : null}
        </section>
        <Exports post={post} asset={asset} brand={brand} canEdit={canEdit} onJob={setJobId} />
      </div>
      <div className="min-w-0 space-y-4">
        <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4" data-testid="video-timing">
          <h2 className="text-base font-semibold text-slate-900">Timing and look</h2>
          <div className="mt-2 grid gap-3">
            <Field label={`Speed ${spec.speed.toFixed(2)}×`} hint="Faster or slower, the whole video.">
              {(id) => <input id={id} type="range" min={0.5} max={2} step={0.25} value={spec.speed} disabled={!canEdit} data-testid="video-speed" className="w-full" onChange={(event) => setSpec({ ...spec, speed: Number(event.target.value) })} />}
            </Field>
            <Field label="How parts arrive">
              {(id) => (
                <Select id={id} data-testid="video-style" value={spec.style ?? ""} disabled={!canEdit} onChange={(event) => setSpec({ ...spec, style: (event.target.value || null) as MotionStyle | null })}>
                  <option value="">Brand default{brandStyle ? ` (${brandStyle.style})` : ""}</option>
                  {STYLES.map((item) => (
                    <option key={item.key} value={item.key}>
                      {item.label}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <Field label="Between scenes">
              {(id) => (
                <Select id={id} data-testid="video-transition" value={spec.transition ?? ""} disabled={!canEdit} onChange={(event) => setSpec({ ...spec, transition: (event.target.value || null) as SceneTransition | null })}>
                  <option value="">Brand default{brandStyle ? ` (${brandStyle.transition})` : ""}</option>
                  {TRANSITIONS.map((item) => (
                    <option key={item.key} value={item.key}>
                      {item.label}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          </div>
        </section>
        <section className="min-w-0 space-y-2">
          <h2 className="text-base font-semibold text-slate-900">Scenes</h2>
          <SceneEditor spec={spec} onChange={setSpec} disabled={!canEdit} />
        </section>
        {canEdit ? (
          <div className="sticky bottom-0 z-10 -mx-1 space-y-2 border-t border-slate-200 bg-white/95 px-1 py-3" data-testid="video-save-bar">
            <div className="flex flex-wrap gap-2">
              <Button data-testid="video-save" loading={save.isPending} disabled={!changed || busy} onClick={() => save.mutate()}>
                Save and render
              </Button>
              <Button variant="secondary" disabled={!changed} onClick={() => setSpec(stored)}>
                Undo changes
              </Button>
            </div>
            {jobLine}
          </div>
        ) : null}
      </div>
    </div>
  );
}

function VariantCard({ variant }: { variant: Variant }) {
  const post = useQuery({
    queryKey: keys.post(variant.post_id),
    queryFn: () => api.get<PostDetail>(`/posts/${variant.post_id}`),
    refetchInterval: (query) => (query.state.data?.assets[0]?.renditions[0]?.video ? false : 3000),
  });
  const asset = post.data?.assets[0];
  const poster = asset?.renditions[0]?.video?.poster.url;
  return (
    <div className="min-w-0 rounded-md border border-slate-200 p-2" data-testid="animation-variant">
      {poster ? <img src={poster} alt={`${variant.label}, poster frame`} className="h-40 w-full rounded bg-slate-100 object-contain" /> : <p className="flex h-40 items-center justify-center gap-2 text-sm text-slate-500"><Spinner /> Making it…</p>}
      <p className="mt-1 flex flex-wrap items-center justify-between gap-2 text-sm">
        <span className="font-medium text-slate-900">{variant.label}</span>
        {asset ? <Badge tone={asset.status === "ready" ? "success" : "warning"}>{asset.status === "ready" ? "Checks passed" : "Flagged"}</Badge> : null}
      </p>
      <Link to={`/posts/${variant.post_id}/video`} className="mt-1 inline-block text-sm font-medium text-indigo-700 hover:underline">
        Open
      </Link>
    </div>
  );
}

function CustomAnimation({ post, asset, brand, canEdit, setJobId, jobLine }: EditorProps) {
  const toast = useToast();
  const spec = asset.spec as AnimationSpec;
  const [speed, setSpeed] = useState(spec.speed);
  const [instruction, setInstruction] = useState("");
  const [variants, setVariants] = useState<Variant[] | null>(null);
  const settledSpeed = useDebounced(speed, 400);
  const preview = useQuery({
    queryKey: ["video-preview", post.id, asset.id, asset.version, settledSpeed],
    queryFn: () => api.post<Preview>(`/posts/${post.id}/assets/${asset.id}/video/preview`, { speed: settledSpeed }),
    staleTime: Infinity,
  });
  const report = asset.renditions[0]?.slides[0]?.preflight;
  const fail = (error: unknown) => toast.show(error instanceof ApiError ? error.message : "That did not start.", "error");
  const remix = useMutation({
    mutationFn: () => api.post<JobStarted>(`/posts/${post.id}/refine`, { target: "asset", asset_id: asset.id, instruction }),
    onSuccess: (started) => {
      setInstruction("");
      setJobId(started.job_id);
    },
    onError: fail,
  });
  const saveSpeed = useMutation({
    mutationFn: () => api.put<JobStarted>(`/posts/${post.id}/assets/${asset.id}/spec`, { spec: { ...spec, speed } }),
    onSuccess: (started) => setJobId(started.job_id),
    onError: fail,
  });
  const takes = useMutation({
    mutationFn: () => api.post<{ items: Variant[] }>(`/posts/${post.id}/animation/variants`),
    onSuccess: (made) => setVariants(made.items),
    onError: fail,
  });
  return (
    <div className="grid min-w-0 gap-5 lg:grid-cols-[minmax(0,1fr)_minmax(0,24rem)] lg:items-start">
      <div className="min-w-0 space-y-4">
        {preview.data ? <PreviewFrame preview={preview.data} /> : preview.isError ? <ErrorNote error={preview.error} onRetry={() => void preview.refetch()} /> : <p className="flex items-center gap-2 text-sm text-slate-600"><Spinner /> Loading the preview…</p>}
        <p className="text-xs text-slate-500" data-testid="video-preview-info">
          Live preview · loops every {(spec.loop_ms / speed / 1000).toFixed(1)} s · made in {spec.attempts} {spec.attempts === 1 ? "try" : "tries"}
        </p>
        <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4" data-testid="video-variants">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-base font-semibold text-slate-900">Variants</h2>
              <p className="text-sm text-slate-600">Three new takes of the same idea, each checked and saved as its own draft.</p>
            </div>
            <Button variant="secondary" data-testid="video-make-variants" loading={takes.isPending} disabled={!canEdit} onClick={() => takes.mutate()}>
              Make 3 variants
            </Button>
          </div>
          {variants ? (
            <div className="mt-3 grid min-w-0 gap-3 md:grid-cols-3">
              {variants.map((variant) => (
                <VariantCard key={variant.post_id} variant={variant} />
              ))}
            </div>
          ) : null}
        </section>
        <Exports post={post} asset={asset} brand={brand} canEdit={canEdit} onJob={setJobId} />
      </div>
      <div className="min-w-0 space-y-4">
        <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
          <h2 className="text-base font-semibold text-slate-900">The idea</h2>
          <p className="mt-1 whitespace-pre-wrap break-words text-sm text-slate-700" data-testid="animation-idea">
            {spec.prompt}
          </p>
          {spec.note ? <p className="mt-2 text-sm text-slate-600">{spec.note}</p> : null}
        </section>
        {report ? (
          <section className="min-w-0 rounded-lg border border-slate-200 bg-white p-4" data-testid="animation-checks">
            <ChecksList report={report} />
          </section>
        ) : null}
        {canEdit ? (
          <section className="min-w-0 space-y-3 rounded-lg border border-slate-200 bg-white p-4" data-testid="animation-remix">
            <Field label="Remix" hint="Say what to change. The agent rewrites it and the brand checks run again.">
              {(id) => <TextArea id={id} rows={3} data-testid="animation-remix-instruction" value={instruction} maxLength={1000} placeholder="Slower, and make the number bigger." onChange={(event) => setInstruction(event.target.value)} />}
            </Field>
            <Button data-testid="animation-remix-submit" loading={remix.isPending} disabled={instruction.trim().length < 2} onClick={() => remix.mutate()}>
              Remix
            </Button>
            <Field label={`Speed ${speed.toFixed(2)}×`}>
              {(id) => <input id={id} type="range" min={0.5} max={2} step={0.25} value={speed} data-testid="video-speed" className="w-full" onChange={(event) => setSpeed(Number(event.target.value))} />}
            </Field>
            <Button variant="secondary" data-testid="video-save" loading={saveSpeed.isPending} disabled={speed === spec.speed} onClick={() => saveSpeed.mutate()}>
              Save speed and export again
            </Button>
            {jobLine}
          </section>
        ) : null}
      </div>
    </div>
  );
}

export default function VideoEditorPage() {
  const { id = "" } = useParams();
  const { can } = useSession();
  const client = useQueryClient();
  // the run outlives the editor below, which remounts with each new version of the visual
  const [jobId, setJobId] = useState<string | null>(null);
  const jobLine = <JobLine jobId={jobId} onDone={() => void client.invalidateQueries({ queryKey: keys.post(id) })} />;
  const post = useQuery({ queryKey: keys.post(id), queryFn: () => api.get<PostDetail>(`/posts/${encodeURIComponent(id)}`) });
  const brand = useQuery({
    queryKey: keys.brand(post.data?.brand_id ?? ""),
    queryFn: () => api.get<BrandDetail>(`/brands/${encodeURIComponent(post.data?.brand_id ?? "")}`),
    enabled: Boolean(post.data?.brand_id),
  });
  const asset = useMemo(() => post.data?.assets.find((item) => item.selected) ?? post.data?.assets[0], [post.data]);

  if (post.isPending) {
    return (
      <p className="flex items-center gap-2 text-sm text-slate-600">
        <Spinner /> Loading the video…
      </p>
    );
  }
  if (post.isError) return <ErrorNote error={post.error} onRetry={() => void post.refetch()} />;
  const detail = post.data;
  const isVideo = asset && (asset.kind === "video" || asset.kind === "animation");
  return (
    <div className="mx-auto w-full min-w-0 max-w-6xl space-y-4" data-testid="video-editor">
      <header className="flex min-w-0 flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <Link to={`/posts/${detail.id}`} className="text-sm font-medium text-indigo-700 hover:underline">
            ← Back to the post
          </Link>
          <h1 className="mt-1 break-words text-xl font-semibold text-slate-900">{detail.title}</h1>
          <p className="text-sm text-slate-600">{asset?.kind === "animation" ? "Custom animation" : "Brand motion video"} · edits are saved as a new revision and go back to draft.</p>
        </div>
      </header>
      {!isVideo || !asset ? (
        <EmptyState
          testId="video-editor-empty"
          title={detail.working ? "The video is still being made" : "This post has no video yet"}
          text={detail.working ? "Come back in a moment; it appears here when it is ready." : "Open the post and choose “Make a video”."}
          action={
            <Link to={`/posts/${detail.id}`} className={linkButtonClass("primary")}>
              Open the post
            </Link>
          }
        />
      ) : asset.kind === "animation" ? (
        <CustomAnimation key={`${asset.id}-${asset.version}`} post={detail} asset={asset} brand={brand.data} canEdit={can("editor")} setJobId={setJobId} jobLine={jobLine} />
      ) : (
        <BrandVideo key={`${asset.id}-${asset.version}`} post={detail} asset={asset} brand={brand.data} canEdit={can("editor")} setJobId={setJobId} jobLine={jobLine} />
      )}
    </div>
  );
}
