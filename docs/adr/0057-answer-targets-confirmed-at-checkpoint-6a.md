# ADR 0057: Answer targets confirmed at checkpoint 6a: A5 counts the asked figures, A6 basis where gold states one, A8 gated from step 7, A9 set

Date: 2026-12-02 · Status: accepted (owner, 2026-12-02); amended by 0078 (A9's bar is v1's; v2's cost is reported) · Task 6a.20 · Amends ADR 0034 (the answer targets), ADR 0044 decision 9 (A9), SPEC §2

## Context
- SPEC §2's answer targets were drafts to be confirmed or moved at checkpoint 6a, the first answer-level eval. Scores: `evals/results/README.md`, checkpoint 6a sections.
- **A5 scored every gold figure.** A number question passed only if every gold figure appeared, including figures the question didn't ask for: the year-to-date total beside an asked three-month figure (rq-003, rq-004), the amounts behind an asked margin or difference (cmp-002, cmp-012, cmp-015, cmp-016). It measured how much an answer says, and it worked against the figure-first rule (task 6a.19).
- **A6 basis compared null too.** Gold leaves basis null where a question asks for none, but the sets write that differently: the development set leaves it null on refused and clarify questions and on share counts and ratios, the probes write 연결 on theirs. Every basis miss was such a null against the node's 연결 default, except un-005.
- **A8** was missed (full answer p50 10.1 s, p95 20.2 s), on a laptop running BGE-M3 locally, with no streaming. **A9** had no number until a spending limit was set.

## Decision
1. **A5 counts the figures the question asked for.** Figures it didn't ask for are listed in `evals/context_figures.json`, under a rule written in that file: inputs are context when the question names a computed figure gold records; the year-to-date total is context when the question names a three-month span; anything else stays asked. The locked question files are unchanged (owner's choice, so the floor guard keeps guarding them); the change is logged in `evals/README.md`. The all-figures score is reported beside A5 (`numbers_all`). Held-out questions are labelled now, before any held-out run. Target stays **≥ 80%**.
2. **A6 basis is scored where gold states one** (연결 or 별도). Strict basis, null included, is reported beside it. Targets stay **95% / 90% / 90%; ≥ 80%**. The gold labels themselves are not edited.
3. **A1 100%, A2 ≥ 95%, A3 ≥ 90%, A4 ≤ 10% stay.** A3's one miss sits on 19 questions. A4 with gold passages is 0.068, so the gap is search, which 6b's research loop is for.
4. **A8 keeps its numbers and is gated from step 7,** on the deployed simple route with streaming. Steps 6a and 6b report it.
5. **A9: pipeline cost ≤ $0.01 a question at p95**, judge excluded. Today's p95 is about a third of that; the rest is room for 6b's research loops. At the planned $25 monthly Anthropic limit this allows about 2,500 questions.
6. **The held-out set stays reported, not gated** (was A7).
7. `evals.answer rescore` and `evals.understand rescore` recompute a saved run under these rules from what it recorded (the misses, the resolved basis), without re-reading answers or calling a model.

## Alternatives
- **Keep A5 strict and lower its target.** Rejected: the score would still punish short answers, so it couldn't show whether 6b's numbers improve.
- **Mark context figures inside the locked files.** Rejected by the owner: the floor guard fails every check on an edited locked line, with or without approval.
- **Fix gold basis labels file by file.** Rejected for now: it edits locked lines, and the rule gives the same reading.
- **Lower A8 now.** Rejected: 6a's latency isn't what a visitor will feel.

## Consequences
- **A5 rests on the computed figure where the inputs are context.** A short percentage (2.7%, 68.6%) is easier to match by accident than a nine-digit amount, and a margin computed from wrong inputs can round the same. The judge's correctness and the all-figures score sit beside A5 for that reason.
- **The labeller had seen the 2026-12-02 runs.** A fresh-context reviewer checked every multi-figure question against the rule. Three first-draft labels that turned failing questions into passes were reverted (ev-006, pr-k2-t, the "최근 분기" pair qu-002 and rq-007), along with text-002, and the rule was narrowed.
- **A5 covers every question with gold figures,** text and probe questions included, as before.
- **Baseline runs from before task 6a.17** rescore with that run's English matching, since `rescore` reads recorded misses. (Since task L.6b it also looks for each recorded miss again with today's matcher.)
