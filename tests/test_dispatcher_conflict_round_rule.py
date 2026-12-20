"""Tests of the Python conflict-round rule in conflict_round.py (#683).
The constants and helpers they share stay in the conflict-round test file."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from tests.dispatcher_fakes import REPO_ROOT, needs_tools
from tests.script_tools import windows_env
from tests.test_dispatcher_conflict_round import (  # noqa: F401
    HEAD, NEW_HEAD, PR, STORY,
)

pytestmark = needs_tools

# ── #683: the one Python rule (conflict_round.py) behind `hpw dispatcher conflict-round` ──

from headless_pr_workflow.dispatcher import conflict_round as rule  # noqa: E402
from headless_pr_workflow.dispatcher.in_flight import plan_in_flight  # noqa: E402

U_BOT, U_BK, U_PO = "rule-bot", "rule-bookkeeping", "rule-po"


def u_comment(login: str, body: str, at: str = "2026-11-10T10:00:00Z") -> dict:
    association = "OWNER" if login == U_PO else "NONE"
    return {"user": {"login": login}, "body": body, "created_at": at, "author_association": association}


def u_findings(head: str = HEAD) -> dict:
    return u_comment(U_BK, f"<!-- hpw:codex-review-bookkeeping action=move-in-implementation head={head} -->")


def u_pr(**fields) -> dict:
    return {"number": PR, "state": "open", "draft": False, "head": {"sha": HEAD},
            "mergeable": True, "mergeable_state": "clean", **fields}


U_ATTEMPT = f"<!-- hpw:dispatcher action=conflict-round-attempt pr={PR} head={HEAD} -->"
U_OWNER = f"<!-- hpw:dispatcher action=merge-owner pr={PR} head={HEAD} -->"
U_MISSING = f"<!-- hpw:dispatcher action=merge-owner-missing pr={PR} head={HEAD} -->"
U_DIRTY = {"mergeable": False, "mergeable_state": "dirty"}

WORDS_683 = {
    # case: (PR fields, story comments, PR comments, word)
    "draft": ({"draft": True, **U_DIRTY}, [], [], "not-open"),
    "closed": ({"state": "closed"}, [], [], "not-open"),
    "conflicting": (U_DIRTY, [], [], "owed"),
    "conflicting-dirty-only": ({"mergeable": None, "mergeable_state": "dirty"}, [], [], "owed"),
    "conflicting-tried": (U_DIRTY, [u_comment(U_BOT, U_ATTEMPT)], [], "tried"),
    "conflicting-tried-by-another-account": (U_DIRTY, [u_comment("someone", U_ATTEMPT)], [], "owed"),
    "conflicting-tried-then-po-unblock": (
        U_DIRTY, [u_comment(U_BOT, U_ATTEMPT), u_comment(U_PO, "/unblock", "2026-11-10T11:00:00Z")], [], "owed"),
    "conflicting-blocked": (U_DIRTY, [u_comment(U_PO, "## Blocked Declaration\nType: dependency\n")], [], "blocked"),
    "conflicting-with-findings": (U_DIRTY, [], [u_findings()], "fix-round-due"),
    "findings-on-an-older-head": (U_DIRTY, [], [u_findings(NEW_HEAD)], "owed"),
    "mergeability-unknown": ({"mergeable": None, "mergeable_state": "unknown"}, [], [], "unknown"),
    "clean-owned": ({}, [], [u_comment(U_BOT, U_OWNER)], "clean"),
    "clean-ownerless": ({}, [], [], "ownerless"),
    "clean-ownerless-reported": ({}, [u_comment(U_BOT, U_MISSING)], [], "ownerless-reported"),
    "clean-tried": ({}, [u_comment(U_BOT, U_ATTEMPT)], [], "tried"),
}


@pytest.mark.parametrize("case", sorted(WORDS_683))
def test_683_decide_conflict_round_words(case):
    fields, story, prc, word = WORDS_683[case]

    got = rule.decide_conflict_round(u_pr(**fields), story, prc, dispatcher=U_BOT, bookkeeping=U_BK, po=U_PO)

    assert got == word, case


def test_683_decide_is_unreadable_without_facts_or_accounts():
    assert rule.decide_conflict_round(u_pr(), [], [], dispatcher="", bookkeeping=U_BK, po=U_PO) is None
    assert rule.decide_conflict_round(u_pr(), [], [], dispatcher=U_BOT, bookkeeping="", po=U_PO) is None
    good = {"pr": u_pr(**U_DIRTY), "story_comments": [], "pr_comments": []}
    assert rule.decide(good, dispatcher=U_BOT, bookkeeping=U_BK, po=U_PO).fields == {"word": "owed", "head": HEAD}
    for bad in (None, {"pr": None}, {**good, "story_comments": None}, {**good, "pr_comments": "x"},
                {**good, "pr": {**good["pr"], "number": True}}):
        result = rule.decide(bad, dispatcher=U_BOT, bookkeeping=U_BK, po=U_PO)
        assert result.result == "unreadable" and result.fields["word"] is None, bad


def run_683(status: str = "success", conclusion: str | None = "success", at: str = "2026-11-10T10:00:00Z",
            name: str = "pytest") -> dict:
    return {"name": name, "status": status, "conclusion": conclusion, "started_at": at}


GREEN_683 = {
    "success": ([run_683()], True),
    "failure": ([run_683(conclusion="failure")], False),
    "pending": ([run_683(status="in_progress", conclusion=None)], False),
    "skipped": ([run_683(conclusion="skipped")], False),
    "absent": ([], False),
    "rerun-green-after-failure": ([run_683(conclusion="failure"), run_683(at="2026-11-10T11:00:00Z")], True),
    "rerun-red-after-success": ([run_683(at="2026-11-10T11:00:00Z", conclusion="failure"), run_683()], False),
    "other-check-failing": ([run_683(), run_683(conclusion="failure", name="lint")], True),
}


@pytest.mark.parametrize("case", sorted(GREEN_683))
def test_683_pytest_green_on_the_head(case):
    runs, green = GREEN_683[case]

    assert rule.pytest_green(runs) is green, case
    assert rule.pytest({"check_runs": runs}, HEAD).fields == {"head": HEAD, "green": green}


def test_683_pytest_check_runs_that_cannot_be_read_are_not_green():
    result = rule.pytest(None, HEAD)
    assert result.result == "unreadable" and result.fields["green"] is False


OUTCOME_683 = {
    # case: (session rc, PR, check runs document, dry run, outcome)
    "session-failed": (1, u_pr(), {"check_runs": [run_683()]}, False, "session-failed"),
    "still-conflicting": (0, u_pr(**U_DIRTY), {"check_runs": [run_683()]}, False, "conflicting"),
    "red-head": (0, u_pr(), {"check_runs": [run_683(conclusion="failure")]}, False, "not-green"),
    "check-runs-unreadable": (0, u_pr(), None, False, "not-green"),
    "pr-unreadable-green": (0, None, {"check_runs": [run_683()]}, False, "hand-off"),
    "green": (0, u_pr(), {"check_runs": [run_683()]}, False, "hand-off"),
    "dry-run": (0, None, None, True, "hand-off"),
}


@pytest.mark.parametrize("case", sorted(OUTCOME_683))
def test_683_how_a_conflict_round_ends(case):
    rc, pr, runs, dry, expected = OUTCOME_683[case]

    assert rule.decide_outcome(rc, pr, runs, dry_run=dry) == expected
    assert rule.outcome({"pr": pr, "check_runs": runs, "dry_run": dry}, rc).fields == {"outcome": expected}


def test_683_the_merge_gate_shares_the_checks_evaluation():
    gate = (REPO_ROOT / "scripts" / "merge-gate-summary").read_text(encoding="utf-8")
    body = gate.split("def _checks_value(", 1)[1].split("\ndef ", 1)[0]
    assert "return checks_value(context.status_checks, required_checks, policy_kind)" in body


@pytest.mark.parametrize(("value", "maximum"), [(None, 3), ("", 3), ("  ", 3), ("1", 1), (" 4 ", 4), ("12", 12)])
def test_683_fix_round_max_reads_the_variable(value, maximum):
    assert rule.fix_round_max(value) == maximum


@pytest.mark.parametrize("value", ["0", "-1", "abc", "2.5", "3x", "01"])
def test_683_an_invalid_fix_round_max_is_refused(value):
    with pytest.raises(rule.InvalidMaximum, match="CODEX_FIX_ROUND_MAX must be a whole number of one or more"):
        rule.fix_round_max(value)
    assert rule.limit({"heads": []}, value).result == "unreadable"


@pytest.mark.parametrize(("heads", "maximum", "round_", "over"),
                         [(["a"], 3, 1, False), (["a", "b", "c"], 3, 3, False), (["a", "b", "c", "d"], 3, 4, True),
                          (["a", "a", "b"], 1, 2, True)])
def test_683_decide_fix_round_limit(heads, maximum, round_, over):
    assert rule.decide_fix_round_limit(heads, maximum) == {"round": round_, "maximum": maximum, "over": over}
    assert rule.limit({"heads": heads}, str(maximum)).fields == {"round": round_, "maximum": maximum, "over": over}


def test_683_the_plan_marks_a_round_above_the_maximum():
    prc = [u_findings(f"{i:x}" * 40) for i in range(1, 4)] + [u_findings()]
    row = {"number": STORY, "title": "Story", "executors": ["claude-code-opus"], "review_loop": True,
           "pr": {"number": PR, "draft": False, "head": HEAD}, "merged": False, "gates_pass": False,
           "story_comments": [], "pr_comments": prc}
    over = plan_in_flight([row], dispatcher=U_BOT, bookkeeping=U_BK, po=U_PO)
    within = plan_in_flight([row], dispatcher=U_BOT, bookkeeping=U_BK, po=U_PO, fix_round_max=4)

    assert [e["over_max"] for e in over["fix_round"]] == [True] and over["in_implementation"] == [STORY]
    assert [e["over_max"] for e in within["fix_round"]] == [False]


def test_683_the_cli_follows_the_call_contract():
    env = {**windows_env(), "PYTHONPATH": (REPO_ROOT / "src").as_posix()}

    def call(*args: str, stdin: str) -> tuple[int, dict]:
        proc = subprocess.run([sys.executable, "-m", "headless_pr_workflow.dispatcher", "conflict-round", *args],
                              input=stdin, capture_output=True, text=True, env=env, timeout=60, check=False)
        lines = proc.stdout.strip().splitlines()
        assert len(lines) == 1, proc.stdout + proc.stderr
        return proc.returncode, json.loads(lines[0])

    rc, out = call("fix-round-max", "--max", "2", stdin='{"heads": ["a", "b", "c"]}')
    assert rc == 0 and out["result"] == "read" and out["over"] is True and out["block"] == "conflict-round"
    rc, out = call("fix-round-max", "--max", "0", stdin='{"heads": []}')
    assert rc == 3 and out["result"] == "unreadable" and "CODEX_FIX_ROUND_MAX" in out["error"]
    rc, out = call("decide", "--dispatcher", U_BOT, "--bookkeeping", U_BK, "--po-login", U_PO, stdin="not json")
    assert rc == 3 and out["result"] == "unreadable"
    rc, out = call("outcome", "--session-rc", "0", stdin="not json")
    assert rc == 0 and out["outcome"] == "not-green"
    rc, out = call("pytest", "--head", HEAD, stdin=json.dumps({"check_runs": [run_683()]}))
    assert rc == 0 and out["green"] is True
