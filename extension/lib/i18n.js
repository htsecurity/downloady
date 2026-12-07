// Thin wrapper around chrome.i18n for extension pages.

/**
 * @param {string} key
 * @param {string | string[]} [substitutions]
 * @returns {string}
 */
export function t(key, substitutions) {
  return chrome.i18n.getMessage(key, substitutions) || key;
}

/**
 * Fill every `[data-i18n]` (text), `[data-i18n-title]`, `[data-i18n-aria-label]` and
 * `[data-i18n-placeholder]` element under `root`.
 * @param {ParentNode} root
 */
export function applyI18n(root) {
  for (const el of root.querySelectorAll("[data-i18n]")) {
    el.textContent = t(el.getAttribute("data-i18n") ?? "");
  }
  for (const attr of ["title", "aria-label", "placeholder"]) {
    for (const el of root.querySelectorAll(`[data-i18n-${attr}]`)) {
      el.setAttribute(attr, t(el.getAttribute(`data-i18n-${attr}`) ?? ""));
    }
  }
  document.documentElement.lang = t("langCode");
}

/** @type {Readonly<Record<import("./api.js").ApiErrorCode, string>>} */
const API_ERROR_KEYS = Object.freeze({
  network: "apiErrorNetwork",
  timeout: "apiErrorTimeout",
  unauthorized: "apiErrorUnauthorized",
  not_downloady: "apiErrorNotDownloady",
  http: "apiErrorHttp",
  bad_response: "apiErrorBadResponse",
});

/**
 * @param {import("./api.js").ApiErrorCode} code
 * @returns {string}
 */
export function apiErrorMessage(code) {
  return t(API_ERROR_KEYS[code]);
}
