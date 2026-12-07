import { afterEach, beforeEach, expect, test, vi } from "vitest";

const load = () => import("@/lib/language"); // a fresh copy is a new visit

beforeEach(() => vi.resetModules());
afterEach(() => vi.unstubAllGlobals());

function stubStorage(saved: Record<string, string> = {}) {
  vi.stubGlobal("localStorage", {
    getItem: (key: string) => saved[key] ?? null,
    setItem: (key: string, value: string) => void (saved[key] = value),
  });
}

test("a first visit is in Korean, and a choice is kept for the next one", async () => {
  stubStorage();
  const first = await load();
  expect(first.getLanguage()).toBe("ko");
  first.setLanguage("en");
  expect(first.getLanguage()).toBe("en");

  vi.resetModules();
  expect((await load()).getLanguage()).toBe("en");
});

test("a saved value that is no language means Korean", async () => {
  stubStorage({ language: "toString" });
  expect((await load()).getLanguage()).toBe("ko");
});

test("a browser that blocks storage can still switch", async () => {
  const blocked = () => {
    throw new DOMException("denied", "SecurityError");
  };
  vi.stubGlobal("localStorage", { getItem: blocked, setItem: blocked });
  const { getLanguage, setLanguage } = await load();
  expect(getLanguage()).toBe("ko");
  setLanguage("en");
  expect(getLanguage()).toBe("en");
});
