"use client";

import { AppShell } from "@astryxdesign/core/AppShell";
import { Button } from "@astryxdesign/core/Button";
import { ChatComposer, ChatLayout, ChatMessageList } from "@astryxdesign/core/Chat";
import { EmptyState } from "@astryxdesign/core/EmptyState";
import { Layout, LayoutContent, LayoutFooter } from "@astryxdesign/core/Layout";
import { SegmentedControl, SegmentedControlItem } from "@astryxdesign/core/SegmentedControl";
import { Text } from "@astryxdesign/core/Text";
import { ToggleButton } from "@astryxdesign/core/ToggleButton";
import { TopNav, TopNavHeading } from "@astryxdesign/core/TopNav";
import { useMediaQuery } from "@astryxdesign/core/hooks";
import { VisuallyHidden } from "@astryxdesign/core/VisuallyHidden";
import { useCallback, useRef, useState } from "react";

import { OpenSource, type Cited } from "@/components/answer";
import { Examples } from "@/components/examples";
import { Filings } from "@/components/filings";
import { SidePanel } from "@/components/side-panel";
import { TurnView } from "@/components/turn";
import type { Mode } from "@/lib/ask";
import { setDebug, useDebug } from "@/lib/debug";
import { labels } from "@/lib/labels";
import { setLanguage, useLanguage } from "@/lib/language";
import { useConversation } from "@/lib/use-conversation";

export default function Home() {
  const { turns, isRunning, send, stop, startOver } = useConversation();
  const [mode, setMode] = useState<Mode>("answer");
  const [cited, setCited] = useState<Cited | null>(null);
  const opener = useRef<HTMLElement>(null);
  const language = useLanguage();
  const t = labels[language];
  const isNarrow = useMediaQuery("(max-width: 768px)");
  const isDebug = useDebug() === "on" && !isNarrow; // no room for it on a phone

  const last = turns.at(-1);
  const [typedId, setTypedId] = useState<string>(); // the last turn whose answer was typed to its end
  const isTyping = last?.status === "done" && last.id !== typedId;
  const lastId = last?.id;
  const onTyped = useCallback(() => setTypedId(lastId), [lastId]);

  const openSource = useCallback((source: Cited, button: HTMLElement) => {
    opener.current = button;
    setCited(source);
  }, []);

  function closeSource() {
    setCited(null);
    opener.current?.focus();
  }

  function newChat() {
    startOver();
    setCited(null);
  }

  function askExample(question: string, itsMode: Mode) {
    setMode(itsMode); // a follow-up is in the same form
    send(question, itsMode);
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
      emptyState={
        <EmptyState
          headingLevel={2}
          title="Ask DART"
          description={t.about}
          actions={<Examples onAsk={askExample} t={t} />}
        />
      }
    >
      {turns.length > 0 && (
        <ChatMessageList isStreaming={isRunning || isTyping}>
          {turns.map((turn, i) => (
            <TurnView
              key={turn.id}
              turn={turn}
              number={i + 1}
              t={t}
              isTyping={turn === last && isTyping}
              onTyped={onTyped}
              onChoose={turn === last && !isRunning ? (company) => send(company, turn.mode) : undefined}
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
          endContent={
            <>
              {!isNarrow && (
                <ToggleButton
                  label={t.debug}
                  isPressed={isDebug}
                  onPressedChange={(isPressed) => setDebug(isPressed ? "on" : "off")}
                />
              )}
              <Button
                label={t.otherLanguage}
                variant="ghost"
                onClick={() => setLanguage(language === "ko" ? "en" : "ko")}
              />
              <Button label={t.newChat} variant="ghost" onClick={newChat} isDisabled={!turns.length} />
            </>
          }
        />
      }
      sideNav={<Filings t={t} />}
    >
      <VisuallyHidden as="h1">Ask DART</VisuallyHidden>
      <OpenSource value={openSource}>
        <Layout
          content={<LayoutContent padding={0}>{chat}</LayoutContent>}
          footer={
            <LayoutFooter padding={2}>
              <Text type="supporting" justify="center" display="block">
                {t.footer}
              </Text>
            </LayoutFooter>
          }
          end={
            <SidePanel
              turn={last}
              isDebug={isDebug}
              onCloseDebug={() => setDebug("off")}
              cited={cited}
              onClose={closeSource}
              isNarrow={isNarrow}
              t={t}
            />
          }
        />
      </OpenSource>
    </AppShell>
  );
}
