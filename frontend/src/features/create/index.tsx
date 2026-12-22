// The create screen: one form that starts production and goes to the post with the run in progress.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router";

import { api, ApiError } from "../../api/client";
import type { BrandDetail, BrandSummary, Channel, CreateFormat, PostCreate, PostCreated, Readiness } from "../../api/types";
import { keys } from "../../app/query";
import { useBrands, useSession } from "../../app/session";
import { Button, EmptyState, ErrorNote, Field, Select, TextArea } from "../../ui";
import { ALL_CHANNELS, channelName, formatName, IssueList, issuesOf, linkButtonClass, Loading } from "../posts/shared";
import type { DirectionForm } from "./direction";
import { directionProblems, emptyDirection, formToDirection } from "./direction";
import { DirectionFields } from "./DirectionFields";

const FORMATS: CreateFormat[] = ["auto", "image", "carousel", "video", "animation"];
const FORMAT_HINTS: Record<CreateFormat, string> = {
  auto: "The agent picks an image or a carousel, whichever fits the idea.",
  image: "One image.",
  carousel: "Several slides people swipe through.",
  video: "Your post in the brand's motion: numbers count up, charts grow, scenes slide. MP4 and GIF.",
  animation: "A custom looping animation the agent writes from your idea, checked against your brand's colours, fonts and margins.",
};
const TOPIC_MIN = 3;
const TOPIC_MAX = 2000;
const CHOICE = "flex min-h-9 cursor-pointer items-center gap-2 rounded-md border px-3 py-1.5 text-sm";
const CHIP = "inline-flex min-h-9 cursor-pointer items-center rounded-full border px-4 py-1.5 text-sm font-medium focus-within:ring-2 focus-within:ring-indigo-400";

function ReadinessList({ brand, readiness }: { brand: BrandSummary; readiness: Readiness }) {
  const setup = `/setup/${brand.id}`;
  const page = `/brands/${brand.id}`;
  const items: { key: string; text: string; to: string; link: string }[] = [];
  if (!readiness.has_version) items.push({ key: "version", text: "The brand has no saved version yet.", to: setup, link: "Finish the setup" });
  for (const family of readiness.fonts_missing) items.push({ key: `font-${family}`, text: `The font "${family}" is missing.`, to: readiness.has_version ? page : setup, link: "Add the font" });
  // a missing logo never blocks: the brand name is drawn as a wordmark until one is uploaded (A132)
  for (const issue of readiness.issues.filter((item) => item.severity === "error")) {
    items.push({ key: `issue-${issue.path}-${issue.code}`, text: issue.message, to: readiness.has_version ? page : setup, link: "Fix it in the design system" });
  }
  if (items.length === 0) items.push({ key: "other", text: "The brand is not ready to make posts yet.", to: readiness.has_version ? page : setup, link: "Open the brand" });
  return (
    <div data-testid="create-readiness" className="rounded-md border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
      <p className="font-medium">{brand.name} is not ready to make posts. Fix these first:</p>
      <ul className="mt-2 space-y-1">
        {items.map((item) => (
          <li key={item.key} data-testid="readiness-item" className="flex flex-wrap items-baseline gap-x-2">
            <span>{item.text}</span>
            <Link to={item.to} className="font-medium text-indigo-700 underline">
              {item.link}
            </Link>
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function CreatePage() {
  const navigate = useNavigate();
  const client = useQueryClient();
  const { session, can } = useSession();
  const { brands, current, loading: brandsLoading, error: brandsError, refetch: refetchBrands } = useBrands();
  const [brandId, setBrandId] = useState<string>("");
  const [topic, setTopic] = useState("");
  const [channels, setChannels] = useState<Channel[]>(["linkedin"]);
  const [format, setFormat] = useState<CreateFormat>("auto");
  const directionFormat = format === "animation" ? "video" : format;
  const [direction, setDirection] = useState<DirectionForm>(emptyDirection);
  const [touched, setTouched] = useState(false);

  useEffect(() => {
    if (!brandId && current) setBrandId(current.id);
  }, [brandId, current]);

  const brand = brands.find((item) => item.id === brandId) ?? null;
  const detail = useQuery({
    queryKey: keys.brand(brandId),
    queryFn: () => api.get<BrandDetail>(`/brands/${encodeURIComponent(brandId)}`),
    enabled: Boolean(brandId),
  });
  const design = detail.data?.design_system ?? null;
  const readiness = detail.data?.readiness ?? brand?.readiness ?? null;
  const video = session?.capabilities.video;

  const changeBrand = (id: string) => {
    setBrandId(id);
    // sizes, modes and visuals belong to a brand: start the choices again, keep the words
    setDirection((value) => ({ ...value, visual_type: "", mode: "", sizes: {}, references: [], kept_reference_ids: [] }));
  };

  const create = useMutation({
    mutationFn: (body: PostCreate) => api.post<PostCreated>("/posts", body),
    onSuccess: (created) => {
      void client.invalidateQueries({ queryKey: keys.posts() });
      navigate(`/posts/${created.post_id}`);
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === "brand_not_ready") void detail.refetch();
    },
  });

  const topicText = topic.trim();
  const problems: string[] = [];
  if (topicText.length < TOPIC_MIN) problems.push("Say what the post is about (at least 3 characters).");
  if (topic.length > TOPIC_MAX) problems.push(`The topic can have at most ${TOPIC_MAX} characters.`);
  if (channels.length === 0) problems.push("Choose at least one channel.");
  problems.push(...directionProblems(direction, design, directionFormat));

  if (brandsLoading) return <Loading />;
  if (brandsError) return <ErrorNote error={brandsError} onRetry={() => void refetchBrands()} />;
  if (brands.length === 0) {
    return (
      <EmptyState
        title="Set up a brand first"
        text="A post is made in the voice and the design of a brand. Set one up, then come back."
        action={
          <Link to="/setup" className="inline-flex min-h-9 items-center rounded-md bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700">
            Set up a brand
          </Link>
        }
      />
    );
  }
  if (!can("editor")) {
    return <EmptyState testId="create-forbidden" title="You can look, not create" text="Creating a post needs the editor role. Ask an admin of your workspace." />;
  }

  const submit = () => {
    setTouched(true);
    if (problems.length > 0 || !brandId) return;
    const ordered = ALL_CHANNELS.filter((channel) => channels.includes(channel));
    const body: PostCreate = { brand_id: brandId, topic: topicText, channels: ordered, format };
    const given = formToDirection(direction, ordered, directionFormat);
    if (Object.keys(given).length > 0) body.direction = given;
    create.mutate(body);
  };
  const busy = create.isPending;
  const notReady = readiness !== null && !readiness.ready;

  const channelSummary = ALL_CHANNELS.filter((channel) => channels.includes(channel)).map(channelName).join(", ") || "no channel";
  const chosenOptions = [direction.angle, direction.visual_type, direction.mode, direction.series_label, direction.source, direction.basis].filter(Boolean).length
    + Object.values(direction.sizes).filter(Boolean).length + direction.references.length;

  return (
    <div className="mx-auto w-full min-w-0 max-w-3xl">
      <div className="flex min-w-0 flex-wrap items-start justify-between gap-2">
        <h1 className="text-xl font-semibold text-slate-900">Create a post</h1>
        <Link to="/upload" data-testid="create-upload-link" className={linkButtonClass()}>
          Made it elsewhere? Upload a post
        </Link>
      </div>
      <p className="mt-1 text-sm text-slate-600">Describe the idea. The agent writes the captions and designs the visual in {brand?.name ?? "your brand"}'s style; you review it before anything goes out.</p>

      <form
        data-testid="create-form"
        className="mt-5 grid min-w-0 gap-4"
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          submit();
        }}
      >
        <Field label="What is the post about?" hint={`Paste the facts and numbers you want used. ${topic.length} / ${TOPIC_MAX}`} error={touched && topicText.length < TOPIC_MIN ? "Say what the post is about (at least 3 characters)." : topic.length > TOPIC_MAX ? `At most ${TOPIC_MAX} characters.` : undefined}>
          {(id) => (
            <TextArea id={id} rows={5} data-testid="create-topic" value={topic} disabled={busy} autoFocus placeholder="For example: 68% of our clients moved an AI pilot into production this year. Say what made the difference." onChange={(event) => setTopic(event.target.value)} />
          )}
        </Field>

        <fieldset className="min-w-0" disabled={busy}>
          <legend className="mb-1 block text-sm font-medium text-slate-800">Format</legend>
          <div className="flex flex-wrap gap-2" role="radiogroup">
            {FORMATS.map((key) => {
              const unavailable = (key === "video" || key === "animation") && video !== undefined && !video.available;
              return (
                <label key={key} className={`${CHIP} ${format === key ? "border-indigo-600 bg-indigo-600 text-white" : "border-slate-300 bg-white text-slate-800 hover:border-slate-400"} ${unavailable ? "cursor-not-allowed opacity-50" : ""}`}>
                  <input type="radio" name="format" className="sr-only" data-testid={`format-${key}`} checked={format === key} disabled={unavailable} onChange={() => setFormat(key)} />
                  {key === "auto" ? "Agent picks" : key === "animation" ? "Animation from my idea" : formatName(key)}
                </label>
              );
            })}
          </div>
          <p className="mt-1 text-xs text-slate-500">{FORMAT_HINTS[format]}</p>
          {video && !video.available ? (
            <p className="mt-1 text-xs text-amber-800" data-testid="video-unavailable">
              Video is not available: {video.reason || "this machine cannot make video yet."}
            </p>
          ) : null}
        </fieldset>

        <Field label="Creative direction (optional)" hint="The angle, mood or anything the agent must follow. Brand rules still apply; a conflict is shown on the post.">
          {(id) => <TextArea id={id} rows={2} data-testid="direction-notes" value={direction.notes} disabled={busy} maxLength={2000} placeholder="Lead with the number. Calm, no hype." onChange={(event) => setDirection({ ...direction, notes: event.target.value })} />}
        </Field>

        <details data-testid="direction-panel" className="min-w-0 rounded-lg border border-slate-200 bg-white p-4">
          <summary className="cursor-pointer text-sm font-medium text-slate-800">
            More options <span className="font-normal text-slate-500">· {channelSummary}{chosenOptions > 0 ? ` · ${chosenOptions} set` : " · everything else on auto"}</span>
          </summary>
          <div className="mt-4 grid min-w-0 gap-4">
            {brands.length > 1 ? (
              <Field label="Brand">
                {(id) => (
                  <Select id={id} data-testid="create-brand" value={brandId} disabled={busy} onChange={(event) => changeBrand(event.target.value)}>
                    {brands.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.name}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
            ) : null}
            <fieldset className="min-w-0" disabled={busy}>
              <legend className="mb-1 block text-sm font-medium text-slate-800">Channels</legend>
              <div className="flex flex-wrap gap-2">
                {ALL_CHANNELS.map((channel) => {
                  const on = channels.includes(channel);
                  return (
                    <label key={channel} className={`${CHOICE} ${on ? "border-indigo-600 bg-indigo-50" : "border-slate-300 bg-white"}`}>
                      <input
                        type="checkbox"
                        data-testid={`channel-${channel}`}
                        checked={on}
                        onChange={(event) => setChannels((value) => (event.target.checked ? [...value, channel] : value.filter((item) => item !== channel)))}
                      />
                      {channelName(channel)}
                    </label>
                  );
                })}
              </div>
              {touched && channels.length === 0 ? (
                <p className="mt-1 text-xs text-rose-700" role="alert">
                  Choose at least one channel.
                </p>
              ) : null}
            </fieldset>
            {detail.isPending && brandId ? <Loading label="Loading the brand…" /> : null}
            {detail.error ? <ErrorNote error={detail.error} onRetry={() => void detail.refetch()} /> : null}
            <DirectionFields brandId={brandId} design={design} channels={ALL_CHANNELS.filter((channel) => channels.includes(channel))} format={directionFormat} value={direction} onChange={setDirection} disabled={busy} hideNotes />
          </div>
        </details>

        {touched && problems.length > 0 ? (
          <ul data-testid="create-problems" role="alert" className="list-disc space-y-1 rounded-md border border-rose-200 bg-rose-50 py-2 pl-7 pr-3 text-sm text-rose-900">
            {problems.map((problem) => (
              <li key={problem}>{problem}</li>
            ))}
          </ul>
        ) : null}
        {create.error ? (
          <div className="grid gap-2">
            <ErrorNote error={create.error} testId="create-error" />
            {issuesOf(create.error).length > 1 ? <IssueList issues={issuesOf(create.error)} testId="create-issues" /> : null}
          </div>
        ) : null}

        {notReady && brand && readiness ? (
          <ReadinessList brand={brand} readiness={readiness} />
        ) : (
          <div>
            <Button type="submit" data-testid="create-submit" loading={busy} disabled={!brandId}>
              Create post
            </Button>
          </div>
        )}
      </form>
    </div>
  );
}
