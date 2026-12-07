// Test helpers: a recording fake `fetch`.

/**
 * @typedef {{ url: string, init: RequestInit }} RecordedCall
 * @typedef {(url: string, init: RequestInit) => Response | Promise<Response>} Handler
 */

/**
 * @param {Handler} handler
 * @returns {{ fetchImpl: typeof fetch, calls: RecordedCall[] }}
 */
export function fakeFetch(handler) {
  /** @type {RecordedCall[]} */
  const calls = [];
  /** @type {typeof fetch} */
  const fetchImpl = async (input, init = {}) => {
    const url = String(input);
    calls.push({ url, init });
    return handler(url, init);
  };
  return { fetchImpl, calls };
}

/**
 * @param {number} status
 * @param {unknown} body
 */
export function json(status, body) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** A fetch that only settles when its signal aborts (to exercise timeouts). */
export const hangingFetch = /** @type {typeof fetch} */ (
  (_input, init = {}) =>
    new Promise((_resolve, reject) => {
      init.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
    })
);

export const SERVER = "http://127.0.0.1:9797";
export const TOKEN = "tok_abcdefghijklmnopqrstuvwxyz0123456789";

/** @param {Partial<Record<string, unknown>>} [overrides] */
export function job(overrides = {}) {
  return {
    id: "job1",
    url: "https://archive.org/details/synthetic-item",
    platform: "archive",
    preset: "auto",
    status: "running",
    phase: "downloading",
    title: "Synthetic Test Clip",
    progress: 0.5,
    error_code: null,
    is_collection: false,
    children_total: 0,
    children_done: 0,
    ...overrides,
  };
}
