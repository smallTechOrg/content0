import { QueryClient } from "@tanstack/react-query";

import { ApiError } from "../api/client";

/** One client for the app. 4xx answers are final (no retry); network and 5xx errors retry once. */
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 5_000,
      refetchOnWindowFocus: false,
      retry: (failures, error) => {
        if (error instanceof ApiError && error.status >= 400 && error.status < 500) return false;
        return failures < 1;
      },
    },
    mutations: { retry: false },
  },
});

/** Query keys shared across features, so one feature can invalidate what another shows. */
export const keys = {
  session: ["session"] as const,
  brands: ["brands"] as const,
  brand: (id: string) => ["brands", id] as const,
  brandSources: (id: string) => ["brands", id, "sources"] as const,
  brandVersions: (id: string) => ["brands", id, "versions"] as const,
  brandFonts: (id: string) => ["brands", id, "fonts"] as const,
  proposal: (brandId: string, proposalId: string) => ["brands", brandId, "proposals", proposalId] as const,
  bundledFonts: ["fonts", "bundled"] as const,
  posts: (filters?: Record<string, unknown>) => (filters ? (["posts", filters] as const) : (["posts"] as const)),
  post: (id: string) => ["post", id] as const,
  postRevisions: (id: string) => ["post", id, "revisions"] as const,
  postPack: (id: string, revision: number, status: string) => ["post", id, "pack", revision, status] as const,
  // Phase 4: publishing and numbers. Under ["post", id] so invalidating the post refreshes them too.
  postPublishing: (id: string) => ["post", id, "publishing"] as const,
  postMetrics: (id: string) => ["post", id, "metrics"] as const,
  dueToday: ["publishing", "due"] as const,
  channelAccounts: (brandId: string) => ["brands", brandId, "channel-accounts"] as const,
  performance: (brandId: string, days: number) => ["performance", brandId, days] as const,
  performanceAll: ["performance"] as const,
};
