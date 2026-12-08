"use client";

import { AppShell } from "@astryxdesign/core/AppShell";
import { Button } from "@astryxdesign/core/Button";
import { Icon } from "@astryxdesign/core/Icon";
import { Layout, LayoutContent, LayoutFooter } from "@astryxdesign/core/Layout";
import { SegmentedControl, SegmentedControlItem } from "@astryxdesign/core/SegmentedControl";
import { HStack } from "@astryxdesign/core/Stack";
import { Text } from "@astryxdesign/core/Text";
import { ToggleButton } from "@astryxdesign/core/ToggleButton";
import { TopNav, TopNavHeading } from "@astryxdesign/core/TopNav";
import { useMediaQuery } from "@astryxdesign/core/hooks";
import { VisuallyHidden } from "@astryxdesign/core/VisuallyHidden";
import { Activity, useCallback, useRef, useState, type SVGProps } from "react";

import { OpenSource, type Cited } from "@/components/answer";
import { Chat } from "@/components/chat";
import { Filings } from "@/components/filings";
import { SidePanel } from "@/components/side-panel";
import type { Pipeline } from "@/lib/ask";
import { conversations, useTurns } from "@/lib/conversation";
import { setDebug, useDebug } from "@/lib/debug";
import { labels } from "@/lib/labels";
import { setLanguage, useLanguage } from "@/lib/language";
import { setPipeline, usePipeline } from "@/lib/pipeline";

const Plus = (props: SVGProps<SVGSVGElement>) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" {...props}>
    <path d="M12 5v14M5 12h14" />
  </svg>
);

export default function Home() {
  const pipeline = usePipeline();
  const front = conversations[pipeline];
  const turns = useTurns(front);
  const [cited, setCited] = useState<Cited | null>(null);
  const opener = useRef<HTMLElement>(null);
  const language = useLanguage();
  const t = labels[language];
  const isNarrow = useMediaQuery("(max-width: 768px)");
  const hasDebug = !isNarrow && pipeline === "v2"; // no room for it on a phone; v1 sends no searches yet (U.10)
  const isDebug = useDebug() === "on" && hasDebug;

  const openSource = useCallback((source: Cited, button: HTMLElement) => {
    opener.current = button;
    setCited(source);
  }, []);

  function closeSource() {
    setCited(null);
    opener.current?.focus();
  }

  function bringToFront(value: string) {
    setPipeline(value as Pipeline);
    setCited(null); // it belongs to the other conversation
  }

  function newChat() {
    front.startOver();
    setCited(null);
  }

  const languageButton = (
    <Button
      label={t.otherLanguage}
      variant="ghost"
      onClick={() => setLanguage(language === "ko" ? "en" : "ko")}
    />
  );

  return (
    <AppShell
      topNav={
        <TopNav
          heading={
            <HStack gap={2} vAlign="center">
              <TopNavHeading heading="Ask DART" />
              <SegmentedControl
                label={t.pipeline}
                size="sm"
                value={pipeline}
                onChange={bringToFront}
                style={{ flexShrink: 0 }}
              >
                <SegmentedControlItem value="v1" label={t.pipelines.v1.name} />
                <SegmentedControlItem value="v2" label={t.pipelines.v2.name} />
              </SegmentedControl>
            </HStack>
          }
          startContent={isNarrow && languageButton} // a phone folds it into the menu
          endContent={
            <>
              {hasDebug && (
                <ToggleButton
                  label={t.debug}
                  isPressed={isDebug}
                  onPressedChange={(isPressed) => setDebug(isPressed ? "on" : "off")}
                />
              )}
              {!isNarrow && languageButton}
              <Button
                label={t.newChat}
                variant="ghost"
                icon={isNarrow ? <Icon icon={Plus} /> : undefined}
                isIconOnly={isNarrow}
                onClick={newChat}
                isDisabled={!turns.length}
              />
            </>
          }
        />
      }
      sideNav={<Filings t={t} />}
    >
      <VisuallyHidden as="h1">Ask DART</VisuallyHidden>
      <OpenSource value={openSource}>
        <Layout
          content={
            <LayoutContent padding={0}>
              <Layout
                content={
                  <LayoutContent padding={0}>
                    {Object.values(conversations).map((conversation) => (
                      // the one behind keeps what was typed and unfolded in it
                      <Activity key={conversation.pipeline} mode={conversation === front ? "visible" : "hidden"}>
                        <Chat conversation={conversation} t={t} />
                      </Activity>
                    ))}
                  </LayoutContent>
                }
                footer={
                  // in here, so it stays centred under the chat when the side panel is open
                  <LayoutFooter padding={2}>
                    <Text type="supporting" justify="center" display="block">
                      {t.footer}
                    </Text>
                  </LayoutFooter>
                }
              />
            </LayoutContent>
          }
          end={
            <SidePanel
              turn={turns.at(-1)}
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
