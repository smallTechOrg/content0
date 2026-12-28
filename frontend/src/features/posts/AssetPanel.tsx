// The visual: options, sizes, slides or the video, its checks, the design note, edit and refine.
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { api, downloadUrl } from "../../api/client";
import type { Asset, DesignSystem, PostDetail, Rendition, Slide } from "../../api/types";
import { useMaking } from "../../app/session";
import { Badge, Button, ErrorNote, Tabs, TextArea, useToast } from "../../ui";
import { attachFiles, UPLOAD_ACCEPT } from "../upload/api";
import { ChecksList } from "./ChecksList";
import type { PostPanelProps } from "./context";
import { channelName, linkButtonClass, Section } from "./shared";
import { SpecEditor } from "./SpecEditor";

/** A brand-motion video and a custom animation both play as video (P3-B). */
export function isMotion(kind: Asset["kind"]): boolean {
  return kind === "video" || kind === "animation";
}

const ASSET_WORDS: Record<Asset["status"], string> = { ready: "Rendered", flagged: "A check failed", failed: "Could not be rendered" };

function slideFailed(slide: Slide): boolean {
  return !slide.preflight.passed;
}

function Thumb({ slide, label, active, testId, onClick }: { slide: Slide; label: string; active: boolean; testId: string; onClick: () => void }) {
  const failed = slideFailed(slide);
  return (
    <button
      type="button"
      data-testid={testId}
      data-failed={failed}
      aria-pressed={active}
      aria-label={failed ? `${label}, a check failed` : label}
      onClick={onClick}
      className={`relative w-20 shrink-0 overflow-hidden rounded-md border-2 bg-slate-100 sm:w-24 ${active ? "border-indigo-600" : failed ? "border-rose-400" : "border-slate-200"}`}
    >
      <img src={slide.image.url} alt="" loading="lazy" className="block h-auto w-full" />
      <span className="absolute bottom-0 left-0 rounded-tr bg-slate-900/70 px-1 text-[10px] font-medium text-white">{label}</span>
      {failed ? <span className="absolute right-0 top-0 rounded-bl bg-rose-600 px-1 text-[10px] font-semibold text-white">Failed</span> : null}
    </button>
  );
}

function seconds(ms: number): string {
  return `${(ms / 1000).toFixed(ms % 1000 === 0 ? 0 : 1)} s`;
}

function Media({ asset, rendition, slideIndex, onSlide }: { asset: Asset; rendition: Rendition; slideIndex: number; onSlide: (index: number) => void }) {
  const slide = rendition.slides[slideIndex];
  const video = rendition.video;
  const alt = asset.kind === "image" ? "The rendered image" : asset.kind === "carousel" ? `Slide ${slideIndex + 1} of ${rendition.slides.length}` : `Scene ${slideIndex + 1} of ${rendition.slides.length}`;
  return (
    <div className="grid min-w-0 gap-3">
      {isMotion(asset.kind) ? (
        video ? (
          <div className="grid min-w-0 gap-2">
            <video data-testid="asset-video" controls playsInline preload="metadata" poster={video.poster.url} src={video.mp4.url} className="max-h-[70vh] w-full rounded-md border border-slate-200 bg-slate-900" />
            <p className="text-xs text-slate-600" data-testid="video-info">
              {seconds(video.duration_ms)} · {video.fps} frames per second
              {video.motion_source === "preset" ? <span data-testid="video-default-motion"> · Default motion was used</span> : null}
              {video.motion_source === "brand" ? <span data-testid="video-brand-motion"> · Brand motion</span> : null}
              {video.motion_source === "animation" ? <span data-testid="video-animation"> · Custom animation, loops</span> : null}
            </p>
            {video.notes.filter((note) => !/default motion was used/i.test(note)).map((note, index) => (
              <p key={index} className="text-xs text-slate-600" data-testid="video-note">
                {note}
              </p>
            ))}
          </div>
        ) : (
          <p className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900" data-testid="video-missing">
            The video file for this size is missing. Render this visual again.
          </p>
        )
      ) : null}

      {asset.kind === "carousel" ? (
        <div className="flex min-w-0 gap-2 overflow-x-auto pb-1" data-testid="slide-strip">
          {rendition.slides.map((item, index) => (
            <Thumb key={item.index} slide={item} label={String(index + 1)} active={index === slideIndex} testId={`slide-${index}`} onClick={() => onSlide(index)} />
          ))}
        </div>
      ) : null}

      {slide && !isMotion(asset.kind) ? (
        <img data-testid="asset-image" src={slide.image.url} alt={alt} width={rendition.width} height={rendition.height} className="h-auto max-h-[75vh] w-full rounded-md border border-slate-200 bg-slate-100 object-contain" />
      ) : null}

      {isMotion(asset.kind) ? (
        <div className="min-w-0">
          <p className="mb-1 text-xs font-medium text-slate-600">Scenes (choose one to see its checks)</p>
          <div className="flex min-w-0 gap-2 overflow-x-auto pb-1" data-testid="scene-strip">
            {rendition.slides.map((item, index) => (
              <Thumb key={item.index} slide={item} label={String(index + 1)} active={index === slideIndex} testId={`scene-${index}`} onClick={() => onSlide(index)} />
            ))}
          </div>
        </div>
      ) : null}

      <div className="flex min-w-0 flex-wrap gap-2" data-testid="asset-downloads">
        {asset.kind === "image" && slide ? (
          <a href={downloadUrl(slide.image.url)} download data-testid="asset-download-png" className={linkButtonClass()}>
            Download PNG
          </a>
        ) : null}
        {asset.kind === "carousel" ? (
          <>
            {rendition.slides.map((item, index) => (
              <a key={item.index} href={downloadUrl(item.image.url)} download data-testid="asset-download-png" className={linkButtonClass()}>
                PNG {index + 1}
              </a>
            ))}
            {rendition.pdf ? (
              <a href={downloadUrl(rendition.pdf.url)} download data-testid="asset-download-pdf" className={linkButtonClass()}>
                Download PDF
              </a>
            ) : null}
          </>
        ) : null}
        {isMotion(asset.kind) && video ? (
          <>
            <a href={downloadUrl(video.mp4.url)} download data-testid="asset-download-mp4" className={linkButtonClass()}>
              Download MP4
            </a>
            <a href={downloadUrl(video.gif.url)} download data-testid="asset-download-gif" className={linkButtonClass()}>
              Download GIF
            </a>
          </>
        ) : null}
      </div>
    </div>
  );
}

/** An uploaded post's visual is the files given: replace them or add slides (P4-U). */
function UploadedFiles({ post, editable, onDetail }: Pick<PostPanelProps, "post" | "editable" | "onDetail">) {
  const toast = useToast();
  const send = useMutation({
    mutationFn: ({ files, replace }: { files: File[]; replace: boolean }) => attachFiles(post.id, files, replace),
    onSuccess: onDetail,
  });
  const latest = useMutation({
    mutationFn: () => api.post<PostDetail>(`/posts/${encodeURIComponent(post.id)}/figma-refresh`),
    onSuccess: (detail) => {
      onDetail(detail);
      toast.show(post.status === "draft" ? "The picture is up to date with Figma" : "Updated from Figma. The post needs approving again", "success");
    },
  });
  const busy = send.isPending || latest.isPending;
  const picker = (testId: string, label: string, replace: boolean, off = false) => (
    <label className={`${linkButtonClass()} ${editable && !busy && !off ? "cursor-pointer" : "cursor-not-allowed opacity-50"} focus-within:ring-2 focus-within:ring-indigo-400`}>
      <input
        type="file"
        className="sr-only"
        accept={UPLOAD_ACCEPT}
        multiple
        data-testid={testId}
        disabled={!editable || busy || off}
        onChange={(event) => {
          const files = Array.from(event.target.files ?? []);
          event.target.value = "";
          if (files.length > 0) send.mutate({ files, replace });
        }}
      />
      {send.isPending && send.variables?.replace === replace ? "Uploading…" : label}
    </label>
  );
  return (
    <div className="grid min-w-0 gap-2" data-testid="uploaded-files">
      {post.figma ? (
        <p className="min-w-0 break-words text-sm text-slate-700" data-testid="post-figma">
          From Figma: {post.figma.frames.join(", ")} in{" "}
          <a href={post.figma.url} target="_blank" rel="noopener noreferrer" className="font-medium text-indigo-700 hover:underline">
            {post.figma.file_name}
          </a>
          .{post.status === "published" ? "" : ` Changed it there? Get the latest here${post.status === "approved" || post.status === "scheduled" ? "; the post then needs approving again" : ""}.`}
        </p>
      ) : (
        <p className="text-sm text-slate-700">This post was uploaded, so its visual is the files you gave. Replace them, or add slides to a carousel.</p>
      )}
      <div className="flex flex-wrap gap-2">
        {post.figma && post.status !== "published" ? (
          <Button variant="secondary" data-testid="post-figma-refresh" disabled={!editable || send.isPending} loading={latest.isPending} onClick={() => latest.mutate()}>
            {latest.isPending ? "Asking Figma…" : "Get the latest from Figma"}
          </Button>
        ) : null}
        {picker("post-replace-files", "Replace files", true)}
        {picker("post-add-files", "Add slides", false, post.format === "video")}
      </div>
      {send.error ? <ErrorNote error={send.error} testId="post-upload-error" /> : null}
      {latest.error ? <ErrorNote error={latest.error} testId="post-figma-error" /> : null}
    </div>
  );
}

type Props = PostPanelProps & { design: DesignSystem | null };

export function AssetPanel({ post, editable, canEdit, onDetail, onJobStarted, refine, design }: Props) {
  const selected = post.assets.find((asset) => asset.selected) ?? post.assets[0];
  const [assetId, setAssetId] = useState<string | null>(null);
  const asset = post.assets.find((item) => item.id === assetId) ?? selected;
  const [sizeKey, setSizeKey] = useState<string | null>(null);
  const [slideIndex, setSlideIndex] = useState(0);
  const making = useMaking();
  const [panel, setPanel] = useState<"none" | "edit" | "refine">("none");
  const [instruction, setInstruction] = useState("");

  const select = useMutation({
    mutationFn: (id: string) => api.post<PostDetail>(`/posts/${post.id}/assets/${id}/select`),
    onSuccess: onDetail,
  });
  const sendRefine = useMutation({
    mutationFn: (id: string) => refine({ target: "asset", asset_id: id, instruction: instruction.trim() }),
    onSuccess: () => {
      setInstruction("");
      setPanel("none");
    },
  });

  if (!asset) {
    return (
      <Section title="Visual" testId="asset-panel">
        <p className="text-sm text-slate-600" data-testid="asset-empty">
          {post.working ? "The visual appears here when the agent has designed it." : "This post has no visual yet."}
        </p>
      </Section>
    );
  }

  const rendition = asset.renditions.find((item) => item.size_key === sizeKey) ?? asset.renditions[0];
  const shown = rendition ? Math.min(slideIndex, Math.max(0, rendition.slides.length - 1)) : 0;
  const slide = rendition?.slides[shown];
  // the stored spec cannot be read (posts/service.py): a form over it would start from nothing
  const unreadable = asset.error?.code === "spec_unreadable";
  const unit = asset.kind === "carousel" ? "slide" : isMotion(asset.kind) ? "scene" : "image";
  const otherFailures = rendition ? rendition.slides.filter((item, index) => index !== shown && slideFailed(item)).length : 0;

  return (
    <Section
      title="Visual"
      testId="asset-panel"
      actions={
        <>
          <Badge tone={asset.status === "ready" ? "success" : "danger"} data-testid="asset-status" data-status={asset.status}>
            {ASSET_WORDS[asset.status] ?? asset.status}
          </Badge>
          {asset.mode ? <Badge data-testid="asset-mode">Mode: {design?.modes[asset.mode]?.label || asset.mode}</Badge> : null}
        </>
      }
    >
      <div className="grid min-w-0 gap-4">
        {post.assets.length > 1 ? (
          <div className="min-w-0" data-testid="asset-options">
            <p className="mb-1 text-xs font-medium text-slate-600">Design options</p>
            <div className="flex min-w-0 flex-wrap items-start gap-3">
              {post.assets.map((option) => {
                const thumb = option.renditions[0]?.slides[0];
                const active = option.id === asset.id;
                return (
                  <button
                    key={option.id}
                    type="button"
                    data-testid={`asset-option-${option.option_index}`}
                    data-selected={option.selected}
                    aria-pressed={active}
                    onClick={() => {
                      setAssetId(option.id);
                      setSlideIndex(0);
                      setPanel("none");
                    }}
                    className={`w-28 overflow-hidden rounded-md border-2 bg-white text-left sm:w-36 ${active ? "border-indigo-600" : "border-slate-200"}`}
                  >
                    {thumb ? <img src={thumb.image.url} alt="" loading="lazy" className="block h-auto w-full bg-slate-100" /> : <span className="flex aspect-square items-center justify-center bg-slate-100 text-xs text-slate-500">Not rendered</span>}
                    <span className="flex flex-wrap items-center gap-1 px-2 py-1 text-xs font-medium text-slate-800">
                      Option {option.option_index + 1}
                      {option.selected ? (
                        <Badge tone="info" data-testid="asset-selected-mark">
                          Selected
                        </Badge>
                      ) : null}
                    </span>
                  </button>
                );
              })}
            </div>
            {!asset.selected && canEdit ? (
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <Button size="sm" data-testid="asset-select" loading={select.isPending} disabled={!editable} onClick={() => select.mutate(asset.id)}>
                  Use option {asset.option_index + 1}
                </Button>
                <span className="text-xs text-slate-500">The selected option is the one that is reviewed, approved and packed.</span>
              </div>
            ) : null}
            {select.error ? (
              <div className="mt-2">
                <ErrorNote error={select.error} />
              </div>
            ) : null}
          </div>
        ) : null}

        {asset.status === "failed" || asset.error ? (
          <div role="alert" data-testid="asset-error" className="rounded-md border border-rose-200 bg-rose-50 p-3 text-sm text-rose-900">
            <p className="font-medium">{asset.error?.message ?? "This visual could not be rendered."}</p>
            {asset.error?.hint ? <p className="mt-1 text-rose-800">{asset.error.hint}</p> : null}
          </div>
        ) : null}

        {asset.renditions.length > 0 && rendition ? (
          <>
            <Tabs
              label="Sizes"
              testIdPrefix="rendition"
              active={rendition.size_key}
              onChange={(key) => setSizeKey(key)}
              tabs={asset.renditions.map((item) => ({
                key: item.size_key,
                label: `${item.label} · ${item.channels.map(channelName).join(", ") || "no channel"}${item.preflight.failed > 0 ? " · failed check" : ""}`,
              }))}
            />
            <div className="grid min-w-0 gap-5 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
              <div className="min-w-0">
                <p className="mb-2 text-xs text-slate-500" data-testid="rendition-info">
                  {rendition.width} × {rendition.height} px · for {rendition.channels.map(channelName).join(", ") || "no channel"}
                </p>
                <Media asset={asset} rendition={rendition} slideIndex={shown} onSlide={setSlideIndex} />
              </div>
              <div className="grid min-w-0 content-start gap-4">
                {slide ? (
                  <div className="min-w-0">
                    {asset.kind !== "image" ? (
                      <p className="mb-1 text-xs text-slate-500">
                        Checks of {unit} {shown + 1}
                      </p>
                    ) : null}
                    <ChecksList report={slide.preflight} />
                    {otherFailures > 0 ? (
                      <p className="mt-2 rounded-md border border-rose-200 bg-rose-50 px-2 py-1 text-sm text-rose-900" data-testid="preflight-other-failures">
                        {otherFailures === 1 ? `A check also failed on another ${unit}.` : `Checks also failed on ${otherFailures} other ${unit}s.`} They are marked "Failed" in the strip.
                      </p>
                    ) : null}
                  </div>
                ) : null}
                {asset.design_note ? (
                  <div className="min-w-0">
                    <h3 className="text-sm font-semibold text-slate-900">Design note</h3>
                    <p data-testid="design-note" className="mt-1 whitespace-pre-line break-words text-sm text-slate-700">
                      {asset.design_note}
                    </p>
                  </div>
                ) : null}
              </div>
            </div>
          </>
        ) : (
          <p className="text-sm text-slate-600" data-testid="asset-not-rendered">
            Nothing has been rendered for this visual.
          </p>
        )}

        {canEdit && post.uploaded ? <UploadedFiles post={post} editable={editable} onDetail={onDetail} /> : null}
        {canEdit && unreadable && !post.uploaded ? (
          <p className="text-sm text-slate-700" data-testid="asset-unreadable">
            This visual cannot be edited or refined. Use "Change direction and regenerate" above to make it again.
          </p>
        ) : null}
        {canEdit && !unreadable && !post.uploaded ? (
          <div className="grid min-w-0 gap-3">
            {panel === "none" ? (
              <div className="flex flex-wrap gap-2">
                {isMotion(asset.kind) ? (
                  <Link to={`/posts/${post.id}/video`} data-testid="asset-open-editor" className={linkButtonClass("primary")}>
                    Open the video editor
                  </Link>
                ) : null}
                {asset.kind === "animation" ? null : (
                  <Button variant="secondary" data-testid="asset-edit" disabled={!editable} onClick={() => setPanel("edit")}>
                    Edit
                  </Button>
                )}
                {making ? (
                  <Button variant="secondary" data-testid="asset-refine" disabled={!editable} onClick={() => setPanel("refine")}>
                    {asset.kind === "animation" ? "Remix" : "Refine"}
                  </Button>
                ) : null}
              </div>
            ) : null}
            {panel === "edit" ? <SpecEditor key={`${asset.id}-${asset.version}`} post={post} asset={asset} design={design} startIndex={shown} onStarted={onJobStarted} onClose={() => setPanel("none")} /> : null}
            {panel === "refine" ? (
              <div className="grid min-w-0 gap-2 rounded-md bg-slate-50 p-3" data-testid="asset-refine-form">
                <label className="text-sm font-medium text-slate-800" htmlFor="asset-refine-instruction">
                  What should change on the visual?
                </label>
                <TextArea id="asset-refine-instruction" data-testid="asset-refine-instruction" rows={2} maxLength={1000} placeholder={'For example: "Make it a ranked chart" or "Lead with the 68%".'} value={instruction} disabled={sendRefine.isPending} onChange={(event) => setInstruction(event.target.value)} />
                {sendRefine.error ? <ErrorNote error={sendRefine.error} /> : null}
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" data-testid="asset-refine-submit" loading={sendRefine.isPending} disabled={instruction.trim().length < 2 || !editable} onClick={() => sendRefine.mutate(asset.id)}>
                    Refine the visual
                  </Button>
                  <Button size="sm" variant="secondary" disabled={sendRefine.isPending} onClick={() => setPanel("none")}>
                    Cancel
                  </Button>
                </div>
              </div>
            ) : null}
          </div>
        ) : null}
      </div>
    </Section>
  );
}
