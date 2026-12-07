import { FolderSearch, Library } from "lucide-react";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import type { LibrarySort } from "../../api/endpoints.ts";
import { useFacets, useLibrary } from "../../api/queries.ts";
import { MEDIA_KINDS, type MediaKind } from "../../api/schemas.ts";
import { Button } from "../../components/ui/Button.tsx";
import { EmptyState } from "../../components/ui/EmptyState.tsx";
import { Skeleton } from "../../components/ui/Skeleton.tsx";
import { apiErrorMessage } from "../../i18n/messages.ts";
import { useI18n } from "../../i18n/useI18n.ts";
import { formatBytes } from "../../lib/format.ts";
import { useDebouncedValue } from "../../lib/useDebouncedValue.ts";
import { LibraryCard, LibraryRow } from "./LibraryCard.tsx";
import { LibraryDetail } from "./LibraryDetail.tsx";
import { LibraryFilters, type ViewMode } from "./LibraryFilters.tsx";
import { SORTS } from "./libraryText.ts";

const SEARCH_DEBOUNCE_MS = 300;
const VIEW_STORAGE_KEY = "downloady.libraryView";

function readView(): ViewMode {
  try {
    return localStorage.getItem(VIEW_STORAGE_KEY) === "list" ? "list" : "grid";
  } catch {
    return "grid";
  }
}

function GridSkeleton() {
  return (
    <ul className="grid grid-cols-2 gap-x-4 gap-y-6 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5" aria-hidden>
      {Array.from({ length: 10 }, (_, i) => (
        <li key={i} className="flex flex-col gap-2.5">
          <Skeleton className="aspect-video w-full" />
          <Skeleton className="h-4 w-4/5" />
          <Skeleton className="h-4 w-1/2" />
        </li>
      ))}
    </ul>
  );
}

function useFilterParams() {
  const [params, setParams] = useSearchParams();
  const kindParam = params.get("kind");
  const sortParam = params.get("sort");
  const kind = MEDIA_KINDS.find((item) => item === kindParam) ?? null;
  const sort: LibrarySort = SORTS.find((item) => item === sortParam) ?? "newest";
  const platform = params.get("platform");
  const itemId = params.get("item");
  const update = (patch: Record<string, string | null>) =>
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        for (const [key, value] of Object.entries(patch)) {
          if (value) next.set(key, value);
          else next.delete(key);
        }
        return next;
      },
      { replace: true },
    );
  return { kind, sort, platform, itemId, update };
}

export function LibraryScreen() {
  const { t, locale } = useI18n();
  const { kind, sort, platform, itemId, update } = useFilterParams();
  const [search, setSearch] = useState("");
  const [view, setView] = useState<ViewMode>(readView);
  const q = useDebouncedValue(search, SEARCH_DEBOUNCE_MS);
  const facets = useFacets();
  const library = useLibrary({ q, kind, platform, sort });
  const items = library.data?.pages.flatMap((page) => page.items) ?? [];
  const filtered = Boolean(kind ?? platform ?? q.trim());

  const changeView = (next: ViewMode) => {
    setView(next);
    try {
      localStorage.setItem(VIEW_STORAGE_KEY, next);
    } catch {
      // storage unavailable (private mode): keep the in-memory choice
    }
  };
  const open = (id: string) => update({ item: id });

  return (
    <div className="flex flex-col gap-6">
      <header>
        <h1 className="font-display text-2xl font-bold sm:text-[32px]">{t("library.title")}</h1>
        {facets.data && (
          <p className="tabular mt-1 text-fg-muted">
            {t("library.subtitle", { count: facets.data.total_items, size: formatBytes(facets.data.total_size, locale) })}
          </p>
        )}
      </header>
      <LibraryFilters
        facets={facets.data}
        kind={kind}
        platform={platform}
        sort={sort}
        search={search}
        view={view}
        onKind={(next: MediaKind | null) => update({ kind: next })}
        onPlatform={(next) => update({ platform: next })}
        onSort={(next) => update({ sort: next === "newest" ? null : next })}
        onSearch={setSearch}
        onView={changeView}
      />
      {library.isPending ? (
        <GridSkeleton />
      ) : library.isError ? (
        <p role="alert" className="text-danger">{apiErrorMessage(t, library.error)}</p>
      ) : items.length === 0 ? (
        filtered ? (
          <EmptyState
            icon={<FolderSearch aria-hidden className="size-7" strokeWidth={1.75} />}
            message={t("library.noResults")}
            action={
              <Button
                onClick={() => {
                  setSearch("");
                  update({ kind: null, platform: null });
                }}
              >
                {t("library.clearFilters")}
              </Button>
            }
          />
        ) : (
          <EmptyState
            icon={<Library aria-hidden className="size-7" strokeWidth={1.75} />}
            message={t("library.empty")}
            action={
              <Link to="/" className="inline-flex min-h-11 items-center rounded-md bg-primary px-4 text-sm font-semibold text-on-primary hover:bg-primary-hover">
                {t("library.emptyAction")}
              </Link>
            }
          />
        )
      ) : view === "grid" ? (
        <ul className="grid grid-cols-2 gap-x-4 gap-y-6 sm:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5">
          {items.map((item) => (
            <LibraryCard key={item.id} item={item} onOpen={open} />
          ))}
        </ul>
      ) : (
        <ul className="flex flex-col gap-2">
          {items.map((item) => (
            <LibraryRow key={item.id} item={item} onOpen={open} />
          ))}
        </ul>
      )}
      {library.hasNextPage && (
        <div className="flex justify-center">
          <Button onClick={() => void library.fetchNextPage()} loading={library.isFetchingNextPage}>
            {t("common.loadMore")}
          </Button>
        </div>
      )}
      <LibraryDetail itemId={itemId} onClose={() => update({ item: null })} />
    </div>
  );
}
