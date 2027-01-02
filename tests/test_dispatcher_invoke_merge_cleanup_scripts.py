"""/merge and /cleanup are script-only phases of the dispatcher (issue #264).
"""

# Drives the real ``scripts/dispatcher-invoke.sh`` with the fakes in
# ``tests/dispatcher_fakes.py``. The fake ``claude`` and the stub allowance
# script record every call; the merge and
# cleanup scripts are stubs that log to ``phases.log``. The scripts' own
# behavior is tested in test_dispatcher_merge_script.py and
# test_dispatcher_cleanup_script.py.

from __future__ import annotations

import re

import pytest

from tests.dispatcher_fakes import REPO_ROOT, Dispatcher, needs_tools

pytestmark = needs_tools

STORY = 500
PR = 900
INVOKE = (REPO_ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")


def assert_zero_model_footprint(d, proc):
    assert d.claude_calls == []
    assert d.allowance_calls == 0
    assert list((d.mock / "usage").iterdir()) == []  # no session counted (#320)
    assert d.sessions == []
    assert "Subscription allowance" not in "".join(d.posted(STORY))


@pytest.mark.parametrize("executor", ["claude-code-sonnet", "codex"])
def test_resume_at_in_merge_starts_no_session(tmp_path, executor):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Mergeable", executor=executor)
    d.add_pr(PR, STORY)
    proc = d.resume(seq="1")  # a refusing allowance must not matter
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.phases == [f"merge {PR}", f"cleanup {STORY}"]
    assert_zero_model_footprint(d, proc)


def test_resume_with_a_merged_pr_runs_only_cleanup(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, state="closed", merged=True)
    proc = d.resume(seq="1")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.phases == [f"cleanup {STORY}"]
    assert_zero_model_footprint(d, proc)


def test_codex_review_session_is_followed_by_two_scripts(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "In review", executor="codex")
    d.add_pr(PR, STORY, owned=True)
    d.session_sets_status("review", STORY, "Mergeable")
    proc = d.resume(seq="0,1,1")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [f"review {PR}"]
    assert d.phases == [f"merge {PR}", f"cleanup {STORY}"]
    assert d.allowance_calls == 1
    assert d.board_writes == []
    assert d.usage_count == 1  # /review only; the scripts count nothing


def test_implement_session_is_followed_by_the_merge_owner_marker_on_the_pr(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Ready to implement", executor="claude-code-sonnet")
    d.add_pr(PR, STORY)
    d.on_session("implement", """jq 'map(.head.sha = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb")' "$MOCK_DIR/pulls.json" > "$MOCK_DIR/p.tmp" && mv "$MOCK_DIR/p.tmp" "$MOCK_DIR/pulls.json"
""")
    proc = d.run_issue(STORY, seq="0,0,1,1")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    owner = [b for b in d.posted(PR) if "action=merge-owner" in b]
    assert len(owner) == 1 and re.fullmatch(rf"<!-- hpw:dispatcher action=merge-owner pr={PR} head=\S+ -->", owner[0])


def test_no_owner_marker_when_implement_pushed_no_new_head(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Ready to implement", executor="claude-code-sonnet")
    d.add_pr(PR, STORY)  # the PR already has its head; the fake session pushes nothing
    d.run_issue(STORY, seq="0,0,1,1")
    assert [b for b in d.posted(PR) if "action=merge-owner" in b] == []


def test_merge_script_failure_posts_the_marker_blocker_and_keeps_in_merge(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY)
    d.fail("merge")
    proc = d.resume()
    assert proc.returncode == 1
    blockers = d.posted(STORY)
    assert len(blockers) == 1 and f"action=merge-attempt pr={PR} head=" in blockers[0]
    assert d.status(STORY) == "Mergeable"
    assert d.phases == [f"merge {PR}"]  # cleanup does not run
    assert d.resume().returncode == 0 and d.phases == [f"merge {PR}"]  # one attempt per head


def test_cleanup_script_failure_is_non_fatal_and_writes_no_status(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Mergeable")
    d.add_story(501, "Mergeable")
    d.add_pr(PR, STORY)
    d.add_pr(PR + 1, 501)
    for story in (STORY, 501):  # the closing summary is on the story: only other steps failed
        d.add_comment(story, "## Session Summary\nCommand: cleanup\nIssue/PR: #1 / #2")
    d.fail("cleanup")
    proc = d.resume()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"/cleanup failed for #{STORY}; the PR is merged but cleanup did not complete" in proc.stderr
    assert d.board_writes == []
    assert d.phases == [f"merge {PR}", f"cleanup {STORY}", f"merge {PR + 1}", f"cleanup 501"]  # the loop continued
    assert d.posted(STORY) == []


def test_348_cleanup_that_left_no_evidence_on_the_story_is_rerun_by_the_finish_step(tmp_path):
    """Neither the closing summary nor its pending copy is on GitHub: the open story with its merged PR is
    the finish step of the next run (no status is written, #478)."""
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY)
    d.fail("cleanup")
    proc = d.resume()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.status(STORY) == "Mergeable"
    assert d.phases == [f"merge {PR}", f"cleanup {STORY}"]
    d.fail("cleanup", False)  # the next run reruns cleanup
    assert d.resume().returncode == 0
    assert d.board_writes == [] and d.phases[-1] == f"cleanup {STORY}"


def test_348_cleanup_without_evidence_gives_up_after_three_runs(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY)
    d.fail("cleanup")
    for _ in range(3):
        assert d.resume().returncode == 0
    assert d.board_writes == []
    assert len([b for b in d.posted(STORY) if "## Blocked Declaration" in b]) == 1
    assert len(d.slack_calls) == 1 and [e["event"] for e in d.queued_events] == ["po_blocker"]  # #359, delivered by the #349 drain


def test_348_merged_pr_without_any_confirmation_does_not_reach_cleanup(tmp_path):
    """A merge script that failed before writing the confirmation or a pending copy must not be skipped."""
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY)
    d.fail("merge")
    d.on_session("merge", """jq 'map(.state = "closed" | .merged_at = "2026-10-13T09:30:00Z")' "$MOCK_DIR/pulls.json" > "$MOCK_DIR/p.tmp" && mv "$MOCK_DIR/p.tmp" "$MOCK_DIR/pulls.json"\n""")
    d.resume()
    d.fail("merge", False)
    for _ in range(3):  # later runs find the merged PR with no confirmation
        assert d.resume().returncode == 0
    assert d.status(STORY) != "Done" and not any(p.startswith("cleanup") for p in d.phases)
    assert len([b for b in d.posted(STORY) if "## Blocked Declaration" in b]) >= 1


def test_348_missing_confirmation_records_no_failure_after_the_give_up_blocker(tmp_path):
    """After the give-up blocker, later runs wait for /unblock instead of starting a new count every poll."""
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY)
    d.fail("merge")
    d.on_session("merge", """jq 'map(.state = "closed" | .merged_at = "2026-10-13T09:30:00Z")' "$MOCK_DIR/pulls.json" > "$MOCK_DIR/p.tmp" && mv "$MOCK_DIR/p.tmp" "$MOCK_DIR/pulls.json"\n""")
    d.resume()
    d.fail("merge", False)
    for _ in range(3):
        assert d.resume().returncode == 0
    gave_up = "action=evidence-gave-up item=merge-confirmation-missing"
    failed = "action=evidence-retry-failed item=merge-confirmation-missing"
    assert len([b for b in d.posted(STORY) if gave_up in b]) == 1
    posted, slack = len(d.posted(STORY)), len(d.slack_calls)

    for _ in range(2):
        proc = d.resume()
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "waiting for a PO /unblock line" in proc.stdout

    assert len(d.posted(STORY)) == posted and len(d.slack_calls) == slack
    assert len([b for b in d.posted(STORY) if failed in b]) == 3
    assert d.status(STORY) == "Mergeable" and not any(p.startswith("cleanup") for p in d.phases)


# ── Issue #505: a decision-document PR the PO merged by hand ─────────────────

PO = "LauraMardones"
MISSING = "action=evidence-retry-failed item=merge-confirmation-missing"
GAVE_UP = "action=evidence-gave-up item=merge-confirmation-missing"
EXPECTED = "changes decision documents and the PO merged it; no merge confirmation from the dispatcher is expected"


def po_merged(tmp_path, files, merger=PO, body=None):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Mergeable")
    extra = {} if merger is None else {"merged_by": {"login": merger}}
    if body is not None:
        extra["body"] = body
    # merged=True would add the dispatcher's `Merge gate:` comment; the PO's merge leaves none
    d.add_pr(PR, STORY, state="closed", owned=False, **extra)
    pulls = d._read("pulls.json")
    for pr in pulls:
        pr["merged_at"] = "2026-10-13T09:30:00Z"
    d._write("pulls.json", pulls)
    d.set_pr_files(PR, files)
    return d


@pytest.mark.parametrize("files", [
    ["docs/decisions/ADR-020-x.md"],
    ["specs/160-autonomous-story-execution/spec.md"],
    ["docs/decisions/ADR-020-x.md", "src/a.py"],
])
def test_505_po_merged_decision_pr_reaches_cleanup_without_failure(tmp_path, files):
    d = po_merged(tmp_path, files)
    proc = d.resume()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert EXPECTED in proc.stdout
    assert d.phases == [f"cleanup {STORY}"]
    assert not any(MISSING in b or GAVE_UP in b or "## Blocked Declaration" in b for b in d.posted(STORY))
    assert d.slack_calls == []


def test_505_recognised_after_the_give_up_blocker_without_unblock(tmp_path):
    d = po_merged(tmp_path, ["src/a.py"])
    for _ in range(4):
        d.resume()
    assert any(GAVE_UP in b for b in d.posted(STORY))
    d.set_pr_files(PR, ["docs/decisions/ADR-020-x.md"])
    proc = d.resume()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert EXPECTED in proc.stdout
    assert d.phases == [f"cleanup {STORY}"]


@pytest.mark.parametrize("files, merger", [
    (["src/a.py", "tests/test_a.py"], PO),
    (["docs/decisions/ADR-020-x.md"], "someone-else"),
])
def test_505_other_unconfirmed_merges_are_counted_as_before(tmp_path, files, merger):
    d = po_merged(tmp_path, files, merger=merger)
    proc = d.resume()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert EXPECTED not in proc.stdout
    assert not any(p.startswith("cleanup") for p in d.phases)
    assert any(MISSING in b for b in d.posted(STORY))


def test_505_unreadable_files_fall_back_to_the_unconfirmed_handling(tmp_path):
    d = po_merged(tmp_path, ["docs/decisions/ADR-020-x.md"])
    d.fail_pr_files_read()
    proc = d.resume()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "changed files of PR #900 could not be read" in proc.stderr + proc.stdout
    assert not any(p.startswith("cleanup") for p in d.phases) and any(MISSING in b for b in d.posted(STORY))


def test_505_unreadable_merger_falls_back_to_the_unconfirmed_handling(tmp_path):
    d = po_merged(tmp_path, ["docs/decisions/ADR-020-x.md"], merger=None)
    proc = d.resume()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "merged_by of PR #900 is not readable" in proc.stderr + proc.stdout
    assert not any(p.startswith("cleanup") for p in d.phases) and any(MISSING in b for b in d.posted(STORY))


def test_505_pr_that_does_not_close_the_story_is_not_reached(tmp_path):
    d = po_merged(tmp_path, ["docs/decisions/ADR-020-x.md"], body="Closes #999")
    proc = d.resume()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert EXPECTED not in proc.stdout
    assert not any(p.startswith("cleanup") for p in d.phases)


def test_dry_run_runs_no_script(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY)
    proc = d.resume("--dry-run")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.phases == [] and "no model session" in proc.stdout


# ── Invocation-path isolation ────────────────────────────────────────────────


def test_only_implement_and_review_go_through_invoke_executor_command():
    calls = re.findall(r'invoke_executor_command "(\w+)"', INVOKE)
    # refine (issue #319) and catch-all-sort (issue #999) go through run_session_then_end, the one "$command" call
    calls += re.findall(r'run_session_then_end ([\w-]+) ', INVOKE)
    assert sorted(set(calls)) == ["catch-all-sort", "implement", "refine", "review"]
    assert len(re.findall(r'invoke_executor_command "\$command"', INVOKE)) == 1


def test_merge_and_cleanup_path_does_not_use_sessions_allowance_or_budget():
    body = re.search(r"run_phase_script\(\) \{.*?\n\}\n", INVOKE, re.S).group(0)
    assert "ALLOWANCE_SCRIPT" not in body and "BUDGET" not in body.upper().replace("BUDGET_", "")
    assert "check_subscription_allowance" not in body and "run_claude_code_session" not in body
    for name in ("run_merge_or_block", "finish_story"):
        func = re.search(rf"{name}\(\) \{{.*?\n\}}\n", INVOKE, re.S).group(0)
        assert "invoke_executor_command" not in func and "EXECUTOR_BUDGET_TYPE" not in func
        assert "run_phase_script" in func


def test_dispatcher_does_not_read_the_manual_command_files_for_merge_or_cleanup():
    for script in ("dispatcher-merge.sh", "dispatcher-cleanup.sh"):
        text = (REPO_ROOT / "scripts" / script).read_text(encoding="utf-8")
        assert ".claude/commands" not in re.sub(r"^#.*$", "", text, flags=re.M)
    for command in ("merge", "cleanup"):
        text = (REPO_ROOT / ".claude" / "commands" / f"{command}.md").read_text(encoding="utf-8")
        assert "dispatcher-merge" not in text and "dispatcher-cleanup" not in text


def test_allowance_code_has_no_merge_or_cleanup_wording():
    # The allowance comment is written by the usage gate rule (#682).
    gate = (REPO_ROOT / "src" / "headless_pr_workflow" / "dispatcher" / "usage_gate.py").read_text(encoding="utf-8")
    func = re.search(r"def allowance_comment\(.*?\n\n\n", gate, re.S).group(0)
    assert '"merge"' not in func and "/merge" not in func and "/cleanup" not in func
    assert "/review, /merge or /cleanup" not in INVOKE + gate


# ── Issue #681: the merge-step outcome decided in Python ─────────────────────

def hpw_failing(d, operation):
    """``HPW_BIN`` that fails ``hpw dispatcher merge-step <operation>`` and runs the fake ``hpw`` otherwise."""
    wrapper = d.bin / "hpw-failing"
    wrapper.write_text(f'#!/usr/bin/env bash\n[[ "$1 $2 $3" == "dispatcher merge-step {operation}" ]] && exit 1\n'
                       f'exec "{(d.bin / "hpw").as_posix()}" "$@"\n', encoding="utf-8", newline="\n")
    wrapper.chmod(0o755)
    return {"HPW_BIN": wrapper.as_posix()}


def merge_facts(d, case):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY)
    if case == "merge-fails":
        d.fail("merge")
    elif case == "decision-documents":
        d.fail("merge", exit_code=3)


def decision(d, proc):
    blockers = [b for b in d.posted(STORY) if "## Blocked Declaration" in b]
    return proc.returncode, d.phases, [re.sub(r"\d{4}-\d\d-\d\dT[\d:]+Z", "<time>", b) for b in blockers]


@pytest.mark.parametrize("case", ["merged", "merge-fails", "decision-documents"])
def test_681_issue_and_scheduled_runs_reach_the_merge_step_through_the_resume_pass(tmp_path, case):
    """AC 3: the same facts through --resume, --issue and a scheduled run give the same merge-step decision."""
    decisions = {}
    for entry, run in (("resume", Dispatcher.resume), ("issue", lambda d: d.run_issue(STORY)),
                       ("scheduled", lambda d: d.run())):
        (tmp_path / entry).mkdir()
        d = Dispatcher(tmp_path / entry)
        merge_facts(d, case)
        decisions[entry] = decision(d, run(d))
    assert decisions["issue"] == decisions["resume"] == decisions["scheduled"], decisions
    rc, phases, blockers = decisions["resume"]
    expected = {"merged": (0, [f"merge {PR}", f"cleanup {STORY}"], 0),
                "merge-fails": (1, [f"merge {PR}"], 1),
                "decision-documents": (1, [f"merge {PR}"], 1)}[case]
    assert (rc, phases, len(blockers)) == expected
    if case == "decision-documents":
        assert "changes decision documents (ADR-011; lessons: spec #617)" in blockers[0]
    invoke_callers = re.findall(r"^\s*run_merge_or_block ", INVOKE, re.M)
    assert len(invoke_callers) == 1  # only resume_in_merge_story runs the merge


def test_681_a_failed_hpw_call_after_merge_exit_0_is_a_completed_merge(tmp_path):
    """AC 4: the merge script exited 0 and the rule cannot be asked: no merge blocker, cleanup follows."""
    d = Dispatcher(tmp_path)
    merge_facts(d, "merged")
    proc = d.resume(env=hpw_failing(d, "merge"))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "the merge script exited 0, so the merge is complete" in proc.stderr
    assert f"✓ /merge completed for PR #{PR}" in proc.stdout
    assert d.phases == [f"merge {PR}", f"cleanup {STORY}"]
    assert not any("## Blocked Declaration" in b or "action=merge-attempt" in b for b in d.posted(STORY))


def test_681_a_failed_hpw_call_after_a_merge_failure_posts_the_merge_blocker(tmp_path):
    d = Dispatcher(tmp_path)
    merge_facts(d, "merge-fails")
    proc = d.resume(env=hpw_failing(d, "merge"))
    assert proc.returncode == 1
    blockers = d.posted(STORY)
    assert len(blockers) == 1 and f"action=merge-attempt pr={PR} head=" in blockers[0]
    assert d.phases == [f"merge {PR}"]


def test_681_an_undecided_confirmation_waits_without_counting_a_failure(tmp_path):
    d = Dispatcher(tmp_path)
    merge_facts(d, "merged")
    proc = d.resume(env=hpw_failing(d, "confirmation"))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "could not be decided; cleanup waits for the next run" in proc.stderr
    assert d.phases == [f"merge {PR}"] and d.posted(STORY) == []
    assert d.resume().returncode == 0 and d.phases[-1] == f"cleanup {STORY}"  # the next run finishes it


def test_681_the_shims_hold_no_copy_of_the_rule():
    for gone in ("po_merged_decision_pr() {", "evidence_is_pending() {", "pr_is_merged() {"):
        assert gone not in INVOKE, gone
    for name in ("run_merge_or_block", "settle_merge_confirmation"):
        func = re.search(rf"{name}\(\) \{{.*?\n\}}\n", INVOKE, re.S).group(0)
        assert "merge_step " in func and "Merge gate:" not in func and "action=evidence-pending" not in func
    # An undecided confirmation keeps the retry's own exit code (2: retrying stopped), as before #681.
    settle = re.search(r"settle_merge_confirmation\(\) \{.*?\n\}\n", INVOKE, re.S).group(0)
    assert "could not be decided; cleanup waits for the next run\" >&2\n            return $(( rc == 0 ? 1 : rc ))" in settle


# ── Issue #754: the cleanup outcome and the cleanup retry decided in Python ───

def hpw_failing_cleanup(d, operation):
    """``HPW_BIN`` that fails ``hpw dispatcher cleanup-retry <operation>`` and runs the fake ``hpw`` otherwise."""
    wrapper = d.bin / f"hpw-failing-{operation}"
    wrapper.write_text(f'#!/usr/bin/env bash\n[[ "$1 $2 $3" == "dispatcher cleanup-retry {operation}" ]] && exit 1\n'
                       f'exec "{(d.bin / "hpw").as_posix()}" "$@"\n', encoding="utf-8", newline="\n")
    wrapper.chmod(0o755)
    return {"HPW_BIN": wrapper.as_posix()}


def labels_of(d, number):
    return [label["name"] for label in d._read(f"issue_{number}.json")["labels"]]


def cleanup_failed_facts(d, case):
    """A merged story whose ``/cleanup`` fails: with its pending copy left on the story, or with nothing left."""
    from tests.test_dispatcher_review_loop import leave_pending_cleanup_summary

    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, state="closed", merged=True)
    if case == "pending-copy":
        leave_pending_cleanup_summary(d)
    d.fail("cleanup")


def cleanup_decision(d, proc):
    counted = [b for b in d.posted(STORY) if "action=evidence-retry-failed" in b]
    return proc.returncode, d.phases, labels_of(d, STORY), len(counted), d.status(STORY)


@pytest.mark.parametrize("case", ["pending-copy", "nothing-left"])
def test_754_issue_and_scheduled_runs_reach_the_cleanup_outcome_through_the_resume_pass(tmp_path, case):
    """AC 3: the same facts through --resume, --issue and a scheduled run give the same cleanup decision."""
    decisions = {}
    for entry, run in (("resume", Dispatcher.resume), ("issue", lambda d: d.run_issue(STORY)),
                       ("scheduled", lambda d: d.run())):
        (tmp_path / entry).mkdir()
        d = Dispatcher(tmp_path / entry)
        cleanup_failed_facts(d, case)
        decisions[entry] = cleanup_decision(d, run(d))
    # The exit code of a targeted run is its own (issue #168); the decision is the phases, the label and the count.
    assert decisions["issue"][1:] == decisions["resume"][1:] == decisions["scheduled"][1:], decisions
    rc, phases, labels, counted, _ = decisions["resume"]
    assert (rc, phases) == (0, [f"cleanup {STORY}"])
    assert ("evidence:pending" in labels, counted) == ((True, 0) if case == "pending-copy" else (False, 1))
    assert len(re.findall(r"if ! cleanup_evidence_recorded ", INVOKE)) == 1  # one caller: finish_story
    assert len(re.findall(r"^\s+\$\{SHORT_LANE_PASS:-false\} \|\| retry_pending_cleanup_summaries$", INVOKE,
                          re.M)) == 1  # one caller: the resume pass, not the short lane's pass (#1221)


def test_754_an_unreadable_cleanup_outcome_counts_the_failure(tmp_path):
    """AC 4: the rule cannot be asked after a failed cleanup: the summary counts as unrecorded, as today."""
    d = Dispatcher(tmp_path)
    cleanup_failed_facts(d, "pending-copy")
    proc = d.resume(env=hpw_failing_cleanup(d, "outcome"))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "evidence:pending" not in labels_of(d, STORY)
    assert "the cleanup closing summary is not on GitHub; the next run reruns cleanup" in proc.stderr
    assert any("action=evidence-retry-failed" in b for b in d.posted(STORY))


def test_754_an_unreadable_label_listing_retries_nothing_this_run(tmp_path):
    from tests.test_dispatcher_review_loop import CLOSING, LABELLED, pending

    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Done", labels=LABELLED)
    d.add_comment(STORY, pending("cleanup-summary", CLOSING))
    proc = d.resume(env=hpw_failing_cleanup(d, "list"))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "could not list the issues labelled evidence:pending" in proc.stderr
    assert d.posted(STORY) == [] and "evidence:pending" in labels_of(d, STORY)
    assert d.resume().returncode == 0 and d.posted(STORY) == [CLOSING]  # the next run retries it


def test_754_an_unreadable_retry_decision_keeps_the_label(tmp_path):
    from tests.test_dispatcher_review_loop import CLOSING, LABELLED, pending

    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Done", labels=LABELLED)
    d.add_comment(STORY, pending("cleanup-summary", CLOSING))
    proc = d.resume(env=hpw_failing_cleanup(d, "retry"))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.posted(STORY) == [CLOSING] and "evidence:pending" in labels_of(d, STORY)
    assert d.resume().returncode == 0 and "evidence:pending" not in labels_of(d, STORY)


def test_754_a_failed_label_write_counts_the_failure_and_a_failed_removal_keeps_the_label(tmp_path):
    from tests.test_dispatcher_review_loop import CLOSING, LABELLED, pending

    (tmp_path / "write").mkdir()
    d = Dispatcher(tmp_path / "write")
    cleanup_failed_facts(d, "pending-copy")
    (d.mock / "fail_labels").write_text("")
    proc = d.resume()
    assert proc.returncode == 0 and "evidence:pending" not in labels_of(d, STORY)
    assert d.status(STORY) == "Mergeable" and any("action=evidence-retry-failed" in b for b in d.posted(STORY))
    (tmp_path / "removal").mkdir()
    d2 = Dispatcher(tmp_path / "removal")
    d2.add_story(STORY, "Done", labels=LABELLED)
    d2.add_comment(STORY, pending("cleanup-summary", CLOSING))
    (d2.mock / "fail_labels").write_text("")
    proc = d2.resume()
    assert proc.returncode == 0 and d2.posted(STORY) == [CLOSING]
    assert "could not remove the evidence:pending label" in proc.stderr and "evidence:pending" in labels_of(d2, STORY)


def test_754_a_retry_that_gave_up_keeps_the_label_and_posts_nothing_more(tmp_path):
    from tests.test_dispatcher_review_loop import CLOSING, LABELLED, pending

    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Done", labels=LABELLED)
    d.add_comment(STORY, pending("cleanup-summary", CLOSING))
    d.fail_comment_writes(STORY, 1000)
    for _ in range(4):  # three counted runs, the third posts the give-up blocker; the fourth is exit 2 of the retry
        assert d.resume().returncode == 0
        assert "evidence:pending" in labels_of(d, STORY)
    assert len([b for b in d.posted(STORY) if "## Blocked Declaration" in b]) <= 1
    assert CLOSING not in d.posted(STORY)


def test_754_the_shims_hold_no_copy_of_the_rule():
    for name in ("cleanup_evidence_recorded", "retry_pending_cleanup_summaries"):
        func = re.search(rf"^{name}\(\) \{{.*?\n\}}\n", INVOKE, re.S | re.M).group(0)
        assert "cleanup_retry " in func
        assert "Command: cleanup" not in func and "action=evidence-pending" not in func and "bot_comments_json" not in func
    assert "labels=$EVIDENCE_PENDING_LABEL_PATH" not in INVOKE


# ── the PO's merge hold (#1225, AC 5) ─────────────────────────────────────────

HOLD_LINE = f"Merge hold: #1202 since 2027-01-02T08:00:00Z; PR #{PR} was not merged."


def hold_merges(d, held=True):
    """The merge script exits 4 with its ``Merge hold:`` line while ``held``, and merges again once released."""
    d.fail("merge", failing=held, exit_code=4)
    hook = d.mock / "on_merge.sh"
    hook.write_text(f"echo '{HOLD_LINE}' >&2\n", encoding="utf-8") if held else hook.unlink(missing_ok=True)


def test_1225_ac5_a_held_pr_stays_unmerged_while_the_run_goes_on_and_merges_after_the_release(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY)
    d.add_story(STORY + 1, "Ready")
    d.schedule(("implement", STORY + 1))
    d.on_session("implement", f"""
jq '. + [{{"number": {PR + 1}, "state": "open", "draft": false, "merged_at": null, "body": "Closes #{STORY + 1}",
  "head": {{"sha": "{"b" * 40}", "ref": "claude/issue-{STORY + 1}-x"}}}}]' "$MOCK_DIR/pulls.json" > "$MOCK_DIR/p.tmp" \
  && mv "$MOCK_DIR/p.tmp" "$MOCK_DIR/pulls.json"
""")
    hold_merges(d)
    proc = d.run()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"[MERGE HOLD] PR #{PR} held by #1202 since 2027-01-02T08:00:00Z" in proc.stdout
    assert d.phases == [f"merge {PR}"] * 2  # held at the start and in the pass after the story (#1216); nothing merged
    assert any(f"#{STORY + 1}" in s or str(STORY + 1) in s for s in d.sessions), d.sessions  # the run went on
    assert [b for b in d.posted(STORY) if "## Blocked Declaration" in b] == []
    assert not any("merge-attempt" in b or "evidence" in b for b in d.posted(STORY) + d.posted(PR))
    assert d.status(STORY) == "Mergeable"
    # The next run's merge pass reads the hold again; after the PO removed the label it merges and cleans up.
    hold_merges(d)
    assert d.resume().returncode == 0 and d.phases == [f"merge {PR}"] * 3
    hold_merges(d, held=False)
    proc = d.resume()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.phases == [f"merge {PR}"] * 4 + [f"cleanup {STORY}"]
    assert [b for b in d.posted(STORY) if "## Blocked Declaration" in b] == []


def test_1225_ac5_exit_4_with_no_rule_answer_is_still_held_without_a_blocker(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY)
    hold_merges(d)
    proc = d.resume(env=hpw_failing(d, "merge"))
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"[MERGE HOLD] PR #{PR} held: the hold could not be read" in proc.stdout
    assert d.phases == [f"merge {PR}"] and d.posted(STORY) == []
