import { renderToString } from "react-dom/server";
import { expect, test } from "vitest";

import Home from "@/app/page";
import { Providers } from "@/app/providers";
import { en, ko } from "@/lib/labels";

const render = () =>
  renderToString(
    <Providers>
      <Home />
    </Providers>,
  );

test("the page renders in the theme, with the app's name as its heading", () => {
  const html = render();

  expect(html).toMatch(/<h1[^>]*>Ask DART<\/h1>/);
});

test("an empty chat offers every example question, and the footer is there", () => {
  const html = render();

  for (const { question } of ko.examples) expect(html).toContain(question);
  expect(html).toContain(ko.footer);
});

test("both languages offer the same kinds of example, one of them a report", () => {
  expect(en.examples.map((e) => e.mode)).toEqual(ko.examples.map((e) => e.mode));
  expect(ko.examples.filter((e) => e.mode === "report")).toHaveLength(1);
});
