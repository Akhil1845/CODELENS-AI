export type SupportedLocale = 'en' | 'es' | 'fr' | 'de' | 'hi';

export const LOCALE_LABELS: Record<SupportedLocale, string> = {
  en: 'English (en)',
  es: 'Español (es)',
  fr: 'Français (fr)',
  de: 'Deutsch (de)',
  hi: 'हिन्दी (hi)',
};

const TRANSLATIONS: Record<SupportedLocale, Record<string, string>> = {
  en: { settings_title: 'Settings', language_label: 'Interface Language' },
  es: { settings_title: 'Configuración', language_label: 'Idioma de la interfaz' },
  fr: { settings_title: 'Paramètres', language_label: 'Langue de l’interface' },
  de: { settings_title: 'Einstellungen', language_label: 'Sprache der Oberfläche' },
  hi: { settings_title: 'सेटिंग्स', language_label: 'इंटरफ़ेस भाषा' },
};

const LOCALE_KEY = 'codelens_locale';

export function getStoredLocale(): SupportedLocale {
  try {
    const val = localStorage.getItem(LOCALE_KEY) as SupportedLocale | null;
    return val && val in LOCALE_LABELS ? val : 'en';
  } catch {
    return 'en';
  }
}

export function setStoredLocale(locale: SupportedLocale): void {
  try {
    localStorage.setItem(LOCALE_KEY, locale);
  } catch {
    // Ignore storage errors
  }
}

export function t(locale: SupportedLocale, key: string): string {
  return TRANSLATIONS[locale]?.[key] ?? TRANSLATIONS.en[key] ?? key;
}
