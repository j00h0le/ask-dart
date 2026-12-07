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

/** What the agent read, as markdown that shows it as written: only a filing's tables keep their markup. */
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
