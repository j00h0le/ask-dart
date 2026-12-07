import { Markdown } from "@astryxdesign/core/Markdown";
import { renderToString } from "react-dom/server";
import { expect, test } from "vitest";

import type { Source } from "@/lib/ask";
import { agentRead, citationLabel, lastOfEachRun, splitGroups } from "@/lib/citations";
import { ko } from "@/lib/labels";

const source = (id: string, kind: Source["kind"], text = ""): Source => ({
  id, kind, text, company: "삼성전자", report: "", section: "", period: null, basis: null, value: null, url: null,
});
const A = source("20260310002820#694", "passage");
const B = source("calc:1", "calc");

test.each([
  ["늘었습니다 [20260310002820#694, calc:1].", "늘었습니다 [20260310002820#694][calc:1]."],
  ["늘었습니다 [calc:1; 20260310002820#694].", "늘었습니다 [calc:1][20260310002820#694]."],
  ["늘었습니다 [calc:1].", "늘었습니다 [calc:1]."],
  ["[참고, 주의] 문장", "[참고, 주의] 문장"],
  ["[calc:1, calc:1](https://x.test)", "[calc:1, calc:1](https://x.test)"],
])("ids cited together become a citation each: %s", (markdown, expected) => {
  expect(splitGroups(markdown, [A, B])).toBe(expected);
});

test("a citation is named by its question and its place in the answer", () => {
  expect([citationLabel(1, 0), citationLabel(1, 2), citationLabel(2, 0)]).toEqual(["1a", "1c", "2a"]);
  expect([citationLabel(3, 25), citationLabel(3, 26), citationLabel(3, 52)]).toEqual(["3z", "3aa", "3ba"]);
});

const P = "[20260310002820#694]";
const C = "[calc:1]";
test.each([
  ["a source cited twice in a row", `**43.6조원**${C}입니다. 누적 기준입니다. ${C}`, `**43.6조원**입니다. 누적 기준입니다.${C}`],
  ["three times, after a space", `가 ${C}. 나 ${C}. 다 ${C}.`, `가. 나. 다${C}.`],
  ["another source in between", `가 ${C}. 나 ${P}. 다 ${C}.`, `가${C}. 나${P}. 다${C}.`],
  ["the same two sources together", `가 ${C}${P}. 나 ${P}${C}.`, `가. 나${P}${C}.`],
  ["one of two sources again", `가 ${C}${P}. 나 ${C}.`, `가${C}${P}. 나${C}.`],
  ["one source twice in one place", `가 ${C}${C}.`, `가${C}.`],
  ["bullets keep their own", `- 가 ${C}\n- 나 ${C}`, `- 가${C}\n- 나${C}`],
  ["table cells keep their own", `| 가 ${C} | 나 ${C} |`, `| 가${C} | 나${C} |`],
  ["brackets that cite nothing", `[참고] 가 [참고] ${C}`, `[참고] 가 [참고]${C}`],
  ["a list item that starts with one", `- ${C} 가`, `- ${C} 가`],
])("only the last of a source's citations in a row shows: %s", (_, markdown, expected) => {
  expect(lastOfEachRun(markdown, [A, B])).toBe(expected);
});

test("a calculation reads in words, without ids", () => {
  const text = [
    "[calc:1] 삼성전자 2025FY 영업이익률 (연결) = 13.07%",
    "formula: ratio: 영업이익 / 매출액 × 100 = 13.0696 %",
    "inputs:",
    "[20260310002820#133:r4c0] 2025FY · 영업이익 (연결) · 누적 · 43.6조원",
    "20260310002820#empt:sm | 삼성전자 | 128,881명",
    "[20260310002820#694] the numbers copied from it are in the formula",
  ].join("\n");
  expect(agentRead(source("calc:1", "calc", text), ko).split("\n\n")).toEqual([
    "삼성전자 2025FY 영업이익률 (연결) = 13.07%",
    "계산식: 영업이익 / 매출액 × 100 = 13.0696 %",
    "입력값:",
    "2025FY · 영업이익 (연결) · 누적 · 43.6조원",
    "삼성전자 | 128,881명",
    "공시 본문에서 옮긴 숫자 (계산식에 표시)",
  ]);
});

const shown = (text: string) => renderToString(<Markdown>{agentRead(source("a#1", "passage", text), ko)}</Markdown>);

test("a filing's table is a table", () => {
  const html = shown("[단위 : 백만원]\n\n| 구분 | 금액 |\n| --- | --- |\n| 매출 | 1,000 |");
  expect(html).toContain("<table");
  expect(html.replace(/<[^>]+>/g, "")).toContain("[단위 : 백만원]");
});

test.each([
  "<img src=x onerror=alert(1)>",
  "![그림](https://x.test/a.png)",
  "[링크](https://x.test)",
  "(*1) 주석 (*2) 주석",
  "10~20% 및 30~40%, __밑줄__",
  "# 제목이 아님",
])("the rest of a filing's text shows as it is written: %s", (text) => {
  const html = shown(text);
  expect(html).not.toMatch(/<(img|a|em|strong|del|h\d)\b/);
  const plain = html.replace(/<[^>]+>/g, "").replaceAll("&lt;", "<").replaceAll("&gt;", ">").replaceAll("&amp;", "&");
  expect(plain).toBe(text);
});
