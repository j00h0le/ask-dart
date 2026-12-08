import { Badge } from "@astryxdesign/core/Badge";
import { Banner } from "@astryxdesign/core/Banner";
import { Button } from "@astryxdesign/core/Button";
import {
  ChatMessage,
  ChatMessageBubble,
  ChatMessageMetadata,
  ChatToolCalls,
} from "@astryxdesign/core/Chat";
import { HStack, VStack } from "@astryxdesign/core/Stack";
import { Text } from "@astryxdesign/core/Text";

import { isRunning, type Turn } from "@/lib/ask";
import { describeFailure, describeStep, endedEarly, type Labels } from "@/lib/labels";

import { Answer } from "./answer";

type Props = {
  turn: Turn;
  /** Its place in the conversation, from 1. */
  number: number;
  t: Labels;
  isTyping: boolean;
  onTyped: () => void;
  /** Asks about one of an ask-back's companies; without it (an earlier turn, or one still running) the
   * choice is closed. */
  onChoose?: (company: string) => void;
};

/** A question, the agent's steps, and how it ended. */
export function TurnView({ turn, number, t, isTyping, onTyped, onChoose }: Props) {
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
            <VStack gap={2}>
              {result.outcome === "partial" && <Badge variant="warning" label={t.partial} />}
              {result.outcome === "refuse" && <Badge label={t.refuse} />}
              <Answer result={result} turn={number} isTyping={isTyping} onTyped={onTyped} />
              {result.outcome === "clarify" && result.candidates.length > 0 && (
                <HStack gap={2} wrap="wrap">
                  {result.candidates.map((company) => (
                    <Button
                      key={company}
                      label={company}
                      size="sm"
                      isDisabled={!onChoose}
                      onClick={() => onChoose?.(company)}
                    />
                  ))}
                </HStack>
              )}
              {endedEarly(result) && (
                <Text type="supporting" color="secondary">
                  {t.stoppedEarly}
                </Text>
              )}
            </VStack>
          </ChatMessageBubble>
        )}
        {failure && <Banner status="error" {...describeFailure(failure, t)} />}
      </ChatMessage>
    </>
  );
}
