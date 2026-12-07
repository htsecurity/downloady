import clsx from "clsx";
import type { JobStatus, MediaKind } from "../../api/schemas.ts";
import { kindKey, platformLabel, statusKey } from "../../i18n/messages.ts";
import { useI18n } from "../../i18n/useI18n.ts";

const KIND_STYLES: Record<MediaKind, string> = {
  video: "text-kind-video bg-kind-video/12 ring-kind-video/25",
  music: "text-kind-music bg-kind-music/12 ring-kind-music/25",
  audio: "text-kind-audio bg-kind-audio/12 ring-kind-audio/25",
  image: "text-kind-image bg-kind-image/12 ring-kind-image/25",
  file: "text-kind-file bg-kind-file/12 ring-kind-file/25",
};

const pill = "inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-semibold ring-1 ring-inset whitespace-nowrap";

export function KindBadge({ kind, className }: { kind: MediaKind; className?: string }) {
  const { t } = useI18n();
  return <span className={clsx(pill, KIND_STYLES[kind], className)}>{t(kindKey(kind))}</span>;
}

export function PlatformChip({
  platform,
  name,
  className,
}: {
  platform: string;
  name?: string;
  className?: string;
}) {
  const { t } = useI18n();
  return (
    <span
      className={clsx(
        "inline-flex max-w-full items-center rounded-full bg-surface-2 px-2 py-0.5 text-xs font-medium text-fg-muted ring-1 ring-border ring-inset",
        className,
      )}
    >
      <span className="truncate">{name ?? platformLabel(t, platform)}</span>
    </span>
  );
}

const STATUS_STYLES: Record<JobStatus, string> = {
  queued: "text-fg-muted bg-surface-2 ring-border-strong",
  running: "text-primary bg-primary/12 ring-primary/30",
  completed: "text-success bg-success/12 ring-success/30",
  failed: "text-danger bg-danger/12 ring-danger/30",
  canceled: "text-fg-muted bg-surface-2 ring-border",
  skipped: "text-warning bg-warning/12 ring-warning/30",
};

export function StatusPill({ status }: { status: JobStatus }) {
  const { t } = useI18n();
  return (
    <span className={clsx(pill, STATUS_STYLES[status])}>
      {status === "running" && <span aria-hidden className="size-1.5 rounded-full bg-primary motion-safe:animate-pulse" />}
      {t(statusKey(status))}
    </span>
  );
}
