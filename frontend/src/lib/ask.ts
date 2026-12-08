/** One question to the API, and what the screen shows of it. The contract is `backend/api/events.py`. */

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Pipeline = "v1" | "v2";
export type Mode = "answer" | "report"; // reports are v2's

/** v1's fixed stages, in their order. */
export type StageName = "understand" | "search" | "write" | "check";

export type Source = {
  id: string;
  kind: "passage" | "figure" | "fact" | "calc";
  company: string;
  report: string;
  section: string;
  period: string | null;
  basis: string | null;
  value: string | null;
  text: string;
  url: string | null;
};

export type Final = {
  type: "result";
  outcome: "answer" | "partial" | "refuse" | "clarify";
  answer: string;
  sources: Source[];
  candidates: string[];
  report: object | null; // `answer` holds it too, as markdown, which is what the UI shows
  stop: string | null;
  cut: number;
  steps: number;
  seconds: number;
  usd: number;
};

export type FailureCode =
  | "thread_busy"
  | "rate_limit"
  | "daily_limit"
  | "bad_request"
  | "no_answer"
  | "internal"
  | "cut_off"
  | "unreachable";
export type Failure = { code: FailureCode; retryAfter?: number };

/** One part of a filing search (`backend/lean/trace.py`). */
export type SearchStage = {
  name: "dense" | "bm25" | "fusion" | "merge" | "rerank";
  detail: string;
  k: number;
  status: "waiting" | "running" | "done" | "failed" | "skipped";
  found: number | null;
  ms: number | null;
  cached: boolean;
  queries: number; // run once for each: `k` is per query, `found` and `ms` are over all of them
};

/** A passage the model was given, and its rank after each stage (null: not in that stage's top k). */
export type RankedPassage = {
  company: string;
  report: string;
  section: string;
  dense: number | null;
  bm25: number | null;
  fusion: number;
  score: number | null;
  dropped: boolean; // under v1's score cutoff, so the model never saw it
};

export type Search = {
  number: number;
  query: string;
  filters: Record<string, string>;
  widened: boolean;
  stages: SearchStage[];
  passages: RankedPassage[];
  queries: string[]; // v1's: searched beside `query` and merged with it
};

export type AskEvent =
  | { type: "start"; thread_id: string; pipeline: string; mode: string; request_id: string }
  | { type: "tool_call"; id: string; name: string; args: Record<string, unknown> }
  | { type: "tool_result"; id: string; name: string; ok: boolean }
  | ({ type: "search" } & Search)
  | { type: "writing" }
  | { type: "stage"; name: StageName }
  | Final
  | { type: "error"; code: "no_answer" | "internal"; message: string }
  // the UI's own endings, for what the stream can't say
  | ({ type: "failure" } & Failure)
  | { type: "stopped" };

/** The question's events, the last of them always an ending: `result`, `error`, `failure` or `stopped`. */
export async function* ask(
  { question, pipeline, mode, threadId }: { question: string; pipeline: Pipeline; mode: Mode; threadId: string | null },
  signal: AbortSignal,
): AsyncGenerator<AskEvent> {
  let response: Response | undefined;
  try {
    response = await fetch(`${API_URL}/ask`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, pipeline, mode, thread_id: threadId }),
      signal,
    });
    if (!response.ok || !response.body) {
      yield { type: "failure", ...(await refusal(response)) };
      return;
    }
    for await (const event of readEvents(response.body)) {
      yield event;
      if (event.type === "result" || event.type === "error") return;
    }
    yield { type: "failure", code: "cut_off" };
  } catch {
    if (signal.aborted) yield { type: "stopped" };
    else yield { type: "failure", code: response ? "cut_off" : "unreachable" };
  }
}

async function refusal(response: Response): Promise<Failure> {
  if (response.status === 422) return { code: "bad_request" };
  const body = await response.json().catch(() => null);
  const code = body?.detail?.code;
  if (code === "thread_busy" || code === "daily_limit") return { code };
  if (code === "rate_limit") return { code, retryAfter: Number(response.headers.get("Retry-After")) || undefined };
  return { code: "internal" };
}

/** Server-sent events from a `fetch` body (`EventSource` can't send a POST). Each event ends with a blank
 * line and carries its name in its data too; a block without data is a keep-alive. */
async function* readEvents(body: ReadableStream<Uint8Array>): AsyncGenerator<AskEvent> {
  const reader = body.pipeThrough(new TextDecoderStream() as ReadableWritablePair<string, Uint8Array>).getReader();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    buffer += value;
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() ?? "";
    for (const block of blocks) {
      const data = block.split("\n").filter((line) => line.startsWith("data:"));
      if (data.length) yield JSON.parse(data.map((line) => line.slice(5)).join("\n"));
    }
  }
}

/** A tool v2 called, or one of v1's stages. */
export type Step = {
  id: string;
  name: string;
  args: Record<string, unknown>;
  status: "running" | "complete" | "error";
};

/** A question and what has come back for it so far. */
export type Turn = {
  id: string;
  question: string;
  mode: Mode;
  status: "working" | "writing" | "done" | "failed" | "stopped";
  steps: Step[];
  searches: Search[];
  result?: Final;
  failure?: Failure;
};

export const newTurn = (id: string, question: string, mode: Mode): Turn => ({
  id,
  question,
  mode,
  status: "working",
  steps: [],
  searches: [],
});

export const isRunning = (turn?: Turn) => turn?.status === "working" || turn?.status === "writing";

const finished = (step: Step): Step => (step.status === "running" ? { ...step, status: "complete" } : step);

const cutShort = (stage: SearchStage): SearchStage =>
  stage.status === "running" || stage.status === "waiting" ? { ...stage, status: "skipped" } : stage;

export function advance(turn: Turn, event: AskEvent): Turn {
  const endedEarly = () => ({
    steps: turn.steps.filter((s) => s.status !== "running"),
    searches: turn.searches.map((search) => ({ ...search, stages: search.stages.map(cutShort) })),
  });
  switch (event.type) {
    case "tool_call": {
      const { id, name, args } = event;
      return { ...turn, status: "working", steps: [...turn.steps, { id, name, args, status: "running" }] };
    }
    case "tool_result": {
      const status = event.ok ? "complete" : "error";
      return { ...turn, steps: turn.steps.map((s) => (s.id === event.id ? { ...s, status } : s)) };
    }
    case "search":
      return { ...turn, searches: [...turn.searches.filter((s) => s.number !== event.number), event] };
    case "writing":
      return { ...turn, status: "writing" };
    case "stage": {
      const { name } = event; // it begins, so the one before is done
      const status = name === "write" || name === "check" ? "writing" : "working";
      return { ...turn, status, steps: [...turn.steps.map(finished), { id: name, name, args: {}, status: "running" }] };
    }
    case "result":
      return { ...turn, status: "done", steps: turn.steps.map(finished), result: event };
    case "error":
      return { ...turn, status: "failed", ...endedEarly(), failure: { code: event.code } };
    case "failure":
      return {
        ...turn,
        status: "failed",
        ...endedEarly(),
        failure: { code: event.code, retryAfter: event.retryAfter },
      };
    case "stopped":
      return { ...turn, status: "stopped", ...endedEarly() };
    default:
      return turn;
  }
}
