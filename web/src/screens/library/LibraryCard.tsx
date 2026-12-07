import clsx from "clsx";
import { FileX } from "lucide-react";
import type { LibraryItem } from "../../api/schemas.ts";
import { KindBadge, PlatformChip } from "../../components/ui/Badges.tsx";
import { Thumb } from "../../components/ui/Thumb.tsx";
import { useI18n } from "../../i18n/useI18n.ts";
import { formatBytes, formatDuration } from "../../lib/format.ts";
import { isSquare, itemSubtitle, itemThumbnail } from "./libraryText.ts";

interface CardProps {
  item: LibraryItem;
  onOpen: (id: string) => void;
}

function Missing() {
  const { t } = useI18n();
  return (
    <span className="inline-flex items-center gap-1 text-xs font-medium text-warning">
      <FileX aria-hidden className="size-3.5" strokeWidth={1.75} />
      {t("library.missing")}
    </span>
  );
}

export function LibraryCard({ item, onOpen }: CardProps) {
  const { t } = useI18n();
  const sub = itemSubtitle(item);
  return (
    <li className="motion-safe:animate-enter">
      <button
        type="button"
        onClick={() => onOpen(item.id)}
        aria-label={t("library.open", { title: item.title })}
        className="group flex w-full flex-col gap-2.5 rounded-lg text-left"
      >
        <div className="relative w-full overflow-hidden rounded-md border border-border">
          <Thumb
            src={itemThumbnail(item)}
            kind={item.kind}
            className={clsx("w-full transition-transform duration-200 ease-out group-hover:scale-[1.03]", isSquare(item) ? "aspect-square" : "aspect-video")}
            iconClassName="size-8"
          />
          {item.duration != null && (
            <span className="tabular absolute right-1.5 bottom-1.5 rounded-sm bg-black/75 px-1.5 py-0.5 text-xs font-medium text-white">
              {formatDuration(item.duration)}
            </span>
          )}
        </div>
        <div className="flex min-w-0 flex-col gap-1 px-0.5">
          <p className="line-clamp-2 text-sm leading-snug font-semibold text-fg group-hover:text-primary-hover">{item.title}</p>
          {sub && <p className="truncate text-sm text-fg-muted">{sub}</p>}
          <div className="flex flex-wrap items-center gap-1.5">
            <KindBadge kind={item.kind} />
            {item.missing && <Missing />}
          </div>
        </div>
      </button>
    </li>
  );
}

export function LibraryRow({ item, onOpen }: CardProps) {
  const { t, locale } = useI18n();
  const sub = itemSubtitle(item);
  return (
    <li>
      <button
        type="button"
        onClick={() => onOpen(item.id)}
        aria-label={t("library.open", { title: item.title })}
        className="flex w-full items-center gap-3 rounded-lg border border-border bg-surface p-2.5 text-left transition-colors duration-150 hover:border-border-strong hover:bg-surface-2"
      >
        <Thumb
          src={itemThumbnail(item)}
          kind={item.kind}
          className={clsx("shrink-0 rounded-sm", isSquare(item) ? "aspect-square w-11" : "aspect-video w-20")}
          iconClassName="size-4"
        />
        <div className="min-w-0 flex-1">
          <p className="truncate text-sm font-semibold text-fg">{item.title}</p>
          <p className="truncate text-sm text-fg-muted">{sub || " "}</p>
        </div>
        <div className="hidden shrink-0 items-center gap-2 md:flex">
          {item.missing && <Missing />}
          <PlatformChip platform={item.platform} />
          <KindBadge kind={item.kind} />
        </div>
        <span className="tabular hidden w-16 shrink-0 text-right text-sm text-fg-muted sm:block">{formatDuration(item.duration)}</span>
        <span className="tabular w-16 shrink-0 text-right text-sm text-fg-muted">{formatBytes(item.file_size, locale)}</span>
      </button>
    </li>
  );
}
