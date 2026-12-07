const UNITS = ["B", "KB", "MB", "GB", "TB"] as const;
const STEP = 1024;

function numberFormat(locale: string, digits: number): Intl.NumberFormat {
  return new Intl.NumberFormat(locale, {
    maximumFractionDigits: digits,
    minimumFractionDigits: 0,
  });
}

/** 1536 -> "1,5 KB" (es) / "1.5 KB" (en). Null/negative -> "". */
export function formatBytes(bytes: number | null | undefined, locale = "es-ES"): string {
  if (bytes == null || !Number.isFinite(bytes) || bytes < 0) return "";
  let value = bytes;
  let unit = 0;
  while (value >= STEP && unit < UNITS.length - 1) {
    value /= STEP;
    unit += 1;
  }
  const digits = unit === 0 || value >= 100 ? 0 : 1;
  return `${numberFormat(locale, digits).format(value)} ${UNITS[unit] ?? "B"}`;
}

/** Bytes per second -> "2,4 MB/s". */
export function formatSpeed(bytesPerSecond: number | null | undefined, locale = "es-ES"): string {
  if (bytesPerSecond == null || !Number.isFinite(bytesPerSecond) || bytesPerSecond <= 0) return "";
  return `${formatBytes(bytesPerSecond, locale)}/s`;
}

const pad = (value: number): string => String(value).padStart(2, "0");

/** Seconds -> "3:07" or "1:02:03". */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return "";
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}

/** Remaining seconds -> "45 s", "3 min 05 s", "1 h 02 min". */
export function formatEta(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return "";
  const total = Math.round(seconds);
  if (total < 60) return `${total} s`;
  if (total < 3600) return `${Math.floor(total / 60)} min ${pad(total % 60)} s`;
  return `${Math.floor(total / 3600)} h ${pad(Math.floor((total % 3600) / 60))} min`;
}

const DIVISIONS: readonly (readonly [number, Intl.RelativeTimeFormatUnit])[] = [
  [60, "second"],
  [60, "minute"],
  [24, "hour"],
  [7, "day"],
  [4.34524, "week"],
  [12, "month"],
  [Number.POSITIVE_INFINITY, "year"],
];

/** ISO date -> "hace 5 minutos". `now` is passed in so render stays pure. */
export function formatRelative(iso: string, now: number, locale = "es-ES"): string {
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return "";
  let delta = (then - now) / 1000;
  const rtf = new Intl.RelativeTimeFormat(locale, { numeric: "auto" });
  for (const [amount, unit] of DIVISIONS) {
    if (Math.abs(delta) < amount) return rtf.format(Math.round(delta), unit);
    delta /= amount;
  }
  return "";
}

/** ISO date -> localized absolute date and time. */
export function formatDateTime(iso: string, locale = "es-ES"): string {
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return "";
  return new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short" }).format(then);
}

export function formatPercent(fraction: number, locale = "es-ES"): string {
  const clamped = Math.min(1, Math.max(0, fraction));
  return new Intl.NumberFormat(locale, { style: "percent", maximumFractionDigits: 0 }).format(
    clamped,
  );
}
