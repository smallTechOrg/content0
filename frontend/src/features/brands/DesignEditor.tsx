// The design-system editor: one section per part of the schema (spec/ui.md, wizard step 5). Everything shown
// comes from the design system being edited; nothing here knows a brand, a colour or a font family.
import type { ReactNode } from "react";
import { useState } from "react";

import type {
  Align,
  AnatomyPart,
  Channel,
  ColorRole,
  DesignIssue,
  DesignSystem,
  Flow,
  LogoGround,
  PreflightRule,
  Slot,
  TextCase,
  TextRoleName,
  VisualType,
} from "../../api/types";
import { Badge, Button, Select, Spinner, TextInput } from "../../ui";
import { Check, Mini, NumberInput, ProvenanceChip, Row, Section, StringList } from "./fields";
import type { Draft, OptionSpec } from "./model";
import {
  ALIGNS,
  ANATOMY_PARTS,
  CHANNEL_LABELS,
  CHANNELS,
  COLOR_ROLES,
  contrast,
  defaultAllowedVisual,
  defaultTextRole,
  describeColorRule,
  edit,
  editedSince,
  emptyRegion,
  FLOWS,
  groupProvenance,
  hexOf,
  isHex,
  keyFor,
  PREFLIGHT_RULES,
  REQUIRED_COLOR_ROLES,
  REQUIRED_TEXT_ROLES,
  SLOTS,
  splitIssues,
  TEXT_CASES,
  TEXT_ROLES,
  tokenFor,
  VISUAL_OPTIONS,
  VISUAL_TYPES,
  words,
} from "./model";

type Props = {
  draft: Draft;
  onChange: (design: DesignSystem) => void;
  disabled?: boolean;
  sourceTitle: (id: string | undefined) => string;
  /** Families offered while typing an allowed family: the bundled fonts and the brand's uploaded ones. */
  familySuggestions: string[];
  /** Sentences from the sources the schema does not cover (from the proposal). */
  unmapped?: string[];
  /** Only these sections (Brand settings shows a few per screen); all when left out. */
  only?: DesignSectionKey[];
};

export type DesignSectionKey = "colours" | "modes" | "type" | "sizes" | "margins" | "anatomy" | "visuals" | "copy" | "checks" | "unmapped" | "motion";

type SectionProps = { design: DesignSystem; change: (fn: (copy: DesignSystem) => void) => void; disabled: boolean };

export function DesignEditor({ draft, onChange, disabled = false, sourceTitle, familySuggestions, unmapped = [], only }: Props) {
  const show = (key: DesignSectionKey) => !only || only.includes(key);
  const design = draft.design;
  const change = (fn: (copy: DesignSystem) => void) => onChange(edit(design, fn));
  const chip = (...fields: (keyof DesignSystem)[]): ReactNode => {
    const prefixes = fields.map((field) => `/design_system/${field}`);
    return <ProvenanceChip provenance={groupProvenance(draft.provenance, prefixes, editedSince(draft, prefixes))} sourceTitle={sourceTitle} />;
  };
  const shared: SectionProps = { design, change, disabled };

  return (
    <div data-testid="design-editor" className="min-w-0 space-y-4">
      {show("colours") ? (
      <Section title="Colours" hint="Every colour an image may use." chip={chip("palette")} testId="design-section-colours">
        <Palette {...shared} />
      </Section>
      ) : null}
      {show("modes") ? (
      <Section title="Modes" hint="Which colour plays which role. Each mode is one look, for example light or dark." chip={chip("modes", "default_mode", "color_rules")} testId="design-section-modes">
        <Modes {...shared} />
      </Section>
      ) : null}
      {show("type") ? (
      <Section title="Type" hint="The font families and how each kind of text is set." chip={chip("fonts", "text_roles")} testId="design-section-type">
        <Type {...shared} familySuggestions={familySuggestions} />
      </Section>
      ) : null}
      {show("sizes") ? (
      <Section title="Sizes" hint="The image sizes per platform." chip={chip("sizes", "default_size")} testId="design-section-sizes">
        <Sizes {...shared} />
      </Section>
      ) : null}
      {show("margins") ? (
      <Section title="Margins and shapes" chip={chip("margins", "shapes", "effects")} testId="design-section-margins">
        <MarginsShapes {...shared} />
      </Section>
      ) : null}
      {show("anatomy") ? (
      <Section title="Layout" hint="The parts of an image, from top to bottom." chip={chip("anatomy")} testId="design-section-anatomy">
        <AnatomyRegions {...shared} />
      </Section>
      ) : null}
      {show("visuals") ? (
      <Section title="Visuals" hint="The kinds of chart or figure a post may use, and when." chip={chip("visuals")} testId="design-section-visuals">
        <VisualsSection {...shared} />
      </Section>
      ) : null}
      {show("copy") ? (
      <Section title="Copy rules" hint="Rules for the words on the image." chip={chip("copy_rules")} testId="design-section-copy">
        <CopyRulesSection {...shared} />
      </Section>
      ) : null}
      {show("checks") ? (
      <Section title="Brand checks" hint="What every image is checked for before it can be approved." chip={chip("preflight", "process")} testId="design-section-checks">
        <Checks {...shared} />
      </Section>
      ) : null}
      {show("motion") ? (
        <Section title="Motion" hint="How the brand moves in every video: how parts arrive, the easing, the stagger between items, the change between scenes." chip={chip("motion")} testId="design-section-motion">
          <MotionSection {...shared} />
        </Section>
      ) : null}
      {show("unmapped") ? (
      <Section title="Could not be expressed" hint="Guidance in your sources that the design system has no field for. Keep it in mind when reviewing posts.">
        {unmapped.length === 0 ? (
          <p data-testid="unmapped-list" className="text-sm text-slate-500">
            Nothing was left out.
          </p>
        ) : (
          <ul data-testid="unmapped-list" className="list-disc space-y-1 pl-5 text-sm text-slate-700">
            {unmapped.map((sentence, index) => (
              <li key={index} className="break-words">
                {sentence}
              </li>
            ))}
          </ul>
        )}
      </Section>
      ) : null}
    </div>
  );
}

// --- colours ------------------------------------------------------------------------------------------

function Palette({ design, change, disabled }: SectionProps) {
  const referenced = (token: string) => Object.values(design.modes).some((mode) => Object.values(mode.roles).includes(token));
  return (
    <>
      {design.palette.length === 0 ? <p className="text-sm text-slate-500">No colours yet. Add at least two: a ground and a text colour.</p> : null}
      {design.palette.map((color, index) => (
        <Row
          key={index}
          testId="palette-row"
          disabled={disabled}
          removeLabel={`Remove ${color.name || "colour"}`}
          onRemove={() =>
            change((copy) => {
              copy.palette.splice(index, 1);
              for (const mode of Object.values(copy.modes)) {
                for (const role of COLOR_ROLES) if (mode.roles[role] === color.token) delete mode.roles[role];
              }
            })
          }
        >
          <div className="grid min-w-0 grid-cols-[2.5rem_minmax(0,1fr)] gap-2 sm:grid-cols-[2.5rem_minmax(0,1fr)_7.5rem_minmax(0,1.4fr)]">
            <div className="min-w-0 self-end">
              {(
                <input
                  type="color"
                  data-testid="palette-swatch"
                  aria-label={`Pick ${color.name || "colour"}`}
                  className="block h-9 w-10 cursor-pointer rounded border border-slate-300 bg-white p-0.5 disabled:cursor-default"
                  value={isHex(color.hex) ? color.hex.toLowerCase() : "#000000"}
                  disabled={disabled}
                  onChange={(event) => change((copy) => void (copy.palette[index]!.hex = event.target.value.toUpperCase()))}
                />
              )}
            </div>
            <Mini label="Name">
              {(id) => (
                <TextInput
                  id={id}
                  data-testid="palette-name"
                  value={color.name}
                  maxLength={80}
                  disabled={disabled}
                  onChange={(event) =>
                    change((copy) => {
                      const item = copy.palette[index]!;
                      item.name = event.target.value;
                      // The token follows the name until a mode points at it.
                      if (!referenced(item.token)) item.token = tokenFor(item.name, copy.palette.filter((_, at) => at !== index).map((other) => other.token));
                    })
                  }
                />
              )}
            </Mini>
            <Mini label="Hex" className="col-span-2 sm:col-span-1">
              {(id) => (
                <TextInput
                  id={id}
                  data-testid="palette-hex"
                  value={color.hex}
                  maxLength={7}
                  spellCheck={false}
                  disabled={disabled}
                  aria-invalid={!isHex(color.hex)}
                  className={isHex(color.hex) ? "font-mono" : "border-rose-400 font-mono"}
                  onChange={(event) => change((copy) => void (copy.palette[index]!.hex = event.target.value.trim()))}
                />
              )}
            </Mini>
            <Mini label="Usage" className="col-span-2 sm:col-span-1">
              {(id) => <TextInput id={id} data-testid="palette-usage" value={color.usage} disabled={disabled} onChange={(event) => change((copy) => void (copy.palette[index]!.usage = event.target.value))} />}
            </Mini>
          </div>
          {!isHex(color.hex) ? <p className="mt-1 text-xs text-rose-700">Write the colour as # and six characters, for example #1A2B3C.</p> : null}
        </Row>
      ))}
      {disabled ? null : (
        <Button
          variant="secondary"
          size="sm"
          data-testid="palette-add"
          disabled={design.palette.length >= 24}
          onClick={() =>
            change((copy) => {
              const name = `Colour ${copy.palette.length + 1}`;
              copy.palette.push({ token: tokenFor(name, copy.palette.map((item) => item.token)), name, hex: "#000000", usage: "" });
            })
          }
        >
          Add a colour
        </Button>
      )}
    </>
  );
}

// --- modes --------------------------------------------------------------------------------------------

function ContrastFigure({ label, ratio, testId }: { label: string; ratio: number | null; testId: string }) {
  if (ratio === null) {
    return (
      <span data-testid={testId} className="text-xs text-slate-500">
        {label}: choose both colours
      </span>
    );
  }
  const tone = ratio >= 4.5 ? "success" : ratio >= 3 ? "warning" : "danger";
  return (
    <Badge tone={tone} data-testid={testId}>
      {label}: {ratio.toFixed(1)}:1
    </Badge>
  );
}

function Modes({ design, change, disabled }: SectionProps) {
  const [label, setLabel] = useState("");
  const keys = Object.keys(design.modes);
  const addMode = () => {
    const text = label.trim();
    if (!text) return;
    change((copy) => {
      const key = keyFor(text, Object.keys(copy.modes));
      copy.modes[key] = { label: text, logo_ground: Object.keys(copy.modes).length === 0 ? "light" : "dark", roles: {} };
      if (!copy.default_mode) copy.default_mode = key;
    });
    setLabel("");
  };
  return (
    <>
      {keys.length === 0 ? <p className="text-sm text-slate-500">No mode yet. Add one and give its ground, text and highlight a colour.</p> : null}
      {keys.map((key) => {
        const mode = design.modes[key]!;
        const ground = hexOf(design, mode.roles.ground);
        return (
          <div key={key} data-testid={`mode-${key}`} className="min-w-0 rounded-md border border-slate-200 bg-slate-50 p-3">
            <div className="grid min-w-0 gap-2 sm:grid-cols-[minmax(0,1fr)_11rem_auto_auto] sm:items-end">
              <Mini label="Mode name">{(id) => <TextInput id={id} value={mode.label} disabled={disabled} onChange={(event) => change((copy) => void (copy.modes[key]!.label = event.target.value))} />}</Mini>
              <Mini label="Logo to use">
                {(id) => (
                  <Select id={id} value={mode.logo_ground} disabled={disabled} data-testid={`mode-${key}-logo-ground`} onChange={(event) => change((copy) => void (copy.modes[key]!.logo_ground = event.target.value as LogoGround))}>
                    <option value="light">For light grounds</option>
                    <option value="dark">For dark grounds</option>
                  </Select>
                )}
              </Mini>
              <label className="flex items-center gap-2 pb-2 text-sm text-slate-800">
                <input type="radio" name="default-mode" className="h-4 w-4" checked={design.default_mode === key} disabled={disabled} onChange={() => change((copy) => void (copy.default_mode = key))} />
                Default
              </label>
              {disabled ? null : (
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() =>
                    change((copy) => {
                      delete copy.modes[key];
                      if (copy.default_mode === key) copy.default_mode = Object.keys(copy.modes)[0] ?? null;
                    })
                  }
                >
                  Remove mode
                </Button>
              )}
            </div>
            <div className="mt-3 grid min-w-0 grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {COLOR_ROLES.map((role) => {
                const token = mode.roles[role] ?? "";
                const hex = hexOf(design, token);
                const required = REQUIRED_COLOR_ROLES.includes(role);
                return (
                  <Mini key={role} label={`${words(role)}${required ? " (needed)" : ""}`}>
                    {(id) => (
                      <div className="flex min-w-0 items-center gap-2">
                        <span aria-hidden="true" className="h-6 w-6 shrink-0 rounded border border-slate-300 bg-white" style={hex && isHex(hex) ? { backgroundColor: hex } : undefined} />
                        <Select
                          id={id}
                          value={token}
                          disabled={disabled}
                          data-testid={`mode-${key}-role-${role}`}
                          onChange={(event) =>
                            change((copy) => {
                              const roles = copy.modes[key]!.roles;
                              if (event.target.value) roles[role] = event.target.value;
                              else delete roles[role];
                            })
                          }
                        >
                          <option value="">{required ? "Choose a colour" : "Automatic"}</option>
                          {token && !design.palette.some((color) => color.token === token) ? <option value={token}>{token} (not in the palette)</option> : null}
                          {design.palette.map((color) => (
                            <option key={color.token} value={color.token}>
                              {color.name || color.token}
                            </option>
                          ))}
                        </Select>
                      </div>
                    )}
                  </Mini>
                );
              })}
            </div>
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <ContrastFigure label="Text on ground" ratio={contrast(hexOf(design, mode.roles.text), ground)} testId={`contrast-${key}-text`} />
              <ContrastFigure label="Highlight on ground" ratio={contrast(hexOf(design, mode.roles.highlight), ground)} testId={`contrast-${key}-highlight`} />
            </div>
          </div>
        );
      })}
      {disabled ? null : (
        <div className="flex min-w-0 items-end gap-2">
          <Mini label="New mode" className="flex-1 sm:max-w-xs">
            {(id) => (
              <TextInput
                id={id}
                data-testid="mode-add-label"
                value={label}
                placeholder="Light"
                onChange={(event) => setLabel(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter") {
                    event.preventDefault();
                    addMode();
                  }
                }}
              />
            )}
          </Mini>
          <Button variant="secondary" data-testid="mode-add" disabled={!label.trim() || keys.length >= 4} onClick={addMode} className="shrink-0">
            Add mode
          </Button>
        </div>
      )}
      {design.color_rules.length > 0 ? (
        <div className="min-w-0">
          <p className="mb-1 text-sm font-medium text-slate-800">Colour rules</p>
          <ul className="space-y-1">
            {design.color_rules.map((rule, index) => (
              <li key={index} data-testid="color-rule" className="flex min-w-0 items-start justify-between gap-2 rounded-md bg-slate-50 px-2 py-1 text-sm text-slate-700">
                <span className="min-w-0 break-words">{describeColorRule(rule)}</span>
                {disabled ? null : (
                  <button type="button" aria-label="Remove rule" className="shrink-0 rounded px-1 text-slate-500 hover:bg-slate-200" onClick={() => change((copy) => void copy.color_rules.splice(index, 1))}>
                    ×
                  </button>
                )}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </>
  );
}

// --- type ---------------------------------------------------------------------------------------------

function Type({ design, change, disabled, familySuggestions }: SectionProps & { familySuggestions: string[] }) {
  const [adding, setAdding] = useState<TextRoleName | "">("");
  const present = TEXT_ROLES.filter((role) => design.text_roles[role]);
  const absent = TEXT_ROLES.filter((role) => !design.text_roles[role]);
  const families = design.fonts.families;
  return (
    <>
      <StringList
        label="Allowed families"
        items={families}
        disabled={disabled}
        testId="font-families"
        placeholder="Type a family name"
        suggestions={familySuggestions.filter((name) => !families.includes(name))}
        onChange={(items) =>
          change((copy) => {
            const removed = copy.fonts.families.filter((name) => !items.includes(name));
            copy.fonts.families = items;
            const first = items[0];
            for (const role of Object.values(copy.text_roles)) {
              if (!role) continue;
              // A role with no family, or one whose family was just removed, takes the first allowed family.
              if (first && (!role.family || removed.includes(role.family))) role.family = first;
            }
            if (copy.fonts.fallback_family && !items.includes(copy.fonts.fallback_family)) copy.fonts.fallback_family = null;
          })
        }
      />
      <div className="grid min-w-0 gap-3 sm:grid-cols-2">
        <Mini label="When a font file is missing">
          {(id) => (
            <Select id={id} value={design.fonts.on_missing} disabled={disabled} onChange={(event) => change((copy) => void (copy.fonts.on_missing = event.target.value as "fail" | "fallback"))}>
              <option value="fail">Stop and flag</option>
              <option value="fallback">Use the fallback family</option>
            </Select>
          )}
        </Mini>
        <Mini label="Fallback family">
          {(id) => (
            <Select id={id} value={design.fonts.fallback_family ?? ""} disabled={disabled || design.fonts.on_missing === "fail"} onChange={(event) => change((copy) => void (copy.fonts.fallback_family = event.target.value || null))}>
              <option value="">None</option>
              {families.map((name) => (
                <option key={name} value={name}>
                  {name}
                </option>
              ))}
            </Select>
          )}
        </Mini>
      </div>
      {present.map((name) => {
        const role = design.text_roles[name]!;
        const set = (fn: (item: typeof role) => void) => change((copy) => fn(copy.text_roles[name]!));
        return (
          <Row key={name} testId={`text-role-${name}`} disabled={disabled} removeLabel={`Remove ${words(name)}`} onRemove={REQUIRED_TEXT_ROLES.includes(name) ? undefined : () => change((copy) => void delete copy.text_roles[name])}>
            <p className="mb-1 text-sm font-semibold text-slate-900">{words(name)}</p>
            <div className="grid min-w-0 grid-cols-2 gap-2 sm:grid-cols-4">
              <Mini label="Family" className="col-span-2">
                {(id) => (
                  <Select id={id} value={role.family} disabled={disabled} data-testid={`text-role-${name}-family`} onChange={(event) => set((item) => void (item.family = event.target.value))}>
                    <option value="">Choose a family</option>
                    {role.family && !families.includes(role.family) ? <option value={role.family}>{role.family} (not allowed)</option> : null}
                    {families.map((family) => (
                      <option key={family} value={family}>
                        {family}
                      </option>
                    ))}
                  </Select>
                )}
              </Mini>
              <Mini label="Weight">
                {(id) => <NumberInput id={id} value={role.weight} min={100} max={900} step={100} disabled={disabled} testId={`text-role-${name}-weight`} onChange={(value) => set((item) => void (item.weight = Math.round(value ?? 400)))} />}
              </Mini>
              <Mini label="Style">
                {(id) => (
                  <Select id={id} value={role.style} disabled={disabled} onChange={(event) => set((item) => void (item.style = event.target.value as "normal" | "italic"))}>
                    <option value="normal">Upright</option>
                    <option value="italic">Italic</option>
                  </Select>
                )}
              </Mini>
              <Mini label="Tracking (em)">{(id) => <NumberInput id={id} value={role.tracking_em} min={-0.2} max={0.5} step={0.01} disabled={disabled} onChange={(value) => set((item) => void (item.tracking_em = value ?? 0))} />}</Mini>
              <Mini label="Case">
                {(id) => (
                  <Select id={id} value={role.case} disabled={disabled} onChange={(event) => set((item) => void (item.case = event.target.value as TextCase))}>
                    {TEXT_CASES.map((value) => (
                      <option key={value} value={value}>
                        {words(value)}
                      </option>
                    ))}
                  </Select>
                )}
              </Mini>
              <Mini label="Largest size">{(id) => <NumberInput id={id} value={role.size.start} min={0.01} max={0.6} step={0.001} disabled={disabled} onChange={(value) => set((item) => void (item.size.start = value ?? item.size.start))} />}</Mini>
              <Mini label="Smallest size">{(id) => <NumberInput id={id} value={role.size.min} min={0.01} max={0.6} step={0.001} disabled={disabled} onChange={(value) => set((item) => void (item.size.min = value ?? item.size.min))} />}</Mini>
              <Mini label="Line height">{(id) => <NumberInput id={id} value={role.line_height} min={0.9} max={2} step={0.05} disabled={disabled} onChange={(value) => set((item) => void (item.line_height = value ?? 1.2))} />}</Mini>
              <Mini label="Most lines">{(id) => <NumberInput id={id} value={role.max_lines} min={1} max={12} step={1} disabled={disabled} onChange={(value) => set((item) => void (item.max_lines = Math.round(value ?? 1)))} />}</Mini>
            </div>
          </Row>
        );
      })}
      <p className="text-xs text-slate-500">Sizes are a share of the image&apos;s shorter side: 0.08 on a 1080 px image is about 86 px. Text is fitted between the largest and the smallest size.</p>
      {disabled || absent.length === 0 ? null : (
        <div className="flex min-w-0 items-end gap-2">
          <Mini label="Another text role" className="flex-1 sm:max-w-xs">
            {(id) => (
              <Select id={id} value={adding} onChange={(event) => setAdding(event.target.value as TextRoleName | "")}>
                <option value="">Choose a role</option>
                {absent.map((role) => (
                  <option key={role} value={role}>
                    {words(role)}
                  </option>
                ))}
              </Select>
            )}
          </Mini>
          <Button
            variant="secondary"
            className="shrink-0"
            disabled={!adding}
            onClick={() => {
              if (!adding) return;
              change((copy) => void (copy.text_roles[adding] = defaultTextRole(copy.fonts.families[0] ?? "")));
              setAdding("");
            }}
          >
            Add role
          </Button>
        </div>
      )}
    </>
  );
}

// --- sizes --------------------------------------------------------------------------------------------

function Sizes({ design, change, disabled }: SectionProps) {
  return (
    <>
      {design.sizes.length === 0 ? <p className="text-sm text-slate-500">No sizes yet.</p> : null}
      {design.sizes.map((size, index) => {
        const set = (fn: (item: typeof size) => void) => change((copy) => fn(copy.sizes[index]!));
        return (
          <Row
            key={index}
            testId="size-row"
            disabled={disabled}
            removeLabel={`Remove ${size.label || "size"}`}
            onRemove={() =>
              change((copy) => {
                copy.sizes.splice(index, 1);
                if (copy.default_size === size.key) copy.default_size = copy.sizes[0]?.key ?? "";
              })
            }
          >
            <div className="grid min-w-0 grid-cols-2 gap-2 sm:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)_5.5rem_5.5rem_minmax(0,1fr)]">
              <Mini label="Label" className="col-span-2 sm:col-span-1">
                {(id) => <TextInput id={id} value={size.label} disabled={disabled} onChange={(event) => set((item) => void (item.label = event.target.value))} />}
              </Mini>
              <Mini label="Channel">
                {(id) => (
                  <Select id={id} value={size.channel} disabled={disabled} onChange={(event) => set((item) => void (item.channel = event.target.value as Channel))}>
                    {CHANNELS.map((channel) => (
                      <option key={channel} value={channel}>
                        {CHANNEL_LABELS[channel]}
                      </option>
                    ))}
                  </Select>
                )}
              </Mini>
              <Mini label="Width">{(id) => <NumberInput id={id} value={size.width} min={320} max={4096} step={1} disabled={disabled} onChange={(value) => set((item) => void (item.width = Math.round(value ?? item.width)))} />}</Mini>
              <Mini label="Height">{(id) => <NumberInput id={id} value={size.height} min={320} max={4096} step={1} disabled={disabled} onChange={(value) => set((item) => void (item.height = Math.round(value ?? item.height)))} />}</Mini>
              <Mini label="Flow">
                {(id) => (
                  <Select id={id} value={size.flow} disabled={disabled} onChange={(event) => set((item) => void (item.flow = event.target.value as Flow))}>
                    {FLOWS.map((flow) => (
                      <option key={flow} value={flow}>
                        {flow === "stack" ? "Stacked" : "Side by side"}
                      </option>
                    ))}
                  </Select>
                )}
              </Mini>
            </div>
            <div className="mt-2">
              <Check label={`Default for ${CHANNEL_LABELS[size.channel]}`} checked={size.default_for_channel} disabled={disabled} onChange={(checked) => change((copy) => {
                for (const other of copy.sizes) if (checked && other.channel === size.channel) other.default_for_channel = false;
                copy.sizes[index]!.default_for_channel = checked;
              })} />
            </div>
          </Row>
        );
      })}
      <div className="flex min-w-0 flex-wrap items-end gap-3">
        <Mini label="Size used when a channel has no default" className="w-full sm:w-72">
          {(id) => (
            <Select id={id} value={design.default_size} disabled={disabled} onChange={(event) => change((copy) => void (copy.default_size = event.target.value))}>
              {design.sizes.some((size) => size.key === design.default_size) ? null : <option value={design.default_size}>Choose a size</option>}
              {design.sizes.map((size) => (
                <option key={size.key} value={size.key}>
                  {size.label || size.key}
                </option>
              ))}
            </Select>
          )}
        </Mini>
        {disabled ? null : (
          <Button
            variant="secondary"
            size="sm"
            disabled={design.sizes.length >= 12}
            onClick={() =>
              change((copy) => {
                const label = `Size ${copy.sizes.length + 1}`;
                const key = keyFor(label, copy.sizes.map((item) => item.key));
                copy.sizes.push({ key, label, channel: "linkedin", width: 1080, height: 1080, flow: "stack", default_for_channel: false });
                if (!copy.default_size) copy.default_size = key;
              })
            }
          >
            Add a size
          </Button>
        )}
      </div>
    </>
  );
}

// --- margins and shapes -------------------------------------------------------------------------------

function MarginsShapes({ design, change, disabled }: SectionProps) {
  return (
    <>
      <div className="grid min-w-0 grid-cols-2 gap-2 sm:grid-cols-4">
        <Mini label="Safe margin (px)">{(id) => <NumberInput id={id} testId="margin-safe" value={design.margins.safe_px} min={0} max={400} step={1} disabled={disabled} onChange={(value) => change((copy) => void (copy.margins.safe_px = Math.round(value ?? 0)))} />}</Mini>
        <Mini label="Gutter (px)">{(id) => <NumberInput id={id} value={design.margins.gutter_px} min={0} max={200} step={1} disabled={disabled} onChange={(value) => change((copy) => void (copy.margins.gutter_px = Math.round(value ?? 0)))} />}</Mini>
        <Mini label="Card border (px)">{(id) => <NumberInput id={id} value={design.shapes.card.border_width_px} min={0} max={40} disabled={disabled} onChange={(value) => change((copy) => void (copy.shapes.card.border_width_px = value ?? 0))} />}</Mini>
        <Mini label="Card corner (px)">{(id) => <NumberInput id={id} value={design.shapes.card.radius_px} min={0} max={400} disabled={disabled} onChange={(value) => change((copy) => void (copy.shapes.card.radius_px = value ?? 0))} />}</Mini>
        <Mini label="Rule width (px)">{(id) => <NumberInput id={id} value={design.shapes.rule_width_px} min={0} max={40} disabled={disabled} onChange={(value) => change((copy) => void (copy.shapes.rule_width_px = value ?? 0))} />}</Mini>
        <Mini label="Bar corner (px)">{(id) => <NumberInput id={id} value={design.shapes.bar_radius_px} min={0} max={400} disabled={disabled} onChange={(value) => change((copy) => void (copy.shapes.bar_radius_px = value ?? 0))} />}</Mini>
        <Mini label="Dot shape">
          {(id) => (
            <Select id={id} value={design.shapes.dot.shape} disabled={disabled} onChange={(event) => change((copy) => void (copy.shapes.dot.shape = event.target.value as "circle" | "square"))}>
              <option value="circle">Circle</option>
              <option value="square">Square</option>
            </Select>
          )}
        </Mini>
        <Mini label="Dot size (share)">{(id) => <NumberInput id={id} value={design.shapes.dot.size_ratio} min={0.001} max={0.2} step={0.001} disabled={disabled} onChange={(value) => change((copy) => void (copy.shapes.dot.size_ratio = value ?? copy.shapes.dot.size_ratio))} />}</Mini>
      </div>
      <div className="grid min-w-0 gap-2 sm:grid-cols-2">
        <Check label="Gradients are allowed" checked={design.effects.gradients} disabled={disabled} onChange={(checked) => change((copy) => void (copy.effects.gradients = checked))} />
        <Check label="Shadows are allowed" checked={design.effects.shadows} disabled={disabled} onChange={(checked) => change((copy) => void (copy.effects.shadows = checked))} />
        <Check label="Outlined text is allowed" checked={design.effects.outlines} disabled={disabled} onChange={(checked) => change((copy) => void (copy.effects.outlines = checked))} />
        <Check label="Photos are allowed" checked={design.effects.photos} disabled={disabled} onChange={(checked) => change((copy) => void (copy.effects.photos = checked))} />
      </div>
    </>
  );
}

// --- anatomy ------------------------------------------------------------------------------------------

function AnatomyRegions({ design, change, disabled }: SectionProps) {
  const [adding, setAdding] = useState<AnatomyPart | "">("");
  const regions = design.anatomy.regions;
  const free = ANATOMY_PARTS.filter((part) => !regions.some((region) => region.part === part));
  const move = (index: number, by: number) =>
    change((copy) => {
      const list = copy.anatomy.regions;
      const target = index + by;
      if (target < 0 || target >= list.length) return;
      const [item] = list.splice(index, 1);
      if (item) list.splice(target, 0, item);
    });
  return (
    <>
      {regions.length === 0 ? <p className="text-sm text-slate-500">No parts yet.</p> : null}
      {regions.map((region, index) => {
        const set = (fn: (item: typeof region) => void) => change((copy) => fn(copy.anatomy.regions[index]!));
        return (
          <Row key={region.part} testId={`region-${region.part}`} disabled={disabled} removeLabel={`Remove ${words(region.part)}`} onRemove={() => change((copy) => void copy.anatomy.regions.splice(index, 1))}>
            <div className="mb-1 flex min-w-0 flex-wrap items-center gap-2">
              <p className="text-sm font-semibold text-slate-900">
                {index + 1}. {words(region.part)}
              </p>
              {disabled ? null : (
                <span className="flex gap-1">
                  <button type="button" aria-label={`Move ${words(region.part)} up`} disabled={index === 0} className="rounded border border-slate-300 bg-white px-2 text-sm disabled:text-slate-300" onClick={() => move(index, -1)}>
                    ↑
                  </button>
                  <button type="button" aria-label={`Move ${words(region.part)} down`} disabled={index === regions.length - 1} className="rounded border border-slate-300 bg-white px-2 text-sm disabled:text-slate-300" onClick={() => move(index, 1)}>
                    ↓
                  </button>
                </span>
              )}
            </div>
            <div className="grid min-w-0 grid-cols-2 gap-2 sm:grid-cols-4">
              <Mini label="Slot">
                {(id) => (
                  <Select id={id} value={region.slot} disabled={disabled} onChange={(event) => set((item) => void (item.slot = event.target.value as Slot))}>
                    {SLOTS.map((slot) => (
                      <option key={slot} value={slot}>
                        {words(slot)}
                      </option>
                    ))}
                  </Select>
                )}
              </Mini>
              <Mini label="Alignment">
                {(id) => (
                  <Select id={id} value={region.align} disabled={disabled} onChange={(event) => set((item) => void (item.align = event.target.value as Align))}>
                    {ALIGNS.map((align) => (
                      <option key={align} value={align}>
                        {words(align)}
                      </option>
                    ))}
                  </Select>
                )}
              </Mini>
              {region.part === "logo" || region.part === "hero_visual" ? null : (
                <Mini label="Text role" className="col-span-2 sm:col-span-1">
                  {(id) => (
                    <Select id={id} value={region.text_role ?? ""} disabled={disabled} onChange={(event) => set((item) => void (item.text_role = (event.target.value || null) as TextRoleName | null))}>
                      <option value="">None</option>
                      {TEXT_ROLES.map((role) => (
                        <option key={role} value={role}>
                          {words(role)}
                        </option>
                      ))}
                    </Select>
                  )}
                </Mini>
              )}
              <div className="col-span-2 flex items-end pb-2 sm:col-span-1">
                <Check label="Required" checked={region.required} disabled={disabled} onChange={(checked) => set((item) => void (item.required = checked))} />
              </div>
            </div>
            {region.part === "logo" ? (
              <div className="mt-2 grid min-w-0 grid-cols-2 gap-2 sm:grid-cols-3">
                <Mini label="Height (share)">{(id) => <NumberInput id={id} nullable value={region.height_ratio} min={0.02} max={0.2} step={0.005} disabled={disabled} onChange={(value) => set((item) => void (item.height_ratio = value))} />}</Mini>
                <Mini label="Smallest height (px)">{(id) => <NumberInput id={id} nullable value={region.min_height_px} min={0} max={400} step={1} disabled={disabled} onChange={(value) => set((item) => void (item.min_height_px = value === null ? null : Math.round(value)))} />}</Mini>
                <Mini label="Clear space (× height)">{(id) => <NumberInput id={id} nullable value={region.clear_space_ratio} min={0} max={2} step={0.05} disabled={disabled} onChange={(value) => set((item) => void (item.clear_space_ratio = value))} />}</Mini>
              </div>
            ) : null}
            {region.part === "series_label" ? (
              <div className="mt-2">
                <Check label="The label must not repeat the tagline" checked={region.forbid_tagline ?? false} disabled={disabled} onChange={(checked) => set((item) => void (item.forbid_tagline = checked))} />
              </div>
            ) : null}
            {region.part === "headline" ? (
              <div className="mt-2 grid min-w-0 grid-cols-2 gap-2 sm:grid-cols-4">
                <Mini label="Most lines">{(id) => <NumberInput id={id} nullable testId="headline-max-lines" value={region.max_lines} min={1} max={12} step={1} disabled={disabled} onChange={(value) => set((item) => void (item.max_lines = value === null ? null : Math.round(value)))} />}</Mini>
                <Mini label="Fewest highlights">
                  {(id) => <NumberInput id={id} value={region.highlight?.min ?? 0} min={0} max={6} step={1} disabled={disabled} onChange={(value) => set((item) => void (item.highlight = { min: Math.round(value ?? 0), max: item.highlight?.max ?? 1, role: item.highlight?.role ?? "highlight" }))} />}
                </Mini>
                <Mini label="Most highlights">
                  {(id) => <NumberInput id={id} value={region.highlight?.max ?? 0} min={0} max={6} step={1} disabled={disabled} onChange={(value) => set((item) => void (item.highlight = { min: item.highlight?.min ?? 0, max: Math.round(value ?? 0), role: item.highlight?.role ?? "highlight" }))} />}
                </Mini>
                <Mini label="Highlight colour role">
                  {(id) => (
                    <Select id={id} value={region.highlight?.role ?? "highlight"} disabled={disabled} onChange={(event) => set((item) => void (item.highlight = { min: item.highlight?.min ?? 0, max: item.highlight?.max ?? 1, role: event.target.value as ColorRole }))}>
                      {COLOR_ROLES.map((role) => (
                        <option key={role} value={role}>
                          {words(role)}
                        </option>
                      ))}
                    </Select>
                  )}
                </Mini>
              </div>
            ) : null}
            {region.part === "footer" ? (
              <div className="mt-2 grid min-w-0 gap-2 sm:grid-cols-2">
                <Mini label="Footer template">{(id) => <TextInput id={id} data-testid="footer-template" value={region.template ?? ""} disabled={disabled} onChange={(event) => set((item) => void (item.template = event.target.value || null))} />}</Mini>
                <Mini label="Text when the source is missing">{(id) => <TextInput id={id} value={region.missing_text ?? ""} disabled={disabled} onChange={(event) => set((item) => void (item.missing_text = event.target.value || null))} />}</Mini>
                <p className="text-xs text-slate-500 sm:col-span-2">
                  {"{source}"} and {"{basis}"} are replaced by the post&apos;s source and data basis.
                </p>
              </div>
            ) : null}
          </Row>
        );
      })}
      {disabled || free.length === 0 ? null : (
        <div className="flex min-w-0 items-end gap-2">
          <Mini label="Another part" className="flex-1 sm:max-w-xs">
            {(id) => (
              <Select id={id} value={adding} onChange={(event) => setAdding(event.target.value as AnatomyPart | "")}>
                <option value="">Choose a part</option>
                {free.map((part) => (
                  <option key={part} value={part}>
                    {words(part)}
                  </option>
                ))}
              </Select>
            )}
          </Mini>
          <Button
            variant="secondary"
            className="shrink-0"
            disabled={!adding}
            onClick={() => {
              if (!adding) return;
              change((copy) => void copy.anatomy.regions.push(emptyRegion(adding)));
              setAdding("");
            }}
          >
            Add part
          </Button>
        </div>
      )}
      <Check label="Carousels show a page indicator" checked={design.anatomy.carousel.page_indicator} disabled={disabled} onChange={(checked) => change((copy) => void (copy.anatomy.carousel.page_indicator = checked))} />
    </>
  );
}

// --- visuals ------------------------------------------------------------------------------------------

function OptionField({ name, spec, value, disabled, onChange }: { name: string; spec: OptionSpec; value: unknown; disabled: boolean; onChange: (value: unknown) => void }) {
  if (spec.kind === "flag") {
    return (
      <div className="flex items-end pb-2">
        <Check label={words(name)} checked={typeof value === "boolean" ? value : spec.fallback} disabled={disabled} onChange={onChange} />
      </div>
    );
  }
  if (spec.kind === "number") {
    return <Mini label={words(name)}>{(id) => <NumberInput id={id} value={typeof value === "number" ? value : spec.fallback} min={spec.min} max={spec.max} step={1} disabled={disabled} onChange={(next) => onChange(Math.round(next ?? spec.fallback))} />}</Mini>;
  }
  if (spec.kind === "choice" || spec.kind === "role") {
    const choices = spec.kind === "choice" ? spec.choices : COLOR_ROLES;
    return (
      <Mini label={words(name)}>
        {(id) => (
          <Select id={id} value={typeof value === "string" ? value : spec.fallback} disabled={disabled} onChange={(event) => onChange(event.target.value)}>
            {choices.map((item) => (
              <option key={item} value={item}>
                {words(item)}
              </option>
            ))}
          </Select>
        )}
      </Mini>
    );
  }
  const chosen = Array.isArray(value) ? (value as string[]) : spec.fallback;
  return (
    <div className="col-span-2 min-w-0">
      <p className="mb-0.5 text-xs font-medium text-slate-600">{words(name)}</p>
      <div className="flex flex-wrap gap-x-4 gap-y-1">
        {COLOR_ROLES.map((role) => (
          <Check key={role} label={words(role)} checked={chosen.includes(role)} disabled={disabled} onChange={(checked) => onChange(checked ? [...chosen, role] : chosen.filter((item) => item !== role))} />
        ))}
      </div>
    </div>
  );
}

function VisualsSection({ design, change, disabled }: SectionProps) {
  return (
    <>
      {VISUAL_TYPES.map((type: VisualType) => {
        const index = design.visuals.allowed.findIndex((item) => item.type === type);
        const visual = index >= 0 ? design.visuals.allowed[index] : undefined;
        return (
          <div key={type} data-testid={`visual-${type}`} className="min-w-0 rounded-md border border-slate-200 bg-slate-50 p-3">
            <Check
              label={words(type)}
              checked={Boolean(visual)}
              disabled={disabled}
              testId={`visual-${type}-allowed`}
              onChange={(checked) =>
                change((copy) => {
                  if (checked) copy.visuals.allowed.push(defaultAllowedVisual(type));
                  else copy.visuals.allowed = copy.visuals.allowed.filter((item) => item.type !== type);
                })
              }
            />
            {visual ? (
              <div className="mt-2 space-y-2">
                <Mini label="When to use it">{(id) => <TextInput id={id} value={visual.when} disabled={disabled} onChange={(event) => change((copy) => void (copy.visuals.allowed[index]!.when = event.target.value))} />}</Mini>
                <div className="grid min-w-0 grid-cols-2 gap-2 sm:grid-cols-4">
                  {Object.entries(VISUAL_OPTIONS[type]).map(([name, spec]) => (
                    <OptionField key={name} name={name} spec={spec} value={visual.options[name]} disabled={disabled} onChange={(value) => change((copy) => void (copy.visuals.allowed[index]!.options[name] = value))} />
                  ))}
                </div>
              </div>
            ) : null}
          </div>
        );
      })}
      <div className="grid min-w-0 gap-2 sm:grid-cols-2">
        <Check label="Use a chart when the post has numbers" checked={design.visuals.rules.chart_when_numbers} disabled={disabled} onChange={(checked) => change((copy) => void (copy.visuals.rules.chart_when_numbers = checked))} />
        <Check label="Only numbers that appear in the copy" checked={design.visuals.rules.only_numbers_from_copy} disabled={disabled} onChange={(checked) => change((copy) => void (copy.visuals.rules.only_numbers_from_copy = checked))} />
      </div>
      <div className="max-w-[12rem]">
        <Mini label="Most visuals per image">{(id) => <NumberInput id={id} value={design.visuals.rules.max_hero_visuals} min={1} max={4} step={1} disabled={disabled} onChange={(value) => change((copy) => void (copy.visuals.rules.max_hero_visuals = Math.round(value ?? 1)))} />}</Mini>
      </div>
    </>
  );
}

// --- copy rules and checks ----------------------------------------------------------------------------

function CopyRulesSection({ design, change, disabled }: SectionProps) {
  const rules = design.copy_rules;
  return (
    <>
      <div className="grid min-w-0 grid-cols-2 gap-2 sm:grid-cols-3">
        <Mini label="Most words on an image">{(id) => <NumberInput id={id} nullable testId="copy-max-words" value={rules.max_words} min={1} max={400} step={1} disabled={disabled} onChange={(value) => change((copy) => void (copy.copy_rules.max_words = value === null ? null : Math.round(value)))} />}</Mini>
        <Mini label="Case">
          {(id) => (
            <Select id={id} value={rules.case} disabled={disabled} onChange={(event) => change((copy) => void (copy.copy_rules.case = event.target.value as "sentence" | "as_given"))}>
              <option value="as_given">As given</option>
              <option value="sentence">Sentence case</option>
            </Select>
          )}
        </Mini>
      </div>
      <div className="min-w-0">
        <p className="mb-0.5 text-xs font-medium text-slate-600">The word limit counts</p>
        <div className="flex flex-wrap gap-x-4 gap-y-1">
          {ANATOMY_PARTS.map((part) => (
            <Check
              key={part}
              label={words(part)}
              checked={rules.max_words_parts.includes(part)}
              disabled={disabled}
              onChange={(checked) => change((copy) => void (copy.copy_rules.max_words_parts = checked ? [...copy.copy_rules.max_words_parts, part] : copy.copy_rules.max_words_parts.filter((item) => item !== part)))}
            />
          ))}
        </div>
      </div>
      <div className="grid min-w-0 gap-2 sm:grid-cols-2">
        <Check label="No question marks" checked={rules.forbid_question_marks} disabled={disabled} testId="copy-no-questions" onChange={(checked) => change((copy) => void (copy.copy_rules.forbid_question_marks = checked))} />
        <Check label="One idea per image" checked={rules.one_idea} disabled={disabled} onChange={(checked) => change((copy) => void (copy.copy_rules.one_idea = checked))} />
        <Check label="Never add claims that are not in the material" checked={rules.never_add_claims} disabled={disabled} onChange={(checked) => change((copy) => void (copy.copy_rules.never_add_claims = checked))} />
        <Check label="Numbers exactly as given" checked={rules.numbers_verbatim} disabled={disabled} onChange={(checked) => change((copy) => void (copy.copy_rules.numbers_verbatim = checked))} />
      </div>
      <StringList label="Words never to use" items={rules.forbidden_words} disabled={disabled} onChange={(items) => change((copy) => void (copy.copy_rules.forbidden_words = items))} />
    </>
  );
}

function Checks({ design, change, disabled }: SectionProps) {
  return (
    <>
      <ul className="grid min-w-0 gap-2 sm:grid-cols-2">
        {PREFLIGHT_RULES.map((rule: PreflightRule) => {
          const index = design.preflight.findIndex((item) => item.rule === rule);
          const config = index >= 0 ? design.preflight[index] : undefined;
          return (
            <li key={rule} data-testid={`check-${rule}`} className="flex min-w-0 items-center justify-between gap-2 rounded-md border border-slate-200 bg-slate-50 px-2 py-1.5">
              <Check
                label={words(rule)}
                checked={Boolean(config)}
                disabled={disabled}
                testId={`check-${rule}-on`}
                onChange={(checked) =>
                  change((copy) => {
                    if (checked) copy.preflight.push({ rule, severity: "fail", params: {} });
                    else copy.preflight = copy.preflight.filter((item) => item.rule !== rule);
                  })
                }
              />
              <label className="sr-only" htmlFor={`severity-${rule}`}>
                {words(rule)}: what a failure means
              </label>
              <select
                id={`severity-${rule}`}
                data-testid={`check-${rule}-severity`}
                className="w-24 shrink-0 rounded-md border border-slate-300 bg-white px-2 py-1 text-sm disabled:bg-slate-100 disabled:text-slate-500"
                value={config?.severity ?? "fail"}
                disabled={disabled || !config}
                onChange={(event) => change((copy) => void (copy.preflight[index]!.severity = event.target.value as "fail" | "warn"))}
              >
                <option value="fail">Fail</option>
                <option value="warn">Warn</option>
              </select>
            </li>
          );
        })}
      </ul>
      <div className="grid min-w-0 gap-2 sm:grid-cols-3">
        <Mini label="Design options per post">
          {(id) => (
            <Select id={id} value={String(design.process.design_options)} disabled={disabled} onChange={(event) => change((copy) => void (copy.process.design_options = Number(event.target.value)))}>
              <option value="1">One</option>
              <option value="2">Two to choose from</option>
            </Select>
          )}
        </Mini>
        <div className="flex items-end pb-2">
          <Check label="Ask for the mode on every post" checked={design.process.ask_mode} disabled={disabled} onChange={(checked) => change((copy) => void (copy.process.ask_mode = checked))} />
        </div>
        <div className="flex items-end pb-2">
          <Check label="Write a design note" checked={design.process.design_note} disabled={disabled} onChange={(checked) => change((copy) => void (copy.process.design_note = checked))} />
        </div>
      </div>
    </>
  );
}

// --- issues -------------------------------------------------------------------------------------------

type IssuesProps = {
  issues: DesignIssue[] | undefined;
  pending: boolean;
  error: unknown;
  onRetry: () => void;
  /** With a draft, only issues on groups the person edited are listed; the rest is one summary line. */
  draft?: Draft;
};

function IssueItem({ issue }: { issue: DesignIssue }) {
  return (
    <li data-testid="design-issue" data-severity={issue.severity} className={`min-w-0 break-words rounded-md px-2 py-1.5 text-sm ${issue.severity === "error" ? "bg-rose-50 text-rose-900" : "bg-amber-50 text-amber-900"}`}>
      <span className="font-medium">{issue.severity === "error" ? "Fix this" : "Worth a look"}:</span> {issue.message}
    </li>
  );
}

/** Errors block saving; warnings do not. Messages name the field in plain words and offer a fix. */
export function DesignIssues({ issues, pending, error, onRetry, draft }: IssuesProps) {
  const all = issues ?? [];
  const errors = all.filter((issue) => issue.severity === "error");
  const warnings = all.filter((issue) => issue.severity === "warning");
  const ordered = [...errors, ...warnings];
  const { touched, untouched } = draft ? splitIssues(draft, ordered) : { touched: ordered, untouched: [] as DesignIssue[] };
  const otherErrors = untouched.filter((issue) => issue.severity === "error").length;
  const otherWarnings = untouched.length - otherErrors;
  const summary =
    otherErrors > 0
      ? `${otherErrors === 1 ? "1 other value needs" : `${otherErrors} other values need`} a fix before saving${otherWarnings ? `, and ${otherWarnings === 1 ? "1 note" : `${otherWarnings} notes`} can wait` : ""}.`
      : otherWarnings > 0
        ? `${otherWarnings === 1 ? "1 note" : `${otherWarnings} notes`} on values you have not changed. ${otherWarnings === 1 ? "It does" : "They do"} not block saving.`
        : "";
  return (
    <section data-testid="design-issues" data-errors={errors.length} data-warnings={warnings.length} data-shown={touched.length} data-pending={pending ? "true" : "false"} aria-live="polite" className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-base font-semibold text-slate-900">Checks</h3>
        <span className="flex items-center gap-2 text-xs text-slate-500">
          {pending ? (
            <>
              <Spinner label="Checking" /> Checking…
            </>
          ) : null}
          {issues && errors.length === 0 ? <Badge tone="success">Can be saved</Badge> : null}
          {issues && errors.length > 0 ? <Badge tone="danger">{errors.length === 1 ? "1 thing to fix" : `${errors.length} things to fix`}</Badge> : null}
        </span>
      </div>
      {error && !issues ? (
        <div className="mt-2 text-sm text-rose-800">
          <p>The design system could not be checked just now.</p>
          <Button variant="secondary" size="sm" className="mt-2" onClick={onRetry}>
            Try again
          </Button>
        </div>
      ) : null}
      {!issues && !error ? <p className="mt-2 text-sm text-slate-500">Checking the design system…</p> : null}
      {issues && all.length === 0 ? <p className="mt-2 text-sm text-emerald-800">Everything is in place. This design system can be saved.</p> : null}
      {touched.length > 0 ? (
        <ul className="mt-2 space-y-1.5">
          {touched.map((issue, index) => (
            <IssueItem key={`${issue.path}-${issue.code}-${index}`} issue={issue} />
          ))}
        </ul>
      ) : null}
      {summary ? (
        <details data-testid="design-issues-summary" className="mt-2 text-sm text-slate-700">
          <summary className="cursor-pointer">{summary}</summary>
          <ul className="mt-2 space-y-1.5">
            {untouched.map((issue, index) => (
              <IssueItem key={`${issue.path}-${issue.code}-${index}`} issue={issue} />
            ))}
          </ul>
        </details>
      ) : null}
    </section>
  );
}

// --- motion (Phase 3, P3-B) ---------------------------------------------------------------------------

const MOTION_STYLES = [["rise", "Rise into place"], ["fade", "Fade in"], ["wipe", "Wipe in"], ["scale", "Scale up"]] as const;
const MOTION_EASINGS = [["standard", "Standard"], ["gentle", "Gentle"], ["snappy", "Snappy"], ["linear", "Linear"]] as const;
const MOTION_TRANSITIONS = [["fade", "Fade"], ["slide", "Slide"], ["wipe", "Wipe"]] as const;

function MotionSection({ design, change, disabled }: SectionProps) {
  const motion = design.motion ?? { style: "rise", easing: "standard", stagger_ms: 110, transition: "fade", count_up: true };
  const set = (patch: Partial<typeof motion>) => change((copy) => {
    copy.motion = { ...motion, ...patch };
  });
  return (
    <div className="grid min-w-0 gap-3 sm:grid-cols-2">
      <Mini label="How parts arrive">
        {(id) => (
          <Select id={id} data-testid="motion-style" value={motion.style} disabled={disabled} onChange={(event) => set({ style: event.target.value as typeof motion.style })}>
            {MOTION_STYLES.map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </Select>
        )}
      </Mini>
      <Mini label="Easing">
        {(id) => (
          <Select id={id} data-testid="motion-easing" value={motion.easing} disabled={disabled} onChange={(event) => set({ easing: event.target.value as typeof motion.easing })}>
            {MOTION_EASINGS.map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </Select>
        )}
      </Mini>
      <Mini label="Between scenes">
        {(id) => (
          <Select id={id} data-testid="motion-transition" value={motion.transition} disabled={disabled} onChange={(event) => set({ transition: event.target.value as typeof motion.transition })}>
            {MOTION_TRANSITIONS.map(([key, label]) => (
              <option key={key} value={key}>
                {label}
              </option>
            ))}
          </Select>
        )}
      </Mini>
      <Mini label={`Stagger between items: ${motion.stagger_ms} ms`}>
        {(id) => <input id={id} type="range" min={40} max={300} step={10} value={motion.stagger_ms} disabled={disabled} data-testid="motion-stagger" className="w-full" onChange={(event) => set({ stagger_ms: Number(event.target.value) })} />}
      </Mini>
      <Check label="Numbers count up to their value" checked={motion.count_up} disabled={disabled} testId="motion-count-up" onChange={(count_up) => set({ count_up })} />
    </div>
  );
}
