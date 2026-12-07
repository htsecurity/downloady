import clsx from "clsx";
import { useId } from "react";

export function LogoMark({ className }: { className?: string }) {
  const gradientId = useId();
  return (
    <svg viewBox="0 0 128 128" aria-hidden className={clsx("shrink-0", className)}>
      <defs>
        <linearGradient id={gradientId} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="var(--color-brand-from)" />
          <stop offset="1" stopColor="var(--color-brand-to)" />
        </linearGradient>
      </defs>
      <rect width="128" height="128" rx="30" fill={`url(#${gradientId})`} />
      <g fill="none" stroke="var(--color-white)" strokeWidth="12" strokeLinecap="round" strokeLinejoin="round">
        <path d="M64 26v48" />
        <path d="M42 53l22 22 22-22" />
        <path d="M34 92q30 20 60 0" />
      </g>
    </svg>
  );
}

export function Logo() {
  return (
    <span className="flex items-center gap-2.5">
      <LogoMark className="size-8" />
      <span className="font-display text-lg font-bold tracking-[-0.02em] text-fg">Downloady</span>
    </span>
  );
}
