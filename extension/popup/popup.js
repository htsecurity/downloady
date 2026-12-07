import { checkConnection, createJobs } from "../lib/api.js";
import { apiErrorMessage, applyI18n, t } from "../lib/i18n.js";
import { PRESETS } from "../lib/presets.js";
import { detectPlatform } from "../lib/sources.js";
import { getConfig } from "../lib/storage.js";
import { isHttpUrl } from "../lib/urls.js";

/** @typedef {import("../lib/api.js").Job} Job */
/** @typedef {import("../lib/api.js").ConnectionStatus} ConnectionStatus */

const POLL_MS = 1000;
const POLL_TIMEOUT_MS = 2500;
const JOB_LIMIT = 5;
const PERCENT = 100;

/** @type {Readonly<Record<ConnectionStatus["state"] | "checking", string>>} */
const STATE_KEYS = Object.freeze({
  checking: "popupStatusChecking",
  paired: "popupStatusConnected",
  offline: "popupStatusOffline",
  unpaired: "popupStatusUnpaired",
  not_downloady: "popupStatusNotDownloady",
  error: "popupStatusError",
});

/** @type {Readonly<Record<Job["status"], string>>} */
const JOB_STATUS_KEYS = Object.freeze({
  queued: "statusQueued",
  running: "statusRunning",
  completed: "statusCompleted",
  failed: "statusFailed",
  canceled: "statusCanceled",
  skipped: "statusSkipped",
});

/** Page-local view state (the popup page lives only while it is open). */
const view = { url: /** @type {string | null} */ (null), paired: false, sending: false };

/**
 * @param {string} id
 * @returns {HTMLElement}
 */
function byId(id) {
  const el = document.getElementById(id);
  if (!el) throw new Error(`missing #${id}`);
  return el;
}

/** @param {number} ms */
function sleep(ms) {
  return new Promise((resolve) => {
    setTimeout(resolve, ms);
  });
}

/** @returns {Promise<string | null>} the active tab URL (readable thanks to activeTab) */
async function activeTabUrl() {
  try {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    return tab?.url ?? null;
  } catch (error) {
    console.warn("Downloady: cannot read the active tab", error);
    return null;
  }
}

function updatePresetButtons() {
  const enabled = view.paired && !view.sending && isHttpUrl(view.url);
  for (const button of byId("presets").querySelectorAll("button")) {
    button.disabled = !enabled;
  }
}

function renderPage() {
  const valid = isHttpUrl(view.url);
  byId("no-url").classList.toggle("hidden", valid);
  byId("platform").textContent = valid && view.url ? detectPlatform(view.url).name : "";
  byId("page-url").textContent = valid && view.url ? view.url : "";
  byId("page-url").title = valid && view.url ? view.url : "";
  const presets = byId("presets");
  presets.replaceChildren(
    ...PRESETS.filter((preset) => preset.inPopup).map((preset) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = preset.id === "auto" ? "btn btn-primary" : "btn";
      button.textContent = t(preset.labelKey);
      button.addEventListener("click", () => void send(preset.id));
      return button;
    }),
  );
  updatePresetButtons();
}

/**
 * @param {Job} job
 * @returns {string}
 */
function jobStatusText(job) {
  if (job.status === "running" && job.is_collection && job.children_total > 0) {
    return `${job.children_done}/${job.children_total}`;
  }
  if (job.status === "running" && job.progress > 0) {
    return `${Math.round(job.progress * PERCENT)} %`;
  }
  return t(JOB_STATUS_KEYS[job.status] ?? "statusQueued");
}

/**
 * @param {Job} job
 * @returns {HTMLLIElement}
 */
function renderJob(job) {
  const item = document.createElement("li");
  item.className = "job";
  item.dataset.status = job.status;
  const head = document.createElement("div");
  head.className = "job-head";
  const title = document.createElement("span");
  title.className = "job-title";
  title.textContent = job.title || job.url;
  title.title = job.url;
  const status = document.createElement("span");
  status.className = "job-status";
  status.textContent = jobStatusText(job);
  head.append(title, status);
  item.append(head);
  if (job.status === "running" || job.status === "queued") {
    const value = Math.round(job.progress * PERCENT);
    const bar = document.createElement("div");
    bar.className = "progress";
    bar.setAttribute("role", "progressbar");
    bar.setAttribute("aria-valuemin", "0");
    bar.setAttribute("aria-valuemax", "100");
    bar.setAttribute("aria-valuenow", String(value));
    const fill = document.createElement("div");
    fill.className = "progress-bar";
    fill.style.width = `${value}%`;
    bar.append(fill);
    item.append(bar);
  }
  return item;
}

/** @param {ConnectionStatus | null} status */
function renderStatus(status) {
  const state = status?.state ?? "checking";
  byId("status").dataset.state = state;
  byId("status-text").textContent = t(STATE_KEYS[state]);
  byId("version").textContent = status?.version ? `v${status.version}` : "";
  view.paired = state === "paired";
  const offline = state === "offline" || state === "not_downloady" || state === "error";
  byId("offline-panel").classList.toggle("hidden", !offline);
  byId("offline-body").textContent = t(
    state === "not_downloady" ? "popupNotDownloadyBody" : "popupOfflineBody",
  );
  byId("unpaired-panel").classList.toggle("hidden", state !== "unpaired");
  byId("page-section").classList.toggle("hidden", offline || state === "unpaired");
  byId("jobs-section").classList.toggle("hidden", !view.paired);
  const jobs = status?.jobs ?? [];
  byId("no-jobs").classList.toggle("hidden", jobs.length > 0);
  byId("jobs").replaceChildren(...jobs.map(renderJob));
  updatePresetButtons();
}

async function refresh() {
  const config = await getConfig();
  const status = await checkConnection(config, JOB_LIMIT, { timeoutMs: POLL_TIMEOUT_MS });
  renderStatus(status);
}

async function pollForever() {
  for (;;) {
    try {
      await refresh();
    } catch (error) {
      console.error("Downloady: refresh failed", error);
    }
    await sleep(POLL_MS);
  }
}

/**
 * @param {string} message
 * @param {"success" | "error"} tone
 */
function showResult(message, tone) {
  const result = byId("send-result");
  result.textContent = message;
  result.dataset.tone = tone;
}

/** @param {import("../lib/presets.js").PresetId} preset */
async function send(preset) {
  if (!view.url || !isHttpUrl(view.url) || view.sending) return;
  view.sending = true;
  updatePresetButtons();
  try {
    const result = await createJobs(await getConfig(), [view.url], preset);
    if (result.ok) showResult(t("popupQueued"), "success");
    else showResult(t("popupSendFailed", apiErrorMessage(result.error)), "error");
    await refresh();
  } catch (error) {
    console.error("Downloady: send failed", error);
    showResult(t("popupSendFailed", String(error)), "error");
  } finally {
    view.sending = false;
    updatePresetButtons();
  }
}

async function openServer() {
  const { serverUrl } = await getConfig();
  await chrome.tabs.create({ url: `${serverUrl}/` });
  window.close();
}

async function openOptions() {
  await chrome.runtime.openOptionsPage();
  window.close();
}

/**
 * @param {string} id
 * @param {() => Promise<void>} action
 */
function onClick(id, action) {
  byId(id).addEventListener("click", async () => {
    try {
      await action();
    } catch (error) {
      console.error(`Downloady: #${id} action failed`, error);
    }
  });
}

async function init() {
  applyI18n(document);
  onClick("open-options", openOptions);
  onClick("offline-options", openOptions);
  onClick("unpaired-options", openOptions);
  onClick("connect", openServer);
  onClick("open-app", openServer);
  onClick("retry", refresh);
  view.url = await activeTabUrl();
  renderPage();
  renderStatus(null);
  await pollForever();
}

void init();
