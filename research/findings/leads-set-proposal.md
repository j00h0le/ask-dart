# Proposal: a lead-following question set (draft v4, not approved)

Status: draft for the owner, 2026-12-03. Three fresh-context doubt cycles ran on v1–v3 (findings folded in
below); v4's round-3 fixes have **not** been reviewed again. Nothing here is in `tasks/plan.md` or
`tasks/todo.md` yet. If approved, the decisions move to a new ADR and this note is deleted.

## What it is

A new locked set, `evals/leads.jsonl`, beside the probe and notes sets: Korean questions whose answer sits in a
source named only in another source. One reported row, pipeline vs agent, **description, not a verdict**.
A10, ADR 0060 and the spending plan's cut order are unchanged.

## Decisions

1. **Claim (one-sided, fixed now):** "on questions within one company and period whose second source is named
   only in the first, the agent answered N of 10 better and M worse than the pipeline, at [cost, latency]."
   Whether the agent loses on ordinary questions comes from A10, ADR 0060's guards and decision 12, not from
   this set. The scope limits (one period, named companies) are part of the claim's text.
2. **One type, "follow a lead":** a contract's terms, a project's stage, a subsidiary's figure or an event's
   conditions, reached through a name only source A gives. "Explain a change" and "cross-check" are left out:
   their second source is reached from the question itself.
3. **Gold rule (membership):** two or more gold sources A and B; B's key term is in A's quote and not in the
   question; B inside the question's resolved scope (named companies, one period, event filings only if the
   question's dates cover them), since tools refuse anything else (`backend/agent/tools.py` `Scope`). A fresh
   reviewer checks every question against it and checks wording is as specific as the development test set's.
4. **Behavioural split (description):** at each read's commit, a retrieval-only pipeline run records whether B
   is in the search node's top k (k named in the ADR). Group sizes are reported; no group result is drawn under 5.
5. **Feasibility first, done blind:** the owner or the fresh drafter scans the frozen corpus with plain text
   search (no system tools) for A→B candidates and checks overlap with the existing held-out set. The building
   agent sees counts only. Gate: at least 30 candidates across at least 10 companies, else the set shrinks to
   what exists or is dropped. The scan counts candidates the one-period rule removed.
6. **Size:** 20 questions, 10 development and 10 held-out, Korean only (stated). Gold sources (rcept_no + quote)
   and a gold answer with the full expected content.
7. **Who writes it (ADR 0024 amendment's convention):** the owner writes and freezes the templates; a fresh
   drafter (only templates, format, slot sheet) drafts the held-out half; the owner writes the development half;
   the owner checks every answer, source and quote. Stated limit: "unseen questions, seen templates", written
   after the owner watched the agent at checkpoint 6b-B.
8. **Reads (no tuning on either half):**
   - development half: first read at checkpoint 6b, after the binding keep reads, on the final agent and
     same-commit pipeline, one run each, plus pipeline oracle. Inside decision 11's window, so no amendment.
   - held-out half: step 7's held-out run, same commit and rule as decision 12's pair (one run per arm).
   - step 9's re-read is labelled "not out of sample" (step 7's results may have been acted on).
   - a component dropped on development questions is not reopened by this set.
9. **Headline metric, fixed now:** outcome and numbers (code-scored, no judge). Judge correctness is a side
   measure, checked by ADR 0054's procedure as written (blind fresh-agent scorer, hidden control claims, kappa
   resampled by question); under 5 items in the rarer class it is reported as "judge unchecked on this set".
10. **Honest power, stated in advance:** two 6a runs a commit apart moved 6 of 30 questions (ADR 0060 context),
    so about 2 of 10 can move by noise alone. Reported as counts (better or worse); a net difference under 4 of
    10 is described as "no clear difference".
11. **Worked traces:** one hand-reasoned trace per variant under today's caps (per loop: 4 searches, 6 turns,
    4 calls per turn), without `read_section` / `get_table`. No system runs on candidate questions before the
    set is locked.
12. **Eval code (its own Tier 1 task, before any run):** set and type in `evals/testset.py`; `FILES` entry with ids
    unique across files (tested); `--half` on this set; held-out answer and understand paths in `evals.answer`
    and `evals.understand`; a guard keyed on (step 7 or 9, mode, complete run at one commit) that allows each
    mode once per step, lets a crashed partial run be replaced, and refuses `--oracle` / `--facts` on held-out;
    a test for each refusal.
13. **Cost:** development half at checkpoint 6b ≈ $0.4 and ≈ 5M Voyage tokens, inside checkpoint 6b's rows; step 7
    and 9 runs priced with those steps. Any change to the cut order needs the owner's OK, recorded in the plan.

## Open for the owner

- Whether the set is worth the labelling time at this size (decision 10's honesty), or step 9's write-up uses a
  few traced lead-following examples instead, labelled as anecdotes.
- Headline metric: outcome + numbers (decision 9) or judge correctness.
- The screening-tool question (separate; tied to 6b.10).
