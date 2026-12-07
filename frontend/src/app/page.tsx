import { EmptyState } from "@astryxdesign/core/EmptyState";
import { Layout, LayoutContent } from "@astryxdesign/core/Layout";

export default function Home() {
  return (
    <Layout
      height="fill"
      content={
        <LayoutContent role="main">
          <EmptyState
            headingLevel={1}
            title="Ask DART"
            description="한국 기업 공시(DART)에 대해 묻고, 출처가 달린 답을 받으세요."
          />
        </LayoutContent>
      }
    />
  );
}
