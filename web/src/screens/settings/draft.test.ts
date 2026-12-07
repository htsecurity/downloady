import { SettingsSchema } from "../../api/schemas.ts";
import { sampleSettings } from "../../test/fixtures/samples.ts";
import { applyPatch, hasErrors, parseLangs, sameSettings, validateDraft } from "./draft.ts";

const base = SettingsSchema.parse(sampleSettings);

test("applyPatch merges templates without mutating the base", () => {
  const next = applyPatch(base, { concurrency: 5, templates: { ...base.templates, file: "Other" } });
  expect(next.concurrency).toBe(5);
  expect(next.templates.file).toBe("Other");
  expect(base.templates.file).toBe("Files");
  expect(sameSettings(base, applyPatch(base, {}))).toBe(true);
});

test.each([
  ["es, en", ["es", "en"]],
  ["pt-BR  zh-Hans", ["pt-BR", "zh-Hans"]],
  ["", []],
  ["Spanish", null],
  [Array.from({ length: 11 }, () => "es").join(","), null],
])("parseLangs(%s)", (text, expected) => {
  expect(parseLangs(text)).toEqual(expected);
});

test("validateDraft flags empty folder, bad langs and bad templates", () => {
  const draft = applyPatch(base, { download_dir: " ", templates: { ...base.templates, video: "/abs" } });
  const errors = validateDraft(draft, "nope!");
  expect(errors.download_dir).toBe("settings.folder.empty");
  expect(errors.subtitle_langs).toBe("settings.extras.langsInvalid");
  expect(errors.templates.video).toBe("template.absolute");
  expect(hasErrors(errors)).toBe(true);
  expect(hasErrors(validateDraft(base, null))).toBe(false);
});
