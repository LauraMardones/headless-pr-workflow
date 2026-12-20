"""Dispatcher fix-round tests: the resume pass that runs a fix round, and the one Python fix-round rule (issues #293, #630)."""

from __future__ import annotations

import json
import re

import pytest

from headless_pr_workflow import codex_review_bookkeeping as bookkeeping
from tests.dispatcher_fakes import BOT, PO, REPO_ROOT, bookkeeping_marker, needs_tools
from tests.test_dispatcher_review_loop import (  # noqa: F401
    STORY, PR, HEAD, NEW_HEAD, owned, new_head_on_implement, new_head_on_implement_once, d,
)


# ── Fix round ───────────────────────────────────────────────────────────────


@needs_tools
def test_ac10_fix_round_runs_implement_without_wip_or_overlap_checks(d):
    files = "## Files affected\n\n- `scripts/a.sh`\n"
    d.add_story(STORY, "In implementation", body=files)
    d.add_story(501, "In implementation", executor="codex", body=files)  # WIP limit reached, same file
    d.add_pr(PR + 1, 501, draft=True)  # its draft PR is the fact that holds the slot (#478)
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)
    new_head_on_implement(d, status=None)  # the session pushes but skips the status write

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [f"implement {STORY}"]
    assert f"[RESUME] #{STORY}: fix round 1 of 3, /implement on PR #{PR}" in proc.stdout
    assert d.board_writes == []  # the dispatcher writes no status (#478)
    assert d.posted(STORY) == [] and d.posted(501) == []
    assert "WIP limit" not in proc.stdout and "File overlap" not in proc.stdout

    # The new head has no marker: nothing more to resume.
    again = d.resume()
    assert again.returncode == 0 and d.sessions == [f"implement {STORY}"]


@needs_tools
def test_ac10_fix_round_leaves_in_review_written_by_the_session(d):
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)
    new_head_on_implement(d, status="In review")

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [f"implement {STORY}"]
    assert d.board_writes == []
    assert d.board_writes == []


@needs_tools
@pytest.mark.parametrize("case", ["no-marker", "older-head", "other-account", "no-open-pr",
                                  "executor-not-on-loop", "two-executor-labels", "other-action"])
def test_ac11_no_fix_round(d, case):
    executor = "codex" if case == "executor-not-on-loop" else "claude-code-sonnet"
    labels = ["type:story", "executor:claude-code-sonnet", "executor:claude-code-opus"] \
        if case == "two-executor-labels" else None
    d.add_story(STORY, "In implementation", executor=executor, labels=labels)
    if case != "no-open-pr":
        # A codex story's ready PR would be in the review step (#475): its PR is still a draft.
        d.add_pr(PR, STORY, draft=case == "executor-not-on-loop")
        owned(d)
    if case == "older-head":
        d.add_findings(PR, "c" * 40)
    elif case == "other-account":
        d.add_findings(PR, HEAD, login="someone-else")
    elif case == "other-action":
        d.add_comment(PR, bookkeeping.action_marker(bookkeeping.ACTION_MOVE_IN_MERGE, HEAD))
    elif case != "no-marker":
        d.add_findings(PR, HEAD)

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [] and d.board_writes == []
    assert d.posted(STORY) == [] and [b for b in d.posted(PR) if "action=merge-owner" not in b] == []


@needs_tools
def test_ac12_fix_round_maximum(d):
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    for head in ("1" * 40, "2" * 40, HEAD):
        d.add_findings(PR, head)
    d.add_findings(PR, HEAD)  # a second marker for the same head counts once

    # Three heads, maximum two: no session, one resource blocker, posted once.
    first = d.resume(env={"CODEX_FIX_ROUND_MAX": "2"})
    second = d.resume(env={"CODEX_FIX_ROUND_MAX": "2"})
    assert first.returncode == 0 and second.returncode == 0, first.stderr + second.stderr
    assert d.sessions == [] and d.board_writes == []
    blockers = d.posted(STORY)
    assert len(blockers) == 1 and "## Blocked Declaration\nType: resource\n" in blockers[0]
    assert f"[RESUME SKIP] #{STORY}: fix round 3 on PR #{PR} is above the maximum of 2" in second.stdout

    # The default maximum is three: the third round runs.
    new_head_on_implement(d)
    third = d.resume(env={"CODEX_FIX_ROUND_MAX": ""})
    assert third.returncode == 0, third.stdout + third.stderr
    assert f"[RESUME] #{STORY}: fix round 3 of 3, /implement on PR #{PR}" in third.stdout
    assert d.sessions == [f"implement {STORY}"]


@needs_tools
@pytest.mark.parametrize("value", ["0", "-1", "abc", "2.5", "3x"])
def test_ac12_invalid_maximum_stops_the_run(d, value):
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)

    proc = d.resume(env={"CODEX_FIX_ROUND_MAX": value})

    assert proc.returncode != 0
    assert "CODEX_FIX_ROUND_MAX must be a whole number of one or more" in proc.stderr and value in proc.stderr
    assert d.sessions == [] and d.posted(STORY) == [] and d.board_writes == []


@needs_tools
@pytest.mark.parametrize("seq,returncode,line", [("1", 0, "[RESERVE SKIP]"), ("2", 1, "[ALLOWANCE ERROR]")])
def test_fix_round_keeps_its_place_when_the_allowance_check_stops_it(d, seq, returncode, line):
    """A fix round is unfinished work: it is not put back to "Ready to implement"."""
    d.add_story(700, "Ready to implement")
    d.add_pr(970, 700)
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)

    first = d.run_issue(700, seq=seq)
    second = d.run_issue(700, seq=seq)

    for proc in (first, second):
        assert proc.returncode == returncode, proc.stdout + proc.stderr
        assert f"{line} #{STORY}:" in proc.stdout + proc.stderr
    assert d.sessions == [] and d.board_writes == []
    assert d.status(STORY) == "In implementation" and d.status(700) == "Ready to implement"
    assert d.posted(STORY) == [] and d.posted(700) == [] and d.slack_calls == []

    # With allowance back, the fix round runs before the ready story.
    new_head_on_implement_once(d)
    third = d.run_issue(700)
    assert third.returncode == 0, third.stdout + third.stderr
    assert d.sessions == [f"implement {STORY}", "implement 700"]
    assert d.board_writes == []


@needs_tools
@pytest.mark.parametrize("status_after_session", ["In review", "Mergeable", None])
def test_fix_round_that_pushes_nothing_is_recorded_whatever_the_status(d, status_after_session):
    """The session moved the story on without a commit; the bookkeeping job would move it back."""
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    owned(d)
    d.add_findings(PR, HEAD)
    if status_after_session:
        d.session_sets_status("implement", STORY, status_after_session)

    first = d.resume()

    assert first.returncode == 1
    assert d.sessions == [f"implement {STORY}"]
    assert d.board_writes == []
    blockers = d.posted(STORY)
    assert len(blockers) == 1 and "/implement completes successfully" in blockers[0]
    assert f"action=fix-round-attempt pr={PR} head={HEAD}" in blockers[0]

    # The bookkeeping job sees the findings for the same head and moves the story back.
    d.set_status(STORY, "In implementation")
    second = d.resume()
    assert second.returncode == 0, second.stdout + second.stderr
    assert d.sessions == [f"implement {STORY}"]  # the same round does not start again
    assert len(d.posted(STORY)) == 1
    assert f"[RESUME SKIP] #{STORY}: the fix round was already tried on PR #{PR}" in second.stdout


@needs_tools
def test_fix_round_that_fails_is_not_repeated_on_the_same_head(d):
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    owned(d)
    d.add_findings(PR, HEAD)
    d.fail("implement")

    first = d.resume()
    second = d.resume()

    assert first.returncode == 1 and second.returncode == 0
    assert d.sessions == [f"implement {STORY}"]
    assert len(d.posted(STORY)) == 1
    assert f"[RESUME SKIP] #{STORY}: the fix round was already tried on PR #{PR}" in second.stdout


@needs_tools
def test_story_held_by_the_fix_round_maximum_gets_no_session_and_no_write(d):
    """The fix-round maximum blocker holds the story; no stale rollback restarts it (issue #478)."""
    d.add_story(700, "Ready to implement")
    d.add_pr(970, 700)
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    owned(d)
    for head in ("1" * 40, HEAD):
        d.add_findings(PR, head)

    proc = d.run_issue(700, env={"CODEX_FIX_ROUND_MAX": "1"})

    assert proc.returncode == 0, proc.stdout + proc.stderr
    comments = d.posted(STORY)
    assert d.sessions == ["implement 700"]
    assert d.board_writes == []
    assert len(comments) == 1 and "Type: resource" in comments[0]
    assert "STALE:" not in proc.stdout


def test_ac10_implement_command_skips_the_wip_preflight_for_a_story_already_in_implementation():
    """The fix-round session runs implement.md: the prompt itself must not stop on WIP or file overlap."""
    text = (REPO_ROOT / ".claude" / "commands" / "implement.md").read_text(encoding="utf-8")
    step = re.search(r"^7\. Run the WIP pre-flight check.*?(?=^8\. )", text, re.MULTILINE | re.DOTALL)
    assert step
    bullets = re.findall(r"^   - (.+)$", step.group(0), re.MULTILINE)
    skip = bullets[0]  # stated before the stop conditions
    assert skip.startswith('skip this check when the story is already "In implementation" and has an open PR linked to it')
    assert "steps 10 and 17" in skip
    assert any(b.startswith("stop if 2 or more stories") for b in bullets[1:])
    assert any(b.startswith("stop if any active story declares overlapping files") for b in bullets[1:])
    # The canonical rule in docs/PROJECT-STATUS.md covers only the start of a ready story (issue #479 renamed the statuses).
    policy = (REPO_ROOT / "docs" / "PROJECT-STATUS.md").read_text(encoding="utf-8")
    assert "Before a story that shows **Ready to implement** starts (its first draft PR)" in policy



# ─── The one Python fix-round rule (issue #630) ───────────────────────────────
# `hpw dispatcher in-flight fix-round` decides due / attempted / superseded for a
# PR head. Since #652 it is the only copy: the poll and the resume pass call it
# (tests/test_dispatcher_parity_review_loop.py records the entry equivalence).

from headless_pr_workflow.dispatcher import cli as dispatcher_cli  # noqa: E402
from headless_pr_workflow.dispatcher.in_flight import fix_round, plan_in_flight  # noqa: E402

BK = "codex-bookkeeping[bot]"
FIX_T_EARLY, FIX_T0, FIX_T1, FIX_T2 = ("2026-11-01T09:00:00Z", "2026-11-01T10:00:00Z", "2026-11-01T11:00:00Z",
                                       "2026-11-01T12:00:00Z")  # fmt: skip
OLD_HEAD = "c" * 40


def fix_comment(login: str, body: str, at: str) -> dict:
    return {"user": {"login": login}, "body": body, "created_at": at}


def findings_at(at: str, head: str = HEAD, login: str = BK) -> dict:
    return fix_comment(login, bookkeeping_marker("move-in-implementation", head), at)


def attempt_at(at: str, head: str = HEAD, pr: int = PR, login: str = BOT) -> dict:
    return fix_comment(login, f"Dispatcher: no push.\n\n<!-- hpw:dispatcher action=fix-round-attempt pr={pr} head={head} -->", at)


def unblock_at(at: str) -> dict:
    return fix_comment(PO, "/unblock", at)


def decide(story=(), prc=(), head: str = HEAD, pr: int = PR, **kw) -> dict:
    data = {"pr": {"number": pr, "head": {"sha": head}}, "story_comments": list(story), "pr_comments": list(prc)}
    data.update(kw.pop("data", {}))
    result = fix_round(data, dispatcher=kw.get("dispatcher", BOT), bookkeeping=kw.get("bookkeeping", BK), po=PO)
    return result.to_dict() | {"exit": result.exit_code}


def verdict(out: dict) -> tuple:
    return out["due"], out["attempted"], out["superseded"], out["start"]


FIX_ROUND_CASES = {
    # fix_round_due (tests/test_dispatcher_parity_review_loop.py CASES)
    "findings-on-head": ({"prc": [findings_at(FIX_T0)]}, (True, False, False, True)),
    "findings-on-older-head": ({"prc": [findings_at(FIX_T0, OLD_HEAD)]}, (False, False, False, False)),
    "findings-by-another-account": ({"prc": [findings_at(FIX_T0, login="someone")]}, (False, False, False, False)),
    # Divergence (4) of #556, option A: a tried round stays due (its WIP place in fix_round), and
    # the conflict rule reads start, which is false (conflict_round_rule: not fix-round-due).
    "findings-then-attempt": ({"prc": [findings_at(FIX_T0)], "story": [attempt_at(FIX_T1)]},
                              (True, True, False, False)),
    # fix_round_attempt_once_per_head
    "attempt-then-po-unblock": ({"prc": [findings_at(FIX_T0)], "story": [attempt_at(FIX_T1), unblock_at(FIX_T2)]},
                                (True, False, False, True)),
    "attempt-then-newer-findings": ({"prc": [findings_at(FIX_T2)], "story": [attempt_at(FIX_T1)]},
                                    (True, False, True, True)),
    "attempt-by-another-account": ({"prc": [findings_at(FIX_T0)], "story": [attempt_at(FIX_T1, login="someone")]},
                                   (True, False, False, True)),
    "newest-attempt-listed-first": (
        {"prc": [findings_at(FIX_T_EARLY)], "story": [attempt_at(FIX_T2), unblock_at(FIX_T1), attempt_at(FIX_T0)]},
        (True, True, False, False)),
    "attempt-on-older-head": ({"prc": [findings_at(FIX_T0)], "story": [attempt_at(FIX_T1, OLD_HEAD)]},
                              (True, False, False, True)),
    "attempt-on-another-pr": ({"prc": [findings_at(FIX_T0)], "story": [attempt_at(FIX_T1, pr=PR + 1)]},
                              (True, False, False, True)),
    "attempt-without-findings": ({"story": [attempt_at(FIX_T1)]}, (False, True, False, False)),
    "older-findings-do-not-supersede": ({"prc": [findings_at(FIX_T0)], "story": [attempt_at(FIX_T1)]},
                                        (True, True, False, False)),
    "findings-marker-upper-case": ({"prc": [fix_comment(BK, bookkeeping_marker("move-in-implementation", HEAD.upper()), FIX_T0)]},
                                   (True, False, False, True)),
    "findings-marker-quoted-by-another-account-after-attempt": (
        {"prc": [findings_at(FIX_T0), findings_at(FIX_T2, login="someone")], "story": [attempt_at(FIX_T1)]},
        (True, True, False, False)),
}


@pytest.mark.parametrize("case", sorted(FIX_ROUND_CASES))
def test_630_fix_round_rule_decides_every_case_of_the_copies(case):
    facts, expected = FIX_ROUND_CASES[case]
    out = decide(**facts)
    assert out["result"] == "read" and out["exit"] == 0 and out["ok"] is True
    assert verdict(out) == expected, case


def test_630_attempt_word_is_the_marker_holds_rule():
    assert decide(prc=[findings_at(FIX_T0)])["attempt"] == "absent"
    assert decide(prc=[findings_at(FIX_T0)], story=[attempt_at(FIX_T1)])["attempt"] == "holds"
    assert decide(prc=[findings_at(FIX_T0)], story=[attempt_at(FIX_T1), unblock_at(FIX_T2)])["attempt"] == "unblocked"


def test_630_heads_lists_every_head_with_findings_like_fix_round_heads():
    prc = [findings_at(FIX_T0, OLD_HEAD), findings_at(FIX_T1, HEAD.upper()), findings_at(FIX_T2),
           findings_at(FIX_T2, NEW_HEAD, login="someone")]  # fmt: skip
    out = decide(prc=prc)
    assert out["heads"] == sorted([HEAD, OLD_HEAD])
    assert out["findings_at"] == FIX_T2


def test_630_head_is_matched_whole_not_by_prefix():
    out = decide(prc=[findings_at(FIX_T0, HEAD + "a")], head=HEAD)
    assert verdict(out) == (False, False, False, False)


def test_630_tried_round_keeps_its_wip_place_in_the_plan():
    """Divergence (4): plan_in_flight lists a tried round in fix_round; the rule's due agrees."""

    story, prc = [attempt_at(FIX_T1)], [findings_at(FIX_T0)]
    row = {"number": STORY, "title": "t", "executors": ["claude-code-opus"], "review_loop": True,
           "pr": {"number": PR, "draft": False, "head": HEAD}, "gates_pass": False,
           "story_comments": story, "pr_comments": prc}  # fmt: skip
    plan = plan_in_flight([row], dispatcher=BOT, bookkeeping=BK, po=PO)
    assert [e["number"] for e in plan["fix_round"]] == [STORY] and plan["in_implementation"] == [STORY]
    out = decide(story=story, prc=prc)
    assert out["due"] is True and out["start"] is False


@pytest.mark.parametrize("data, error", [
    ({"pr": None}, "facts: the PR is not read"),
    ({"pr": {"head": {"sha": HEAD}}}, "facts: the PR number is not read"),
    ({"pr": {"number": PR, "head": {"sha": None}}}, "facts: the PR head SHA is not read"),
    ({"pr": {"number": PR}}, "facts: the PR head SHA is not read"),
    ({"pr": {"number": PR, "head": "not-a-sha"}}, "facts: the PR head SHA is not read"),
    ({"story_comments": None}, "comments: story_comments are not read"),
    ({"pr_comments": None}, "comments: pr_comments are not read"),
    ({"pr_comments": {"body": "x"}}, "comments: pr_comments are not read"),
    ({"story_comments": ["not a comment"]}, "comments: story_comments are not read"),
])
def test_630_read_failures_fail_closed(data, error):
    """An unread PR fact or comment list gives no decision: no round starts, no attempt is assumed absent."""

    out = decide(prc=[findings_at(FIX_T0)], data=data)
    assert out["result"] == "unreadable" and out["exit"] == 3 and out["ok"] is False
    assert out["error"] == error
    assert verdict(out) == (None, None, None, None) and out["attempt"] is None


@pytest.mark.parametrize("logins", [{"dispatcher": ""}, {"bookkeeping": " "}])
def test_630_unknown_marker_account_fails_closed(logins):
    out = decide(prc=[findings_at(FIX_T0)], story=[attempt_at(FIX_T1)], **logins)
    assert out["result"] == "unreadable" and out["exit"] == 3
    assert out["error"] == "markers: the dispatcher or bookkeeping account is not known"
    assert out["start"] is None


def test_630_input_that_is_not_an_object_fails_closed():
    result = fix_round([], dispatcher=BOT, bookkeeping=BK, po=PO)
    assert result.result == "unreadable" and result.exit_code == 3


def test_630_row_shaped_pr_is_read():
    out = decide(prc=[findings_at(FIX_T0)], data={"pr": {"number": PR, "head": HEAD}})
    assert out["result"] == "read" and out["start"] is True


def run_fix_round_cli(capsys, tmp_path, payload, *extra):
    path = tmp_path / "facts.json"
    path.write_text(payload if isinstance(payload, str) else json.dumps(payload), encoding="utf-8")
    code = dispatcher_cli.main(["in-flight", "fix-round", "--input", str(path), "--dispatcher", BOT,
                                "--bookkeeping", BK, "--po-login", PO, *extra])  # fmt: skip
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1, lines  # ADR-014: exactly one JSON line
    return code, json.loads(lines[0])


def test_630_cli_prints_one_json_line_and_needs_no_repository(capsys, tmp_path):
    payload = {"pr": {"number": PR, "head": {"sha": HEAD}}, "story_comments": [attempt_at(FIX_T1)],
               "pr_comments": [findings_at(FIX_T2)]}  # fmt: skip
    code, out = run_fix_round_cli(capsys, tmp_path, payload)
    assert code == 0
    assert {k: out[k] for k in ("block", "operation", "result", "pr", "head")} == {
        "block": "in-flight", "operation": "fix-round", "result": "read", "pr": PR, "head": HEAD}
    assert verdict(out) == (True, False, True, True)


def test_630_cli_unreadable_input_file_fails_closed(capsys, tmp_path):
    code, out = run_fix_round_cli(capsys, tmp_path, "{not json")
    assert code == 3 and out["result"] == "unreadable" and out["operation"] == "fix-round"


def test_630_cli_po_login_lifts_the_attempt(capsys, tmp_path):
    payload = {"pr": {"number": PR, "head": {"sha": HEAD}}, "story_comments": [attempt_at(FIX_T1), unblock_at(FIX_T2)],
               "pr_comments": [findings_at(FIX_T0)]}  # fmt: skip
    assert run_fix_round_cli(capsys, tmp_path, payload)[1]["start"] is True
    assert run_fix_round_cli(capsys, tmp_path, payload, "--po-login", "someone-else")[1]["start"] is False
