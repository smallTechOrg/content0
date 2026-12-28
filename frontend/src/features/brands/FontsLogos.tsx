// Fonts and logos of a brand (wizard step 6, brand page tab). Only admins change them; everyone sees the state.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";

import type { BrandDetail, BrandFont, DesignSystem, LogoGround, Readiness } from "../../api/types";
import { keys } from "../../app/query";
import { useSession } from "../../app/session";
import { Badge, Button, ConfirmDialog, ErrorNote, Select, Spinner, useToast } from "../../ui";
import { brandApi, useBundledFonts } from "./api";
import { Mini, Section } from "./fields";
import { groundColor, namedFamilies } from "./model";

type Props = {
  brand: BrandDetail;
  /** The design system being edited (unsaved values count), or null when there is none yet. */
  design: DesignSystem | null;
};

const FILE_INPUT = "block w-full min-w-0 max-w-full text-sm text-slate-700 file:mr-3 file:rounded-md file:border file:border-slate-300 file:bg-white file:px-3 file:py-1.5 file:text-sm file:font-medium";

function weights(fonts: BrandFont[]): string {
  const low = Math.min(...fonts.map((font) => font.weight_min));
  const high = Math.max(...fonts.map((font) => font.weight_max));
  const italic = fonts.some((font) => font.style === "italic");
  return `${low === high ? `weight ${low}` : `weights ${low} to ${high}`}${italic ? ", with italic" : ""}`;
}

function Fonts({ brand, design }: Props) {
  const { can } = useSession();
  const admin = can("admin");
  const bundled = useBundledFonts();
  const client = useQueryClient();
  const toast = useToast();
  const [choice, setChoice] = useState("");
  const [removing, setRemoving] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const reload = () => void client.invalidateQueries({ queryKey: keys.brands });

  const named = design ? namedFamilies(design) : [];
  const families = [...new Set([...named, ...brand.fonts.map((font) => font.family)])];
  const missing = named.filter((family) => !brand.fonts.some((font) => font.family === family));
  const items = bundled.data?.items ?? [];
  // Preselect the bundled font that carries the name of a missing family.
  const suggested = items.find((font) => missing.includes(font.family))?.key ?? "";
  const selected = choice || suggested;

  const attach = useMutation({
    mutationFn: (key: string) => brandApi.attachBundled(brand.id, key),
    onSuccess: (list) => {
      setChoice("");
      reload();
      toast.show(`${list.items[0]?.family ?? "Font"} attached`, "success");
    },
  });
  const upload = useMutation({
    mutationFn: (file: File) => brandApi.uploadFont(brand.id, file),
    onSuccess: (font) => {
      reload();
      toast.show(`${font.family} uploaded`, "success");
    },
    onSettled: () => {
      if (fileInput.current) fileInput.current.value = "";
    },
  });
  const remove = useMutation({
    mutationFn: async (family: string) => {
      for (const font of brand.fonts.filter((item) => item.family === family)) await brandApi.deleteFont(brand.id, font.id);
    },
    onSuccess: () => {
      toast.show("Font removed", "success");
    },
    onSettled: () => {
      setRemoving(null);
      reload();
    },
  });

  return (
    <Section title="Fonts" hint="Images are drawn with real font files: one you upload, or a bundled open-licence font chosen by name." testId="fonts-section">
      {families.length === 0 ? <p className="text-sm text-slate-500">The design system names no font family yet. Add one under Type in the design system, or attach a font here first.</p> : null}
      <ul data-testid="font-list" className="min-w-0 space-y-2">
        {families.map((family) => {
          const files = brand.fonts.filter((font) => font.family === family);
          const state = files.length === 0 ? "missing" : files.some((font) => font.source === "upload") ? "uploaded" : "bundled";
          const isBundled = items.some((font) => font.family === family);
          return (
            <li key={family} data-testid="font-family" data-family={family} data-state={state} className="flex min-w-0 flex-wrap items-center justify-between gap-2 rounded-md border border-slate-200 bg-slate-50 px-3 py-2">
              <div className="min-w-0">
                <p className="break-words text-sm font-semibold text-slate-900">{family}</p>
                <p className="text-xs text-slate-600">
                  {state === "missing"
                    ? isBundled
                      ? "No file yet. This is a bundled font: attach it below, or it is attached when you save."
                      : "No file yet. Upload the font file below, or pick a bundled font and name it in the design system."
                    : weights(files)}
                  {named.includes(family) ? "" : " · not named by the design system"}
                </p>
              </div>
              <div className="flex shrink-0 items-center gap-2">
                <Badge tone={state === "missing" ? "danger" : "success"} data-testid="font-state">
                  {state === "missing" ? "Missing" : state === "uploaded" ? "Uploaded" : "Bundled font attached"}
                </Badge>
                {admin && state !== "missing" ? (
                  <Button variant="ghost" size="sm" onClick={() => setRemoving(family)}>
                    Remove
                  </Button>
                ) : null}
              </div>
            </li>
          );
        })}
      </ul>
      {admin ? (
        <div className="grid min-w-0 gap-4 md:grid-cols-2">
          <div className="min-w-0 rounded-md border border-slate-200 p-3">
            <p className="text-sm font-medium text-slate-800">Pick a bundled font</p>
            {bundled.isPending ? (
              <p className="mt-2 flex items-center gap-2 text-sm text-slate-600">
                <Spinner /> Loading the bundled fonts…
              </p>
            ) : bundled.isError ? (
              <div className="mt-2">
                <ErrorNote error={bundled.error} onRetry={() => void bundled.refetch()} />
              </div>
            ) : (
              <>
                <div className="mt-2 flex min-w-0 items-end gap-2">
                  <Mini label="Font" className="flex-1">
                    {(id) => (
                      <Select id={id} data-testid="font-bundled-select" value={selected} onChange={(event) => setChoice(event.target.value)}>
                        <option value="">Choose a font</option>
                        {items.map((font) => (
                          <option key={font.key} value={font.key}>
                            {font.family} ({font.licence})
                          </option>
                        ))}
                      </Select>
                    )}
                  </Mini>
                  <Button data-testid="font-bundled-add" className="shrink-0" loading={attach.isPending} disabled={!selected} onClick={() => attach.mutate(selected)}>
                    Attach
                  </Button>
                </div>
                <ul data-testid="font-bundled-list" className="mt-2 space-y-0.5 text-xs text-slate-600">
                  {items.map((font) => (
                    <li key={font.key}>
                      {font.family}: {font.weight_min === font.weight_max ? `weight ${font.weight_min}` : `weights ${font.weight_min} to ${font.weight_max}`}
                      {font.styles.includes("italic") ? ", italic" : ""} · {font.licence}
                    </li>
                  ))}
                </ul>
              </>
            )}
            {attach.isError ? (
              <div className="mt-2">
                <ErrorNote error={attach.error} testId="font-error" />
              </div>
            ) : null}
          </div>
          <div className="min-w-0 rounded-md border border-slate-200 p-3">
            <label htmlFor="font-upload-input" className="text-sm font-medium text-slate-800">
              Upload a font file
            </label>
            <p className="mt-0.5 text-xs text-slate-600">TTF, OTF or WOFF2. The family, style and weights are read from the file.</p>
            <input
              id="font-upload-input"
              ref={fileInput}
              type="file"
              accept=".ttf,.otf,.woff2,font/ttf,font/otf,font/woff2"
              data-testid="font-upload-input"
              disabled={upload.isPending}
              className={`mt-2 ${FILE_INPUT}`}
              onChange={(event) => {
                const file = event.target.files?.[0];
                if (file) upload.mutate(file);
              }}
            />
            {upload.isPending ? (
              <p className="mt-2 flex items-center gap-2 text-sm text-slate-600">
                <Spinner label="Uploading" /> Uploading…
              </p>
            ) : null}
            {upload.isError ? (
              <div className="mt-2">
                <ErrorNote error={upload.error} testId="font-error" />
              </div>
            ) : null}
          </div>
        </div>
      ) : (
        <p className="text-sm text-slate-600">Only admins attach and upload fonts.</p>
      )}
      {remove.isError ? <ErrorNote error={remove.error} /> : null}
      <ConfirmDialog open={removing !== null} title="Remove this font?" confirmLabel="Remove" danger busy={remove.isPending} onConfirm={() => removing && remove.mutate(removing)} onCancel={() => setRemoving(null)}>
        {removing} is removed from the brand. Posts cannot be made while the design system names a family with no file.
      </ConfirmDialog>
    </Section>
  );
}

const GROUND_TITLES: Record<LogoGround, string> = { light: "For light grounds", dark: "For dark grounds" };

function LogoSlot({ brand, design, ground, needed }: Props & { ground: LogoGround; needed: boolean }) {
  const { can } = useSession();
  const admin = can("admin");
  const client = useQueryClient();
  const toast = useToast();
  const fileInput = useRef<HTMLInputElement>(null);
  const [confirming, setConfirming] = useState(false);
  const logo = brand.logos.find((item) => item.ground === ground);
  const reload = () => void client.invalidateQueries({ queryKey: keys.brands });
  const upload = useMutation({
    mutationFn: (file: File) => brandApi.uploadLogo(brand.id, ground, file),
    onSuccess: () => {
      reload();
      toast.show("Logo uploaded", "success");
    },
    onSettled: () => {
      if (fileInput.current) fileInput.current.value = "";
    },
  });
  const remove = useMutation({
    mutationFn: () => brandApi.deleteLogo(brand.id, ground),
    onSuccess: () => toast.show("Logo removed", "success"),
    onSettled: () => {
      setConfirming(false);
      reload();
    },
  });
  const color = groundColor(design, ground);
  const inputId = `logo-${ground}-input`;
  return (
    <div data-testid={`logo-${ground}`} data-state={logo ? "present" : "missing"} className="min-w-0 rounded-md border border-slate-200 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label htmlFor={inputId} className="text-sm font-medium text-slate-800">
          {GROUND_TITLES[ground]}
        </label>
        <Badge tone={logo ? "success" : needed ? "warning" : "neutral"} data-testid={`logo-${ground}-state`}>
          {logo ? "Uploaded" : needed ? "Not uploaded yet" : "Not needed yet"}
        </Badge>
      </div>
      <div
        data-testid={`logo-${ground}-ground`}
        className={`mt-2 flex h-28 min-w-0 items-center justify-center rounded-md border border-slate-200 p-4 ${color ? "" : ground === "light" ? "bg-white" : "bg-slate-900"}`}
        style={color ? { backgroundColor: color } : undefined}
      >
        {logo ? (
          <img data-testid={`logo-${ground}-image`} src={`${logo.file.url}?v=${logo.file.id}`} alt={`Logo ${GROUND_TITLES[ground].toLowerCase()}`} className="max-h-full max-w-full object-contain" />
        ) : (
          <span className={`text-sm ${ground === "light" && !color ? "text-slate-400" : "text-slate-300 mix-blend-difference"}`}>No logo yet</span>
        )}
      </div>
      <p className="mt-1 text-xs text-slate-500">
        {color ? "Shown on the ground colour of the mode that uses it." : "No mode uses this ground yet; shown on a neutral ground."}
        {logo ? ` ${logo.format.toUpperCase()}, ${logo.width} × ${logo.height}.` : ""}
      </p>
      {admin ? (
        <>
          <input
            id={inputId}
            ref={fileInput}
            type="file"
            accept=".svg,.png,image/svg+xml,image/png"
            data-testid={inputId}
            disabled={upload.isPending}
            className={`mt-2 ${FILE_INPUT}`}
            onChange={(event) => {
              const file = event.target.files?.[0];
              if (file) upload.mutate(file);
            }}
          />
          <p className="mt-1 text-xs text-slate-500">SVG or PNG. {logo ? "A new file replaces this one." : ""}</p>
          {upload.isPending ? (
            <p className="mt-1 flex items-center gap-2 text-sm text-slate-600">
              <Spinner label="Uploading" /> Uploading…
            </p>
          ) : null}
          {upload.isError ? (
            <div className="mt-2">
              <ErrorNote error={upload.error} testId="logo-error" />
            </div>
          ) : null}
          {logo ? (
            <Button variant="ghost" size="sm" className="mt-1" onClick={() => setConfirming(true)}>
              Remove logo
            </Button>
          ) : null}
          {remove.isError ? <ErrorNote error={remove.error} /> : null}
        </>
      ) : null}
      <ConfirmDialog open={confirming} title="Remove this logo?" confirmLabel="Remove" danger busy={remove.isPending} onConfirm={() => remove.mutate()} onCancel={() => setConfirming(false)}>
        Until another one is uploaded, images in the modes that use this ground show the brand name as text.
      </ConfirmDialog>
    </div>
  );
}

export function FontsLogos({ brand, design, part }: Props & { part?: "fonts" | "logos" }) {
  const { can } = useSession();
  const needs = (ground: LogoGround) => Boolean(design && Object.values(design.modes).some((mode) => mode.logo_ground === ground));
  return (
    <div className="min-w-0 space-y-4">
      {part === "logos" ? null : <Fonts brand={brand} design={design} />}
      {part === "fonts" ? null : (
      <Section title="Logos" hint="One logo for light grounds and one for dark grounds. Each mode of the design system says which one it uses." testId="logos-section">
        <div className="grid min-w-0 gap-4 md:grid-cols-2">
          <LogoSlot brand={brand} design={design} ground="light" needed={needs("light")} />
          <LogoSlot brand={brand} design={design} ground="dark" needed={needs("dark")} />
        </div>
        {can("admin") ? null : <p className="text-sm text-slate-600">Only admins upload logos.</p>}
      </Section>
      )}
    </div>
  );
}

const CHECK_TONE = { ok: "text-emerald-700", bad: "text-rose-700", wait: "text-slate-500" } as const;

function ReadinessRow({ state, label, detail, testId }: { state: keyof typeof CHECK_TONE; label: string; detail: string; testId: string }) {
  return (
    <li data-testid={testId} data-state={state} className="flex min-w-0 items-start gap-2 px-3 py-2 text-sm">
      <span aria-hidden="true" className={`mt-0.5 w-4 shrink-0 text-center font-bold ${CHECK_TONE[state]}`}>
        {state === "ok" ? "✓" : state === "bad" ? "✕" : "○"}
      </span>
      <span className="min-w-0 break-words">
        <span className="font-medium text-slate-900">{label}</span> <span className="text-slate-600">{detail}</span>
      </span>
    </li>
  );
}

/** The readiness checklist: version, fonts, logos, issues. `saving` words the version row for the save step. */
export function ReadinessList({ readiness, saving = false }: { readiness: Readiness; saving?: boolean }) {
  const errors = readiness.issues.filter((issue) => issue.severity === "error");
  const warnings = readiness.issues.length - errors.length;
  const grounds = readiness.logos_missing.map((ground) => `${ground} grounds`).join(" and ");
  return (
    <ul data-testid="readiness-list" data-ready={readiness.ready ? "true" : "false"} className="min-w-0 divide-y divide-slate-100 rounded-md border border-slate-200 bg-white">
      <ReadinessRow
        testId="readiness-version"
        state={readiness.has_version ? "ok" : saving ? "wait" : "bad"}
        label="Version"
        detail={readiness.has_version ? (saving ? "Saving adds a new version; earlier ones are kept." : "A version is saved.") : saving ? "Saving creates version 1." : "Nothing is saved yet."}
      />
      <ReadinessRow
        testId="readiness-fonts"
        state={readiness.fonts_missing.length === 0 ? "ok" : "bad"}
        label="Fonts"
        detail={readiness.fonts_missing.length === 0 ? "Every font family has a file." : `No file for: ${readiness.fonts_missing.join(", ")}.`}
      />
      <ReadinessRow
        testId="readiness-logos"
        state={readiness.logos_missing.length === 0 ? "ok" : "wait"}
        label="Logos"
        detail={readiness.logos_missing.length === 0 ? "Every mode has its logo." : `No logo for ${grounds} yet. Until you upload one, the brand name is drawn as text in its place.`}
      />
      <ReadinessRow
        testId="readiness-issues"
        state={errors.length === 0 ? "ok" : "bad"}
        label="Issues"
        detail={errors.length === 0 ? (warnings > 0 ? `No errors. ${warnings === 1 ? "1 warning does" : `${warnings} warnings do`} not block saving.` : "No issues.") : errors.length === 1 ? "1 error blocks saving." : `${errors.length} errors block saving.`}
      />
    </ul>
  );
}
