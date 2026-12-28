// Who is signed in (GET /api/session) and which brand is current. Scaffold-owned, shared by every feature.
import { useQuery } from "@tanstack/react-query";
import { useCallback, useMemo, useSyncExternalStore } from "react";

import { api } from "../api/client";
import type { BrandSummary, Page, Role, Session } from "../api/types";
import { keys } from "./query";

const ROLE_ORDER: Record<Role, number> = { viewer: 1, editor: 2, admin: 3 };
const BRAND_KEY = "content0.currentBrand";

export function useSession() {
  const query = useQuery({ queryKey: keys.session, queryFn: () => api.get<Session>("/session"), staleTime: 60_000 });
  const role = query.data?.role;
  const can = useCallback((minimum: Role) => (role ? ROLE_ORDER[role] >= ROLE_ORDER[minimum] : false), [role]);
  return { session: query.data, loading: query.isPending, error: query.error, refetch: query.refetch, can };
}

/** Making posts with the agent is switched on (A233). Off: its screens and buttons are not shown. */
export function useMaking(): boolean {
  const { session } = useSession();
  return Boolean(session?.capabilities.create);
}

// --- the current brand: remembered per browser, shared by every component -----------------------------

const listeners = new Set<() => void>();

function readStoredBrand(): string | null {
  try {
    return window.localStorage.getItem(BRAND_KEY);
  } catch {
    return null;
  }
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

export function setCurrentBrandId(id: string | null): void {
  try {
    if (id) window.localStorage.setItem(BRAND_KEY, id);
    else window.localStorage.removeItem(BRAND_KEY);
  } catch {
    // storage may be unavailable (private mode): the choice then lasts for this page only
  }
  listeners.forEach((listener) => listener());
}

/**
 * The tenant's brands and the current one. `current` falls back to the first brand when nothing was chosen
 * or the remembered brand is gone. `brands` is empty while loading and when the list cannot be read.
 */
export function useBrands() {
  const query = useQuery({
    queryKey: keys.brands,
    queryFn: () => api.get<Page<BrandSummary>>("/brands", { limit: 50 }),
  });
  const storedId = useSyncExternalStore(subscribe, readStoredBrand, () => null);
  const brands = useMemo(() => query.data?.items ?? [], [query.data]);
  const current = useMemo(() => brands.find((brand) => brand.id === storedId) ?? brands[0] ?? null, [brands, storedId]);
  return { brands, current, setCurrent: setCurrentBrandId, loading: query.isPending, error: query.error, refetch: query.refetch };
}
