import { renderToString } from "react-dom/server";
import { expect, test } from "vitest";

import { Providers } from "@/app/providers";
import { RetrievalTrace } from "@/components/retrieval-trace";
import { newTurn, type Search, type Turn } from "@/lib/ask";
import { en, ko } from "@/lib/labels";

const done = { status: "done", ms: 12.4, cached: false } as const;
const search = (number: number, query: string): Search => ({
  number,
  query,
  filters: { company: "LG화학", year: "2025" },
  widened: false,
  stages: [
    { ...done, name: "dense", detail: "bge-m3 · 1024-d", k: 100, found: 100 },
    { ...done, name: "bm25", detail: "k1 = 1.5", k: 100, found: 37 },
    { ...done, name: "fusion", detail: "RRF k = 40", k: 50, found: 50 },
    { ...done, name: "rerank", detail: "voyage/rerank-3", k: 8, found: 1 },
  ],
  passages: [
    { company: "LG화학", report: "사업보고서 (2025.12)", section: "IV. 경영진단 > 영업실적", dense: 20, bm25: null, fusion: 31, score: 0.874 },
  ],
});
const turn = (change: Partial<Turn>): Turn => ({ ...newTurn("1", "왜 줄었나?", "answer"), ...change });
const render = (shown: Turn | undefined, t = en) =>
  renderToString(
    <Providers>
      <RetrievalTrace turn={shown} t={t} />
    </Providers>,
  ).replaceAll("<!-- -->", "");

test("the newest search shows its stages, their top k, and each passage's rank at every stage", () => {
  const html = render(turn({ searches: [search(1, "older query"), search(2, "newest query")] }));

  expect(html).toContain("newest query");
  expect(html).not.toContain("older query");
  for (const text of ["Dense retrieval", "@100", "@50", "@8", "bge-m3 · 1024-d", "37", "12 ms"]) expect(html).toContain(text);
  for (const cell of ["영업실적", "20", "—", "31", "0.87"]) expect(html).toContain(`${cell}<`);
});

test("without a search it says why there is nothing to show", () => {
  expect(render(undefined)).toContain(en.trace.noQuestion);
  expect(render(turn({}))).toContain(en.trace.noneYet);
  expect(render(turn({ status: "done" }))).toContain(en.trace.answeredWithout);
  expect(render(turn({ status: "stopped" }))).toContain(en.trace.none);
});

test("without a search it lists what the agent looked up instead", () => {
  const args = { company: "삼성전자", accounts: ["영업이익"], periods: ["2025FY"] };
  const html = render(turn({ status: "done", steps: [{ id: "a", name: "get_financials", args, status: "complete" }] }), ko);

  for (const text of [ko.trace.answeredWithout, "재무제표 조회", "삼성전자 · 영업이익 · 2025FY"]) expect(html).toContain(text);
});

test("the technical terms stay in English on the Korean page", () => {
  const html = render(turn({ searches: [search(1, "q")] }), ko);

  expect(html).toContain("Reciprocal rank fusion");
  expect(html).toContain(ko.trace.passages(1));
});
