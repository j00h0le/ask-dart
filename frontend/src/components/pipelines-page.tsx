"use client";

import { AppShell } from "@astryxdesign/core/AppShell";
import { Button } from "@astryxdesign/core/Button";
import { Section } from "@astryxdesign/core/Section";
import { TopNav, TopNavHeading } from "@astryxdesign/core/TopNav";

import { labels } from "@/lib/labels";
import { useLanguage } from "@/lib/language";

import { HowItWorks } from "./how-it-works";
import { LanguageButton } from "./language-button";
import { ThemeButton } from "./theme-button";

export function PipelinesPage() {
  const t = labels[useLanguage()];
  return (
    <AppShell
      topNav={
        <TopNav
          heading={<TopNavHeading heading="Ask DART" headingHref="/" />}
          endContent={
            <>
              <Button label={t.how.back} variant="ghost" href="/" />
              <LanguageButton />
              <ThemeButton />
            </>
          }
        />
      }
    >
      <Section variant="transparent" maxWidth={1040} padding={6} style={{ marginInline: "auto", wordBreak: "keep-all" }}>
        <HowItWorks t={t} />
      </Section>
    </AppShell>
  );
}
