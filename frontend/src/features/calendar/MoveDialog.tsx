// Moving a scheduled post to another day (A235): dropped on a day in the grid, it asks first and keeps the hour
// unless changed. A post Zernio holds is moved there too.
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";

import { api } from "../../api/client";
import type { PublishingState, ScheduleRequest, UpcomingItem } from "../../api/types";
import { Button, Dialog, ErrorNote, Field, TextInput, useToast } from "../../ui";
import { channelName } from "../posts/shared";
import { notSettled, toLocalInput, useRefreshPublishing } from "../publish/api";
import { zonedParts } from "./CalendarGrid";
import { instantLabel } from "./model";

/** The instant that reads ``day`` and ``time`` in the calendar's time zone. */
export function instantIn(day: string, time: string, timeZone: string): Date {
  const wanted = Date.parse(`${day}T${time}:00Z`);
  let at = wanted;
  // twice: the first step finds the zone's offset near that moment, the second settles a change of clocks
  for (let step = 0; step < 2; step += 1) {
    const shown = zonedParts(new Date(at).toISOString(), timeZone);
    at += wanted - Date.parse(`${shown.date}T${shown.time}:00Z`);
  }
  return new Date(at);
}

export function MoveDialog({ item, day, timeZone, onClose }: { item: UpcomingItem; day: string; timeZone: string; onClose: () => void }) {
  const toast = useToast();
  const refresh = useRefreshPublishing();
  const [at, setAt] = useState(() => toLocalInput(instantIn(day, zonedParts(item.scheduled_at, timeZone).time, timeZone)));
  const date = new Date(at);
  const valid = at !== "" && !Number.isNaN(date.getTime());
  const past = valid && date.getTime() <= Date.now();
  const move = useMutation({
    mutationFn: () => api.put<PublishingState>(`/posts/${encodeURIComponent(item.post_id)}/schedule`, { at: date.toISOString(), channels: [item.channel] } satisfies ScheduleRequest),
    onSuccess: (state) => {
      const open = notSettled(state, [item.channel]);
      toast.show(open ?? "Moved", open ? "error" : "success");
      onClose();
    },
    onSettled: () => refresh(item.post_id), // after a refusal too: the time shown is the one Zernio has
  });
  return (
    <Dialog
      open
      title="Move this post?"
      onClose={onClose}
      testId="move-dialog"
      footer={
        <>
          <Button variant="secondary" data-testid="move-cancel" disabled={move.isPending} onClick={onClose}>
            Leave it
          </Button>
          <Button data-testid="move-go" loading={move.isPending} disabled={!valid || past} onClick={() => move.mutate()}>
            Move it
          </Button>
        </>
      }
    >
      <div className="grid min-w-0 gap-3">
        <p className="break-words">
          <span className="font-semibold text-slate-900">{item.title}</span> on {channelName(item.channel)} goes out {instantLabel(item.scheduled_at, timeZone)} now.
        </p>
        <Field label="New time (your local time)" error={past ? "This time has passed. Choose a later one." : undefined}>
          {(id) => <TextInput id={id} type="datetime-local" data-testid="move-at" value={at} onChange={(event) => setAt(event.target.value)} className="sm:max-w-xs" />}
        </Field>
        {move.error ? <ErrorNote error={move.error} testId="move-error" /> : null}
      </div>
    </Dialog>
  );
}
