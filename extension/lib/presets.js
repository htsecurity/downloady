// The presets the extension offers. Values match `Preset` in src/downloady/models.py.

/** @typedef {"auto" | "video_best" | "video_compat" | "audio_best" | "audio_mp3"} PresetId */
/** @typedef {{ id: PresetId, labelKey: string, inPopup: boolean }} PresetDef */

/** @type {ReadonlyArray<Readonly<PresetDef>>} */
export const PRESETS = Object.freeze([
  Object.freeze({ id: "auto", labelKey: "presetAuto", inPopup: true }),
  Object.freeze({ id: "video_best", labelKey: "presetVideoBest", inPopup: true }),
  Object.freeze({ id: "video_compat", labelKey: "presetVideoCompat", inPopup: false }),
  Object.freeze({ id: "audio_best", labelKey: "presetAudioBest", inPopup: true }),
  Object.freeze({ id: "audio_mp3", labelKey: "presetAudioMp3", inPopup: true }),
]);

/** @type {PresetId} */
export const DEFAULT_PRESET = "auto";

export const MENU_PARENT_ID = "downloady";
const MENU_PREFIX = "downloady:";

/**
 * @param {string} value
 * @returns {value is PresetId}
 */
export function isPresetId(value) {
  return PRESETS.some((preset) => preset.id === value);
}

/** @param {PresetId} preset */
export function menuIdFor(preset) {
  return `${MENU_PREFIX}${preset}`;
}

/**
 * @param {string | number} menuItemId
 * @returns {PresetId | null}
 */
export function presetFromMenuId(menuItemId) {
  const id = String(menuItemId);
  if (!id.startsWith(MENU_PREFIX)) return null;
  const preset = id.slice(MENU_PREFIX.length);
  return isPresetId(preset) ? preset : null;
}
