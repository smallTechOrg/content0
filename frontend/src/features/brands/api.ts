// Every request of the brand screens (spec/api.md: Brands, Sources, Extraction and proposals, Fonts and logos).
import { keepPreviousData, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useState } from "react";

import { api } from "../../api/client";
import type {
  BrandDetail,
  BrandFont,
  BrandFontList,
  BrandLogo,
  BrandVersionDetail,
  BrandVersionSummary,
  BundledFont,
  Deleted,
  DesignSystem,
  JobStarted,
  KnowledgeHitView,
  LogoGround,
  Page,
  PreviewRequest,
  PreviewResponse,
  Proposal,
  SaveVersionRequest,
  Source,
  SourceCreate,
  StarterResponse,
  ValidateResponse,
} from "../../api/types";
import { keys } from "../../app/query";
import { cleanDesign } from "./model";

const id = encodeURIComponent;

export const brandApi = {
  create: (name: string) => api.post<BrandDetail>("/brands", { name }),
  get: (brandId: string) => api.get<BrandDetail>(`/brands/${id(brandId)}`),
  saveVersion: (brandId: string, body: SaveVersionRequest) => api.post<BrandDetail>(`/brands/${id(brandId)}/versions`, body),
  versions: (brandId: string) => api.get<Page<BrandVersionSummary>>(`/brands/${id(brandId)}/versions`, { limit: 50 }),
  version: (brandId: string, versionId: string) => api.get<BrandVersionDetail>(`/brands/${id(brandId)}/versions/${id(versionId)}`),
  restore: (brandId: string, versionId: string) => api.post<BrandDetail>(`/brands/${id(brandId)}/versions/${id(versionId)}/restore`),
  starter: () => api.get<StarterResponse>("/design-system/starter"),
  validate: (brandId: string, design: DesignSystem) => api.post<ValidateResponse>("/design-system/validate", { brand_id: brandId, design_system: design }),
  preview: (brandId: string, body: PreviewRequest) => api.post<PreviewResponse>(`/brands/${id(brandId)}/preview`, body),
  search: (brandId: string, q: string) => api.get<Page<KnowledgeHitView>>(`/brands/${id(brandId)}/knowledge/search`, { q, k: 6 }),

  sources: (brandId: string) => api.get<Page<Source>>(`/brands/${id(brandId)}/sources`, { limit: 50 }),
  addSource: (brandId: string, body: SourceCreate) => api.post<Source>(`/brands/${id(brandId)}/sources`, body),
  uploadSource: (brandId: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return api.upload<Source>(`/brands/${id(brandId)}/sources/upload`, form);
  },
  refreshSource: (brandId: string, sourceId: string) => api.post<Source>(`/brands/${id(brandId)}/sources/${id(sourceId)}/refresh`),
  deleteSource: (brandId: string, sourceId: string) => api.delete<Deleted>(`/brands/${id(brandId)}/sources/${id(sourceId)}`),

  extract: (brandId: string) => api.post<JobStarted>(`/brands/${id(brandId)}/extract`, {}),
  proposal: (brandId: string, proposalId: string) => api.get<Proposal>(`/brands/${id(brandId)}/proposals/${id(proposalId)}`),
  discardProposal: (brandId: string, proposalId: string) => api.post<Proposal>(`/brands/${id(brandId)}/proposals/${id(proposalId)}/discard`),

  bundledFonts: () => api.get<Page<BundledFont>>("/fonts/bundled", { limit: 50 }),
  fonts: (brandId: string) => api.get<Page<BrandFont>>(`/brands/${id(brandId)}/fonts`, { limit: 50 }),
  attachBundled: (brandId: string, key: string) => api.post<BrandFontList>(`/brands/${id(brandId)}/fonts/bundled`, { key }),
  uploadFont: (brandId: string, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return api.upload<BrandFont>(`/brands/${id(brandId)}/fonts/upload`, form);
  },
  deleteFont: (brandId: string, fontId: string) => api.delete<Deleted>(`/brands/${id(brandId)}/fonts/${id(fontId)}`),
  uploadLogo: (brandId: string, ground: LogoGround, file: File) => {
    const form = new FormData();
    form.append("file", file);
    return api.upload<BrandLogo>(`/brands/${id(brandId)}/logos/${ground}`, form, "PUT");
  },
  deleteLogo: (brandId: string, ground: LogoGround) => api.delete<Deleted>(`/brands/${id(brandId)}/logos/${ground}`),
};

export function useBrand(brandId: string | undefined) {
  return useQuery({ queryKey: keys.brand(brandId ?? ""), queryFn: () => brandApi.get(brandId as string), enabled: Boolean(brandId) });
}

export function useSources(brandId: string | undefined) {
  return useQuery({ queryKey: keys.brandSources(brandId ?? ""), queryFn: () => brandApi.sources(brandId as string), enabled: Boolean(brandId) });
}

/** The starter design system a new brand begins with (GET /api/design-system/starter). */
export function useStarter(enabled = true) {
  return useQuery({ queryKey: ["design-system", "starter"], queryFn: brandApi.starter, staleTime: Infinity, enabled });
}

export function useBundledFonts() {
  return useQuery({ queryKey: keys.bundledFonts, queryFn: brandApi.bundledFonts, staleTime: 600_000 });
}

export function useVersions(brandId: string) {
  return useQuery({ queryKey: keys.brandVersions(brandId), queryFn: () => brandApi.versions(brandId) });
}

/** `(source id) => its title`, for provenance quotes and skipped-source lists. */
export function useSourceTitles(brandId: string | undefined) {
  const { data } = useSources(brandId);
  return useCallback(
    (sourceId: string | undefined) => {
      if (!sourceId) return "Source";
      return data?.items.find((source) => source.id === sourceId)?.title ?? "A source that was removed";
    },
    [data],
  );
}

/** After anything that changes the brand: its detail, the list (readiness, version) and the fonts. */
export function useRefreshBrand(brandId: string | undefined) {
  const client = useQueryClient();
  return useCallback(() => {
    void client.invalidateQueries({ queryKey: keys.brands });
    if (brandId) void client.invalidateQueries({ queryKey: ["design-validate", brandId] });
  }, [client, brandId]);
}

function useDebounced<T>(value: T, ms: number): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = window.setTimeout(() => setSettled(value), ms);
    return () => window.clearTimeout(timer);
  }, [value, ms]);
  return settled;
}

/**
 * Live validation of an unsaved design system (POST /api/design-system/validate), half a second after the
 * last change. Never saves. The last answer stays on screen while the next one loads.
 */
export function useDesignValidation(brandId: string | undefined, design: DesignSystem | null | undefined, enabled = true) {
  const text = useMemo(() => (design ? JSON.stringify(cleanDesign(design)) : ""), [design]);
  const settled = useDebounced(text, 500);
  const query = useQuery({
    queryKey: ["design-validate", brandId ?? "", settled],
    queryFn: () => brandApi.validate(brandId as string, JSON.parse(settled) as DesignSystem),
    enabled: enabled && Boolean(brandId) && settled !== "",
    placeholderData: keepPreviousData,
    staleTime: 0,
  });
  return {
    issues: query.data?.issues,
    readiness: query.data?.readiness,
    pending: text !== settled || query.isFetching,
    error: query.error,
    refetch: query.refetch,
  };
}
