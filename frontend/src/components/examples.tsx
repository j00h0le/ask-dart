import { ClickableCard } from "@astryxdesign/core/ClickableCard";
import { Grid } from "@astryxdesign/core/Grid";
import { VStack } from "@astryxdesign/core/Stack";
import { Text } from "@astryxdesign/core/Text";

import type { Mode } from "@/lib/ask";
import type { Labels } from "@/lib/labels";

type Props = { onAsk: (question: string, mode: Mode) => void; t: Labels };

/** Questions to start with; a click asks one. */
export function Examples({ onAsk, t }: Props) {
  return (
    <Grid columns={{ minWidth: 240 }} gap={3}>
      {t.examples.map(({ kind, question, mode }) => (
        <ClickableCard key={question} label={question} variant="muted" padding={3} onClick={() => onAsk(question, mode)}>
          <VStack gap={0.5}>
            <Text type="supporting">{kind}</Text>
            <Text>{question}</Text>
          </VStack>
        </ClickableCard>
      ))}
    </Grid>
  );
}
