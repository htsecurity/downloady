// Decide whether a pairing message from content/pair.js may be trusted. Pure apart from the
// injected API calls, so it is unit-tested in Node.
import { getHealth, listJobs } from "./api.js";
import { originOf } from "./urls.js";

export const PAIR_MESSAGE_TYPE = "downloady:pair";
const MAX_TOKEN_LENGTH = 512;

/**
 * @typedef {"paired" | "already_paired" | "ignored" | "wrong_origin" | "not_downloady"
 *   | "invalid_token" | "offline"} PairOutcome
 */

/**
 * @typedef {object} PairSender
 * @property {string} [id]
 * @property {string} [origin]
 * @property {string} [url]
 */

/**
 * @param {unknown} message
 * @returns {string | null} the token when `message` is a well-formed pairing message
 */
export function tokenFromMessage(message) {
  if (!message || typeof message !== "object") return null;
  const { type, token } = /** @type {{ type?: unknown, token?: unknown }} */ (message);
  if (type !== PAIR_MESSAGE_TYPE || typeof token !== "string") return null;
  const trimmed = token.trim();
  if (!trimmed || trimmed.length > MAX_TOKEN_LENGTH || /\s/.test(trimmed)) return null;
  return trimmed;
}

/**
 * `sender.origin` (Chrome 80+, Firefox 80+), falling back to the origin of `sender.url`.
 * @param {PairSender} sender
 * @returns {string}
 */
export function senderOrigin(sender) {
  if (typeof sender.origin === "string" && sender.origin !== "null") return sender.origin;
  return typeof sender.url === "string" ? originOf(sender.url) : "";
}

/**
 * @param {unknown} message
 * @param {PairSender} sender
 * @param {{ extensionId: string, config: import("./api.js").ServerConfig }} context
 * @param {import("./api.js").RequestOptions} [options]
 * @returns {Promise<{ outcome: PairOutcome, token: string | null }>}
 */
export async function evaluatePairing(message, sender, context, options) {
  const token = tokenFromMessage(message);
  if (!token || sender.id !== context.extensionId) return { outcome: "ignored", token: null };
  const { serverUrl } = context.config;
  if (senderOrigin(sender) !== originOf(serverUrl)) return { outcome: "wrong_origin", token: null };
  if (token === context.config.token) return { outcome: "already_paired", token };
  const health = await getHealth(serverUrl, options);
  if (!health.ok) {
    const outcome = health.error === "not_downloady" ? "not_downloady" : "offline";
    return { outcome, token: null };
  }
  const jobs = await listJobs({ serverUrl, token }, 1, options);
  if (jobs.ok) return { outcome: "paired", token };
  const outcome = jobs.error === "unauthorized" ? "invalid_token" : "offline";
  return { outcome, token: null };
}
