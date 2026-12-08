import { afterEach, expect, test, vi } from "vitest";

import { advance, ask, newTurn, type AskEvent, type Final, type SearchStage, type StageName } from "@/lib/ask";

const FINAL: Final = {
  type: "result",
  outcome: "answer",
  answer: "매출은 300조원입니다 [f1].",
  sources: [],
  candidates: [],
  report: null,
  stop: null,
  cut: 0,
  steps: 2,
  seconds: 8.4,
  usd: 0.04,
};
const START = { type: "start", thread_id: "t1", pipeline: "v2", mode: "answer", request_id: "r1" } as const;

const sse = (event: { type: string }) => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`;

/** The API answers with these bytes, cut into pieces of `size`. */
function api(text: string, size = 1_000_000, init: ResponseInit = {}) {
  const bytes = new TextEncoder().encode(text);
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (let i = 0; i < bytes.length; i += size) controller.enqueue(bytes.slice(i, i + size));
      controller.close();
    },
  });
  const fetched = vi.fn<typeof fetch>(async () => new Response(body, init));
  vi.stubGlobal("fetch", fetched);
  return fetched;
}

async function events(signal = new AbortController().signal, threadId: string | null = null) {
  const out: AskEvent[] = [];
  for await (const event of ask({ question: "매출은?", pipeline: "v1", mode: "answer", threadId }, signal)) out.push(event);
  return out;
}

afterEach(() => vi.unstubAllGlobals());

test.each([1, 7, 1_000_000])("events are whole however the network cuts them (%i bytes)", async (size) => {
  api(sse(START) + ": keep-alive\n\n" + sse({ type: "writing" }) + sse(FINAL), size);
  expect(await events()).toEqual([START, { type: "writing" }, FINAL]);
});

test("a follow-up sends its thread, and a first question sends none", async () => {
  const fetched = api(sse(FINAL));
  await events(undefined, "t1");
  expect(JSON.parse(fetched.mock.calls[0][1]?.body as string)).toEqual({
    question: "매출은?",
    pipeline: "v1",
    mode: "answer",
    thread_id: "t1",
  });
  api(sse(FINAL));
  await events();
  expect(JSON.parse(vi.mocked(fetch).mock.calls[0][1]?.body as string)).toEqual({
    question: "매출은?",
    pipeline: "v1",
    mode: "answer",
    thread_id: null,
  });
});

test("a stream that ends without a result was cut off", async () => {
  api(sse(START));
  expect(await events()).toEqual([START, { type: "failure", code: "cut_off" }]);
});

test("a connection lost midway was cut off too", async () => {
  const body = new ReadableStream<Uint8Array>({
    pull(controller) {
      controller.error(new TypeError("network error"));
    },
  });
  vi.stubGlobal("fetch", async () => new Response(body));
  expect(await events()).toEqual([{ type: "failure", code: "cut_off" }]);
});

test("an API that isn't running is unreachable", async () => {
  vi.stubGlobal("fetch", async () => {
    throw new TypeError("Failed to fetch");
  });
  expect(await events()).toEqual([{ type: "failure", code: "unreachable" }]);
});

test.each([
  [409, { detail: { code: "thread_busy", message: "" } }, "thread_busy"],
  [429, { detail: { code: "daily_limit", message: "" } }, "daily_limit"],
  [422, { detail: [{ loc: ["body", "question"] }] }, "bad_request"],
  [500, "Internal Server Error", "internal"],
])("a refusal (%i) has its own failure", async (status, body, code) => {
  api(typeof body === "string" ? body : JSON.stringify(body), undefined, { status });
  expect(await events()).toEqual([{ type: "failure", code }]);
});

test("a rate limit says how long to wait", async () => {
  api(JSON.stringify({ detail: { code: "rate_limit", message: "" } }), undefined, {
    status: 429,
    headers: { "Retry-After": "42" },
  });
  expect(await events()).toEqual([{ type: "failure", code: "rate_limit", retryAfter: 42 }]);
});

test("a question the visitor stopped ends as stopped, not as a failure", async () => {
  const stop = new AbortController();
  vi.stubGlobal("fetch", async () => {
    stop.abort();
    throw stop.signal.reason;
  });
  expect(await events(stop.signal)).toEqual([{ type: "stopped" }]);
});

const after = (...list: AskEvent[]) => list.reduce(advance, newTurn("1", "매출은?", "answer"));

test("tool calls run side by side and end by their own id", () => {
  const call = (id: string) => ({ type: "tool_call", id, name: "search_filings", args: { query: id } }) as const;
  const turn = after(
    call("a"),
    call("b"),
    { type: "tool_result", id: "b", name: "search_filings", ok: false },
    { type: "tool_result", id: "a", name: "search_filings", ok: true },
    call("c"),
  );
  expect(turn.steps.map((s) => [s.id, s.status])).toEqual([["a", "complete"], ["b", "error"], ["c", "running"]]);
  expect(turn.status).toBe("working");
});

test("writing shows until the agent goes back to its tools or ends", () => {
  expect(after({ type: "writing" }).status).toBe("writing");
  expect(after({ type: "writing" }, { type: "tool_call", id: "a", name: "x", args: {} }).status).toBe("working");
  expect(after({ type: "writing" }, FINAL)).toMatchObject({ status: "done", result: FINAL });
});

test.each([
  [{ type: "error", code: "no_answer", message: "" }, { status: "failed", failure: { code: "no_answer" } }],
  [{ type: "failure", code: "cut_off" }, { status: "failed", failure: { code: "cut_off" } }],
  [{ type: "stopped" }, { status: "stopped" }],
] as [AskEvent, object][])("no step is left running when a question ends early", (end, expected) => {
  const turn = after({ type: "tool_call", id: "a", name: "x", args: {} }, end);
  expect(turn).toMatchObject(expected);
  expect(turn.steps).toEqual([]);
});

const stages = (...names: StageName[]) => names.map((name) => ({ type: "stage", name }) as const);

test("a stage of v1's begins when the one before it is done, and the answer ends the last", () => {
  const shown = (...list: AskEvent[]) => after(...list).steps.map((s) => [s.name, s.status]);
  expect(shown(...stages("understand", "search"))).toEqual([["understand", "complete"], ["search", "running"]]);
  expect(shown(...stages("understand", "search", "write", "check"), FINAL)).toEqual([
    ["understand", "complete"],
    ["search", "complete"],
    ["write", "complete"],
    ["check", "complete"],
  ]);
});

test("v1 is writing from its third stage on", () => {
  expect(after(...stages("understand", "search")).status).toBe("working");
  expect(after(...stages("understand", "search", "write")).status).toBe("writing");
  expect(after(...stages("understand", "search", "write", "check")).status).toBe("writing");
});

test("a v1 question stopped midway keeps the stages it finished", () => {
  const turn = after(...stages("understand", "search"), { type: "stopped" });
  expect(turn.steps.map((s) => [s.name, s.status])).toEqual([["understand", "complete"]]);
});

test("an event this UI doesn't know changes nothing", () => {
  const turn = after({ type: "writing" });
  expect(advance(turn, { type: "new_event" } as unknown as AskEvent)).toBe(turn);
});

const stage = (name: SearchStage["name"], status: SearchStage["status"]): SearchStage => ({
  name,
  status,
  detail: "",
  k: 100,
  found: null,
  ms: null,
  cached: false,
  queries: 1,
});
const search = (number: number, ...stages: SearchStage[]): AskEvent => ({
  type: "search",
  number,
  query: "매출",
  filters: {},
  widened: false,
  queries: [],
  stages,
  passages: [],
});

test("a search's newest state replaces its earlier one, and another search comes after it", () => {
  const { searches } = after(
    search(1, stage("dense", "running")),
    search(1, stage("dense", "done")),
    search(2, stage("dense", "running")),
  );
  expect(searches.map((s) => [s.number, s.stages[0].status])).toEqual([[1, "done"], [2, "running"]]);
});

test("no search is left running when a question ends early", () => {
  const { searches } = after(search(1, stage("dense", "done"), stage("rerank", "running")), { type: "stopped" });
  expect(searches[0].stages.map((s) => s.status)).toEqual(["done", "skipped"]);
});
