// A sample image rendered from the unsaved design system, with its check list (POST /api/brands/{id}/preview).
import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";

import type { DesignSystem, PreflightReport, RuleResult } from "../../api/types";
import { Badge, Button, ErrorNote, Select } from "../../ui";
import type { BadgeTone } from "../../ui";
import { brandApi } from "./api";
import { Mini } from "./fields";
import { cleanDesign, words } from "./model";

const ORDER: Record<RuleResult["status"], number> = { fail: 0, warn: 1, pass: 2, skipped: 3 };
const LABELS: Record<RuleResult["status"], string> = { pass: "Passed", fail: "Failed", warn: "Warning", skipped: "Skipped" };
const TONES: Record<RuleResult["status"], BadgeTone> = { pass: "success", fail: "danger", warn: "warning", skipped: "neutral" };

/** One row per rule; failures first. */
export function PreflightList({ report }: { report: PreflightReport }) {
  const results = [...report.results].sort((a, b) => ORDER[a.status] - ORDER[b.status]);
  const failed = results.filter((result) => result.status === "fail").length;
  return (
    <div className="min-w-0">
      <Badge tone={failed ? "danger" : "success"} data-testid="preflight-summary">
        {failed === 0 ? "All checks passed" : failed === 1 ? "1 check failed" : `${failed} checks failed`}
      </Badge>
      <ul data-testid="preflight-list" className="mt-2 divide-y divide-slate-100 rounded-md border border-slate-200 bg-white">
        {results.map((result) => (
          <li key={result.rule} data-testid={`preflight-rule-${result.rule}`} data-status={result.status} className="flex min-w-0 items-start gap-2 px-2 py-1.5 text-sm">
            <Badge tone={TONES[result.status]} className="shrink-0">
              {LABELS[result.status]}
            </Badge>
            <span className="min-w-0 break-words">
              <span className="font-medium text-slate-900">{result.label}</span>
              {result.message ? <span className="text-slate-600"> — {result.message}</span> : null}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

type Props = {
  brandId: string;
  design: DesignSystem;
  /** Render one sample as soon as the panel shows. */
  autoRender?: boolean;
  /** Render again by itself a moment after the design system changes (Brand settings). */
  live?: boolean;
};

export function PreviewPanel({ brandId, design, autoRender = false, live = false }: Props) {
  const modes = Object.keys(design.modes);
  const visuals = design.visuals.allowed.map((visual) => visual.type);
  const [visualChoice, setVisual] = useState("");
  const [modeChoice, setMode] = useState("");
  const [sizeChoice, setSize] = useState("");
  // A choice that no longer exists in the design system falls back to the first one that does.
  const visual = visuals.find((item) => item === visualChoice) ?? visuals[0] ?? "";
  const mode = modes.includes(modeChoice) ? modeChoice : design.default_mode && modes.includes(design.default_mode) ? design.default_mode : (modes[0] ?? "");
  const size = design.sizes.some((item) => item.key === sizeChoice) ? sizeChoice : design.sizes.some((item) => item.key === design.default_size) ? design.default_size : (design.sizes[0]?.key ?? "");

  const render = useMutation({
    mutationFn: () => brandApi.preview(brandId, { design_system: cleanDesign(design), visual_type: visual, mode, size_key: size }),
  });
  const ready = Boolean(visual && mode && size);
  const started = useRef(false);
  const { mutate } = render;
  useEffect(() => {
    if (autoRender && ready && !started.current) {
      started.current = true;
      mutate();
    }
  }, [autoRender, ready, mutate]);
  // Live preview: one render 1.2 s after the last change (and after a choice of visual, mode or size).
  const signature = live ? JSON.stringify([design, visual, mode, size]) : "";
  const first = useRef(true);
  useEffect(() => {
    if (!live || !ready) return;
    if (first.current) {
      first.current = false;
      mutate();
      return;
    }
    const timer = window.setTimeout(() => mutate(), 1200);
    return () => window.clearTimeout(timer);
  }, [live, ready, signature, mutate]);

  return (
    <section data-testid="design-preview" className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
      <h3 className="text-base font-semibold text-slate-900">Preview</h3>
      <p className="mt-0.5 text-sm text-slate-600">{live ? "Updates as you edit. " : ""}A sample image with the values on this page, before you save them. The text is placeholder text.</p>
      <div className="mt-3 grid min-w-0 gap-2 sm:grid-cols-3">
        <Mini label="Visual">
          {(id) => (
            <Select id={id} value={visual} data-testid="preview-visual" onChange={(event) => setVisual(event.target.value)}>
              {visuals.length === 0 ? <option value="">No visual allowed</option> : null}
              {visuals.map((item) => (
                <option key={item} value={item}>
                  {words(item)}
                </option>
              ))}
            </Select>
          )}
        </Mini>
        <Mini label="Mode">
          {(id) => (
            <Select id={id} value={mode} data-testid="preview-mode" onChange={(event) => setMode(event.target.value)}>
              {modes.length === 0 ? <option value="">No mode yet</option> : null}
              {modes.map((key) => (
                <option key={key} value={key}>
                  {design.modes[key]?.label || key}
                </option>
              ))}
            </Select>
          )}
        </Mini>
        <Mini label="Size">
          {(id) => (
            <Select id={id} value={size} data-testid="preview-size" onChange={(event) => setSize(event.target.value)}>
              {design.sizes.length === 0 ? <option value="">No size yet</option> : null}
              {design.sizes.map((item) => (
                <option key={item.key} value={item.key}>
                  {item.label || item.key} ({item.width} × {item.height})
                </option>
              ))}
            </Select>
          )}
        </Mini>
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <Button data-testid="preview-render" variant="secondary" loading={render.isPending} disabled={!ready} onClick={() => render.mutate()}>
          Render a sample
        </Button>
        {!ready ? <span className="text-sm text-slate-500">Add a mode, a size and an allowed visual to see a preview.</span> : null}
        {render.isPending ? <span className="text-sm text-slate-600">Rendering…</span> : null}
      </div>
      {render.isError ? (
        <div className="mt-3" data-testid="preview-error">
          <ErrorNote error={render.error} onRetry={() => render.mutate()} retryTestId="preview-retry" />
          <p className="mt-1 text-xs text-slate-500">A preview that fails does not stop you from saving.</p>
        </div>
      ) : null}
      {render.data && !render.isPending ? (
        <div className="mt-3 min-w-0 space-y-4">
          <img data-testid="preview-image" src={render.data.image.url} alt="Sample image rendered with this design system" className="h-auto w-full max-w-md rounded-md border border-slate-200" />
          <PreflightList report={render.data.preflight} />
        </div>
      ) : null}
    </section>
  );
}
