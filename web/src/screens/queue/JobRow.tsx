import clsx from "clsx";
import { Ban, ChevronDown, Library, RotateCw, TriangleExclamationPoint, X } from "lucide-react";
import { Link } from "react-router";
import { useJobAction, type JobAction } from "../../api/queries.ts";
import type { Job } from "../../api/schemas.ts";
import { useToast } from "../../components/toast/useToast.ts";
import { PlatformChip, StatusPill } from "../../components/ui/Badges.tsx";
import { IconButton } from "../../components/ui/IconButton.tsx";
import { ProgressBar } from "../../components/ui/ProgressBar.tsx";
import { Thumb } from "../../components/ui/Thumb.tsx";
import {
  apiErrorMessage,
  collectionLabel,
  errorHintKey,
  errorKey,
  phaseKey,
  presetKey,
} from "../../i18n/messages.ts";
import { useI18n } from "../../i18n/useI18n.ts";
import { formatBytes } from "../../lib/format.ts";
import { isActive, jobSubtitle, jobTitle, progressLine } from "./jobText.ts";

interface JobRowProps {
  job: Job;
  compact?: boolean;
  child?: boolean;
  expanded?: boolean;
  onToggle?: () => void;
}

function JobActions({ job }: { job: Job }) {
  const { t } = useI18n();
  const toast = useToast();
  const action = useJobAction();
  const run = (kind: JobAction) =>
    action.mutate({ job, action: kind }, { onError: (error) => toast({ tone: "error", message: apiErrorMessage(t, error) }) });
  const canRetry = job.status === "failed" || job.status === "canceled" || (job.is_collection && !isActive(job) && job.children_failed > 0);
  return (
    <div className="flex shrink-0 items-center">
      {isActive(job) && (
        <IconButton label={t("queue.cancel")} onClick={() => run("cancel")} disabled={action.isPending}>
          <Ban aria-hidden className="size-4" strokeWidth={1.75} />
        </IconButton>
      )}
      {canRetry && (
        <IconButton label={t("queue.retry")} onClick={() => run("retry")} disabled={action.isPending}>
          <RotateCw aria-hidden className="size-4" strokeWidth={1.75} />
        </IconButton>
      )}
      <IconButton label={t("queue.remove")} tone="danger" onClick={() => run("remove")} disabled={action.isPending}>
        <X aria-hidden className="size-4" strokeWidth={1.75} />
      </IconButton>
    </div>
  );
}

function JobDetail({ job }: { job: Job }) {
  const { t, locale } = useI18n();
  if (job.status === "failed") {
    const code = job.error_code ?? "unknown";
    return (
      <div className="flex gap-2 text-sm">
        <TriangleExclamationPoint aria-hidden className="mt-0.5 size-4 shrink-0 text-danger" strokeWidth={1.75} />
        <p className="min-w-0">
          <span className="font-medium text-fg">{t(errorKey(code))}</span>{" "}
          <span className="text-fg-muted">{t(errorHintKey(code))}</span>
        </p>
      </div>
    );
  }
  if (job.is_collection) {
    return (
      <p className="tabular text-sm text-fg-muted">
        {t("queue.collectionProgress", {
          type: collectionLabel(t, job.collection_type),
          done: job.children_done,
          total: job.children_total,
        })}
        {job.children_failed > 0 && <span className="text-danger"> · {t("queue.failedChildren", { count: job.children_failed })}</span>}
        {job.truncated && <span className="text-warning"> · {t("queue.truncated")}</span>}
      </p>
    );
  }
  if (isActive(job)) {
    const line = progressLine(job, t, locale) || (job.phase ? t(phaseKey(job.phase)) : "");
    return <p className="tabular text-sm text-fg-muted">{line}</p>;
  }
  if (job.status === "completed" && job.total_bytes) {
    return <p className="tabular text-sm text-fg-muted">{formatBytes(job.total_bytes, locale)}</p>;
  }
  return null;
}

function rowProgress(job: Job): { value: number; indeterminate: boolean } {
  if (job.is_collection) {
    const total = Math.max(job.children_total, 1);
    return { value: (job.children_done + job.children_failed) / total, indeterminate: job.children_total === 0 };
  }
  const unknown = job.phase === "resolving" || job.phase === "matching" || (job.phase === "processing" && job.progress === 0);
  return { value: job.progress, indeterminate: job.status === "running" && unknown };
}

export function JobRow({ job, compact = false, child = false, expanded = false, onToggle }: JobRowProps) {
  const { t } = useI18n();
  const title = jobTitle(job);
  const subtitle = jobSubtitle(job);
  const progress = rowProgress(job);
  const showBar = isActive(job) || (job.is_collection && job.status === "running");
  const libraryId = job.library_item_ids[0];
  const toggle = job.is_collection && onToggle && (
    <IconButton label={expanded ? t("queue.collapse") : t("queue.expand")} aria-expanded={expanded} onClick={onToggle}>
      <ChevronDown aria-hidden className={clsx("size-5 transition-transform duration-200", expanded && "rotate-180")} strokeWidth={1.75} />
    </IconButton>
  );
  return (
    <li
      className={clsx(
        "grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1.5 rounded-lg border border-border bg-surface p-3 motion-safe:animate-enter",
        "[grid-template-areas:'thumb_title_title'_'thumb_meta_actions'_'body_body_body']",
        "sm:grid-cols-[auto_minmax(0,1fr)_auto_auto] sm:[grid-template-areas:'thumb_title_meta_actions'_'thumb_body_body_actions']",
        child && "border-transparent bg-surface-2/50",
        job.status === "failed" && !child && "border-danger/25",
      )}
    >
      <Thumb
        src={job.thumbnail ?? job.entry?.thumbnail}
        kind={job.kind}
        className={clsx("shrink-0 self-start rounded-sm [grid-area:thumb] sm:self-center", child ? "aspect-video w-12" : "aspect-video w-14 sm:w-16")}
        iconClassName="size-4"
      />
      <p className="min-w-0 truncate text-sm font-semibold text-fg [grid-area:title] sm:text-[15px]" title={title}>
        {title}
        {subtitle && <span className="font-normal text-fg-muted"> · {subtitle}</span>}
      </p>
      <div className="flex min-w-0 flex-wrap items-center gap-1.5 [grid-area:meta] sm:justify-end">
        {!child && <PlatformChip platform={job.platform} />}
        {!child && !compact && <span className="hidden text-xs text-fg-subtle md:inline">{t(presetKey(job.preset))}</span>}
        <StatusPill status={job.status} />
      </div>
      {(showBar || !compact) && (
        <div className="flex min-w-0 flex-col gap-1.5 [grid-area:body] empty:hidden">
          {showBar && (
            <ProgressBar value={progress.value} indeterminate={progress.indeterminate} label={t("queue.progress", { title })} />
          )}
          {!compact && <JobDetail job={job} />}
          {!compact && job.status === "completed" && libraryId && !job.is_collection && (
            <Link
              to={`/library?item=${encodeURIComponent(libraryId)}`}
              className="inline-flex min-h-11 w-fit items-center gap-1.5 text-sm font-medium text-primary hover:text-primary-hover sm:min-h-0"
            >
              <Library aria-hidden className="size-4" strokeWidth={1.75} />
              {t("queue.openFile")}
            </Link>
          )}
        </div>
      )}
      {!compact && (
        <div className="-my-1 -mr-1 flex shrink-0 items-center justify-end [grid-area:actions] sm:my-0">
          {toggle}
          <JobActions job={job} />
        </div>
      )}
    </li>
  );
}
