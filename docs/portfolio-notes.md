# Portfolio notes

Framing and talking points for step 9's write-up, README and case-study page (SPEC §14). Scores live in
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
  set holds few of those; real users of a hosted version may ask more.

## The story to tell

- Industry rule of thumb: agentic RAG for complex, multi-step questions across sources; a fixed
  pipeline for speed, low cost and predictable lookups. This project measured where its own questions
  fall instead of assuming.
- Two pipelines on one foundation: the same filings, chunks, search and reranker, so the difference is
  what happens between the question and the answer. They also run on different models: say so.
- Headline: what each search layer added, and where v1 and v2 differ by question type, with cost,
  latency and intervals. No winner.
- v2 also writes reports, which v1 can't.

The v1–v2 numbers and what they mean: [`docs/COMPARISON.md`](COMPARISON.md).

## Bookmark: the case-study page (paused 2026-12-08)

*Superseded 2026-12-15: the page is built in the portfolio repo with the final scores (task 9.9). What follows is the draft, kept as history; its {score} and [validate] marks were settled there.*

The page will be one project on the owner's portfolio site, a separate repo with its own design. Its
"Product, System, Insight" sections are placeholders; each project can have its own.

**Proposed sections, not decided yet** (numbers in brackets: the outline below)
- Opening: the cost question, a two-sentence answer, three numbers (1)
- 1\. A number you can trace: who needs this and why filings are hard (2, 4)
- 2\. One foundation: the shared filings and search, layer by layer (5)
- 3\. Two ways to answer: one question traced through both (6)
- 4\. What the extra cost buys: results by question type, with cost (7, 8)
- 5\. How each one fails: two or three real failures (9)
- 6\. When my scoring was wrong (10)
- 7\. Which one I'd use: by job, then limits and next steps (11, 13, part of 12)
- Left out for now: other tools (3, untested) and how it might make money (part of 12)

**Still to settle:** these sections; the role and dates shown; the main user; readable images on phones;
the site's home-page tags, which name the placeholder sections. A throwaway prototype and its screenshots are in
`data/portfolio-prototype/` (git-ignored; it still uses the placeholder sections).

## Page outline (draft, 2026-12-08)

One long web page: the business question leads, the engineering is the evidence. **[validate]** marks a
claim about users or the market that nobody has checked yet. **{score}** is a number to fill in from
checkpoint 6b's section of [`evals/results/README.md`](../evals/results/README.md) when the page is written.
`[Brackets]` are visuals to make.

> **When is an AI agent worth {score} times the cost?**
> Analysts can't use a number they can't trace. I built two AI systems that answer questions about Korean
> company filings and cite their sources, then measured which one is worth paying for, and when.

**1. Opening**
- The headline and a two-sentence answer
- v1 and v2 side by side: figures right {score}, correct refusals {score}, average cost per question {score}
- `[Buttons: demo video, GitHub; live demo later (ADR 0080)]` `[Screen recording: one question, both systems]`

**2. Who this is for, and why** ("this would be useful for X because…")

| User | Job | Why this helps |
|---|---|---|
| Equity and credit analysts | Pull and compare figures across companies | Each number links to its filing, so checking is quick |
| Corporate strategy and IR teams | Track competitors' risks, buybacks and investments | Covers text and events, not just financial tables |
| Auditors and compliance teams | Confirm what was disclosed, and where | Says when it can't find something |
| Global investors who don't read Korean | Understand Korean filings | Ask in English, get sources in the Korean original |

- Pick one main user. Suggested: analysts, whose questions match the test set **[validate]**
- `[Before and after: finding one figure by hand vs asking]` Time a few real tasks; don't estimate.

**3. Why not use what already exists?**

| Alternative | Likely gap **[validate]** |
|---|---|
| DART's own site | You find and read the documents yourself |
| Financial data terminals | Strong on standard figures, less so on questions about the text |
| General AI chatbots | Sources and coverage are harder to control |

- `[Same five questions asked of each, with real results]`

**4. Why it's hard**
- Long Korean documents, mixed units, consolidated vs separate statements, corrected reports
- The business risk: a confident wrong number costs more than "I couldn't find it"
- `[Annotated filing table with the traps marked]`

**5. What I built**
- The corpus: companies, filings and searchable passages {score}
- `[Architecture diagram: DART → database → search → v1/v2 → UI]`
- `[Step chart: how much each search layer added]` {score}

**6. Two ways to answer**
- `[Side-by-side diagram: v1 as an assembly line, v2 as a researcher with five tools]`
- `[One question traced through both]`

**7. Can you trust it?**
- The test questions, the held-out set, and how the scoring works
- `[Bar chart with error bars: results by question type]`
- `[Table: targets met and missed]`

**8. What does it cost?**
- `[Table: AI model cost of 10,000 questions a month, all v1, all v2, and 80% v1 with 20% v2]` {score}.
  Average cost per question × volume, without hosting or other running costs. The mix is an idea, not built.
- `[Scatter chart: cost vs figures right]`
- The takeaway: if v2 saves an analyst minutes, accuracy matters more than model cost **[validate]**. At
  high volume or in a free product, v1's price matters more.

**9. How it fails, and what that means for users**
- v1 is too cautious, which wastes time. v2 is too helpful, which risks misleading someone.
- `[Four real failures, including v2's figure 1,000 times too high]`
- So users should open the source before relying on a number. It's a research tool, not investment advice.

**10. When my evaluation was wrong**
- Correct answers were scoring 0: how I noticed, proved why and fixed it
- Why a business should care: bad measurement leads to buying or shipping the wrong system
- `[Before and after chart]`

**11. My recommendation**
- `[Decision flowchart: which system for which job]`
- High volume and predictable → v1; messy or multi-step → v2 (needs the research question set below). Which
  one fits which job, not a winner.

**12. From project to product**
- Already built: cost and time limits, rate limits, logs, traces, tests
- A company would also need: all listed companies, faster updates, user accounts, security and legal review
- How it might make money: per-seat subscription, or an API for existing research tools **[validate]**
- What to measure in a pilot: time saved per task, how often sources are opened, corrections reported,
  weekly return use

**13. Decisions, limits and next steps**
- Three or four key trade-offs, then honest limits: one run each, small groups, few research-style questions

### Questions a reader will ask

| Question | Ready to answer? |
|---|---|
| How accurate is it, and what does it cost? | Yes, from one run each, with that limit stated (ADR 0080) |
| What happens when it's wrong? | Yes |
| Is it better than a general chatbot? | No: needs the five-question test |
| Does it save time? | No: needs timed tasks |
| Would anyone use it? | No: needs user conversations |
| Does the agent pay off on real research? | Yes, on 24 research questions, one run each (task L.19, `evals/results/README.md`) |

**Cheapest big improvement:** show the demo to three to five people who read filings for work, and time
them on a few tasks.

**Open:** the main reader. For AI engineering roles, shorten 2, 3 and 12 and expand 5–7 and 10; for product
and business roles, the reverse.
