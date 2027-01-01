"""Entry-equivalence tests of the one fix-round rule (#652) and the conflict round (#683).

The same facts go through the poll path and the resume pass; the baseline cases and helpers stay in
``tests/test_dispatcher_parity_review_loop.py``.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import pytest

from headless_pr_workflow.dispatcher.in_flight import plan_in_flight
from tests.dispatcher_fakes import REPO_ROOT, needs_tools
from tests.test_dispatcher_parity_review_loop import (
    ATTEMPT,
    BK,
    BOT,
    CASES,
    FOUND,
    HEAD,
    INVOKE_TEXT,
    LIB,
    MAX,
    OLD,
    OTHER,
    PO,
    PR,
    STORY,
    T0,
    T1,
    T_EARLY,
    T_FIND,
    _function,
    bash,
    comment,
    conflict_rule_start,
    facts,
    findings,
    fix_round_max_decisions,
    heads,
    plan,
    poll_rule,
    python_fix_round,
    resume_fix_round_facts,
    resume_rule,
    step,
    unblock,
)

pytestmark = [
    needs_tools,
    pytest.mark.skipif(sys.platform == "win32",
                       reason="the real hpw runs gh through Python subprocess, which cannot start the bash gh fake"),
]  # fmt: skip

# ── Entry equivalence of the one fix-round rule (issue #652, AC 2) ────────────
# The same facts go through the poll path and the resume path. Each path reads due, attempted and start
# from the one rule: the poll through plan_in_flight (due) and the fields conflict_round_rule reads, the
# resume pass through the fix_round_facts shim of resume_fix_round. A path changed to decide differently
# (a copy of its own, another marker or another account) fails here.

EQUIVALENCE: dict[str, tuple[dict[str, Any], tuple[bool, bool, bool]]] = {
    "findings-on-head": (facts(prc=FOUND), (True, False, True)),
    "no-findings": (facts(), (False, False, False)),
    "findings-on-older-head": (facts(prc=[comment(BK, findings(OLD), T_FIND)]), (False, False, False)),
    "findings-by-another-account": (facts(prc=[comment(OTHER, findings(), T_FIND)]), (False, False, False)),
    # Divergence (4) of #556, option A (PO decision of 2026-11-16): due, attempted, no round.
    "findings-then-attempt": (facts(prc=FOUND, story=[comment(BOT, ATTEMPT, T0)]), (True, True, False)),
    "attempt-then-po-unblock": (facts(prc=FOUND, story=[comment(BOT, ATTEMPT, T0), unblock(T1)]), (True, False, True)),
    "attempt-then-newer-findings": (facts(prc=[comment(BK, findings(), T1)], story=[comment(BOT, ATTEMPT, T0)]),
                                    (True, False, True)),
    "attempt-by-another-account": (facts(prc=FOUND, story=[comment(OTHER, ATTEMPT, T0)]), (True, False, True)),
    "newest-attempt-listed-first": (
        facts(prc=FOUND, story=[comment(BOT, ATTEMPT, T1), unblock(T0), comment(BOT, ATTEMPT, T_EARLY)]),
        (True, True, False)),
}  # fmt: skip


def poll_path(f: dict[str, Any], tmp: Path) -> tuple[bool, bool, bool]:
    """Due from ``plan_in_flight``; start from ``conflict_round_rule``, whose rule (#683) calls ``decide_fix_round``
    in Python and reads only ``start``, so ``attempted`` comes from that call of the one rule."""

    start = conflict_rule_start(tmp, f)
    fields = python_fix_round(f)
    assert start is not None and fields is not None
    return step(f) == "fix_round", fields["attempted"], start


def resume_path(f: dict[str, Any], tmp: Path) -> tuple[bool, bool, bool]:
    fields = resume_fix_round_facts(tmp, f)
    assert fields is not None
    return fields["due"], fields["attempted"], fields["start"]


@pytest.mark.parametrize("case", sorted(EQUIVALENCE))
def test_652_poll_and_resume_decide_the_fix_round_alike(case, tmp_path):
    f, expected = EQUIVALENCE[case]

    poll, resume = poll_path(f, tmp_path / "poll"), resume_path(f, tmp_path / "resume")

    assert poll == resume == expected, case
    python = python_fix_round(f)
    assert python is not None and (python["due"], python["attempted"], python["start"]) == expected
    # The conflict rule's word follows start on both entries (poll and conflict_round_state).
    word = resume_rule(tmp_path / "rule", f)
    assert (word == "fix-round-due") == expected[2], (case, word)
    rc, out = bash(tmp_path / "poll-rule", f, 'cat "$FACTS/pr.json" "$FACTS/story.json" "$FACTS/prc.json" '
                                              f'| conflict_round_rule "{BOT}" "{BK}" "{PO}"')  # fmt: skip
    assert rc == 0 and out == word


@pytest.mark.parametrize("fail", ["story", "prc"])
def test_652_unreadable_comments_start_no_round_on_either_entry(fail, tmp_path):
    f = facts(prc=FOUND, fail=(fail,))

    assert resume_fix_round_facts(tmp_path / "resume", f) is None
    assert resume_rule(tmp_path / "rule", f) == "unreadable"
    assert poll_rule(tmp_path / "poll", f) == "unreadable"  # the review step's conflict rule fails closed
    assert step(f) == "review" and plan(f)["in_implementation"] == []


def test_652_findings_then_attempt_keeps_the_wip_place():
    """The PO decision of 2026-11-16 on #556, case (4): the tried round stays in fix_round."""

    f, _ = EQUIVALENCE["findings-then-attempt"]
    result = plan(f)
    assert [e["number"] for e in result["fix_round"]] == [STORY] and result["in_implementation"] == [STORY]


def test_652_each_entry_calls_the_one_rule():
    # Since #683 conflict-round.sh is a shim of conflict_round.py, whose rule calls decide_fix_round itself.
    conflict_round = (LIB / "conflict-round.sh").read_text(encoding="utf-8")
    assert "dispatcher conflict-round decide" in conflict_round
    assert "move-in-implementation" not in conflict_round and "fix-round-attempt" not in conflict_round
    rule = (REPO_ROOT / "src" / "headless_pr_workflow" / "dispatcher" / "conflict_round.py").read_text(encoding="utf-8")
    decide = rule.split("def decide_conflict_round(", 1)[1].split("\ndef ", 1)[0]
    assert "decide_fix_round(" in decide and "move-in-implementation" not in rule
    shim = _function("fix_round_facts")
    assert '"$HPW_BIN" dispatcher in-flight fix-round' in shim
    for gone in ("fix_round_due", "fix_round_heads", "head_in_list", "fix_round_attempt_superseded"):
        assert not re.search(rf"^{gone}\(\)", INVOKE_TEXT, re.MULTILINE), gone
        assert not re.search(rf"\b{gone}\b", INVOKE_TEXT), gone
    resume = re.search(r"^resume_fix_round\(\) \{\n.*?^\}\n", INVOKE_TEXT, re.MULTILINE | re.DOTALL).group(0)
    hand_off = _function("hand_off_to_codex_review_loop")
    # Since #775 the fix-round step's branch is the plan's (fix_round_branch): only the hand-off check reads the shim.
    assert "fix_round_facts " not in resume and "fix_round_facts " in hand_off
    in_flight = (REPO_ROOT / "src" / "headless_pr_workflow" / "dispatcher" / "in_flight.py").read_text(encoding="utf-8")
    plan_source = in_flight.split("def plan_in_flight(", 1)[1].split("\ndef ", 1)[0]
    assert "decide_fix_round(" in plan_source and "findings_on_head" not in in_flight


# ── Entry equivalence of the conflict-round rule and the fix-round maximum (issue #683, AC 3) ──
# The same PR facts go through the poll path (plan_in_flight, then conflict_round_rule for review, merge and
# fix-round rows) and the resume pass (conflict_round_state; resume_fix_round's fix-round-max call). Both ask
# conflict_round.py. An entry changed to decide differently (the pre-#683 poll, another maximum) fails here.


def _nothing(word: str) -> str:
    return word if word in ("owed", "unreadable") else "nothing"


@pytest.mark.parametrize("case", sorted(CASES["conflict_round_owed"]))
def test_683_poll_and_resume_decide_the_conflict_round_alike(case, tmp_path):
    f, _ = CASES["conflict_round_owed"][case]

    poll, resume = poll_rule(tmp_path / "poll", f), resume_rule(tmp_path / "rule", f)

    assert _nothing(poll) == _nothing(resume), (case, poll, resume)


@pytest.mark.parametrize(("count", "expected"), [(1, "fix round"), (3, "fix round"), (4, "blocked")])
def test_683_poll_and_resume_decide_the_fix_round_limit_alike(count, expected, tmp_path):
    decisions = fix_round_max_decisions(facts(prc=heads(count)), tmp_path)

    assert set(decisions.values()) == {expected}, decisions


def test_683_an_entry_that_decides_differently_fails_the_equivalence(tmp_path):
    f, _ = CASES["conflict_round_owed"]["conflicting-in-merge-step"]
    # The pre-#683 poll checked review-step rows only: it would not owe the round the resume pass owes.
    assert _nothing(poll_rule(tmp_path / "old-poll", f, ("review",))) != _nothing(resume_rule(tmp_path / "rule", f))
    # A plan with another maximum than the resume pass's fix round decides the fourth round differently.
    row_plan = plan_in_flight([{"number": STORY, "title": "Story", "executors": ["claude-code-opus"], "review_loop": True,
                                "pr": {"number": PR, "draft": False, "head": HEAD}, "merged": False, "gates_pass": False,
                                "story_comments": [], "pr_comments": heads(4)}],
                              dispatcher=BOT, bookkeeping=BK, po=PO, fix_round_max=4)  # fmt: skip
    assert row_plan["fix_round"][0]["over_max"] is False
    assert fix_round_max_decisions(facts(prc=heads(4)), tmp_path / "max")[MAX[0]] == "blocked"
