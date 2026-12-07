// URL helpers shared by the background, popup and options page. Pure: no chrome.* access.

export const DEFAULT_SERVER_URL = "http://127.0.0.1:9797";
const SERVER_URL_RE = /^http:\/\/(127\.0\.0\.1|localhost):(\d{1,5})\/?$/;
const MAX_PORT = 65535;

/**
 * @param {unknown} value
 * @returns {value is string}
 */
export function isHttpUrl(value) {
  if (typeof value !== "string" || value.length === 0) return false;
  try {
    const { protocol } = new URL(value);
    return protocol === "http:" || protocol === "https:";
  } catch {
    return false;
  }
}

/**
 * @typedef {object} MenuClickInfo
 * @property {string} [linkUrl]
 * @property {string} [srcUrl]
 * @property {string} [pageUrl]
 */

/**
 * Pick what to download for a context-menu click: the link, else the media source
 * (never blob:/data:), else the page.
 * @param {MenuClickInfo} info
 * @returns {string | null}
 */
export function pickMenuUrl(info) {
  for (const candidate of [info.linkUrl, info.srcUrl, info.pageUrl]) {
    if (isHttpUrl(candidate)) return candidate;
  }
  return null;
}

/**
 * Validate and normalise a server URL. Only loopback http origins are accepted, because the
 * extension's host permissions cover only those.
 * @param {string} value
 * @returns {string | null} the origin (no trailing slash) or null when invalid
 */
export function normalizeServerUrl(value) {
  const match = SERVER_URL_RE.exec(value.trim());
  if (!match) return null;
  const port = Number(match[2]);
  if (!Number.isInteger(port) || port < 1 || port > MAX_PORT) return null;
  return `http://${match[1]}:${port}`;
}

/**
 * @param {string} serverUrl
 * @returns {string} the origin of a (valid) server URL, or "" when it cannot be parsed
 */
export function originOf(serverUrl) {
  try {
    return new URL(serverUrl).origin;
  } catch {
    return "";
  }
}
