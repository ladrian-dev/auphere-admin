import * as SecureStore from "expo-secure-store";
import { useSyncExternalStore } from "react";

/**
 * What the person chooses for this phone in Ajustes (spec 087, R10.3): the
 * appearance — the phone's own, light or dark — and the language — the
 * phone's own, Spanish or English. Kept on the phone (the secure store the
 * session already uses), read once at start. The appearance is the app's
 * own (`useTheme()` reads it): Android's night mode is never touched — doing
 * so repainted the native views on their own clock, a dim, half-changed screen
 * for 0.6 s (owner, 2026-12-01: «choque»). The language goes through
 * `useLocale()`.
 *
 * A change of appearance is one atomic repaint, softened by `ThemeFade`.
 */
export type AppearancePref = "system" | "light" | "dark";
export type LanguagePref = "system" | "es" | "en";
export type Preferences = { appearance: AppearancePref; language: LanguagePref };

const KEY = { appearance: "pref.appearance", language: "pref.language" } as const;
const APPEARANCES: readonly AppearancePref[] = ["system", "light", "dark"];
const LANGUAGES: readonly LanguagePref[] = ["system", "es", "en"];

let state: Preferences = { appearance: "system", language: "system" };
const listeners = new Set<() => void>();

function emit(next: Preferences) {
  state = next;
  for (const l of listeners) l();
}

/** Reads what was chosen before (nothing chosen: the phone's own). Never throws. */
export async function loadPreferences(): Promise<void> {
  const [a, l] = await Promise.all([
    SecureStore.getItemAsync(KEY.appearance).catch(() => null),
    SecureStore.getItemAsync(KEY.language).catch(() => null),
  ]);
  const appearance = APPEARANCES.includes(a as AppearancePref) ? (a as AppearancePref) : "system";
  const language = LANGUAGES.includes(l as LanguagePref) ? (l as LanguagePref) : "system";
  emit({ ...state, appearance, language });
}

export function setAppearance(p: AppearancePref): void {
  emit({ ...state, appearance: p });
  void SecureStore.setItemAsync(KEY.appearance, p).catch(() => undefined);
}

export function setLanguage(p: LanguagePref): void {
  emit({ ...state, language: p });
  void SecureStore.setItemAsync(KEY.language, p).catch(() => undefined);
}

function subscribe(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function usePreferences(): Preferences {
  return useSyncExternalStore(subscribe, () => state, () => state);
}

/** For tests: back to the phone's own, without touching the store. */
export function resetPreferences(): void {
  emit({ appearance: "system", language: "system" });
}
