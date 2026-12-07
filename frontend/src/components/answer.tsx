import { Citation, type CitationSource } from "@astryxdesign/core/Citation";
import { Markdown } from "@astryxdesign/core/Markdown";
import { createContext, useContext, useMemo } from "react";

import type { Final, Source } from "@/lib/ask";
import { splitGroups } from "@/lib/citations";
import { boldBesideKorean } from "@/lib/markdown";

/** A source and the number the answer shows for it. */
export type Cited = { source: Source; number: number };

export const OpenSource = createContext<(cited: Cited) => void>(() => {});

/** The answer's markdown, its `[id]`s numbered buttons that open their source. */
export function Answer({ result }: { result: Final }) {
  const sources = useMemo(
    () =>
      Object.fromEntries(
        result.sources.map((source, i) => {
          const title = [source.company, source.report || source.period, source.section].filter(Boolean).join(" · ");
          return [source.id, { title, cited: { source, number: i + 1 } }];
        }),
      ),
    [result],
  );
  return (
    <Markdown headingLevelStart={2} sources={sources} citationStyle="number" components={{ citation: CitationButton }}>
      {boldBesideKorean(splitGroups(result.answer, result.sources))}
    </Markdown>
  );
}

/** Astryx's citation links to a page; this one opens the source beside the answer. `Markdown` hands back the
 * object it was given in `sources`, so `cited` is there. */
function CitationButton({ source }: { source: CitationSource & { cited?: Cited } }) {
  const open = useContext(OpenSource);
  const { cited, title } = source;
  if (!cited) return null;
  return (
    <button type="button" className="citation" onClick={() => open(cited)}>
      <Citation source={{ title }} number={cited.number} variant="number" />
    </button>
  );
}
