import { Drawer, DrawerHeader } from "@astryxdesign/core/Drawer";
import { useMediaQuery } from "@astryxdesign/core/hooks";
import { Layout, LayoutContent, LayoutPanel } from "@astryxdesign/core/Layout";
import { Link } from "@astryxdesign/core/Link";
import { Markdown } from "@astryxdesign/core/Markdown";
import { MetadataList, MetadataListItem } from "@astryxdesign/core/MetadataList";
import { ResizeHandle, useResizable } from "@astryxdesign/core/Resizable";
import { VStack } from "@astryxdesign/core/Stack";
import { Heading } from "@astryxdesign/core/Text";

import { useEffect, useRef } from "react";

import { agentRead } from "@/lib/citations";
import type { Labels } from "@/lib/labels";

import type { Cited } from "./answer";

type Props = { cited: Cited | null; onClose: () => void; t: Labels };

/** The source a citation opened: beside the chat, or over it on a phone. */
export function SourcePanel({ cited, onClose, t }: Props) {
  const isNarrow = useMediaQuery("(max-width: 768px)");
  const resizable = useResizable({ defaultSize: 440, minSize: 320, maxSize: 800, autoSaveId: "source-panel" });
  const panel = useRef<HTMLDivElement>(null);
  useEffect(() => panel.current?.focus(), [cited]); // the drawer moves the focus itself
  const title = cited ? t.source(cited.number) : "";
  const body = cited && (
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
        {body}
      </Drawer>
    );
  }
  if (!cited) return null;
  return (
    <>
      <ResizeHandle resizable={resizable.props} isReversed hasDivider label={t.resizePanel} />
      <LayoutPanel
        ref={panel}
        tabIndex={-1}
        onKeyDown={(event) => event.key === "Escape" && onClose()}
        resizable={resizable.props}
        padding={0}
        role="complementary"
        label={title}
      >
        {body}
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
