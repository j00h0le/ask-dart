import { beforeEach, expect, test, vi } from "vitest";

function storage(initial: Record<string, string> = {}) {
  const items = new Map(Object.entries(initial));
  return { getItem: (key: string) => items.get(key) ?? null, setItem: (key: string, value: string) => void items.set(key, value) };
}

beforeEach(() => {
  vi.resetModules();
  vi.unstubAllGlobals();
});

test("a new visit opens on the agent, even after an earlier visit chose the standard pipeline", async () => {
  vi.stubGlobal("localStorage", storage({ pipeline: "v1" }));
  vi.stubGlobal("sessionStorage", storage());
  const { getPipeline } = await import("./pipeline");

  expect(getPipeline()).toBe("v2");
});

test("a reload in the same tab keeps the pipeline that was chosen", async () => {
  vi.stubGlobal("localStorage", storage());
  vi.stubGlobal("sessionStorage", storage());
  (await import("./pipeline")).setPipeline("v1");
  vi.resetModules();

  expect((await import("./pipeline")).getPipeline()).toBe("v1");
});
