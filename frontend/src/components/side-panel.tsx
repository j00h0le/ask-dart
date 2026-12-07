import { Drawer, DrawerHeader } from "@astryxdesign/core/Drawer";
import { Layout, LayoutContent, LayoutPanel } from "@astryxdesign/core/Layout";
import { Link } from "@astryxdesign/core/Link";
import { Markdown } from "@astryxdesign/core/Markdown";
import { MetadataList, MetadataListItem } from "@astryxdesign/core/MetadataList";
import { ResizeHandle, useResizable } from "@astryxdesign/core/Resizable";
import { VStack } from "@astryxdesign/core/Stack";
import { Heading } from "@astryxdesign/core/Text";

import { useEffect, useRef } from "react";

import type { Turn } from "@/lib/ask";
import { agentRead } from "@/lib/citations";
import type { Labels } from "@/lib/labels";

import type { Cited } from "./answer";
import { RetrievalTrace } from "./retrieval-trace";

type Props = {
  turn?: Turn;
  isDebug: boolean;
  onCloseDebug: () => void;
  cited: Cited | null;
  onClose: () => void;
  isNarrow: boolean;
  t: Labels;
};

/** Beside the chat: the retrieval trace above the source a citation opened, either alone at full height.
 * On a phone the source opens over the chat, and there is no trace. */
export function SidePanel({ turn, isDebug, onCloseDebug, cited, onClose, isNarrow, t }: Props) {
  const width = useResizable({ defaultSize: 440, minSize: 320, maxSize: 800, autoSaveId: "source-panel" });
  const traceHeight = useResizable({
    direction: "vertical",
    defaultSize: 400,
    minSize: 120,
    maxSize: 900,
    autoSaveId: "trace-height",
  });
  const panel = useRef<HTMLElement>(null);
  useEffect(() => panel.current?.focus(), [cited]); // the drawer moves the focus itself
  const title = cited ? t.source(cited.number) : "";
  const source = cited && (
    <Layout
      header={<DrawerHeader title={title} onOpenChange={onClose} hasDivider />}
      content={
        <LayoutContent>
          <SourceDetails key={cited.source.id} cited={cited} t={t} />
        </LayoutContent>
      }
    />
  );
  if (isNarrow) {
    return (
      <Drawer isOpen={cited !== null} onOpenChange={onClose} label={title}>
        {source}
      </Drawer>
    );
  }
  if (!source && !isDebug) return null;
  return (
    <>
      <ResizeHandle resizable={width.props} isReversed hasDivider label={t.resizePanel} />
      <LayoutPanel resizable={width.props} padding={0} isScrollable={false}>
        <VStack height="100%">
          {isDebug && (
            <section
              aria-label={t.trace.title}
              // the source keeps some room however tall the trace was left
              style={source ? { height: traceHeight.size, maxHeight: "70%", flexShrink: 0 } : { flex: 1, minHeight: 0 }}
            >
              <Layout
                header={<DrawerHeader title={t.trace.title} onOpenChange={onCloseDebug} hasDivider />}
                content={
                  <LayoutContent>
                    <RetrievalTrace turn={turn} t={t} />
                  </LayoutContent>
                }
              />
            </section>
          )}
          {isDebug && source && (
            <ResizeHandle direction="vertical" resizable={traceHeight.props} hasDivider label={t.resizeTrace} />
          )}
          {source && (
            <section
              ref={panel}
              tabIndex={-1}
              aria-label={title}
              onKeyDown={(event) => event.key === "Escape" && onClose()}
              style={{ flex: 1, minHeight: 0 }}
            >
              {source}
            </section>
          )}
        </VStack>
      </LayoutPanel>
    </>
  );
}

function SourceDetails({ cited: { source }, t }: { cited: Cited; t: Labels }) {
  const rows = [
    [t.company, source.company],
    [t.report, source.report],
    [source.kind === "passage" ? t.section : t.item, source.section],
    [t.period, source.period],
    [t.basis, source.basis],
    [t.value, source.value],
  ].filter((row): row is [string, string] => Boolean(row[1]));
  return (
    <VStack gap={4}>
      <MetadataList>
        {rows.map(([label, value]) => (
          <MetadataListItem key={label} label={label}>
            {value}
          </MetadataListItem>
        ))}
      </MetadataList>
      {source.url && (
        <Link href={source.url} isExternalLink>
          {t.openOnDart}
        </Link>
      )}
      <Heading level={3}>{t.agentRead}</Heading>
      <Markdown density="compact">{agentRead(source, t)}</Markdown>
    </VStack>
  );
}
