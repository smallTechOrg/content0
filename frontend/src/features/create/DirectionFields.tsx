// The creative-direction fields, shared by the create form and "Change direction and regenerate".
import type { Channel, DesignSystem, RequestFormat } from "../../api/types";
import { Field, Select, TextArea, TextInput } from "../../ui";
import { channelName } from "../posts/shared";
import type { DirectionForm } from "./direction";
import { defaultSizeFor, DURATION_MAX, DURATION_MIN, SLIDES_MAX, SLIDES_MIN, visualName } from "./direction";
import { ReferencesField } from "./ReferencesField";

type Props = {
  brandId: string;
  design: DesignSystem | null;
  channels: Channel[];
  format: RequestFormat;
  value: DirectionForm;
  onChange: (next: DirectionForm) => void;
  disabled?: boolean;
  /** The create screen shows "Creative direction" (the notes) on its own, above the other options. */
  hideNotes?: boolean;
};

const CHOICE = "flex min-h-9 cursor-pointer items-center gap-2 rounded-md border px-3 py-1.5 text-sm";

export function DirectionFields({ brandId, design, channels, format, value, onChange, disabled = false, hideNotes = false }: Props) {
  const set = (patch: Partial<DirectionForm>) => onChange({ ...value, ...patch });
  const modes = design ? Object.entries(design.modes) : [];
  const askMode = Boolean(design?.process.ask_mode);

  return (
    <div className="grid min-w-0 gap-4">
      <Field label="Angle" hint="The point of view to take, in a sentence.">
        {(id) => <TextInput id={id} data-testid="direction-angle" value={value.angle} disabled={disabled} maxLength={500} onChange={(event) => set({ angle: event.target.value })} />}
      </Field>
      {hideNotes ? null : (
        <Field label="Notes" hint="Anything you want the agent to follow">
          {(id) => <TextArea id={id} rows={3} data-testid="direction-notes" value={value.notes} disabled={disabled} maxLength={2000} onChange={(event) => set({ notes: event.target.value })} />}
        </Field>
      )}

      <div className="grid min-w-0 gap-4 sm:grid-cols-2">
        <Field label="Visual" hint={design?.visuals.allowed.find((visual) => visual.type === value.visual_type)?.when || "Auto lets the agent pick what fits the content."}>
          {(id) => (
            <Select id={id} data-testid="direction-visual" value={value.visual_type} disabled={disabled || !design} onChange={(event) => set({ visual_type: event.target.value })}>
              <option value="">Auto</option>
              {(design?.visuals.allowed ?? []).map((visual) => (
                <option key={visual.type} value={visual.type}>
                  {visualName(visual.type)}
                </option>
              ))}
            </Select>
          )}
        </Field>

        <fieldset className="min-w-0" data-testid="direction-mode" disabled={disabled}>
          <legend className="mb-1 block text-sm font-medium text-slate-800">Mode{askMode ? " (required)" : ""}</legend>
          <div className="flex flex-wrap gap-2">
            {askMode ? null : (
              <label className={`${CHOICE} ${value.mode === "" ? "border-indigo-600 bg-indigo-50" : "border-slate-300 bg-white"}`}>
                <input type="radio" name="direction-mode" data-testid="direction-mode-auto" checked={value.mode === ""} onChange={() => set({ mode: "" })} />
                Auto
              </label>
            )}
            {modes.map(([key, mode]) => (
              <label key={key} className={`${CHOICE} ${value.mode === key ? "border-indigo-600 bg-indigo-50" : "border-slate-300 bg-white"}`}>
                <input type="radio" name="direction-mode" data-testid={`direction-mode-${key}`} checked={value.mode === key} onChange={() => set({ mode: key })} />
                {mode.label || key}
              </label>
            ))}
          </div>
          {askMode && !value.mode ? <p className="mt-1 text-xs text-amber-800">This brand asks you to choose the mode for every post.</p> : null}
          {!design ? <p className="mt-1 text-xs text-slate-500">Modes appear once the brand is loaded.</p> : null}
        </fieldset>
      </div>

      {design && channels.length > 0 ? (
        <div className="grid min-w-0 gap-4 sm:grid-cols-3">
          {channels.map((channel) => {
            const fallback = defaultSizeFor(design, channel);
            return (
              <Field key={channel} label={`Size for ${channelName(channel)}`}>
                {(id) => (
                  <Select
                    id={id}
                    data-testid={`direction-size-${channel}`}
                    value={value.sizes[channel] ?? ""}
                    disabled={disabled}
                    onChange={(event) => set({ sizes: { ...value.sizes, [channel]: event.target.value } })}
                  >
                    <option value="">{fallback ? `Default: ${fallback.label} (${fallback.width} × ${fallback.height})` : "Default"}</option>
                    {design.sizes.map((size) => (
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
      ) : null}

      <div className="grid min-w-0 gap-4 sm:grid-cols-2">
        {format === "carousel" ? (
          <Field label="Slides" hint={`${SLIDES_MIN} to ${SLIDES_MAX}. Leave empty to let the agent decide.`}>
            {(id) => (
              <TextInput id={id} type="number" inputMode="numeric" min={SLIDES_MIN} max={SLIDES_MAX} data-testid="direction-slides" value={value.slide_count} disabled={disabled} onChange={(event) => set({ slide_count: event.target.value })} />
            )}
          </Field>
        ) : null}
        {format === "video" ? (
          <Field label="Length in seconds" hint={`${DURATION_MIN} to ${DURATION_MAX}. Leave empty to let the agent decide.`}>
            {(id) => (
              <TextInput id={id} type="number" inputMode="numeric" min={DURATION_MIN} max={DURATION_MAX} data-testid="direction-duration" value={value.duration_s} disabled={disabled} onChange={(event) => set({ duration_s: event.target.value })} />
            )}
          </Field>
        ) : null}
        <Field label="Series label" hint="The small label above the headline.">
          {(id) => <TextInput id={id} data-testid="direction-series" value={value.series_label} disabled={disabled} maxLength={40} onChange={(event) => set({ series_label: event.target.value })} />}
        </Field>
        <Field label="Source" hint="Shown in the footer, for example the report a number comes from.">
          {(id) => <TextInput id={id} data-testid="direction-source" value={value.source} disabled={disabled} maxLength={200} onChange={(event) => set({ source: event.target.value })} />}
        </Field>
        <Field label="Data basis" hint="For example: n = 1,200 teams, 2026.">
          {(id) => <TextInput id={id} data-testid="direction-basis" value={value.basis} disabled={disabled} maxLength={200} onChange={(event) => set({ basis: event.target.value })} />}
        </Field>
      </div>

      <ReferencesField
        brandId={brandId}
        references={value.references}
        keptCount={value.kept_reference_ids.length}
        onDropKept={() => set({ kept_reference_ids: [] })}
        onChange={(references) => set({ references })}
        disabled={disabled}
      />
    </div>
  );
}
