import type { CitationSource } from "@astryxdesign/core/Citation";
import { useStreamingText } from "@astryxdesign/core/hooks";
import { Markdown } from "@astryxdesign/core/Markdown";
import { createContext, useContext, useEffect, useMemo } from "react";

import type { Final, Source } from "@/lib/ask";
import { citationLabel, lastOfEachRun, splitGroups } from "@/lib/citations";
import { boldBesideKorean } from "@/lib/markdown";

/** A source and the label the answer shows for it. */
export type Cited = { source: Source; label: string };

export const OpenSource = createContext<(cited: Cited, opener: HTMLElement) => void>(() => {});

type Props = {
  result: Final;
  /** The question's place in the conversation, from 1. */
  turn: number;
  isTyping: boolean;
  /** The whole answer is on screen, or the visitor wants it to be. */
  onTyped: () => void;
};

/** The answer's markdown, its `[id]`s labelled buttons that open their source. It arrives whole, checked, and
 * is typed out; a click or a key shows the rest. `useStreamingText` types nothing for visitors who prefer
 * reduced motion. */
export function Answer({ result, turn, isTyping, onTyped }: Props) {
  const sources = useMemo(
    () =>
      Object.fromEntries(
        result.sources.map((source, i) => {
          const title = [source.company, source.report || source.period, source.section].filter(Boolean).join(" · ");
          return [source.id, { title, cited: { source, label: citationLabel(turn, i) } }];
        }),
      ),
    [result, turn],
  );
  const text = useMemo(() => {
    const { answer, sources } = result;
    return boldBesideKorean(lastOfEachRun(splitGroups(answer, sources), sources));
  }, [result]);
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

/** Astryx's citation is a numbered badge that links to a page; this one is a plain footnote mark ("2a") that
 * opens the source beside the answer. `Markdown` hands back the
 * object it was given in `sources`, so `cited` is there. */
function CitationButton({ source }: { source: CitationSource & { cited?: Cited } }) {
  const open = useContext(OpenSource);
  const { cited, title } = source;
  if (!cited) return null;
  return (
    <button
      type="button"
      className="citation"
      aria-label={`${cited.label}: ${title}`}
      title={title}
      onClick={(event) => open(cited, event.currentTarget)}
    >
      {cited.label}
    </button>
  );
}
