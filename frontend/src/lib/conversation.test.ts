import { afterEach, expect, test, vi } from "vitest";

import type { AskEvent } from "@/lib/ask";
import { newConversation } from "@/lib/conversation";

const RESULT = { type: "result", outcome: "answer", answer: "", sources: [], candidates: [] } as unknown as AskEvent;

/** An API whose streams the test feeds by hand, one per question, in the order asked. */
function api() {
  const asked: { body: Record<string, unknown>; signal: AbortSignal; send: (event: object) => void }[] = [];
  vi.stubGlobal("fetch", async (_url: string, init: RequestInit) => {
    const signal = init.signal as AbortSignal;
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        signal.addEventListener("abort", () => controller.error(signal.reason));
        asked.push({
          body: JSON.parse(init.body as string),
          signal,
          send: (event) => controller.enqueue(new TextEncoder().encode(`data: ${JSON.stringify(event)}\n\n`)),
        });
      },
    });
    return new Response(body);
  });
  return asked;
}
const start = (thread_id: string) => ({ type: "start", thread_id });

afterEach(() => vi.unstubAllGlobals());

test("v1 and v2 each keep their own questions and thread, also when both run at once", async () => {
  const asked = api();
  const v1 = newConversation("v1");
  const v2 = newConversation("v2");
  const first = [v1.send("하나", "answer"), v2.send("둘", "answer")];
  await vi.waitFor(() => expect(asked).toHaveLength(2));
  asked[1].send(start("t2"));
  asked[0].send(start("t1"));
  asked[1].send(RESULT);
  asked[0].send(RESULT);
  await Promise.all(first);
  void v1.send("하나 더", "answer");
  void v2.send("둘 더", "answer");
  await vi.waitFor(() => expect(asked).toHaveLength(4));

  expect(asked.map(({ body }) => [body.pipeline, body.question, body.thread_id])).toEqual([
    ["v1", "하나", null],
    ["v2", "둘", null],
    ["v1", "하나 더", "t1"],
    ["v2", "둘 더", "t2"],
  ]);
  expect(v1.turns().map((turn) => turn.question)).toEqual(["하나", "하나 더"]);
  expect(v2.turns().map((turn) => turn.question)).toEqual(["둘", "둘 더"]);
});

test("a new chat stops and clears only its own pipeline", async () => {
  const asked = api();
  const v1 = newConversation("v1");
  const v2 = newConversation("v2");
  const first = v1.send("하나", "answer");
  const other = v2.send("둘", "answer");
  await vi.waitFor(() => expect(asked).toHaveLength(2));
  asked[0].send(start("t1"));
  v1.startOver();
  await first;

  expect(asked.map(({ signal }) => signal.aborted)).toEqual([true, false]);
  expect(v1.turns()).toEqual([]);
  asked[1].send(RESULT);
  await other;
  expect(v2.turns()[0].status).toBe("done");

  void v1.send("새 질문", "answer");
  await vi.waitFor(() => expect(asked).toHaveLength(3));
  expect(asked[2].body.thread_id).toBeNull();
});

test("one question at a time in a conversation, and none that is empty", async () => {
  const asked = api();
  const v1 = newConversation("v1");
  void v1.send("  ", "answer");
  void v1.send("하나", "answer");
  void v1.send("둘", "answer");
  await vi.waitFor(() => expect(asked).toHaveLength(1));
  expect(v1.turns().map((turn) => turn.question)).toEqual(["하나"]);
});

test("whoever shows a conversation hears of each change", () => {
  api();
  const v1 = newConversation("v1");
  const heard = vi.fn();
  const leave = v1.subscribe(heard);
  void v1.send("하나", "answer");
  expect(heard).toHaveBeenCalledTimes(1);
  leave();
  v1.startOver();
  expect(heard).toHaveBeenCalledTimes(1);
});
