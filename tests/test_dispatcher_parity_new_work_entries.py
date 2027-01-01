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
from headless_pr_workflow.dispatcher.codex_worker_queue import in_flight_lists
from headless_pr_workflow.dispatcher.in_flight import plan_in_flight
from headless_pr_workflow.dispatcher.scheduler import choose_next, load_limits
from tests.dispatcher_fakes import needs_tools
from tests.test_dispatcher_parity_new_work import (BK, BOT, CODEX, OPUS, OTHER_EPIC, PO, REPO, RUNNING, STEP1, STEP1B,
                                                   STORY, TARGET, TYPES, WIP, World, bash, codex_claim, codex_story,
                                                   executable_issue_type_decisions, facts_of,
                                                   next_new_work_selection_decisions, overlap, plan_rows, pr, routed,
                                                   running, select, story, typed, unrefined, wip_limit_decisions,
                                                   world)  # fmt: skip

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
    "native-type-only": (typed(native="Bug"), "executable"),
    "story-and-feature-labels": (typed("type:story", "type:feature"), "not executable"),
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


# ── One issue-type decision in every entry point (issue #1086) ──────────────

_TYPE_1086 = {
    "native-type-only": (typed(native="Bug"), "executable"),
    "story-and-feature-labels": (typed("type:story", "type:feature"), "not executable"),
    "feature-and-story-labels": (typed("type:feature", "type:story"), "not executable"),
    "story-and-bug-labels": (typed("type:story", "type:bug", native="Story"), "not executable"),
}


@pytest.mark.parametrize("name", list(_TYPE_1086))
def test_1086_every_entry_point_decides_one_executable_type(name, tmp_path, monkeypatch):
    # AC 1, AC 3, AC 6: the facts, the board status, new work, resume, the in-flight list and the Codex worker.
    f, expected = _TYPE_1086[name]
    assert executable_issue_type_decisions(f, tmp_path, monkeypatch) == dict.fromkeys(TYPES, expected)
    assert executable_of(same_next(f)) == expected  # the scheduler and the Codex worker's claim


def test_1086_the_entry_check_fails_when_one_entry_decides_another_type(tmp_path, monkeypatch):
    f, _ = _TYPE_1086["native-type-only"]
    decisions = executable_issue_type_decisions(f, tmp_path, monkeypatch)
    with pytest.raises(AssertionError):
        assert {**decisions, TYPES[0]: "not executable"} == dict.fromkeys(TYPES, "executable")


@pytest.mark.parametrize(("native", "kind"), [("Story", "story"), ("Task", "task"), ("Bug", "bug"), ("bug", "bug")])
def test_1086_a_native_type_gives_the_lower_case_type_in_the_facts(native, kind):
    # AC 1: the rest of the code compares with story, task and bug.
    facts = facts_of(typed(native=native))
    assert next(i for i in facts["issues"] if i["number"] == STORY)["type"] == kind


@pytest.mark.parametrize("labels", [("type:story", "type:feature"), ("type:feature", "type:story"),
                                    ("type:spike", "type:bug")])  # fmt: skip
def test_1086_the_facts_name_each_open_issue_with_more_than_one_type_label(labels, capsys):
    # AC 4: an issue the rule leaves out does not disappear silently; one line per issue.
    facts_of(typed(*labels))
    lines = [line for line in capsys.readouterr().err.splitlines() if "more than one type: label" in line]
    assert lines == [f"[FACTS] #{STORY} has more than one type: label: {' '.join(labels)}"]


def test_1086_one_type_label_logs_no_line(capsys):
    facts_of(typed("type:story"))
    assert "more than one type: label" not in capsys.readouterr().err


# ── Comments that cannot be read hold a WIP place in every entry point (issue #1085) ──

_UNREAD_1085 = {
    # AC 1: WIP limit 1, a fix round due on #501's PR, its PR comments cannot be read.
    "pr-comments-unreadable": (running("1", fail=("comments 901",)), "no start"),
    # AC 2: the story's own comments, and a draft PR whose story comments the in-flight list needs.
    "story-comments-unreadable": (running("1", fail=(f"comments {RUNNING}",)), "no start"),
    "draft-story-comments-unreadable": (running("1", prs=[pr(901, RUNNING)], prc={}, fail=(f"comments {RUNNING}",)),
                                        "no start"),
    "draft-readable": (running("1", prs=[pr(901, RUNNING)], prc={}), "start"),
    # AC 2: WIP limit 2, the unread story takes one place; the file overlap decides.
    "wip-2-no-overlap": (overlap(("src/a.py",), ("src/b.py",), fail=(f"comments {RUNNING}",)), "start"),
    "wip-2-overlap": (overlap(("src/a.py",), ("src/a.py",), fail=(f"comments {RUNNING}",)), "no start"),
}  # fmt: skip


@pytest.mark.parametrize("name", list(_UNREAD_1085))
def test_1085_poll_new_work_and_the_codex_worker_give_one_wip_decision(name, tmp_path, monkeypatch):
    f, expected = _UNREAD_1085[name]
    assert wip_limit_decisions(f, tmp_path, monkeypatch) == dict.fromkeys(WIP, expected)


def _lists_both_ways(f: dict[str, Any], tmp_path) -> tuple[dict[str, list[int]], dict[str, list[int]]]:
    """The in-flight lists of ``inflight_compute`` (the poll's rows through the one rule) and of the Codex worker."""

    rows = plan_rows(tmp_path, f)
    assert rows is not None
    shell = plan_in_flight(list(rows.values()), dispatcher=BOT, bookkeeping=BK, po=PO)
    env = {**f["limits"], "DECISION_BLOCKER_PO_LOGIN": PO, "CODEX_BOOKKEEPING_LOGIN": BK}
    worker = in_flight_lists(World(f), facts_of(f), env)
    return ({k: shell[k] for k in ("in_implementation", "in_flight")}, worker)


@pytest.mark.parametrize("draft", [False, True], ids=["ready", "draft"])
def test_1085_the_worker_holds_the_place_only_while_the_read_fails_and_names_the_story_and_pr(draft, tmp_path, capsys):
    prs = [pr(901, RUNNING, draft=draft)]
    shell, worker = _lists_both_ways(running("1", prs=prs, prc={}, fail=(f"comments {RUNNING}",)), tmp_path / "a")
    assert worker == shell and worker["in_implementation"] == [RUNNING]
    assert f"#{RUNNING} or PR #901" in capsys.readouterr().err  # AC 5: the warning names the story and the PR
    shell, worker = _lists_both_ways(running("1", prs=prs, prc={}), tmp_path / "b")
    assert worker == shell and worker == {"in_implementation": [], "in_flight": [RUNNING]}


def test_1085_an_unneeded_failed_read_takes_no_place_for_the_worker(tmp_path, capsys):
    # AC 4: a non-draft PR of a story outside the review loop: no comment is needed, so no read fails.
    f = world(TARGET, story(RUNNING, "type:story", CODEX, files=("src/other.py",)), prs=[pr(901, RUNNING, draft=False)],
              fail=(f"comments {RUNNING}", "comments 901"), limits={"WIP_LIMIT_IMPLEMENTATION": "1"})  # fmt: skip
    shell, worker = _lists_both_ways(f, tmp_path)
    assert worker == shell and worker == {"in_implementation": [], "in_flight": [RUNNING]}
    assert "or PR #901" not in capsys.readouterr().err


def test_1085_the_entry_check_fails_when_one_entry_decides_another_wip_answer(tmp_path, monkeypatch):
    f, _ = _UNREAD_1085["pr-comments-unreadable"]
    decisions = wip_limit_decisions(f, tmp_path, monkeypatch)
    with pytest.raises(AssertionError):
        assert {**decisions, WIP[2]: "start"} == dict.fromkeys(WIP, "no start")
