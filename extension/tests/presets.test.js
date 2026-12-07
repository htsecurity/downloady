import assert from "node:assert/strict";
import { test } from "node:test";

import { PRESETS, isPresetId, menuIdFor, presetFromMenuId } from "../lib/presets.js";

test("preset ids match the server's Preset enum", () => {
  assert.deepEqual(
    PRESETS.map((preset) => preset.id),
    ["auto", "video_best", "video_compat", "audio_best", "audio_mp3"],
  );
});

test("the popup offers Automático, Vídeo, Audio original and MP3", () => {
  assert.deepEqual(
    PRESETS.filter((preset) => preset.inPopup).map((preset) => preset.id),
    ["auto", "video_best", "audio_best", "audio_mp3"],
  );
});

test("menu ids round-trip to presets", () => {
  for (const preset of PRESETS) {
    assert.equal(presetFromMenuId(menuIdFor(preset.id)), preset.id);
  }
});

test("unknown menu ids map to null", () => {
  assert.equal(presetFromMenuId("downloady"), null);
  assert.equal(presetFromMenuId("downloady:raw_ytdlp"), null);
  assert.equal(presetFromMenuId("other:auto"), null);
  assert.equal(presetFromMenuId(7), null);
  assert.equal(isPresetId("bestvideo+bestaudio"), false);
});
