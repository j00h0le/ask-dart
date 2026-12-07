# Portfolio notes

Framing and talking points for step 9's write-up, README and portfolio card (SPEC §14). Scores live in
[`evals/results/README.md`](../evals/results/README.md); this file links to them and never restates them.

## v1 is not naive RAG

The project compares two pipelines with no winner declared (ADR 0078; A10, SPEC §2). v1 is a strong,
carefully measured pipeline, not textbook RAG. Say this up front, so a small or zero difference reads
as a result, not a failure.

**Textbook RAG:** embed the question, fetch the 5–10 most similar chunks, paste them into a prompt,
answer.

**v1** (an "advanced" or "modular" RAG pipeline: every step fixed in code, the same order
every time):
- **Before search:** query understanding makes a follow-up standalone and writes 1–3 queries in the
  filings' own terms; code resolves companies, periods and statement basis, or asks back or refuses.
  Then one search per company × period, so a comparison never mixes its sides.
- **Search:** metadata filters, hybrid keyword + vector search merged with RRF, a multilingual reranker
  with a measured score cutoff (ADR 0055), and DART's structured financials beside the text.
- **After search:** generation that cites every claim, claim and number verification, and an
  answer / partial / refuse outcome decided by what survives the check (ADR 0007, 0021).
- **Underneath:** section-aware chunks with units attached and a header naming company, period and
  section.

Most of these are what the literature calls "advanced" or "agentic" RAG techniques. The difference is
who decides: in v1, code runs every step; in v2, the model chooses its own searches and tool calls,
under limits enforced in code (ADR 0078).

## Why an agent has little room on this test set

Measured on v1 and the staged agent (ADR 0078), before v2; checkpoint 6b reads it again for v1 and v2.

- **Most misses happen after search, not in it.** The miss split (`evals.answer split`) puts most
  misses on generation or verification and few on search. The oracle run, which hands the system the
  gold passages, scores only slightly above the normal run, so even perfect research would add
  little. Both splits and the oracle runs: `evals/results/README.md`.
- **The multi-step questions have a known shape.** Comparison, multi-year and cross-document questions
  break into one search per company × period, which the pipeline already does in code. On those 30
  questions the 6b.8 paired run found no difference outside noise; checkpoint 6b-B's run over all 123
  tuning questions showed a gain in outcome, one run each (both in `evals/results/README.md`).
- **The agent brings its own failure modes:** its own stopping and query wording, per-loop caps that can
  leave a multi-company question empty, and more time and cost per question.
- **Agents help most where the next step depends on the last one:** an empty search to retry with other
  words, a contract mention to follow into its section, figures to check against the notes. The test
  set holds few of those; real users of the deployed app (step 7) may ask more.

## The story to tell

- Industry rule of thumb: agentic RAG for complex, multi-step questions across sources; a fixed
  pipeline for speed, low cost and predictable lookups. This project measured where its own questions
  fall instead of assuming.
- Two pipelines on one foundation: the same filings, chunks, search and reranker, so the difference is
  what happens between the question and the answer. They also run on different models: say so.
- Headline: what each search layer added, and where v1 and v2 differ by question type, with cost,
  latency and intervals. No winner.
- v2 also writes reports, which v1 can't.

**Open:** the v1–v2 numbers come at checkpoint 6b; fill this section from those runs, with links.
