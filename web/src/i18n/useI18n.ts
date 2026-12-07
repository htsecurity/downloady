import { useContext } from "react";
import { I18nContext, type I18nValue } from "./context.ts";

export function useI18n(): I18nValue {
  return useContext(I18nContext);
}
