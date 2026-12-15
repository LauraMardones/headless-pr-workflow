"""CLI tests for hpw workflow-status: human and JSON output, the dirty warning
and the solo-maintainer override label (issue #79). Local-state builders live in
tests/test_workflow_status.py.
"""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from headless_pr_workflow.cli import main
from headless_pr_workflow.github import GHCommandError, RequiredStatusChecks
from tests.github_scenarios import (
    build_check,
    scenario_current_approval,
    scenario_draft_pr,
    scenario_merged_pr,
    scenario_separate_session_review,
    scenario_stale_approval,
)

from tests.test_workflow_status import (
    make_clean_local_state,
    make_dirty_local_state,
    make_failed_local_state,
)


# ---------------------------------------------------------------------------
# CLI tests
# ---------------------------------------------------------------------------


def test_cli_workflow_status_json_output(capsys):
    context = scenario_current_approval(
        head_sha="head123",
        status_checks=(build_check(name="unit", bucket="success", status="COMPLETED", conclusion="SUCCESS"),),
    )
    required_checks = RequiredStatusChecks(names=("unit",), status="configured")
    local_state = make_clean_local_state()

    with (
        patch("headless_pr_workflow.cli.fetch_pr_context", return_value=context),
        patch("headless_pr_workflow.cli.fetch_repo_default_branch", return_value="main"),
        patch("headless_pr_workflow.cli.fetch_required_status_check_context", return_value=required_checks),
        patch("headless_pr_workflow.cli.fetch_review_threads_for_context", return_value=()),
        patch("headless_pr_workflow.cli.summarize_worktree_status", return_value=local_state),
    ):
        rc = main(["workflow-status", "123", "--repo", "owner/repo", "--json"])

    assert rc == 0
    output = json.loads(capsys.readouterr().out)
    assert output["command"] == "workflow-status"
    assert output["ok"] is True
    assert output["workflow_posture"]["status"] == "merge_validation_required"


def test_cli_workflow_status_json_output_merged_pr(capsys):
    context = scenario_merged_pr(head_sha="head123")
    required_checks = RequiredStatusChecks(names=(), status="not_configured")
    local_state = make_clean_local_state()

    with (
        patch("headless_pr_workflow.cli.fetch_pr_context", return_value=context),
        patch("headless_pr_workflow.cli.fetch_repo_default_branch", return_value="main"),
        patch("headless_pr_workflow.cli.fetch_required_status_check_context", return_value=required_checks),
        patch("headless_pr_workflow.cli.fetch_review_threads_for_context", return_value=()),
        patch("headless_pr_workflow.cli.summarize_worktree_status", return_value=local_state),
    ):
        rc = main(["workflow-status", "123", "--repo", "owner/repo", "--json"])

    assert rc == 0
    output = json.loads(capsys.readouterr().out)
    assert output["pr"]["state"] == "MERGED"
    assert output["github_truth"]["state"] == "MERGED"
    assert output["workflow_posture"]["status"] == "merged"
    assert output["merge_readiness"]["blocking_reasons"] == []


def test_cli_workflow_status_human_output(capsys):
    context = scenario_stale_approval(head_sha="new-head", approval_sha="old-head")
    required_checks = RequiredStatusChecks(names=(), status="not_configured")
    local_state = make_clean_local_state()

    with (
        patch("headless_pr_workflow.cli.fetch_pr_context", return_value=context),
        patch("headless_pr_workflow.cli.fetch_repo_default_branch", return_value="main"),
        patch("headless_pr_workflow.cli.fetch_required_status_check_context", return_value=required_checks),
        patch("headless_pr_workflow.cli.fetch_review_threads_for_context", return_value=()),
        patch("headless_pr_workflow.cli.summarize_worktree_status", return_value=local_state),
    ):
        rc = main(["workflow-status", "123", "--repo", "owner/repo"])

    assert rc == 0
    out = capsys.readouterr().out
    assert "PR #123" in out
    assert "workflow posture: review_required" in out


def test_cli_workflow_status_human_output_merged_pr(capsys):
    context = scenario_merged_pr(head_sha="head123")
    required_checks = RequiredStatusChecks(names=(), status="not_configured")
    local_state = make_clean_local_state()

    with (
        patch("headless_pr_workflow.cli.fetch_pr_context", return_value=context),
        patch("headless_pr_workflow.cli.fetch_repo_default_branch", return_value="main"),
        patch("headless_pr_workflow.cli.fetch_required_status_check_context", return_value=required_checks),
        patch("headless_pr_workflow.cli.fetch_review_threads_for_context", return_value=()),
        patch("headless_pr_workflow.cli.summarize_worktree_status", return_value=local_state),
    ):
        rc = main(["workflow-status", "123", "--repo", "owner/repo"])

    assert rc == 0
    out = capsys.readouterr().out
    assert "state: MERGED" in out
    assert "workflow posture: merged" in out
    assert (
        "posture summary: PR is merged. No further merge action required. "
        "Run post-merge-sync to update local state."
    ) in out
    assert "workflow posture: human_decision_required" not in out
    assert "merge readiness: blocked" not in out
    assert "merge blocking reasons:" not in out
    assert "PR mergeable state is UNKNOWN." not in out
    assert "PR merge state status is UNKNOWN." not in out


def test_cli_workflow_status_github_fetch_failure_json(capsys):
    error = GHCommandError(
        command=["gh", "pr", "view"],
        returncode=1,
        stderr="not found",
        error="not-found",
    )
    with patch("headless_pr_workflow.cli.fetch_pr_context", side_effect=error):
        rc = main(["workflow-status", "999", "--repo", "owner/repo", "--json"])

    assert rc == 1
    output = json.loads(capsys.readouterr().out)
    assert output["ok"] is False
    assert "error" in output


def test_cli_workflow_status_github_fetch_failure_human(capsys):
    error = GHCommandError(
        command=["gh", "pr", "view"],
        returncode=1,
        stderr="not found",
        error="not-found",
    )
    with patch("headless_pr_workflow.cli.fetch_pr_context", side_effect=error):
        rc = main(["workflow-status", "999", "--repo", "owner/repo"])

    assert rc == 1


def test_cli_workflow_status_local_inspection_failure_json(capsys):
    context = scenario_current_approval(head_sha="head123")
    required_checks = RequiredStatusChecks(names=(), status="not_configured")
    local_state = make_failed_local_state()

    with (
        patch("headless_pr_workflow.cli.fetch_pr_context", return_value=context),
        patch("headless_pr_workflow.cli.fetch_repo_default_branch", return_value="main"),
        patch("headless_pr_workflow.cli.fetch_required_status_check_context", return_value=required_checks),
        patch("headless_pr_workflow.cli.fetch_review_threads_for_context", return_value=()),
        patch("headless_pr_workflow.cli.summarize_worktree_status", return_value=local_state),
    ):
        rc = main(["workflow-status", "123", "--repo", "owner/repo", "--json"])

    assert rc == 1
    output = json.loads(capsys.readouterr().out)
    assert output["ok"] is False
    assert "errors" in output


def test_cli_workflow_status_local_inspection_failure_human(capsys):
    context = scenario_current_approval(head_sha="head123")
    required_checks = RequiredStatusChecks(names=(), status="not_configured")
    local_state = make_failed_local_state()

    with (
        patch("headless_pr_workflow.cli.fetch_pr_context", return_value=context),
        patch("headless_pr_workflow.cli.fetch_repo_default_branch", return_value="main"),
        patch("headless_pr_workflow.cli.fetch_required_status_check_context", return_value=required_checks),
        patch("headless_pr_workflow.cli.fetch_review_threads_for_context", return_value=()),
        patch("headless_pr_workflow.cli.summarize_worktree_status", return_value=local_state),
    ):
        rc = main(["workflow-status", "123", "--repo", "owner/repo"])

    assert rc == 1
    err = capsys.readouterr().err
    assert "local worktree" in err.lower() or "workflow-status" in err.lower()


def test_cli_workflow_status_implementation_posture_exits_zero(capsys):
    context = scenario_draft_pr(head_ref_oid="head123")
    required_checks = RequiredStatusChecks(names=(), status="not_configured")
    local_state = make_clean_local_state()

    with (
        patch("headless_pr_workflow.cli.fetch_pr_context", return_value=context),
        patch("headless_pr_workflow.cli.fetch_repo_default_branch", return_value="main"),
        patch("headless_pr_workflow.cli.fetch_required_status_check_context", return_value=required_checks),
        patch("headless_pr_workflow.cli.fetch_review_threads_for_context", return_value=()),
        patch("headless_pr_workflow.cli.summarize_worktree_status", return_value=local_state),
    ):
        rc = main(["workflow-status", "123", "--repo", "owner/repo", "--json"])

    assert rc == 0
    output = json.loads(capsys.readouterr().out)
    assert output["workflow_posture"]["status"] == "implementation_required"


def test_cli_workflow_status_with_path_flag(capsys):
    context = scenario_current_approval(head_sha="head123", status_checks=())
    required_checks = RequiredStatusChecks(names=(), status="not_configured")
    local_state = make_clean_local_state(path="/custom/path")

    with (
        patch("headless_pr_workflow.cli.fetch_pr_context", return_value=context),
        patch("headless_pr_workflow.cli.fetch_repo_default_branch", return_value="main"),
        patch("headless_pr_workflow.cli.fetch_required_status_check_context", return_value=required_checks),
        patch("headless_pr_workflow.cli.fetch_review_threads_for_context", return_value=()),
        patch("headless_pr_workflow.cli.summarize_worktree_status", return_value=local_state) as mock_worktree,
    ):
        rc = main(["workflow-status", "123", "--repo", "owner/repo", "--path", "/custom/path", "--json"])

    assert rc == 0
    mock_worktree.assert_called_once_with("/custom/path")


def test_cli_workflow_status_usage_error():
    with pytest.raises(SystemExit) as exc_info:
        main(["workflow-status", "--unknown-flag"])
    assert exc_info.value.code == 2


def test_cli_workflow_status_human_shows_local_section(capsys):
    context = scenario_current_approval(head_sha="head123", status_checks=())
    required_checks = RequiredStatusChecks(names=(), status="not_configured")
    local_state = make_clean_local_state()

    with (
        patch("headless_pr_workflow.cli.fetch_pr_context", return_value=context),
        patch("headless_pr_workflow.cli.fetch_repo_default_branch", return_value="main"),
        patch("headless_pr_workflow.cli.fetch_required_status_check_context", return_value=required_checks),
        patch("headless_pr_workflow.cli.fetch_review_threads_for_context", return_value=()),
        patch("headless_pr_workflow.cli.summarize_worktree_status", return_value=local_state),
    ):
        rc = main(["workflow-status", "123", "--repo", "owner/repo"])

    assert rc == 0
    out = capsys.readouterr().out
    assert "[local worktree]" in out
    assert "[github truth]" in out
    assert "workflow posture:" in out


def test_cli_workflow_status_human_shows_dirty_warning(capsys):
    context = scenario_current_approval(head_sha="head123", status_checks=())
    required_checks = RequiredStatusChecks(names=(), status="not_configured")
    local_state = make_dirty_local_state(staged=("a.py",), unstaged=("b.py",))

    with (
        patch("headless_pr_workflow.cli.fetch_pr_context", return_value=context),
        patch("headless_pr_workflow.cli.fetch_repo_default_branch", return_value="main"),
        patch("headless_pr_workflow.cli.fetch_required_status_check_context", return_value=required_checks),
        patch("headless_pr_workflow.cli.fetch_review_threads_for_context", return_value=()),
        patch("headless_pr_workflow.cli.summarize_worktree_status", return_value=local_state),
    ):
        rc = main(["workflow-status", "123", "--repo", "owner/repo"])

    assert rc == 0
    out = capsys.readouterr().out
    assert "warnings:" in out
    assert "uncommitted changes" in out


# ---------------------------------------------------------------------------
# CLI tests: solo-maintainer override approval label (issue #79)
# ---------------------------------------------------------------------------

def test_cli_workflow_status_human_separate_session_review_shows_satisfied(capsys):
    context = scenario_separate_session_review(head_sha="head123")
    required_checks = RequiredStatusChecks(names=(), status="not_configured")
    local_state = make_clean_local_state()

    with (
        patch("headless_pr_workflow.cli.fetch_pr_context", return_value=context),
        patch("headless_pr_workflow.cli.fetch_repo_default_branch", return_value="main"),
        patch("headless_pr_workflow.cli.fetch_required_status_check_context", return_value=required_checks),
        patch("headless_pr_workflow.cli.fetch_review_threads_for_context", return_value=()),
        patch("headless_pr_workflow.cli.summarize_worktree_status", return_value=local_state),
    ):
        rc = main(["workflow-status", "123", "--repo", "owner/repo"])

    assert rc == 0
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert "approval status: satisfied (separate-session review)" in lines
    assert "formal approval status: missing" in lines
    assert "approval status: missing" not in lines


def test_cli_workflow_status_human_separate_session_review_preserves_override_facts(capsys):
    context = scenario_separate_session_review(head_sha="head123")
    required_checks = RequiredStatusChecks(names=(), status="not_configured")
    local_state = make_clean_local_state()

    with (
        patch("headless_pr_workflow.cli.fetch_pr_context", return_value=context),
        patch("headless_pr_workflow.cli.fetch_repo_default_branch", return_value="main"),
        patch("headless_pr_workflow.cli.fetch_required_status_check_context", return_value=required_checks),
        patch("headless_pr_workflow.cli.fetch_review_threads_for_context", return_value=()),
        patch("headless_pr_workflow.cli.summarize_worktree_status", return_value=local_state),
    ):
        rc = main(["workflow-status", "123", "--repo", "owner/repo"])

    assert rc == 0
    out = capsys.readouterr().out
    assert "separate-session review: accepted" in out
    assert "approval source: separate-session-review" in out
    assert "satisfied by: separate-session-review" in out


def test_cli_workflow_status_human_formal_approval_unchanged(capsys):
    context = scenario_current_approval(head_sha="head123", status_checks=())
    required_checks = RequiredStatusChecks(names=(), status="not_configured")
    local_state = make_clean_local_state()

    with (
        patch("headless_pr_workflow.cli.fetch_pr_context", return_value=context),
        patch("headless_pr_workflow.cli.fetch_repo_default_branch", return_value="main"),
        patch("headless_pr_workflow.cli.fetch_required_status_check_context", return_value=required_checks),
        patch("headless_pr_workflow.cli.fetch_review_threads_for_context", return_value=()),
        patch("headless_pr_workflow.cli.summarize_worktree_status", return_value=local_state),
    ):
        rc = main(["workflow-status", "123", "--repo", "owner/repo"])

    assert rc == 0
    out = capsys.readouterr().out
    assert "approval status: current" in out
    assert "formal approval status:" not in out


def test_cli_workflow_status_json_separate_session_review_effective_fields(capsys):
    context = scenario_separate_session_review(head_sha="head123")
    required_checks = RequiredStatusChecks(names=(), status="not_configured")
    local_state = make_clean_local_state()

    with (
        patch("headless_pr_workflow.cli.fetch_pr_context", return_value=context),
        patch("headless_pr_workflow.cli.fetch_repo_default_branch", return_value="main"),
        patch("headless_pr_workflow.cli.fetch_required_status_check_context", return_value=required_checks),
        patch("headless_pr_workflow.cli.fetch_review_threads_for_context", return_value=()),
        patch("headless_pr_workflow.cli.summarize_worktree_status", return_value=local_state),
    ):
        rc = main(["workflow-status", "123", "--repo", "owner/repo", "--json"])

    assert rc == 0
    output = json.loads(capsys.readouterr().out)
    approval = output["approval"]
    assert approval["effective_status"] == "satisfied"
    assert approval["effective_source"] == "separate-session-review"
    assert approval["approval_status"] == "missing"
    assert approval["separate_session_review"]["status"] == "accepted"
    assert approval["approval_source"] == "separate-session-review"
    assert approval["satisfied_by"] == "separate-session-review"
    assert approval["hard_gate_passed"] is True
