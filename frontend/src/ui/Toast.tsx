import type { ReactNode } from "react";
import { useCallback, useMemo, useRef, useState } from "react";

import type { ToastApi, ToastTone } from "./toast-context";
import { ToastContext } from "./toast-context";

type Item = { id: number; message: string; tone: ToastTone };

const TONES: Record<ToastTone, string> = {
  info: "bg-slate-900 text-white",
  success: "bg-emerald-700 text-white",
  error: "bg-rose-700 text-white",
};
const VISIBLE_MS = 4000;

/** Messages ("Brand saved", "Caption copied") appear as toasts, never as browser dialogs. */
export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Item[]>([]);
  const nextId = useRef(1);

  const show = useCallback((message: string, tone: ToastTone = "info") => {
    const id = nextId.current++;
    setItems((current) => [...current.slice(-3), { id, message, tone }]);
    window.setTimeout(() => setItems((current) => current.filter((item) => item.id !== id)), VISIBLE_MS);
  }, []);
  const value = useMemo<ToastApi>(() => ({ show }), [show]);

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className="pointer-events-none fixed inset-x-0 bottom-20 z-50 flex flex-col items-center gap-2 px-3" aria-live="polite">
        {items.map((item) => (
          <div key={item.id} role="status" data-testid="toast" className={`pointer-events-auto max-w-full rounded-md px-4 py-2 text-sm shadow-lg ${TONES[item.tone]}`}>
            {item.message}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}
