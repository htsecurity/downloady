// Extension configuration in chrome.storage.local. Never cached in globals: the background
// service worker can be stopped at any time.
import { DEFAULT_SERVER_URL, normalizeServerUrl } from "./urls.js";

/** @typedef {import("./api.js").ServerConfig} ServerConfig */

/** @returns {Promise<ServerConfig>} */
export async function getConfig() {
  const stored = await chrome.storage.local.get(["serverUrl", "token"]);
  const serverUrl =
    typeof stored.serverUrl === "string" ? normalizeServerUrl(stored.serverUrl) : null;
  return {
    serverUrl: serverUrl ?? DEFAULT_SERVER_URL,
    token: typeof stored.token === "string" ? stored.token : "",
  };
}

/**
 * @param {Partial<ServerConfig>} update
 * @returns {Promise<ServerConfig>}
 */
export async function saveConfig(update) {
  const current = await getConfig();
  const next = { ...current, ...update };
  await chrome.storage.local.set({ serverUrl: next.serverUrl, token: next.token });
  return next;
}
