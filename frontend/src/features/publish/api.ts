// Publishing (phase 4): the post's publishing state, due-today and shared words. Every change refreshes what it
// can touch: the post, its pack and publishing state, due-today, the post lists and the calendar.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

import { api } from "../../api/client";
import type { Channel, DueToday, PostStatus, PublicationStatus, PublishingState } from "../../api/types";
import { keys } from "../../app/query";
import type { BadgeTone } from "../../ui";

/** Statuses whose post has a pack and can be posted. */
export const PACK_STATUSES: PostStatus[] = ["approved", "scheduled", "published"];

export function hasPack(status: PostStatus): boolean {
  return PACK_STATUSES.includes(status);
}

export function usePublishing(postId: string, enabled: boolean) {
  return useQuery({
    queryKey: keys.postPublishing(postId),
    queryFn: () => api.get<PublishingState>(`/posts/${encodeURIComponent(postId)}/publishing`),
    enabled,
  });
}

export function useDueToday() {
  return useQuery({ queryKey: keys.dueToday, queryFn: () => api.get<DueToday>("/publishing/due"), staleTime: 30_000 });
}

/** Refresh everything a publishing change can touch. */
export function useRefreshPublishing() {
  const client = useQueryClient();
  return useCallback(
    (postId: string) => {
      void client.invalidateQueries({ queryKey: keys.post(postId) }); // detail, pack, publishing, numbers
      void client.invalidateQueries({ queryKey: keys.dueToday });
      void client.invalidateQueries({ queryKey: keys.posts() });
      void client.invalidateQueries({ queryKey: keys.performanceAll });
      void client.invalidateQueries({ queryKey: ["calendar"] });
    },
    [client],
  );
}

export type ShownPublication = PublicationStatus | "not_posted";

const TONES: Record<ShownPublication, BadgeTone> = {
  not_posted: "neutral",
  scheduled: "info",
  ready_to_post: "warning",
  publishing: "info",
  published: "success",
  failed: "danger",
  cancelled: "neutral",
};

export function publicationTone(status: ShownPublication): BadgeTone {
  return TONES[status] ?? "neutral";
}

/** A local date and time, short: "22 Dec 2026, 09:00". */
export function localTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function publicationLabel(status: ShownPublication, scheduledAt?: string | null): string {
  switch (status) {
    case "not_posted":
      return "Not posted yet";
    case "scheduled":
      return scheduledAt ? `Scheduled for ${localTime(scheduledAt)}` : "Scheduled";
    case "ready_to_post":
      return "Ready to post";
    case "publishing":
      return "Posting…";
    case "published":
      return "Published";
    case "failed":
      return "Failed";
    case "cancelled":
      return "Cancelled";
    default:
      return status;
  }
}

/** What a person must know after scheduling, moving or publishing, in words; null when it is as they asked and
 * Zernio confirmed it (A237). ``channels``: the ones they changed; default all. */
export function notSettled(state: PublishingState, channels?: Channel[]): string | null {
  const rows = state.publications.filter((item) => !channels || channels.includes(item.channel));
  const wrong = rows.find((item) => item.error && item.status !== "published");
  if (wrong?.error) return wrong.error.message;
  const open = rows.some((item) => item.status === "scheduled" && item.mode === "publisher" && !item.handed_over);
  return open ? "Zernio has not confirmed it yet. The post's page shows when it has." : null;
}

/** "YYYY-MM-DDTHH:mm" in local time, for a datetime-local input. */
export function toLocalInput(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/** The suggested time, else tomorrow at 09:00 local. */
export function defaultScheduleValue(suggested: string | null | undefined): string {
  if (suggested) {
    const date = new Date(suggested);
    if (!Number.isNaN(date.getTime()) && date.getTime() > Date.now()) return toLocalInput(date);
  }
  const tomorrow = new Date();
  tomorrow.setDate(tomorrow.getDate() + 1);
  tomorrow.setHours(9, 0, 0, 0);
  return toLocalInput(tomorrow);
}
