import { esCO } from "./es-CO";
import type { TranslationDictionary } from "./types";

export type SupportedLocale = "es-CO";

const LOCALE_REGISTRY: Record<SupportedLocale, TranslationDictionary> = {
  "es-CO": esCO
};

export function getTranslations(locale: SupportedLocale = "es-CO"): TranslationDictionary {
  return LOCALE_REGISTRY[locale];
}
