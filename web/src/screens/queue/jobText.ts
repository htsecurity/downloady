import type { Job } from "../../api/schemas.ts";
import { ACTIVE_STATUSES } from "../../api/schemas.ts";
import { phaseKey } from "../../i18n/messages.ts";
import type { Translate } from "../../i18n/translate.ts";
import { formatBytes, formatEta, formatPercent, formatSpeed } from "../../lib/format.ts";

export function jobTitle(job: Job): string {
  const title = job.title ?? job.entry?.title ?? job.entry?.track?.title;
  if (title) return title;
  try {
    const url = new URL(job.url);
    return `${url.hostname.replace(/^www\./, "")}${url.pathname === "/" ? "" : url.pathname}`;
  } catch {
    return job.url;
  }
}

export function jobSubtitle(job: Job): string | null {
  return job.entry?.artist ?? job.entry?.track?.artists.join(", ") ?? null;
}

export const isActive = (job: Job): boolean => ACTIVE_STATUSES.has(job.status);

/** "45 % · 2,4 MB/s · 12 MB de 80 MB · quedan 1 min 05 s" for a running download. */
export function progressLine(job: Job, t: Translate, locale: string): string {
  const parts: string[] = [];
  if (job.phase && job.phase !== "downloading") parts.push(t(phaseKey(job.phase)));
  if (job.phase === "downloading" || job.progress > 0) parts.push(formatPercent(job.progress, locale));
  const speed = formatSpeed(job.speed, locale);
  if (speed) parts.push(speed);
  if (job.total_bytes) {
    const done = formatBytes(job.downloaded_bytes ?? 0, locale);
    parts.push(t("queue.of", { done, total: formatBytes(job.total_bytes, locale) }));
  }
  const eta = formatEta(job.eta);
  if (eta && job.phase === "downloading") parts.push(t("queue.remaining", { eta }));
  return parts.join(" · ");
}
