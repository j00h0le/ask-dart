import { renderToString } from "react-dom/server";
import { expect, test } from "vitest";

import Home from "@/app/page";
import { Providers } from "@/app/providers";
import { Chat } from "@/components/chat";
import { newConversation } from "@/lib/conversation";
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

test("v1's space offers no report, neither as a format nor as an example", () => {
  const space = (pipeline: "v1" | "v2") =>
    renderToString(
      <Providers>
        <Chat conversation={newConversation(pipeline)} t={ko} />
      </Providers>,
    );
  const report = ko.examples.find((e) => e.mode === "report")!.question;

  expect(space("v2")).toContain(report);
  expect(space("v2")).toContain(ko.mode);
  expect(space("v1")).not.toContain(report);
  expect(space("v1")).not.toContain(ko.mode);
  expect(space("v1")).toContain(ko.examples[0].question);
});

test("visitors see the pipelines' names, never v1 or v2", () => {
  const text = render().replace(/<[^>]*>/g, " ");

  expect(text).toContain("기본");
  expect(text).toContain("에이전트");
  expect(text).not.toMatch(/\bv[12]/);
  expect(JSON.stringify([ko, en])).not.toMatch(/"[^"]*\bv[12][^"]*"(?!:)/);
  expect([en.pipelines.v1.name, en.pipelines.v2.name]).toEqual(["Standard", "Agentic"]);
});
