import { createContext } from "react";

export type ToastTone = "success" | "error" | "info";

export interface ToastInput {
  message: string;
  description?: string;
  tone?: ToastTone;
  action?: { label: string; onClick: () => void };
}

export interface Toast extends ToastInput {
  id: number;
  tone: ToastTone;
}

export const ToastContext = createContext<(toast: ToastInput) => void>(() => undefined);
