import { renderToString } from "react-dom/server";
import { expect, test } from "vitest";

import { Answer } from "@/components/answer";
import type { Final } from "@/lib/ask";

const result = { answer: "매출은 300조원입니다.", sources: [] as Final["sources"] } as Final;

test("an answer being typed starts empty; a finished one is whole", () => {
  expect(renderToString(<Answer result={result} isTyping onTyped={() => {}} />)).not.toContain("300조원");
  expect(renderToString(<Answer result={result} isTyping={false} onTyped={() => {}} />)).toContain("300조원");
});
