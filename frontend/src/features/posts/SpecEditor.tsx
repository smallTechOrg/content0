// The form over an asset's spec: on-image text and data, mode, size per channel and visual type.
// Saving re-renders. Brand rules the edit would break are listed as warnings; structural errors block.
import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";

import { api } from "../../api/client";
import type { AnySpec, Asset, AssetSpecUpdate, Channel, CheckResult, DesignSystem, JobStarted, PostDetail, SlideSpec, VideoSpec, Visual, VisualType } from "../../api/types";
import { Button, ErrorNote, Field, Select, TextArea, TextInput } from "../../ui";
import { defaultSizeFor, visualName } from "../create/direction";
import { channelName, IssueList, issuesOf } from "./shared";
import { addSlide, CAROUSEL_MAX, CAROUSEL_MIN, cloneSpec, convertVisual, HOLD_MAX, HOLD_MIN, removeSlide, SCENES_MAX, SCENES_MIN, slidesOf, withSlide } from "./spec";

const ALL_VISUALS: VisualType[] = ["hero_number", "stat_rows", "compare_bars", "ranked_bars", "steps", "quote"];
const CHECK_DELAY_MS = 600;

type RowsProps<T> = {
  label: string;
  items: T[];
  min: number;
  max: number;
  blank: () => T;
  onChange: (items: T[]) => void;
  children: (item: T, set: (patch: Partial<T>) => void, index: number) => React.ReactNode;
};

function Rows<T>({ label, items, min, max, blank, onChange, children }: RowsProps<T>) {
  return (
    <div className="grid min-w-0 gap-2">
      {items.map((item, index) => (
        <div key={index} className="grid min-w-0 gap-2 rounded-md border border-slate-200 p-2" data-testid="spec-row">
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-medium text-slate-600">
              {label} {index + 1}
            </span>
            <button type="button" className="text-xs font-medium text-rose-700 hover:underline disabled:text-slate-400 disabled:no-underline" disabled={items.length <= min} onClick={() => onChange(items.filter((_, position) => position !== index))}>
              Remove
            </button>
          </div>
          {children(item, (patch) => onChange(items.map((current, position) => (position === index ? { ...current, ...patch } : current))), index)}
        </div>
      ))}
      <div>
        <Button size="sm" variant="secondary" data-testid="spec-row-add" disabled={items.length >= max} onClick={() => onChange([...items, blank()])}>
          Add {label.toLowerCase()}
        </Button>
      </div>
    </div>
  );
}

function NumberInput({ value, onChange, ...rest }: { value: number; onChange: (value: number) => void } & Omit<React.InputHTMLAttributes<HTMLInputElement>, "value" | "onChange">) {
  const [text, setText] = useState(String(value));
  useEffect(() => {
    setText((current) => (Number(current) === value ? current : String(value)));
  }, [value]);
  return (
    <TextInput
      type="number"
      inputMode="decimal"
      step="any"
      value={text}
      onChange={(event) => {
        setText(event.target.value);
        const parsed = Number(event.target.value);
        if (event.target.value !== "" && Number.isFinite(parsed)) onChange(parsed);
      }}
      {...rest}
    />
  );
}

function VisualFields({ visual, onChange }: { visual: Visual; onChange: (visual: Visual) => void }) {
  const pair = "grid min-w-0 gap-2 sm:grid-cols-2";
  switch (visual.type) {
    case "hero_number":
      return (
        <div className={pair}>
          <Field label="Number">{(id) => <TextInput id={id} data-testid="spec-visual-value" maxLength={24} value={visual.value} onChange={(event) => onChange({ ...visual, value: event.target.value })} />}</Field>
          <Field label="Caption under the number">{(id) => <TextInput id={id} data-testid="spec-visual-caption" maxLength={200} value={visual.caption} onChange={(event) => onChange({ ...visual, caption: event.target.value })} />}</Field>
        </div>
      );
    case "stat_rows":
      return (
        <Rows label="Row" items={visual.rows} min={1} max={6} blank={() => ({ value: "", percent: 0, caption: "" })} onChange={(rows) => onChange({ ...visual, rows })}>
          {(row, set) => (
            <div className="grid min-w-0 gap-2 sm:grid-cols-3">
              <TextInput aria-label="Number" placeholder="Number, e.g. 68%" maxLength={24} value={row.value} onChange={(event) => set({ value: event.target.value })} />
              <NumberInput aria-label="Share of the row filled, 0 to 100" placeholder="Filled, 0 to 100" min={0} max={100} value={row.percent} onChange={(percent) => set({ percent })} />
              <TextInput aria-label="Caption" placeholder="Caption" maxLength={160} value={row.caption} onChange={(event) => set({ caption: event.target.value })} />
            </div>
          )}
        </Rows>
      );
    case "compare_bars":
      return (
        <div className="grid min-w-0 gap-2">
          {visual.bars.map((bar, index) => (
            <div key={index} className="grid min-w-0 gap-2 rounded-md border border-slate-200 p-2 sm:grid-cols-3" data-testid="spec-row">
              <TextInput aria-label={`Bar ${index + 1} label`} placeholder={`Bar ${index + 1} label`} maxLength={60} value={bar.label} onChange={(event) => onChange({ ...visual, bars: visual.bars.map((item, position) => (position === index ? { ...item, label: event.target.value } : item)) })} />
              <TextInput aria-label={`Bar ${index + 1} number as shown`} placeholder="Number as shown" maxLength={24} value={bar.value_text} onChange={(event) => onChange({ ...visual, bars: visual.bars.map((item, position) => (position === index ? { ...item, value_text: event.target.value } : item)) })} />
              <NumberInput aria-label={`Bar ${index + 1} value`} placeholder="Value" value={bar.value} onChange={(value) => onChange({ ...visual, bars: visual.bars.map((item, position) => (position === index ? { ...item, value } : item)) })} />
            </div>
          ))}
          <div className={pair}>
            <Field label="Which bar changed">
              {(id) => (
                <Select id={id} value={String(visual.changed_index)} onChange={(event) => onChange({ ...visual, changed_index: Number(event.target.value) })}>
                  <option value="0">The first</option>
                  <option value="1">The second</option>
                </Select>
              )}
            </Field>
            <Field label="Axis label">{(id) => <TextInput id={id} maxLength={80} value={visual.axis_label ?? ""} onChange={(event) => onChange({ ...visual, axis_label: event.target.value || null })} />}</Field>
          </div>
          <label className="flex items-center gap-2 text-sm text-slate-700">
            <input type="checkbox" checked={visual.moved} onChange={(event) => onChange({ ...visual, moved: event.target.checked })} />
            The number moved (show the change)
          </label>
        </div>
      );
    case "ranked_bars":
      return (
        <div className="grid min-w-0 gap-2">
          <Rows label="Bar" items={visual.bars} min={1} max={12} blank={() => ({ label: "", value_text: "", value: 0 })} onChange={(bars) => onChange({ ...visual, bars, key_index: Math.min(visual.key_index, Math.max(0, bars.length - 1)) })}>
            {(bar, set) => (
              <div className="grid min-w-0 gap-2 sm:grid-cols-3">
                <TextInput aria-label="Label" placeholder="Label" maxLength={60} value={bar.label} onChange={(event) => set({ label: event.target.value })} />
                <TextInput aria-label="Number as shown" placeholder="Number as shown" maxLength={24} value={bar.value_text} onChange={(event) => set({ value_text: event.target.value })} />
                <NumberInput aria-label="Value" placeholder="Value" value={bar.value} onChange={(value) => set({ value })} />
              </div>
            )}
          </Rows>
          <Field label="The bar to bring out">
            {(id) => (
              <Select id={id} value={String(visual.key_index)} onChange={(event) => onChange({ ...visual, key_index: Number(event.target.value) })}>
                {visual.bars.map((bar, index) => (
                  <option key={index} value={index}>
                    {index + 1}. {bar.label || "(no label)"}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        </div>
      );
    case "steps":
      return (
        <Rows label="Step" items={visual.steps} min={1} max={10} blank={() => ({ title: "", detail: null })} onChange={(steps) => onChange({ ...visual, steps })}>
          {(step, set) => (
            <div className={pair}>
              <TextInput aria-label="Step title" placeholder="Title" maxLength={80} value={step.title} onChange={(event) => set({ title: event.target.value })} />
              <TextInput aria-label="Step detail" placeholder="Detail (optional)" maxLength={200} value={step.detail ?? ""} onChange={(event) => set({ detail: event.target.value || null })} />
            </div>
          )}
        </Rows>
      );
    case "quote":
      return (
        <div className="grid min-w-0 gap-2">
          <Field label="Quote">{(id) => <TextArea id={id} rows={3} data-testid="spec-visual-text" maxLength={400} value={visual.text} onChange={(event) => onChange({ ...visual, text: event.target.value })} />}</Field>
          <Field label="Who said it">{(id) => <TextInput id={id} maxLength={120} value={visual.attribution ?? ""} onChange={(event) => onChange({ ...visual, attribution: event.target.value || null })} />}</Field>
        </div>
      );
    default:
      return <p className="text-sm text-slate-600">This visual type has no editable fields here.</p>;
  }
}

function SlideFields({ slide, visualTypes, onChange }: { slide: SlideSpec; visualTypes: string[]; onChange: (slide: SlideSpec) => void }) {
  const types = visualTypes.includes(slide.visual.type) ? visualTypes : [slide.visual.type, ...visualTypes];
  return (
    <div className="grid min-w-0 gap-3">
      <div className="grid min-w-0 gap-3 sm:grid-cols-2">
        <Field label="Series label">{(id) => <TextInput id={id} data-testid="spec-series-label" maxLength={40} value={slide.series_label} onChange={(event) => onChange({ ...slide, series_label: event.target.value })} />}</Field>
        <Field label="Visual type">
          {(id) => (
            <Select id={id} data-testid="spec-visual-type" value={slide.visual.type} onChange={(event) => onChange({ ...slide, visual: convertVisual(event.target.value as VisualType, slide.visual) })}>
              {types.map((type) => (
                <option key={type} value={type}>
                  {visualName(type)}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </div>
      <Field label="Headline" hint={`${slide.headline.length} / 140`}>
        {(id) => <TextArea id={id} rows={2} data-testid="spec-headline" maxLength={140} value={slide.headline} onChange={(event) => onChange({ ...slide, headline: event.target.value })} />}
      </Field>
      <Field label="Highlight phrases" hint="One per line. Each must be words from the headline.">
        {(id) => (
          <TextArea
            id={id}
            rows={2}
            data-testid="spec-highlight"
            value={slide.highlight.join("\n")}
            onChange={(event) => onChange({ ...slide, highlight: event.target.value.split("\n") })}
          />
        )}
      </Field>
      <div className="rounded-md bg-slate-50 p-3">
        <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">{visualName(slide.visual.type)}</p>
        <VisualFields visual={slide.visual} onChange={(visual) => onChange({ ...slide, visual })} />
      </div>
      <div className="grid min-w-0 gap-3 sm:grid-cols-2">
        <Field label="Footer source">{(id) => <TextInput id={id} data-testid="spec-footer-source" value={slide.footer.source ?? ""} onChange={(event) => onChange({ ...slide, footer: { ...slide.footer, source: event.target.value || null } })} />}</Field>
        <Field label="Footer data basis">{(id) => <TextInput id={id} data-testid="spec-footer-basis" value={slide.footer.basis ?? ""} onChange={(event) => onChange({ ...slide, footer: { ...slide.footer, basis: event.target.value || null } })} />}</Field>
      </div>
    </div>
  );
}

/** Blank highlight lines are an artefact of typing: they never reach the server. */
function cleaned(asset: Asset, spec: AnySpec): AnySpec {
  let next = spec;
  slidesOf(asset.kind, spec).forEach((slide, index) => {
    const highlight = slide.highlight.map((phrase) => phrase.trim()).filter(Boolean);
    next = withSlide(asset.kind, next, index, { ...slide, highlight });
  });
  return next;
}

type Props = {
  post: PostDetail;
  asset: Asset;
  design: DesignSystem | null;
  startIndex: number;
  onStarted: () => Promise<void>;
  onClose: () => void;
};

export function SpecEditor({ post, asset, design, startIndex, onStarted, onClose }: Props) {
  const [spec, setSpec] = useState<AnySpec>(() => cloneSpec(asset.spec));
  const [mode, setMode] = useState(asset.mode);
  const startSizes = useMemo(() => {
    const sizes: Partial<Record<Channel, string>> = {};
    for (const channel of post.channels) {
      const rendered = asset.renditions.find((rendition) => rendition.channels.includes(channel));
      const key = rendered?.size_key ?? post.direction.sizes?.[channel];
      if (key) sizes[channel] = key;
    }
    return sizes;
  }, [asset.renditions, post.channels, post.direction.sizes]);
  const [sizes, setSizes] = useState(startSizes);
  const slides = slidesOf(asset.kind, spec);
  const [index, setIndex] = useState(Math.min(startIndex, Math.max(0, slides.length - 1)));
  const position = Math.min(index, Math.max(0, slides.length - 1));
  const slide = slides[position];
  const many = asset.kind !== "image";
  const scene = asset.kind === "video" ? (spec as VideoSpec).scenes?.[position] : undefined;
  const unit = asset.kind === "video" ? "Scene" : "Slide";
  const [low, high] = asset.kind === "video" ? [SCENES_MIN, SCENES_MAX] : [CAROUSEL_MIN, CAROUSEL_MAX];

  const update = useMemo<AssetSpecUpdate>(() => {
    const body: AssetSpecUpdate = { spec: cleaned(asset, spec) };
    if (mode && mode !== asset.mode) body.mode = mode;
    const changed: Partial<Record<Channel, string>> = {};
    for (const channel of post.channels) {
      const key = sizes[channel];
      if (key && key !== startSizes[channel]) changed[channel] = key;
    }
    if (Object.keys(changed).length > 0) body.sizes = changed;
    return body;
  }, [asset, spec, mode, sizes, startSizes, post.channels]);

  // the brand rules this edit would break, asked a moment after the last keystroke (no save, no render)
  const [settled, setSettled] = useState(update);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(update), CHECK_DELAY_MS);
    return () => window.clearTimeout(timer);
  }, [update]);
  const check = useQuery({
    queryKey: ["post", post.id, "check", asset.id, settled],
    queryFn: () => api.post<CheckResult>(`/posts/${post.id}/assets/${asset.id}/check`, settled),
    retry: false,
    staleTime: 60_000,
  });
  const checking = check.isFetching || settled !== update;
  const violations = check.data?.violations ?? [];
  const structural = issuesOf(check.error);

  const save = useMutation({
    mutationFn: () => api.put<JobStarted>(`/posts/${post.id}/assets/${asset.id}/spec`, update),
    onSuccess: async () => {
      await onStarted();
      onClose();
    },
  });
  const saveIssues = issuesOf(save.error);
  const modes = design ? Object.entries(design.modes) : [];
  const visualTypes = design ? design.visuals.allowed.map((visual) => visual.type as string) : ALL_VISUALS;

  return (
    <div data-testid="asset-edit-form" className="grid min-w-0 gap-4 rounded-md border border-indigo-200 bg-white p-3 sm:p-4">
      <h3 className="text-sm font-semibold text-slate-900">Edit the visual</h3>

      <div className="grid min-w-0 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        <Field label="Mode">
          {(id) => (
            <Select id={id} data-testid="spec-mode" value={mode} onChange={(event) => setMode(event.target.value)}>
              {modes.some(([key]) => key === mode) ? null : <option value={mode}>{mode || "As rendered"}</option>}
              {modes.map(([key, item]) => (
                <option key={key} value={key}>
                  {item.label || key}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {post.channels.map((channel) => {
          const fallback = design ? defaultSizeFor(design, channel) : undefined;
          const current = sizes[channel] ?? "";
          const known = design?.sizes ?? [];
          return (
            <Field key={channel} label={`Size for ${channelName(channel)}`}>
              {(id) => (
                <Select id={id} data-testid={`spec-size-${channel}`} value={current} onChange={(event) => setSizes({ ...sizes, [channel]: event.target.value })}>
                  {current === "" ? <option value="">{fallback ? `Default: ${fallback.label}` : "Default"}</option> : null}
                  {current !== "" && !known.some((size) => size.key === current) ? <option value={current}>{current}</option> : null}
                  {known.map((size) => (
                    <option key={size.key} value={size.key}>
                      {size.label} ({size.width} × {size.height})
                    </option>
                  ))}
                </Select>
              )}
            </Field>
          );
        })}
      </div>

      {many ? (
        <div className="flex min-w-0 flex-wrap items-center gap-2" data-testid="spec-slide-picker">
          {slides.map((_, slideIndex) => (
            <button
              key={slideIndex}
              type="button"
              data-testid={`spec-slide-${slideIndex}`}
              aria-pressed={slideIndex === position}
              onClick={() => setIndex(slideIndex)}
              className={`min-h-9 rounded-md border px-3 py-1 text-sm font-medium ${slideIndex === position ? "border-indigo-600 bg-indigo-50 text-indigo-800" : "border-slate-300 bg-white text-slate-700"}`}
            >
              {unit} {slideIndex + 1}
            </button>
          ))}
          <Button
            size="sm"
            variant="secondary"
            disabled={slides.length >= high}
            onClick={() => {
              setSpec(addSlide(asset.kind, spec, position));
              setIndex(position + 1);
            }}
          >
            Add {unit.toLowerCase()}
          </Button>
          <Button size="sm" variant="ghost" disabled={slides.length <= low} onClick={() => setSpec(removeSlide(asset.kind, spec, position))}>
            Remove this {unit.toLowerCase()}
          </Button>
        </div>
      ) : null}

      {slide ? <SlideFields slide={slide} visualTypes={visualTypes} onChange={(next) => setSpec(withSlide(asset.kind, spec, position, next))} /> : <p className="text-sm text-slate-600">This visual has nothing to edit.</p>}

      {scene ? (
        <Field label={`Scene ${position + 1} stays on screen (milliseconds)`} hint={`${HOLD_MIN} to ${HOLD_MAX}`}>
          {(id) => (
            <NumberInput
              id={id}
              data-testid="spec-hold-ms"
              min={HOLD_MIN}
              max={HOLD_MAX}
              step={100}
              value={scene.hold_ms}
              onChange={(hold) => {
                const video = spec as VideoSpec;
                setSpec({ ...video, scenes: video.scenes.map((scene, sceneIndex) => (sceneIndex === position ? { ...scene, hold_ms: Math.round(hold) } : scene)) });
              }}
            />
          )}
        </Field>
      ) : null}

      {violations.length > 0 ? (
        <div data-testid="asset-edit-violations" className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
          <p className="font-medium">{violations.length === 1 ? "This edit breaks a brand rule." : `This edit breaks ${violations.length} brand rules.`} You can save anyway: the render is then checked and flagged.</p>
          <ul className="mt-1 list-disc space-y-1 pl-5">
            {violations.map((violation, violationIndex) => (
              <li key={`${violation.rule}-${violationIndex}`} data-rule={violation.rule} className="break-words">
                {violation.message}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      {check.error ? (
        <div className="grid gap-2" data-testid="asset-edit-errors">
          {structural.length > 0 ? <IssueList issues={structural} testId="asset-edit-issues" /> : <ErrorNote error={check.error} onRetry={() => void check.refetch()} />}
        </div>
      ) : null}
      {save.error ? <div className="grid gap-2">{saveIssues.length > 0 ? <IssueList issues={saveIssues} testId="asset-save-issues" /> : <ErrorNote error={save.error} testId="asset-save-error" />}</div> : null}

      <div className="flex flex-wrap items-center gap-2">
        <Button data-testid="asset-save" loading={save.isPending} disabled={structural.length > 0 && !checking} onClick={() => save.mutate()}>
          {violations.length > 0 && !checking ? "Save anyway and render" : "Save and render"}
        </Button>
        <Button variant="secondary" data-testid="asset-edit-cancel" disabled={save.isPending} onClick={onClose}>
          Cancel
        </Button>
        <span className="text-xs text-slate-500" data-testid="asset-edit-check-state" data-checking={checking}>
          {checking ? "Checking the brand rules…" : check.error ? "" : violations.length === 0 ? "No brand rule is broken." : ""}
        </span>
      </div>
    </div>
  );
}
