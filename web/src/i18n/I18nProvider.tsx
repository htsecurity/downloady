import { useEffect, useMemo, type ReactNode } from "react";
import { I18nContext } from "./context.ts";
import { LOCALES, makeTranslate, resolveLang, type Lang } from "./translate.ts";

interface Props {
  /** settings.language; undefined while settings load. */
  setting?: string | undefined;
  /** Force a language (tests). */
  lang?: Lang;
  children: ReactNode;
}

export function I18nProvider({ setting, lang: forced, children }: Props) {
  const lang = forced ?? resolveLang(setting, navigator.language);
  const value = useMemo(() => ({ lang, locale: LOCALES[lang], t: makeTranslate(lang) }), [lang]);
  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);
  return <I18nContext value={value}>{children}</I18nContext>;
}
