import type { Metadata } from "next";

import { PipelinesPage } from "@/components/pipelines-page";

export const metadata: Metadata = { title: "작동 방식 · Ask DART" };

export default function Page() {
  return <PipelinesPage />;
}
