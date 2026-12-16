import { afterEach, beforeEach, expect, test, vi } from "vitest";

const load = () => import("@/lib/theme-mode"); // a fresh copy is a new visit

beforeEach(() => vi.resetModules());
afterEach(() => vi.unstubAllGlobals());

function stubStorage(saved: Record<string, string> = {}) {
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => saved[key] ?? null,
    setItem: (key: string, value: string) => void (saved[key] = value),
  });
}

test("a first visit follows the computer's setting, and a choice is kept for the next one", async () => {
  stubStorage();
  const first = await load();
  expect(first.getThemeMode()).toBe("system");
  first.setThemeMode("dark");

  vi.resetModules();
  expect((await load()).getThemeMode()).toBe("dark");
});

test("a saved value that is no mode follows the computer", async () => {
  stubStorage({ "theme-mode": "purple" });
  expect((await load()).getThemeMode()).toBe("system");
});

test.each([
  ["system", false, "light", "dark"],
  ["system", true, "dark", "light"],
  ["light", true, "light", "dark"],
  ["dark", false, "dark", "light"],
] as const)("%s mode on a computer set to dark=%s shows %s and switches to %s", async (mode, systemIsDark, shown, next) => {
  const { shownMode, otherMode } = await load();
  expect(shownMode(mode, systemIsDark)).toBe(shown);
  expect(otherMode(mode, systemIsDark)).toBe(next);
});
