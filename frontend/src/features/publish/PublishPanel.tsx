// Post it (phase 4; A222-A229): per channel, where the post stands, and the one thing to do next.
// - Channels the brand posts through Zernio (an account picked on Connections) get "Publish now" and "Schedule";
//   each asks first, showing exactly what goes where: the account, the caption and the files (and the time). A
//   post handed to Zernio goes out at its time even if content0 is down; it can be cancelled or moved.
// - With the dormant LinkedIn page publisher (A221) instead, the LinkedIn row can publish now the same way.
// - Every other channel keeps the ready-to-post pack: post it yourself, then paste the live link.
// Mounted at the top of the ready-to-post pack.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { FormEvent } from "react";
import { useState } from "react";

import { api, ApiError, describeError } from "../../api/client";
import type {
  Channel,
  ChannelAccount,
  ChannelAccountUpdate,
  ChannelPack,
  ConnState,
  MarkPublished,
  PostDetail,
  PostPack,
  Publication,
  PublishingState,
  ScheduleRequest,
} from "../../api/types";
import { keys } from "../../app/query";
import { useSession } from "../../app/session";
import { Badge, Button, ErrorNote, TextInput, useToast } from "../../ui";
import { channelName, Loading } from "../posts/shared";
import { RemovedInZernio } from "./Notices";
import { defaultScheduleValue, localTime, notSettled, publicationLabel, publicationTone, toLocalInput, usePublishing, useRefreshPublishing } from "./api";
import type { ShownPublication } from "./api";
import { usePostingState } from "./posting";

const BY_HAND = "Post it yourself: copy the caption, download the files, post, then paste the live link here.";

function InlineError({ error, testId }: { error: unknown; testId: string }) {
  if (!error) return null;
  const { message, hint } = describeError(error);
  return (
    <p role="alert" data-testid={testId} className="break-words text-sm text-rose-700">
      {message}
      {hint ? ` ${hint}` : ""}
    </p>
  );
}

/** Where each Zernio channel goes: the picked account's name, per channel. Empty without Zernio. */
type Targets = Partial<Record<Channel, string>>;

/** What the LinkedIn page publisher (A221) can do for this row; absent for other channels and when there is none. */
type Direct = {
  /** Publish now is offered (connected, post approved or scheduled). */
  canPublish: boolean;
  /** The publisher exists but is not connected: the reason and where to connect. */
  notConnected: ConnState | null;
  /** The brand posts this channel through the publisher and the post has a time. */
  autoAt: string | null;
  post: PostDetail;
};

/** The files that go with the post, in plain words and by name; pictures as thumbnails. */
function ConfirmFiles({ pack }: { pack: ChannelPack }) {
  const document = pack.files.find((item) => item.role === "document");
  const slides = pack.files.filter((item) => item.role === "slide").length;
  const video = pack.files.find((item) => item.role === "video");
  const images = pack.files.filter((item) => item.role === "image");
  const gif = pack.files.find((item) => item.role === "gif");
  let body;
  if (document) body = <p>{slides > 0 ? `PDF document, ${slides} ${slides === 1 ? "slide" : "slides"}` : "PDF document"}</p>;
  else if (video) body = <p>Video (MP4)</p>;
  else if (images.length > 0)
    body = (
      <div className="flex min-w-0 flex-wrap gap-2">
        {images.map((item) => (
          <img
            key={`${item.index}-${item.name}`}
            src={item.file.url}
            alt={`Image ${item.index}`}
            data-testid="publish-confirm-thumb"
            className="h-20 w-20 rounded border border-slate-200 bg-slate-100 object-contain"
          />
        ))}
      </div>
    );
  else if (gif) body = <p>Animated GIF</p>;
  else body = <p>No files: the caption only.</p>;
  const sent = document ? [document] : video ? [video] : images.length > 0 ? images : gif ? [gif] : [];
  return (
    <div data-testid="publish-confirm-files" className="grid min-w-0 gap-1 text-sm text-slate-800">
      {body}
      {sent.length > 0 ? (
        <p data-testid="publish-confirm-filenames" className="min-w-0 break-all text-xs text-slate-600">
          Files: {sent.map((item) => item.name).join(", ")}
        </p>
      ) : null}
    </div>
  );
}

function usePack(post: PostDetail, enabled: boolean) {
  return useQuery({
    queryKey: keys.postPack(post.id, post.revision, post.status),
    queryFn: () => api.get<PostPack>(`/posts/${post.id}/pack`),
    enabled,
  });
}

/** Per channel: where it goes, the exact caption and the files. Channels without Zernio are posted by hand. */
function WhatGoes({ post, channels, targets }: { post: PostDetail; channels: Channel[]; targets: Targets }) {
  const packQuery = usePack(post, true);
  if (packQuery.isPending) return <Loading label="Loading what will be posted…" />;
  if (packQuery.error || !packQuery.data) return <ErrorNote error={packQuery.error} onRetry={() => void packQuery.refetch()} testId="publish-confirm-error" />;
  return (
    <div className="grid min-w-0 gap-3">
      {channels.map((channel) => {
        const pack = packQuery.data.channels.find((item) => item.channel === channel);
        const account = targets[channel];
        return (
          <div key={channel} data-testid={`confirm-channel-${channel}`} className="grid min-w-0 gap-2">
            <p className="break-words text-sm font-medium text-slate-900">
              {channelName(channel)}:{" "}
              {account !== undefined ? (
                <span data-testid={`confirm-account-${channel}`}>posted to {account} through Zernio</span>
              ) : (
                <span className="font-normal text-slate-700">you post it yourself from the pack</span>
              )}
            </p>
            {account !== undefined ? (
              pack ? (
                <>
                  <p data-testid="publish-confirm-text" className="whitespace-pre-wrap break-words rounded-md bg-white p-3 text-sm text-slate-900">
                    {pack.caption}
                  </p>
                  <ConfirmFiles pack={pack} />
                </>
              ) : (
                <p className="text-sm text-slate-700">This post has no {channelName(channel)} caption in its pack, so it cannot be posted from here.</p>
              )
            ) : null}
          </div>
        );
      })}
    </div>
  );
}

/** Publish one channel now: through Zernio (``account`` set) or the LinkedIn page publisher. */
function PublishNow({ post, channel, account, onDone }: { post: PostDetail; channel: Channel; account: string | undefined; onDone: (state: PublishingState) => void }) {
  const refresh = useRefreshPublishing();
  const [open, setOpen] = useState(false);
  const viaService = account !== undefined;
  const go = useMutation({
    mutationFn: () => api.post<PublishingState>(`/posts/${encodeURIComponent(post.id)}/publications/${channel}/publish`),
    onSuccess: (state) => {
      setOpen(false);
      onDone(state);
    },
    onError: () => refresh(post.id), // a refusal can come with news, such as an earlier version that went out
  });

  if (!open) {
    return (
      <div>
        <Button size="sm" data-testid={`publish-now-${channel}`} onClick={() => setOpen(true)}>
          {viaService ? "Publish now" : "Publish to LinkedIn page"}
        </Button>
      </div>
    );
  }
  return (
    <div data-testid="publish-confirm" className="grid min-w-0 gap-3 rounded-md border border-indigo-200 bg-indigo-50/40 p-3">
      <p className="text-sm font-semibold text-slate-900">{viaService ? "This goes out now:" : "This goes to the LinkedIn page:"}</p>
      <WhatGoes post={post} channels={[channel]} targets={{ [channel]: viaService ? account : "the LinkedIn page" }} />
      {go.isPending ? (
        <p role="status" data-testid="publish-posting" className="text-sm text-slate-700">
          Posting to {channelName(channel)}…
        </p>
      ) : null}
      <InlineError error={go.error} testId={`publish-now-error-${channel}`} />
      <div className="flex flex-wrap gap-2">
        <Button data-testid="publish-confirm-go" loading={go.isPending} onClick={() => go.mutate()}>
          Publish now
        </Button>
        <Button variant="secondary" data-testid="publish-confirm-cancel" disabled={go.isPending} onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

/** A publication Zernio holds: when it goes out, cancel it or move it. */
function HandedOver({ postId, publication }: { postId: string; publication: Publication }) {
  const toast = useToast();
  const refresh = useRefreshPublishing();
  const [moving, setMoving] = useState(false);
  const [at, setAt] = useState(() => toLocalInput(publication.scheduled_at ? new Date(publication.scheduled_at) : new Date()));
  const path = `/posts/${encodeURIComponent(postId)}/schedule`;
  const cancel = useMutation({
    mutationFn: () => api.delete<PublishingState>(path),
    onSuccess: () => {
      toast.show("Schedule cancelled at Zernio", "success");
    },
    onSettled: () => refresh(postId),
  });
  const move = useMutation({
    mutationFn: (body: ScheduleRequest) => api.put<PublishingState>(path, body),
    onSuccess: (state) => {
      setMoving(false);
      const open = notSettled(state, [publication.channel]);
      toast.show(open ?? "Rescheduled with Zernio", open ? "error" : "success");
    },
    onSettled: () => refresh(postId),
  });
  const date = new Date(at);
  const valid = at !== "" && !Number.isNaN(date.getTime());
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (valid) move.mutate({ at: date.toISOString(), channels: [publication.channel] });
  };
  return (
    <div data-testid="publication-handed-over" className="grid min-w-0 gap-2 rounded-md border border-indigo-200 bg-indigo-50/40 p-2 text-sm text-slate-800">
      <p className="break-words">
        {publication.status === "publishing"
          ? "Zernio is posting it now."
          : `Scheduled with Zernio for ${localTime(publication.scheduled_at)} — goes out even if content0 is down.`}
      </p>
      {publication.status === "scheduled" ? (
        moving ? (
          <form onSubmit={submit} className="grid min-w-0 gap-2">
            <label className="grid min-w-0 gap-1">
              New time (your local time)
              <TextInput type="datetime-local" data-testid="handed-over-at" value={at} onChange={(event) => setAt(event.target.value)} className="sm:max-w-xs" />
            </label>
            <div className="flex flex-wrap gap-2">
              <Button type="submit" size="sm" data-testid="handed-over-save" disabled={!valid} loading={move.isPending}>
                Move to this time
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setMoving(false)}>
                Keep the time
              </Button>
            </div>
          </form>
        ) : (
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="secondary" data-testid="handed-over-reschedule" onClick={() => setMoving(true)}>
              Reschedule
            </Button>
            <Button size="sm" variant="secondary" data-testid="handed-over-cancel" loading={cancel.isPending} onClick={() => cancel.mutate()}>
              Cancel schedule
            </Button>
          </div>
        )
      ) : null}
      <InlineError error={cancel.error ?? move.error} testId="handed-over-error" />
      {cancel.error instanceof ApiError && cancel.error.code === "publisher_not_connected" ? <RemovedInZernio postId={postId} channel={publication.channel} /> : null}
    </div>
  );
}

type RowProps = {
  post: PostDetail;
  channel: Channel;
  publication: Publication | undefined;
  canEdit: boolean;
  direct?: Direct;
  /** The account this channel posts to through Zernio; undefined when it does not. */
  account?: string;
};

function ChannelRow({ post, channel, publication, canEdit, direct, account }: RowProps) {
  const postId = post.id;
  const toast = useToast();
  const refresh = useRefreshPublishing();
  const [url, setUrl] = useState("");
  const status: ShownPublication = publication?.status ?? "not_posted";
  const path = `/posts/${encodeURIComponent(postId)}/publications/${channel}/published`;
  const done = (message: string) => () => {
    toast.show(message, "success");
    refresh(postId);
  };

  const mark = useMutation({
    mutationFn: (body: MarkPublished) => api.post<PublishingState>(path, body),
    onSuccess: () => {
      setUrl("");
      done(`Marked as published on ${channelName(channel)}`)();
    },
  });
  const undo = useMutation({ mutationFn: () => api.delete<PublishingState>(path), onSuccess: done("Back to not posted") });
  const gone = useMutation({
    mutationFn: () => api.post<PublishingState>(`/posts/${encodeURIComponent(postId)}/publications/${channel}/deleted`),
    onSuccess: done("Marked as deleted. You can schedule it again."),
  });
  const retry = useMutation({
    mutationFn: () => api.post<PublishingState>(`/publications/${publication?.id ?? ""}/retry`),
    onSuccess: done("Trying again"),
  });
  const byHand = useMutation({
    mutationFn: () => api.post<PublishingState>(`/publications/${publication?.id ?? ""}/by-hand`),
    onSuccess: done("Ready for you to post by hand"),
  });
  const value = url.trim();
  const client = useQueryClient();
  const published = (state: PublishingState) => {
    client.setQueryData(keys.postPublishing(postId), state);
    const now = state.publications.find((item) => item.channel === channel);
    const open = notSettled(state, [channel]);
    if (now?.status === "published") toast.show(`Published on ${channelName(channel)}`, "success");
    else if (now?.status === "failed") toast.show("Posting did not go through", "error");
    else toast.show(open ?? `Handed to Zernio for ${channelName(channel)}`, open ? "error" : "success");
    refresh(postId);
  };
  const viaService = account !== undefined;
  const handedOver = Boolean(publication?.handed_over) && (status === "scheduled" || status === "publishing");
  const postReady = post.status === "approved" || post.status === "scheduled";
  const settled = status === "failed" || status === "publishing" || handedOver;
  const offerNow = canEdit && !settled && (viaService ? postReady : Boolean(direct?.canPublish));

  return (
    <li data-testid={`publish-row-${channel}`} data-status={status} data-service={viaService ? "zernio" : "none"} className="grid min-w-0 gap-2 rounded-md border border-slate-200 p-3">
      <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
        <span className="min-w-0 break-words text-sm font-semibold text-slate-900">
          {channelName(channel)}
          {viaService ? <span className="font-normal text-slate-600"> · through Zernio to {account}</span> : null}
        </span>
        <Badge tone={publicationTone(status)} data-testid={`publish-status-${channel}`} data-status={status}>
          {publicationLabel(status, publication?.scheduled_at)}
        </Badge>
      </div>

      {status === "published" ? (
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          {publication?.url ? (
            <a
              href={publication.url}
              target="_blank"
              rel="noopener noreferrer"
              data-testid={`publish-link-${channel}`}
              className="min-w-0 break-all text-sm font-medium text-indigo-700 hover:underline"
            >
              {publication.url}
            </a>
          ) : null}
          {publication?.published_at ? <span className="text-xs text-slate-500">{localTime(publication.published_at)}</span> : null}
          {canEdit && !publication?.service ? (
            <Button size="sm" variant="ghost" data-testid={`publish-undo-${channel}`} loading={undo.isPending} onClick={() => undo.mutate()}>
              Undo
            </Button>
          ) : null}
          {canEdit && publication?.service && !publication.missing_since ? (
            <Button size="sm" variant="ghost" data-testid={`publish-deleted-${channel}`} loading={gone.isPending} onClick={() => gone.mutate()}>
              I deleted it on {channelName(channel)}
            </Button>
          ) : null}
          <InlineError error={undo.error ?? gone.error} testId={`publish-error-${channel}`} />
          {publication?.missing_since ? (
            <div data-testid={`publish-missing-${channel}`} className="grid w-full min-w-0 gap-2 rounded-md border border-amber-300 bg-amber-50 p-2 text-sm text-amber-950">
              <p className="break-words">This post was not on the page when it was last read ({localTime(publication.missing_since)}). Was it deleted on {channelName(channel)}?</p>
              {canEdit ? (
                <div>
                  <Button size="sm" variant="secondary" data-testid={`publish-deleted-${channel}`} loading={gone.isPending} onClick={() => gone.mutate()}>
                    Yes, mark it as deleted
                  </Button>
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : (
        <>
          {handedOver && publication ? <HandedOver postId={postId} publication={publication} /> : null}
          {status !== "failed" && publication?.error ? (
            <p data-testid={`publish-waiting-${channel}`} className="break-words rounded-md border border-amber-300 bg-amber-50 p-2 text-sm text-amber-950">
              {publication.error.message}
            </p>
          ) : null}
          {status === "scheduled" && viaService && publication?.mode === "by_hand" ? (
            <p data-testid={`publish-own-${channel}`} className="break-words text-sm text-slate-700">
              You post this one yourself. To have Zernio post it to {account}, unschedule it and schedule it again.
            </p>
          ) : null}
          {direct?.autoAt && status === "scheduled" ? (
            <p data-testid="publish-auto-linkedin" className="text-sm text-slate-700">
              Posts to the LinkedIn page automatically at {localTime(direct.autoAt)}
            </p>
          ) : null}
          {direct?.notConnected ? (
            <p data-testid="publish-linkedin-not-connected" className="break-words text-sm text-slate-600">
              {direct.notConnected.reason || "The LinkedIn page is not connected."}{" "}
              {direct.notConnected.action_url ? (
                <a href={direct.notConnected.action_url} data-testid="publish-linkedin-connect" target="_blank" rel="noopener noreferrer" className="font-medium text-indigo-700 hover:underline">
                  Connect in Zer0
                </a>
              ) : null}
            </p>
          ) : null}
          {offerNow ? <PublishNow post={post} channel={channel} account={account} onDone={published} /> : null}
          {status === "failed" ? (
            <div className="grid min-w-0 gap-2 rounded-md border border-rose-200 bg-rose-50 p-2 text-sm text-rose-900">
              <p className="break-words" data-testid={`publish-failed-${channel}`}>
                {publication?.error?.message ?? "Posting did not go through."}
              </p>
              {canEdit ? (
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" variant="secondary" data-testid={`publish-retry-${channel}`} loading={retry.isPending} onClick={() => retry.mutate()}>
                    Try again
                  </Button>
                  <Button size="sm" variant="secondary" data-testid={`publish-by-hand-${channel}`} loading={byHand.isPending} onClick={() => byHand.mutate()}>
                    Post by hand instead
                  </Button>
                </div>
              ) : null}
              <InlineError error={retry.error ?? byHand.error} testId={`publish-failed-error-${channel}`} />
            </div>
          ) : null}
          {canEdit && (!handedOver || publication?.error?.code.endsWith("no_link")) ? (
            <form
              className="flex min-w-0 flex-col gap-2 sm:flex-row"
              onSubmit={(event) => {
                event.preventDefault();
                if (value) mark.mutate({ url: value });
              }}
            >
              <TextInput
                type="text"
                inputMode="url"
                autoComplete="off"
                aria-label={`Live link on ${channelName(channel)}`}
                placeholder={viaService ? "Posted it yourself? Paste the live link" : "Paste the live link"}
                data-testid={`publish-url-${channel}`}
                value={url}
                onChange={(event) => setUrl(event.target.value)}
                className="sm:flex-1"
              />
              <Button type="submit" variant={viaService ? "secondary" : "primary"} data-testid={`publish-mark-${channel}`} disabled={!value} loading={mark.isPending} className="shrink-0">
                Mark as published
              </Button>
            </form>
          ) : null}
          <InlineError error={mark.error} testId={`publish-error-${channel}`} />
        </>
      )}
    </li>
  );
}

function ScheduleControl({ post, state, canEdit, targets }: { post: PostDetail; state: PublishingState; canEdit: boolean; targets: Targets }) {
  const toast = useToast();
  const refresh = useRefreshPublishing();
  const [open, setOpen] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [at, setAt] = useState(() => defaultScheduleValue(state.suggested_at));
  const path = `/posts/${encodeURIComponent(state.post_id)}/schedule`;
  const save = useMutation({
    mutationFn: (body: ScheduleRequest) => api.put<PublishingState>(path, body),
    onSuccess: (next) => {
      setOpen(false);
      setConfirming(false);
      const open = notSettled(next);
      toast.show(open ?? (next.publications.some((item) => item.handed_over) ? "Scheduled with Zernio" : "Scheduled"), open ? "error" : "success");
    },
    onSettled: () => refresh(state.post_id),
  });
  const unschedule = useMutation({
    mutationFn: () => api.delete<PublishingState>(path),
    onSuccess: () => toast.show("Unscheduled", "success"),
    onSettled: () => refresh(state.post_id),
  });

  const pending = state.publications.filter((item) => item.status !== "published" && item.status !== "cancelled");
  if (state.post_status === "published" || (state.publications.length > 0 && pending.length === 0)) return null;
  if (pending.some((item) => item.handed_over)) return null; // each row says when and offers cancel / reschedule
  const scheduledAt = pending.find((item) => item.status === "scheduled" && item.scheduled_at)?.scheduled_at ?? null;

  if (scheduledAt) {
    return (
      <div className="flex min-w-0 flex-wrap items-center gap-2 text-sm text-slate-700">
        <span data-testid="publish-scheduled-at">Scheduled for {localTime(scheduledAt)}</span>
        {canEdit ? (
          <Button size="sm" variant="secondary" data-testid="publish-unschedule" loading={unschedule.isPending} onClick={() => unschedule.mutate()}>
            Unschedule
          </Button>
        ) : null}
        <InlineError error={unschedule.error} testId="publish-schedule-error" />
      </div>
    );
  }
  if (!canEdit) return null;
  if (!open) {
    return (
      <div>
        <Button size="sm" variant="secondary" data-testid="publish-schedule" onClick={() => setOpen(true)}>
          Schedule
        </Button>
      </div>
    );
  }
  const date = new Date(at);
  const valid = at !== "" && !Number.isNaN(date.getTime());
  const channels: Channel[] = [...post.channels];
  const viaService = channels.some((channel) => targets[channel] !== undefined);

  if (confirming && valid) {
    return (
      <div data-testid="schedule-confirm" className="grid min-w-0 gap-3 rounded-md border border-indigo-200 bg-indigo-50/40 p-3">
        <p className="break-words text-sm font-semibold text-slate-900" data-testid="schedule-confirm-when">
          This goes out on {date.toLocaleString(undefined, { dateStyle: "full", timeStyle: "short" })}:
        </p>
        <WhatGoes post={post} channels={channels} targets={targets} />
        <p className="text-xs text-slate-600">Zernio holds it from now on, so it goes out even if content0 is down. You can cancel or move it until 2 minutes before.</p>
        <InlineError error={save.error} testId="publish-schedule-error" />
        <div className="flex flex-wrap gap-2">
          <Button data-testid="schedule-confirm-go" loading={save.isPending} onClick={() => save.mutate({ at: date.toISOString() })}>
            Schedule
          </Button>
          <Button variant="secondary" data-testid="schedule-confirm-cancel" disabled={save.isPending} onClick={() => setConfirming(false)}>
            Back
          </Button>
        </div>
      </div>
    );
  }
  return (
    <form
      className="grid min-w-0 gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (!valid) return;
        if (viaService) setConfirming(true);
        else save.mutate({ at: date.toISOString() });
      }}
    >
      <label className="grid min-w-0 gap-1 text-sm text-slate-800">
        When to post (your local time)
        <TextInput type="datetime-local" data-testid="publish-schedule-at" value={at} onChange={(event) => setAt(event.target.value)} className="sm:max-w-xs" />
      </label>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="sm" variant="secondary" data-testid="publish-schedule-save" disabled={!valid} loading={save.isPending}>
          {viaService ? "Next: check what goes" : "Save time"}
        </Button>
        <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
          Cancel
        </Button>
      </div>
      <InlineError error={save.error} testId="publish-schedule-error" />
    </form>
  );
}

/** The brand's channel accounts (any member may read them): posting modes and the picked Zernio accounts. */
function useChannelAccounts(brandId: string, enabled: boolean) {
  return useQuery({
    queryKey: keys.channelAccounts(brandId),
    queryFn: () => api.get<ChannelAccount[]>(`/brands/${encodeURIComponent(brandId)}/channel-accounts`),
    enabled: enabled && brandId !== "",
  });
}

/** Admin only: post to the LinkedIn page automatically at the scheduled time (the brand's LinkedIn posting mode). */
function AutoToggle({ postId, brandId, account }: { postId: string; brandId: string; account: ChannelAccount | undefined }) {
  const client = useQueryClient();
  const toast = useToast();
  const refresh = useRefreshPublishing();
  const save = useMutation({
    mutationFn: (body: ChannelAccountUpdate) => api.put<ChannelAccount[]>(`/brands/${encodeURIComponent(brandId)}/channel-accounts/linkedin`, body),
    onSuccess: (accounts, body) => {
      client.setQueryData(keys.channelAccounts(brandId), accounts);
      toast.show(body.mode === "publisher" ? "LinkedIn posts go out automatically at their time" : "LinkedIn posts are posted by hand", "success");
      refresh(postId);
    },
  });
  const on = account?.mode === "publisher";
  return (
    <div className="grid min-w-0 gap-1">
      <label className="inline-flex min-w-0 items-start gap-2 text-sm text-slate-800">
        <input
          type="checkbox"
          data-testid="publish-auto-toggle"
          className="mt-0.5 shrink-0"
          checked={on}
          disabled={!account || save.isPending}
          onChange={(event) => save.mutate({ mode: event.target.checked ? "publisher" : "by_hand" })}
        />
        <span className="min-w-0">Post to LinkedIn automatically at the scheduled time</span>
      </label>
      <InlineError error={save.error} testId="publish-auto-error" />
    </div>
  );
}

export function PublishPanel({ post }: { post: PostDetail }) {
  const { can } = useSession();
  const canEdit = can("editor");
  const isAdmin = can("admin");
  const query = usePublishing(post.id, true);
  const state = query.data;
  const posting = usePostingState(post.brand_id);
  const zernio = posting.data?.state === "connected" && (state?.publisher_channels.length ?? 0) > 0;
  const linkedinPublisher = !zernio && Boolean(state?.publisher_channels?.includes("linkedin"));
  const accounts = useChannelAccounts(post.brand_id, linkedinPublisher || zernio);

  if (query.isPending) return <Loading label="Loading where this post stands…" />;
  if (query.error || !state) return <ErrorNote error={query.error} onRetry={() => void query.refetch()} testId="publish-error" />;

  const connected = state.publisher.state === "connected";
  const linkedinLive = linkedinPublisher && connected;
  const channels: Channel[] = [...post.channels];
  for (const item of state.publications) if (!channels.includes(item.channel)) channels.push(item.channel);
  const byChannel = new Map(state.publications.map((item) => [item.channel, item]));
  const linkedinAccount = accounts.data?.find((item) => item.channel === "linkedin");
  const linkedinPub = byChannel.get("linkedin");
  const postReady = state.post_status === "approved" || state.post_status === "scheduled";
  const direct: Direct | undefined = linkedinPublisher
    ? {
        canPublish: linkedinLive && postReady,
        notConnected: connected ? null : state.publisher,
        autoAt: linkedinLive && linkedinAccount?.mode === "publisher" && linkedinPub?.status === "scheduled" ? linkedinPub.scheduled_at : null,
        post,
      }
    : undefined;
  const targets: Targets = {};
  if (zernio) {
    for (const channel of state.publisher_channels) {
      const name = accounts.data?.find((item) => item.channel === channel)?.account_name;
      targets[channel] = name || "the connected account";
    }
  }
  const serviceNames = channels.filter((channel) => targets[channel] !== undefined).map(channelName);
  const showToggle =
    linkedinLive && isAdmin && channels.includes("linkedin") && state.post_status !== "published" && linkedinPub?.status !== "published";

  return (
    <div data-testid="publish-panel" className="grid min-w-0 gap-3">
      <p data-testid="publish-publisher-state" data-state={state.publisher.state} data-service={zernio ? "zernio" : "none"} className="break-words rounded-md bg-slate-50 p-3 text-sm text-slate-700">
        {zernio
          ? `Publish now or schedule ${serviceNames.join(", ")} through Zernio.${serviceNames.length < channels.length ? " Post the other channels yourself from the pack and paste the live link." : ""}`
          : linkedinLive
            ? "Publish to the LinkedIn page from here, or post it yourself and paste the live link."
            : connected
              ? "The publisher posts it for you at the scheduled time. You can still post it yourself and paste the live link here."
              : BY_HAND}
      </p>
      <ul className="grid min-w-0 gap-2">
        {channels.map((channel) => (
          <ChannelRow
            key={channel}
            post={post}
            channel={channel}
            publication={byChannel.get(channel)}
            canEdit={canEdit}
            direct={channel === "linkedin" ? direct : undefined}
            account={targets[channel]}
          />
        ))}
      </ul>
      {state.warnings.length > 0 ? (
        <ul className="grid gap-1">
          {state.warnings.map((warning, index) => (
            <li key={index} data-testid="publish-warning" className="break-words rounded-md border border-amber-200 bg-amber-50 px-2 py-1 text-sm text-amber-900">
              {warning}
            </li>
          ))}
        </ul>
      ) : null}
      <ScheduleControl key={state.suggested_at ?? ""} post={post} state={state} canEdit={canEdit} targets={targets} />
      {showToggle ? <AutoToggle postId={post.id} brandId={post.brand_id} account={linkedinAccount} /> : null}
    </div>
  );
}
