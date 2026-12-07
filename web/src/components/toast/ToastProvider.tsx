import clsx from "clsx";
import { CircleCheck, CircleX, Info, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { useI18n } from "../../i18n/useI18n.ts";
import { ToastContext, type Toast, type ToastInput } from "./context.ts";

const TOAST_MS = 5_000;
const MAX_TOASTS = 4;
const ICONS = { success: CircleCheck, error: CircleX, info: Info } as const;
const ICON_TONES = { success: "text-success", error: "text-danger", info: "text-accent" } as const;

function ToastItem({ toast, onDismiss }: { toast: Toast; onDismiss: (id: number) => void }) {
  const { t } = useI18n();
  const Icon = ICONS[toast.tone];
  useEffect(() => {
    const timer = setTimeout(() => onDismiss(toast.id), toast.tone === "error" ? TOAST_MS * 2 : TOAST_MS);
    return () => clearTimeout(timer);
  }, [toast.id, toast.tone, onDismiss]);
  return (
    <li className="pointer-events-auto flex w-full items-start gap-3 rounded-lg border border-border-strong bg-surface-2 p-3 pr-2 shadow-lg shadow-black/40 motion-safe:animate-enter">
      <Icon aria-hidden className={clsx("mt-0.5 size-5 shrink-0", ICON_TONES[toast.tone])} strokeWidth={1.75} />
      <div className="min-w-0 flex-1">
        <p className="text-sm font-semibold text-fg">{toast.message}</p>
        {toast.description && <p className="mt-0.5 text-sm text-fg-muted">{toast.description}</p>}
        {toast.action && (
          <button
            type="button"
            onClick={() => {
              toast.action?.onClick();
              onDismiss(toast.id);
            }}
            className="mt-1.5 text-sm font-semibold text-primary hover:text-primary-hover"
          >
            {toast.action.label}
          </button>
        )}
      </div>
      <button
        type="button"
        aria-label={t("toast.dismiss")}
        title={t("toast.dismiss")}
        onClick={() => onDismiss(toast.id)}
        className="flex size-8 shrink-0 items-center justify-center rounded-md text-fg-muted hover:bg-surface-3 hover:text-fg"
      >
        <X aria-hidden className="size-4" strokeWidth={1.75} />
      </button>
    </li>
  );
}

export function ToastProvider({ children }: { children: ReactNode }) {
  const { t } = useI18n();
  const [toasts, setToasts] = useState<Toast[]>([]);
  const nextId = useRef(1);

  const dismiss = useCallback((id: number) => {
    setToasts((current) => current.filter((toast) => toast.id !== id));
  }, []);

  const push = useCallback((input: ToastInput) => {
    const id = nextId.current;
    nextId.current += 1;
    setToasts((current) => [...current.slice(-(MAX_TOASTS - 1)), { ...input, id, tone: input.tone ?? "success" }]);
  }, []);

  return (
    <ToastContext value={push}>
      {children}
      <section
        aria-label={t("toast.region")}
        aria-live="polite"
        className="pointer-events-none fixed inset-x-3 bottom-[calc(72px+env(safe-area-inset-bottom))] z-50 flex justify-end lg:inset-x-auto lg:right-6 lg:bottom-6"
      >
        <ol className="flex w-full flex-col gap-2 sm:w-96">
          {toasts.map((toast) => (
            <ToastItem key={toast.id} toast={toast} onDismiss={dismiss} />
          ))}
        </ol>
      </section>
    </ToastContext>
  );
}
