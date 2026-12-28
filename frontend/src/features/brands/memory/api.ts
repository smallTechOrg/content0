// Data of the learned notes (spec/api.md › Phase 2 › Brand memory). Keys stay inside this feature.
import { useQuery } from "@tanstack/react-query";

import { api } from "../../../api/client";
import type { JobStarted, MemoryNote, MemoryNoteUpdate, Page } from "../../../api/types";

const enc = encodeURIComponent;

export const memoryKeys = {
  list: (brandId: string) => ["brands", brandId, "memory"] as const,
};

export const NOTE_MIN = 3;
export const NOTE_MAX = 500;

export const memoryApi = {
  list: (brandId: string) => api.get<Page<MemoryNote>>(`/brands/${enc(brandId)}/memory`),
  update: (brandId: string, noteId: string, body: MemoryNoteUpdate) => api.patch<MemoryNote>(`/brands/${enc(brandId)}/memory/${enc(noteId)}`, body),
  remove: (brandId: string, noteId: string) => api.delete<{ deleted: boolean }>(`/brands/${enc(brandId)}/memory/${enc(noteId)}`),
  learn: (brandId: string) => api.post<JobStarted>(`/brands/${enc(brandId)}/memory/learn`),
};

export function useNotes(brandId: string) {
  return useQuery({ queryKey: memoryKeys.list(brandId), queryFn: () => memoryApi.list(brandId) });
}
