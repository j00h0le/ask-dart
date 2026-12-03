"""The run record: what produced a trace or an eval result (SPEC §10.4, §12.5).

    from backend.llm.record import run_record
    result["run"] = run_record(run_max_usd=args.max_spend)

It holds the git commit (and whether the tree had uncommitted changes), a hash over every prompt file
and the data rule added to each, plus each file's own hash, the model, effort, deadline and price per
role and the caps in force (copied from `backend.llm.settings`), the embedding model and the reranker.
Two results whose records differ in any of these were produced by different systems and are labelled as
such when compared. Schemas are code, so the commit covers them; a dirty tree is marked as such. The
models the APIs actually served, and how many calls fell back, are per call: `CallResult` and
`Budget.summary()`.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path
from typing import Any

from backend.llm import settings
from backend.llm.prompts import DATA_RULE, load_prompt
from backend.search import embed, rerank

REPO_ROOT = Path(__file__).resolve().parents[2]
# The judge's prompt lives under evals/.
PROMPT_GLOBS = ("backend/**/prompts/**/*.md", "evals/**/prompts/**/*.md")


def prompt_files(root: Path = REPO_ROOT) -> list[Path]:
    """Every prompt file: the Markdown in any `prompts/` folder (nested ones too) under backend/ or evals/."""
    return sorted({p for pattern in PROMPT_GLOBS for p in root.glob(pattern)})


def prompts_hash(paths: Iterable[Path], root: Path = REPO_ROOT) -> str:
    """One hash over the data rule and the prompt files' paths and bytes, independent of the order given."""
    digest = hashlib.sha256(DATA_RULE.encode() + b"\0")
    for path in sorted(Path(p).resolve() for p in paths):
        digest.update(path.relative_to(root.resolve()).as_posix().encode() + b"\0")
        digest.update(path.read_bytes() + b"\0")
    return digest.hexdigest()


def git_state(root: Path = REPO_ROOT) -> dict[str, Any]:
    """Commit and dirty flag. Where there is no checkout (a deployed image), `GIT_COMMIT` from the build
    is used and `dirty` is unknown (None)."""

    def git(*args: str) -> str:
        return subprocess.run(["git", *args], capture_output=True, text=True, cwd=root, check=True).stdout

    try:
        # Saved results don't count: each run writes one, which would mark every later run in a batch.
        changes = git("status", "--porcelain", "--", ".", ":(exclude)evals/results")
        return {"commit": git("rev-parse", "HEAD").strip(), "dirty": bool(changes.strip())}
    except (OSError, subprocess.CalledProcessError):
        return {"commit": os.environ.get("GIT_COMMIT") or "unknown", "dirty": None}


def run_record(
    prompt_paths: Iterable[Path] | None = None,
    root: Path = REPO_ROOT,
    run_max_usd: float = settings.RUN_MAX_USD,
) -> dict[str, Any]:
    paths = list(prompt_files(root) if prompt_paths is None else prompt_paths)
    resolved_root = root.resolve()
    return {
        "git": git_state(root),
        "prompts": {
            "hash": prompts_hash(paths, root),
            "data_rule_sha256": hashlib.sha256(DATA_RULE.encode()).hexdigest(),  # added to every prompt
            "files": {
                Path(p).resolve().relative_to(resolved_root).as_posix(): load_prompt(p).sha256 for p in paths
            },
        },
        "models": {
            name: {
                "primary": asdict(role.primary),
                "fallback": asdict(role.fallback) if role.fallback else None,
                "deadline_s": role.deadline_s,
            }
            for name, role in settings.ROLES.items()
        },
        "caps": {
            "question_max_usd": settings.QUESTION_MAX_USD,
            "question_max_seconds": settings.QUESTION_MAX_SECONDS,
            "run_max_usd": run_max_usd,
        },
        "embedding": asdict(embed.ACTIVE),
        "reranker": {
            "model": f"voyage/{rerank.MODEL}",
            # The cutoffs are tied to the instruction text (ADR 0055), so they are part of the system.
            "instruction_sha256": hashlib.sha256(rerank.INSTRUCTION.encode()).hexdigest(),
            "cutoffs": dict(rerank.CUTOFFS),  # pipeline mode's, as every run before task 6b.7 recorded
            "cutoffs_by_mode": {mode: dict(c) for mode, c in rerank.MODE_CUTOFFS.items()},
        },
    }
