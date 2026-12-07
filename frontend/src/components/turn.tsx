import { Banner } from "@astryxdesign/core/Banner";
import {
  ChatMessage,
  ChatMessageBubble,
  ChatMessageMetadata,
  ChatToolCalls,
} from "@astryxdesign/core/Chat";
import { Text } from "@astryxdesign/core/Text";

import { isRunning, type Turn } from "@/lib/ask";
import { describeFailure, describeStep, type Labels } from "@/lib/labels";

import { Answer } from "./answer";

/** A question, the agent's steps, and how it ended. */
export function TurnView({ turn, t }: { turn: Turn; t: Labels }) {
  const running = isRunning(turn);
  const status = { working: t.thinking, writing: t.writing, stopped: t.stopped, done: null, failed: null }[turn.status];
  const { result, failure } = turn;
  return (
    <>
      <ChatMessage sender="user">
        <ChatMessageBubble>{turn.question}</ChatMessageBubble>
      </ChatMessage>
      <ChatMessage sender="assistant">
        {turn.steps.length > 0 && (
          <ChatToolCalls
            key={String(running)} // open while the agent works, folded once it ends
            defaultIsExpanded={running}
            label={t.steps(turn.steps.length)}
            calls={turn.steps.map((step) => ({
              key: step.id,
              status: step.status,
              errorMessage: step.status === "error" ? t.stepFailed : undefined,
              ...describeStep(step, t),
            }))}
          />
        )}
        {status && (
          <ChatMessageBubble variant="ghost">
            <Text color="secondary">{status}</Text>
          </ChatMessageBubble>
        )}
        {result && (
          <ChatMessageBubble
            variant="ghost"
            width="100%"
            metadata={<ChatMessageMetadata footer={t.spent(result.seconds, result.usd)} />}
          >
            <Answer result={result} />
          </ChatMessageBubble>
        )}
        {failure && <Banner status="error" {...describeFailure(failure, t)} />}
      </ChatMessage>
    </>
  );
}
