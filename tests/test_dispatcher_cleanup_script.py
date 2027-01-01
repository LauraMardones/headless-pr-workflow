"""scripts/dispatcher-cleanup.sh: /cleanup without a model session (issue #264).
"""

# The script orchestrates ``hpw post-merge-sync`` and ``hpw branch-cleanup``,
# which own the safety classification and are tested in test_post_merge_sync*.py
# and test_branch_cleanup*.py. These tests cover what the script itself decides:
# merged state first, what is reported, and what counts as a failure. See
# docs/DISPATCHER-MERGE-CLEANUP-MAP.md.

from __future__ import annotations

import base64
import json
import re

import pytest

from tests.phase_script_fakes import PhaseHarness, needs_tools

pytestmark = needs_tools

ISSUE = 12
PR = 77
REPO = "o/r"
COMMENTS = f"repos/{REPO}/issues/{ISSUE}/comments"

SYNC_OK = {"ok": True, "classification": "safe_fast_forward", "blocking_reasons": [], "manual_commands": [],
           "execution": {"failed_step": None}}
BRANCHES_OK = {"ok": True, "deleted": ["local:claude/issue-12-x", "remote:claude/issue-12-x"], "kept": [],
               "manual_commands": []}


@pytest.fixture
def h(tmp_path):
    harness = PhaseHarness(tmp_path)
    harness.fixture(f"repos/{REPO}/pulls",
                    [{"number": 70, "body": "Closes #99", "merged_at": "2026-10-13T00:00:00Z"},
                     {"number": PR, "body": f"Closes #{ISSUE}\n", "merged_at": "2026-10-13T00:00:00Z"},
                     {"number": 71, "body": f"Closes #{ISSUE}", "merged_at": None}])
    harness.fixture(f"repos/{REPO}/pulls/{PR}", {"merged_at": "2026-10-13T00:00:00Z"})
    harness.set("hpw_post-merge-sync.json", json.dumps(SYNC_OK))
    harness.set("hpw_branch-cleanup.json", json.dumps(BRANCHES_OK))
    return harness


def run(h, *extra):
    return h.run("dispatcher-cleanup.sh", "--issue", str(ISSUE), "--repo", REPO, *extra)


def hpw_calls(h):
    return h.log("hpw.log")


def test_report_names_what_was_done(h):
    proc = run(h)
    assert proc.returncode == 0, proc.stderr
    assert hpw_calls(h) == [f"hpw post-merge-sync {PR} --repo {REPO} --execute --json",
                            f"hpw branch-cleanup {PR} --repo {REPO} --execute --json",
                            f"hpw post-mortem story --issue {ISSUE} --pr {PR} --repo {REPO} --when-required"]
    assert "local base branch: safe_fast_forward" in proc.stdout
    assert "deleted: remote:claude/issue-12-x" in proc.stdout
    body = h.body(COMMENTS)
    assert body.startswith("## Session Summary\n") and "Command: cleanup" in body
    assert f"#{ISSUE}" in body and "Next: done" in body and "Blockers: none" in body


def test_explicit_pr_skips_the_lookup(h):
    proc = run(h, "--pr", str(PR))
    assert proc.returncode == 0
    assert not any("pulls?state=closed" in line for line in h.log("gh.log"))


def test_no_merged_pr_touches_nothing(h):
    h.fixture(f"repos/{REPO}/pulls", [{"number": 71, "body": f"Closes #{ISSUE}", "merged_at": None}])
    proc = run(h)
    assert proc.returncode == 1 and "nothing was changed" in proc.stderr
    assert hpw_calls(h) == [] and h.posts == []


def test_1118_unreadable_prs_and_a_failed_hpw_stop_with_their_own_message(h, tmp_path):
    (h.mock / f"repos_{REPO.replace('/', '_')}_pulls.json").unlink()  # the closed-PR read fails
    unread = run(h)
    h.fixture(f"repos/{REPO}/pulls", [{"number": PR, "body": f"Fix #{ISSUE}", "merged_at": "2026-10-13T00:00:00Z"}])
    failing = tmp_path / "hpw-fails"
    failing.write_text("#!/usr/bin/env bash\nexit 1\n", encoding="utf-8", newline="\n")
    failing.chmod(0o755)
    no_rule = h.run("dispatcher-cleanup.sh", "--issue", str(ISSUE), "--repo", REPO,
                    env_overrides={"HPW_BIN": failing.as_posix()})
    h.fixture(f"repos/{REPO}/pulls", [{"number": PR, "body": f"Fix #{ISSUE}", "merged_at": None}])
    none = run(h)
    assert [p.returncode for p in (unread, no_rule, none)] == [1, 1, 1]
    assert "closed PRs could not be read" in unread.stderr and "hpw could not decide" in no_rule.stderr
    assert "no merged PR that closes" in none.stderr and "no merged PR" not in unread.stderr + no_rule.stderr
    assert all("nothing was changed" in p.stderr for p in (unread, no_rule, none))
    assert hpw_calls(h) == [] and h.posts == []


def test_unmerged_pr_touches_nothing(h):
    h.fixture(f"repos/{REPO}/pulls/{PR}", {"merged_at": None})
    proc = run(h)
    assert proc.returncode == 1 and "does not report PR" in proc.stderr
    assert hpw_calls(h) == [] and h.posts == []


def test_unrelated_dirty_base_is_left_alone(h):
    h.set("hpw_post-merge-sync.json", json.dumps({
        "ok": False, "classification": "blocked_unrelated_dirty_work", "execution": None,
        "blocking_reasons": ["1 dirty file(s) are not part of the merged PR changes."],
        "manual_commands": ["git stash push -- notes.txt"]}))
    h.set("hpw_post-merge-sync.rc", "1")
    proc = run(h)
    assert proc.returncode == 0  # kept, reported, not a failure
    assert "local base branch kept (blocked_unrelated_dirty_work)" in proc.stdout
    assert "git stash push -- notes.txt" in proc.stdout
    assert hpw_calls(h)[1].startswith("hpw branch-cleanup")  # the rest still runs


def test_stale_copy_is_restored_then_fast_forwarded(h):
    h.set("hpw_post-merge-sync.json", json.dumps({
        "ok": True, "classification": "verified_stale_pr_copy", "blocking_reasons": [], "manual_commands": [],
        "execution": {"failed_step": None, "steps_executed": ["backup", "restore", "fast-forward", "verify", "cleanup"]}}))
    proc = run(h)
    assert proc.returncode == 0
    assert "local base branch: verified_stale_pr_copy" in proc.stdout


def test_failed_sync_step_is_a_failure_and_is_recorded(h):
    h.set("hpw_post-merge-sync.json", json.dumps({
        "ok": False, "classification": "verified_stale_pr_copy", "blocking_reasons": [], "manual_commands": [],
        "execution": {"failed_step": "fast-forward"}}))
    h.set("hpw_post-merge-sync.rc", "1")
    proc = run(h)
    assert proc.returncode == 1
    assert "post-merge-sync failed at: fast-forward" in proc.stdout
    assert "post-merge-sync failed at: fast-forward" in h.body(COMMENTS)


def test_kept_branch_is_reported_not_failed(h):
    h.set("hpw_branch-cleanup.json", json.dumps({
        "ok": True, "deleted": [], "manual_commands": ["git worktree remove ../wt"],
        "kept": [{"branch": "claude/issue-12-x", "reason": "worktree is dirty"}]}))
    proc = run(h)
    assert proc.returncode == 0
    assert "claude/issue-12-x kept: worktree is dirty" in proc.stdout
    assert "git worktree remove ../wt" in proc.stdout


def test_branch_cleanup_report_with_ok_false_is_a_failure(h):
    h.set("hpw_branch-cleanup.json", json.dumps({
        "ok": False, "deleted": [], "manual_commands": ["git branch -d claude/issue-12-x"],
        "kept": [{"branch": "claude/issue-12-x", "reason": "deletion failed: permission denied"}]}))
    h.set("hpw_branch-cleanup.rc", "1")
    proc = run(h)
    assert proc.returncode == 1
    assert "branch-cleanup reported failure" in proc.stdout
    assert "git branch -d claude/issue-12-x" in proc.stdout  # the safe command is still reported


def test_post_merge_sync_error_report_is_a_failure(h):
    h.set("hpw_post-merge-sync.json", json.dumps({"ok": False, "error": "gh-command-failed", "message": "boom"}))
    h.set("hpw_post-merge-sync.rc", "1")
    proc = run(h)
    assert proc.returncode == 1 and "post-merge-sync produced no report: gh-command-failed" in proc.stdout


def test_helper_without_a_report_is_a_failure(h):
    h.set("hpw_branch-cleanup.json", "not json")
    h.set("hpw_branch-cleanup.rc", "2")
    proc = run(h)
    assert proc.returncode == 1 and "branch-cleanup produced no report" in proc.stdout


def test_408_runner_checkout_with_nothing_local_has_no_failed_section(h):
    h.set("hpw_post-merge-sync.json", json.dumps({
        "ok": True, "classification": "already_synced", "blocking_reasons": [], "manual_commands": [],
        "execution": {"failed_step": None}}))
    h.set("hpw_branch-cleanup.json", json.dumps({"ok": True, "deleted": [], "kept": [], "manual_commands": []}))
    proc = run(h)
    assert proc.returncode == 0, proc.stderr
    assert "Failed:" not in proc.stdout
    assert "Blockers: none" in h.body(COMMENTS)


def test_408_sync_error_report_quotes_the_command_and_stderr(h):
    h.set("hpw_post-merge-sync.json", json.dumps({
        "ok": False, "error": "gh-command-failed", "returncode": 1,
        "command": ["gh", "pr", "view", "77", "--json", "merged"],
        "stderr": 'Unknown JSON field: "merged"\nAvailable fields: number'}))
    h.set("hpw_post-merge-sync.rc", "1")
    proc = run(h)
    line = "post-merge-sync produced no report: gh-command-failed: gh pr view 77 --json merged: Unknown JSON field"
    assert proc.returncode == 1 and line in proc.stdout
    blockers = next(x for x in h.body(COMMENTS).splitlines() if x.startswith("Blockers:"))
    assert "gh pr view 77 --json merged" in blockers and "Unknown JSON field" in blockers


def test_408_branch_cleanup_failure_includes_blocking_reasons(h):
    h.set("hpw_branch-cleanup.json", json.dumps({
        "ok": False, "deleted": [], "kept": [], "manual_commands": [],
        "blocking_reasons": ["GitHub PR fetch failed: Unknown JSON field"]}))
    h.set("hpw_branch-cleanup.rc", "1")
    proc = run(h)
    assert proc.returncode == 1
    assert "branch-cleanup reported failure: GitHub PR fetch failed: Unknown JSON field" in proc.stdout


def test_408_step_without_json_quotes_its_stderr(h):
    h.set("hpw_post-merge-sync.json", "")
    h.set("hpw_post-merge-sync.stderr", "Traceback: boom")
    h.set("hpw_post-merge-sync.rc", "2")
    h.set("hpw_branch-cleanup.json", "")
    h.set("hpw_branch-cleanup.stderr", "hpw: cannot start")
    h.set("hpw_branch-cleanup.rc", "2")
    proc = run(h)
    assert proc.returncode == 1
    assert "post-merge-sync produced no report: Traceback: boom" in proc.stdout
    assert "branch-cleanup produced no report: hpw: cannot start" in proc.stdout


@pytest.mark.parametrize("args", [["--issue", "x", "--repo", REPO], ["--issue", "1", "--repo", "bad"], ["--issue", "1", "--repo", REPO, "--pr", "y"]])
def test_invalid_invocation_exits_2(h, args):
    assert h.run("dispatcher-cleanup.sh", *args).returncode == 2


def test_closing_comment_failure_fails_the_phase_with_the_text_logged(h):
    h.set("post_fail", "")
    proc = run(h)
    assert proc.returncode == 1
    assert "could not be posted after 3 attempts" in proc.stderr and "Command: cleanup" in proc.stderr
    assert len([line for line in h.log("gh.log") if "-X POST" in line]) == 6  # 3 closing + 3 pending attempts


def test_failed_closing_comment_leaves_the_exact_text_as_a_pending_comment(h):
    h.set("post_fail_times", "3")  # the three closing attempts fail, the pending comment is written
    proc = run(h)
    assert proc.returncode == 1 and "A later dispatcher run posts it" in proc.stderr
    assert h.posts == [f"POST {COMMENTS}"]
    body = h.body(COMMENTS)
    match = re.search(r"action=evidence-pending item=cleanup-summary head=- payload=([A-Za-z0-9+/=]*) -->", body)
    assert match, body
    payload = base64.b64decode(match.group(1)).decode("utf-8")
    assert payload.startswith("## Session Summary\n") and "Command: cleanup" in payload
    assert not body.startswith("## Session Summary")  # never mistaken for the evidence


def test_870_post_mortem_block_follows_the_session_summary(h):
    h.set("hpw_post-mortem.json", "## Post-mortem\n- fact\n")
    proc = run(h)
    assert proc.returncode == 0, proc.stderr
    assert f"hpw post-mortem story --issue {ISSUE} --pr {PR} --repo {REPO} --when-required" in hpw_calls(h)
    body = h.body(COMMENTS)
    assert body.startswith("## Session Summary\n")
    assert body.endswith("\n\n## Post-mortem\n- fact"), body


def test_870_empty_post_mortem_adds_nothing(h):
    proc = run(h)
    assert proc.returncode == 0, proc.stderr
    body = h.body(COMMENTS)
    assert "Post-mortem" not in body and not body.endswith("\n\n")


def test_870_failing_post_mortem_adds_the_unreadable_line_and_not_a_failure(h):
    h.set("hpw_post-mortem.json", "partial stdout")
    h.set("hpw_post-mortem.stderr", "gh unavailable\nsecond line\n")
    h.set("hpw_post-mortem.rc", "2")
    proc = run(h)
    assert proc.returncode == 0, proc.stderr
    body = h.body(COMMENTS)
    assert body.endswith("\n\nPost-mortem: unreadable — gh unavailable"), body
    assert "partial stdout" not in body and "Blockers: none" in body and "Failed:" not in proc.stdout


def test_870_pending_copy_carries_the_post_mortem_block(h):
    h.set("hpw_post-mortem.json", "## Post-mortem\n- fact\n")
    h.set("post_fail_times", "3")
    proc = run(h)
    assert proc.returncode == 1
    match = re.search(r"payload=([A-Za-z0-9+/=]*) -->", h.body(COMMENTS))
    assert match
    assert base64.b64decode(match.group(1)).decode("utf-8").endswith("\n\n## Post-mortem\n- fact")


def test_870_cleanup_md_names_the_post_mortem_command_and_unreadable_line():
    from pathlib import Path
    text = (Path(__file__).resolve().parents[1] / ".claude/commands/cleanup.md").read_text(encoding="utf-8")
    assert ("hpw post-mortem story --issue <issue> --pr <pr> --repo LauraMardones/headless-pr-workflow "
            "--when-required") in text
    assert "Post-mortem: unreadable — <first line of stderr>" in text
