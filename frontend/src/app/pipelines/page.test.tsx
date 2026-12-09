import { readFileSync } from "node:fs";

import { renderToString } from "react-dom/server";
import { expect, test } from "vitest";

import Home from "@/app/page";
import Page from "@/app/pipelines/page";
import { Providers } from "@/app/providers";
import { HowItWorks } from "@/components/how-it-works";
import { en, ko } from "@/lib/labels";
import { RESULTS_URL, scores } from "@/lib/scores";

const render = (page: React.ReactNode) => renderToString(<Providers>{page}</Providers>).replaceAll("<!-- -->", "");

test("the chat's top bar links to the page, and the page links back", () => {
  expect(render(<Home />)).toMatch(/<a[^>]*href="\/pipelines"/);
  expect(render(<Page />)).toMatch(/<a[^>]*href="\/"/);
});

test.each([
  ["Korean", ko],
  ["English", en],
])("in %s it shows the foundation, every step of both pipelines, and the scores", (_, t) => {
  const html = render(<HowItWorks t={t} />);
  const { foundation, v1, loop, v2 } = t.how;

  for (const { name } of [...foundation, ...v1, ...loop, ...v2]) expect(html).toContain(name);
  for (const { name } of Object.values(t.pipelines)) expect(html).toMatch(new RegExp(`<h3[^>]*>${name}</h3>`));
  expect(html.match(/<h1/g)).toHaveLength(1);
  expect(html).toContain(RESULTS_URL);
  for (const shown of ["77%", "94%", "78%", "91%", "19/19", "$0.0013", "$0.028"]) expect(html).toContain(shown);
});

test("the steps are ordered lists, the agent's loop a list inside its step", () => {
  const html = render(<HowItWorks t={ko} />);

  expect(html.match(/<ol/g)).toHaveLength(4);
  expect(html).toMatch(/<li(?:(?!<\/li>).)*<ol/);
});

test("visitors see the pipelines' names there too, never v1 or v2", () => {
  for (const t of [ko, en]) expect(render(<HowItWorks t={t} />).replace(/<[^>]*>/g, " ")).not.toMatch(/\bv[12]/);
});

test("the page links to the final scoring, not an earlier checkpoint", () => {
  expect(RESULTS_URL).toMatch(/#final-scoring-v1-and-v2-task-93-adr-0080$/);
});

test("the scores are the ones in the README's results table", () => {
  const readme = readFileSync("../README.md", "utf8");

  for (const pipeline of ["v1", "v2"] as const) {
    const row = readme.split("\n").find((line) => line.startsWith(`| ${pipeline} (`))!;
    const { outcome, refusals, falseRefusals, figures, seconds, usd } = scores[pipeline];
    expect(row.split("|").slice(2, -1).map((cell) => cell.trim())).toEqual([
      outcome.toFixed(2),
      refusals,
      falseRefusals.toFixed(2),
      figures.toFixed(2),
      `${seconds.toFixed(1)} s`,
      `$${usd}`,
    ]);
  }
});
