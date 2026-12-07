"use client";

import { AppShell } from "@astryxdesign/core/AppShell";
import { Button } from "@astryxdesign/core/Button";
import { ChatComposer, ChatLayout, ChatMessageList } from "@astryxdesign/core/Chat";
import { EmptyState } from "@astryxdesign/core/EmptyState";
import { TopNav, TopNavHeading } from "@astryxdesign/core/TopNav";
import { VisuallyHidden } from "@astryxdesign/core/VisuallyHidden";

import { TurnView } from "@/components/turn";
import { ko as t } from "@/lib/labels";
import { useConversation } from "@/lib/use-conversation";

export default function Home() {
  const { turns, isRunning, send, stop, startOver } = useConversation();
  return (
    <AppShell
      topNav={
        <TopNav
          heading={<TopNavHeading heading="Ask DART" />}
          endContent={<Button label={t.newChat} variant="ghost" onClick={startOver} isDisabled={!turns.length} />}
        />
      }
    >
      <VisuallyHidden as="h1">Ask DART</VisuallyHidden>
      <ChatLayout
        style={{ height: "100%" }}
        composer={
          <ChatComposer placeholder={t.placeholder} onSubmit={send} onStop={stop} isStopShown={isRunning} />
        }
        emptyState={<EmptyState headingLevel={2} title="Ask DART" description={t.about} />}
      >
        {turns.length > 0 && (
          <ChatMessageList isStreaming={isRunning}>
            {turns.map((turn) => (
              <TurnView key={turn.id} turn={turn} t={t} />
            ))}
          </ChatMessageList>
        )}
      </ChatLayout>
    </AppShell>
  );
}
