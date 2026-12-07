import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

interface SectionProps {
  id: string;
  title: string;
  icon: LucideIcon;
  children: ReactNode;
}

export function Section({ id, title, icon: Icon, children }: SectionProps) {
  return (
    <section id={id} aria-labelledby={`${id}-title`} className="scroll-mt-24 rounded-lg border border-border bg-surface p-5 sm:p-6">
      <h2 id={`${id}-title`} className="flex items-center gap-2.5 font-display text-lg font-semibold">
        <span className="flex size-8 items-center justify-center rounded-md bg-surface-2 text-primary">
          <Icon aria-hidden className="size-4" strokeWidth={1.75} />
        </span>
        {title}
      </h2>
      <div className="mt-5 flex flex-col gap-5">{children}</div>
    </section>
  );
}
