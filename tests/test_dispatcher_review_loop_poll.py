"""Dispatcher entry-order, poll, workflow-step and docs tests of the review loop (issues #293, #348, #474, #475)."""

from __future__ import annotations

import json
import re
import subprocess

import pytest

from tests.dispatcher_fakes import BASH, BOARD_OPTIONS, BOT, PO, REPO_ROOT, Dispatcher, bookkeeping_marker, needs_tools, poll_fakes, scheduler_output
from tests.hpw_dispatcher_route import fake_in_flight_route
from tests.script_tools import script_path, windows_env
from tests.test_dispatcher_review_loop import (  # noqa: F401
    STORY, PR, HEAD, CLAUDE_TIERS, new_head_on_implement_once, d,
)


# ── Order and entry ─────────────────────────────────────────────────────────


@needs_tools
def test_ac13_in_merge_then_fix_round_then_ready_story(d):
    d.add_story(700, "Ready to implement")
    d.add_pr(970, 700)
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)
    d.add_story(600, "Mergeable")
    d.add_pr(960, 600)
    new_head_on_implement_once(d)

    proc = d.run_issue(700)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.phases == ["merge 960", "cleanup 600"]
    assert d.sessions == [f"implement {STORY}", "implement 700"]
    assert d.board_writes == []


@needs_tools
def test_feature_closure_is_notified_when_its_last_two_stories_finish_in_one_resume_pass(d):
    feature = "Feature group: #50 Feature: something"
    d.add_story(600, "Mergeable", body=feature)
    d.add_pr(960, 600)
    d.add_story(601, "Mergeable", body=feature)
    d.add_pr(961, 601)
    d.add_story(602, "Done", body=feature)

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.phases == ["merge 960", "cleanup 600", "merge 961", "cleanup 601"]
    assert proc.stdout.count("Feature #50: all 3 stories Done.") == 1
    # Issue #349: the drain after the last resume item delivers the event in the run.
    assert len(d.slack_calls) == 1
    assert [(e["event"], e["issue"], e["delivered"]) for e in d.queued_events] == [
        ("feature_closure_confirmation", 50, True)]


def _closure_then_other_feature(d):
    d.add_story(600, "Mergeable", body="Feature group: #50 Feature: a")
    d.add_pr(960, 600)
    d.add_story(602, "Done", body="Feature group: #50 Feature: a")
    d.add_story(601, "Mergeable", body="Feature group: #51 Feature: b")
    d.add_pr(961, 601)
    d.add_story(603, "Ready for refinement", body="Feature group: #51 Feature: b")


@needs_tools
def test_event_is_delivered_before_the_next_resume_item_starts(d):
    _closure_then_other_feature(d)

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sequence == ["merge 960", "cleanup 600", "slack", "merge 961", "cleanup 601"]
    assert [(e["event"], e["delivered"]) for e in d.queued_events] == [
        ("feature_closure_confirmation", True)]


@needs_tools
def test_event_is_delivered_before_the_requested_implement_session(d):
    d.add_story(600, "Mergeable", body="Feature group: #50 Feature: a")
    d.add_pr(960, 600)
    d.add_story(602, "Done", body="Feature group: #50 Feature: a")
    d.add_story(700, "Ready to implement")
    d.add_pr(970, 700)

    proc = d.run_issue(700)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    seq = d.sequence
    assert "slack" in seq and "session implement 700" in seq, seq
    assert seq.index("slack") < seq.index("session implement 700")


@needs_tools
def test_failed_drain_between_resume_items_does_not_stop_the_pass(d):
    _closure_then_other_feature(d)
    (d.mock / "fail_slack").write_text("")

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.phases == ["merge 960", "cleanup 600", "merge 961", "cleanup 601"]
    events = d.queued_events
    assert [(e["event"], e["delivered"]) for e in events] == [("feature_closure_confirmation", False)]
    assert not events[0].get("failed_cycles")


@needs_tools
def test_dry_run_drain_between_resume_items_sends_nothing(d):
    _closure_then_other_feature(d)

    proc = d.resume("--dry-run")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.slack_calls == []


@needs_tools
def test_feature_closure_is_not_notified_while_a_story_is_still_open(d):
    feature = "Feature group: #50 Feature: something"
    d.add_story(600, "Mergeable", body=feature)
    d.add_pr(960, 600)
    d.add_story(601, "In review", body=feature)

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.phases == ["merge 960", "cleanup 600"]
    assert "all 2 stories Done" not in proc.stdout and d.slack_calls == []


def poll_json(tmp_path, items: list[tuple], pulls: list[dict] | None = None, evidence: str = "[]",
              scheduler: tuple = ("idle",), dry_run: bool = True, raw_scheduler: str | None = None,
              stderr: list | None = None, gates: dict[int, str] | None = None,
              comments: dict[int, list] | None = None) -> dict:
    """Run the real dispatcher-poll.sh against a fake ``curl`` that serves the open issues and PRs.

    An item is ``(number, status)`` or ``(number, status, [labels])``. The poll finds work in flight
    from PR facts (issue #475), so the status is not served: it only names the card the test moved.
    ``pulls`` is the open-PR list, ``gates`` the merge gates of a PR (``pass``; default ``fail``) and
    ``comments`` the comments of an issue or PR. A fake ``hpw`` answers ``hpw dispatcher scheduler
    next`` with ``scheduler`` (the arguments of ``scheduler_output``) or the text ``raw_scheduler``,
    and logs its arguments to ``scheduler.log``; it answers ``dispatcher marker whoami`` with the
    dispatcher's account; any other ``hpw`` call runs the real one. The fake ``curl`` logs Slack
    calls to ``slack.log``. ``stderr``, when given, receives the poll's stderr.
    """
    board = {"data": {"repository": {"projectsV2": {"nodes": [{
        "number": 3, "title": "board",
        "items": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []}}]}}}}
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fakes = poll_fakes(tmp_path, bin_dir, [(n, rest[0] if rest else []) for n, _status, *rest in items],
                       gates=gates, comments=comments)
    comment_dir = tmp_path / "comments"
    comment_dir.mkdir()
    for number, rows in (comments or {}).items():
        (comment_dir / f"{number}.json").write_text(json.dumps(rows), encoding="utf-8")
    (tmp_path / "board.json").write_text(json.dumps(board), encoding="utf-8")
    curl = bin_dir / "curl"
    (tmp_path / "pulls.json").write_text(json.dumps(pulls or []), encoding="utf-8")
    curl.write_text('#!/usr/bin/env bash\nurl="${@: -1}"\ncase "$*" in\n  *hooks.slack*) echo "$*" >> "$SLACK_LOG" ;;\n'
                    '  */comments*) n="${url%/comments*}"; n="${n##*/}"; f="$COMMENT_DIR/$n.json"\n'
                    '      if [[ "$url" == *page=1 && -f "$f" ]]; then cat "$f"; else echo "[]"; fi ;;\n'
                    '  */pulls/[0-9]*) n="${url##*/}"; jq --argjson n "$n" \'.[] | select(.number == $n)\' "$PULLS_FILE" ;;\n'
                    '  *state=closed*) echo "[]" ;;\n'
                    '  */pulls*) cat "$PULLS_FILE" ;;\n'
                    '  *labels=evidence*) [ "$EVIDENCE" = fail ] && exit 22; echo "$EVIDENCE" ;;\n'
                    '  *"/issues?state=open"*) cat "$ISSUES_FILE" ;;\n  *) cat "$BOARD_FILE" ;;\nesac\n',
                    encoding="utf-8", newline="\n")
    curl.chmod(0o755)
    result, issue, error, skipped = (*scheduler, *(None, None, "", None)[len(scheduler):])
    out, err, rc = scheduler_output(result, issue, error=error, skipped=skipped)
    (tmp_path / "scheduler.json").write_text(out if raw_scheduler is None else raw_scheduler, encoding="utf-8")
    (tmp_path / "scheduler.err").write_text(err, encoding="utf-8")
    hpw = bin_dir / "hpw"
    hpw.write_text('#!/usr/bin/env bash\n' + fake_in_flight_route()
                   + 'if [[ "${1:-} ${2:-} ${3:-}" == "dispatcher scheduler next" ]]; then\n'
                   f'    echo "$*" >> "{(tmp_path / "scheduler.log").as_posix()}"\n'
                   f'    cat "{(tmp_path / "scheduler.err").as_posix()}" >&2\n'
                   f'    cat "{(tmp_path / "scheduler.json").as_posix()}"\n'
                   f'    exit {rc}\nfi\n'
                   'if [[ "${1:-} ${2:-} ${3:-}" == "dispatcher marker whoami" ]]; then\n'
                   f'    echo \'{{"result": "read", "dispatcher": "{BOT}", "bookkeeping": "{BOT}"}}\'; exit 0\nfi\n'
                   f'exec "{(REPO_ROOT / "scripts" / "hpw").as_posix()}" "$@"\n', encoding="utf-8", newline="\n")
    hpw.chmod(0o755)
    (tmp_path / "slack.log").write_text("")
    env = {"PATH": script_path(bin_dir.as_posix()), "GH_TOKEN": "fake", "HOME": tmp_path.as_posix(),
           "BOARD_FILE": (tmp_path / "board.json").as_posix(),
           "PULLS_FILE": (tmp_path / "pulls.json").as_posix(), "EVIDENCE": evidence,
           "COMMENT_DIR": comment_dir.as_posix(),
           "SLACK_LOG": (tmp_path / "slack.log").as_posix(),
           "SLACK_WEBHOOK_URL": "https://hooks.slack.test/T000/B000",
           "DISPATCHER_STATE_DIR": (tmp_path / "state").as_posix(),
           "HPW_BIN": hpw.as_posix(), **fakes,
           "WIP_LIMIT_IMPLEMENTATION": "2", "READY_BUFFER_MIN": "3", "READY_BUFFER_MAX": "5", **windows_env()}
    args = ["--dry-run"] if dry_run else []
    proc = subprocess.run(
        [BASH, (REPO_ROOT / "scripts" / "dispatcher-poll.sh").as_posix(), "--repo", "o/r", *args],
        env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert proc.returncode == 0, proc.stderr
    if stderr is not None:
        stderr.append(proc.stderr)
    return json.loads(proc.stdout)


def poll_pr(number: int, issue: int, head: str = HEAD, draft: bool = False) -> dict:
    """An open PR as the poll reads it, with a head."""
    return {"number": number, "draft": draft, "body": f"Closes #{issue}", "state": "open",
            "head": {"sha": head}, "mergeable": True, "mergeable_state": "clean"}


def poll_findings(head: str = HEAD) -> dict:
    """The bookkeeping job's findings on ``head``, as the poll reads the PR's comments."""
    return {"user": {"login": BOT}, "author_association": "COLLABORATOR", "created_at": "2026-10-13T10:00:00Z",
            "body": "## Session Summary\nCommand: review\n\n" + bookkeeping_marker("move-in-implementation", head)}


@needs_tools
def test_ac14_poll_lists_in_merge_and_in_implementation(tmp_path):
    """#475 AC 7: in_merge and in_implementation come from PR facts; each card shows another status."""
    out = poll_json(tmp_path, [(1, "Ready to implement"), (2, "Ready for refinement"),
                               (3, "In review", ["executor:codex"]),
                               (4, "In review", ["executor:claude-code-sonnet"]),
                               (5, "Mergeable", ["executor:codex"]), (6, "Done"),
                               (7, "In implementation", ["executor:codex"])],
                    pulls=[poll_pr(13, 3), poll_pr(14, 4), poll_pr(15, 5), poll_pr(17, 7, draft=True)],
                    gates={13: "pass"}, comments={14: [poll_findings()]},
                    scheduler=("implement", 1))
    assert out == {
        "in_merge": [{"number": 3, "title": "Story 3"}],
        "in_implementation": [{"number": 4, "title": "Story 4"}],
        "review_due": [{"number": 5, "title": "Story 5"}],
        "conflict_due": [],
        "owner_missing_due": [],
        "evidence_pending": False,
        "next_issue": 1,
        "next_action": {"kind": "implement", "issue": 1, "type": "story", "epic": 306, "step": 1, "reason": "test"},
        "scheduler_result": "implement",
        "resumable": True,
    }
    # #475 AC 8, #578: a fix round due counts for the WIP limit; the other open PRs are in flight,
    # a draft PR with no session at work too (story 7: no blocker lifted, no green check).
    assert (tmp_path / "scheduler.log").read_text().splitlines() == [
        "dispatcher scheduler next --repo o/r --in-implementation 4 --in-flight 3,5,7 --dry-run"]


@needs_tools
@pytest.mark.parametrize("status", ["Mergeable", "In review", "In implementation", "Ready to implement"])
def test_475_ac6_a_moved_card_without_a_pr_is_in_no_poll_key(tmp_path, status):
    """#475 AC 6: a story with no linked PR and no dispatcher marker is in no key, whatever its card says."""
    out = poll_json(tmp_path, [(8, status, ["executor:codex"]), (9, status, ["executor:claude-code-sonnet"])])
    for key in ("in_merge", "in_implementation", "review_due", "conflict_due", "owner_missing_due"):
        assert out[key] == [], key
    assert out["resumable"] is False
    assert (tmp_path / "scheduler.log").read_text().splitlines() == [
        "dispatcher scheduler next --repo o/r --in-implementation  --in-flight  --dry-run"]


@needs_tools
def test_475_ac8_poll_lists_a_story_with_an_open_dependency_blocker_as_in_flight(tmp_path):
    """#475 AC 8: an open non-decision blocker without a later /unblock keeps the story in flight."""
    blocker = {"user": {"login": BOT}, "author_association": "COLLABORATOR", "created_at": "2026-10-13T10:00:00Z",
               "body": "## Blocked Declaration\nType: external\nDeclared by: dispatcher"}
    decision = dict(blocker, body="## Blocked Declaration\nType: decision\nDeclared by: dispatcher")
    lifted = {"user": {"login": PO}, "author_association": "OWNER", "created_at": "2026-10-13T11:00:00Z",
              "body": "/unblock"}
    out = poll_json(tmp_path, [(11, "Ready to implement"), (12, "Ready to implement"),
                               (13, "Ready to implement")],
                    comments={11: [blocker], 12: [decision], 13: [blocker, lifted]})
    assert out["resumable"] is False
    assert (tmp_path / "scheduler.log").read_text().splitlines() == [
        "dispatcher scheduler next --repo o/r --in-implementation  --in-flight 11 --dry-run"]


# ── Issue #474: the poll asks the scheduler (AC 1, 5, 8, 9, 10) ─────────────


@needs_tools
@pytest.mark.parametrize("scheduler,result,issue", [
    (("refine", 2), "refine", 2),
    (("implement", 1), "implement", 1),
    (("idle",), "idle", None),
    (("unreadable", None, "facts: down"), "unreadable", None),
])
def test_474_poll_json_shape_for_each_scheduler_result(tmp_path, scheduler, result, issue):
    out = poll_json(tmp_path, [(1, "Ready to implement"), (2, "Ready for refinement")], scheduler=scheduler)
    assert set(out) == {"in_merge", "in_implementation", "review_due", "conflict_due", "owner_missing_due",
                        "evidence_pending", "next_issue", "next_action", "scheduler_result", "resumable"}
    assert out["scheduler_result"] == result and out["next_issue"] == issue
    assert (out["next_action"] or {}).get("issue") == issue
    assert out["resumable"] is False  # nothing in flight


@needs_tools
def test_474_poll_output_that_cannot_be_read_is_unreadable(tmp_path):
    err: list = []
    out = poll_json(tmp_path, [(1, "Ready to implement")], raw_scheduler="oops", scheduler=("unreadable", None, "x"),
                    stderr=err)
    assert out["scheduler_result"] == "unreadable" and out["next_issue"] is None and out["next_action"] is None
    assert "[SCHEDULER] unreadable: hpw dispatcher scheduler next exited 3 without a result" in err[0]


@needs_tools
@pytest.mark.parametrize("scheduler,line", [
    (("idle", None, "", [{"issue": 306, "reason": "no-merged-spec: no spec on main"}]),
     "[SCHEDULER] skip #306 no-merged-spec: no spec on main"),
    (("idle",), "[SCHEDULER] idle"),
    (("unreadable", None, "facts: down"), "[SCHEDULER] unreadable: facts: down"),
])
def test_474_poll_passes_the_scheduler_lines_to_the_run_log(tmp_path, scheduler, line):
    err: list = []
    poll_json(tmp_path, [(1, "Ready for refinement")], scheduler=scheduler, stderr=err)
    assert line in err[0]


@needs_tools
def test_474_a_ready_for_refinement_issue_gets_no_notification_and_no_state(tmp_path):
    out = poll_json(tmp_path, [(301, "Ready for refinement"), (302, "Ready for refinement")], dry_run=False)
    assert out["scheduler_result"] == "idle"
    assert (tmp_path / "slack.log").read_text() == ""
    assert not (tmp_path / "state").exists() or not any((tmp_path / "state").rglob("*"))


def test_474_no_code_path_sends_or_stores_the_retired_notification():
    for path in [*(REPO_ROOT / "scripts").rglob("*.sh"), *(REPO_ROOT / "scripts").glob("hpw*"),
                 *(REPO_ROOT / "src").rglob("*.py"), REPO_ROOT / ".github" / "workflows" / "dispatcher.yml"]:
        text = path.read_text(encoding="utf-8")
        assert "ready_for_refinement" not in text, path
        assert "notified-refinement" not in text, path


def open_pr(number: int, issue: int, draft: bool = False) -> dict:
    return {"number": number, "draft": draft, "body": f"Closes #{issue}"}


@needs_tools
def test_ac15_poll_lists_review_due_for_the_codex_story_only(tmp_path):
    out = poll_json(
        tmp_path,
        [(1, "In review", ["executor:codex"]), (2, "In review", ["executor:claude-code-sonnet"]),
         (3, "In review", ["executor:codex", "executor:claude-code-opus"]),
         (4, "In review", ["executor:codex"]), (5, "In review", ["executor:codex"]),
         (6, "In review", [])],
        pulls=[open_pr(11, 1), open_pr(12, 2), open_pr(13, 3), open_pr(15, 5, draft=True)],
    )
    # 2 is Claude-tier (Codex Cloud reviews it), 3 has two labels, 4 has no PR, 5 has a draft PR, 6 has no label
    assert out["review_due"] == [{"number": 1, "title": "Story 1"}]


@needs_tools
def test_ac16_only_claude_tier_in_review_gives_an_empty_review_due(tmp_path):
    out = poll_json(tmp_path, [(2, "In review", ["executor:claude-code-sonnet"])], pulls=[open_pr(12, 2)])
    assert out["review_due"] == []


@needs_tools
def test_ac14_poll_lists_are_empty_arrays_when_nothing_matches(tmp_path):
    out = poll_json(tmp_path, [(5, "In review")])  # no linked PR
    assert out["in_merge"] == [] and out["in_implementation"] == [] and out["review_due"] == []
    assert "ready_for_implementation" not in out and "ready_for_refinement" not in out


@needs_tools
@pytest.mark.parametrize("missing", ["In review", "Mergeable"])
def test_ac15_a_missing_board_option_does_not_stop_the_run(tmp_path, missing):
    """Issue #478: the startup option check is gone; the dispatcher writes no status and needs no option."""
    options = {name: value for name, value in BOARD_OPTIONS.items() if name != missing}
    d = Dispatcher(tmp_path, options=options)
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY)

    proc = d.run_issue(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Status option" not in proc.stderr
    assert d.sessions == [f"implement {STORY}"] and d.board_writes == []


@needs_tools
def test_ac15_allowance_never_holds_the_script_only_merge_at_a_resume_entry(d):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY)

    proc = d.resume(seq="1")  # a refusing allowance is never consulted for /merge or /cleanup (#264)

    assert proc.returncode == 0, proc.stderr
    assert d.allowance_calls == 0 and d.sessions == []
    assert d.phases == [f"merge {PR}", f"cleanup {STORY}"]
    assert d.board_writes == [] and d.posted(STORY) == []



WORKFLOW = REPO_ROOT / ".github" / "workflows" / "dispatcher.yml"
WORK_CONDITION = ("steps.guard.outputs.enabled == 'true' && "
                  "(steps.poll.outputs.issue_number != '' || steps.poll.outputs.resumable == 'true' "
                  "|| inputs.refine_issue != '')")  # issue #319: a manual refinement run


def workflow_step(name: str) -> str:
    text = WORKFLOW.read_text(encoding="utf-8")
    matches = list(re.finditer(r"^      - name: (.+)$", text, re.MULTILINE))
    for i, match in enumerate(matches):
        if match.group(1).strip() == name:
            return text[match.start(): matches[i + 1].start() if i + 1 < len(matches) else len(text)]
    raise AssertionError(f"step {name!r} not found in {WORKFLOW}")


@pytest.mark.parametrize("name,prefix", [("Restore session state cache", ""), ("Install Claude Code", ""),
                                         ("Run dispatcher invoke", ""),
                                         ("Save session state cache", "always() && ")])
def test_ac14_workflow_steps_run_on_resumable_work(name, prefix):
    condition = re.search(r"^        if: (.+)$", workflow_step(name), re.MULTILINE)
    assert condition and condition.group(1).strip() == prefix + WORK_CONDITION


def test_ac14_workflow_poll_step_reports_resumable_work():
    assert "bash scripts/dispatcher-workflow-step.sh poll" in workflow_step("Run dispatcher poll")
    script = (REPO_ROOT / "scripts" / "dispatcher-workflow-step.sh").read_text(encoding="utf-8")
    assert 'echo "resumable=$resumable" >> "$GITHUB_OUTPUT"' in script
    assert 'echo "issue_number=$next" >> "$GITHUB_OUTPUT"' in script


@needs_tools
@pytest.mark.parametrize("items,pulls,gates,comments,key", [
    ([(3, "Ready to implement", ["executor:codex"])], [poll_pr(13, 3)], {13: "pass"}, None, "in_merge"),
    ([(4, "In review", ["executor:claude-code-sonnet"])], [poll_pr(14, 4)], None, {14: [poll_findings()]},
     "in_implementation"),
    ([(5, "Mergeable", ["executor:codex"])], [open_pr(15, 5)], None, None, "review_due"),
])
def test_ac14_poll_is_resumable_for_each_resumable_list(tmp_path, items, pulls, gates, comments, key):
    """The RESUMABLE rule of issue #293, now in the poll (issue #434), from PR facts (#475 AC 7);
    conflict_due and owner_missing_due are covered in test_dispatcher_conflict_round.py."""
    out = poll_json(tmp_path, items, pulls=pulls, gates=gates, comments=comments)
    assert out[key] and out["resumable"] is True and out["evidence_pending"] is False


@needs_tools
def test_ac14_poll_is_not_resumable_with_nothing_to_resume(tmp_path):
    out = poll_json(tmp_path, [(1, "Ready to implement"), (2, "Ready for refinement"), (6, "Done")],
                    scheduler=("implement", 1))
    assert out["resumable"] is False and out["next_issue"] == 1


@needs_tools
@pytest.mark.parametrize("evidence,expected", [
    ('[{"number": 9}]', True),   # a Done story carries evidence:pending
    ("[]", False),               # nothing to retry
    ("fail", True),              # the label could not be read: the retry is not skipped
    ("not json", True),          # an unreadable answer counts as pending too
    ('{"message": "Bad credentials"}', True),
])
def test_348_poll_resumes_for_a_story_labelled_evidence_pending(tmp_path, evidence, expected):
    out = poll_json(tmp_path, [], evidence=evidence)
    assert out["evidence_pending"] is expected and out["resumable"] is expected


def test_ac14_workflow_invoke_step_resumes_without_a_ready_story():
    body = workflow_step("Run dispatcher invoke")
    env_block, run_block = body.split("        run:", 1)
    assert "CODEX_FIX_ROUND_MAX: ${{ vars.CODEX_FIX_ROUND_MAX }}" in env_block
    # Issue #474: the invoke step asks the scheduler itself; the poll's choice is not passed on.
    assert "NEXT_ISSUE" not in env_block
    assert run_block.strip().splitlines()[0] == "bash scripts/dispatcher-workflow-step.sh invoke"


# ── Docs (AC16) ─────────────────────────────────────────────────────────────


def section(path: str, heading: str) -> str:
    text = (REPO_ROOT / path).read_text(encoding="utf-8")
    level = heading.split(" ", 1)[0]
    match = re.search(rf"^{re.escape(heading)}$\n(.*?)(?=^#{{1,{len(level)}}} |\Z)", text, re.MULTILINE | re.DOTALL)
    assert match, f"{heading!r} not found in {path}"
    return match.group(1)


def test_ac16_adapters_describes_the_review_loop():
    pairing = section("docs/ADAPTERS.md", "### Cross-Provider Review Pairing")
    for needle in ("Codex review loop", "ADR-006", "**Merge step.**", "fix round", "CODEX_FIX_ROUND_MAX",
                   "one `/merge` attempt per PR head"):
        assert needle in pairing, needle
    for tier in CLAUDE_TIERS:
        row = re.search(rf"^\| `executor:{tier}` \| (.+) \|$", pairing, re.MULTILINE)
        assert row and "Codex Cloud" in row.group(1) and "no dispatcher session" in row.group(1)
    assert "Ready to merge" not in (REPO_ROOT / "docs" / "ADAPTERS.md").read_text(encoding="utf-8")


def test_ac16_dispatcher_config_describes_hand_off_and_resume():
    text = (REPO_ROOT / "docs" / "DISPATCHER-CONFIG.md").read_text(encoding="utf-8")
    assert "Ready to merge" not in text
    flow = section("docs/DISPATCHER-REVIEW-LOOP.md", "## Codex review loop hand-off and resume")
    for needle in ("### Hand-off after `/implement`", "### The merge step", "### Fix round",
                   "### Order", "`CODEX_FIX_ROUND_MAX`", "One merge attempt per head",
                   "`--resume`", "[RESUME SKIP]", "`in_merge`", "`in_implementation`"):
        assert needle in flow, needle
    review_table = section("docs/DISPATCHER-CONFIG.md", "### Review path (issues #263 and #293)")
    for tier in CLAUDE_TIERS:
        assert re.search(rf"^\| `{tier}` \| Codex review loop", review_table, re.MULTILINE), tier
    assert re.search(r"^\| `codex` \| `/review` session under `claude-code-opus`", review_table, re.MULTILINE)
