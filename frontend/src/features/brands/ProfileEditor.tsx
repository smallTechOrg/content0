// The form over BrandProfile, grouped as spec/ui.md lists it. Used by the wizard (step 4) and the brand page.
import type { ReactNode } from "react";

import type { BrandProfile, Channel } from "../../api/types";
import { Button, Field, Select, TextArea, TextInput } from "../../ui";
import { Mini, NumberInput, ProvenanceChip, Row, Section, StringList } from "./fields";
import type { Draft } from "./model";
import { CHANNEL_LABELS, CHANNELS, edit, editedSince, groupProvenance } from "./model";

type Props = {
  draft: Draft;
  onChange: (profile: BrandProfile) => void;
  disabled?: boolean;
  sourceTitle: (id: string | undefined) => string;
};

export function ProfileEditor({ draft, onChange, disabled = false, sourceTitle }: Props) {
  const profile = draft.profile;
  const change = (fn: (copy: BrandProfile) => void) => onChange(edit(profile, fn));
  const chip = (...keys: (keyof BrandProfile)[]): ReactNode => {
    const prefixes = keys.map((key) => `/profile/${key}`);
    return <ProvenanceChip provenance={groupProvenance(draft.provenance, prefixes, editedSince(draft, prefixes))} sourceTitle={sourceTitle} />;
  };
  const add = disabled ? null : (label: string, onClick: () => void) => (
    <Button variant="secondary" size="sm" onClick={onClick}>
      {label}
    </Button>
  );
  const none = (list: unknown[], text: string) => (list.length === 0 ? <p className="text-sm text-slate-500">{text}</p> : null);

  return (
    <div data-testid="profile-editor" className="min-w-0 space-y-4">
      <Section title="Summary and tagline" chip={chip("name", "summary", "tagline", "language")} testId="profile-group-summary">
        <div className="grid min-w-0 gap-3 sm:grid-cols-2">
          <Field label="Name in posts">{(id) => <TextInput id={id} value={profile.name} disabled={disabled} maxLength={80} data-testid="profile-name" onChange={(event) => change((copy) => void (copy.name = event.target.value))} />}</Field>
          <Field label="Language" hint="A language code such as en or de.">
            {(id) => <TextInput id={id} value={profile.language} disabled={disabled} maxLength={12} onChange={(event) => change((copy) => void (copy.language = event.target.value))} />}
          </Field>
        </div>
        <Field label="Tagline">{(id) => <TextInput id={id} value={profile.tagline ?? ""} disabled={disabled} data-testid="profile-tagline" onChange={(event) => change((copy) => void (copy.tagline = event.target.value))} />}</Field>
        <Field label="Summary" hint="What the brand is and does, in a few sentences.">
          {(id) => <TextArea id={id} value={profile.summary} disabled={disabled} data-testid="profile-summary" onChange={(event) => change((copy) => void (copy.summary = event.target.value))} />}
        </Field>
      </Section>

      <Section title="Voice" chip={chip("voice")} testId="profile-group-voice">
        <Field label="How the brand sounds">
          {(id) => <TextArea id={id} rows={3} value={profile.voice.description} disabled={disabled} data-testid="profile-voice" onChange={(event) => change((copy) => void (copy.voice.description = event.target.value))} />}
        </Field>
        <StringList label="Traits" items={profile.voice.traits} disabled={disabled} placeholder="Direct" onChange={(items) => change((copy) => void (copy.voice.traits = items))} />
        <div className="grid min-w-0 gap-3 sm:grid-cols-2">
          <StringList label="Do" items={profile.voice.do} disabled={disabled} onChange={(items) => change((copy) => void (copy.voice.do = items))} />
          <StringList label="Do not" items={profile.voice.dont} disabled={disabled} onChange={(items) => change((copy) => void (copy.voice.dont = items))} />
        </div>
      </Section>

      <Section title="Audience" chip={chip("audience")} testId="profile-group-audience">
        {none(profile.audience, "No audience yet.")}
        {profile.audience.map((item, index) => (
          <Row key={index} disabled={disabled} removeLabel="Remove audience" onRemove={() => change((copy) => void copy.audience.splice(index, 1))}>
            <div className="grid min-w-0 gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
              <Mini label="Who">{(id) => <TextInput id={id} value={item.name} disabled={disabled} onChange={(event) => change((copy) => void (copy.audience[index]!.name = event.target.value))} />}</Mini>
              <Mini label="What matters to them">{(id) => <TextInput id={id} value={item.description} disabled={disabled} onChange={(event) => change((copy) => void (copy.audience[index]!.description = event.target.value))} />}</Mini>
            </div>
          </Row>
        ))}
        {add?.("Add an audience", () => change((copy) => void copy.audience.push({ name: "", description: "" })))}
      </Section>

      <Section title="Offerings" chip={chip("offerings")} testId="profile-group-offerings">
        {none(profile.offerings, "No offerings yet.")}
        {profile.offerings.map((item, index) => (
          <Row key={index} disabled={disabled} removeLabel="Remove offering" onRemove={() => change((copy) => void copy.offerings.splice(index, 1))}>
            <div className="grid min-w-0 gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)_5rem]">
              <Mini label="Name">{(id) => <TextInput id={id} value={item.name} disabled={disabled} onChange={(event) => change((copy) => void (copy.offerings[index]!.name = event.target.value))} />}</Mini>
              <Mini label="Description">{(id) => <TextInput id={id} value={item.description} disabled={disabled} onChange={(event) => change((copy) => void (copy.offerings[index]!.description = event.target.value))} />}</Mini>
              <Mini label="Priority">{(id) => <NumberInput id={id} value={item.priority} min={1} step={1} disabled={disabled} onChange={(value) => change((copy) => void (copy.offerings[index]!.priority = Math.round(value ?? 1)))} />}</Mini>
            </div>
          </Row>
        ))}
        {add?.("Add an offering", () => change((copy) => void copy.offerings.push({ name: "", description: "", priority: copy.offerings.length + 1 })))}
      </Section>

      <Section title="Pillars" hint="The themes the brand posts about, with the share of posts each should get." chip={chip("pillars")} testId="profile-group-pillars">
        {none(profile.pillars, "No pillars yet.")}
        {profile.pillars.map((item, index) => (
          <Row key={index} disabled={disabled} removeLabel="Remove pillar" onRemove={() => change((copy) => void copy.pillars.splice(index, 1))}>
            <div className="grid min-w-0 gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)_5rem]">
              <Mini label="Name">{(id) => <TextInput id={id} value={item.name} disabled={disabled} onChange={(event) => change((copy) => void (copy.pillars[index]!.name = event.target.value))} />}</Mini>
              <Mini label="Description">{(id) => <TextInput id={id} value={item.description} disabled={disabled} onChange={(event) => change((copy) => void (copy.pillars[index]!.description = event.target.value))} />}</Mini>
              <Mini label="Share %">
                {(id) => <NumberInput id={id} value={Math.round(item.share * 100)} min={0} max={100} step={1} disabled={disabled} onChange={(value) => change((copy) => void (copy.pillars[index]!.share = Math.min(100, Math.max(0, value ?? 0)) / 100))} />}
              </Mini>
            </div>
          </Row>
        ))}
        {add?.("Add a pillar", () => change((copy) => void copy.pillars.push({ name: "", description: "", share: 0 })))}
      </Section>

      <Section title="Series" hint="Recurring labels a post can carry." chip={chip("series")} testId="profile-group-series">
        {none(profile.series, "No series yet.")}
        {profile.series.map((item, index) => (
          <Row key={index} disabled={disabled} removeLabel="Remove series" onRemove={() => change((copy) => void copy.series.splice(index, 1))}>
            <div className="grid min-w-0 gap-2 sm:grid-cols-[minmax(0,1fr)_minmax(0,2fr)]">
              <Mini label="Label">{(id) => <TextInput id={id} value={item.label} disabled={disabled} onChange={(event) => change((copy) => void (copy.series[index]!.label = event.target.value))} />}</Mini>
              <Mini label="Description">{(id) => <TextInput id={id} value={item.description} disabled={disabled} onChange={(event) => change((copy) => void (copy.series[index]!.description = event.target.value))} />}</Mini>
            </div>
          </Row>
        ))}
        {add?.("Add a series", () => change((copy) => void copy.series.push({ label: "", description: "" })))}
      </Section>

      <Section title="Channels" chip={chip("channels")} testId="profile-group-channels">
        {none(profile.channels, "No channels yet.")}
        {profile.channels.map((item, index) => (
          <Row key={index} disabled={disabled} removeLabel="Remove channel" onRemove={() => change((copy) => void copy.channels.splice(index, 1))}>
            <div className="grid min-w-0 gap-2 sm:grid-cols-[9rem_8rem_minmax(0,1fr)]">
              <Mini label="Channel">
                {(id) => (
                  <Select id={id} value={item.channel} disabled={disabled} onChange={(event) => change((copy) => void (copy.channels[index]!.channel = event.target.value as Channel))}>
                    {CHANNELS.map((channel) => (
                      <option key={channel} value={channel}>
                        {CHANNEL_LABELS[channel]}
                      </option>
                    ))}
                  </Select>
                )}
              </Mini>
              <Mini label="Status">
                {(id) => (
                  <Select id={id} value={item.status} disabled={disabled} onChange={(event) => change((copy) => void (copy.channels[index]!.status = event.target.value as "active" | "planned"))}>
                    <option value="active">Active</option>
                    <option value="planned">Planned</option>
                  </Select>
                )}
              </Mini>
              <Mini label="Notes">{(id) => <TextInput id={id} value={item.notes} disabled={disabled} onChange={(event) => change((copy) => void (copy.channels[index]!.notes = event.target.value))} />}</Mini>
            </div>
          </Row>
        ))}
        {add?.("Add a channel", () =>
          change((copy) => {
            const free = CHANNELS.find((channel) => !copy.channels.some((item) => item.channel === channel)) ?? "linkedin";
            copy.channels.push({ channel: free, status: "active", notes: "" });
          }),
        )}
      </Section>

      <Section title="Examples" hint="Posts that sound right. The agent reads them for tone." chip={chip("example_posts")} testId="profile-group-examples">
        {none(profile.example_posts, "No example posts yet.")}
        {profile.example_posts.map((item, index) => (
          <Row key={index} disabled={disabled} removeLabel="Remove example" onRemove={() => change((copy) => void copy.example_posts.splice(index, 1))}>
            <div className="grid min-w-0 gap-2 sm:grid-cols-[9rem_minmax(0,1fr)]">
              <Mini label="Channel">
                {(id) => (
                  <Select id={id} value={item.channel} disabled={disabled} onChange={(event) => change((copy) => void (copy.example_posts[index]!.channel = event.target.value as Channel))}>
                    {CHANNELS.map((channel) => (
                      <option key={channel} value={channel}>
                        {CHANNEL_LABELS[channel]}
                      </option>
                    ))}
                  </Select>
                )}
              </Mini>
              <Mini label="Text">{(id) => <TextArea id={id} rows={3} value={item.text} disabled={disabled} onChange={(event) => change((copy) => void (copy.example_posts[index]!.text = event.target.value))} />}</Mini>
            </div>
          </Row>
        ))}
        {add?.("Add an example", () => change((copy) => void copy.example_posts.push({ channel: "linkedin", text: "" })))}
      </Section>

      <Section title="Hashtags" chip={chip("hashtags")} testId="profile-group-hashtags">
        <div className="grid min-w-0 gap-3 sm:grid-cols-2">
          <StringList label="Always use" items={profile.hashtags.always} disabled={disabled} placeholder="#example" onChange={(items) => change((copy) => void (copy.hashtags.always = items))} />
          <StringList label="Never use" items={profile.hashtags.never} disabled={disabled} placeholder="#example" onChange={(items) => change((copy) => void (copy.hashtags.never = items))} />
        </div>
        <div className="max-w-[12rem]">
          <Mini label="Most hashtags per post">
            {(id) => <NumberInput id={id} value={profile.hashtags.max_per_post} min={0} max={30} step={1} disabled={disabled} onChange={(value) => change((copy) => void (copy.hashtags.max_per_post = Math.min(30, Math.max(0, Math.round(value ?? 0)))))} />}
          </Mini>
        </div>
      </Section>

      <Section title="Goals" chip={chip("goals", "logo_rules")} testId="profile-group-goals">
        <StringList label="What the content should achieve" items={profile.goals} disabled={disabled} testId="profile-goals" onChange={(items) => change((copy) => void (copy.goals = items))} />
        <StringList label="Logo rules" items={profile.logo_rules} disabled={disabled} onChange={(items) => change((copy) => void (copy.logo_rules = items))} />
      </Section>
    </div>
  );
}
