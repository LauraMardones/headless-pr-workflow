"""The catch-all sort step (issue #999, Feature #909 → F13.1–F13.3).

The ``unsorted`` fact of ``hpw dispatcher facts read``, the scheduler's sort step ahead of steps 2 to 6, the ``sort``
result word of ``hpw dispatcher scheduler next`` and ``scripts/lib/scheduler.sh``, and the one ``/catch-all-sort``
session ``scripts/dispatcher-invoke.sh`` starts for it.
"""

from __future__ import annotations

import json
import subprocess

import pytest

from headless_pr_workflow.catch_all import CATCH_ALL_EPIC, CATCH_ALL_FEATURE
from headless_pr_workflow.dispatcher import cli
from headless_pr_workflow.dispatcher.facts import has_sort_entry
from headless_pr_workflow.dispatcher.scheduler import Limits, choose_next, codex_queue, next_action

from tests.dispatcher_fakes import BASH, REPO_ROOT, Dispatcher, needs_tools
from tests.test_dispatcher_facts_block import BLOCKER, DEPENDENCY_BLOCKER, PO, FakeGateway, spec_line, story_body, summary
from tests.test_dispatcher_scheduler import (
    ENV, LIMITS, OPEN, chosen, decide, epic, facts, feature, issue, skips,
)
from tests.test_refine_check import mod  # noqa: F401  (fixture: scripts/refine-check loaded as a module)

SORT_ENTRY = "## Decisions\n\n### Catch-all sort — 2026-12-20\nClass: M3 — dependency update.\n"
CATCH_ALL = 40  # the lowest unsorted catch-all issue of the scheduler tests
IN_FLIGHT = [23]


# ── AC 1: the unsorted fact ───────────────────────────────────────────────────


@pytest.fixture
def gw(monkeypatch):
    monkeypatch.setenv("DECISION_BLOCKER_PO_LOGIN", PO)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    g = FakeGateway()
    g.add_issue(10, ["type:epic", "prio:P1"], spec_line())
    return g


def read_unsorted(capsys, gateway) -> dict[int, object]:
    assert cli.main(["facts", "read", "--repo", "o/r"], gateway_factory=lambda repo: gateway) == 0
    out = json.loads(capsys.readouterr().out)
    return {i["number"]: i["unsorted"] for i in out["issues"]}


def catch_all_body(extra: str = "") -> str:
    return story_body(feature=CATCH_ALL_FEATURE) + ("\n" + extra if extra else "")


def test_unsorted_is_true_only_without_a_sort_entry_and_without_a_decision_blocker(gw, capsys):
    for number, labels in ((30, "type:story"), (31, "type:task"), (32, "type:bug")):
        gw.add_issue(number, [labels], catch_all_body())  # none
    gw.add_issue(33, ["type:task"], catch_all_body(SORT_ENTRY))  # a sort entry
    gw.add_issue(34, ["type:task"], catch_all_body())
    gw.comment(34, BLOCKER)  # an open decision blocker
    gw.add_issue(35, ["type:task"], catch_all_body())
    gw.comment(35, BLOCKER)
    gw.comment(35, "/unblock")  # an answered decision blocker
    gw.add_issue(36, ["type:task"], catch_all_body())
    gw.comment(36, DEPENDENCY_BLOCKER)  # a blocker of another type does not sort the issue
    gw.add_issue(37, ["type:story"], story_body())  # not under the catch-all Feature
    gw.comment(37, summary())

    unsorted = read_unsorted(capsys, gw)

    assert unsorted == {30: True, 31: True, 32: True, 33: False, 34: False, 35: False, 36: True, 37: None}


SORT_BODIES = [
    SORT_ENTRY,
    "## Decisions\n\n### Executor — 2026-12-20\nx\n\n### Catch-all sort — 2026-12-20\nMoved to #12.\n",
    "## Decisions\n\n### Catch-all sorting notes\nx\n",
    "## Decisions\n\n```\n### Catch-all sort — 2026-12-20\n```\n",
    "## Decisions\n\nNone.\n\n## Notes\n\n### Catch-all sort — 2026-12-20\nx\n",
    "## Goal\n\n### Catch-all sort — 2026-12-20\nx\n",
    "",
]


@pytest.mark.parametrize("decisions", SORT_BODIES)
def test_the_sort_entry_test_agrees_with_refine_check(mod, decisions):  # noqa: F811
    body = catch_all_body(decisions)
    check = mod.catch_all_sort_check(mod.Issue(number=5, title="Task: x", body=body, labels=("type:task",),
                                               state="OPEN"))  # fmt: skip
    assert has_sort_entry(body) == (check.detail != "no sort entry"), check


# ── AC 2 and AC 3: the sort step ──────────────────────────────────────────────


def catch_all(number=CATCH_ALL, *, kind="task", unsorted=True, **kw):
    entry = issue(number, kind=kind, parent=CATCH_ALL_EPIC, feature=CATCH_ALL_FEATURE, refined=False, **kw)
    entry.update(unsorted=unsorted, dependency_blocker=None, other_blocker=None)
    return entry


def busy_board(*extra):
    """A full ready buffer, a P0 Epic with a Feature and a story to refine and a ready story, plus ``extra``.

    Story 23 is stale; passed in flight (``IN_FLIGHT``) it is a step-2 candidate."""

    epics = [epic(10, prio="prio:P0"), epic(CATCH_ALL_EPIC, prio=None)]
    issues = [feature(20), feature(21, refined=False), issue(22, refined=False), issue(23, refined=False, stale=True),
              issue(24), issue(25), issue(26), feature(CATCH_ALL_FEATURE, parent=CATCH_ALL_EPIC), *extra]
    return epics, issues


def test_ac2_the_lowest_unsorted_catch_all_issue_is_sorted_ahead_of_every_step():
    epics, issues = busy_board(catch_all(CATCH_ALL + 1), catch_all(CATCH_ALL))

    decision = decide(epics, issues, active=[90, 91], limits=Limits(wip=2, buffer_min=2, buffer_max=3), flight=IN_FLIGHT)

    assert chosen(decision) == ("sort", CATCH_ALL, 1, "unsorted")
    assert decision.action["type"] == "task"
    assert decision.result == "sort"


def test_ac2_without_it_the_same_board_refines_at_step_2():
    assert chosen(decide(*busy_board(), flight=IN_FLIGHT)) == ("refine", 23, 2, "stale-record")


@pytest.mark.parametrize("blocker", ["other_blocker", "dependency_blocker"])
def test_ac3_an_open_blocker_of_another_type_holds_the_sort(blocker):
    held = catch_all(CATCH_ALL)
    held[blocker] = OPEN
    decision = decide(*busy_board(held, catch_all(CATCH_ALL + 1)))

    assert skips(decision)[CATCH_ALL] == "sort-held: open blocker"
    assert chosen(decision) == ("sort", CATCH_ALL + 1, 1, "unsorted")


def test_ac3_a_held_issue_is_not_refined_either():
    held = catch_all(CATCH_ALL)
    held["other_blocker"] = OPEN
    decision = decide(*busy_board(held), flight=IN_FLIGHT)

    assert skips(decision)[CATCH_ALL] == "sort-held: open blocker"
    assert chosen(decision) == ("refine", 23, 2, "stale-record")


def test_ac3_exclude_and_unreadable_facts_skip_it_as_any_issue():
    unreadable = catch_all(CATCH_ALL, reasons=["unreadable: comments"])
    epics, issues = busy_board(unreadable, catch_all(CATCH_ALL + 1), catch_all(CATCH_ALL + 2))

    decision = choose_next(facts(epics, issues), in_implementation=[], limits=LIMITS, exclude=[CATCH_ALL + 1])

    assert skips(decision)[CATCH_ALL] == "unreadable: comments"
    assert skips(decision)[CATCH_ALL + 1] == "excluded"
    assert chosen(decision) == ("sort", CATCH_ALL + 2, 1, "unsorted")


def test_ac3_a_sorted_catch_all_issue_is_a_step_6_candidate_as_before():
    epics = [epic(CATCH_ALL_EPIC)]
    issues = [feature(CATCH_ALL_FEATURE, parent=CATCH_ALL_EPIC), catch_all(CATCH_ALL, unsorted=False)]

    assert chosen(decide(epics, issues)) == ("refine", CATCH_ALL, 6, "not-refined")


def test_ac3_no_executor_label_holds_the_sort_and_codex_queue_never_returns_it():
    codex = catch_all(CATCH_ALL)
    codex["executor"] = "executor:codex"
    conflicting = catch_all(CATCH_ALL - 1)
    conflicting["executor"] = "executor:codex executor:claude-code-opus"
    epics, issues = busy_board(codex, conflicting)

    assert chosen(decide(epics, issues)) == ("sort", CATCH_ALL - 1, 1, "unsorted")
    queue = codex_queue(facts(epics, issues), in_implementation=[], limits=LIMITS)
    assert all(a["kind"] != "sort" for a in queue)


# ── AC 4: the result word, scheduler.sh and the dispatcher ───────────────────


def test_ac4_scheduler_next_exits_0_with_the_sort_result(capsys):
    result = next_action(None, "o/r", in_implementation=[], env=ENV, facts=facts(*busy_board(catch_all())))

    assert (result.result, result.exit_code) == ("sort", 0)
    assert result.to_dict()["action"] == {"kind": "sort", "issue": CATCH_ALL, "type": "task", "epic": CATCH_ALL_EPIC,
                                          "step": 1, "reason": "unsorted"}  # fmt: skip
    assert f"[SCHEDULER] sort #{CATCH_ALL} step=1 reason=unsorted" in capsys.readouterr().err


def run_scheduler_sh(tmp_path, output: str) -> dict[str, str]:
    hpw = tmp_path / "hpw"
    hpw.write_text(f"#!/usr/bin/env bash\ncat <<'EOF'\n{output}\nEOF\n", encoding="utf-8", newline="\n")
    hpw.chmod(0o755)
    script = (f'source "{(REPO_ROOT / "scripts/lib/scheduler.sh").as_posix()}"\nHPW_BIN="{hpw.as_posix()}" REPO=o/r\n'
              'scheduler_next "" ""\necho "$SCHEDULER_RESULT|$SCHEDULER_ISSUE"')  # fmt: skip
    proc = subprocess.run([BASH, "-c", script], capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return {"line": proc.stdout.strip(), "err": proc.stderr}


@needs_tools
def test_ac4_scheduler_sh_accepts_sort_and_checks_its_action(tmp_path):
    good = json.dumps({"result": "sort", "action": {"kind": "sort", "issue": CATCH_ALL}})
    bad = json.dumps({"result": "sort", "action": {"kind": "refine", "issue": CATCH_ALL}})

    assert run_scheduler_sh(tmp_path, good)["line"] == f"sort|{CATCH_ALL}"
    run = run_scheduler_sh(tmp_path, bad)
    assert run["line"] == "unreadable|"
    assert "the sort result has no usable action" in run["err"]


def schedule_sort(d: Dispatcher, number: int) -> None:
    action = {"kind": "sort", "issue": number, "type": "task", "epic": CATCH_ALL_EPIC, "step": 1, "reason": "unsorted"}
    out = {"ok": True, "block": "scheduler", "operation": "next", "result": "sort", "action": action,
           "skipped": [], "notes": []}  # fmt: skip
    (d.mock / "scheduler_1.json").write_text(json.dumps(out), encoding="utf-8", newline="\n")
    (d.mock / "scheduler_1.err").write_text(f"[SCHEDULER] sort #{number} step=1 reason=unsorted\n", encoding="utf-8")
    (d.mock / "scheduler_1.rc").write_text("0")


@pytest.fixture
def d(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(CATCH_ALL, "Backlog", executor=None, labels=["type:task", "executor:claude-code-opus"])
    d.add_story(CATCH_ALL + 1, "Ready to implement")
    return d


@needs_tools
def test_ac4_a_sort_decision_starts_one_catch_all_sort_session_and_ends_the_run(d):
    schedule_sort(d, CATCH_ALL)

    proc = d.run()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    [call] = d.claude_calls
    assert "Sort one catch-all issue" in call["stdin"] and f"#{CATCH_ALL}" in call["stdin"]
    assert "sonnet" in call["argv"]  # claude-code-sonnet, whatever the issue's executor: label
    assert f"[SORT] #{CATCH_ALL}: starting /catch-all-sort on sonnet" in proc.stdout
    assert f"[SORT] #{CATCH_ALL}: /catch-all-sort finished" in proc.stdout
    assert len(d.scheduler_calls) == 1 and d.usage_count == 1 and d.board_writes == []


@needs_tools
def test_ac4_the_sort_path_in_dry_run_starts_nothing(d):
    schedule_sort(d, CATCH_ALL)

    proc = d.run("--dry-run")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"Scheduler: sort #{CATCH_ALL}; one catch-all sort session, then the run ends." in proc.stdout
    assert f"[DRY RUN] Would start Claude Code (sonnet) on the subscription for /catch-all-sort {CATCH_ALL}" in proc.stdout
    assert d.claude_calls == [] and d.sessions == [] and d.usage_count == 0 and len(d.scheduler_calls) == 1


@needs_tools
def test_ac4_a_failed_sort_session_posts_the_failed_session_blocker(d):
    schedule_sort(d, CATCH_ALL)
    d.fail("refine")  # the fake claude names a session by its prompt's first line, which /catch-all-sort shares

    proc = d.run()

    assert proc.returncode == 1
    [blocker] = d.posted(CATCH_ALL)
    assert "## Blocked Declaration" in blocker and "/catch-all-sort" in blocker
    assert "<!-- hpw:dispatcher action=session-failed " in blocker and "step=catch-all-sort" in blocker
    assert [e["event"] for e in d.queued_events] == ["po_blocker"]
