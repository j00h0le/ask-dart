import { afterEach, expect, test, vi } from "vitest";

import { byCompany, fetchFilings, shortName, type Filing } from "@/lib/filings";

const filing = (company: string, report: string): Filing => ({ company, report, date: "2026-03-10", url: "https://x.test" });

afterEach(() => vi.unstubAllGlobals());

test("filings are grouped by company, in the order they came", () => {
  const [a, b, c] = [filing("삼성전자", "1"), filing("삼성전자", "2"), filing("카카오", "3")];

  expect(byCompany([a, b, c])).toEqual([
    ["삼성전자", [a, b]],
    ["카카오", [c]],
  ]);
});

test.each([
  ["사업보고서 (2025.12)", "사업보고서 (2025.12)"],
  ["주요사항보고서(자기주식취득결정)", "자기주식취득결정"],
  ["[기재정정]주요사항보고서(회사합병결정)", "[기재정정] 회사합병결정"],
  ["[기재정정]사업보고서 (2025.12)", "[기재정정] 사업보고서 (2025.12)"],
])("an event filing goes by its event: %s", (report, expected) => {
  expect(shortName(report)).toBe(expected);
});

test("a refused or unreachable list is null, not an exception", async () => {
  vi.stubGlobal("fetch", async () => new Response("", { status: 500 }));
  expect(await fetchFilings()).toBeNull();

  vi.stubGlobal("fetch", async () => Promise.reject(new TypeError("failed")));
  expect(await fetchFilings()).toBeNull();
});
