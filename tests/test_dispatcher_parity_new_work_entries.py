"""Entry-equivalence tests of the new-work admission rules (issues #707 and #736, Epic #733 split).

The in-flight list, the new-work path, the Codex worker's ``claim`` and the scheduler's ``choose_next``
must decide one executable type, one executor, one refinement split and one next story. The cases and
the shell harness stay in ``tests/test_dispatcher_parity_new_work.py``, which these tests import.
"""

from __future__ import annotations

import json
import sys
from typing import Any

import pytest

from headless_pr_workflow.dispatcher.admission import classify_executable_type, executor_labels
from headless_pr_workflow.dispatcher.codex_worker import claim
from headless_pr_workflow.dispatcher.scheduler import choose_next, load_limits
from tests.dispatcher_fakes import needs_tools
from tests.test_dispatcher_parity_new_work import (BK, CODEX, OPUS, OTHER_EPIC, PO, REPO, RUNNING, STEP1, STEP1B,
                                                   STORY, World, bash, codex_claim, codex_story, facts_of,
                                                   next_new_work_selection_decisions, plan_rows, routed, select,
                                                   typed, unrefined)  # fmt: skip

pytestmark = [
    needs_tools,
    pytest.mark.skipif(sys.platform == "win32",
                       reason="the extracted pre-flight steps and the hpw wrapper run under bash with a gh function"),
]  # fmt: skip


# ── Entry equivalence of the rules of issue #707 ─────────────────────────────

_EQUIVALENCE_INPUTS = {
    "type-story": typed("type:story"),
    "type-epic": typed("type:epic"),
    "two-type-labels": typed("type:feature", "type:story"),
    "native-bug": typed(native="Bug"),
    "other-label-native-story": typed("type:spike", native="Story"),
    "claude-then-codex": routed(OPUS, CODEX),
    "no-executor-label": routed(),
}


@pytest.mark.parametrize("name", list(_EQUIVALENCE_INPUTS))
def test_707_in_flight_and_new_work_decide_the_executable_type_and_the_executor_alike(name, tmp_path):
    f = _EQUIVALENCE_INPUTS[name]
    issue = next(i for i in f["issues"] if i["number"] == STORY)
    labels = [label["name"] for label in issue["labels"]]
    native = (issue.get("type") or {}).get("name") or ""
    executable, _ = classify_executable_type(labels, native)

    rows = plan_rows(tmp_path / "in-flight", f)
    assert rows is not None
    assert (STORY in rows) == executable
    if executable:
        assert rows[STORY]["executors"] == executor_labels(labels)
    _, step, _ = bash(tmp_path / "step", f, "\n".join([STEP1, STEP1B, "echo EXECUTABLE"]))
    assert step.endswith("EXECUTABLE") == executable


def test_707_the_in_flight_list_the_new_work_path_and_the_scheduler_start_the_same_issue(tmp_path, monkeypatch):
    f = select(codex_story(STORY, "prio:P2"), codex_story(RUNNING, "prio:P1"))

    decisions = next_new_work_selection_decisions(f, tmp_path, monkeypatch)

    expected = f"implement #{RUNNING}"
    assert decisions["scheduler.sh:scheduler_next (dispatcher-poll.sh; scheduler.py:choose_next)"] == expected
    assert decisions["dispatcher-invoke.sh:next_new_work + ask_scheduler"] == expected
    in_flight = plan_rows(tmp_path / "rows", f)
    assert in_flight is not None and set(in_flight) == {STORY, RUNNING}


def test_707_the_open_issues_stay_unreadable_through_the_in_flight_list(tmp_path):
    assert plan_rows(tmp_path / "in-flight", routed(OPUS, fail=("issues",))) is None


# ── Entry equivalence of the Codex worker's queue and the scheduler (issue #736) ──


def scheduler_codex(f: dict[str, Any]) -> str:
    """``choose_next(executor="codex")`` on the facts the reader reads from the fixture: ``implement #<n>``,
    ``refine #<n>``, ``none`` or ``unreadable``."""

    facts = facts_of(f)
    if facts["result"] != "read":
        return "unreadable"
    action = choose_next(facts, in_implementation=[], limits=load_limits(f["limits"]), executor="codex").action
    return f"{action['kind']} #{action['issue']}" if action else "none"


def same_next(f: dict[str, Any], claimed=codex_claim, scheduled=scheduler_codex) -> str:
    """The next action both entries agree on; an AssertionError when they differ."""

    worker, scheduler = claimed(f), scheduled(f)
    assert worker == scheduler, f"claim says {worker!r}, choose_next says {scheduler!r}"
    return worker


def split_of(answer: str) -> str:
    return {f"refine #{STORY}": "codex", "unreadable": "unreadable"}.get(answer, "not codex")


def executable_of(answer: str) -> str:
    return "unreadable" if answer == "unreadable" else "executable" if answer == f"implement #{STORY}" else "not executable"


NEXT_736 = {
    "two-prio-stories": (select(codex_story(STORY, "prio:P2"), codex_story(RUNNING, "prio:P1")), f"implement #{RUNNING}"),
    "two-prio-labels": (select(codex_story(STORY, "prio:P3", "prio:P0"), codex_story(RUNNING, "prio:P1")),
                        f"implement #{RUNNING}"),
    "epic-prio-first": (select(codex_story(STORY, "prio:P2", parent=OTHER_EPIC), codex_story(RUNNING, "prio:P1")),
                        f"implement #{STORY}"),
    "due-for-refinement": (unrefined("type:story", CODEX), f"refine #{STORY}"),
    "no-due-work": (select(), "none"),
}  # fmt: skip

SPLIT_736 = {
    "codex-only": (unrefined("type:story", CODEX), "codex"),
    "codex-label-first-of-two": (unrefined("type:story", CODEX, OPUS), "not codex"),
    "claude-label-first-of-two": (unrefined("type:story", OPUS, CODEX), "not codex"),
    "claude-only": (unrefined("type:story", OPUS), "not codex"),
}

TYPE_736 = {
    "type-story": (typed("type:story"), "executable"),
    "type-task": (typed("type:task"), "executable"),
    "type-bug": (typed("type:bug"), "executable"),
    "type-epic": (typed("type:epic"), "not executable"),
    "two-type-labels": (typed("type:feature", "type:story"), "not executable"),
    "native-type-only": (typed(native="Bug"), "not executable"),
    "other-label-native-story": (typed("type:spike", native="Story"), "not executable"),
}


@pytest.mark.parametrize("name", list(NEXT_736))
def test_736_claim_and_choose_next_pick_the_same_next_action(name):
    f, expected = NEXT_736[name]
    assert same_next(f) == expected


@pytest.mark.parametrize("name", list(SPLIT_736))
def test_736_claim_and_choose_next_split_refinement_alike(name):
    f, expected = SPLIT_736[name]
    assert split_of(same_next(f)) == expected


@pytest.mark.parametrize("name", list(TYPE_736))
def test_736_claim_and_choose_next_decide_the_executable_type_alike(name):
    f, expected = TYPE_736[name]
    assert executable_of(same_next(f)) == expected


def test_736_the_equivalence_check_fails_when_one_entry_picks_another_story():
    f, _ = NEXT_736["two-prio-stories"]
    with pytest.raises(AssertionError):
        same_next(f, scheduled=lambda _f: f"implement #{STORY}")
    with pytest.raises(AssertionError):
        same_next(f, claimed=lambda _f: f"refine #{RUNNING}")


def test_736_the_equivalence_check_fails_when_one_entry_decides_another_executable_type():
    f, _ = TYPE_736["type-story"]
    with pytest.raises(AssertionError):
        same_next(f, scheduled=lambda _f: "none")
    f, _ = TYPE_736["type-epic"]
    with pytest.raises(AssertionError):
        same_next(f, claimed=lambda _f: f"implement #{STORY}")


def test_736_unreadable_open_issues_are_unreadable_for_both_entries_and_claim_writes_no_marker():
    f = select(codex_story(STORY), fail=("issues",))
    gateway, before = World(f), json.dumps(f["comments"], sort_keys=True)
    env = {**f["limits"], "DECISION_BLOCKER_PO_LOGIN": PO, "CODEX_BOOKKEEPING_LOGIN": BK}
    result = claim(gateway, REPO, owner="laptop", eligibility=lambda repo, number, command: (True, "eligible"),
                   env=env, dry_run=True)  # fmt: skip
    assert result.result == "unreadable"
    assert scheduler_codex(f) == "unreadable"
    assert same_next(f) == "unreadable"
    assert json.dumps(gateway.comments, sort_keys=True) == before  # no marker comment written
