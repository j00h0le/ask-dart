import { expect, test } from "vitest";

import type { Final } from "@/lib/ask";
import { describeStep, en, endedEarly, ko } from "@/lib/labels";

test.each([
  ["search_filings", { query: "영업이익 증감 원인", company: "삼성전자", year: 2025 }, "공시 검색", "영업이익 증감 원인 · 삼성전자 · 2025"],
  ["read_section", { filing: "20260310000001", section: "IV. 이사의 경영진단" }, "본문 읽기", "IV. 이사의 경영진단"],
  ["read_section", { filing: "20260310000001", section: "" }, "본문 읽기", "목차"],
  ["get_financials", { company: "LG화학", accounts: ["매출액", "영업이익"], periods: ["2025FY"] }, "재무제표 조회", "LG화학 · 매출액, 영업이익 · 2025FY"],
  ["calculate_metric", { metric: "operating_margin", company: "LG화학", period: "2025FY" }, "계산", "영업이익률 · LG화학 · 2025FY"],
])("a step says what was looked for (%s)", (name, args, label, target) => {
  expect(describeStep({ name, args }, ko)).toEqual({ name: label, target });
});

test("a calculation never shows source ids", () => {
  const target = (expression: string) => describeStep({ name: "calculate_metric", args: { expression } }, en).target;
  expect(target("(1,200[a#1] - 1,000[a#1]) / 1,000[a#1]")).toBe("(1,200 - 1,000) / 1,000");
  expect(target("[fin:1:x] - [fin:2:x]")).toBeUndefined();
});

test("each of v1's stages has its name in both languages", () => {
  const names = ["understand", "search", "write", "check"];
  expect(names.map((name) => describeStep({ name, args: {} }, ko).name)).toEqual(["질문 이해", "검색", "답변 작성", "근거 확인"]);
  expect(names.map((name) => describeStep({ name, args: {} }, en).name)).toEqual([
    "Understand the question",
    "Search",
    "Write the answer",
    "Check the claims",
  ]);
});

test("a tool this UI doesn't know shows by its own name", () => {
  expect(describeStep({ name: "new_tool", args: { x: 1 } }, ko)).toEqual({ name: "new_tool", target: undefined });
});

test.each([
  [null, false],
  ["steps", true],
  ["spend", true],
  ["time", true],
  ["max_tokens", false],
])("only a limit counts as ending the research early (%s)", (stop, early) => {
  expect(endedEarly({ stop } as Final)).toBe(early);
});

test("a cost under a cent doesn't look free", () => {
  expect(ko.spent(3.94, 0.0042)).toBe("3.9초 · $0.004");
  expect(en.spent(19.6, 0.051)).toBe("19.6 s · $0.05");
  expect(en.spent(1.8, 0.0002)).toBe("1.8 s · <$0.001");
  expect(en.spent(0.1, 0)).toBe("0.1 s · $0");
});
