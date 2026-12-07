import clsx from "clsx";
import { LoaderCircle } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";

type Variant = "primary" | "secondary" | "ghost" | "danger" | "dangerGhost";
type Size = "md" | "lg";

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: Size;
  loading?: boolean;
  icon?: ReactNode;
}

const VARIANTS: Record<Variant, string> = {
  primary:
    "bg-primary text-on-primary hover:bg-primary-hover disabled:bg-surface-3 disabled:text-fg-subtle",
  secondary:
    "bg-surface-2 text-fg border border-border hover:bg-surface-3 hover:border-border-strong disabled:text-fg-subtle",
  ghost: "text-fg-muted hover:text-fg hover:bg-surface-2 disabled:text-fg-subtle",
  dangerGhost: "text-danger hover:bg-danger/10 disabled:text-fg-subtle",
  danger: "bg-danger text-on-primary hover:bg-danger/90 disabled:bg-surface-3 disabled:text-fg-subtle",
};

const SIZES: Record<Size, string> = {
  md: "min-h-11 lg:min-h-10 px-4 text-sm gap-2",
  lg: "min-h-12 px-6 text-base gap-2.5",
};

export function Button({
  variant = "secondary",
  size = "md",
  loading = false,
  icon,
  className,
  children,
  disabled,
  type = "button",
  ...rest
}: ButtonProps) {
  return (
    <button
      type={type}
      disabled={disabled === true || loading}
      aria-busy={loading || undefined}
      className={clsx(
        "inline-flex select-none items-center justify-center rounded-md font-semibold whitespace-nowrap",
        "transition-colors duration-150 ease-out disabled:cursor-not-allowed",
        VARIANTS[variant],
        SIZES[size],
        className,
      )}
      {...rest}
    >
      {loading ? <LoaderCircle aria-hidden className="size-5 animate-spin" strokeWidth={1.75} /> : icon}
      {children}
    </button>
  );
}
