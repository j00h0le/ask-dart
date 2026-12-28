# Constraints

The quality bar for Ask DART: what "good enough to commit" means, with numbers.
Agents read this before writing code. Nobody weakens it to make a change pass: fix the code,
or add an Exceptions row with the owner's OK.

Last reviewed: 2026-11-23 by the owner (set up with `/constraints`).

## How the checks run

Every check **blocks**: a failure stops the work until it's fixed (the owner's choice: a warning
nobody reads protects nothing). The commands live in `scripts/check.sh`, which mirrors this file;
if the two disagree, this file wins.

| Stage | Command | When | Budget |
|-------|---------|------|--------|
| Fast | `scripts/check.sh fast <file>` | after every edit (Claude Code post-edit hook in `.claude/settings.json`) | a few seconds, the edited file only |
| Task | `scripts/check.sh task` | end of every `/build` task, before the commit | under 90 seconds (the owner's limit); about 4 s today |
| Full | `scripts/check.sh full` | CI on every push (task 0.3) | no limit |

"Changed" means changed on this branch compared with `main` (committed, staged, unstaged and new
files). CI compares with `origin/main` (`CHECK_BASE=origin/main`).

## Floor (always enforced)

Checked by `scripts/floor_guard.py` on the diff, at task end and in CI. Every move below lowers
the bar, so each one fails the check.

- No new suppression comments: `# noqa`, `# type: ignore`, `# pragma: no cover`, `# nosemgrep`, `# gitleaks:allow`, and the TypeScript and ESLint forms (`@ts-ignore`, `eslint-disable`, ...)
- No unfinished work: `raise NotImplementedError`, an `except` that only passes, `TODO`/`FIXME` in code
- No skipped tests: `pytest.mark.skip`, `skipif`, `xfail`, `pytest.skip()`
- No deleted test files, and no assertions removed from tests that stay. Replacing an assertion with an equal or stricter one is fine: say so in the commit message. The guard pairs an assertion removed with one added in the same diff hunk and lists the pair instead of failing (no script can tell stricter from weaker), so review checks each listed replacement; an assertion with nothing in its place still fails (guard refined 2026-11-26, owner's OK)
- No secrets in source (gitleaks, below)
- This file does not get weakened without the owner's OK: a lowered number, a removed rule or a new Exceptions row is flagged. A loosening the owner approved is listed in `scripts/floor_guard_approved.txt`, reported instead of failed, and the entry is removed once the change is on main
- Written, checked by review: the eval test set (`evals/testset.jsonl`) and corpus snapshot (`evals/corpus_snapshot.json`) are locked (CLAUDE.md). The guard also flags any changed or removed line in either (`locked-eval-edited`); creating them and appending questions stay with review (rule added in build step 3)

## Enforced with numbers

| Dimension | Rule | Checked by | Runs at | Why |
|-----------|------|-----------|---------|-----|
| Lint | Zero errors (rules E, F, I, B, UP, SIM) | `uv run ruff check .` | every edit, task end, CI | Catches real bugs (unused names, risky defaults) in seconds |
| Format | Zero files to reformat | `uv run ruff format --check .` | every edit, task end, CI | One style, so diffs show only real changes |
| Tests | All pass | `uv run pytest` | task end, CI | Proves the code still does what its tests say |
| Coverage: changed lines | At least 80% of changed lines run by a test | `uv run diff-cover .coverage.xml --compare-branch=main --include-untracked --fail-under=80` | task end, CI | Forces a test for new code; 80% leaves room for an untestable line or two |
| Security: code | Nothing at high or above (`ERROR`, `HIGH`, `CRITICAL`) | `semgrep scan --config p/python --json --metrics=off` then `scripts/semgrep_gate.py` | changed files at task end; whole repo in CI | External rules for risky patterns (`shell=True`, `eval`, unsafe XML). Below high is mostly noise |
| Security: secrets | No findings | `gitleaks dir <file> --redact --verbose` (edited/changed files); `gitleaks git --redact --verbose` (full history, CI) | every edit, task end, CI | A leaked DART or Supabase key is the most likely real incident. `--redact` keeps the value out of logs and transcripts |
| Security: dependencies | No known vulnerability in `uv.lock` or `frontend/package-lock.json` | `osv-scanner scan source -r .` | CI | External vulnerability database. Stricter than "high or above" because osv-scanner has no severity filter; noise goes to an Exceptions row with an expiry |
| Frontend: lint, types, tests | All pass | `npm run lint`, `npm run typecheck`, `npm test` in `frontend/` | task end (when a file in `frontend/` changed), CI | Next.js's own lint rules, the compiler, and tests for the code with logic; no coverage number (owner, 2026-12-07) |
| Frontend: build | Builds | `npm run build` in `frontend/` | CI | Some Next.js errors only show in a production build |
| Results table | The layer table in `evals/results/README.md` equals what `evals.report` renders from the saved runs | `uv run python -m evals.report --check` | task end, CI | Scores are generated, never typed, so they can't drift from the runs |
| Docs | No problems: `.ade/state.md` ≤ 25 lines, every ADR indexed, relative links resolve | `uv run python scripts/docs_lint.py` | task end, CI | Keeps the index and state file usable; format rules dropped 2026-12-07 (owner, CLAUDE.md's framework-first rule) |

At least three of these are external opinions (semgrep's rules, gitleaks, the OSV database):
the agent can't make them pass by writing tests that agree with itself.

The check scripts are tested too: `tests/test_floor_guard.py`, `tests/test_semgrep_gate.py` and `tests/test_docs_lint.py`
feed each check a deliberate violation and a clean control.

## Measured, not yet enforced

| Metric | Today (2026-11-24) | Direction |
|--------|-------------------|-----------|
| Project coverage (line, `backend/`) | 92.9% | reported by `pytest --cov`, not enforced (ratchet dropped 2026-12-07, owner) |
| Task check time | ~4 s | must stay under 90 s |

Coverage is measured on `backend/` and `evals/` (`[tool.coverage.run] source` in `pyproject.toml`).

Not set up, and why:
- **Accessibility and page speed**: looked at by hand at the UI's checkpoints (an axe check in the browser), no gate (owner, 2026-12-07).
- **Architecture boundaries**: not picked. The retrieval layer stays as built (CLAUDE.md); framework pieces are welcome elsewhere.
- **Type checking (mypy)**: not picked; revisit when the agent code (step 6a) adds typed state.

## Exceptions

Each exception needs a reason, an owner and an expiry (default 90 days). A new row is flagged by
the floor guard so it gets discussed.

| ID | Rule | Path | Reason | Owner | Expires |
|----|------|------|--------|-------|---------|
| E1 | Security: dependencies | `uv.lock` (`diskcache` 5.6.3, through Ragas); `osv-scanner.toml` | GHSA-w8v5-vhqr-4h9v, medium, no fixed version. It needs write access to a diskcache folder, and nothing here opens one (Ragas's disk cache is off) | Project owner | 2027-03-07 |
| E2 | Security: dependencies | `uv.lock` (`orjson` 3.13.0, through LangGraph's Postgres saver and SDK); `osv-scanner.toml` | PYSEC-2026-4403 to 4406, no fixed version (3.13.0 is the latest). Our code doesn't call orjson, and a visitor's text doesn't reach it: in the installed packages its callers are LangGraph's Postgres store (we use its saver, which doesn't call it), LangGraph's server client, LangSmith's client (off) and PyTorch's profiler (checked 2026-12-16, for the deployment). `uv.lock` is frozen until checkpoint 9. Owner accepted on 2026-12-16, for 30 days, then the same day until 2027-03-15 | Project owner | 2027-03-15 |
| E3 | Security: dependencies | `uv.lock` (`pillow` 13.0.0, through Ragas); `osv-scanner.toml` | GHSA-rr9w-vmjp-9cg9, medium, no fixed version (13.0.0 is the latest). A crafted image can crash a program that divides with Pillow's `ImageMath`. Our code doesn't use Pillow, and no other installed Python package names `ImageMath` (checked 2026-12-28). Owner accepted on 2026-12-28 | Project owner | 2027-03-28 |
