/** A choice remembered in the browser. The server renders `fallback`. */
import { useSyncExternalStore } from "react";

export function savedChoice<T extends string>(key: string, values: readonly T[], fallback: T) {
  const listeners = new Set<() => void>();
  let current: T | undefined;

  function read(): T {
    try {
      const value = localStorage.getItem(key);
      return values.find((v) => v === value) ?? fallback;
    } catch {
      return fallback;
    }
  }

  const get = (): T => (current ??= read());

  function set(value: T) {
    current = value;
    try {
      localStorage.setItem(key, value);
    } catch {
      // storage is blocked: the choice lasts until the page is left
    }
    listeners.forEach((listener) => listener());
  }

  function subscribe(listener: () => void) {
    listeners.add(listener);
    return () => void listeners.delete(listener);
  }

  return { get, set, use: () => useSyncExternalStore(subscribe, get, () => fallback) };
}
