// The posting service (A222-A229): Zernio's key, a brand's accounts and channels, and what is scheduled. Used by
// Connections, the post page and the Calendar.
import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import type { BrandPosting, Channel, PostingServiceState, ServiceChannelState, UpcomingItem } from "../../api/types";

const enc = encodeURIComponent;

export const postingKeys = {
  all: ["posting"] as const,
  state: (brandId: string) => ["posting", "state", brandId] as const,
  brand: (brandId: string) => ["posting", "brand", brandId] as const,
  // under "calendar" so a publishing change (which invalidates ["calendar"]) refreshes it too
  upcoming: (from: string, to: string) => ["calendar", "upcoming", from, to] as const,
};

export const SERVICE_CHANNELS: Channel[] = ["linkedin", "x", "instagram"];

export const SERVICE_CHANNEL_NAMES: Record<Channel, string> = {
  linkedin: "LinkedIn company page",
  x: "X",
  instagram: "Instagram",
};

export const CONNECT_LABELS: Record<Channel, string> = {
  linkedin: "Connect LinkedIn page",
  x: "Connect X",
  instagram: "Connect Instagram",
};

export const CHANNEL_STATE_LABELS: Record<ServiceChannelState, string> = {
  not_connected: "Not connected",
  connected: "Connected",
  needs_reconnect: "Needs reconnecting",
  error: "Error",
};

export function usePostingState(brandId: string) {
  return useQuery({
    queryKey: postingKeys.state(brandId),
    queryFn: () => api.get<PostingServiceState>("/posting-service", { brand_id: brandId }),
  });
}

/** Admin only: the accounts the key sees and the brand's three channels. */
export function useBrandPosting(brandId: string, enabled: boolean) {
  return useQuery({
    queryKey: postingKeys.brand(brandId),
    queryFn: () => api.get<BrandPosting>(`/brands/${enc(brandId)}/posting`),
    enabled: enabled && brandId !== "",
  });
}

export function useUpcoming(from: string, to: string, enabled = true) {
  return useQuery({
    queryKey: postingKeys.upcoming(from, to),
    queryFn: () => api.get<UpcomingItem[]>("/publishing/upcoming", { from, to }),
    enabled: enabled && Boolean(from && to),
  });
}
