"""Entry-equivalence tests of the in-flight PR-fact rules for the in-flight step, merged-PR finish and
draft/ready signal (#708), the Codex worker (#711) and the continuation check (#745, #798).
The cases and helpers they share stay in the parity baseline file."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from headless_pr_workflow.dispatcher.codex_reserve import waiting_codex_prs
from headless_pr_workflow.dispatcher.codex_worker import work_in_flight
from headless_pr_workflow.dispatcher.facts import linked_pr
from headless_pr_workflow.dispatcher.gateway import GatewayError, GhGateway
from headless_pr_workflow.dispatcher.status import derive_status
from tests.dispatcher_fakes import REPO_ROOT, needs_tools
from tests.test_dispatcher_parity_in_flight import (
    BK,
    BOT,
    CASES,
    DEPENDENCY,
    FakeGateway,
    HEAD,
    PO,
    PR,
    REPO,
    STORY,
    T0,
    _function,
    _invoke_readers,
    bash,
    comment,
    facts,
    gate_line,
    inflight,
    pr,
    status_decision,
    story_category,
)

pytestmark = needs_tools

# ── Entry equivalence: in_flight_step, merged_pr_finish, draft_ready_signal (issue #708) ──

from headless_pr_workflow.dispatcher import in_flight as in_flight_mod  # noqa: E402

MERGED = pr(800, merged_at=T0)
# One answer per case: merge, review, finish, draft, kept out (no PR, never new work) or startable.
STEP_CASES: dict[str, tuple[dict[str, Any], str]] = {
    "merged": (facts(closed=[MERGED]), "finish"),
    "open-and-merged": (facts(open_prs=[pr()], closed=[MERGED], gates={PR: gate_line(threads="1")}), "review"),
    "draft-and-merged": (facts(open_prs=[pr(draft=True)], closed=[MERGED]), "draft"),
    "ready-gates-fail": (facts(open_prs=[pr()], gates={PR: gate_line(threads="1")}), "review"),
    "ready-gates-pass": (facts(open_prs=[pr()], gates={PR: gate_line()}), "merge"),
    "draft-pr": (facts(open_prs=[pr(draft=True)]), "draft"),
    "no-pr-no-blocker": (facts(), "startable"),
    "dependency-blocker-no-pr": (facts(comments=DEPENDENCY), "kept out"),
    "comments-unreadable": (facts(comments=DEPENDENCY, fail=("comments",)), "kept out"),
}  # fmt: skip
# The board names no finish step, and shows a story whose blocker it cannot read as unknown.
BOARD = {"merge": "Mergeable", "review": "In review", "draft": "In implementation", "kept out": "Blocked",
         "startable": "Ready to implement", "finish": "Ready to implement"}  # fmt: skip
RESUMED = {"merge": "merge", "review": "review", "finish": "finish"}


def poll_answer(tmp: Path, f: dict[str, Any]) -> str:
    """The poll (``inflight_compute`` and the plan behind it): the story's step, or its scheduler list."""

    plan = inflight(tmp, f)
    if plan is None:
        return "unreadable"
    steps = [s for s in ("merge", "finish", "review", "fix_round", "hand_off", "continue")
             if any(e["number"] == STORY for e in plan[s])]  # fmt: skip
    if steps:
        return steps[0]
    linked = linked_pr(f["open"], STORY)
    if STORY in plan["in_flight"] + plan["in_implementation"]:
        return "draft" if linked and linked["draft"] else "kept out"
    return "startable"


def resume_answer(tmp: Path, f: dict[str, Any], swap: str = "") -> str:
    """The resume pass: the step ``run_resume_pass`` runs for the story, with the finish step of
    ``resume_finish_story`` (the plan's merged PR, or the ``find_merged_linked_pr`` shim over PR facts read
    again when the plan names none, #774); ``none`` when it runs no step for the story."""

    stubs = "".join(f"{name}() {{ :; }}\n" for name in (
        "retry_pending_cleanup_summaries", "inflight_prepare", "drain_actionable_events", "run_conflict_rounds",
        "settle_merge_confirmation", "load_story_context"))  # fmt: skip
    # The shims read through the fake gh; inflight_compute keeps the in-flight readers.
    body = (_function("find_linked_pr_json") + _function("find_merged_linked_pr") + stubs
            + _function("run_resume_pass") + swap
            + "finish_story() { echo finish; }\n"
            + _function("resume_finish_story")
            + "".join(f"{fn}() {{ echo {word}; }}\n" for fn, word in (
                ("resume_in_merge_story", "merge"), ("resume_fix_round", "fix_round"),
                ("resume_continue_draft", "continue"), ("resume_pending_hand_off", "hand_off"),
                ("resume_review_story", "review")))
            + 'RESUME_SESSIONS=0 LOG_PREFIX=""\nout=$(run_resume_pass | tail -n 1)\necho "${out:-none}"')  # fmt: skip
    rc, out = bash(tmp, f, body)
    assert rc == 0, out
    return out


@pytest.mark.parametrize("case", sorted(STEP_CASES))
def test_708_poll_resume_and_board_take_the_step_finish_and_draft_signal_from_the_plan(case, tmp_path, monkeypatch):
    """AC 3: the same PRs and comments through the poll, the resume pass and the board give one answer.

    A change to any entry (the poll's facts, the resume pass's finish shim, the board's status names) makes
    its word differ from the plan's.
    """

    f, expected = STEP_CASES[case]
    board = status_decision(f, monkeypatch)

    assert poll_answer(tmp_path / "poll", f) == expected
    assert resume_answer(tmp_path / "resume", f) == RESUMED.get(expected, "none")
    if case == "comments-unreadable":
        assert board == "unreadable"  # unknown on the board: no status is guessed, and no work starts
    else:
        assert board == BOARD[expected]


def test_708_unreadable_comments_keep_a_story_without_a_pr_out_of_new_work(tmp_path, monkeypatch):
    """AC 4: the named case ``comments-unreadable``: the poll (and the resume pass, which reads the same plan)
    puts the story in flight, so the scheduler never starts it; the board shows it unknown."""

    f, _ = STEP_CASES["comments-unreadable"]
    plan = inflight(tmp_path, f)

    assert plan is not None and STORY in plan["in_flight"] and STORY not in plan["in_implementation"]
    assert not any(e["number"] == STORY for step in in_flight_mod.STEPS for e in plan[step])
    assert CASES["in_flight_step"]["comments-unreadable"][1]["in_flight.py:plan_in_flight + in-flight.sh:inflight_compute"] == "in flight"
    assert status_decision(f, monkeypatch) == "unreadable"


def test_708_the_plan_rule_reads_unreadable_comments_as_kept_out():
    """AC 4: the rule itself: a row with no PR and a failed comment read is in flight; read comments decide as before."""

    row = {"number": STORY, "pr": None, "merged": False, "story_comments": None}
    plan = in_flight_mod.plan_in_flight([{**row, "comments_unreadable": True}], dispatcher=BOT, bookkeeping=BK, po=PO)
    merged = in_flight_mod.plan_in_flight([{**row, "merged": True, "comments_unreadable": True}], dispatcher=BOT,
                                          bookkeeping=BK, po=PO)  # fmt: skip
    read = in_flight_mod.plan_in_flight([{**row, "story_comments": []}], dispatcher=BOT, bookkeeping=BK, po=PO)

    assert plan["in_flight"] == [STORY]
    assert [e["number"] for e in merged["finish"]] == [STORY]
    assert read["in_flight"] == [] and read["in_implementation"] == []


@pytest.mark.parametrize("step", ["merge", "review", "draft"])
def test_708_the_board_names_the_step_the_plan_gives(step, monkeypatch):
    """AC 1, AC 3: ``derive_status`` decides no step: with the plan answering ``step`` for any PR, the board
    shows that step's status, so a board that decided by itself would fail here."""

    def planted(rows, **_: Any) -> dict[str, Any]:
        entry = {"number": rows[0]["number"], "title": "", "executors": [], "pr": rows[0]["pr"]["number"], "head": None}
        plan = {name: [] for name in in_flight_mod.STEPS} | {"in_implementation": [], "in_flight": []}
        if step != "draft":
            plan[step] = [entry]
        return plan

    monkeypatch.setattr(in_flight_mod, "plan_in_flight", planted)
    for pr_fact in ({"number": PR, "draft": True, "gates_pass": False}, {"number": PR, "draft": False, "gates_pass": True}):
        status, _ = derive_status({"type": "story", "state": "open", "unreadable": None, "blocked": False,
                                   "refined": True, "ready": True, "parent_open_epic": True, "spec_merged": True,
                                   "spec_pr": False, "prs": [pr_fact]})  # fmt: skip
        assert status == BOARD[step]


def _planted_hpw(tmp: Path, finish: bool | None) -> str:
    """An ``hpw`` whose ``in-flight plan`` answers with or without the story in ``finish`` (``None``: it fails)."""

    plan = {name: [] for name in in_flight_mod.STEPS} | {"in_implementation": [], "in_flight": [], "result": "read"}
    if finish:
        plan["finish"] = [{"number": STORY, "title": "", "executors": [], "pr": None, "head": None}]
    plan["resume"] = in_flight_mod.resume_rows(plan)  # the plan's resume list (#774)
    fake = tmp / "planted-hpw"
    answer = "exit 3" if finish is None else f"echo '{json.dumps(plan)}'"
    fake.write_text(f'#!/usr/bin/env bash\n[[ "$2 $3" == "in-flight plan" ]] && {{ cat > /dev/null; {answer}; exit; }}\n'
                    'exec "$REAL_HPW" "$@"\n', encoding="utf-8", newline="\n")  # fmt: skip
    fake.chmod(0o755)
    return f'REAL_HPW="$HPW_BIN"; export REAL_HPW; HPW_BIN="{fake.as_posix()}"\n'


@pytest.mark.parametrize(("case", "finish", "expected"), [("merged", False, "none"), ("draft-and-merged", True, "finish")])
def test_708_the_resume_finish_shim_acts_on_the_plan_answer(case, finish, expected, tmp_path):
    """AC 2, AC 3: ``find_merged_linked_pr`` passes the facts to ``hpw dispatcher in-flight plan`` and acts on its
    answer: a plan that says otherwise than the facts suggest wins."""

    f, _ = STEP_CASES[case]
    swap = _planted_hpw(tmp_path, finish)

    rc, out = bash(tmp_path / "shim", f, _invoke_readers() + _function("find_merged_linked_pr") + swap
                   + f"find_merged_linked_pr {STORY}")  # fmt: skip

    assert rc == 0 and out == ("800" if finish else "")
    resumed = resume_answer(tmp_path / "resume", facts(closed=[MERGED]) if case == "draft-and-merged" else f, swap)
    assert resumed == expected


def test_708_a_failing_plan_call_finishes_nothing(tmp_path):
    """AC 5: when the plan cannot run or be read, the shim returns 1 and the resume pass finishes nothing,
    as on a failed read of the closed PRs."""

    f, _ = STEP_CASES["merged"]
    swap = _planted_hpw(tmp_path, None)

    rc, out = bash(tmp_path / "shim", f, _invoke_readers() + _function("find_merged_linked_pr") + swap
                   + f"find_merged_linked_pr {STORY}")  # fmt: skip
    rc_read, _ = bash(tmp_path / "read", facts(closed=[MERGED], fail=("closed",)), _invoke_readers()
                      + _function("find_merged_linked_pr") + f"find_merged_linked_pr {STORY}")  # fmt: skip

    assert (rc, out) == (1, "") and rc_read == 1
    assert resume_answer(tmp_path / "resume", f, swap) == "none"


def test_708_the_registry_lists_no_copy_of_the_three_plan_rules_in_the_shell_or_the_board():
    """AC 1: ``merged_pr_finish`` has one implementation; ``in_flight_step`` and ``draft_ready_signal`` keep only the
    copies other stories own (the Codex worker, ``conflict-round.sh``), none in the in-flight shell, the invoke
    script or ``status.py``."""

    from headless_pr_workflow.dispatcher import rule_guard
    from headless_pr_workflow.dispatcher.rules import RULES

    rules = {rule.name: rule for rule in RULES}
    moved = {"scripts/lib/in-flight.sh", "scripts/dispatcher-invoke.sh", "src/headless_pr_workflow/dispatcher/status.py"}

    assert rules["merged_pr_finish"].duplicates == ()
    for name in ("merged_pr_finish", "in_flight_step", "draft_ready_signal"):
        assert not {impl.path for impl in rules[name].duplicates} & moved, name
    assert rule_guard.find_violations(REPO_ROOT, list(RULES)) == []


# ── Entry equivalence: the Codex worker takes the in-flight step and the draft/ready signal from the plan (#711) ──

from headless_pr_workflow.dispatcher import codex_reserve as codex_reserve_mod  # noqa: E402


def _codex_flight(f: dict[str, Any]) -> list[int]:
    return work_in_flight(FakeGateway(f), {"issues": [{"number": STORY, "type": "story"}]},  # type: ignore[arg-type]
                          {"DECISION_BLOCKER_PO_LOGIN": PO})  # fmt: skip


@pytest.mark.parametrize("case", ["draft-pr", "ready-gates-fail", "ready-gates-pass", "no-pr-no-blocker",
                                  "dependency-blocker-no-pr"])
def test_711_the_codex_worker_and_the_poll_give_the_same_in_flight_answer(case, tmp_path):
    """AC 3: the same PRs and comments through the poll's in-flight list and the Codex worker's: a draft PR, a
    ready PR and no PR get the same answer (in implementation or in flight, or neither)."""

    f, _ = STEP_CASES[case]
    plan = inflight(tmp_path, f)

    assert plan is not None
    assert (STORY in _codex_flight(f)) == (STORY in plan["in_flight"] + plan["in_implementation"])


@pytest.mark.parametrize(("planted", "expected"), [({"in_flight": [STORY]}, [STORY]), ({"in_implementation": [STORY]}, [STORY]),
                                                   ({}, [])])  # fmt: skip
def test_711_work_in_flight_acts_on_the_plan_answer(planted, expected, monkeypatch):
    """AC 1, AC 3: the Codex worker decides nothing: whatever the plan answers for a draft PR wins."""

    plan = {name: [] for name in in_flight_mod.STEPS} | {"in_implementation": [], "in_flight": []} | planted
    monkeypatch.setattr(in_flight_mod, "plan_in_flight", lambda rows, **_: plan)

    assert _codex_flight(facts(open_prs=[pr(draft=True)])) == expected


@pytest.mark.parametrize(("step", "expected"), [("review", 1), ("merge", 1), (None, 0)])
def test_711_waiting_codex_prs_takes_the_ready_signal_from_the_plan(step, expected, monkeypatch):
    """AC 1, AC 3: a Codex PR counts only when the plan puts it in a ready step, whatever its draft flag says."""

    def planted(rows, **_: Any) -> dict[str, Any]:
        plan = {name: [] for name in in_flight_mod.STEPS} | {"in_implementation": [], "in_flight": []}
        if step:
            plan[step] = [{"number": rows[0]["number"], "pr": rows[0]["pr"]["number"]}]
        return plan

    monkeypatch.setattr(in_flight_mod, "plan_in_flight", planted)

    assert waiting_codex_prs(FakeGateway(facts(open_prs=[pr(draft=True, ref="codex/issue-500-x")]))) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize(("draft", "ref", "expected"), [(False, "codex/issue-500-x", 1), (True, "codex/issue-500-x", 0),
                                                        (False, "claude/issue-500-x", 0)])  # fmt: skip
def test_711_the_review_queue_counts_ready_codex_prs_only(draft, ref, expected):
    """Named case ``ready-pr-on-claude-branch``: a ready PR on a Claude branch is ready for the plan but not a Codex PR."""

    assert codex_reserve_mod.waiting_codex_prs(FakeGateway(facts(open_prs=[pr(draft=draft, ref=ref)]))) == expected  # type: ignore[arg-type]


# ── Issue #745: the continuation check facts, worker and shell ───────────────

CONTINUE_ENV = {"DECISION_BLOCKER_PO_LOGIN": PO}


def _ago(minutes: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _run(started: int, conclusion: str | None, *, completed: int | None = None, name: str = "pytest") -> dict[str, Any]:
    """A check run that started ``started`` minutes ago; ``conclusion`` None is a pending run."""

    return {"name": name, "status": "completed" if conclusion else "in_progress", "conclusion": conclusion,
            "started_at": _ago(started), "completed_at": _ago(completed if completed is not None else started - 5)
            if conclusion else None}  # fmt: skip


def _continuation_categories(runs: list[dict[str, Any]], tmp: Path, env: dict[str, str] | None = None,
                             comments: list | None = None) -> tuple[str, str]:
    """``(worker, shell)``: the story's list for the same draft PR on the Claude story and the same check runs."""

    f = {**facts(open_prs=[pr(draft=True)], comments=comments), "check_runs": runs}
    from headless_pr_workflow.dispatcher.codex_worker import in_flight_lists

    lists = in_flight_lists(FakeGateway(f), {"issues": [{"number": STORY, "type": "story"}]},  # type: ignore[arg-type]
                            {**CONTINUE_ENV, **(env or {})})  # fmt: skip
    in_worker = "implementing" if STORY in lists["in_implementation"] else "in flight" if STORY in lists["in_flight"] else "none"
    doc = json.dumps({"check_runs": runs})
    (tmp / "runs.json").parent.mkdir(parents=True, exist_ok=True)
    (tmp / "runs.json").write_text(doc, encoding="utf-8")
    rc, out = bash(tmp / "shell", f, f'inflight_get_check_runs() {{ cat "{(tmp / "runs.json").as_posix()}"; }}\n'
                   + (f'CONTINUE_DRAFT_AFTER_MINUTES={(env or {})["CONTINUE_DRAFT_AFTER_MINUTES"]}\n'
                      if env and "CONTINUE_DRAFT_AFTER_MINUTES" in env else "")
                   + 'inflight_compute && printf "%s" "$INFLIGHT_JSON"')  # fmt: skip
    assert rc == 0, out
    return in_worker, story_category(json.loads(out))


@pytest.mark.parametrize(("case", "runs", "expected"), [
    ("green-past-the-threshold", [_run(200, "success", completed=120)], "implementing"),
    ("green-within-the-threshold", [_run(30, "success", completed=10)], "in flight"),
    ("red", [_run(200, "failure", completed=120)], "in flight"),
    ("pending", [_run(200, None)], "in flight"),
    ("absent", [], "in flight"),
    ("rerun-green-newest", [_run(300, "failure", completed=290), _run(200, "success", completed=120)], "implementing"),
    ("rerun-red-newest", [_run(300, "success", completed=290), _run(200, "failure", completed=120)], "in flight"),
    ("another-check-green", [_run(200, "success", completed=120, name="lint")], "in flight"),
])  # fmt: skip
def test_745_worker_and_shell_give_the_same_list_for_the_same_check_runs(case, runs, expected, tmp_path):
    """AC 2: (a) green past the threshold, (b) green within it, (c) red, pending or absent, (d) the newest run
    by started_at decides."""

    assert _continuation_categories(runs, tmp_path) == (expected, expected)


def test_745_the_threshold_is_read_from_the_environment_by_both(tmp_path):
    runs = [_run(200, "success", completed=120)]
    assert _continuation_categories(runs, tmp_path, {"CONTINUE_DRAFT_AFTER_MINUTES": "180"}) == ("in flight", "in flight")


PAUSED = (f"## Paused at a provider usage limit\n\n- Step: `/implement {STORY}` for #{STORY}\n- Branch: claude/issue-500-x\n"
          f"- PR: #{PR}, head `{HEAD}`\n- Resets: 2026-12-05T23:00Z\n\nNext: /implement starts again for #{STORY} on a "
          "later poll, once the usage limit and the allowance check allow it, and continues on the existing branch and PR.\n\n"
          "No PO action is needed.\n")


@pytest.mark.parametrize("runs", [[_run(200, "failure", completed=120)], [_run(30, "success", completed=10)], []],
                         ids=["red", "green-within-the-threshold", "absent"])
def test_798_worker_and_shell_both_count_a_paused_draft_as_implementing(runs, tmp_path):
    """AC 5: the Codex worker's ``in_flight_lists`` and the Actions plan give a paused draft the same WIP place."""

    assert _continuation_categories(runs, tmp_path, comments=[comment(BOT, PAUSED)]) == ("implementing", "implementing")


def test_745_check_runs_that_cannot_be_read_hold_a_wip_place_and_log_the_pr(tmp_path, capsys):
    from headless_pr_workflow.dispatcher.codex_worker import in_flight_lists

    f = {**facts(open_prs=[pr(draft=True)]), "fail": {"check_runs"}}
    lists = in_flight_lists(FakeGateway(f), {"issues": [{"number": STORY, "type": "story"}]}, CONTINUE_ENV)  # type: ignore[arg-type]
    assert lists == {"in_implementation": [STORY], "in_flight": []}
    assert f"PR #{PR}" in capsys.readouterr().err


def test_745_the_gateway_reads_the_check_runs_of_a_head():
    seen: list[list[str]] = []
    gateway = GhGateway(REPO)
    gateway._run = lambda step, args, **kw: (seen.append(args), '{"check_runs": [{"name": "pytest"}]}')[1]  # type: ignore[method-assign]
    assert gateway.check_runs(HEAD) == {"check_runs": [{"name": "pytest"}]}
    assert seen == [["api", f"repos/{REPO}/commits/{HEAD}/check-runs?per_page=100"]]
    gateway._run = lambda step, args, **kw: "[]"  # type: ignore[method-assign]
    with pytest.raises(GatewayError):
        gateway.check_runs(HEAD)
