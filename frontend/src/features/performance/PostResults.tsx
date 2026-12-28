// Results on the post page (phase 4): per published channel, type in the numbers a few days after posting. A blank
// box means "don't know", never zero. Shown only once the post is live on at least one channel.
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { api, describeError } from "../../api/client";
import type { ChannelMetrics, MetricEntry, MetricOrigin, MetricSnapshot, PostDetail, PostMetrics } from "../../api/types";
import { keys } from "../../app/query";
import { useSession } from "../../app/session";
import { Button, TextInput, useToast } from "../../ui";
import { channelName, Section } from "../posts/shared";
import { hasPack, localTime, useRefreshPublishing } from "../publish/api";

export const METRIC_FIELDS = ["impressions", "reactions", "comments", "shares", "clicks", "saves", "follows"] as const;
export type MetricField = (typeof METRIC_FIELDS)[number];

export const METRIC_LABELS: Record<MetricField, string> = {
  impressions: "Views (impressions)",
  reactions: "Reactions",
  comments: "Comments",
  shares: "Shares",
  clicks: "Link clicks",
  saves: "Saves",
  follows: "Follows",
};

const ORIGINS: Record<MetricOrigin, string> = { typed: "typed in", csv: "from a CSV", source: "from the metrics source" };

type Values = Record<MetricField, string>;

function initial(latest: MetricSnapshot | null): Values {
  const values = {} as Values;
  for (const field of METRIC_FIELDS) {
    const value = latest?.[field];
    values[field] = value === null || value === undefined ? "" : String(value);
  }
  return values;
}

function LatestLine({ channel, latest }: { channel: ChannelMetrics["channel"]; latest: MetricSnapshot }) {
  const parts = METRIC_FIELDS.filter((field) => latest[field] !== null && latest[field] !== undefined).map((field) => `${METRIC_LABELS[field]} ${latest[field]?.toLocaleString()}`);
  return (
    <p data-testid={`metrics-latest-${channel}`} className="break-words text-sm text-slate-700">
      <span className="font-medium">Latest: </span>
      {parts.length > 0 ? parts.join(" · ") : "no numbers"}
      <span className="block text-xs text-slate-500">
        {ORIGINS[latest.origin] ?? latest.origin}, {localTime(latest.captured_at)}
      </span>
    </p>
  );
}

function ChannelNumbers({ postId, item, canEdit }: { postId: string; item: ChannelMetrics; canEdit: boolean }) {
  const toast = useToast();
  const refresh = useRefreshPublishing();
  const [values, setValues] = useState<Values>(() => initial(item.latest));
  const label = channelName(item.channel);

  const entry: MetricEntry = { channel: item.channel };
  let invalid = false;
  let filled = 0;
  for (const field of METRIC_FIELDS) {
    const text = values[field].trim();
    if (text === "") continue;
    const number = Number(text);
    if (!Number.isInteger(number) || number < 0) invalid = true;
    else {
      entry[field] = number;
      filled += 1;
    }
  }

  const save = useMutation({
    mutationFn: () => api.post<PostMetrics>(`/posts/${encodeURIComponent(postId)}/metrics`, entry),
    onSuccess: () => {
      toast.show(`Numbers saved for ${label}`, "success");
      refresh(postId);
    },
  });
  const error = save.error ? describeError(save.error) : null;

  return (
    <article data-testid={`metrics-channel-${item.channel}`} className="grid min-w-0 gap-3 rounded-md border border-slate-200 p-3">
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-900">{label}</h3>
        {item.url ? (
          <a href={item.url} target="_blank" rel="noopener noreferrer" className="min-w-0 break-all text-xs text-indigo-700 hover:underline">
            Open the live post
          </a>
        ) : null}
      </div>
      {item.latest ? (
        <LatestLine channel={item.channel} latest={item.latest} />
      ) : (
        <p data-testid={`metrics-empty-${item.channel}`} className="text-sm text-slate-600">
          Add the numbers from {label} a few days after posting. They feed Performance and next week's plan.
        </p>
      )}
      {canEdit ? (
        <form
          className="grid min-w-0 gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (!invalid && filled > 0) save.mutate();
          }}
        >
          <div className="grid min-w-0 grid-cols-2 gap-2 sm:grid-cols-3">
            {METRIC_FIELDS.map((field) => (
              <label key={field} className="grid min-w-0 gap-1 text-xs font-medium text-slate-700">
                {METRIC_LABELS[field]}
                <TextInput
                  type="number"
                  inputMode="numeric"
                  min={0}
                  step={1}
                  placeholder="Unknown"
                  data-testid={`metrics-${item.channel}-${field}`}
                  value={values[field]}
                  onChange={(event) => setValues((current) => ({ ...current, [field]: event.target.value }))}
                />
              </label>
            ))}
          </div>
          <p className="text-xs text-slate-500">Leave a box empty when you don't know the number.</p>
          {invalid ? (
            <p role="alert" className="text-sm text-rose-700">
              Numbers must be whole and zero or more.
            </p>
          ) : null}
          {error ? (
            <p role="alert" className="text-sm text-rose-700">
              {error.message}
              {error.hint ? ` ${error.hint}` : ""}
            </p>
          ) : null}
          <div>
            <Button type="submit" variant="secondary" data-testid={`metrics-save-${item.channel}`} disabled={invalid || filled === 0} loading={save.isPending}>
              Save numbers
            </Button>
          </div>
        </form>
      ) : null}
    </article>
  );
}

export function PostResults({ post }: { post: PostDetail }) {
  const { can } = useSession();
  const enabled = hasPack(post.status);
  const query = useQuery({
    queryKey: keys.postMetrics(post.id),
    queryFn: () => api.get<PostMetrics>(`/posts/${encodeURIComponent(post.id)}/metrics`),
    enabled,
  });
  const channels = query.data?.channels ?? [];
  if (!enabled || channels.length === 0) return null;

  return (
    <Section title="Results" testId="metrics-panel" note="How the post did on each channel. The numbers feed Performance and next week's plan.">
      <div className="grid min-w-0 gap-3">
        {channels.map((item) => (
          <ChannelNumbers key={`${item.channel}-${item.latest?.id ?? "none"}`} postId={post.id} item={item} canEdit={can("editor")} />
        ))}
      </div>
    </Section>
  );
}
