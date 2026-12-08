"""scripts/skill_reminder.sh: the UserPromptSubmit hook that reminds Claude which skills to load,
and blocks a bare `/plan` (Claude Code's built-in plan mode) in favour of `/agent-skills:plan`."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / "scripts" / "skill_reminder.sh"


def run_hook(prompt: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [str(HOOK)], input=json.dumps({"prompt": prompt}), capture_output=True, text=True, check=False
    )


@pytest.mark.parametrize("prompt", ["/plan", "/plan build step 5", "  /PLAN step 5"])
def test_a_bare_plan_is_blocked_with_a_pointer_to_the_namespaced_skill(prompt):
    result = run_hook(prompt)
    assert result.returncode == 2
    assert "/agent-skills:plan" in result.stderr


def test_the_namespaced_plan_gets_the_planning_reminder():
    result = run_hook("/agent-skills:plan build step 5")
    assert result.returncode == 0
    context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "planning-and-task-breakdown" in context


@pytest.mark.parametrize("prompt", ["/planning-and-task-breakdown", "plan the reranker", "what's the plan?"])
def test_other_messages_mentioning_plan_are_not_blocked(prompt):
    assert run_hook(prompt).returncode == 0


def test_build_still_gets_its_reminder():
    result = run_hook("/build")
    assert result.returncode == 0
    assert "incremental-implementation" in result.stdout


def test_build_reminder_points_to_the_framework_first_rule():
    result = run_hook("/build")
    assert "framework's standard way" in result.stdout
