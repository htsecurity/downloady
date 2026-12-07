import { checkConnection } from "../lib/api.js";
import { applyI18n, t } from "../lib/i18n.js";
import { getConfig, saveConfig } from "../lib/storage.js";
import { normalizeServerUrl } from "../lib/urls.js";

/** @typedef {import("../lib/api.js").ConnectionStatus} ConnectionStatus */

/**
 * @param {string} id
 * @returns {HTMLElement}
 */
function byId(id) {
  const el = document.getElementById(id);
  if (!el) throw new Error(`missing #${id}`);
  return el;
}

/**
 * @param {string} id
 * @returns {HTMLInputElement}
 */
function inputById(id) {
  const el = byId(id);
  if (!(el instanceof HTMLInputElement)) throw new Error(`#${id} is not an input`);
  return el;
}

/**
 * @param {string} message
 * @param {"success" | "error" | "info"} tone
 */
function showResult(message, tone) {
  const result = byId("result");
  result.textContent = message;
  result.dataset.tone = tone;
}

/** @returns {{ serverUrl: string, token: string } | null} the form values, or null if invalid */
function readForm() {
  const urlInput = inputById("server-url");
  const serverUrl = normalizeServerUrl(urlInput.value);
  urlInput.setAttribute("aria-invalid", serverUrl ? "false" : "true");
  if (!serverUrl) {
    showResult(t("optionsInvalidUrl"), "error");
    urlInput.focus();
    return null;
  }
  return { serverUrl, token: inputById("token").value.trim() };
}

/**
 * @param {ConnectionStatus} status
 * @returns {[string, "success" | "error"]}
 */
function describeStatus(status) {
  switch (status.state) {
    case "paired":
      return [t("optionsResultPaired", status.version), "success"];
    case "unpaired":
      return [t("optionsResultUnpaired"), "error"];
    case "offline":
      return [t("optionsResultOffline"), "error"];
    case "not_downloady":
      return [t("optionsResultNotDownloady"), "error"];
    default:
      return [t("optionsResultError", status.detail), "error"];
  }
}

async function save() {
  const values = readForm();
  if (!values) return;
  const saved = await saveConfig(values);
  inputById("server-url").value = saved.serverUrl;
  showResult(t("optionsSaved"), "success");
}

async function test() {
  const values = readForm();
  if (!values) return;
  const button = /** @type {HTMLButtonElement} */ (byId("test"));
  button.disabled = true;
  showResult(t("optionsTesting"), "info");
  try {
    const [message, tone] = describeStatus(await checkConnection(values, 1));
    showResult(message, tone);
  } finally {
    button.disabled = false;
  }
}

function toggleToken() {
  const input = inputById("token");
  const button = byId("toggle-token");
  const show = input.type === "password";
  input.type = show ? "text" : "password";
  button.textContent = t(show ? "optionsHide" : "optionsShow");
  button.setAttribute("aria-pressed", String(show));
}

async function openApp() {
  const values = readForm();
  if (!values) return;
  await chrome.tabs.create({ url: `${values.serverUrl}/` });
}

/**
 * @param {() => Promise<void>} action
 * @returns {() => Promise<void>}
 */
function guarded(action) {
  return async () => {
    try {
      await action();
    } catch (error) {
      console.error("Downloady: options action failed", error);
      showResult(t("optionsResultError", String(error)), "error");
    }
  };
}

async function init() {
  applyI18n(document);
  const config = await getConfig();
  inputById("server-url").value = config.serverUrl;
  inputById("token").value = config.token;
  const runSave = guarded(save);
  byId("form").addEventListener("submit", (event) => {
    event.preventDefault();
    void runSave();
  });
  byId("test").addEventListener("click", guarded(test));
  byId("toggle-token").addEventListener("click", toggleToken);
  byId("open-app").addEventListener("click", guarded(openApp));
  // Pairing from the Downloady tab can happen while this page is open.
  chrome.storage.onChanged.addListener((changes, area) => {
    const token = changes.token?.newValue;
    const input = inputById("token");
    if (area === "local" && typeof token === "string" && document.activeElement !== input) {
      input.value = token;
    }
  });
}

void init();
