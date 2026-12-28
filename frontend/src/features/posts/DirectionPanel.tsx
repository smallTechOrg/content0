// The creative direction given for this post, and "Change direction and regenerate".
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../../api/client";
import type { DesignSystem, JobStarted, RegenerateBody, RequestFormat } from "../../api/types";
import { useSession } from "../../app/session";
import { Button, ErrorNote, Field, Select } from "../../ui";
import type { DirectionForm } from "../create/direction";
import { directionProblems, directionToForm, formToDirection, visualName } from "../create/direction";
import { DirectionFields } from "../create/DirectionFields";
import type { PostPanelProps } from "./context";
import { channelName, formatName, IssueList, issuesOf, Section } from "./shared";

const FORMATS: RequestFormat[] = ["image", "carousel", "video", "auto"];

type Props = PostPanelProps & { design: DesignSystem | null };

export function DirectionPanel({ post, editable, canEdit, onJobStarted, design }: Props) {
  const { session } = useSession();
  const [open, setOpen] = useState(false);
  const [form, setForm] = useState<DirectionForm>(() => directionToForm(post.direction));
  const [format, setFormat] = useState<RequestFormat>(post.format);
  const [touched, setTouched] = useState(false);
  const direction = post.direction;
  const videoOff = session ? !session.capabilities.video.available : false;

  const rows: { label: string; value: string }[] = [];
  if (direction.angle) rows.push({ label: "Angle", value: direction.angle });
  if (direction.notes) rows.push({ label: "Notes", value: direction.notes });
  if (direction.visual_type) rows.push({ label: "Visual", value: visualName(direction.visual_type) });
  if (direction.mode) rows.push({ label: "Mode", value: design?.modes[direction.mode]?.label || direction.mode });
  for (const channel of post.channels) {
    const key = direction.sizes?.[channel];
    if (key) rows.push({ label: `Size for ${channelName(channel)}`, value: design?.sizes.find((size) => size.key === key)?.label ?? key });
  }
  if (direction.slide_count) rows.push({ label: "Slides", value: String(direction.slide_count) });
  if (direction.duration_s) rows.push({ label: "Length", value: `${direction.duration_s} seconds` });
  if (direction.series_label) rows.push({ label: "Series label", value: direction.series_label });
  if (direction.source) rows.push({ label: "Source", value: direction.source });
  if (direction.basis) rows.push({ label: "Data basis", value: direction.basis });
  if (direction.reference_ids?.length) rows.push({ label: "References", value: direction.reference_ids.length === 1 ? "1 attached" : `${direction.reference_ids.length} attached` });

  const problems = directionProblems(form, design, format);
  const regenerate = useMutation({
    mutationFn: () => {
      const body: RegenerateBody = { direction: formToDirection(form, post.channels, format), format };
      return api.post<JobStarted>(`/posts/${post.id}/regenerate`, body);
    },
    onSuccess: async () => {
      await onJobStarted();
      setOpen(false);
      setTouched(false);
    },
  });
  const issues = issuesOf(regenerate.error);

  return (
    <Section
      title="Direction"
      testId="post-direction"
      actions={
        canEdit && !open && !post.uploaded ? (
          <Button
            variant="secondary"
            size="sm"
            data-testid="post-regenerate"
            disabled={!editable}
            onClick={() => {
              setForm(directionToForm(post.direction));
              setFormat(post.format);
              regenerate.reset();
              setOpen(true);
            }}
          >
            Change direction and regenerate
          </Button>
        ) : null
      }
    >
      {rows.length === 0 ? (
        <p className="text-sm text-slate-600" data-testid="direction-none">
          No creative direction was given: the agent decided by the brand's rules.
        </p>
      ) : (
        <dl className="grid min-w-0 gap-x-4 gap-y-2 text-sm sm:grid-cols-[10rem_minmax(0,1fr)]" data-testid="direction-given">
          {rows.map((row) => (
            <div key={row.label} className="contents">
              <dt className="font-medium text-slate-600">{row.label}</dt>
              <dd className="min-w-0 whitespace-pre-wrap break-words text-slate-900">{row.value}</dd>
            </div>
          ))}
        </dl>
      )}

      {open ? (
        <form
          data-testid="regenerate-form"
          className="mt-4 grid min-w-0 gap-4 rounded-md border border-indigo-200 p-3 sm:p-4"
          noValidate
          onSubmit={(event) => {
            event.preventDefault();
            setTouched(true);
            if (problems.length === 0) regenerate.mutate();
          }}
        >
          <p className="text-sm text-slate-700">The post is produced again with this direction. What it has now stays in the history and can be restored.</p>
          <Field label="Format" hint={videoOff ? `Video is not available: ${session?.capabilities.video.reason ?? "this machine cannot make video yet."}` : undefined}>
            {(id) => (
              <Select id={id} data-testid="regenerate-format" value={format} disabled={regenerate.isPending} onChange={(event) => setFormat(event.target.value as RequestFormat)}>
                {FORMATS.map((key) => (
                  <option key={key} value={key} disabled={key === "video" && videoOff}>
                    {formatName(key)}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <DirectionFields brandId={post.brand_id} design={design} channels={post.channels} format={format} value={form} onChange={setForm} disabled={regenerate.isPending} />
          {touched && problems.length > 0 ? (
            <ul role="alert" className="list-disc space-y-1 rounded-md border border-rose-200 bg-rose-50 py-2 pl-7 pr-3 text-sm text-rose-900" data-testid="regenerate-problems">
              {problems.map((problem) => (
                <li key={problem}>{problem}</li>
              ))}
            </ul>
          ) : null}
          {regenerate.error ? <div className="grid gap-2">{issues.length > 1 ? <IssueList issues={issues} /> : <ErrorNote error={regenerate.error} testId="regenerate-error" />}</div> : null}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" data-testid="regenerate-submit" loading={regenerate.isPending} disabled={!editable}>
              Regenerate
            </Button>
            <Button variant="secondary" disabled={regenerate.isPending} onClick={() => setOpen(false)}>
              Cancel
            </Button>
          </div>
        </form>
      ) : null}
    </Section>
  );
}
