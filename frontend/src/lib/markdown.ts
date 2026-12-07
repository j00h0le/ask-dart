/**
 * Bold text that starts or ends with a symbol and touches Korean, as in `**13.07%**입니다`, is not bold in
 * standard markdown (CommonMark's flanking rule, made for languages with spaces between words), and the
 * asterisks show. A zero-width space inside the markers makes it count as a word.
 * https://spec.commonmark.org/0.31.2/#right-flanking-delimiter-run
 */
export const boldBesideKorean = (markdown: string) =>
  markdown.replace(/\*\*([^*\n]+)\*\*/g, (whole, text: string) =>
    /^\s|\s$/.test(text) ? whole : `**​${text}​**`,
  );
