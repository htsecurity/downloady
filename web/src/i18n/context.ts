import { createContext } from "react";
import { LOCALES, makeTranslate, type Lang, type Translate } from "./translate.ts";

export interface I18nValue {
  lang: Lang;
  locale: string;
  t: Translate;
}

export const I18nContext = createContext<I18nValue>({
  lang: "es",
  locale: LOCALES.es,
  t: makeTranslate("es"),
});
