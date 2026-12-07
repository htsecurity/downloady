import clsx from "clsx";
import { useRef, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useFocusTrap } from "../../lib/useFocusTrap.ts";

interface ModalProps {
  open: boolean;
  onClose: () => void;
  labelledBy: string;
  describedBy?: string;
  variant?: "dialog" | "drawer";
  children: ReactNode;
}

/** Accessible modal surface: centered dialog or right drawer (full screen on mobile). */
export function Modal({ open, onClose, labelledBy, describedBy, variant = "dialog", children }: ModalProps) {
  const panelRef = useRef<HTMLDivElement>(null);
  useFocusTrap(panelRef, open, onClose);
  if (!open) return null;
  const drawer = variant === "drawer";
  return createPortal(
    <div className={clsx("fixed inset-0 z-40 flex", drawer ? "justify-end" : "items-end justify-center sm:items-center sm:p-6")}>
      <div aria-hidden className="absolute inset-0 bg-black/60 motion-safe:animate-fade" onClick={onClose} />
      <div
        ref={panelRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={labelledBy}
        aria-describedby={describedBy}
        tabIndex={-1}
        className={clsx(
          "relative flex flex-col border-border-strong bg-surface outline-none",
          drawer
            ? "h-full w-full overflow-y-auto sm:max-w-xl sm:border-l motion-safe:animate-drawer"
            : "w-full max-w-md rounded-t-xl border p-6 pb-[calc(24px+env(safe-area-inset-bottom))] sm:rounded-xl sm:pb-6 motion-safe:animate-enter",
        )}
      >
        {children}
      </div>
    </div>,
    document.body,
  );
}
