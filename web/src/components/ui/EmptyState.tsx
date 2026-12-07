import type { ReactNode } from "react";

interface EmptyStateProps {
  icon: ReactNode;
  message: string;
  action?: ReactNode;
}

export function EmptyState({ icon, message, action }: EmptyStateProps) {
  return (
    <div className="flex flex-col items-center justify-center gap-4 rounded-lg border border-dashed border-border-strong px-6 py-14 text-center motion-safe:animate-enter">
      <div className="bg-brand flex size-14 items-center justify-center rounded-lg text-white">{icon}</div>
      <p className="max-w-sm text-base text-fg-muted">{message}</p>
      {action}
    </div>
  );
}
