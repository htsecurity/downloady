import { Clock, Info, Layers, Radio, TriangleExclamationPoint } from "lucide-react";
import type { InspectResult, Preset } from "../../api/schemas.ts";
import { KindBadge, PlatformChip } from "../../components/ui/Badges.tsx";
import { Skeleton } from "../../components/ui/Skeleton.tsx";
import { Thumb } from "../../components/ui/Thumb.tsx";
import { apiErrorHint, apiErrorMessage, collectionLabel, presetKey } from "../../i18n/messages.ts";
import { useI18n } from "../../i18n/useI18n.ts";
import { formatDuration } from "../../lib/format.ts";
import { isMusicService } from "../../lib/platforms.ts";

const MAX_ENTRIES = 5;

export function PreviewSkeleton() {
  const { t } = useI18n();
  return (
    <div className="flex gap-4 rounded-lg border border-border bg-surface p-4" aria-busy="true" aria-label={t("preview.loading")}>
      <Skeleton className="aspect-video w-32 shrink-0 sm:w-48" />
      <div className="flex flex-1 flex-col gap-2.5 pt-1">
        <Skeleton className="h-5 w-3/4" />
        <Skeleton className="h-4 w-1/2" />
        <Skeleton className="h-4 w-1/3" />
      </div>
    </div>
  );
}

export function PreviewError({ error }: { error: unknown }) {
  const { t } = useI18n();
  const hint = apiErrorHint(t, error);
  return (
    <div role="alert" className="flex gap-3 rounded-lg border border-danger/30 bg-danger/8 p-4">
      <TriangleExclamationPoint aria-hidden className="mt-0.5 size-5 shrink-0 text-danger" strokeWidth={1.75} />
      <div className="min-w-0">
        <p className="text-sm font-semibold text-fg">
          {t("preview.error")}: {apiErrorMessage(t, error)}
        </p>
        {hint && <p className="mt-1 text-sm text-fg-muted">{hint}</p>}
      </div>
    </div>
  );
}

function Notice({ tone, children }: { tone: "warning" | "info"; children: string }) {
  const Icon = tone === "warning" ? TriangleExclamationPoint : Info;
  return (
    <p className={tone === "warning" ? "flex gap-2 text-sm text-warning" : "flex gap-2 text-sm text-fg-muted"}>
      <Icon aria-hidden className="mt-0.5 size-4 shrink-0" strokeWidth={1.75} />
      <span>{children}</span>
    </p>
  );
}

function CollectionEntries({ result }: { result: InspectResult }) {
  const { t } = useI18n();
  const shown = result.entries.slice(0, MAX_ENTRIES);
  const more = (result.entry_count ?? result.entries.length) - shown.length;
  if (!shown.length) return null;
  return (
    <ol className="mt-1 divide-y divide-border rounded-md border border-border bg-surface-2/50">
      {shown.map((entry, index) => (
        <li key={`${entry.url}-${index}`} className="flex items-center gap-3 px-3 py-2 text-sm">
          <span className="tabular w-5 text-right text-xs text-fg-subtle">{index + 1}</span>
          <span className="min-w-0 flex-1 truncate text-fg">{entry.title ?? entry.url}</span>
          {entry.artist && <span className="hidden max-w-[40%] truncate text-fg-muted sm:block">{entry.artist}</span>}
          {entry.duration != null && <span className="tabular text-xs text-fg-muted">{formatDuration(entry.duration)}</span>}
        </li>
      ))}
      {more > 0 && <li className="px-3 py-2 text-sm text-fg-muted">{t("preview.moreEntries", { count: more })}</li>}
    </ol>
  );
}

interface PreviewCardProps {
  result: InspectResult;
  preset: Preset;
  onUsePreset: (preset: Preset) => void;
}

export function PreviewCard({ result, preset, onUsePreset }: PreviewCardProps) {
  const { t } = useI18n();
  const music = isMusicService(result.platform);
  const square = result.kind === "music" || music;
  const count = result.entry_count ?? (result.entries.length || null);
  const truncated100 = result.warnings.includes("truncated_100");
  const showSuggestion = preset !== "auto" && result.suggested_preset !== preset && !result.is_collection;
  return (
    <article className="flex flex-col gap-4 rounded-lg border border-border bg-surface p-4 motion-safe:animate-enter sm:flex-row">
      <Thumb
        src={result.thumbnail ?? result.track?.cover_url}
        kind={result.kind}
        className={square ? "aspect-square w-28 shrink-0 rounded-md sm:w-40" : "aspect-video w-full shrink-0 rounded-md sm:w-56"}
        iconClassName="size-8"
      />
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <PlatformChip platform={result.platform} name={result.platform_name} />
          <KindBadge kind={result.kind} />
          {result.is_collection && (
            <span className="inline-flex items-center gap-1 text-xs font-semibold text-fg-muted">
              <Layers aria-hidden className="size-3.5" strokeWidth={1.75} />
              {count != null
                ? t("preview.collection", { type: collectionLabel(t, result.collection_type), count })
                : t("preview.collectionUnknown", { type: collectionLabel(t, result.collection_type) })}
            </span>
          )}
        </div>
        <h2 className="font-display text-lg leading-snug font-semibold text-fg [overflow-wrap:anywhere]">
          {result.title ?? result.track?.title ?? result.url}
        </h2>
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-fg-muted">
          {(result.uploader ?? result.track?.artists.join(", ")) && (
            <span className="truncate">{result.uploader ?? result.track?.artists.join(", ")}</span>
          )}
          {result.track?.album && <span className="truncate">{result.track.album}</span>}
          {result.duration != null && (
            <span className="tabular inline-flex items-center gap-1">
              <Clock aria-hidden className="size-3.5" strokeWidth={1.75} />
              {formatDuration(result.duration)}
            </span>
          )}
        </p>
        {result.available_heights.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="label-caps mr-1 text-fg-subtle">{t("preview.qualities")}</span>
            {[...result.available_heights].sort((a, b) => b - a).map((height) => (
              <span key={height} className="tabular rounded-sm bg-surface-2 px-1.5 py-0.5 text-xs font-medium text-fg-muted">
                {height}p
              </span>
            ))}
          </div>
        )}
        {result.is_live && (
          <p className="flex gap-2 text-sm text-warning">
            <Radio aria-hidden className="mt-0.5 size-4 shrink-0" strokeWidth={1.75} />
            {t("preview.live")}
          </p>
        )}
        {result.truncated && <Notice tone="warning">{truncated100 ? t("preview.truncated100") : t("preview.truncated")}</Notice>}
        {music && <Notice tone="info">{t("preview.musicMatch", { service: result.platform_name })}</Notice>}
        {showSuggestion && (
          <p className="flex flex-wrap items-center gap-2 text-sm text-fg-muted">
            {t("preview.suggested", { preset: t(presetKey(result.suggested_preset)) })}
            <button
              type="button"
              onClick={() => onUsePreset(result.suggested_preset)}
              className="min-h-8 rounded-sm px-1 font-semibold text-primary hover:text-primary-hover"
            >
              {t("preview.usePreset")}
            </button>
          </p>
        )}
        {result.is_collection && <CollectionEntries result={result} />}
      </div>
    </article>
  );
}
