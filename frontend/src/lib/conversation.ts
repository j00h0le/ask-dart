import { useSyncExternalStore } from "react";

import { advance, ask, isRunning, newTurn, type Mode, type Pipeline, type Turn } from "./ask";

/** One conversation with one pipeline: its questions so far, on one thread. It lives outside the page's
 * components, so a question goes on while the other pipeline is in front. A reload starts a new one. */
export function newConversation(pipeline: Pipeline) {
  let turns: Turn[] = [];
  let thread: string | null = null;
  let running: AbortController | undefined;
  const listeners = new Set<() => void>();

  function update(next: Turn[]) {
    turns = next;
    listeners.forEach((listener) => listener());
  }

  const stop = () => running?.abort();

  async function send(text: string, mode: Mode) {
    const question = text.trim();
    if (!question || isRunning(turns.at(-1))) return;
    const id = crypto.randomUUID();
    const controller = new AbortController();
    running = controller;
    update([...turns, newTurn(id, question, mode)]);
    for await (const event of ask({ question, pipeline, mode, threadId: thread }, controller.signal)) {
      // a late event of a question already left behind must not bring its thread back
      if (event.type === "start" && !controller.signal.aborted) thread = event.thread_id;
      update(turns.map((turn) => (turn.id === id ? advance(turn, event) : turn)));
    }
  }

  function startOver() {
    stop();
    thread = null;
    update([]);
  }

  function subscribe(listener: () => void) {
    listeners.add(listener);
    return () => void listeners.delete(listener);
  }

  return { pipeline, turns: () => turns, subscribe, send, stop, startOver };
}

export type Conversation = ReturnType<typeof newConversation>;

export const conversations = { v1: newConversation("v1"), v2: newConversation("v2") };

const NONE: Turn[] = [];

export const useTurns = ({ subscribe, turns }: Conversation) => useSyncExternalStore(subscribe, turns, () => NONE);
