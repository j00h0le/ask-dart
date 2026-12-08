import { renderToString } from "react-dom/server";
import { expect, test } from "vitest";

import { Answer } from "@/components/answer";
import type { Final } from "@/lib/ask";

const result = { answer: "매출은 300조원입니다.", sources: [] as Final["sources"] } as Final;

test("an answer being typed starts empty; a finished one is whole", () => {
  expect(renderToString(<Answer result={result} turn={1} isTyping onTyped={() => {}} />)).not.toContain("300조원");
  expect(renderToString(<Answer result={result} turn={1} isTyping={false} onTyped={() => {}} />)).toContain("300조원");
});

test("a citation shows its question's number and opens by name", () => {
  const source = { id: "f1", kind: "figure", company: "삼성전자", report: "사업보고서 (2025.12)", section: "영업이익" };
  const cited = { answer: "43.6조원[f1]입니다. 누적입니다. [f1]", sources: [source] } as Final;
  const html = renderToString(<Answer result={cited} turn={2} isTyping={false} onTyped={() => {}} />);

  expect(html.match(/<button/g)).toHaveLength(1);
  expect(html).toContain(">2a</button>");
  expect(html).toContain('aria-label="2a: 삼성전자 · 사업보고서 (2025.12) · 영업이익"');
});
