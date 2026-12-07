"use client";

import { AppShell } from "@astryxdesign/core/AppShell";
import { Button } from "@astryxdesign/core/Button";
import { ChatComposer, ChatLayout, ChatMessageList } from "@astryxdesign/core/Chat";
import { EmptyState } from "@astryxdesign/core/EmptyState";
import { Layout, LayoutContent } from "@astryxdesign/core/Layout";
import { SegmentedControl, SegmentedControlItem } from "@astryxdesign/core/SegmentedControl";
import { TopNav, TopNavHeading } from "@astryxdesign/core/TopNav";
import { VisuallyHidden } from "@astryxdesign/core/VisuallyHidden";
import { useState } from "react";

import { OpenSource, type Cited } from "@/components/answer";
import { SourcePanel } from "@/components/source-panel";
import { TurnView } from "@/components/turn";
import type { Mode } from "@/lib/ask";
import { ko as t } from "@/lib/labels";
import { useConversation } from "@/lib/use-conversation";

export default function Home() {
  const { turns, isRunning, send, stop, startOver } = useConversation();
  const [mode, setMode] = useState<Mode>("answer");
  const [cited, setCited] = useState<Cited | null>(null);

  function newChat() {
    startOver();
    setCited(null);
  }

  const chat = (
    <ChatLayout
      style={{ height: "100%" }}
      composer={
        <ChatComposer
          placeholder={mode === "report" ? t.reportPlaceholder : t.placeholder}
          onSubmit={(question) => send(question, mode)}
          onStop={stop}
          isStopShown={isRunning}
          footerActions={
            <SegmentedControl label={t.mode} size="sm" value={mode} onChange={(value) => setMode(value as Mode)}>
              <SegmentedControlItem value="answer" label={t.answer} />
              <SegmentedControlItem value="report" label={t.report} />
            </SegmentedControl>
          }
        />
      }
      emptyState={<EmptyState headingLevel={2} title="Ask DART" description={t.about} />}
    >
      {turns.length > 0 && (
        <ChatMessageList isStreaming={isRunning}>
          {turns.map((turn) => (
            <TurnView
              key={turn.id}
              turn={turn}
              t={t}
              onChoose={turn === turns.at(-1) && !isRunning ? (company) => send(company, turn.mode) : undefined}
            />
          ))}
        </ChatMessageList>
      )}
    </ChatLayout>
  );

  return (
    <AppShell
      topNav={
        <TopNav
          heading={<TopNavHeading heading="Ask DART" />}
          endContent={<Button label={t.newChat} variant="ghost" onClick={newChat} isDisabled={!turns.length} />}
        />
      }
    >
      <VisuallyHidden as="h1">Ask DART</VisuallyHidden>
      <OpenSource value={setCited}>
        <Layout
          content={<LayoutContent padding={0}>{chat}</LayoutContent>}
          end={<SourcePanel cited={cited} onClose={() => setCited(null)} t={t} />}
        />
      </OpenSource>
    </AppShell>
  );
}
