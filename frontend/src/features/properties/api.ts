// Data of the properties screen (spec/api.md › Phase 2 › Properties): one query hook per list, the mutations
// the screen fires, and the query keys. Keys stay inside this feature so `app/query.ts` is untouched.
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import { api } from "../../api/client";
import type {
  CandidatePick,
  CandidatePicked,
  CoverageMatrix,
  GapIdeasRequest,
  HistoryImport,
  Idea,
  ImportResult,
  JobStarted,
  LinkedInExportResult,
  Page,
  Property,
  PropertyCreate,
  PropertyItem,
  RepurposeCandidate,
  RepurposeRequest,
  ServiceReadResult,
} from "../../api/types";

const enc = encodeURIComponent;
export const ITEMS_PAGE = 20;

export const propertyKeys = {
  all: ["properties"] as const,
  list: (brandId: string) => ["properties", "list", brandId] as const,
  itemsAll: (propertyId: string) => ["properties", "items", propertyId] as const,
  items: (propertyId: string, q: string) => ["properties", "items", propertyId, q] as const,
  candidates: (itemId: string) => ["properties", "candidates", itemId] as const,
  coverage: (brandId: string) => ["properties", "coverage", brandId] as const,
  idea: (ideaId: string) => ["ideas", "one", ideaId] as const,
};

export const propertyApi = {
  list: (brandId: string) => api.get<Page<Property>>("/properties", { brand_id: brandId }),
  create: (body: PropertyCreate) => api.post<Property>("/properties", body),
  remove: (propertyId: string) => api.delete<{ deleted: boolean }>(`/properties/${enc(propertyId)}`),
  read: (propertyId: string) => api.post<JobStarted>(`/properties/${enc(propertyId)}/read`),
  /** A227: the page's posts and numbers from the posting service (Zernio). */
  readService: (propertyId: string) => api.post<ServiceReadResult>(`/properties/${enc(propertyId)}/read-service`),
  readLinkedin: (propertyId: string) => api.post<ImportResult>(`/properties/${enc(propertyId)}/read-linkedin`),
  history: (propertyId: string, body: HistoryImport) => api.post<ImportResult>(`/properties/${enc(propertyId)}/history`, body),
  items: (propertyId: string, q: string, offset: number) =>
    api.get<Page<PropertyItem>>(`/properties/${enc(propertyId)}/items`, { q, limit: ITEMS_PAGE, offset }),
  repurpose: (propertyId: string, itemId: string, body: RepurposeRequest) =>
    api.post<JobStarted>(`/properties/${enc(propertyId)}/items/${enc(itemId)}/repurpose`, body),
  candidates: (propertyId: string, itemId: string) =>
    api.get<Page<RepurposeCandidate>>(`/properties/${enc(propertyId)}/items/${enc(itemId)}/candidates`),
  pick: (propertyId: string, itemId: string, candidateId: string, body: CandidatePick) =>
    api.post<CandidatePicked>(`/properties/${enc(propertyId)}/items/${enc(itemId)}/candidates/${enc(candidateId)}/pick`, body),
  dismiss: (propertyId: string, itemId: string, candidateId: string) =>
    api.post<RepurposeCandidate>(`/properties/${enc(propertyId)}/items/${enc(itemId)}/candidates/${enc(candidateId)}/dismiss`),
  coverage: (brandId: string) => api.get<CoverageMatrix>("/properties/coverage", { brand_id: brandId }),
  gaps: (body: GapIdeasRequest) => api.post<JobStarted>("/properties/gaps", body),
  idea: (ideaId: string) => api.get<Idea>(`/ideas/${enc(ideaId)}`),
  /** Multipart: the export file plus either `property_id` or `brand_id` (and an optional `page_url`). */
  linkedinExport: (file: File, target: { propertyId: string } | { brandId: string; pageUrl?: string }) => {
    const form = new FormData();
    form.append("file", file, file.name);
    if ("propertyId" in target) form.append("property_id", target.propertyId);
    else {
      form.append("brand_id", target.brandId);
      if (target.pageUrl) form.append("page_url", target.pageUrl);
    }
    return api.upload<LinkedInExportResult>("/properties/linkedin-export", form);
  },
};

export function useProperties(brandId: string) {
  return useQuery({ queryKey: propertyKeys.list(brandId), queryFn: () => propertyApi.list(brandId), enabled: Boolean(brandId) });
}

export function useItems(propertyId: string, q: string) {
  const query = useInfiniteQuery({
    queryKey: propertyKeys.items(propertyId, q),
    initialPageParam: 0,
    queryFn: ({ pageParam }) => propertyApi.items(propertyId, q, pageParam),
    getNextPageParam: (last, pages) => {
      const loaded = pages.reduce((sum, page) => sum + page.items.length, 0);
      return last.items.length > 0 && loaded < last.total ? loaded : undefined;
    },
    enabled: Boolean(propertyId),
  });
  const items = useMemo(() => query.data?.pages.flatMap((page) => page.items) ?? [], [query.data]);
  return { ...query, items, total: query.data?.pages[0]?.total ?? 0 };
}

export function useCandidates(propertyId: string, itemId: string, enabled: boolean) {
  return useQuery({
    queryKey: propertyKeys.candidates(itemId),
    queryFn: () => propertyApi.candidates(propertyId, itemId),
    enabled,
  });
}

export function useCoverage(brandId: string) {
  return useQuery({ queryKey: propertyKeys.coverage(brandId), queryFn: () => propertyApi.coverage(brandId), enabled: Boolean(brandId) });
}
