import { createContext, useContext } from "react";

export type ToastTone = "info" | "success" | "error";
export type ToastApi = { show: (message: string, tone?: ToastTone) => void };

export const ToastContext = createContext<ToastApi | null>(null);

/** `const toast = useToast(); toast.show("Brand saved", "success")`. */
export function useToast(): ToastApi {
  const value = useContext(ToastContext);
  if (!value) throw new Error("useToast must be used inside <ToastProvider>");
  return value;
}
