import { Card } from "@astryxdesign/core/Card";
import { Grid } from "@astryxdesign/core/Grid";
import { Icon } from "@astryxdesign/core/Icon";
import { Link } from "@astryxdesign/core/Link";
import { HStack, VStack } from "@astryxdesign/core/Stack";
import { Table, TableBody, TableCell, TableHeader, TableHeaderCell, TableRow } from "@astryxdesign/core/Table";
import { Heading, Text } from "@astryxdesign/core/Text";
import type { ReactNode } from "react";

import type { HowStep, Labels } from "@/lib/labels";
import { RESULTS_URL, scores } from "@/lib/scores";

// `role="list"` beside it: Safari drops the list from its accessibility tree without the markers
const LIST = { listStyle: "none", margin: 0, padding: 0 };

/** Both pipelines as diagrams: what they share, where they split, and how they scored. */
export function HowItWorks({ t }: { t: Labels }) {
  const { how, pipelines } = t;
  return (
    <VStack gap={10}>
      <VStack gap={2}>
        <Heading level={1}>{how.title}</Heading>
        <Text color="secondary">{how.intro}</Text>
      </VStack>

      <VStack as="section" gap={4}>
        <Heading level={2}>{how.foundationTitle}</Heading>
        <HStack as="ol" role="list" wrap="wrap" gap={3} style={LIST}>
          {how.foundation.map((step, i) => (
            <li key={step.name} style={{ flex: "1 1 200px" }}>
              <Card height="100%">
                <StepText step={{ ...step, name: `${i + 1}. ${step.name}` }} />
              </Card>
            </li>
          ))}
        </HStack>
      </VStack>

      <VStack as="section" gap={4}>
        <Heading level={2}>{how.splitTitle}</Heading>
        <Grid columns={{ minWidth: 300, max: 2 }} gap={8} align="start">
          <VStack gap={4}>
            <PipelineHeading name={pipelines.v1.name} about={how.v1About} />
            <Flow steps={how.v1} />
          </VStack>
          <VStack gap={4}>
            <PipelineHeading name={pipelines.v2.name} about={how.v2About} />
            <Flow
              steps={how.v2}
              first={
                <Card variant="muted">
                  <VStack gap={3}>
                    <Text weight="semibold">{how.loopTitle}</Text>
                    <Flow steps={how.loop} />
                    <Text type="supporting">↺ {how.loopEnds}</Text>
                  </VStack>
                </Card>
              }
            />
          </VStack>
        </Grid>
        <Text color="secondary">{how.endings}</Text>
      </VStack>

      <VStack as="section" gap={4}>
        <Heading level={2}>{how.scoresTitle}</Heading>
        <Text color="secondary">{how.scoresAbout}</Text>
        <ScoreTable t={t} />
        <Text type="supporting">{how.scoresNote}</Text>
        <Link href={RESULTS_URL} isExternalLink>
          {how.fullResults}
        </Link>
      </VStack>
    </VStack>
  );
}

function PipelineHeading({ name, about }: { name: string; about: string }) {
  return (
    <VStack gap={1}>
      <Heading level={3}>{name}</Heading>
      <Text color="secondary">{about}</Text>
    </VStack>
  );
}

/** Steps from top to bottom, an arrow between each two. `first` is a step of its own shape before them. */
function Flow({ steps, first }: { steps: HowStep[]; first?: ReactNode }) {
  const boxes = steps.map((step) => (
    <Card key={step.name}>
      <StepText step={step} />
    </Card>
  ));
  return (
    <VStack as="ol" role="list" gap={2} style={LIST}>
      {(first ? [first, ...boxes] : boxes).map((box, i) => (
        <VStack as="li" key={i} gap={2}>
          {i > 0 && <Icon icon="arrowDown" size="sm" color="secondary" style={{ alignSelf: "center" }} />}
          {box}
        </VStack>
      ))}
    </VStack>
  );
}

function StepText({ step: { name, about } }: { step: HowStep }) {
  return (
    <VStack gap={1}>
      <Text weight="semibold">{name}</Text>
      <Text color="secondary">{about}</Text>
    </VStack>
  );
}

function ScoreTable({ t: { how, pipelines, seconds } }: { t: Labels }) {
  const percent = (share: number) => `${Math.round(share * 100)}%`;
  const rows: [string, (of: (typeof scores)["v1"]) => string][] = [
    [how.scores.outcome, (s) => percent(s.outcome)],
    [how.scores.figures, (s) => percent(s.figures)],
    [how.scores.refusals, (s) => s.refusals],
    [how.scores.falseRefusals, (s) => percent(s.falseRefusals)],
    [how.scores.seconds, (s) => seconds(s.seconds)],
    [how.scores.usd, (s) => `$${s.usd}`],
  ];
  return (
    <Table aria-label={how.scoresTitle}>
      <TableHeader>
        <TableRow>
          <TableHeaderCell scope="col">{how.measure}</TableHeaderCell>
          <TableHeaderCell scope="col">{pipelines.v1.name}</TableHeaderCell>
          <TableHeaderCell scope="col">{pipelines.v2.name}</TableHeaderCell>
        </TableRow>
      </TableHeader>
      <TableBody>
        {rows.map(([name, show]) => (
          <TableRow key={name}>
            <TableCell role="rowheader">{name}</TableCell>
            {[scores.v1, scores.v2].map((of, i) => (
              <TableCell key={i}>
                <Text hasTabularNumbers>{show(of)}</Text>
              </TableCell>
            ))}
          </TableRow>
        ))}
      </TableBody>
    </Table>
  );
}
