import type { Settings } from "../../api/schemas.ts";
import type { MessageKey } from "../../i18n/es.ts";
import { validateTemplate } from "../../lib/templates.ts";

export type SettingsPatch = Partial<Settings>;
export type UpdateDraft = (patch: SettingsPatch) => void;

const LANG_RE = /^[a-z]{2,3}(-[A-Za-z0-9]{2,8})?$/;
export const MAX_SUBTITLE_LANGS = 10;

export function applyPatch(base: Settings, patch: SettingsPatch): Settings {
  return { ...base, ...patch, templates: { ...base.templates, ...patch.templates } };
}

export function sameSettings(a: Settings, b: Settings): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

/** "es, en ,pt-BR" -> ["es","en","pt-BR"], or null when invalid. */
export function parseLangs(text: string): string[] | null {
  const langs = text
    .split(/[\s,]+/)
    .map((lang) => lang.trim())
    .filter(Boolean);
  if (langs.length > MAX_SUBTITLE_LANGS) return null;
  return langs.every((lang) => LANG_RE.test(lang)) ? langs : null;
}

export interface DraftErrors {
  download_dir?: MessageKey;
  subtitle_langs?: MessageKey;
  templates: Partial<Record<keyof Settings["templates"], MessageKey>>;
}

export function validateDraft(draft: Settings, langsText: string | null): DraftErrors {
  const errors: DraftErrors = { templates: {} };
  if (!draft.download_dir.trim()) errors.download_dir = "settings.folder.empty";
  if (langsText !== null && parseLangs(langsText) === null) errors.subtitle_langs = "settings.extras.langsInvalid";
  for (const key of Object.keys(draft.templates) as (keyof Settings["templates"])[]) {
    const error = validateTemplate(draft.templates[key]);
    if (error) errors.templates[key] = `template.${error}`;
  }
  return errors;
}

export function hasErrors(errors: DraftErrors): boolean {
  return Boolean(errors.download_dir ?? errors.subtitle_langs) || Object.keys(errors.templates).length > 0;
}
