"""The issue parent note workflow (issue #699, Feature #856 F4.1, F4.5): triggers, concurrency, guard, token.

The workflow file is read as text, as ``test_dispatcher_workflow_step.py`` reads ``dispatcher.yml``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

WORKFLOW = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "issue-parent-note.yml"


@pytest.fixture(scope="module")
def text() -> str:
    return WORKFLOW.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def code(text: str) -> str:
    """The workflow without its comment lines."""

    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))


def step_block(code: str, name: str) -> str:
    start = code.index(f"- name: {name}")
    nxt = code.find("\n      - name:", start + 1)
    return code[start:] if nxt == -1 else code[start:nxt]


def test_it_runs_on_the_issues_events_opened_and_labeled(code: str) -> None:
    assert re.search(r"^on:\n  issues:\n    types: \[opened, labeled\]\n", code, re.M)
    assert not re.search(r"^\s+(edited|schedule|workflow_dispatch|issue_comment)\b", code, re.M)


def test_a_labeled_event_counts_only_for_a_story_task_or_bug_label(code: str) -> None:
    condition = re.search(r"^    if: (.+)$", code, re.M).group(1)
    assert "github.event.action == 'opened'" in condition
    for label in ("type:story", "type:task", "type:bug"):
        assert f'"{label}"' in condition
    assert "github.event.label.name" in condition
    assert "type:epic" not in condition and "type:feature" not in condition


def test_the_concurrency_group_is_on_the_job_behind_its_if_not_on_the_workflow(code: str) -> None:
    assert not re.search(r"^concurrency:", code, re.M)  # a workflow-level group lets a skipped run cancel a waiting one
    job = re.search(r"^  note:\n((?:    .*\n|\n)+)", code, re.M).group(1)
    assert job.index("    if:") < job.index("    concurrency:") < job.index("    runs-on:")
    block = re.search(r"^    concurrency:\n((?:      .+\n)+)", job, re.M).group(1)
    assert re.search(r"group: .*github\.event\.issue\.number", block)
    assert re.search(r"^      cancel-in-progress: false$", block, re.M)


def test_there_is_no_schedule_wait_or_debounce(code: str) -> None:
    assert "debounce" not in code.lower() and "sleep" not in code and "schedule" not in code
    assert "cron" not in code


def test_the_pause_guard_gates_every_step_that_calls_github(code: str) -> None:
    guard = step_block(code, "Guard — check DISPATCHER_ENABLED")
    assert "bash scripts/dispatcher-workflow-step.sh guard" in guard and "vars.DISPATCHER_ENABLED" in guard
    for name in ("Create the App installation token", "Comment on the missing placement line"):
        assert "if: steps.guard.outputs.enabled == 'true'" in step_block(code, name)


def test_it_writes_with_the_app_token_and_never_the_project_token(code: str) -> None:
    assert "PROJECT_TOKEN" not in code
    assert "actions/create-github-app-token" in step_block(code, "Create the App installation token")
    run = step_block(code, "Comment on the missing placement line")
    assert "GH_TOKEN: ${{ steps.app-token.outputs.token }}" in run
    assert 'scripts/hpw dispatcher missing-parent-note --repo "$REPO" --issue "$ISSUE_NUMBER"' in run


def test_the_issue_number_reaches_the_command_through_env_and_the_payload_is_not_read(code: str) -> None:
    run = step_block(code, "Comment on the missing placement line")
    assert "ISSUE_NUMBER: ${{ github.event.issue.number }}" in run
    assert "${{" not in run.split("run:")[1]  # no expression inside the shell line
    for payload in ("github.event.issue.body", "github.event.issue.labels", "github.event.issue.state", "toJSON(github.event"):
        assert payload not in code


def test_it_posts_nothing_else(code: str) -> None:
    for word in ("slack", "SLACK", "gh issue edit", "gh label", "gh project", "add-labels"):
        assert word not in code
    assert "permissions:\n  contents: read" in code
