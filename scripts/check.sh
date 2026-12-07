#!/usr/bin/env bash
# The quality checks from CONSTRAINTS.md, grouped by how often they run.
# CONSTRAINTS.md is the source of truth; this script mirrors it. If they disagree, the file wins.
#
#   scripts/check.sh fast <file>   one edited file: lint, format, secrets            (seconds)
#   scripts/check.sh hook          same, reading the Claude Code PostToolUse JSON on stdin
#   scripts/check.sh task          end of every /build task: fast on the repo, tests with
#                                  coverage, changed-line coverage, semgrep and secrets
#                                  on changed files, floor guard, docs lint, results table
#                                  check; the frontend's lint, types and tests if a file in
#                                  frontend/ changed                                  (< 90 s)
#   scripts/check.sh full          CI: task + whole-repo semgrep + dependency vulnerabilities
#                                  + secrets in the full git history + the frontend's build
#
# Base for "changed": $CHECK_BASE (default main; CI sets origin/main).
# Works with macOS bash 3.2 (no mapfile; no `set -u`, which breaks empty arrays there).
set -o pipefail

cd "$(git rev-parse --show-toplevel)" || exit 2
BASE="${CHECK_BASE:-main}"
SEMGREP_CONFIG="p/python"
FAILED=()

step() { # step <name> <command...>: run, remember failures, keep going so one run shows everything
  local name="$1"; shift
  echo "── $name"
  if ! "$@"; then FAILED+=("$name"); fi
}

finish() {
  if ((${#FAILED[@]})); then
    echo "FAILED: ${FAILED[*]}" >&2
    exit 1
  fi
  echo "All checks passed."
}

secrets_in() { # gitleaks on specific paths, values redacted
  local f rc=0
  for f in "$@"; do
    gitleaks dir "$f" --redact --verbose --no-banner --log-level error --exit-code 1 || rc=1
  done
  return $rc
}

changed_files() { # files changed on this branch (committed, staged, unstaged, untracked) that still exist
  local mb
  mb="$(git merge-base "$BASE" HEAD)" || { echo "no merge base against $BASE" >&2; return 2; }
  { git diff --name-only "$mb" --; git ls-files --others --exclude-standard; } | sort -u |
    while read -r f; do [[ -f "$f" ]] && echo "$f"; done
}

semgrep_on() { # semgrep_on [--allow-empty] <paths...>
  local allow="" report rc
  if [[ "${1:-}" == "--allow-empty" ]]; then allow="--allow-empty"; shift; fi
  if (($# == 0)); then echo "no Python files changed"; return 0; fi
  report="$(mktemp -t semgrep.XXXXXX)"
  semgrep scan --config "$SEMGREP_CONFIG" --json --metrics=off --quiet "$@" >"$report"
  rc=$?
  if ((rc != 0 && rc != 1)); then echo "semgrep could not run (exit $rc)" >&2; rm -f "$report"; return 2; fi
  uv run --quiet python scripts/semgrep_gate.py "$report" $allow
  rc=$?
  rm -f "$report"
  return $rc
}

fast_file() {
  local f="$1"
  [[ -f "$f" ]] || return 0
  case "$(cd "$(dirname "$f")" && pwd -P)/" in # only files inside this repo
    "$(pwd -P)/"*) ;;
    *) return 0 ;;
  esac
  git check-ignore -q "$f" && return 0 # .env, data/raw: never ours to lint, never scanned into a transcript
  local rc=0
  if [[ "$f" == *.py ]]; then
    uv run --quiet ruff check "$f" || rc=1
    uv run --quiet ruff format --check "$f" || rc=1
  fi
  secrets_in "$f" || rc=1
  return $rc
}

case "${1:-}" in
  fast)
    [[ -n "${2:-}" ]] || { echo "usage: check.sh fast <file>" >&2; exit 2; }
    fast_file "$2"
    ;;
  hook)
    file="$(python3 -c 'import json,sys; print(json.load(sys.stdin).get("tool_input",{}).get("file_path",""))')"
    [[ -n "$file" ]] || exit 0
    if ! out="$(fast_file "$file" 2>&1)"; then
      # Exit 2 makes Claude Code show this to the agent and stop until it's fixed.
      printf 'Fast check failed for %s (CONSTRAINTS.md). Fix it before continuing:\n%s\n' "$file" "$out" >&2
      exit 2
    fi
    ;;
  task | full)
    list="$(changed_files)" || exit 2
    CHANGED=() CHANGED_PY=() FRONTEND=""
    while IFS= read -r f; do
      [[ -n "$f" ]] || continue
      CHANGED+=("$f")
      [[ "$f" == *.py ]] && CHANGED_PY+=("$f")
      [[ "$f" == frontend/* ]] && FRONTEND=1
    done <<<"$list"

    step "lint (ruff)" uv run --quiet ruff check .
    step "format (ruff)" uv run --quiet ruff format --check .
    step "tests + coverage report (pytest)" uv run --quiet pytest -q --cov --cov-report=xml:.coverage.xml
    step "changed-line coverage >= 80% (diff-cover)" \
      uv run --quiet diff-cover .coverage.xml --compare-branch="$BASE" --include-untracked --fail-under=80
    step "floor guard" uv run --quiet python scripts/floor_guard.py --base "$BASE"
    step "docs lint" uv run --quiet python scripts/docs_lint.py
    step "results table matches the runs" uv run --quiet python -m evals.report --check
    if [[ -n "$FRONTEND" || "$1" == full ]]; then # needs `npm ci` in frontend/ first
      step "frontend lint (eslint)" npm --prefix frontend run --silent lint
      step "frontend types (tsc)" npm --prefix frontend run --silent typecheck
      step "frontend tests (vitest)" npm --prefix frontend run --silent test
    fi
    if [[ "$1" == task ]]; then
      step "semgrep on changed files" semgrep_on --allow-empty ${CHANGED_PY[@]+"${CHANGED_PY[@]}"}
      step "secrets in changed files (gitleaks)" secrets_in ${CHANGED[@]+"${CHANGED[@]}"}
    else
      step "frontend build (next)" npm --prefix frontend run --silent build
      step "semgrep on the repo" semgrep_on backend tests scripts
      step "dependency vulnerabilities (osv-scanner)" osv-scanner scan source -r .
      step "secrets in git history (gitleaks)" gitleaks git --redact --verbose --no-banner --log-level error --exit-code 1
    fi
    finish
    ;;
  *)
    echo "usage: check.sh fast <file> | hook | task | full" >&2
    exit 2
    ;;
esac
