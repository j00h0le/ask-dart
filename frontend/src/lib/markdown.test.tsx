import { Markdown } from "@astryxdesign/core/Markdown";
import { renderToString } from "react-dom/server";
import { expect, test } from "vitest";

import { boldBesideKorean } from "@/lib/markdown";

test.each([
  ["영업이익률은 **13.07%**입니다.", "13.07%"],
  ["부문은 **DS(반도체)**가 컸고", "DS(반도체)"],
  ["이는**(연결 기준)**입니다", "(연결 기준)"],
  ["**매출액**은 늘었습니다", "매출액"],
])("bold text ends where it should beside Korean: %s", (markdown, bold) => {
  const html = renderToString(<Markdown>{boldBesideKorean(markdown)}</Markdown>);
  expect(html).not.toContain("**");
  expect(html.replaceAll("​", "").match(/<strong[^>]*>(.*?)<\/strong>/)?.[1]).toBe(bold);
});
