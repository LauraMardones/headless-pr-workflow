"""Scheduler rule: ``hpw dispatcher scheduler next`` (issue #473, ADR-010, ADR-014).

``choose_next`` is tested over hand-built facts: no gateway at all. The command is tested
through the fake gateway of tests/test_dispatcher_facts_block.py, which fails on any write.
"""

from __future__ import annotations

import inspect
import json

import pytest

from headless_pr_workflow.dispatcher import cli
from headless_pr_workflow.dispatcher.gateway import GatewayError
from headless_pr_workflow.dispatcher.scheduler import InvalidLimits, Limits, choose_next, load_limits, next_action

from tests.test_dispatcher_facts_block import PO, TOKEN, FakeGateway, spec_line, story_body, summary

SPEC_AT = "2026-11-01T00:00:00Z"
BEFORE = "2026-10-01T00:00:00Z"
AFTER = "2026-11-02T00:00:00Z"
LATER = "2026-11-03T00:00:00Z"
LIMITS = Limits(wip=2, buffer_min=2, buffer_max=4)
ENV = {"WIP_LIMIT_IMPLEMENTATION": "2", "READY_BUFFER_MIN": "2", "READY_BUFFER_MAX": "4"}


def passed(at=AFTER):
    return {"created_at": at, "refine_check": "pass", "url": None}


def failed(at=AFTER):
    return {"created_at": at, "refine_check": "fail", "url": None}


NONE = {"created_at": None, "refine_check": "none", "url": None}
NO_BLOCKER = {"state": "none", "created_at": None, "unblocked_at": None, "url": None}
OPEN = {"state": "open", "created_at": AFTER, "unblocked_at": None, "url": None}
UNBLOCKED = {"state": "unblocked", "created_at": AFTER, "unblocked_at": LATER, "url": None}


def epic(number=10, *, prio="prio:P1", spec="merged", committed=SPEC_AT, record="current", refinement=None,
         blocker=None):  # fmt: skip
    merged = spec == "merged"
    return {
        "number": number, "title": f"E{number}", "prio": prio,
        "spec": {"state": spec, "path": f"specs/{number}-x/spec.md" if merged else None, "commit": "a" * 40 if merged else None,
                 "committed_at": committed if merged else None,
                 "reason": None if merged else f"no specs/{number}-*/spec.md on main"},
        "record": {"state": record, "path": None, "commit": None},
        "stale": merged and record in ("stale", "invalid"),
        "refinement": passed() if refinement is None else refinement,
        "decision_blocker": NO_BLOCKER if blocker is None else blocker,
    }  # fmt: skip


def issue(number, *, kind="story", parent=10, feature=20, prio=None, refined=True, ready=None, stale=False,
          prefix=None, files=(), refinement=None, blocker=None, reasons=None):  # fmt: skip
    ready = (refined and kind != "feature") if ready is None else ready
    if refinement is None:
        refinement = passed() if refined or stale else NONE
    return {
        "number": number, "title": f"T{number}", "type": kind, "prio": prio, "epic": parent,
        "feature": feature if kind != "feature" else None, "criterion_prefix": prefix if kind == "feature" else None,
        "record": {"state": "stale" if stale else "current", "path": None, "commit": None},
        "refinement": refinement, "decision_blocker": NO_BLOCKER if blocker is None else blocker,
        "dependencies": None, "files_affected": None if files is None else list(files),
        "refined": refined, "ready": ready, "stale": stale, "reasons": [] if reasons is None else reasons,
    }  # fmt: skip


def feature(number=20, **kw):
    kw.setdefault("refined", True)
    return issue(number, kind="feature", **kw)


def facts(epics, issues):
    return {"ok": True, "block": "facts", "operation": "read", "result": "read", "epics": epics, "issues": issues,
            "error": None}  # fmt: skip


def decide(epics, issues, active=(), limits=LIMITS, flight=()):
    return choose_next(facts(epics, issues), in_implementation=list(active), limits=limits, in_flight=list(flight))


def chosen(decision):
    a = decision.action
    return None if a is None else (a["kind"], a["issue"], a["step"], a["reason"])


def skips(decision):
    return {s["issue"]: s["reason"] for s in decision.skipped}


# ── AC 2: limits ──────────────────────────────────────────────────────────────


def test_limits_read_like_limits_sh():
    assert load_limits({"WIP_LIMIT_IMPLEMENTATION": "08", "READY_BUFFER_MIN": "0", "READY_BUFFER_MAX": "0"}) == Limits(8, 0, 0)


@pytest.mark.parametrize("name, value, text", [
    ("WIP_LIMIT_IMPLEMENTATION", None, "WIP_LIMIT_IMPLEMENTATION is not set or is empty (value: unset)"),
    ("READY_BUFFER_MIN", "", 'READY_BUFFER_MIN is not set or is empty (value: "")'),
    ("READY_BUFFER_MAX", "x3", 'READY_BUFFER_MAX is not a whole number (value: "x3")'),
    ("READY_BUFFER_MAX", "-1", 'READY_BUFFER_MAX is not a whole number (value: "-1")'),
    ("READY_BUFFER_MIN", " 2", 'READY_BUFFER_MIN is not a whole number (value: " 2")'),
    ("WIP_LIMIT_IMPLEMENTATION", "0", 'WIP_LIMIT_IMPLEMENTATION must be 1 or more (value: "0")'),
    ("WIP_LIMIT_IMPLEMENTATION", "00", 'WIP_LIMIT_IMPLEMENTATION must be 1 or more (value: "00")'),
    ("READY_BUFFER_MIN", "5", "READY_BUFFER_MIN (5) is greater than READY_BUFFER_MAX (4)"),
])  # fmt: skip
def test_invalid_limits_name_the_variable_and_value(name, value, text):
    env = dict(ENV)
    if value is None:
        env.pop(name)
    else:
        env[name] = value
    with pytest.raises(InvalidLimits) as error:
        load_limits(env)
    assert text in str(error.value)


# ── AC 3: order of steps ──────────────────────────────────────────────────────


def test_re_refinement_before_epic_refinement():
    d = decide([epic(10, record="missing"), epic(11, record="current")], [feature(21, parent=11, stale=True, refined=False)])
    assert chosen(d) == ("refine", 21, 2, "stale-record")


def test_epic_refinement_before_feature_refinement():
    d = decide([epic(10, record="missing"), epic(11)], [feature(21, parent=11, refined=False)])
    assert chosen(d) == ("refine", 10, 3, "new-spec") and d.action["type"] == "epic" and d.action["epic"] == 10


def test_feature_refinement_before_implementation_start():
    d = decide([epic()], [feature(20), feature(21, refined=False), issue(30)])
    assert chosen(d) == ("refine", 21, 4, "not-refined")


def test_implementation_start_before_story_refinement():
    d = decide([epic()], [feature(20), issue(30), issue(31, refined=False)])
    assert chosen(d) == ("implement", 30, 5, "ready")
    assert d.action == {"kind": "implement", "issue": 30, "type": "story", "epic": 10, "step": 5, "reason": "ready"}


def test_story_refinement_when_nothing_else():
    d = decide([epic()], [feature(20), issue(31, refined=False)])
    assert chosen(d) == ("refine", 31, 6, "not-refined") and d.result == "refine"


def test_idle():
    d = decide([epic()], [feature(20)])
    assert d.action is None and d.result == "idle"


def test_within_step_2_epic_then_feature_then_story_in_implementation_then_resume():
    epics_ = [epic(10), epic(11, record="stale")]
    items = [feature(20), feature(21, stale=True, refined=False), issue(30, stale=True, refined=False),
             issue(31, refined=False, refinement=passed(AFTER), blocker=UNBLOCKED)]  # fmt: skip
    assert chosen(decide(epics_, items, active=[30])) == ("refine", 11, 2, "scope-change")
    assert chosen(decide(epics_[:1], items, active=[30])) == ("refine", 21, 2, "stale-record")
    items[1] = feature(21)
    assert chosen(decide(epics_[:1], items, active=[30])) == ("refine", 30, 2, "stale-record")
    assert chosen(decide(epics_[:1], items)) == ("refine", 31, 2, "unblocked")


# ── AC 4: Epic refinement after a spec merge ──────────────────────────────────


def test_new_spec_epic_is_step_3():
    d = decide([epic(record="missing", refinement=NONE)], [])
    assert chosen(d) == ("refine", 10, 3, "new-spec")


@pytest.mark.parametrize("record", ["stale", "invalid"])
def test_changed_spec_epic_is_step_2(record):
    assert chosen(decide([epic(record=record)], [])) == ("refine", 10, 2, "scope-change")


def test_current_epic_is_not_chosen():
    assert decide([epic()], []).action is None


@pytest.mark.parametrize("record", ["missing", "stale", "invalid", "unreadable"])
def test_features_and_stories_wait_for_the_epic_record(record):
    e = epic(record=record, blocker=OPEN)  # the Epic itself cannot run either
    if record == "unreadable":
        e["record"]["reason"] = "unreadable: compare a with b"
    d = decide([e], [feature(20, refined=False), feature(21), issue(30, feature=21, refined=False)])
    assert d.action is None
    assert skips(d)[20] == skips(d)[30] == "epic-not-refined"
    assert skips(d)[10] == ("unreadable: compare a with b" if record == "unreadable" else "open-decision-blocker")


# ── AC 5: no refinement without a merged spec ─────────────────────────────────


@pytest.mark.parametrize("state", ["missing", "ambiguous"])
def test_no_merged_spec_refines_nothing_but_implements(state):
    e = epic(spec=state, record="unchecked")
    items = [feature(20, refined=False), issue(30, feature=20, refined=False), issue(31, feature=20)]
    d = decide([e], items)
    assert chosen(d) == ("implement", 31, 5, "ready")
    assert d.skipped == [{"issue": 10, "reason": "no-merged-spec: no specs/10-*/spec.md on main"}]
    d = decide([e], items[:2])
    assert d.action is None and [s["issue"] for s in d.skipped] == [10]
    assert "specs/10-*/spec.md" in d.skipped[0]["reason"]


# ── AC 6: Feature before story ────────────────────────────────────────────────


def test_story_waits_for_its_feature():
    d = decide([epic()], [feature(20, refined=False, blocker=OPEN), issue(30, refined=False)])
    assert d.action is None and skips(d) == {20: "open-decision-blocker", 30: "feature-not-refined #20"}


def test_story_waits_for_a_stale_feature_and_for_a_missing_feature():
    d = decide([epic()], [feature(20, stale=True, refined=False, refinement=failed()), issue(30, refined=False),
                          issue(31, feature=99, refined=False)])  # fmt: skip
    assert skips(d) == {20: "last-refinement-failed", 30: "feature-not-refined #20", 31: "feature-not-refined #99"}


def moved(number=30, feature=21):
    """A story that a sort moved after its passing refinement (#1023)."""
    return issue(number, feature=feature, refined=False, ready=False, refinement=passed(),
                 reasons=["sorted-after-refinement"])  # fmt: skip


def test_a_moved_story_waits_under_its_unrefined_feature():
    d = decide([epic()], [feature(20), feature(21, refined=False, blocker=OPEN), moved()])
    assert d.action is None and skips(d) == {21: "open-decision-blocker", 30: "feature-not-refined #21"}
    d = decide([epic()], [feature(20), feature(21, refined=False), moved()])
    assert chosen(d) == ("refine", 21, 4, "not-refined") and skips(d)[30] == "feature-not-refined #21"


def test_a_moved_story_is_refined_once_its_feature_is_refined():
    d = decide([epic()], [feature(20), feature(21), moved()])
    assert chosen(d) == ("refine", 30, 6, "not-refined")  # step 5 comes first, so the story is no start candidate


def test_story_without_feature_group():
    d = decide([epic()], [issue(30, feature=None, refined=False)])
    assert d.action is None and skips(d) == {30: "no-feature"}


# ── AC 7: ready buffer ────────────────────────────────────────────────────────


def buffer_items(ready, waiting, parents=(10,)):
    items, n = [feature(20, parent=parents[0])], 100
    for i in range(ready):
        items.append(issue(n, parent=parents[i % len(parents)]))
        n += 1
    for i in range(waiting):
        items.append(issue(n, parent=parents[i % len(parents)], ready=False))
        n += 1
    items.append(issue(30, refined=False))
    return items


def test_buffer_counts_skip_implementation_and_stories_in_implementation():
    items = buffer_items(1, 1) + [issue(40), issue(41, ready=False), feature(21)]
    d = decide([epic()], items, active=[40, 41], limits=Limits(2, 3, 9))
    assert d.counts == {"ready": 1, "waiting": 1, "in_implementation": 2}
    assert skips(d)[100] == "wip-limit" and chosen(d) == ("refine", 30, 6, "not-refined")


def test_buffer_ready_equal_to_min_refines_nothing():
    d = decide([epic()], buffer_items(2, 0), active=[1, 2], limits=Limits(2, 2, 9))
    assert d.action is None and skips(d)[30] == "buffer-full"


def test_buffer_one_below_min_and_one_below_max_refines_one():
    d = decide([epic()], buffer_items(1, 2), active=[1, 2], limits=Limits(2, 2, 4))
    assert chosen(d) == ("refine", 30, 6, "not-refined")


def test_buffer_ready_plus_waiting_equal_to_max_refines_nothing():
    d = decide([epic()], buffer_items(1, 3), active=[1, 2], limits=Limits(2, 2, 4))
    assert d.action is None and skips(d)[30] == "buffer-full"


def test_buffer_counts_stories_of_two_epics_together():
    items = buffer_items(2, 0, parents=(10, 11)) + [feature(21, parent=11)]
    d = decide([epic(10), epic(11)], items, active=[1, 2], limits=Limits(2, 2, 9))
    assert d.counts["ready"] == 2 and d.action is None and skips(d)[30] == "buffer-full"


# ── #489: just-in-time Feature breakdown ──────────────────────────────────────


def test_feature_is_broken_down_with_open_buffer_and_no_story_left():
    d = decide([epic()], [feature(20), feature(21, refined=False), issue(30, refined=False, feature=99)])
    assert chosen(d) == ("refine", 21, 4, "not-refined")


@pytest.mark.parametrize("limits", [Limits(2, 0, 9)])
def test_feature_is_held_back_when_the_buffer_is_full(limits):
    d = decide([epic()], [feature(20), feature(21, refined=False)], limits=limits)
    assert d.action is None and skips(d)[21] == "buffer-full"


def test_feature_buffer_boundaries():
    lim = Limits(2, 2, 9)
    d = decide([epic()], [feature(21, refined=False), issue(100)], limits=lim)
    assert chosen(d) == ("refine", 21, 4, "not-refined")  # ready 1 < min 2
    d = decide([epic()], [feature(21, refined=False), issue(100), issue(101)], limits=lim)
    assert chosen(d) == ("implement", 100, 5, "ready") and skips(d)[21] == "buffer-full"  # ready == min
    lim = Limits(2, 2, 4)
    d = decide([epic()], [feature(21, refined=False), issue(100), issue(101, ready=False), issue(102, ready=False)], limits=lim)
    assert chosen(d) == ("refine", 21, 4, "not-refined")  # ready + waiting 3 < max 4
    d = decide([epic()], [feature(21, refined=False), issue(100), *[issue(n, ready=False) for n in (101, 102, 103)]], limits=lim)
    assert skips(d)[21] == "buffer-full"  # ready + waiting == max


def test_feature_is_held_back_by_the_lowest_story_left_to_refine():
    items = [feature(20), feature(21, refined=False), issue(32, refined=False), issue(31, refined=False)]
    d = decide([epic()], items)
    assert skips(d)[21] == "stories-left-to-refine #31" and chosen(d) == ("refine", 31, 6, "not-refined")


def test_stale_story_and_unblocked_story_are_left_to_refine():
    for story in (issue(31, stale=True, refined=False), issue(31, refined=False, blocker=UNBLOCKED, refinement=passed(AFTER))):
        d = decide([epic()], [feature(20), feature(21, refined=False), story])
        assert skips(d)[21] == "stories-left-to-refine #31"


@pytest.mark.parametrize("story", [
    issue(31, refined=False, blocker=OPEN),
    issue(31, refined=False, refinement=failed()),
])
def test_blocked_or_failed_story_does_not_hold_the_feature_back(story):
    d = decide([epic()], [feature(20), feature(21, refined=False), story])
    assert chosen(d) == ("refine", 21, 4, "not-refined")


@pytest.mark.parametrize("reason", ["dependency-without-issue", "open-dependency-blocker"])
def test_refined_story_with_a_dependency_reason_is_not_started_and_counts_as_waiting(reason):
    d = decide([epic()], [feature(20), issue(30, ready=False, reasons=[reason])])
    assert chosen(d) is None or chosen(d)[:2] != ("implement", 30)
    assert d.counts["ready"] == 0 and d.counts["waiting"] == 1


def test_other_stories_do_not_hold_the_feature_back():
    items = [feature(20), feature(21, refined=False), feature(22, refined=False, stale=False),
             issue(31, refined=False), issue(32, refined=False, feature=22), issue(33, refined=False, parent=11, feature=24),
             issue(34, refined=False, parent=12, feature=25)]  # fmt: skip
    epics = [epic(10), epic(11, record="unreadable"), epic(12, spec="missing")]
    items += [feature(24, parent=11), feature(25, parent=12)]
    d = decide(epics, [i for i in items if i["number"] != 31], active=[])
    assert chosen(d) == ("refine", 21, 4, "not-refined")
    d = decide([epic()], [feature(20), feature(21, refined=False), issue(31, refined=False)], active=[31])
    assert chosen(d) == ("refine", 21, 4, "not-refined")


def test_unreadable_story_holds_the_feature_back_unless_its_epic_is_excluded():
    bad = issue(31, refined=False, reasons=["unreadable: comments"])
    d = decide([epic()], [feature(20), feature(21, refined=False), bad])
    assert skips(d)[21] == "stories-left-to-refine #31" and skips(d)[31] == "unreadable: comments"
    d = decide([epic(10), epic(11, record="unreadable")], [feature(20), feature(21, refined=False), issue(31, parent=11, refined=False, reasons=["unreadable: comments"])])
    assert chosen(d) == ("refine", 21, 4, "not-refined")


def test_stories_of_every_epic_count():
    items = [feature(20), feature(21, refined=False), feature(24, parent=11), issue(31, parent=11, feature=24, refined=False)]
    d = decide([epic(10), epic(11)], items)
    assert skips(d)[21] == "stories-left-to-refine #31"


def test_step_2_and_3_are_not_held_back_by_the_breakdown_rule():
    held = [issue(31, refined=False)]
    d = decide([epic()], [feature(20, stale=True, refined=False), *held], limits=Limits(2, 0, 0))
    assert chosen(d) == ("refine", 20, 2, "stale-record")
    d = decide([epic()], [feature(20, refined=False, blocker=UNBLOCKED, refinement=passed(AFTER)), *held], limits=Limits(2, 0, 0))
    assert chosen(d) == ("refine", 20, 2, "unblocked")
    d = decide([epic(record="missing")], held, limits=Limits(2, 0, 0))
    assert chosen(d) == ("refine", 10, 3, "new-spec")


# ── AC 8: re-refinement after a scope change ──────────────────────────────────


def test_stale_feature_is_step_2():
    assert chosen(decide([epic()], [feature(20, stale=True, refined=False)])) == ("refine", 20, 2, "stale-record")


def test_stale_story_in_implementation_is_step_2_even_with_a_full_buffer():
    d = decide([epic()], [feature(20), issue(30, stale=True, refined=False)], active=[30], limits=Limits(2, 0, 0))
    assert chosen(d) == ("refine", 30, 2, "stale-record")


def test_other_stale_story_is_step_6_before_never_refined_and_within_the_buffer():
    items = [feature(20), issue(31, refined=False), issue(32, stale=True, refined=False)]
    assert chosen(decide([epic()], items, active=[1, 2])) == ("refine", 32, 6, "stale-record")
    d = decide([epic()], items, active=[1, 2], limits=Limits(2, 0, 0))
    assert d.action is None and skips(d) == {31: "buffer-full", 32: "buffer-full"}


def test_stale_story_is_never_implemented():
    d = decide([epic()], [feature(20), issue(30, stale=True, refined=False, ready=True)], limits=Limits(2, 0, 0))
    assert d.action is None


def test_story_in_implementation_that_is_not_stale_is_left_to_step_1():
    d = decide([epic()], [feature(20), issue(30, refined=False, blocker=UNBLOCKED)], active=[30])
    assert d.action is None and d.skipped == []


# ── AC 9: resume after /unblock ───────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["epic", "feature", "story"])
def test_unblocked_is_step_2_also_with_a_full_buffer(kind):
    e = epic(blocker=UNBLOCKED, refinement=failed()) if kind == "epic" else epic()
    items = [feature(20, refined=kind != "feature", blocker=UNBLOCKED if kind == "feature" else None)]
    if kind == "story":
        items.append(issue(30, refined=False, refinement=passed(AFTER), blocker=UNBLOCKED))
    d = decide([e], items, limits=Limits(2, 0, 0))
    assert chosen(d) == ("refine", {"epic": 10, "feature": 20, "story": 30}[kind], 2, "unblocked")


def test_refinement_after_unblock_is_not_restarted():
    d = decide([epic()], [feature(20, refined=False, refinement=failed("2026-11-04T00:00:00Z"), blocker=UNBLOCKED)])
    assert d.action is None and skips(d) == {20: "last-refinement-failed"}


def test_open_decision_blocker_is_not_chosen():
    d = decide([epic(record="missing", blocker=OPEN)], [])
    assert d.action is None and skips(d) == {10: "open-decision-blocker"}


# ── AC 10: each refinement is started once ────────────────────────────────────


@pytest.mark.parametrize("make", [
    lambda r: ([epic(record="missing", refinement=r)], []),
    lambda r: ([epic()], [feature(20, refined=False, refinement=r)]),
    lambda r: ([epic()], [feature(21), issue(30, feature=21, refined=False, refinement=r)]),
])  # fmt: skip
def test_failed_refinement_after_the_spec_commit_is_not_restarted(make):
    for check in ("fail", "unreadable"):
        d = decide(*make({"created_at": AFTER, "refine_check": check, "url": None}), active=[1, 2])
        assert d.action is None and "last-refinement-failed" in skips(d).values()
    d = decide(*make(failed(BEFORE)), active=[1, 2])  # a newer spec commit: refine again
    assert d.action is not None and d.action["kind"] == "refine"


def waits_for(at=AFTER, *, epic=504, pr=None, state="merged", merged_at=LATER, check="fail", spec_epic=None):
    """A failed refine summary whose ``Next action:`` waits for another Epic's spec or a spec PR (issue #872)."""

    waits = {"epic": None if pr else epic, "pr": pr, "state": state, "merged_at": merged_at if state == "merged" else None,
             "spec_epic": spec_epic}  # fmt: skip
    return {"created_at": at, "refine_check": check, "url": None, "waits_for_spec": waits}


def catch_all_story(refinement):
    """A catch-all story (parent Epic #530) whose own Epic spec does not change."""

    return [epic(530, committed=BEFORE)], [feature(538, parent=530), issue(627, parent=530, feature=538, refined=False,
                                                                               refinement=refinement)]  # fmt: skip


def test_catch_all_story_is_refined_again_after_another_epics_spec_merges():
    # Regression (#872): on main at 172dc5b the merge of Epic 504's spec did not lift the gate.
    d = decide(*catch_all_story(waits_for(AFTER, epic=504, merged_at=LATER)), active=[1, 2])
    assert chosen(d) == ("refine", 627, 6, "not-refined") and 627 not in skips(d)


def test_merged_spec_pr_lifts_the_gate():
    d = decide(*catch_all_story(waits_for(AFTER, pr=843, merged_at=LATER)), active=[1, 2])
    assert chosen(d) == ("refine", 627, 6, "not-refined")


@pytest.mark.parametrize("refinement", [
    waits_for(AFTER, merged_at=BEFORE),  # the spec merged before the summary
    waits_for(AFTER, pr=843, merged_at=BEFORE),
    waits_for(AFTER, state="not-merged"),
    waits_for(AFTER, pr=843, state="not-merged"),
    waits_for(AFTER, state="unreadable"),
    waits_for(AFTER, pr=843, state="unreadable"),
    failed(AFTER),  # names no spec
    {**failed(AFTER), "waits_for_spec": None},
    waits_for("2026-11-04T00:00:00Z", merged_at=LATER),  # a second failed run after the merge holds again
    waits_for("2026-11-04T00:00:00Z", pr=843, merged_at=LATER),
])  # fmt: skip
def test_the_gate_holds_until_the_waited_for_spec_merges_after_the_summary(refinement):
    d = decide(*catch_all_story(refinement), active=[1, 2])
    assert d.action is None and skips(d) == {627: "last-refinement-failed"}


def test_a_lifted_story_counts_as_left_to_refine_and_a_held_one_does_not():
    def run(refinement):
        epics, items = catch_all_story(refinement)
        items.append(feature(539, parent=530, refined=False))
        return decide(epics, items)

    lifted, held = run(waits_for(AFTER, merged_at=LATER)), run(waits_for("2026-11-04T00:00:00Z", merged_at=LATER))
    assert chosen(lifted) == ("refine", 627, 6, "not-refined") and skips(lifted)[539] == "stories-left-to-refine #627"
    assert chosen(held) == ("refine", 539, 4, "not-refined") and skips(held)[627] == "last-refinement-failed"


# ── Issue #1010: the hold until the home Epic is refined ─────────────────────


@pytest.mark.parametrize("pr", [None, 843])
def test_catch_all_issue_waits_for_its_home_epics_record_to_be_current(pr):
    def run(home=None, *, refinement=None, parent=530, feature_number=538, active=(1, 2), **extra):
        epics, items = catch_all_story(refinement or waits_for(AFTER, pr=pr, merged_at=LATER, spec_epic=504))
        items[-1].update(epic=parent, feature=feature_number, **({"decision_blocker": extra["blocker"],
                         "reasons": extra["reasons"]} if extra else {}))  # fmt: skip
        if feature_number != 538:
            epics.append(epic(parent))
            items.append(feature(feature_number, parent=parent))
        return decide(epics + ([home] if home else []), items, active=active)

    absent, stale = run(), run(epic(504, record="stale"))
    assert absent.action is None and skips(absent) == {627: "home-epic-not-refined #504"}
    assert skips(stale)[627] == "home-epic-not-refined #504" and chosen(stale) == ("refine", 504, 2, "scope-change")
    assert chosen(run(epic(504))) == ("refine", 627, 6, "not-refined")
    in_flight = run(refinement=waits_for("2026-11-04T00:00:00Z", pr=pr, merged_at="2026-11-05T00:00:00Z", spec_epic=504),
                    active=(627,), blocker=UNBLOCKED, reasons=["no-passing-summary"])  # answered, in flight (#824)
    assert in_flight.action is None and skips(in_flight)[627] == "home-epic-not-refined #504"
    # Outside the catch-all Feature the hold does not apply; a spec that has not merged stays last-refinement-failed.
    assert chosen(run(parent=10, feature_number=20)) == ("refine", 627, 6, "not-refined")
    not_merged = run(refinement=waits_for(AFTER, pr=pr, state="not-merged", spec_epic=504))
    assert skips(not_merged) == {627: "last-refinement-failed"}


def test_a_held_issue_does_not_count_as_left_to_refine_and_the_catch_all_epic_is_no_home():
    epics, items = catch_all_story(waits_for(AFTER, merged_at=LATER, spec_epic=504))
    items.append(feature(539, parent=530, refined=False))
    d = decide(epics, items)
    assert chosen(d) == ("refine", 539, 4, "not-refined") and skips(d)[627] == "home-epic-not-refined #504"
    d = decide(*catch_all_story(waits_for(AFTER, epic=530, merged_at=LATER, spec_epic=530)), active=[1, 2])
    assert chosen(d) == ("refine", 627, 6, "not-refined")


# ── AC 11: implementation start ───────────────────────────────────────────────


def test_wip_limit():
    d = decide([epic()], [feature(20), issue(30), issue(40), issue(41)], active=[40, 41])
    assert d.action is None and skips(d) == {30: "wip-limit"}


def test_file_overlap_tries_the_next_candidate():
    items = [feature(20), issue(30, files=["a.py", "b.py"]), issue(31, files=["c.py"]),
             issue(40, ready=False, files=["x.py", "b.py"])]  # fmt: skip
    d = decide([epic()], items, active=[40])
    assert chosen(d) == ("implement", 31, 5, "ready") and skips(d) == {30: "file-overlap #40 b.py"}
    assert d.notes == []


@pytest.mark.parametrize("mine, theirs, missing", [(None, ["a.py"], 30), (["a.py"], None, 40)])
def test_missing_files_section_means_no_overlap_check_with_a_note(mine, theirs, missing):
    d = decide([epic()], [feature(20), issue(30, files=mine), issue(40, ready=False, files=theirs)], active=[40])
    assert chosen(d) == ("implement", 30, 5, "ready") and d.notes == [f"files-affected-missing #{missing}"]


def test_ready_story_not_in_implementation_only():
    d = decide([epic()], [feature(20), issue(30)], active=[30])
    assert d.action is None and d.counts == {"ready": 0, "waiting": 0, "in_implementation": 1}


# ── AC 12: order within a step ────────────────────────────────────────────────


def test_tie_break_epic_prio_label():
    d = decide([epic(10, prio="prio:P2", record="missing"), epic(11, prio=None, record="missing"),
                epic(12, prio="prio:P0", record="missing")], [])  # fmt: skip
    assert chosen(d) == ("refine", 12, 3, "new-spec")


def test_tie_break_earlier_spec_merge():
    d = decide([epic(10, record="missing", committed="2026-11-05T00:00:00Z"),
                epic(11, record="missing", committed="2026-11-04T00:00:00Z")], [])  # fmt: skip
    assert chosen(d) == ("refine", 11, 3, "new-spec")


def test_tie_break_epic_without_merged_spec_last():
    items = [issue(30, parent=10, feature=20), issue(31, parent=11, feature=21)]
    d = decide([epic(10, spec="missing", record="unchecked"), epic(11)], items)
    assert chosen(d) == ("implement", 31, 5, "ready")


def test_tie_break_issue_prio_label():
    items = [issue(30, prio=None), issue(31, prio="prio:P2"), issue(32, prio="prio:P1")]
    assert chosen(decide([epic()], [feature(20)] + items)) == ("implement", 32, 5, "ready")


def test_tie_break_feature_criterion_prefix():
    items = [feature(20, prefix="F10"), feature(21, prefix="F2"), feature(22, prefix=None),
             issue(30, feature=22), issue(31, feature=20), issue(32, feature=21)]  # fmt: skip
    assert chosen(decide([epic()], items)) == ("implement", 32, 5, "ready")
    features = [feature(23, prefix=None, refined=False), feature(24, prefix="F3", refined=False)]
    assert chosen(decide([epic()], features)) == ("refine", 24, 4, "not-refined")


def test_tie_break_lower_issue_number():
    assert chosen(decide([epic()], [feature(20), issue(32), issue(31)])) == ("implement", 31, 5, "ready")


def test_epic_prio_before_issue_prio():
    items = [feature(20, parent=10), feature(21, parent=11), issue(30, parent=10, prio="prio:P0"),
             issue(31, parent=11, feature=21, prio="prio:P2")]  # fmt: skip
    d = decide([epic(10, prio="prio:P2"), epic(11, prio="prio:P0")], items)
    assert chosen(d) == ("implement", 31, 5, "ready")


# ── unreadable issues ─────────────────────────────────────────────────────────


def test_unreadable_issue_and_epic_comments_are_skipped():
    e = epic(record="missing")
    e["refinement"] = None
    d = decide([e, epic(11)], [feature(21, parent=11, refined=False, reasons=["unreadable: read comments on #21"])])
    assert d.action is None
    assert skips(d) == {10: "unreadable: comments", 21: "unreadable: read comments on #21"}


# ── AC 1: the command ─────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setenv("DECISION_BLOCKER_PO_LOGIN", PO)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    for name, value in ENV.items():
        monkeypatch.setenv(name, value)


@pytest.fixture
def gw():
    g = FakeGateway()
    g.add_issue(10, ["type:epic", "prio:P1"], spec_line())
    g.comment(10, summary())
    g.add_issue(20, ["type:feature"], story_body().replace("Feature group:", "X:") + "\nCriterion prefix: F1\n")
    g.comment(20, summary())
    return g


def run(capsys, gateway, *argv):
    rc = cli.main(["scheduler", "next", "--repo", "o/r", *argv], gateway_factory=lambda repo: gateway)
    out, err = capsys.readouterr()
    lines = out.splitlines()
    assert len(lines) == 1, out
    assert not any(c.startswith("WRITE") for c in gateway.calls)
    return rc, json.loads(lines[0]), err


KEYS = ["ok", "block", "operation", "result", "action", "skipped", "notes", "counts", "limits", "error"]


def test_command_implement_exit_0(gw, capsys):
    gw.add_issue(30, ["type:story"], story_body() + "\n## Files affected\n\n- `a.py`\n")
    gw.comment(30, summary())
    rc, out, err = run(capsys, gw)
    assert rc == 0 and list(out) == KEYS and out["ok"] is True
    assert (out["block"], out["operation"], out["result"]) == ("scheduler", "next", "implement")
    assert out["action"] == {"kind": "implement", "issue": 30, "type": "story", "epic": 10, "step": 5, "reason": "ready"}
    assert out["limits"] == {"WIP_LIMIT_IMPLEMENTATION": 2, "READY_BUFFER_MIN": 2, "READY_BUFFER_MAX": 4}
    assert out["counts"] == {"ready": 1, "waiting": 0, "in_implementation": 0} and out["error"] is None
    assert "[SCHEDULER] implement #30 step=5 reason=ready" in err
    assert "list_open_issues" in gw.calls


def test_command_refine_exit_0_with_skips_on_stderr(gw, capsys):
    gw.add_issue(30, ["type:story"], story_body())
    gw.add_issue(31, ["type:story"], story_body(feature=99))
    rc, out, err = run(capsys, gw)
    assert rc == 0 and out["result"] == "refine" and out["action"]["issue"] == 30
    assert out["skipped"] == [{"issue": 31, "reason": "feature-not-refined #99"}]
    assert "[SCHEDULER] refine #30 step=6 reason=not-refined" in err and "[SCHEDULER] skip #31 feature-not-refined #99" in err


def test_command_idle_exit_1(gw, capsys):
    rc, out, err = run(capsys, gw)
    assert rc == 1 and out["ok"] is False and out["result"] == "idle" and out["action"] is None
    assert "[SCHEDULER] idle" in err


def test_command_in_implementation_and_dry_run(gw, capsys):
    gw.add_issue(30, ["type:story"], story_body())
    gw.comment(30, summary())
    rc, out, _ = run(capsys, gw, "--in-implementation", "30,31", "--dry-run")
    assert rc == 1 and out["counts"]["in_implementation"] == 2
    rc2, out2, _ = run(capsys, gw, "--in-implementation", "30,31")
    assert (rc, out) == (rc2, out2)
    rc3, out3, _ = run(capsys, gw, "--in-implementation", "")
    assert rc3 == 0 and out3["counts"]["in_implementation"] == 0


@pytest.mark.parametrize("argv", [[], ["--repo", "bad"], ["--repo", "o/r", "--in-implementation", "x"],
                                  ["--repo", "o/r", "--in-implementation", "0"],
                                  ["--repo", "o/r", "--in-implementation", "3,,4"], ["--repo", "o/r", "--bogus"]])
def test_invalid_arguments_exit_2(capsys, argv):
    gw = FakeGateway()
    rc = cli.main(["scheduler", "next", *argv], gateway_factory=lambda repo: gw)
    out = json.loads(capsys.readouterr().out)
    assert rc == 2 and out["result"] == "invalid" and out["block"] == "scheduler" and out["operation"] == "next"
    assert gw.calls == []


def test_missing_operation_is_invalid(capsys):
    assert cli.main(["scheduler"], gateway_factory=lambda repo: FakeGateway()) == 2


@pytest.mark.parametrize("name, value", [("WIP_LIMIT_IMPLEMENTATION", ""), ("READY_BUFFER_MAX", "many")])
def test_command_invalid_limits_exit_3_without_reading(gw, capsys, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    rc, out, err = run(capsys, gw)
    assert rc == 3 and out["result"] == "unreadable" and out["action"] is None and out["limits"] is None
    assert name in out["error"] and (f'"{value}"' in out["error"]) and gw.calls == []
    assert "[SCHEDULER] unreadable: limits:" in err


def test_command_unreadable_facts_exit_3(gw, capsys):
    gw.fail.add("issues")
    rc, out, _ = run(capsys, gw)
    assert rc == 3 and out["result"] == "unreadable" and out["action"] is None and "read open issues" in out["error"]
    assert out["limits"]["WIP_LIMIT_IMPLEMENTATION"] == 2


def test_facts_file_read(gw, capsys, tmp_path):
    gw.add_issue(30, ["type:story"], story_body())
    gw.comment(30, summary())
    cli.main(["facts", "read", "--repo", "o/r"], gateway_factory=lambda repo: gw)
    path = tmp_path / "facts.json"
    path.write_text(capsys.readouterr().out, encoding="utf-8")
    unused = FakeGateway()
    rc, out, _ = run(capsys, unused, "--facts-file", str(path))
    assert rc == 0 and out["action"]["issue"] == 30 and unused.calls == []


@pytest.mark.parametrize("text", [
    json.dumps({"ok": False, "block": "facts", "operation": "read", "result": "unreadable", "epics": [], "issues": [],
                "error": "read open issues: HTTP 500"}),
    "not json", "[]", json.dumps({"result": "read", "epics": [], "issues": [{"title": "no number"}]}),
])  # fmt: skip
def test_facts_file_not_read_exit_3(capsys, tmp_path, text):
    path = tmp_path / "facts.json"
    path.write_text(text, encoding="utf-8")
    gw = FakeGateway()
    rc, out, _ = run(capsys, gw, "--facts-file", str(path))
    assert rc == 3 and out["result"] == "unreadable" and out["error"].startswith("facts:") and gw.calls == []


def test_facts_file_missing_exit_3(capsys, tmp_path):
    rc, out, _ = run(capsys, FakeGateway(), "--facts-file", str(tmp_path / "nope.json"))
    assert rc == 3 and "read facts file" in out["error"]


def test_next_action_in_process_matches_the_command(gw, capsys):
    rc, out, _ = run(capsys, gw)
    assert next_action(gw, "o/r", in_implementation=[]).to_dict() == out


def test_choose_next_takes_no_gateway():
    assert list(inspect.signature(choose_next).parameters) == ["facts", "in_implementation", "limits", "exclude", "in_flight", "executor"]


def test_no_token_in_output(gw, capsys, monkeypatch):
    monkeypatch.setenv("GH_TOKEN", TOKEN)
    gw.fail.add("issues")
    gw.list_open_issues = lambda: (_ for _ in ()).throw(GatewayError("read open issues", f"token {TOKEN}"))
    rc = cli.main(["scheduler", "next", "--repo", "o/r"], gateway_factory=lambda repo: gw)
    out, err = capsys.readouterr()
    assert rc == 3 and TOKEN not in out + err


# ── #475: --in-flight ─────────────────────────────────────────────────────────


def test_in_flight_story_is_never_an_implementation_candidate():
    d = decide([epic()], [feature(20), issue(30)], flight=[30])
    assert d.action is None and d.counts["ready"] == 0


def test_in_flight_story_is_not_counted_for_the_wip_limit_or_file_overlap():
    items = [feature(20), issue(30, files=["a.py"]), issue(31, files=["a.py"]), issue(32, files=["b.py"])]
    d = decide([epic()], items, flight=[31, 32], limits=Limits(1, 0, 9))
    assert chosen(d) == ("implement", 30, 5, "ready")  # no wip-limit, no file-overlap with #31
    d = decide([epic()], items, active=[32], flight=[31], limits=Limits(1, 0, 9))
    assert skips(d)[30] == "wip-limit"  # --in-implementation counts as before


def test_in_flight_story_is_refined_only_when_stale():
    d = decide([epic()], [feature(20), issue(30, refined=False)], flight=[30])
    assert d.action is None
    d = decide([epic()], [feature(20), issue(30, stale=True, refined=False)], flight=[30])
    assert chosen(d) == ("refine", 30, 2, "stale-record")


def test_in_flight_story_is_not_left_to_refine():
    items = [feature(20), feature(21, refined=False), issue(31, refined=False)]
    assert skips(decide([epic()], items))[21] == "stories-left-to-refine #31"
    assert chosen(decide([epic()], items, flight=[31])) == ("refine", 21, 4, "not-refined")


def test_story_in_both_lists_counts_as_in_implementation():
    d = decide([epic()], [feature(20), issue(30), issue(31)], active=[30], flight=[30], limits=Limits(1, 0, 9))
    assert d.counts["in_implementation"] == 1 and skips(d)[31] == "wip-limit"


def test_command_in_flight(gw, capsys):
    gw.add_issue(30, ["type:story"], story_body() + "\n## Files affected\n\n- `a.py`\n")
    gw.comment(30, summary())
    rc, out, _ = run(capsys, gw, "--in-flight", "30")
    assert rc == 1 and out["action"] is None and out["counts"]["in_implementation"] == 0
    rc, out, _ = run(capsys, gw, "--in-flight", "")
    assert rc == 0 and out["action"]["issue"] == 30


# ── catch-all issues are ordinary step-6 refinement candidates (#551) ─────────


def catch_all_facts(*, blocker=None):
    from headless_pr_workflow.catch_all import CATCH_ALL_EPIC, CATCH_ALL_FEATURE

    items = [
        feature(CATCH_ALL_FEATURE, parent=CATCH_ALL_EPIC),
        feature(21, parent=CATCH_ALL_EPIC, refined=False),
        issue(60, parent=CATCH_ALL_EPIC, feature=CATCH_ALL_FEATURE, refined=False, blocker=blocker),
    ]
    return [epic(CATCH_ALL_EPIC)], items


def test_catch_all_issue_is_a_step_6_refine_candidate_with_no_skip():
    epics, items = catch_all_facts()
    d = decide(epics, items)
    assert chosen(d) == ("refine", 60, 6, "not-refined")
    assert not any(r in ("no-feature", "no-parent", "feature-not-refined") or r.startswith("feature-not-refined")
                   for n, r in skips(d).items() if n == 60)


def test_catch_all_issue_holds_a_feature_breakdown_back_until_sorted():
    epics, items = catch_all_facts()
    assert skips(decide(epics, items))[21] == "stories-left-to-refine #60"


def test_catch_all_issue_with_an_open_decision_blocker_releases_the_breakdown():
    epics, items = catch_all_facts(blocker=OPEN)
    d = decide(epics, items)
    assert skips(d)[60] == "open-decision-blocker"
    assert chosen(d) == ("refine", 21, 4, "not-refined")


# ── Issue #712: a story with more than one executor: label is picked by neither runner ──


@pytest.mark.parametrize("labels", ["executor:codex executor:claude-code-opus", "executor:claude-code-opus executor:codex"])
@pytest.mark.parametrize("refined", [True, False])
def test_712_two_executor_labels_are_skipped_by_both_runners_and_reported(labels, refined):
    story = {**issue(30, refined=refined, prio="prio:P0"), "executor": labels}
    other = issue(31, prio="prio:P2")
    f = facts([epic()], [feature(), story, other])
    for executor in ("claude", "codex"):
        d = choose_next(f, in_implementation=[], limits=LIMITS, executor=executor)
        assert skips(d)[30] == f"conflicting-executor-labels {labels}"
        assert (d.action or {}).get("issue") != 30
    assert chosen(choose_next(f, in_implementation=[], limits=LIMITS))[1] == 31


# ── Issue #703: a waiting story's unrefined dependency is refined even when the buffer is full ──

FULL = Limits(wip=2, buffer_min=3, buffer_max=5)  # the repository values of 2026-11-30


def deps(*numbers, state="open"):
    return {"state": "read", "items": [{"number": n, "state": state} for n in numbers]}


def waiting(number, *on, **kw):
    """A refined story that is not ready because it waits for the open hard dependencies ``on``."""

    return {**issue(number, ready=False, reasons=[f"blocked-by #{n}" for n in on], **kw), "dependencies": deps(*on)}


def deadlock(x=None, *, first=100):
    """The 2026-11-30 case: ready 0, five waiting stories (at READY_BUFFER_MAX), story W #100 waits for the
    unrefined story X #30 under the refined Feature #20; the other four wait for W. #31 is named by nobody."""

    x = issue(30, refined=False) if x is None else x
    return [feature(20), waiting(first, 30), *[waiting(n, first) for n in range(first + 1, first + 5)], x,
            issue(31, refined=False)]  # fmt: skip


def test_703_regression_waiting_story_dependency_is_refined_with_a_full_buffer():
    # AC 1, AC 2: on main at 7de67e0 #30 was skipped with buffer-full and the scheduler stayed idle.
    d = decide([epic()], deadlock(), limits=FULL)
    assert chosen(d) == ("refine", 30, 6, "dependency-of-waiting #100")
    assert d.counts == {"ready": 0, "waiting": 5, "in_implementation": 0}
    assert skips(d)[31] == "buffer-full"  # AC 3: an unrefined story that no waiting story names


def test_703_lowest_waiting_story_names_the_dependency_and_stale_keeps_its_group():
    items = deadlock() + [waiting(99, 30)]
    d = decide([epic()], items, limits=FULL)
    assert chosen(d) == ("refine", 30, 6, "dependency-of-waiting #99")
    d = decide([epic()], deadlock(issue(30, refined=False, stale=True)), limits=FULL)
    assert chosen(d) == ("refine", 30, 6, "dependency-of-waiting #100")


def test_703_open_buffer_keeps_the_usual_reason():
    d = decide([epic()], [feature(20), waiting(100, 30), issue(30, refined=False)], limits=FULL)
    assert d.counts["waiting"] == 1 and chosen(d) == ("refine", 30, 6, "not-refined")


def test_703_feature_without_such_a_dependency_and_feature_dependency_stay_held_back():
    # AC 3: an unrefined Feature that holds no dependency of a waiting story is still buffer-full; a waiting
    # story's hard dependency on a Feature is not refined by the exception.
    items = deadlock() + [feature(21, refined=False), waiting(105, 21)]
    d = decide([epic()], items, limits=FULL)
    assert skips(d)[21] == "buffer-full" and chosen(d) == ("refine", 30, 6, "dependency-of-waiting #100")


def test_703_closed_dependency_is_not_an_exception():
    items = [feature(20), *[waiting(n, 99) for n in range(100, 105)], issue(30, refined=False)]
    items[1] = {**items[1], "dependencies": {"state": "read", "items": [{"number": 30, "state": "closed"}]}}
    d = decide([epic()], items, limits=FULL)
    assert d.action is None and skips(d)[30] == "buffer-full"


def test_703_unrefined_feature_of_the_dependency_is_refined_at_step_4():
    # AC 4: buffer full and story #31 left to refine under the refined Feature #20.
    items = deadlock(issue(30, refined=False, feature=22)) + [feature(22, refined=False)]
    d = decide([epic()], items, limits=FULL)
    assert chosen(d) == ("refine", 22, 4, "dependency-of-waiting #100")
    assert skips(d)[30] == "feature-not-refined #22" and skips(d)[31] == "buffer-full"
    # Open buffer but a story left to refine: the Feature is still not held back.
    d = decide([epic()], [feature(20), waiting(100, 30), issue(30, refined=False, feature=22),
                          feature(22, refined=False), issue(31, refined=False)], limits=FULL)  # fmt: skip
    assert chosen(d) == ("refine", 22, 4, "dependency-of-waiting #100")


def test_703_rule_repeats_through_a_refined_dependency_that_waits():
    # AC 5: #100 waits for the refined #101, which waits for the unrefined #30.
    items = [feature(20), waiting(100, 101), waiting(101, 30), *[waiting(n, 100) for n in (102, 103, 104)],
             issue(30, refined=False), issue(31, refined=False)]  # fmt: skip
    d = decide([epic()], items, limits=FULL)
    assert chosen(d) == ("refine", 30, 6, "dependency-of-waiting #101") and skips(d)[31] == "buffer-full"


def test_703_dependency_under_an_epic_with_no_merged_spec_is_not_refined():
    # AC 6
    items = deadlock(issue(30, refined=False, parent=11, feature=24)) + [feature(24, parent=11)]
    d = decide([epic(), epic(11, spec="missing")], items, limits=FULL)
    assert d.action is None and skips(d)[11].startswith("no-merged-spec: ") and 30 not in skips(d)


@pytest.mark.parametrize("x, reason", [
    (issue(30, refined=False, blocker=OPEN), "open-decision-blocker"),
    (issue(30, refined=False, refinement=failed()), "last-refinement-failed"),
])
def test_703_other_refine_gates_still_hold_the_dependency_back(x, reason):
    # AC 6
    d = decide([epic()], deadlock(x), limits=FULL)
    assert d.action is None and skips(d)[30] == reason


def test_703_codex_dependency_is_left_to_the_codex_worker():
    # AC 6
    from headless_pr_workflow.dispatcher.scheduler import codex_queue

    f = facts([epic()], deadlock({**issue(30, refined=False), "executor": "executor:codex"}))
    d = choose_next(f, in_implementation=[], limits=FULL)
    assert d.action is None and skips(d)[30] == "codex-assigned"
    queue = codex_queue(f, in_implementation=[], limits=FULL)
    assert [(a["kind"], a["issue"], a["step"], a["reason"]) for a in queue] == [
        ("refine", 30, 6, "dependency-of-waiting #100")]
