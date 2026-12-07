import clsx from "clsx";

interface ProgressBarProps {
  value: number;
  label: string;
  /** Unknown progress (e.g. resolving): animated stripe instead of a width. */
  indeterminate?: boolean;
  tone?: "primary" | "success" | "danger" | "muted";
  className?: string;
}

const TONES = {
  primary: "bg-primary",
  success: "bg-success",
  danger: "bg-danger",
  muted: "bg-fg-subtle",
} as const;

export function ProgressBar({
  value,
  label,
  indeterminate = false,
  tone = "primary",
  className,
}: ProgressBarProps) {
  const percent = Math.round(Math.min(1, Math.max(0, value)) * 100);
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={indeterminate ? undefined : percent}
      className={clsx("relative h-1.5 w-full overflow-hidden rounded-full bg-surface-3", className)}
    >
      {indeterminate ? (
        <div className={clsx("absolute inset-y-0 w-1/3 rounded-full motion-safe:animate-[indeterminate_1.2s_ease-in-out_infinite]", TONES[tone])} />
      ) : (
        <div
          className={clsx("h-full rounded-full transition-[width] duration-300 ease-linear", TONES[tone])}
          style={{ width: `${percent}%` }}
        />
      )}
    </div>
  );
}
