// Repurpose candidates of one item: the point, the passage quoted from the item, the suggested format and the
// slide points. Pick one into an idea for the backlog, or produce it now as a post (channels, format and an
// optional creative direction), or dismiss it. A picked candidate links to what it became.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { useState } from "react";
import { Link } from "react-router";

import type { CandidatePick, Channel, Direction, Format, PropertyItem, RepurposeCandidate } from "../../api/types";
import { keys } from "../../app/query";
import { useSession } from "../../app/session";
import { Badge, Button, ErrorNote, Field, Select, TextArea, TextInput, useToast } from "../../ui";
import { useBrand } from "../brands/api";
import { ALL_CHANNELS, ALL_FORMATS, channelName, formatName } from "../posts/shared";
import { propertyApi, propertyKeys } from "./api";

type ProduceProps = {
  brandId: string;
  candidate: RepurposeCandidate;
  busy: boolean;
  onSubmit: (body: CandidatePick) => void;
  onCancel: () => void;
};

function ProduceForm({ brandId, candidate, busy, onSubmit, onCancel }: ProduceProps) {
  const brand = useBrand(brandId);
  const active = (brand.data?.profile?.channels ?? []).filter((entry) => entry.status === "active").map((entry) => entry.channel);
  const [channels, setChannels] = useState<Channel[] | null>(null);
  const chosen = channels ?? (active.length > 0 ? active.slice(0, 3) : (["linkedin"] as Channel[]));
  const [format, setFormat] = useState<Format>(candidate.format);
  const [angle, setAngle] = useState("");
  const [notes, setNotes] = useState("");
  const design = brand.data?.design_system ?? null;
  const askMode = Boolean(design?.process.ask_mode);
  const modes = design ? Object.entries(design.modes) : [];
  const [mode, setMode] = useState("");
  const [problem, setProblem] = useState<string | null>(null);

  const toggle = (channel: Channel) =>
    setChannels(chosen.includes(channel) ? chosen.filter((key) => key !== channel) : ALL_CHANNELS.filter((key) => key === channel || chosen.includes(key)));

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (chosen.length === 0) {
      setProblem("Choose at least one channel.");
      return;
    }
    if (askMode && !mode) {
      setProblem("Choose a mode: this brand asks for it on every post.");
      return;
    }
    setProblem(null);
    const direction: Direction = {};
    if (angle.trim()) direction.angle = angle.trim();
    if (notes.trim()) direction.notes = notes.trim();
    if (mode) direction.mode = mode;
    onSubmit({ to: "post", channels: chosen, format, ...(Object.keys(direction).length > 0 ? { direction } : {}) });
  };

  return (
    <form onSubmit={submit} noValidate className="grid min-w-0 gap-3 rounded-md border border-slate-200 bg-slate-50 p-3" data-testid="candidate-produce-form">
      <fieldset className="min-w-0">
        <legend className="mb-1 text-sm font-medium text-slate-800">Channels</legend>
        <div className="flex flex-wrap gap-3 text-sm">
          {ALL_CHANNELS.map((channel) => (
            <label key={channel} className="inline-flex items-center gap-1.5">
              <input type="checkbox" data-testid={`candidate-channel-${channel}`} checked={chosen.includes(channel)} onChange={() => toggle(channel)} />
              {channelName(channel)}
            </label>
          ))}
        </div>
      </fieldset>
      <div className="grid min-w-0 gap-3 sm:grid-cols-2">
        <Field label="Format">
          {(id) => (
            <Select id={id} data-testid="candidate-format-select" value={format} onChange={(event) => setFormat(event.target.value as Format)}>
              {ALL_FORMATS.map((key) => (
                <option key={key} value={key}>
                  {formatName(key)}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {modes.length > 0 ? (
          <Field label={askMode ? "Mode" : "Mode (optional)"}>
            {(id) => (
              <Select id={id} data-testid="candidate-mode" value={mode} onChange={(event) => setMode(event.target.value)}>
                <option value="">{askMode ? "Choose a mode" : "The agent decides"}</option>
                {modes.map(([key, value]) => (
                  <option key={key} value={key}>
                    {value.label || key}
                  </option>
                ))}
              </Select>
            )}
          </Field>
        ) : null}
      </div>
      <Field label="Angle (optional)">
        {(id) => <TextInput id={id} data-testid="candidate-angle" value={angle} maxLength={300} onChange={(event) => setAngle(event.target.value)} />}
      </Field>
      <Field label="Notes for the agent (optional)" hint={format === "carousel" && candidate.slide_points.length > 0 ? "The slide points are added to these notes." : undefined}>
        {(id) => <TextArea id={id} rows={3} data-testid="candidate-notes" value={notes} maxLength={2000} onChange={(event) => setNotes(event.target.value)} />}
      </Field>
      {problem ? (
        <p className="text-sm text-rose-700" role="alert" data-testid="candidate-produce-problem">
          {problem}
        </p>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" loading={busy} data-testid="candidate-produce-start">
          Produce the post
        </Button>
        <Button variant="secondary" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

type RowProps = { brandId: string; item: PropertyItem; candidate: RepurposeCandidate };

function CandidateRow({ brandId, item, candidate }: RowProps) {
  const { can } = useSession();
  const client = useQueryClient();
  const toast = useToast();
  const [producing, setProducing] = useState(false);
  const canAct = can("editor") && candidate.status !== "picked";

  const refresh = () => {
    void client.invalidateQueries({ queryKey: propertyKeys.candidates(item.id) });
    void client.invalidateQueries({ queryKey: propertyKeys.itemsAll(item.property_id) });
  };
  const pick = useMutation({
    mutationFn: (body: CandidatePick) => propertyApi.pick(item.property_id, item.id, candidate.id, body),
    onSuccess: (answer) => {
      refresh();
      setProducing(false);
      if (answer.post_id) {
        void client.invalidateQueries({ queryKey: keys.posts() });
        void client.invalidateQueries({ queryKey: propertyKeys.coverage(brandId) });
        toast.show("Post created. The agent is producing it.", "success");
      } else {
        void client.invalidateQueries({ queryKey: ["ideas"] });
        toast.show("Idea added to the backlog", "success");
      }
    },
  });
  const dismiss = useMutation({
    mutationFn: () => propertyApi.dismiss(item.property_id, item.id, candidate.id),
    onSuccess: () => {
      refresh();
      toast.show("Candidate dismissed", "info");
    },
  });
  const error = pick.error ?? dismiss.error;

  return (
    <li
      data-testid="candidate-row"
      data-candidate-id={candidate.id}
      data-status={candidate.status}
      data-format={candidate.format}
      className={`grid min-w-0 gap-2 rounded-md border p-3 ${candidate.status === "dismissed" ? "border-slate-200 bg-slate-50" : "border-slate-200 bg-white"}`}
    >
      <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
        <p className="min-w-0 flex-1 break-words text-sm font-medium text-slate-900" data-testid="candidate-point">
          {candidate.point}
        </p>
        <div className="flex flex-wrap gap-1">
          <Badge tone="info" data-testid="candidate-format">
            {formatName(candidate.format)}
          </Badge>
          {candidate.status === "picked" ? <Badge tone="success">Picked</Badge> : null}
          {candidate.status === "dismissed" ? <Badge>Dismissed</Badge> : null}
        </div>
      </div>
      <blockquote className="min-w-0 whitespace-pre-wrap break-words border-l-4 border-slate-300 pl-3 text-sm italic text-slate-700" data-testid="candidate-passage">
        {candidate.passage}
      </blockquote>
      {candidate.slide_points.length > 0 ? (
        <ol className="list-decimal space-y-0.5 pl-5 text-sm text-slate-700" data-testid="candidate-slides">
          {candidate.slide_points.map((point, index) => (
            <li key={index} className="break-words">
              {point}
            </li>
          ))}
        </ol>
      ) : null}
      {candidate.post_id ? (
        <p className="text-sm">
          <Link to={`/posts/${candidate.post_id}`} className="font-medium text-indigo-700 hover:underline" data-testid="candidate-post-link">
            Open the post made from it
          </Link>
        </p>
      ) : null}
      {candidate.idea_id ? (
        <p className="text-sm text-slate-700">
          In the idea backlog.{" "}
          <Link to="/calendar" className="font-medium text-indigo-700 hover:underline" data-testid="candidate-idea-link">
            Open the calendar
          </Link>
        </p>
      ) : null}
      {canAct && !producing ? (
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="secondary" loading={pick.isPending} onClick={() => pick.mutate({ to: "idea" })} data-testid="candidate-make-idea">
            Make an idea
          </Button>
          <Button size="sm" onClick={() => setProducing(true)} data-testid="candidate-produce">
            Produce now
          </Button>
          {candidate.status === "new" ? (
            <Button size="sm" variant="ghost" loading={dismiss.isPending} onClick={() => dismiss.mutate()} data-testid="candidate-dismiss">
              Dismiss
            </Button>
          ) : null}
        </div>
      ) : null}
      {canAct && producing ? <ProduceForm brandId={brandId} candidate={candidate} busy={pick.isPending} onSubmit={(body) => pick.mutate(body)} onCancel={() => setProducing(false)} /> : null}
      {error ? <ErrorNote error={error} testId="candidate-error" /> : null}
    </li>
  );
}

type ListProps = { brandId: string; item: PropertyItem; candidates: RepurposeCandidate[] };

export function CandidateList({ brandId, item, candidates }: ListProps) {
  const [showDismissed, setShowDismissed] = useState(false);
  const dismissed = candidates.filter((candidate) => candidate.status === "dismissed").length;
  const shown = showDismissed ? candidates : candidates.filter((candidate) => candidate.status !== "dismissed");
  return (
    <div className="grid min-w-0 gap-2" data-testid="candidate-list">
      {shown.length === 0 ? <p className="text-sm text-slate-600">No candidates to show.</p> : null}
      <ul className="grid min-w-0 gap-2">
        {shown.map((candidate) => (
          <CandidateRow key={candidate.id} brandId={brandId} item={item} candidate={candidate} />
        ))}
      </ul>
      {dismissed > 0 ? (
        <div>
          <Button size="sm" variant="ghost" onClick={() => setShowDismissed(!showDismissed)} data-testid="candidates-show-dismissed">
            {showDismissed ? "Hide dismissed" : `Show dismissed (${dismissed})`}
          </Button>
        </div>
      ) : null}
    </div>
  );
}
