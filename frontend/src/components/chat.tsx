import { ChatComposer, ChatLayout, ChatMessageList } from "@astryxdesign/core/Chat";
import { EmptyState } from "@astryxdesign/core/EmptyState";
import { SegmentedControl, SegmentedControlItem } from "@astryxdesign/core/SegmentedControl";
import { useCallback, useState } from "react";

import { isRunning, type Mode } from "@/lib/ask";
import { useTurns, type Conversation } from "@/lib/conversation";
import type { Labels } from "@/lib/labels";

import { Examples } from "./examples";
import { TurnView } from "./turn";

/** One pipeline's space: its conversation and the box to ask in. Only v2 writes reports. */
export function Chat({ conversation, t }: { conversation: Conversation; t: Labels }) {
  const { pipeline, send, stop } = conversation;
  const hasReports = pipeline === "v2";
  const turns = useTurns(conversation);
  const [mode, setMode] = useState<Mode>("answer");

  const last = turns.at(-1);
  const running = isRunning(last);
  const [typedId, setTypedId] = useState<string>(); // the last turn whose answer was typed to its end
  const isTyping = last?.status === "done" && last.id !== typedId;
  const lastId = last?.id;
  const onTyped = useCallback(() => setTypedId(lastId), [lastId]);

  function askExample(question: string, itsMode: Mode) {
    setMode(itsMode); // a follow-up is in the same form
    send(question, itsMode);
  }

  return (
    <ChatLayout
      style={{ height: "100%" }}
      composer={
        <ChatComposer
          placeholder={mode === "report" ? t.reportPlaceholder : t.placeholder}
          onSubmit={(question) => send(question, mode)}
          onStop={stop}
          isStopShown={running}
          footerActions={
            hasReports && (
              <SegmentedControl label={t.mode} size="sm" value={mode} onChange={(value) => setMode(value as Mode)}>
                <SegmentedControlItem value="answer" label={t.answer} />
                <SegmentedControlItem value="report" label={t.report} />
              </SegmentedControl>
            )
          }
        />
      }
      emptyState={
        <EmptyState
          headingLevel={2}
          title="Ask DART"
          description={`${t.about} ${t.pipelines[pipeline].about}`}
          actions={
            <Examples examples={t.examples.filter((e) => hasReports || e.mode !== "report")} onAsk={askExample} />
          }
        />
      }
    >
      {turns.length > 0 && (
        <ChatMessageList isStreaming={running || isTyping}>
          {turns.map((turn, i) => (
            <TurnView
              key={turn.id}
              turn={turn}
              number={i + 1}
              t={t}
              isTyping={turn === last && isTyping}
              onTyped={onTyped}
              onChoose={turn === last && !running ? (company) => send(company, turn.mode) : undefined}
            />
          ))}
        </ChatMessageList>
      )}
    </ChatLayout>
  );
}
