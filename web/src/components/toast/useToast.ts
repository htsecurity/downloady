import { useContext } from "react";
import { ToastContext } from "./context.ts";

export function useToast() {
  return useContext(ToastContext);
}
