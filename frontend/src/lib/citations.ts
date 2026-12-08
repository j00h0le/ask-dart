import type { Source } from "./ask";
import type { Labels } from "./labels";

/** `[a, b]` as `[a][b]`, so `Markdown` sees one citation for each; brackets that cite nothing stay. */
export function splitGroups(markdown: string, sources: Source[]) {
  const ids = new Set(sources.map((s) => s.id));
  return markdown.replace(/\[([^[\]\n]+)\](?!\()/g, (whole, inside: string) => {
    const tokens = inside.split(/[,;]/).map((token) => token.trim());
    return tokens.every((token) => ids.has(token)) ? tokens.map((id) => `[${id}]`).join("") : whole;
  });
}

/** "2c": the third source of the second question's answer, so no two answers in a chat share a label. */
export function citationLabel(turn: number, index: number) {
  let letters = "";
  for (let n = index; n >= 0; n = Math.floor(n / 26) - 1) letters = String.fromCharCode(97 + (n % 26)) + letters;
  return `${turn}${letters}`;
}

/** Where a line or table cell cites the same source several times in a row, only the last citation stays,
 * and each sits right after its text. The last then covers the sentences before it, one that
 * cited nothing included (owner, 2026-12-07). Takes `splitGroups`' markdown. */
export function lastOfEachRun(markdown: string, sources: Source[]) {
  const known = new Set(sources.map((s) => s.id));
  const within = (text: string) => {
    const places = [...text.matchAll(/ *((?:\[[^[\]\n]+\])+)(?!\()/g)].flatMap((match) => {
      const ids = [...new Set(match[1].slice(1, -1).split("]["))];
      return ids.every((id) => known.has(id)) ? [{ match, ids, key: [...ids].sort().join() }] : [];
    });
    let out = "";
    let end = 0;
    places.forEach(({ match, ids, key }, i) => {
      out += text.slice(end, match.index);
      end = match.index + match[0].length;
      if (places[i + 1]?.key === key) return;
      if (/^\s*(?:[-*+]|\d+[.)])?$/.test(out)) out += match[0].slice(0, -match[1].length); // a list marker needs its space
      out += ids.map((id) => `[${id}]`).join("");
    });
    return out + text.slice(end);
  };
  return markdown
    .split("\n")
    .map((line) => (line.trimStart().startsWith("|") ? line.split("|").map(within).join("|") : within(line)))
    .join("\n");
}

/** What the model read, as markdown that shows it as written: only a filing's tables keep their markup. */
export function agentRead(source: Source, t: Labels) {
  if (source.kind === "passage") return asWritten(source.text);
  return source.text
    .split("\n")
    .map((line) =>
      line
        .replace(/^\S+[#:]\S+ \| /, "") // a fact starts with its id
        .replace(/\[[^\]\s]*[#:][^\]\s]*\] ?/g, "")
        .replace(/^formula: (?:[a-z_]+: )?/, `${t.formula}: `) // without the operation's name in code
        .replace(/^inputs:$/, `${t.inputs}:`)
        .replace(/^the numbers copied from it are in the formula$/, t.copiedNumbers),
    )
    .map(asWritten)
    .join("\n\n");
}

// a backslash before | is the table's own
const asWritten = (text: string) => text.replace(/\\(?!\|)|[`*_~[\]<!#&]/g, "\\$&");
