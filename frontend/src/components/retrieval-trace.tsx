import { EmptyState } from "@astryxdesign/core/EmptyState";
import { Icon } from "@astryxdesign/core/Icon";
import { Pagination } from "@astryxdesign/core/Pagination";
import { ProgressBar } from "@astryxdesign/core/ProgressBar";
import { Spinner } from "@astryxdesign/core/Spinner";
import { HStack, StackItem, VStack } from "@astryxdesign/core/Stack";
import { Table, type TableColumn } from "@astryxdesign/core/Table";
import { Heading, Text } from "@astryxdesign/core/Text";
import { VisuallyHidden } from "@astryxdesign/core/VisuallyHidden";
import { useState } from "react";

import { isRunning, type RankedPassage, type Search, type SearchStage, type Turn } from "@/lib/ask";
import { describeStep, stageNames, type Labels } from "@/lib/labels";

/** What the latest question's filing searches did, stage by stage: the newest one, or the one chosen. */
export function RetrievalTrace({ turn, t }: { turn?: Turn; t: Labels }) {
  const [chosen, setChosen] = useState<{ turn?: string; page: number }>();
  const searches = turn?.searches ?? [];
  if (!turn) return <EmptyState isCompact title={t.trace.noQuestion} />;
  if (!searches.length) return <NoSearch turn={turn} t={t} />;
  const newest = searches.length;
  const page = chosen && chosen.turn === turn.id ? chosen.page : newest;
  return (
    <VStack gap={4}>
      {newest > 1 && (
        <HStack gap={2} vAlign="center" hAlign="between">
          <Text color="secondary">{t.trace.search(page, newest)}</Text>
          <Pagination
            label={t.trace.searches}
            variant="none"
            size="sm"
            page={page}
            totalPages={newest}
            // back on the newest, the panel follows the agent again
            onChange={(next) => setChosen(next === newest ? undefined : { turn: turn.id, page: next })}
          />
        </HStack>
      )}
      <SearchView search={searches[page - 1]} t={t} />
    </VStack>
  );
}

/** A question without a filing search: why, and what was done in its place. */
function NoSearch({ turn, t }: { turn: Turn; t: Labels }) {
  const outcome = turn.result?.outcome;
  const isAnswered = turn.status === "done" && outcome !== "refuse" && outcome !== "clarify";
  const why = isRunning(turn) ? t.trace.noneYet : isAnswered ? t.trace.answeredWithout : t.trace.none;
  // a search step without a trace never searched: its company isn't covered
  const steps = turn.steps.filter((step) => step.name !== "search_filings");
  return (
    <VStack gap={3}>
      <Text weight="semibold">{why}</Text>
      {steps.map((step) => {
        const { name, target } = describeStep(step, t);
        return (
          <HStack key={step.id} gap={2} vAlign="start">
            <StatusIcon status={STEP_STATUS[step.status]} t={t} />
            <VStack>
              <Text weight="medium">{name}</Text>
              {target && <Text type="supporting">{target}</Text>}
            </VStack>
          </HStack>
        );
      })}
    </VStack>
  );
}

const STEP_STATUS = { running: "running", complete: "done", error: "failed" } as const;

function SearchView({ search, t }: { search: Search; t: Labels }) {
  const isDone = search.stages.every((s) => s.status !== "running" && s.status !== "waiting");
  const isMerged = search.stages.some((s) => s.name === "merge"); // v1's
  const dropped = search.passages.filter((p) => p.dropped).length;
  const kept = search.passages.length - dropped;
  const filters = Object.entries(search.filters).map(([name, value]) => `${name}=${value}`);
  return (
    <>
      <VStack gap={1}>
        <Text weight="semibold">{search.query}</Text>
        {search.queries.map((query) => (
          <Text key={query}>+ {query}</Text>
        ))}
        {filters.length > 0 && <Text type="supporting">{filters.join(" · ")}</Text>}
        {search.widened && <Text type="supporting">{t.trace.widened}</Text>}
      </VStack>
      <VStack as="ol" gap={3} style={{ listStyle: "none", margin: 0, padding: 0 }}>
        {search.stages.map((stage) => (
          <StageRow key={stage.name} stage={stage} t={t} />
        ))}
      </VStack>
      {search.passages.length > 0 ? (
        <VStack gap={2}>
          <Heading level={3}>{isMerged ? t.trace.kept(kept, dropped) : t.trace.passages(kept)}</Heading>
          <Table
            density="compact"
            data={search.passages.map((passage, i) => ({ ...passage, rank: i + 1 }))}
            idKey="rank"
            columns={columns(t)}
          />
          <Text type="supporting">{isMerged ? t.trace.mergedRanks : t.trace.ranks}</Text>
        </VStack>
      ) : (
        isDone && <Text color="secondary">{t.trace.noPassages}</Text>
      )}
    </>
  );
}

function StageRow({ stage, t }: { stage: SearchStage; t: Labels }) {
  const { name, status, k, found, ms, cached, queries } = stage;
  const measured = [
    found !== null && t.trace.found(found),
    ms !== null && (ms < 1 ? "<1 ms" : `${Math.round(ms)} ms`),
    cached && t.trace.cached,
  ].filter(Boolean);
  return (
    <VStack as="li" gap={1}>
      <HStack gap={2} vAlign="center">
        <StatusIcon status={status} t={t} />
        <StackItem size="fill">
          <Text weight="medium">{stageNames[name]}</Text> <Text type="code">{queries > 1 ? `@${k} × ${queries}` : `@${k}`}</Text>
        </StackItem>
        <Text type="supporting" hasTabularNumbers>
          {measured.length ? measured.join(" · ") : t.trace.status[status]}
        </Text>
      </HStack>
      <Text type="supporting">{stage.detail}</Text>
      <ProgressBar
        label={stageNames[name]}
        isLabelHidden
        isIndeterminate={status === "running"}
        value={(found ?? 0) / queries}
        variant={status === "failed" ? "error" : "accent"}
      />
    </VStack>
  );
}

function StatusIcon({ status, t }: { status: SearchStage["status"]; t: Labels }) {
  const label = t.trace.status[status];
  if (status === "running") return <Spinner size="md" aria-label={label} />;
  if (status === "done") return <Icon icon="check" size="sm" color="success" label={label} />;
  if (status === "failed") return <Icon icon="error" size="sm" color="error" label={label} />;
  return <Icon icon="clock" size="sm" color="secondary" label={label} />;
}

type Row = RankedPassage & { rank: number };

const shade = (row: Row) => (row.dropped ? "secondary" : "primary");

function columns(t: Labels): TableColumn<Row>[] {
  const number = (key: string, header: string, width: number, show: (row: Row) => React.ReactNode) =>
    ({
      key,
      header,
      width: { type: "pixel", value: width },
      align: "end",
      renderCell: (row: Row) => (
        <Text hasTabularNumbers color={shade(row)}>
          {show(row) ?? "—"}
        </Text>
      ),
    }) as TableColumn<Row>;
  return [
    {
      key: "section",
      header: t.trace.passage,
      renderCell: (row) => (
        <VStack>
          <Text maxLines={1} color={shade(row)}>
            {row.section.split(" > ").at(-1)}
          </Text>
          {row.dropped && <VisuallyHidden>{t.trace.underCutoff}</VisuallyHidden>}
          <Text type="supporting" maxLines={1}>
            {row.company} · {row.report}
          </Text>
        </VStack>
      ),
    },
    number("dense", "Dense", 60, (row) => row.dense),
    number("bm25", "BM25", 56, (row) => row.bm25),
    number("fusion", "RRF", 48, (row) => row.fusion),
    number("rank", "Rerank", 68, (row) => (
      <>
        {row.rank < row.fusion && <Icon icon="arrowUp" size="xsm" color="success" label={t.trace.movedUp} />} {row.rank}
      </>
    )),
    number("score", "Score", 64, (row) => row.score?.toFixed(2)),
  ];
}
