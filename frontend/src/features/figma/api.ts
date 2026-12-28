// Premade posts from Figma (A232-A235): the connection, the brand's files as last read, and small helpers. Reading
// this screen never calls Figma; only "Read the file", "Refresh", another page and adding posts do.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

import { api } from "../../api/client";
import type { ChannelAccount, FigmaConnection, FigmaFrame, FigmaPosts, Lineup } from "../../api/types";
import { keys } from "../../app/query";

export const figmaKeys = {
  all: ["figma"] as const,
  connection: ["figma", "connection"] as const,
  posts: (brandId: string) => ["figma", "posts", brandId] as const,
};

/** How many free days are asked for: enough for one import (30 posts) and a few taken by the day asked for. */
export const FREE_DAYS = 40;

export function useFigmaConnection() {
  return useQuery({ queryKey: figmaKeys.connection, queryFn: () => api.get<FigmaConnection>("/figma/connection") });
}

export function useFigmaPosts(brandId: string) {
  return useQuery({
    queryKey: figmaKeys.posts(brandId),
    queryFn: () => api.get<FigmaPosts>("/figma/posts", { brand_id: brandId }),
    enabled: brandId !== "",
  });
}

// under "calendar" so every change to the calendar or a post's schedule refreshes it
export const lineupKey = (brandId: string, free: number) => ["calendar", "lineup", brandId, free] as const;

export function useLineup(brandId: string, free = 1) {
  return useQuery({
    queryKey: lineupKey(brandId, free),
    queryFn: () => api.get<Lineup>("/calendar/lineup", { brand_id: brandId, free }),
    enabled: brandId !== "",
  });
}

/** The account each channel posts to through Zernio, by channel; a channel without one is posted by hand. */
export function useTargets(brandId: string): Partial<Record<string, string>> {
  const accounts = useQuery({
    queryKey: keys.channelAccounts(brandId),
    queryFn: () => api.get<ChannelAccount[]>(`/brands/${encodeURIComponent(brandId)}/channel-accounts`),
    enabled: brandId !== "",
  });
  const targets: Partial<Record<string, string>> = {};
  for (const account of accounts.data ?? []) if (account.account_id) targets[account.channel] = account.account_name || "the connected account";
  return targets;
}

/** Refresh what adding or scheduling posts can touch. */
export function useRefreshAfterAdding() {
  const client = useQueryClient();
  return useCallback(() => {
    void client.invalidateQueries({ queryKey: figmaKeys.all });
    void client.invalidateQueries({ queryKey: keys.posts() });
    void client.invalidateQueries({ queryKey: ["calendar"] });
    void client.invalidateQueries({ queryKey: keys.dueToday });
  }, [client]);
}

/** "Reading order" as the file has it; the frames a social post could be, unless everything is asked for. */
export function shownFrames(frames: FigmaFrame[], all: boolean): FigmaFrame[] {
  return all ? frames : frames.filter((frame) => frame.post_like || frame.post);
}
