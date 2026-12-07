import { Citation, type CitationSource } from "@astryxdesign/core/Citation";
import { useStreamingText } from "@astryxdesign/core/hooks";
import { Markdown } from "@astryxdesign/core/Markdown";
import { createContext, useContext, useEffect, useMemo } from "react";

import type { Final, Source } from "@/lib/ask";
import { splitGroups } from "@/lib/citations";
import { boldBesideKorean } from "@/lib/markdown";

/** A source and the number the answer shows for it. */
export type Cited = { source: Source; number: number };

export const OpenSource = createContext<(cited: Cited, opener: HTMLElement) => void>(() => {});

type Props = {
  result: Final;
  isTyping: boolean;
  /** The whole answer is on screen, or the visitor wants it to be. */
  onTyped: () => void;
};

/** The answer's markdown, its `[id]`s numbered buttons that open their source. It arrives whole, checked, and
 * is typed out; a click or a key shows the rest. `useStreamingText` types nothing for visitors who prefer
 * reduced motion. */
export function Answer({ result, isTyping, onTyped }: Props) {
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
  const text = useMemo(() => boldBesideKorean(splitGroups(result.answer, result.sources)), [result]);
  const typed = useStreamingText(text, isTyping);
  useEffect(() => {
    if (!isTyping) return;
    if (typed === text) return onTyped();
    window.addEventListener("click", onTyped);
    window.addEventListener("keydown", onTyped);
    return () => {
      window.removeEventListener("click", onTyped);
      window.removeEventListener("keydown", onTyped);
    };
  }, [isTyping, typed, text, onTyped]);
  return (
    <Markdown
      isStreaming={isTyping} // no half-typed citations or bold marks
      headingLevelStart={2}
      sources={sources}
      citationStyle="number"
      components={{ citation: CitationButton }}
    >
      {typed}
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
    <button type="button" className="citation" onClick={(event) => open(cited, event.currentTarget)}>
      <Citation source={{ title }} number={cited.number} variant="number" />
    </button>
  );
}
