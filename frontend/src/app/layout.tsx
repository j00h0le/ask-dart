import { Analytics } from "@vercel/analytics/next";
import type { Metadata } from "next";

import "./globals.css";
import { Providers } from "./providers";

export const metadata: Metadata = {
  title: "Ask DART",
  description: "한국 기업 공시(DART)에 대해 묻고, 출처가 달린 답을 받으세요.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="ko">
      <body>
        <Providers>{children}</Providers>
        <Analytics />
      </body>
    </html>
  );
}
