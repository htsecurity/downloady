// Minimal client for the local Downloady HTTP API (docs/api.md). Pure: no chrome.* access,
// `fetch` is injectable so the module can be tested in Node.

export const DEFAULT_TIMEOUT_MS = 8000;
export const TOKEN_HEADER = "X-Downloady-Token";
const HTTP_UNAUTHORIZED = 401;

/**
 * @typedef {"network" | "timeout" | "unauthorized" | "not_downloady" | "http" | "bad_response"}
 *   ApiErrorCode
 */

/** @typedef {{ ok: false, error: ApiErrorCode, status: number, detail: string }} ApiFailure */

/**
 * @template T
 * @typedef {{ ok: true, data: T } | ApiFailure} ApiResult
 */

/** @typedef {{ app: string, version: string }} Health */

/**
 * Subset of `Job` (src/downloady/models.py) that the extension shows.
 * @typedef {object} Job
 * @property {string} id
 * @property {string} url
 * @property {string} platform
 * @property {string} preset
 * @property {"queued" | "running" | "completed" | "failed" | "canceled" | "skipped"} status
 * @property {string | null} phase
 * @property {string | null} title
 * @property {number} progress
 * @property {string | null} error_code
 * @property {boolean} is_collection
 * @property {number} children_total
 * @property {number} children_done
 */

/** @typedef {{ items: Job[], total: number }} JobList */
/** @typedef {{ serverUrl: string, token: string }} ServerConfig */
/** @typedef {{ fetchImpl?: typeof fetch, timeoutMs?: number }} RequestOptions */

/**
 * @param {ApiErrorCode} error
 * @param {number} status
 * @param {string} detail
 * @returns {ApiFailure}
 */
function failure(error, status, detail) {
  return { ok: false, error, status, detail };
}

/**
 * @param {unknown} body
 * @returns {string}
 */
function detailOf(body) {
  if (body && typeof body === "object" && "detail" in body) {
    const { detail } = /** @type {{ detail: unknown }} */ (body);
    return typeof detail === "string" ? detail : JSON.stringify(detail);
  }
  return "";
}

/**
 * @param {Response} response
 * @returns {Promise<unknown>}
 */
async function readJson(response) {
  try {
    return await response.json();
  } catch {
    return undefined;
  }
}

/**
 * @param {string} serverUrl
 * @param {string} path
 * @param {RequestInit} init
 * @param {RequestOptions} [options]
 * @returns {Promise<ApiResult<unknown>>}
 */
export async function request(serverUrl, path, init, options = {}) {
  const fetchImpl = options.fetchImpl ?? globalThis.fetch;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), options.timeoutMs ?? DEFAULT_TIMEOUT_MS);
  try {
    const response = await fetchImpl(`${serverUrl}${path}`, { ...init, signal: controller.signal });
    const body = await readJson(response);
    if (response.status === HTTP_UNAUTHORIZED) {
      return failure("unauthorized", response.status, detailOf(body) || "invalid_token");
    }
    if (!response.ok) return failure("http", response.status, detailOf(body));
    if (body === undefined) return failure("bad_response", response.status, "invalid JSON");
    return { ok: true, data: body };
  } catch (error) {
    if (controller.signal.aborted) return failure("timeout", 0, "timeout");
    return failure("network", 0, error instanceof Error ? error.message : String(error));
  } finally {
    clearTimeout(timer);
  }
}

/**
 * @param {string} token
 * @returns {Record<string, string>}
 */
function authHeaders(token) {
  return { Accept: "application/json", [TOKEN_HEADER]: token };
}

/**
 * @param {unknown} data
 * @returns {data is JobList}
 */
function isJobList(data) {
  if (!data || typeof data !== "object") return false;
  const { items, total } = /** @type {{ items?: unknown, total?: unknown }} */ (data);
  return Array.isArray(items) && typeof total === "number";
}

/**
 * GET /api/health. Fails with `not_downloady` when something else answers on that port.
 * @param {string} serverUrl
 * @param {RequestOptions} [options]
 * @returns {Promise<ApiResult<Health>>}
 */
export async function getHealth(serverUrl, options) {
  const init = { method: "GET", headers: { Accept: "application/json" } };
  const result = await request(serverUrl, "/api/health", init, options);
  if (!result.ok) return result;
  const data = /** @type {{ app?: unknown, version?: unknown }} */ (result.data);
  if (!data || data.app !== "downloady") return failure("not_downloady", 200, "not Downloady");
  return { ok: true, data: { app: "downloady", version: String(data.version ?? "") } };
}

/**
 * GET /api/jobs?limit=n (top-level jobs, newest first). Also the token check.
 * @param {ServerConfig} config
 * @param {number} limit
 * @param {RequestOptions} [options]
 * @returns {Promise<ApiResult<JobList>>}
 */
export async function listJobs(config, limit, options) {
  const init = { method: "GET", headers: authHeaders(config.token) };
  const path = `/api/jobs?limit=${encodeURIComponent(String(limit))}`;
  const result = await request(config.serverUrl, path, init, options);
  if (!result.ok) return result;
  if (!isJobList(result.data)) return failure("bad_response", 200, "unexpected job list");
  return { ok: true, data: result.data };
}

/**
 * POST /api/jobs.
 * @param {ServerConfig} config
 * @param {string[]} urls
 * @param {import("./presets.js").PresetId} preset
 * @param {RequestOptions} [options]
 * @returns {Promise<ApiResult<JobList>>}
 */
export async function createJobs(config, urls, preset, options) {
  const init = {
    method: "POST",
    headers: { ...authHeaders(config.token), "Content-Type": "application/json" },
    body: JSON.stringify({ urls, preset }),
  };
  const result = await request(config.serverUrl, "/api/jobs", init, options);
  if (!result.ok) return result;
  if (!isJobList(result.data)) return failure("bad_response", 201, "unexpected job list");
  return { ok: true, data: result.data };
}

/**
 * @typedef {object} ConnectionStatus
 * @property {"offline" | "not_downloady" | "unpaired" | "paired" | "error"} state
 * @property {Job[]} jobs
 * @property {string} version server version ("" when unknown)
 * @property {string} detail
 */

/**
 * Health first, then a token check that also returns the most recent jobs.
 * @param {ServerConfig} config
 * @param {number} jobLimit
 * @param {RequestOptions} [options]
 * @returns {Promise<ConnectionStatus>}
 */
export async function checkConnection(config, jobLimit, options) {
  const health = await getHealth(config.serverUrl, options);
  if (!health.ok) {
    const state = health.error === "not_downloady" ? "not_downloady" : "offline";
    return { state, jobs: [], version: "", detail: health.detail };
  }
  const { version } = health.data;
  if (!config.token) return { state: "unpaired", jobs: [], version, detail: "no token" };
  const jobs = await listJobs(config, jobLimit, options);
  if (jobs.ok) return { state: "paired", jobs: jobs.data.items, version, detail: "" };
  if (jobs.error === "unauthorized") {
    return { state: "unpaired", jobs: [], version, detail: jobs.detail };
  }
  return { state: "error", jobs: [], version, detail: jobs.detail || jobs.error };
}
