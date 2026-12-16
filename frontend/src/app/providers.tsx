"use client";

import { InternationalizationProvider } from "@astryxdesign/core/i18n";
import { LinkProvider } from "@astryxdesign/core/Link";
import koKR from "@astryxdesign/core/locales/ko-KR.generated.js";
import { Theme } from "@astryxdesign/core/theme";
import { neutralTheme } from "@astryxdesign/theme-neutral/built";
import Link from "next/link";
import { useEffect } from "react";

import { useLanguage } from "@/lib/language";
import { useThemeMode } from "@/lib/theme-mode";

export function Providers({ children }: { children: React.ReactNode }) {
  const language = useLanguage();
  const mode = useThemeMode();
  useEffect(() => {
    document.documentElement.lang = language;
  }, [language]);
  return (
    <InternationalizationProvider locale={language === "ko" ? "ko-KR" : "en"} messages={{ "ko-KR": koKR }}>
      <Theme theme={neutralTheme} mode={mode}>
        <LinkProvider component={Link}>{children}</LinkProvider>
      </Theme>
    </InternationalizationProvider>
  );
}
