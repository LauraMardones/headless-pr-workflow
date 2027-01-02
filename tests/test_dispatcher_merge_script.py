"""scripts/dispatcher-merge.sh: /merge without a model session (issue #264).

Each test maps to a step of .claude/commands/merge.md; see
docs/DISPATCHER-MERGE-CLEANUP-MAP.md.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from headless_pr_workflow.dispatcher import merge_step
from tests.phase_script_fakes import REPO_ROOT, PhaseHarness, needs_tools

SRC = (REPO_ROOT / "src").as_posix()

pytestmark = needs_tools

PR = 77
REPO = "o/r"
HEAD = "a" * 40
GATE = "Merge gate: policy=pass(present_non_required), checks=absent-ok, approval=formal, threads=none, mergeable=yes, head=aaaaaaa"
BRANCH = "claude/issue-1-x"


@pytest.fixture
def h(tmp_path):
    harness = PhaseHarness(tmp_path)
    harness.fixture(f"repos/{REPO}/pulls/{PR}/files", [{"filename": "src/a.py"}, {"filename": "docs/x.md"}])
    harness.fixture(f"repos/{REPO}/pulls/{PR}", pr_json())
    harness.fixture("user", {"login": "bot"})
    harness.fixture(f"repos/{REPO}/issues/{PR}/comments", [owner_marker(HEAD)])
    harness.set("gate_line", GATE + "\n")
    harness.set("hpw_merge-pr.json", json.dumps({"merged": True, "head_sha": HEAD, "blocking_reasons": []}))
    harness.git("init", "-q", "-b", "main")
    harness.git("commit", "-q", "--allow-empty", "-m", "init")
    return harness


def owner_marker(head, login="bot", pr=PR):
    return {"user": {"login": login}, "body": f"<!-- hpw:dispatcher action=merge-owner pr={pr} head={head} -->"}


def owner_calls(h):
    return [line for line in h.log("hpw.log") if line.startswith("hpw merge-owner")]


def pr_json(**overrides):
    value = {"state": "open", "draft": False, "merged_at": None, "head": {"sha": HEAD, "ref": BRANCH}}
    value.update(overrides)
    return value


def run(h, *extra):
    return h.run("dispatcher-merge.sh", "--pr", str(PR), "--repo", REPO, *extra)


def merge_calls(h):
    return [line for line in h.log("hpw.log") if line.startswith("hpw merge-pr")]


def assert_no_mutation(h):
    assert h.posts == [] and merge_calls(h) == []


@pytest.mark.parametrize("path", ["specs/160-dispatcher/spec.md", "docs/decisions/ADR-013-x.md"])
def test_decision_document_pr_is_refused(h, path):
    h.fixture(f"repos/{REPO}/pulls/{PR}/files", [{"filename": "src/a.py"}, {"filename": path}])
    proc = run(h)
    assert proc.returncode == 3
    assert "ADR-011" in proc.stderr and "PO merges" in proc.stderr
    assert f"PR #{PR}" in proc.stderr and proc.stderr.rstrip().endswith(f"Files: {path}")
    assert_no_mutation(h) and h.log("gate.log") == []


def test_adr_lookalike_paths_are_not_decision_documents(h):
    h.fixture(f"repos/{REPO}/pulls/{PR}/files", [{"filename": "docs/decisions/README.md"}, {"filename": "specs/notes.md"}])
    assert run(h).returncode == 0


# Issue #862: a PR that changes docs/lessons/ waits for the PO's own merge (spec #617).
@pytest.mark.parametrize("path", ["docs/lessons/README.md", "docs/lessons/x.md", "docs/lessons/sub/y.md"])
def test_lessons_pr_is_refused_like_a_decision_document_pr(h, path):
    h.fixture(f"repos/{REPO}/pulls/{PR}/files", [{"filename": "src/a.py"}, {"filename": path}])
    proc = run(h)
    assert proc.returncode == 3
    assert "(ADR-011; lessons: spec #617)" in proc.stderr and "PO merges" in proc.stderr
    assert f"PR #{PR}" in proc.stderr and proc.stderr.rstrip().endswith(f"Files: {path}")
    assert_no_mutation(h)
    assert h.log("gate.log") == []


def test_lessons_mixed_with_agents_md_is_refused_and_names_only_the_lesson(h):
    h.fixture(f"repos/{REPO}/pulls/{PR}/files", [{"filename": "AGENTS.md"}, {"filename": "docs/lessons/x.md"}])
    proc = run(h)
    assert proc.returncode == 3
    assert proc.stderr.rstrip().endswith("Files: docs/lessons/x.md")
    assert_no_mutation(h)


def test_decision_document_refusal_names_both_sources(h):
    h.fixture(f"repos/{REPO}/pulls/{PR}/files", [{"filename": "specs/1-a/spec.md"}, {"filename": "docs/lessons/x.md"}])
    proc = run(h)
    assert proc.returncode == 3
    assert "the PR changes decision documents (ADR-011; lessons: spec #617);" in proc.stderr
    assert proc.stderr.rstrip().endswith("Files: specs/1-a/spec.md docs/lessons/x.md")


@pytest.mark.parametrize("path", ["docs/lessonsX.md", "docs/other/lessons/x.md", "docs/lessons", "lessons/x.md"])
def test_lessons_lookalike_paths_are_not_refused(h, path):
    h.fixture(f"repos/{REPO}/pulls/{PR}/files", [{"filename": path}])
    assert run(h).returncode == 0


# Issue #1125: the merge script asks the one rule (`hpw dispatcher merge-step decision-documents`) for the decision
# documents among the changed files; it holds no pattern of its own.
FILE_SETS = {
    "spec": ["src/a.py", "specs/160-dispatcher/spec.md"],
    "adr": ["docs/decisions/ADR-013-x.md"],
    "lesson": ["AGENTS.md", "docs/lessons/x.md"],
    "several": ["specs/1-a/spec.md", "src/a.py", "docs/decisions/ADR-1.md", "docs/lessons/sub/y.md"],
    "none": ["src/a.py", "docs/decisions/README.md", "specs/notes.md", "docs/lessonsX.md"],
    "empty": [],
}
REFUSAL = ("/merge blocked for PR #77: the PR changes decision documents (ADR-011; lessons: spec #617); the PO merges "
           "such PRs personally in GitHub. Files: ")


@pytest.mark.parametrize("name", list(FILE_SETS))
def test_1125_ac1_exit_code_and_message_are_today_s_for_each_file_set(h, name):
    h.fixture(f"repos/{REPO}/pulls/{PR}/files", [{"filename": path} for path in FILE_SETS[name]])
    proc = run(h)
    expected = [path for path in FILE_SETS[name] if re.match(
        r"^(specs/[0-9]+-[^/]+/|docs/decisions/ADR-[^/]*\.md$|docs/lessons/)", path)]  # the grep pattern of 6a8e788
    if expected:
        assert proc.returncode == 3 and proc.stderr == REFUSAL + " ".join(expected) + "\n"
        assert_no_mutation(h) and h.log("gate.log") == []
    else:
        assert proc.returncode == 0 and "decision documents" not in proc.stderr and len(merge_calls(h)) == 1


def test_1125_ac2_the_merge_script_contains_no_decision_document_pattern():
    text = (REPO_ROOT / "scripts" / "dispatcher-merge.sh").read_text(encoding="utf-8")
    assert "grep -E" not in text and "docs/lessons/)" not in text and "specs/[0-9]" not in text
    assert "ADR-[" not in text and "dispatcher merge-step decision-documents --input -" in text
    assert len(text.splitlines()) == 218  # the counted dispatcher shell files do not grow (Epic #519)


def broken_hpw(h, body):
    """An ``hpw`` whose ``dispatcher merge-step decision-documents`` runs ``body``; every other call is the fake's."""
    path = h.bin / "hpw-broken"
    path.write_text('#!/usr/bin/env bash\nif [[ "$1 $2 $3" == "dispatcher merge-step decision-documents" ]]; then\n'
                    f'    cat > /dev/null; {body}\nfi\nexec "{(h.bin / "hpw").as_posix()}" "$@"\n',
                    encoding="utf-8", newline="\n")
    path.chmod(0o755)
    return {"HPW_BIN": path.as_posix()}


@pytest.mark.parametrize("body", [
    'echo \'{"ok": false, "result": "unreadable", "files": null}\'; exit 3',  # the command reports unreadable input
    "echo 'Traceback (most recent call last)' >&2; exit 1",                  # the command crashed
    "exit 0",                                                                # an empty answer is no "none"
    "echo 'not json'; exit 0",
    'echo \'{"ok": true, "files": "docs/lessons/x.md"}\'; exit 0',           # files is not a list
    'echo \'{"ok": true, "files": [1]}\'; exit 0',
    'echo \'{"ok": true}\'; exit 0',
    'echo \'{"ok": true, "files": []}{"ok": true, "files": []}\'; exit 0',  # two answers
    'echo \'{"ok": false, "files": []}\'; exit 0',
])
def test_1125_ac3_a_failed_or_unreadable_answer_stops_the_script_without_a_merge(h, body):
    h.fixture(f"repos/{REPO}/pulls/{PR}/files", [{"filename": "docs/lessons/x.md"}])
    proc = h.run("dispatcher-merge.sh", "--pr", str(PR), "--repo", REPO, env_overrides=broken_hpw(h, body))
    assert proc.returncode == 1
    assert proc.stderr.startswith(f"/merge blocked for PR #{PR}: the decision documents among the changed files could "
                                  "not be read from hpw, so the decision-document rule cannot be checked")
    assert_no_mutation(h) and h.log("gate.log") == []
    assert not [line for line in h.log("hpw.log") if line.startswith("hpw merge-owner")]


def test_1125_ac3_the_stderr_of_a_failed_command_is_quoted(h):
    proc = h.run("dispatcher-merge.sh", "--pr", str(PR), "--repo", REPO,
                 env_overrides=broken_hpw(h, "echo 'ModuleNotFoundError: headless_pr_workflow' >&2; exit 1"))
    assert proc.returncode == 1 and "ModuleNotFoundError: headless_pr_workflow" in proc.stderr


@pytest.mark.parametrize(("raw", "rc", "result"), [(b"\xff\xfe\n", 3, "unreadable"), (b"", 0, "read")])
def test_1125_the_operation_exits_3_for_input_it_cannot_read(tmp_path, raw, rc, result):
    proc = subprocess.run([sys.executable, "-m", "headless_pr_workflow.dispatcher", "merge-step", "decision-documents",
                           "--input", "-"], input=raw, capture_output=True, env={**os.environ, "PYTHONPATH": SRC})
    out = json.loads(proc.stdout)
    assert proc.returncode == rc and out["result"] == result and out["files"] == (None if rc else [])
    missing = subprocess.run([sys.executable, "-m", "headless_pr_workflow.dispatcher", "merge-step",
                              "decision-documents", "--input", str(tmp_path / "absent")],
                             capture_output=True, env={**os.environ, "PYTHONPATH": SRC})
    assert missing.returncode == 3 and json.loads(missing.stdout)["result"] == "unreadable"
    invalid = subprocess.run([sys.executable, "-m", "headless_pr_workflow.dispatcher", "merge-step",
                              "decision-documents", "--repo"], capture_output=True, env={**os.environ, "PYTHONPATH": SRC})
    assert invalid.returncode == 2


# AC 4: the same files through the real merge script with the real scripts/hpw, and through the merge step, give one
# answer. The real hpw starts ``gh`` through Python's subprocess; on Windows that finds only ``gh.exe`` (issue #384).
@pytest.mark.skipif(os.name == "nt", reason="on Windows the real hpw cannot run the bash gh fake (needs gh.exe)")
@pytest.mark.parametrize("name", list(FILE_SETS))
def test_1125_ac4_the_real_merge_script_and_the_merge_step_give_one_answer(h, name, tmp_path):
    shim = h.bin / "python"  # scripts/hpw runs `python -m headless_pr_workflow.dispatcher`
    shim.write_text(f'#!/bin/sh\nexec "{Path(sys.executable).as_posix()}" "$@"\n', encoding="utf-8", newline="\n")
    shim.chmod(0o755)
    h.set("gh_fail_stderr", "HTTP 403: stop after the decision-document rule\n")
    h.fixture(f"repos/{REPO}/pulls/{PR}/files", [{"filename": path} for path in FILE_SETS[name]])
    proc = h.run("dispatcher-merge.sh", "--pr", str(PR), "--repo", REPO,
                 env_overrides={"HPW_BIN": (REPO_ROOT / "scripts" / "hpw").as_posix()})
    (tmp_path / "stderr").write_text(proc.stderr, encoding="utf-8")
    documents = merge_step.decision_documents(FILE_SETS[name])
    script_says = merge_step.decide_merge({"merge_rc": proc.returncode})["outcome"] == "decision_documents"
    assert script_says == bool(documents)
    assert merge_step.files_line(str(tmp_path / "stderr")) == " ".join(documents)
    assert h.posts == [] and h.log("gate.log") == []


def test_graphql_preflight_failure_makes_no_mutation(h):
    h.set("graphql_fail", "")
    proc = run(h)
    assert proc.returncode == 1
    assert "GraphQL-capable" in proc.stderr
    assert_no_mutation(h) and h.log("gate.log") == []
    assert not any("pulls" in line for line in h.log("gh.log"))  # failed before any other call


def test_gate_exit_0_merges_and_comments(h):
    proc = run(h)
    assert proc.returncode == 0, proc.stderr
    assert merge_calls(h) == [f"hpw merge-pr {PR} --repo {REPO} --method squash --execute --expect-head {HEAD} --json"]
    assert h.posts == [f"POST repos/{REPO}/issues/{PR}/comments"]
    body = h.body(f"repos/{REPO}/issues/{PR}/comments")
    assert body.startswith(GATE + "\n\n## Session Summary\n")  # exact line, outside the generated block
    assert "Command: merge" in body and HEAD in body
    assert "Next: cleanup" in body


def test_owner_evidence_for_the_current_head_is_passed_to_merge_owner(h):
    assert run(h).returncode == 0
    assert owner_calls(h) == [
        f"hpw merge-owner {PR} --repo {REPO} --session-id dispatcher --expected-owner dispatcher "
        f"--expected-owner-sha {HEAD} --json"
    ]


def test_missing_owner_evidence_for_the_head_blocks_before_the_merge(h):
    h.fixture(f"repos/{REPO}/issues/{PR}/comments", [owner_marker("b" * 40)])  # an older head
    h.set("hpw_merge-owner.rc", "1")
    h.set("hpw_merge-owner.json", json.dumps({"ownership_status": "unknown_owner",
                                              "blocking_reasons": ["Expected merge owner evidence is missing"]}))
    proc = run(h)
    assert proc.returncode == 1 and "ownership gate not passed" in proc.stderr
    assert "status: unknown_owner" in proc.stderr and "Expected merge owner evidence is missing" in proc.stderr
    assert "no dispatcher owner marker for head aaaaaaa" in proc.stderr
    assert "--expected-owner" not in owner_calls(h)[0]
    assert_no_mutation(h) and h.log("gate.log") == []


@pytest.mark.parametrize("comment", [
    # a manual /implement handoff names the head but is not the dispatcher's marker
    {"user": {"login": "bot"}, "body": "## Session Summary\nCommand: implement\nIssue/PR: #1 / #" + str(PR) + "\nHead: " + HEAD + "\nNext: review\n"},
    # the marker text posted by anyone but the dispatcher's own account
    owner_marker(HEAD, login="someone-else"),
    # a marker for another PR
    owner_marker(HEAD, pr=PR + 1),
])
def test_only_the_dispatcher_owner_marker_for_this_head_is_owner_evidence(h, comment):
    h.fixture(f"repos/{REPO}/issues/{PR}/comments", [comment])
    run(h)
    assert owner_calls(h) and "--expected-owner" not in owner_calls(h)[0]


def test_ownership_gate_failure_blocks_even_with_evidence(h):
    h.set("hpw_merge-owner.rc", "1")
    h.set("hpw_merge-owner.json", json.dumps({"ownership_status": "takeover_required",
                                              "blocking_reasons": ["Current session is not the expected owner"]}))
    proc = run(h)
    assert proc.returncode == 1 and "ownership gate not passed" in proc.stderr
    assert "status: takeover_required" in proc.stderr and "Current session is not the expected owner" in proc.stderr
    assert "owner marker" not in proc.stderr  # the marker for this head was found
    assert_no_mutation(h)


def gh_error_json(error="gh-command-failed", stderr="HTTP 403: Resource not accessible by personal access token"):
    """The shape of hpw's _print_gh_error output (src/headless_pr_workflow/cli.py)."""
    return json.dumps({"ok": False, "error": error, "command": ["gh", "pr", "view", str(PR)],
                       "returncode": 1, "stderr": stderr}, indent=2)


def assert_not_an_ownership_message(stderr):
    assert "owner marker" not in stderr and "takeover required" not in stderr
    assert "ownership gate not passed" not in stderr


def test_merge_owner_gh_error_names_the_gh_error_not_ownership(h):
    h.set("hpw_merge-owner.rc", "1")
    h.set("hpw_merge-owner.json", gh_error_json())
    proc = run(h)
    assert proc.returncode == 1
    assert "hpw merge-owner could not evaluate ownership" in proc.stderr
    assert "gh-command-failed" in proc.stderr and "gh exit 1" in proc.stderr
    assert "HTTP 403: Resource not accessible by personal access token" in proc.stderr
    assert_not_an_ownership_message(proc.stderr)
    assert_no_mutation(h) and h.log("gate.log") == []


@pytest.mark.parametrize("rc,stdout", [
    ("1", ""),
    ("1", "Traceback (most recent call last):\n  File \"cli.py\", line 1\n"),
    ("127", ""),  # hpw could not start
])
def test_merge_owner_without_usable_output_quotes_hpw_stderr(h, rc, stdout):
    h.set("hpw_merge-owner.rc", rc)
    h.set("hpw_merge-owner.json", stdout)
    h.set("hpw_merge-owner.stderr", "ModuleNotFoundError: No module named 'headless_pr_workflow'\n")
    proc = run(h)
    assert proc.returncode == 1
    assert f"hpw merge-owner failed (exit {rc}) without a usable result" in proc.stderr
    assert "ModuleNotFoundError: No module named 'headless_pr_workflow'" in proc.stderr
    assert_not_an_ownership_message(proc.stderr)
    assert_no_mutation(h) and h.log("gate.log") == []


def test_merge_owner_failure_with_only_stdout_quotes_stdout(h):
    h.set("hpw_merge-owner.rc", "1")
    h.set("hpw_merge-owner.json", "Traceback (most recent call last):\nKeyError: 'headRefOid'\n")
    proc = run(h)
    assert proc.returncode == 1 and "without a usable result" in proc.stderr
    assert "KeyError: 'headRefOid'" in proc.stderr


def test_merge_owner_json_without_reasons_or_error_is_not_usable(h):
    h.set("hpw_merge-owner.rc", "1")
    h.set("hpw_merge-owner.json", json.dumps({"ownership_status": "unknown_owner", "blocking_reasons": []}))
    proc = run(h)
    assert proc.returncode == 1 and "hpw merge-owner failed (exit 1) without a usable result" in proc.stderr
    assert_not_an_ownership_message(proc.stderr)


def long_text(lines=500):
    return "".join(f"line {i:04d} " + "x" * 90 + "\n" for i in range(lines))


def test_quoted_hpw_stderr_is_bounded(h):
    h.set("hpw_merge-owner.rc", "1")
    h.set("hpw_merge-owner.stderr", long_text())
    proc = run(h)
    assert proc.returncode == 1 and "line 0499" in proc.stderr  # the end is kept
    assert "line 0000" not in proc.stderr and len(proc.stderr) < 2500


def test_quoted_gh_stderr_is_bounded(h):
    h.set("hpw_merge-owner.rc", "1")
    h.set("hpw_merge-owner.json", gh_error_json(stderr=long_text()))
    proc = run(h)
    assert proc.returncode == 1 and "line 0499" in proc.stderr
    assert "line 0000" not in proc.stderr and len(proc.stderr) < 2500


# The real hpw starts ``gh`` through Python's subprocess; on Windows that finds only ``gh.exe``, never the
# bash fake, so the run would reach the host's real gh (issue #384).
@pytest.mark.skipif(os.name == "nt", reason="on Windows the real hpw cannot run the bash gh fake (needs gh.exe)")
def test_real_hpw_merge_owner_reports_the_failing_gh_call(h):
    """AC6 (#374): the real scripts/hpw, not the HPW_BIN stub, against a failing gh."""
    shim = h.bin / "python"  # scripts/hpw runs `python -m headless_pr_workflow.cli`
    shim.write_text(f'#!/bin/sh\nexec "{Path(sys.executable).as_posix()}" "$@"\n', encoding="utf-8", newline="\n")
    shim.chmod(0o755)
    h.set("gh_fail_stderr", "HTTP 403: Resource not accessible by personal access token (repository.pullRequest)\n")
    proc = h.run("dispatcher-merge.sh", "--pr", str(PR), "--repo", REPO,
                 env_overrides={"HPW_BIN": (REPO_ROOT / "scripts" / "hpw").as_posix()})
    assert proc.returncode == 1
    assert "hpw merge-owner could not evaluate ownership" in proc.stderr
    assert "HTTP 403: Resource not accessible by personal access token (repository.pullRequest)" in proc.stderr
    assert_not_an_ownership_message(proc.stderr)
    assert any(line.startswith(f"gh pr view {PR}") for line in h.log("gh.log"))  # the real hpw called gh
    assert h.posts == [] and h.log("gate.log") == []


def test_unreadable_comments_block(h):
    (h.mock / f"repos_{REPO.replace('/', '_')}_issues_{PR}_comments.json").unlink()
    h.set("comments_unreadable", "")  # the fake gh reads a missing comments file as no comments otherwise
    proc = run(h)
    assert proc.returncode == 1 and "ownership cannot be verified" in proc.stderr
    assert_no_mutation(h)


def test_confirmation_comment_failure_fails_the_phase_with_the_text_logged(h):
    h.set("post_fail", "")
    proc = run(h)
    assert proc.returncode == 1
    assert "could not be posted after 3 attempts" in proc.stderr and GATE in proc.stderr
    assert len([line for line in h.log("gh.log") if "-X POST" in line]) == 6  # 3 confirmation + 3 pending attempts


@pytest.mark.parametrize("rc", [1, 2])
def test_gate_failure_blocks_without_merge(h, rc):
    h.set("gate_rc", str(rc))
    proc = run(h)
    assert proc.returncode == 1
    assert f"merge gate exit {rc}" in proc.stderr
    assert GATE in proc.stdout  # the evidence line is still shown
    assert_no_mutation(h)


def test_head_changing_after_the_gate_blocks(h):
    h.set("gate_line", GATE.replace("head=aaaaaaa", "head=bbbbbbb") + "\n")
    proc = run(h)
    assert proc.returncode == 1 and "not the refreshed head" in proc.stderr
    assert_no_mutation(h)


def test_draft_pr_is_not_merged(h):
    h.fixture(f"repos/{REPO}/pulls/{PR}", pr_json(draft=True))
    assert run(h).returncode == 1
    assert_no_mutation(h) and h.log("gate.log") == []


def test_closed_unmerged_pr_is_not_merged(h):
    h.fixture(f"repos/{REPO}/pulls/{PR}", pr_json(state="closed"))
    proc = run(h)
    assert proc.returncode == 1 and "not open" in proc.stderr
    assert_no_mutation(h)


def test_already_merged_pr_is_a_success_without_a_second_merge(h):
    h.fixture(f"repos/{REPO}/pulls/{PR}", pr_json(state="closed", merged_at="2026-10-14T00:00:00Z"))
    assert run(h).returncode == 0
    assert_no_mutation(h)


def test_merge_command_failure_exits_1(h):
    h.set("hpw_merge-pr.rc", "1")
    h.set("hpw_merge-pr.json", json.dumps({"merged": False, "blocking_reasons": ["GitHub merge command failed."]}))
    proc = run(h)
    assert proc.returncode == 1 and "GitHub merge command failed." in proc.stderr
    assert h.posts == []  # no confirmation without a confirmed merge


def test_merged_state_must_be_confirmed(h):
    h.set("hpw_merge-pr.json", json.dumps({"merged": False, "blocking_reasons": ["GitHub does not report PR as merged"]}))
    assert run(h).returncode == 1
    assert h.posts == []


def test_merge_pr_gh_error_names_the_gh_error(h):
    h.set("hpw_merge-pr.rc", "1")
    h.set("hpw_merge-pr.json", gh_error_json(stderr="GraphQL: Pull request is not mergeable"))
    proc = run(h)
    assert proc.returncode == 1 and "hpw merge-pr did not confirm a merge (exit 1)" in proc.stderr
    assert "gh-command-failed" in proc.stderr and "GraphQL: Pull request is not mergeable" in proc.stderr
    assert h.posts == []


def test_merge_pr_without_usable_output_quotes_hpw_stderr(h):
    h.set("hpw_merge-pr.rc", "1")
    h.set("hpw_merge-pr.json", "")
    h.set("hpw_merge-pr.stderr", "Traceback (most recent call last):\nRuntimeError: boom\n")
    proc = run(h)
    assert proc.returncode == 1 and "hpw merge-pr failed (exit 1) without a usable result" in proc.stderr
    assert "RuntimeError: boom" in proc.stderr
    assert h.posts == []


def test_merged_local_branch_is_deleted(h):
    h.git("branch", BRANCH)
    proc = run(h)
    assert proc.returncode == 0
    assert f"Deleted local branch {BRANCH}" in proc.stdout
    assert BRANCH not in h.git("branch", "--list")


def test_unmerged_local_branch_is_kept_not_forced(h):
    h.git("checkout", "-q", "-b", BRANCH)
    h.git("commit", "-q", "--allow-empty", "-m", "unique work")
    h.git("checkout", "-q", "main")
    proc = run(h)
    assert proc.returncode == 0 and "Kept local branch" in proc.stdout and "cleanup session" in proc.stdout
    assert BRANCH in h.git("branch", "--list")


def test_checked_out_branch_is_kept(h):
    h.git("checkout", "-q", "-b", BRANCH)
    assert "is checked out" in run(h).stdout
    assert BRANCH in h.git("branch", "--list")


def test_branch_used_by_other_worktree_is_kept(h, tmp_path):
    h.git("branch", BRANCH)
    h.git("worktree", "add", "-q", (tmp_path / "wt").as_posix(), BRANCH)
    assert "another worktree uses it" in run(h).stdout
    assert BRANCH in h.git("branch", "--list")


def test_dirty_checkout_keeps_the_local_branch(h):
    h.git("branch", BRANCH)
    (h.cwd / "scratch.txt").write_text("unrelated work")
    assert "not clean" in run(h).stdout
    assert BRANCH in h.git("branch", "--list")


@pytest.mark.parametrize("args", [["--pr", "x", "--repo", REPO], ["--pr", "1", "--repo", "bad"], ["--pr", "1", "--repo", REPO, "--method", "ff"]])
def test_invalid_invocation_exits_2(h, args):
    assert h.run("dispatcher-merge.sh", *args).returncode == 2


def pending_payload(body):
    match = re.search(r"action=evidence-pending item=merge-confirmation head=(\S+) payload=([A-Za-z0-9+/=]*) -->", body)
    assert match, body
    return match.group(1), base64.b64decode(match.group(2)).decode("utf-8")


def test_failed_confirmation_leaves_the_exact_text_as_a_pending_comment(h):
    h.set("post_fail_times", "3")  # the three confirmation attempts fail, the pending comment is written
    proc = run(h)
    assert proc.returncode == 1 and "A later dispatcher run posts it" in proc.stderr
    assert h.posts == [f"POST repos/{REPO}/issues/{PR}/comments"]
    head, payload = pending_payload(h.body(f"repos/{REPO}/issues/{PR}/comments"))
    assert head == HEAD
    assert payload.startswith(GATE + "\n\n## Session Summary\n") and "Command: merge" in payload
    assert "Merge gate:" not in h.body(f"repos/{REPO}/issues/{PR}/comments").split("<!--")[0]  # never mistaken for the evidence


def test_confirmation_that_posts_first_time_leaves_no_pending_comment(h):
    assert run(h).returncode == 0
    assert "evidence-pending" not in h.body(f"repos/{REPO}/issues/{PR}/comments")


# ── the PO's merge hold (#1225, AC 2) ─────────────────────────────────────────

HOLD_SINCE = "2027-01-02T08:00:00Z"


def set_hold(h, issue=1202):
    h.fixture(f"repos/{REPO}/issues", [{"number": issue, "state": "open", "labels": [{"name": "merge-hold"}]}])
    h.fixture(f"repos/{REPO}/issues/{issue}/events",
              [{"event": "labeled", "label": {"name": "merge-hold"}, "created_at": HOLD_SINCE}])


def assert_held(h, proc, line):
    assert proc.returncode == 4, proc.stderr
    assert line in proc.stderr.splitlines()
    assert_no_mutation(h)  # no merge-pr call, no comment, no marker
    assert not any("merge-pr" in line for line in h.log("hpw.log"))


def test_1225_ac2_a_label_set_before_the_run_holds_the_merge_after_the_gate(h):
    set_hold(h)
    proc = run(h)
    assert_held(h, proc, f"Merge hold: #1202 since {HOLD_SINCE}; PR #{PR} was not merged.")
    assert h.log("gate.log") and owner_calls(h)  # asked after the gate and the ownership check passed
    assert any(f"labels=merge-hold" in line for line in h.log("gh.log"))


def test_1225_ac2_a_label_set_after_the_run_started_holds_the_merge(h):
    # The label is absent when the run starts (the ownership check and the gate run) and is set during the gate,
    # before the merge call: the hold is read at that moment.
    gate = h.bin / "gate-then-hold"
    gate.write_text(
        "#!/usr/bin/env python3\nimport json, os, subprocess, sys\nmock = os.environ['MOCK_DIR']\n"
        f"open(mock + '/repos_o_r_issues.json', 'w').write(json.dumps([{{'number': 1202}}]))\n"
        f"open(mock + '/repos_o_r_issues_1202_events.json', 'w').write(json.dumps("
        f"[{{'event': 'labeled', 'label': {{'name': 'merge-hold'}}, 'created_at': '{HOLD_SINCE}'}}]))\n"
        f"sys.exit(subprocess.call([sys.executable, {str(h.bin / 'gate')!r}, *sys.argv[1:]]))\n",
        encoding="utf-8", newline="\n")
    assert not (h.mock / "repos_o_r_issues.json").exists()
    proc = h.run("dispatcher-merge.sh", "--pr", str(PR), "--repo", REPO, env_overrides={"MERGE_GATE_SCRIPT": gate.as_posix()})
    assert_held(h, proc, f"Merge hold: #1202 since {HOLD_SINCE}; PR #{PR} was not merged.")


def test_1225_ac2_an_unreadable_hold_holds_the_merge(h):
    h.set("hold_unreadable", "")
    assert_held(h, run(h), f"Merge hold: unreadable; PR #{PR} was not merged.")


def hold_hpw(h, body):
    """An ``hpw`` whose ``dispatcher merge-step hold`` runs ``body``; every other call is the fake's."""
    path = h.bin / "hpw-hold"
    path.write_text('#!/usr/bin/env bash\nif [[ "$1 $2 $3" == "dispatcher merge-step hold" ]]; then\n'
                    f'    {body}\nfi\nexec "{(h.bin / "hpw").as_posix()}" "$@"\n', encoding="utf-8", newline="\n")
    path.chmod(0o755)
    return {"HPW_BIN": path.as_posix()}


@pytest.mark.parametrize("body", [
    "echo 'Traceback (most recent call last)' >&2; exit 3",             # hpw fails
    "exit 0",                                                           # no answer
    "echo 'not json'; exit 0",
    'echo \'{"ok": false, "result": "clear"}\'; exit 1',                 # not an answer
    'echo \'{"ok": true, "result": "clear"}{"ok": true, "result": "clear"}\'; exit 0',  # two answers
    'echo \'{"ok": true, "result": "maybe"}\'; exit 0',
])
def test_1225_ac2_an_hpw_failure_or_no_usable_answer_holds_the_merge(h, body):
    proc = h.run("dispatcher-merge.sh", "--pr", str(PR), "--repo", REPO, env_overrides=hold_hpw(h, body))
    assert_held(h, proc, f"Merge hold: unreadable; PR #{PR} was not merged.")


def test_1225_ac2_with_no_label_the_merge_runs_as_before(h):
    proc = run(h)
    assert proc.returncode == 0, proc.stderr
    assert merge_calls(h) == [f"hpw merge-pr {PR} --repo {REPO} --method squash --execute --expect-head {HEAD} --json"]
    assert h.posts == [f"POST repos/{REPO}/issues/{PR}/comments"]
    assert h.body(f"repos/{REPO}/issues/{PR}/comments").startswith(GATE + "\n\n## Session Summary\n")
    assert "Merge hold" not in proc.stderr
