"""A story in flight whose refinement is older than the PO's ``/unblock`` is refined again (issue #824).

``choose_next`` over hand-built facts (the helpers of tests/test_dispatcher_scheduler.py) and the one rule function
``refine_after_unblock_gate``; the resume pass's stop is in tests/test_dispatcher_in_flight_resume.py and the parity of
both in tests/test_dispatcher_parity_in_flight.py.
"""

from __future__ import annotations

import inspect
from pathlib import Path

import pytest

from headless_pr_workflow.dispatcher import rules
from headless_pr_workflow.dispatcher.in_flight import resume_gate
from headless_pr_workflow.dispatcher.scheduler import Limits, refine_after_unblock_gate
from tests.test_dispatcher_scheduler import (
    AFTER, LATER, LIMITS, NO_BLOCKER, OPEN, UNBLOCKED, chosen, decide, epic, failed, feature, issue, passed, skips,
    waits_for,
)  # fmt: skip

ROOT = Path(__file__).resolve().parents[1]
STORY = 30
FULL = Limits(wip=2, buffer_min=0, buffer_max=0)
REFINED_AGAIN = "2026-11-04T00:00:00Z"  # a refinement after the /unblock (UNBLOCKED.unblocked_at is LATER)
MERGED = "2026-11-05T00:00:00Z"
STOP = (f"[RESUME SKIP] #{STORY}: refinement older than the PO's /unblock; no fix round, conflict round, /review "
        "or /merge until it is re-refined")  # fmt: skip


def answered(*, reasons=("summary-before-unblock",), refinement=None, blocker=None, **kw):
    """Story 30 as ``facts read`` gives it after the PO's ``/unblock``: not refined, its reasons and its blocker."""

    return issue(STORY, refined=False, ready=False, refinement=passed(AFTER) if refinement is None else refinement,
                 blocker=UNBLOCKED if blocker is None else blocker, reasons=list(reasons), **kw)  # fmt: skip


def run(story, *, lists="flight", limits=LIMITS, epics=None):
    where = {"active": [STORY]} if lists == "active" else {"flight": [STORY]}
    return decide(epics or [epic()], [feature(), story], limits=limits, **where)


def gate(story, epics=None):
    return resume_gate(STORY, facts={"result": "read", "epics": epics or [epic()], "issues": [story]}, read_facts=True)


def test_regression_a_story_in_flight_with_summary_before_unblock_is_refined_and_stopped():
    # On main at 104ca91 choose_next skipped it (only a stale record was refined) and resume_gate allowed every
    # session, so the story waited with no refinement, review, merge or blocker (#775 / PR #820).
    story = answered()
    assert chosen(run(story)) == ("refine", STORY, 2, "unblocked")
    answer = gate(story)
    assert (answer["allowed"], answer["reason"], answer["log"], answer["stderr"]) == (
        False, "refine-after-unblock", STOP, False)  # fmt: skip


# ── AC 1: the selection with `unblocked` ─────────────────────────────────────


@pytest.mark.parametrize("lists", ["active", "flight"])
@pytest.mark.parametrize("limits", [LIMITS, FULL], ids=["buffer-open", "buffer-full"])
@pytest.mark.parametrize("reasons", [("summary-before-unblock",), ("no-passing-summary", "summary-before-unblock")])
def test_ac1_a_story_in_either_list_is_refined_with_unblocked_also_with_a_full_buffer(lists, limits, reasons):
    d = run(answered(reasons=reasons), lists=lists, limits=limits)
    assert chosen(d) == ("refine", STORY, 2, "unblocked") and STORY not in skips(d)


def test_ac1_an_answered_review_finding_waiver_blocker_is_refined_the_same_way():
    # The waiver blocker of a fix round is a `Type: decision` Blocked Declaration; facts read gives it as any other.
    waiver = {**UNBLOCKED, "url": "https://github.com/o/r/issues/30#issuecomment-1"}
    assert chosen(run(answered(blocker=waiver), limits=FULL)) == ("refine", STORY, 2, "unblocked")


def test_ac1_a_stale_record_still_comes_first_within_step_2():
    stale = answered(stale=True)
    fresh = {**answered(), "number": 31}
    d = decide([epic()], [feature(), stale, fresh], flight=[STORY, 31])
    assert chosen(d) == ("refine", STORY, 2, "stale-record")


# ── AC 2: the selection with `spec-merged` ───────────────────────────────────


@pytest.mark.parametrize("waited", [{"epic": 10}, {"epic": 504}, {"pr": 843}], ids=["own-epic", "other-epic", "spec-pr"])
def test_ac2_a_failed_refinement_after_the_unblock_is_refined_again_once_its_spec_merged(waited):
    before = answered(reasons=["no-passing-summary"], refinement=waits_for(REFINED_AGAIN, state="not-merged", **waited))
    d = run(before)
    assert chosen(d) is None and skips(d)[STORY] == "last-refinement-failed"
    after = answered(reasons=["no-passing-summary"], refinement=waits_for(REFINED_AGAIN, merged_at=MERGED, **waited))
    assert chosen(run(after)) == ("refine", STORY, 2, "spec-merged")
    assert chosen(run(after, lists="active", limits=FULL)) == ("refine", STORY, 2, "spec-merged")


def test_ac2_a_spec_merged_before_the_failed_refinement_lifts_nothing():
    story = answered(reasons=["no-passing-summary"], refinement=waits_for(REFINED_AGAIN, epic=504, merged_at=AFTER))
    assert skips(run(story))[STORY] == "last-refinement-failed"


# ── AC 4: today's paths ──────────────────────────────────────────────────────


@pytest.mark.parametrize("story", [
    issue(STORY, refined=False, ready=False, refinement=failed(AFTER), reasons=["no-passing-summary"]),  # no answer
    issue(STORY, refinement=passed(REFINED_AGAIN), blocker=UNBLOCKED),  # refined after the /unblock, passed
    issue(STORY, refinement=passed(AFTER), blocker=UNBLOCKED),  # spec #519's exemption: refined although older
    issue(STORY, refined=False, ready=False, refinement=passed(AFTER), blocker=NO_BLOCKER,
          reasons=["summary-before-unblock"]),  # a reason with no answered blocker
], ids=["no-answered-blocker", "refined-after-unblock", "exemption", "no-blocker-state"])  # fmt: skip
def test_ac4_a_story_in_flight_with_no_due_refinement_is_neither_chosen_nor_stopped(story):
    assert refine_after_unblock_gate(story) is None
    d = run(story)
    assert chosen(d) is None and STORY not in skips(d)
    assert gate(story)["allowed"] is True


def test_ac4_an_open_decision_blocker_still_skips_and_is_not_stopped_by_this_rule():
    story = issue(STORY, refined=False, ready=False, blocker=OPEN, reasons=["open-decision-blocker"], stale=True)
    assert skips(run(story))[STORY] == "open-decision-blocker"
    assert refine_after_unblock_gate(story) is None and gate(story)["reason"] == "stale-record"


def test_ac4_a_stale_record_still_gives_stale_record_in_the_resume_gate():
    assert gate(answered(stale=True))["reason"] == "stale-record"


def test_ac4_finishing_a_merged_pr_asks_only_the_story_part():
    answer = resume_gate(STORY, labels=["type:bug", "executor:claude-code-opus"], executors=("claude-code-opus",),
                         facts={"result": "read", "epics": [epic()], "issues": [answered()]})  # fmt: skip
    assert answer["allowed"] is True


def test_ac4_a_story_not_in_flight_keeps_its_step_and_reason():
    d = decide([epic()], [feature(), answered()])
    assert chosen(d) == ("refine", STORY, 2, "unblocked")


# ── AC 5: one function on the facts entry alone ──────────────────────────────


@pytest.mark.parametrize("entry, answer", [
    ({"refined": False, "reasons": ["summary-before-unblock"], "decision_blocker": {"state": "unblocked"}}, "unblocked"),
    ({"refined": False, "reasons": ["no-passing-summary"], "decision_blocker": {"state": "unblocked"}}, "waiting"),
    ({"refined": False, "reasons": ["no-passing-summary"], "decision_blocker": {"state": "open"}}, None),
    ({"refined": True, "reasons": [], "decision_blocker": {"state": "unblocked"}}, None),
    ({"refined": False, "reasons": ["record-stale"], "decision_blocker": {"state": "unblocked"}}, None),
    ({}, None),
])  # fmt: skip
def test_ac5_the_rule_reads_only_refined_reasons_and_the_blocker_state(entry, answer):
    assert refine_after_unblock_gate(entry) == answer


def test_ac5_the_rule_compares_no_times_and_is_registered_with_both_callers():
    source = inspect.getsource(refine_after_unblock_gate)
    body = source.split('"""')[2]
    assert "created_at" not in body and "unblocked_at" not in body and "merged_at" not in body
    rule = next(r for r in rules.RULES if r.name == "refine_after_unblock")
    assert rule.owner.endswith("scheduler.py") and rule.duplicates == ()
    assert [impl.marker for impl in rule.implementations] == ["choose_next", "refine_after_unblock_gate"]
    in_flight = (ROOT / "src/headless_pr_workflow/dispatcher/in_flight.py").read_text(encoding="utf-8")
    assert "refine_after_unblock_gate(entry)" in in_flight
    row = next(line for line in (ROOT / "docs/DISPATCHER-DECISIONS.md").read_text(encoding="utf-8").splitlines()
               if line.startswith("| `refine_after_unblock` |"))  # fmt: skip
    assert "refine_after_unblock_gate" in row and "resume_gate" in row


# ── AC 6: the documents state the rule ───────────────────────────────────────


def test_ac6_the_scheduler_document_states_the_rule():
    text = (ROOT / "docs/commands/dispatcher-scheduler.md").read_text(encoding="utf-8")
    step2 = next(line for line in text.splitlines() if line.startswith("| 2 — re-refinement and resume |"))
    assert "`--in-implementation` or `--in-flight`" in step2 and "`spec-merged`" in step2
    flight = next(line for line in text.splitlines() if line.startswith("- `--in-flight`:"))
    implementing = next(line for line in text.splitlines() if line.startswith("- `--in-implementation`:"))
    assert "`/unblock`" in flight and "`/unblock`" in implementing
    blocker = next(line for line in text.splitlines() if line.startswith("- **Decision blocker.**"))
    assert "`--in-flight`" in blocker and "waiver blocker" in blocker
    rule = next(line for line in text.splitlines() if line.startswith("- **Stories in implementation or in flight.**"))
    for word in ("refine_after_unblock_gate", "summary-before-unblock", "no-passing-summary", "`unblocked`",
                 "`spec-merged`", "`last-refinement-failed`", "refine-after-unblock"):  # fmt: skip
        assert word in rule, word
    reasons = next(line for line in text.splitlines() if line.startswith("- `action`:"))
    assert "`spec-merged`" in reasons


def test_ac6_the_review_loop_document_names_the_stop_and_its_log_line():
    text = (ROOT / "docs/DISPATCHER-REVIEW-LOOP.md").read_text(encoding="utf-8")
    section = next(line for line in text.splitlines() if line.startswith("**Stale spec record (F2.7).**"))
    assert "`refine-after-unblock`" in section
    assert STOP.replace(f"#{STORY}", "#<n>") in section
