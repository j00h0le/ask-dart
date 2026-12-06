#!/usr/bin/env bash
# UserPromptSubmit hook: when a message starts a planning or build step, remind Claude which
# skills CLAUDE.md says to load first and what ends a task. Claude Code picks skills from their
# descriptions only, and the agent-skills plugin leaves its session-start router off on Claude
# Code on purpose, so without this reminder CLAUDE.md's "Skill moments" rely on Claude remembering.
#
# Reads the hook JSON on stdin; prints a hook envelope with extra context, or nothing.
# Exits 0 except for one case: a message starting with a bare `/plan` is blocked (exit 2), because
# that name is also Claude Code's built-in plan mode; planning here is `/agent-skills:plan` (owner,
# 2026-11-27). Claude Code has no setting to turn a built-in command off, so this is the guard
# where the hook sees the message.

prompt=$(jq -r '.prompt // empty' 2>/dev/null)
[ -z "$prompt" ] && exit 0
# First word only, lower-cased, leading spaces dropped. Slash commands may arrive with a plugin prefix.
first=$(printf '%s' "$prompt" | sed -e 's/^[[:space:]]*//' | awk '{print tolower($1)}')
if [ "$first" = "/plan" ]; then
  echo "Use /agent-skills:plan for planning in this project. A bare /plan is Claude Code's built-in plan mode (CLAUDE.md)." >&2
  exit 2
fi
first=${first#/}
first=${first#agent-skills:}

case "$first" in
  plan | planning | planning-and-task-breakdown)
    msg="Planning step (CLAUDE.md). Before writing any task: load agent-skills:planning-and-task-breakdown with the Skill tool and follow its process (vertical slices, checkpoints every 2-3 tasks, at most 3 acceptance checks and ~5 files per task). Keep this project's task format and include everything under 'What every plan includes', with a Skills: line on every task."
    ;;
  build | continue | incremental-implementation)
    msg="Build step (CLAUDE.md). Before touching code: read .ade/state.md, pick the next unchecked task in tasks/todo.md, and load with the Skill tool agent-skills:incremental-implementation and agent-skills:test-driven-development (failing test first), plus any skill the task names or that fits the work (CLAUDE.md 'Skill moments'). Prefer the framework's standard way (CLAUDE.md's first rule). End of task: scripts/check.sh task passes, the docs-freshness sweep is done (CLAUDE.md 'End of every task'), then one commit with the change, its tests, the ticked task and state.md."
    ;;
  *)
    exit 0
    ;;
esac

jq -cn --arg ctx "$msg" '{hookSpecificOutput: {hookEventName: "UserPromptSubmit", additionalContext: $ctx}}'
exit 0
