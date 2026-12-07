import { en } from "./en.ts";
import { es, type MessageKey, type Messages } from "./es.ts";

export type Lang = "es" | "en";
export type Vars = Record<string, string | number>;
export type Translate = (key: MessageKey, vars?: Vars) => string;

const DICTIONARIES: Record<Lang, Messages> = { es, en };

export const LOCALES: Record<Lang, string> = { es: "es-ES", en: "en-GB" };

/** settings.language ("auto" | "es" | "en") + navigator.language -> UI language. */
export function resolveLang(setting: string | undefined, navigatorLang: string): Lang {
  if (setting === "es" || setting === "en") return setting;
  return navigatorLang.toLowerCase().startsWith("es") ? "es" : "en";
}

export function interpolate(template: string, vars?: Vars): string {
  if (!vars) return template;
  return template.replace(/\{(\w+)\}/g, (match, name: string) =>
    name in vars ? String(vars[name]) : match,
  );
}

export function makeTranslate(lang: Lang): Translate {
  const dict = DICTIONARIES[lang];
  return (key, vars) => interpolate(dict[key], vars);
}

export function hasKey(key: string): key is MessageKey {
  return key in es;
}
