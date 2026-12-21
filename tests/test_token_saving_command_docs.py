"""Content assertions that the implement, review and merge commands use the helpers and generated handoffs that save tokens."""

from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def read(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


def test_implement_command_uses_self_review_helpers_and_generated_handoff() -> None:
    command = read(".claude/commands/implement.md")

    assert "scripts/ac-summary.sh --issue $ARGUMENTS" in command
    assert "exit `2` means no checklist was found" in command
    assert "do not copy the extracted AC/DoD checklist" in command
    assert "bash scripts/dispatcher-change-check.sh --files <changed-files...>" in command
    assert "fix every `FAIL` (exit `1`)" in command
    assert "treat exit `2` as an invocation or input blocker" in command
    assert "scripts/session-summary.sh --command implement" in command
    assert "do not append “What was implemented”, “AC coverage”" in command


def test_review_command_uses_generated_handoff_and_phase_next_actions() -> None:
    command = read(".claude/commands/review.md")

    assert "scripts/session-summary.sh --command review" in command
    assert "--next implementation" in command
    assert "--next merge" in command
    assert "Do not add any recap section" in command


def test_merge_command_fails_closed_and_keeps_evidence_separate() -> None:
    command = read(".claude/commands/merge.md")

    assert "python3 scripts/merge-gate-summary --pr $ARGUMENTS" in command
    assert "only exit `0` permits a merge" in command
    assert "exit `1` means" in command
    assert "exit `2` means" in command
    assert "scripts/session-summary.sh --command merge" in command
    assert "Do not place the merge-gate line inside the generated block" in command


def test_refinement_pipeline_documents_compact_safe_handoffs() -> None:
    documentation = read("docs/REFINEMENT-PIPELINE.md")

    assert "## Token-saving conventions" in documentation
    assert "blockers, deviations, residual risk, and decisions" in documentation
    assert "issue and/or PR number" in documentation
    assert "relevant fresh head SHA" in documentation
    assert "checks, blockers, or next action" in documentation
    assert "must not be inserted as an unsupported field" in documentation


def test_agents_guidance_names_focused_tests_and_full_ci() -> None:
    agents = read("AGENTS.md")

    assert "python -m pytest tests/test_example.py" in agents
    assert "`conftest.py`, `tests/dispatcher_fakes.py`" in agents
    assert "The full CI suite is mandatory in either case." in agents
    assert "The complete suite is `python -m pytest`." in agents
    assert "Run the test suite with:" not in agents


def test_implement_requires_green_current_head_pytest_before_review_handoff() -> None:
    command = read(".claude/commands/implement.md")

    assert "read the required `pytest` check for that exact head SHA" in command
    assert "older-head result never does" in command
    assert "keep the PR Draft (re-draft it if it is Ready for review), inspect" in command
    assert "re-reads the PR head and check" in command
    assert "keep this session alive and poll the current head's `pytest` check" in command
    assert command.index("keep this session alive and poll") < command.index(
        "mark the PR Ready for review"
    )
    assert command.index("read the required `pytest` check") < command.index(
        "mark the PR Ready for review"
    )


CI_EVIDENCE_RULE = (
    "the required CI `pytest` run for the exact PR head is the focused test evidence"
)
LOCAL_RUN_ALLOWED = "a local focused run is allowed, never required"
SKIPPED_LOCAL_RUN = "a skipped local run is no `--deviation`"
OLD_LOCAL_TEST_WORDING = [
    "run focused local tests before the final push",
    "rerun the focused tests",
    "rerun the affected local tests",
    "omitted local coverage or unrun check",
    "Run focused tests locally; the full suite runs in CI.",
    "run the focused tests for the files the conflict touched",
]


def implement_bullet(anchor: str) -> str:
    """Return the one bullet line of implement.md that carries ``anchor``."""
    lines = [
        line for line in read(".claude/commands/implement.md").splitlines()
        if anchor in line
    ]
    assert len(lines) == 1, anchor
    return lines[0]


def agents_running_tests() -> str:
    agents = read("AGENTS.md")
    start = agents.index("## Running Tests")
    return agents[start:agents.index("\n## ", start + 1)]


LOCAL_TEST_STEPS = {
    "step 10 conflict round": "conflict round (issue #409)",
    "step 16 before the final push": "not the full suite (see `AGENTS.md` → Running Tests)",
    "step 16 conflict merge": "before the final push, on a first run and on a review-fix run",
    "step 16 red CI": "if the `pytest` check failed:",
}


@pytest.mark.parametrize("anchor", LOCAL_TEST_STEPS.values(), ids=LOCAL_TEST_STEPS.keys())
def test_implement_local_test_step_takes_ci_pytest_as_focused_evidence(anchor: str) -> None:
    step = implement_bullet(anchor)

    assert CI_EVIDENCE_RULE in step
    assert LOCAL_RUN_ALLOWED in step
    assert SKIPPED_LOCAL_RUN in step
    for old in OLD_LOCAL_TEST_WORDING:
        assert old not in step, old


def test_implement_handoff_checks_name_test_files_and_ci_run() -> None:
    checks = implement_bullet("record in the handoff `--checks`")

    assert "the selected test files with a reason for each" in checks
    assert "its result, run URL and head SHA" in checks
    assert "never a skipped local run" in checks
    for old in OLD_LOCAL_TEST_WORDING:
        assert old not in checks, old


def test_agents_running_tests_takes_ci_pytest_as_focused_evidence() -> None:
    section = agents_running_tests()
    flat = " ".join(section.split())

    assert (
        "The required CI `pytest` run for the exact PR head is the focused test evidence"
        in flat
    )
    assert "A local focused run is allowed but never required, in any environment" in flat
    assert "a skipped local run is no deviation" in flat
    assert "the CI `pytest` run's result, run URL and head SHA" in flat
    assert "Record the selected files and the reason for including them" in flat
    for old in OLD_LOCAL_TEST_WORDING:
        assert old not in flat, old
    assert "State any omitted local coverage" not in flat


def test_project_status_requires_green_pytest_for_review_submission() -> None:
    status = read("docs/PROJECT-STATUS.md")

    assert "after the required `pytest` check is green for the current PR head SHA" in status
    assert "keeps the item In implementation" in status
    assert "python -m pytest" in read(".github/workflows/tests.yml")


def test_project_status_limits_ci_gate_to_implement_handoff() -> None:
    status = read("docs/PROJECT-STATUS.md")

    assert "binds the implementing session only" in status
    assert "the board derives In review from the draft flag and the merge gates" in status


def test_implement_redrafts_ready_pr_until_current_head_pytest_is_green() -> None:
    command = read(".claude/commands/implement.md")

    assert "convert it back to Draft before pushing" in command
    assert "gh pr ready <pr> --undo" in command
    assert command.count("re-draft it if it is Ready for review") == 2


REFINE_COMMANDS = [
    "refine-epic", "refine-feature", "refine-story", "refine-task", "refine-bug",
]


def test_refine_commands_make_refine_check_a_mandatory_gate() -> None:
    for name in REFINE_COMMANDS:
        command = read(f".claude/commands/{name}.md")

        assert "## Refinement Completeness Gate (mandatory)" in command, name
        assert "python3 scripts/refine-check --issue <n>" in command, name
        assert "Only exit `0` permits reporting `Refined` or `Ready for implementation`" in command, name
        assert "including a re-refinement of an issue that is already `Ready for implementation`" in command, name
        assert "carries exactly one existing `executor:` label" in command, name
        assert "`none` is not valid for a refinement that reports a status" in command, name


WRITES_NO_STATUS_COMMANDS = [
    "implement", "review", "merge", "cleanup", "refine", *REFINE_COMMANDS,
]


def test_commands_write_no_board_status_and_no_po_status_line() -> None:
    for name in WRITES_NO_STATUS_COMMANDS:
        command = read(f".claude/commands/{name}.md")

        assert "set-project-status" not in command, name
        assert "PO status:" not in command, name
        assert "board read-back" not in command, name


def test_refine_commands_report_the_outcome_as_next_action() -> None:
    for name in REFINE_COMMANDS:
        command = read(f".claude/commands/{name}.md")

        assert "Next action: Ready for implementation" in command, name
        assert "Next action: Refined; blocked by #X" in command, name
        assert "Next action: Needs PO decision" in command, name


def test_refine_dispatcher_command_requires_the_check_and_its_evidence() -> None:
    command = read(".claude/commands/refine.md")

    assert "python3 scripts/refine-check --issue $ARGUMENTS" in command
    assert "Checks run: refine-check" in command
    assert "Checks run: none" not in command
    assert "A re-refinement of an issue already `Ready for implementation` runs the same check" in command
    assert "exactly one existing `executor:` label" in command


def test_refinement_pipeline_documents_the_completeness_gate() -> None:
    documentation = read("docs/REFINEMENT-PIPELINE.md")

    assert "## Refinement completeness gate" in documentation
    assert "scripts/refine-check" in documentation
    assert "never a pass" in documentation
    assert "`scripts/refine-check` reports `workflow_classification`" in documentation
