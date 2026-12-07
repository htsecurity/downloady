// Background (service worker in Chrome, event page in Firefox). Stateless: every handler
// reads its configuration from chrome.storage.local.
import { createJobs } from "./lib/api.js";
import { evaluatePairing, PAIR_MESSAGE_TYPE } from "./lib/pairing.js";
import {
  DEFAULT_PRESET,
  MENU_PARENT_ID,
  PRESETS,
  menuIdFor,
  presetFromMenuId,
} from "./lib/presets.js";
import { getConfig, saveConfig } from "./lib/storage.js";
import { isHttpUrl, pickMenuUrl } from "./lib/urls.js";

const BADGE_FLASH_MS = 2500;
const BADGE = Object.freeze({
  success: Object.freeze({ text: "✓", color: "#22C55E" }),
  error: Object.freeze({ text: "!", color: "#EF4444" }),
});
const BADGE_TEXT_COLOR = "#0A0A10";
/** @type {NonNullable<chrome.contextMenus.CreateProperties["contexts"]>} */
const MENU_CONTEXTS = ["link", "video", "audio", "image", "page"];
const DOWNLOAD_COMMAND = "download-current";

/**
 * @param {string} key
 * @param {string | string[]} [substitutions]
 */
function t(key, substitutions) {
  return chrome.i18n.getMessage(key, substitutions) || key;
}

/** @param {number} ms */
function sleep(ms) {
  return new Promise((resolve) => {
    setTimeout(resolve, ms);
  });
}

/**
 * Short badge flash as feedback (the extension does not request notifications). The timer
 * runs inside the event that caused it, so no state is kept between events.
 * @param {"success" | "error"} kind
 * @param {string} title tooltip shown while the badge is visible
 */
async function flashBadge(kind, title) {
  const { text, color } = BADGE[kind];
  try {
    await chrome.action.setBadgeBackgroundColor({ color });
    if (chrome.action.setBadgeTextColor) {
      await chrome.action.setBadgeTextColor({ color: BADGE_TEXT_COLOR });
    }
    await chrome.action.setBadgeText({ text });
    await chrome.action.setTitle({ title: `Downloady: ${title}` });
    await sleep(BADGE_FLASH_MS);
    await chrome.action.setBadgeText({ text: "" });
    await chrome.action.setTitle({ title: t("extName") });
  } catch (error) {
    console.warn("Downloady: badge update failed", error);
  }
}

/**
 * @param {import("./lib/api.js").ApiErrorCode} error
 * @returns {string}
 */
function sendErrorKey(error) {
  if (error === "unauthorized") return "badgeErrorNotPaired";
  if (error === "network" || error === "timeout") return "badgeErrorOffline";
  return "badgeErrorFailed";
}

/**
 * @param {string | null | undefined} url
 * @param {import("./lib/presets.js").PresetId} preset
 */
async function sendToDownloady(url, preset) {
  if (!isHttpUrl(url)) {
    await flashBadge("error", t("badgeErrorNoUrl"));
    return;
  }
  const config = await getConfig();
  if (!config.token) {
    await flashBadge("error", t("badgeErrorNotPaired"));
    return;
  }
  const result = await createJobs(config, [url], preset);
  if (result.ok) {
    await flashBadge("success", t("badgeSent"));
    return;
  }
  console.warn("Downloady: job not created", result.error, result.status, result.detail);
  await flashBadge("error", t(sendErrorKey(result.error)));
}

/**
 * @param {chrome.contextMenus.CreateProperties} properties
 */
function createMenu(properties) {
  chrome.contextMenus.create(properties, () => {
    const error = chrome.runtime.lastError;
    if (error) console.warn("Downloady: context menu not created", error.message);
  });
}

async function createMenus() {
  await chrome.contextMenus.removeAll();
  createMenu({ id: MENU_PARENT_ID, title: t("menuParent"), contexts: MENU_CONTEXTS });
  for (const preset of PRESETS) {
    createMenu({
      id: menuIdFor(preset.id),
      parentId: MENU_PARENT_ID,
      title: t(preset.labelKey),
      contexts: MENU_CONTEXTS,
    });
  }
}

chrome.runtime.onInstalled.addListener(async () => {
  try {
    await createMenus();
  } catch (error) {
    console.error("Downloady: could not set up context menus", error);
  }
});

chrome.contextMenus.onClicked.addListener(async (info) => {
  const preset = presetFromMenuId(info.menuItemId);
  if (!preset) return;
  try {
    await sendToDownloady(pickMenuUrl(info), preset);
  } catch (error) {
    console.error("Downloady: context menu download failed", error);
  }
});

chrome.commands.onCommand.addListener(async (command, tab) => {
  if (command !== DOWNLOAD_COMMAND) return;
  try {
    // activeTab is granted by the shortcut, so the active tab's URL is readable here.
    const [active] = tab ? [tab] : await chrome.tabs.query({ active: true, currentWindow: true });
    await sendToDownloady(active?.url, DEFAULT_PRESET);
  } catch (error) {
    console.error("Downloady: shortcut download failed", error);
  }
});

/**
 * @param {unknown} message
 * @param {chrome.runtime.MessageSender} sender
 * @returns {Promise<{ outcome: import("./lib/pairing.js").PairOutcome }>}
 */
async function handlePairMessage(message, sender) {
  const config = await getConfig();
  const context = { extensionId: chrome.runtime.id, config };
  const { outcome, token } = await evaluatePairing(message, sender, context);
  if (outcome === "paired" && token) {
    await saveConfig({ token });
    void flashBadge("success", t("badgePaired")); // reply first, flash after
  } else if (outcome !== "already_paired") {
    console.warn("Downloady: pairing rejected", outcome);
  }
  return { outcome };
}

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  const type = message && typeof message === "object" ? message.type : undefined;
  if (type !== PAIR_MESSAGE_TYPE) return false;
  (async () => {
    try {
      sendResponse(await handlePairMessage(message, sender));
    } catch (error) {
      console.error("Downloady: pairing failed", error);
      sendResponse({ outcome: "offline" });
    }
  })();
  return true;
});
