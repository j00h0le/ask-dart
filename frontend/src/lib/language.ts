/** The UI's language, remembered in the browser. The server renders Korean. */
import { useSyncExternalStore } from "react";

import type { Language } from "./labels";

const KEY = "language";
const listeners = new Set<() => void>();
let current: Language | undefined;

export function getLanguage(): Language {
  return (current ??= saved());
}

export function setLanguage(language: Language) {
  current = language;
  try {
    localStorage.setItem(KEY, language);
  } catch {
    // storage is blocked: the choice lasts until the page is left
  }
  listeners.forEach((listener) => listener());
}

function saved(): Language {
  try {
    return localStorage.getItem(KEY) === "en" ? "en" : "ko";
  } catch {
    return "ko";
  }
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

export const useLanguage = () => useSyncExternalStore(subscribe, getLanguage, () => "ko" as const);
