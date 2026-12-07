/** Mirrors models._check_url: http(s), no whitespace, <= 4096 chars. */
const URL_RE = /^https?:\/\/[^\s/$.?#][^\s]*$/i;
export const URL_MAX_LENGTH = 4096;
export const MAX_URLS_PER_REQUEST = 50;

export function isValidUrl(value: string): boolean {
  const trimmed = value.trim();
  return trimmed.length <= URL_MAX_LENGTH && URL_RE.test(trimmed);
}

export interface ParsedLinks {
  valid: string[];
  invalid: string[];
}

/**
 * One link per line. A line may hold several links or extra words around a link
 * ("mira esto https://..."): its links are kept and the words ignored. A line with
 * no link at all counts as one invalid entry. De-duplicated, order kept.
 */
export function parseLinks(text: string): ParsedLinks {
  const seen = new Set<string>();
  const valid: string[] = [];
  const invalid: string[] = [];
  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line) continue;
    const urls = line.split(/\s+/).filter(isValidUrl);
    if (!urls.length) {
      invalid.push(line);
      continue;
    }
    for (const url of urls) {
      if (seen.has(url)) continue;
      seen.add(url);
      valid.push(url);
    }
  }
  return { valid, invalid };
}

/** Extracts links from dropped/pasted text (text/uri-list comments are skipped). */
export function linksFromTransfer(text: string): string[] {
  return text
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith("#"));
}
