# ADR 0069: A small lead-following question set, read as description

Date: 2026-12-03 · Status: superseded by ADR 0078 (the set was never written) · Task 6b.10a · Tier 1 · Relates to ADR 0020, 0024, 0054, 0060, 0065

## Context
- A10 (ADR 0060) reads the agent on comparison and multi-year questions, which split into one search per company × period, as 6a's pipeline already does in code. No test-set type marks questions whose next step depends on what the last one found.
- Checkpoint 6b-B's indicative read (`evals/results/README.md`) had the agent up on outcome and correctness but also up on confidently wrong; it says nothing about where an agent should pay most: an answer in a source named only in another.
- The owner added such a set on 2026-12-03 (tasks 6b.10a–c), after watching the agent at 6b-B. Draft reviews (three, on a proposal note now in git history, commit 77b1e68) dropped "explain a change", "cross-check" and a control half. This ADR's own doubt cycle (one) found 20 issues; all are folded in below: the headline now needs the lead followed, the claim names its half, a sign test replaces the noise rule, and the set sits outside every ADR 0060 read.
- Research tools refuse anything outside the question's resolved scope (ADR 0065).

## Decision
1. **Claim (one-sided, fixed now), on the held-out half at step 7:** "on 10 Korean questions written blind, each inside one question's scope, whose second source is named only in the first, the agent followed the lead on N and the pipeline on M (sign test p = …); confidently wrong: a vs b; at [cost, latency]." The development half is reported beside it as in-sample. Stated limit: no out-of-sample agent-vs-pipeline read exists on ordinary single-company questions (ADR 0060 decision 12 covers comparison and multi-year only).
2. **One type, `lead`:** a contract's terms, a project's stage, a subsidiary's figure (not one of the 30 covered companies) or an event's conditions, reached through a name only source A gives.
3. **Gold rule (membership):** two or more gold sources A and B; B's key term is in A's quote; neither B's key term nor its section title's words are in the question; no `also` alternate of B lies in a section the question names. "Scope" is the gold `query` form: named companies and one period, or a date range for an event variant. A fresh reviewer checks every question against the rule and that its wording is as specific as the development test set's.
4. **Headline measure, code-scored: "followed"** = outcome matches the gold (`answer` or `partial`) **and** the answer cites a stored chunk containing B's quote or an alternate (containment, ADR 0024). Beside it: outcome, numbers where gold has figures, confidently wrong, judge correctness labelled "judge not checked on this set" (ADR 0054's 12-answer batches don't fit 10 questions).
5. **Clear or not, fixed now:** exact two-sided sign test on questions where the arms differ on "followed"; p < 0.05 reads "clear", else "no clear difference". At 10 questions that needs about 9 to 1. Counts are always reported.
6. **Behavioural split (description):** from the pipeline answer run's own recorded passages (no extra run): whether B was among the kept passages. Counts per group only; it correlates with the pipeline's result by construction, so no rate is drawn from it.
7. **Feasibility first, blind:** the owner scans the frozen corpus with plain text search (no system tools) for A→B candidates and counts what the scope rule removed. Gate: at least 30 candidates across at least 10 companies. If it fails, the set is dropped; a smaller set needs a new ADR. The result goes under `## Outcome`.
8. **Size and format:** 20 Korean questions, no English duplicates. `set: leads`, `type: lead`, a `split: development | held_out` field (`--half` takes those values on this set), ids unique across files. Gold sources (rcept_no + quote) and a gold answer with the full expected content.
9. **Outside every other read:** `leads` questions are in no ADR 0060 read (A10, keep reads, guards), no SPEC §2 target and no step 7 held-out target; no run mixes them with another set. `evals/README.md` reading rule 1 (headline claims from the development set's paired comparisons) doesn't govern this row; that exception is this ADR's.
10. **Who writes it (ADR 0024 amendment's convention):** a fresh drafter gets the type spec, format, `evals/README.md` and the type × company list, picks its own slots and drafts the held-out half without seeing the scan; the owner writes the development half; the halves share no A filing; the owner checks every answer, source and quote. Stated limits: written after the owner watched the agent; "counts only" for the building agent is a practice, since the files sit in the repo.
11. **Reads (no tuning on either half):**
    - development half: once at checkpoint 6b, after A10's read and the agent's last simplification (ADR 0060 decisions 5, 7), so it informs no keep or A10 decision; final agent and same-commit pipeline, one run each, plus a pipeline oracle run;
    - held-out half: in step 7's held-out run, same commit as ADR 0060 decision 12's pair, one run per arm (this ADR's rule);
    - step 9's re-read is labelled "not out of sample"; nothing is changed for this set.
12. **Traces:** before the lock, the owner hand-reasons one trace per variant on a made-up example under the caps and tools in the code at that time; a variant whose trace can't fit one loop is dropped from the templates.
13. **Eval code (task 6b.10c, before any run):** the format above; a guard on the held-out half keyed on (set, step 7 or 9, mode), state kept in a committed log; a run counts once it saves a full-half result; held-out runs never save partial results, so a stopped run can be rerun; understand runs only inside such an answer run; `--oracle` and `--facts` refused; the main held-out set's guard unchanged; a test for each refusal.
14. **Cost:** development half about $0.4 and 5M Voyage tokens, cut with the indicative reads under the stop rule (`research/findings/6b-spending-plan.md`); the headline half is step 7's, priced there.

## Alternatives considered
- **Three types plus a control half:** two types reach their second source from the question; 8 controls measure nothing the guards don't.
- **Outcome alone as headline:** rewards answering from A alone.
- **Headline on the development half:** owner-written and read first; the blind half is the honest one.
- **Traced anecdotes in step 9's write-up instead:** cheaper, but a reader can't tell they weren't picked.

## Consequences
- One more locked set, a guard and a log; labelling is the owner's time (6b.10b).
- Only a large difference reads clear; the row is reported whichever way it falls.
- A10, ADR 0060's keep rule and its read order are unchanged.
