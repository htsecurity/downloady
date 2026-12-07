import clsx from "clsx";
import type { ButtonHTMLAttributes, ReactNode } from "react";

interface IconButtonProps extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "aria-label"> {
  label: string;
  children: ReactNode;
  tone?: "default" | "danger";
}

/** Icon-only button: always has aria-label + tooltip, 44px target on touch screens. */
export function IconButton({
  label,
  children,
  tone = "default",
  className,
  type = "button",
  ...rest
}: IconButtonProps) {
  return (
    <button
      type={type}
      aria-label={label}
      title={label}
      className={clsx(
        "inline-flex size-11 shrink-0 items-center justify-center rounded-md lg:size-9",
        "text-fg-muted transition-colors duration-150 hover:bg-surface-3 disabled:opacity-40",
        tone === "danger" ? "hover:text-danger" : "hover:text-fg",
        className,
      )}
      {...rest}
    >
      {children}
    </button>
  );
}
