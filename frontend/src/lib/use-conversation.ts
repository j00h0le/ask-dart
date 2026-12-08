import { useEffect, useRef, useState } from "react";

import { advance, ask, isRunning, newTurn, type Mode, type Turn } from "./ask";

/** One conversation with v2: its questions so far, on one thread. A reload starts a new one. */
export function useConversation() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const thread = useRef<string | null>(null);
  const running = useRef<AbortController | null>(null);

  const stop = () => running.current?.abort();
  useEffect(() => () => running.current?.abort(), []);

  async function send(text: string, mode: Mode) {
    const question = text.trim();
    if (!question || isRunning(turns.at(-1))) return;
    const id = crypto.randomUUID();
    const controller = new AbortController();
    running.current = controller;
    setTurns((all) => [...all, newTurn(id, question, mode)]);
    for await (const event of ask({ question, mode, threadId: thread.current }, controller.signal)) {
      // a late event of a question already left behind must not bring its thread back
      if (event.type === "start" && !controller.signal.aborted) thread.current = event.thread_id;
      setTurns((all) => all.map((turn) => (turn.id === id ? advance(turn, event) : turn)));
    }
  }

  function startOver() {
    stop();
    thread.current = null;
    setTurns([]);
  }

  return { turns, isRunning: isRunning(turns.at(-1)), send, stop, startOver };
}
