// A finished post that nobody approved yet (A235): pick the day and approve it onto the schedule in one step, after
// seeing what goes where. Editors see the planned day and who decides.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../../api/client";
import type { ApproveAndSchedule, Lineup, PostDetail, PublishingState } from "../../api/types";
import { useSession } from "../../app/session";
import { Button, Dialog, ErrorNote, TextInput, useToast } from "../../ui";
import { useTargets } from "../figma/api";
import { channelName } from "../posts/shared";
import { defaultScheduleValue, localTime, notSettled, toLocalInput, useRefreshPublishing } from "./api";

const WAITING = ["draft", "in_review", "changes_requested"];

function Form({ post, suggested }: { post: PostDetail; suggested: string | null }) {
  const toast = useToast();
  const client = useQueryClient();
  const refresh = useRefreshPublishing();
  const targets = useTargets(post.brand_id);
  const [at, setAt] = useState(() => (post.publish_at ? toLocalInput(new Date(post.publish_at)) : defaultScheduleValue(suggested)));
  const [asking, setAsking] = useState(false);
  const date = new Date(at);
  const valid = at !== "" && !Number.isNaN(date.getTime());
  const past = valid && date.getTime() <= Date.now();
  const missing = post.channels.filter((channel) => !post.captions.find((caption) => caption.channel === channel)?.text.trim());
  const go = useMutation({
    mutationFn: () => api.post<PublishingState>(`/posts/${encodeURIComponent(post.id)}/approve-and-schedule`, { at: date.toISOString() } satisfies ApproveAndSchedule),
    onSuccess: (state) => {
      setAsking(false);
      const failed = state.publications.some((item) => item.status === "failed");
      const open = notSettled(state);
      toast.show(failed ? "Approved, but Zernio did not take it. See below." : open ? `Approved. ${open}` : "Approved and scheduled", failed || open ? "error" : "success");
    },
    onSettled: () => {
      refresh(post.id);
      void client.invalidateQueries({ queryKey: ["figma"] });
    },
  });
  return (
    <section data-testid="schedule-draft" className="grid min-w-0 gap-2 rounded-lg border border-indigo-200 bg-indigo-50/40 p-4">
      <h2 className="text-base font-semibold text-slate-900">Schedule it</h2>
      <form
        className="flex min-w-0 flex-wrap items-end gap-3"
        onSubmit={(event) => {
          event.preventDefault();
          if (valid && !past && missing.length === 0) {
            go.reset();
            setAsking(true);
          }
        }}
      >
        <label className="grid min-w-0 gap-1 text-sm text-slate-800">
          Goes out (your local time)
          <TextInput type="datetime-local" data-testid="schedule-draft-at" value={at} onChange={(event) => setAt(event.target.value)} />
        </label>
        <Button type="submit" data-testid="schedule-draft-next" disabled={!valid || past || missing.length > 0}>
          Approve and schedule
        </Button>
      </form>
      {past ? <p className="text-sm text-amber-800">This time has passed. Choose a later one.</p> : null}
      {missing.length > 0 ? (
        <p className="text-sm text-amber-800" data-testid="schedule-draft-missing">
          Write the caption for {missing.map(channelName).join(" and ")} first, under Captions below.
        </p>
      ) : null}
      {asking ? (
        <Dialog
          open
          title="Schedule this post?"
          onClose={() => setAsking(false)}
          testId="schedule-draft-confirm"
          footer={
            <>
              <Button variant="secondary" disabled={go.isPending} data-testid="schedule-draft-cancel" onClick={() => setAsking(false)}>
                Back
              </Button>
              <Button loading={go.isPending} data-testid="schedule-draft-go" onClick={() => go.mutate()}>
                Approve and schedule
              </Button>
            </>
          }
        >
          <div className="grid min-w-0 gap-3">
            <p className="font-semibold text-slate-900">{date.toLocaleString(undefined, { dateStyle: "full", timeStyle: "short" })}</p>
            {post.thumbnail ? <img src={post.thumbnail.url} alt="" className="max-h-48 w-auto max-w-full justify-self-start rounded border border-slate-200 bg-slate-100 object-contain" /> : null}
            {post.channels.map((channel) => (
              <div key={channel} className="grid min-w-0 gap-1">
                <p className="break-words font-medium text-slate-900">
                  {channelName(channel)}: <span className="font-normal">{targets[channel] ? `posted to ${targets[channel]} through Zernio` : "you post it yourself from the pack"}</span>
                </p>
                <p className="max-h-48 overflow-y-auto whitespace-pre-wrap break-words rounded-md bg-slate-50 p-2">{post.captions.find((caption) => caption.channel === channel)?.text}</p>
              </div>
            ))}
            {go.error ? <ErrorNote error={go.error} testId="schedule-draft-error" /> : null}
          </div>
        </Dialog>
      ) : null}
    </section>
  );
}

export function ScheduleDraft({ post }: { post: PostDetail }) {
  const { can } = useSession();
  const admin = can("admin");
  const applies = WAITING.includes(post.status) && post.assets.length > 0 && !post.working;
  const [openedAt] = useState(() => Date.now());
  const lineup = useQuery({
    queryKey: ["figma-free-days", post.brand_id, openedAt],
    queryFn: () => api.get<Lineup>("/calendar/lineup", { brand_id: post.brand_id, free: 1 }),
    enabled: applies && admin && !post.publish_at,
    staleTime: Infinity,
  });
  if (!applies) return null;
  if (!admin) {
    return post.publish_at ? (
      <p data-testid="schedule-draft-planned" className="rounded-md border border-slate-200 bg-white p-3 text-sm text-slate-700">
        Planned for {localTime(post.publish_at)}. It goes out once an admin approves it.
      </p>
    ) : null;
  }
  if (!post.publish_at && lineup.isPending) return null;
  return <Form key={post.publish_at ?? ""} post={post} suggested={lineup.data?.free_times[0] ?? null} />;
}
