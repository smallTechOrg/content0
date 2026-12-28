// Query hooks of the calendar screen (slice P2-F): settings, themes, cadence, slots, ideas, weekly batches.
// Every key starts with "calendar" so one invalidation refreshes what a change can touch.
import { useQuery } from "@tanstack/react-query";

import { api } from "../../api/client";
import type {
  BrandDetail,
  CadenceRule,
  CalendarEntries,
  CalendarSettings,
  Idea,
  IdeaStatus,
  Page,
  Theme,
  WeeklyBatch,
  WeeklyBatchSummary,
} from "../../api/types";
import { keys } from "../../app/query";

export const calendarKeys = {
  all: ["calendar"] as const,
  settings: ["calendar", "settings"] as const,
  themes: (brandId: string) => ["calendar", "themes", brandId] as const,
  cadence: (brandId: string) => ["calendar", "cadence", brandId] as const,
  slots: (brandId: string, from?: string, to?: string) =>
    from && to ? (["calendar", "slots", brandId, from, to] as const) : (["calendar", "slots", brandId] as const),
  ideas: (brandId: string, filters?: Record<string, unknown>) =>
    filters ? (["calendar", "ideas", brandId, filters] as const) : (["calendar", "ideas", brandId] as const),
  batches: (brandId: string) => ["calendar", "batches", brandId] as const,
  batch: (batchId: string) => ["calendar", "batch", batchId] as const,
};

const BUSY_POLL_MS = 3000;

export function useCalendarSettings() {
  return useQuery({ queryKey: calendarKeys.settings, queryFn: () => api.get<CalendarSettings>("/calendar/settings") });
}

export function useThemes(brandId: string) {
  return useQuery({
    queryKey: calendarKeys.themes(brandId),
    queryFn: () => api.get<Page<Theme>>("/calendar/themes", { brand_id: brandId }),
    enabled: Boolean(brandId),
  });
}

export function useCadence(brandId: string) {
  return useQuery({
    queryKey: calendarKeys.cadence(brandId),
    queryFn: () => api.get<Page<CadenceRule>>("/calendar/cadence", { brand_id: brandId }),
    enabled: Boolean(brandId),
  });
}

/** Slots of a date range, with the posts already on the brand's pages and those scheduled in Zernio outside
 * content0 (A230). Polls while a post of the range is being made, so a slot shows its post's status. */
export function useSlots(brandId: string, from: string, to: string, busy: boolean) {
  return useQuery({
    queryKey: calendarKeys.slots(brandId, from, to),
    queryFn: () => api.get<CalendarEntries>("/calendar/entries", { brand_id: brandId, from, to }),
    enabled: Boolean(brandId && from && to),
    refetchInterval: busy ? BUSY_POLL_MS : false,
  });
}

export type IdeaFilter = "" | IdeaStatus;

export function useIdeas(brandId: string, status: IdeaFilter, q: string) {
  const filters = { status, q };
  return useQuery({
    queryKey: calendarKeys.ideas(brandId, filters),
    queryFn: () => api.get<Page<Idea>>("/ideas", { brand_id: brandId, status, q, limit: 50 }),
    enabled: Boolean(brandId),
  });
}

export function useBatches(brandId: string) {
  return useQuery({
    queryKey: calendarKeys.batches(brandId),
    queryFn: () => api.get<Page<WeeklyBatchSummary>>("/weekly-batches", { brand_id: brandId, limit: 20 }),
    enabled: Boolean(brandId),
  });
}

export function useBatch(batchId: string | null) {
  return useQuery({
    queryKey: calendarKeys.batch(batchId ?? ""),
    queryFn: () => api.get<WeeklyBatch>(`/weekly-batches/${encodeURIComponent(batchId as string)}`),
    enabled: Boolean(batchId),
    refetchInterval: (query) => {
      const batch = query.state.data;
      if (!batch) return false;
      const working = batch.status === "proposing" || batch.status === "producing" || batch.items.some((item) => item.state === "producing");
      return working ? BUSY_POLL_MS : false;
    },
  });
}

/** The brand's pillars (for pillar pickers); the same query the create screen uses. */
export function useBrandPillars(brandId: string): string[] {
  const query = useQuery({
    queryKey: keys.brand(brandId),
    queryFn: () => api.get<BrandDetail>(`/brands/${encodeURIComponent(brandId)}`),
    enabled: Boolean(brandId),
  });
  return (query.data?.profile?.pillars ?? []).map((pillar) => pillar.name).filter(Boolean);
}
