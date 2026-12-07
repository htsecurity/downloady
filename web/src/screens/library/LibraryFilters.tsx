import clsx from "clsx";
import { LayoutGrid, List, Search } from "lucide-react";
import type { LibrarySort } from "../../api/endpoints.ts";
import { SORTS } from "./libraryText.ts";
import { MEDIA_KINDS, type LibraryFacets, type MediaKind } from "../../api/schemas.ts";
import { Select, inputClass } from "../../components/ui/Field.tsx";
import type { MessageKey } from "../../i18n/es.ts";
import { platformLabel } from "../../i18n/messages.ts";
import { useI18n } from "../../i18n/useI18n.ts";

export type ViewMode = "grid" | "list";

const KIND_LABELS: Record<MediaKind, MessageKey> = {
  video: "library.kind.video",
  music: "library.kind.music",
  audio: "library.kind.audio",
  image: "library.kind.image",
  file: "library.kind.file",
};

export interface LibraryFiltersProps {
  facets: LibraryFacets | undefined;
  kind: MediaKind | null;
  platform: string | null;
  sort: LibrarySort;
  search: string;
  view: ViewMode;
  onKind: (kind: MediaKind | null) => void;
  onPlatform: (platform: string | null) => void;
  onSort: (sort: LibrarySort) => void;
  onSearch: (search: string) => void;
  onView: (view: ViewMode) => void;
}

function KindChip({ label, count, active, onClick }: { label: string; count: number | undefined; active: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={clsx(
        "inline-flex min-h-11 shrink-0 items-center gap-2 rounded-full border px-3.5 text-sm font-medium transition-colors duration-150 lg:min-h-9",
        active ? "border-primary/50 bg-primary/12 text-fg" : "border-border text-fg-muted hover:border-border-strong hover:text-fg",
      )}
    >
      {label}
      {count !== undefined && " "}
      {count !== undefined && <span className={clsx("tabular text-xs", active ? "text-primary" : "text-fg-subtle")}>{count}</span>}
    </button>
  );
}

function ViewToggle({ view, onView }: { view: ViewMode; onView: (view: ViewMode) => void }) {
  const { t } = useI18n();
  const options = [
    { id: "grid" as const, label: t("library.viewGrid"), Icon: LayoutGrid },
    { id: "list" as const, label: t("library.viewList"), Icon: List },
  ];
  return (
    <div role="group" aria-label={t("library.view")} className="flex shrink-0 rounded-md border border-border bg-surface-2 p-0.5">
      {options.map(({ id, label, Icon }) => (
        <button
          key={id}
          type="button"
          aria-pressed={view === id}
          aria-label={label}
          title={label}
          onClick={() => onView(id)}
          className={clsx(
            "flex size-11 items-center justify-center rounded-sm lg:size-9",
            view === id ? "bg-surface-3 text-fg" : "text-fg-muted hover:text-fg",
          )}
        >
          <Icon aria-hidden className="size-4" strokeWidth={1.75} />
        </button>
      ))}
    </div>
  );
}

export function LibraryFilters(props: LibraryFiltersProps) {
  const { t } = useI18n();
  const { facets, kind, platform, sort, search, view } = props;
  const platforms = Object.entries(facets?.platforms ?? {}).sort((a, b) => b[1] - a[1]);
  return (
    <div className="flex flex-col gap-3">
      <div role="group" aria-label={t("library.filters")} className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1 sm:mx-0 sm:flex-wrap sm:px-0">
        <KindChip label={t("library.all")} count={facets?.total_items} active={kind === null} onClick={() => props.onKind(null)} />
        {MEDIA_KINDS.map((item) => (
          <KindChip
            key={item}
            label={t(KIND_LABELS[item])}
            count={facets?.kinds[item] ?? 0}
            active={kind === item}
            onClick={() => props.onKind(kind === item ? null : item)}
          />
        ))}
      </div>
      <div className="grid grid-cols-[1fr_auto] gap-2 xl:flex">
        <div className="relative min-w-0 xl:flex-1">
          <Search aria-hidden className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-fg-subtle" strokeWidth={1.75} />
          <input
            type="search"
            value={search}
            onChange={(event) => props.onSearch(event.target.value)}
            placeholder={t("library.search")}
            aria-label={t("library.search")}
            className={clsx(inputClass, "pl-9")}
          />
        </div>
        <div className="col-span-2 row-start-2 grid grid-cols-2 gap-2 xl:contents">
          <Select
            aria-label={t("library.platform")}
            value={platform ?? ""}
            onChange={(event) => props.onPlatform(event.target.value || null)}
            className="min-w-0 xl:w-52"
          >
            <option value="">{t("library.allPlatforms")}</option>
            {platforms.map(([key, count]) => (
              <option key={key} value={key}>
                {platformLabel(t, key)} ({count})
              </option>
            ))}
          </Select>
          <Select
            aria-label={t("library.sort")}
            value={sort}
            onChange={(event) => props.onSort(SORTS.find((item) => item === event.target.value) ?? "newest")}
            className="min-w-0 xl:w-44"
          >
            {SORTS.map((item) => (
              <option key={item} value={item}>
                {t(`library.sort.${item}`)}
              </option>
            ))}
          </Select>
        </div>
        <ViewToggle view={view} onView={props.onView} />
      </div>
    </div>
  );
}
