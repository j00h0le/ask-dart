# Portfolio notes

Framing and talking points for step 9's write-up, README and portfolio card (SPEC §14). Scores live in
[`evals/results/README.md`](../evals/results/README.md); this file links to them and never restates them.

## The baseline is not naive RAG

Target A10 ("the agent must beat the pipeline", SPEC §2) compares the agent with a strong, carefully
measured pipeline, not with textbook RAG. Say this up front, so a small or zero agent gain reads as a
result, not a failure.

**Textbook RAG:** embed the question, fetch the 5–10 most similar chunks, paste them into a prompt,
answer.

**Our 6a pipeline** (an "advanced" or "modular" RAG pipeline: every step fixed in code, the same order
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
who decides: in the pipeline, code runs every step; in the agent (6b), the model chooses its own
searches and tool calls, under caps enforced in code (ADR 0066, 0067).

## Why the agent has little room on this test set

- **Most misses happen after search, not in it.** The miss split (`evals.answer split`) puts most
  misses on generation or verification and few on search. The oracle run, which hands the system the
  gold passages, scores only slightly above the normal run, so even perfect research would add
  little. Both splits and the oracle runs: `evals/results/README.md`.
- **The multi-step questions have a known shape.** Comparison, multi-year and cross-document questions
  break into one search per company × period, which the pipeline already does in code. On those 30
  questions the 6b.8 paired run found no difference outside noise; checkpoint 6b-B's run over all 123
  tuning questions showed a gain in outcome, one run each (both in `evals/results/README.md`). The
  binding read is checkpoint 6b's.
- **The agent brings its own failure modes:** its own stopping and query wording, per-loop caps that can
  leave a multi-company question empty, and more time and cost per question.
- **Agents help most where the next step depends on the last one:** an empty search to retry with other
  words, a contract mention to follow into its section, figures to check against the notes. The test
  set holds few of those; real users of the deployed app (step 7) may ask more.

## The story to tell

- Industry rule of thumb: agentic RAG for complex, multi-step questions across sources; a fixed
  pipeline for speed, low cost and predictable lookups. This project measured where its own questions
  fall instead of assuming.
- The design that follows: the pipeline as the fast default, the agent only for questions the router
  marks complex (task 6b.11), with the latency and cost of each route reported.
- Headline: what each layer added, measured on a locked test set (`evals/results/README.md`), and an
  honest A10 verdict, whichever way it goes.

**Open:** the A10 verdict and the complex route's numbers come at checkpoint 6b; fill this section from
those runs, with links.
