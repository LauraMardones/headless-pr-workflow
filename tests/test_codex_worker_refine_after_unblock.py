"""The Codex worker continues no story in flight that ``in_flight.resume_gate`` stops (issue #1071).

The facts go through the worker's new-work source (``scheduler_new_work``, ``facts.read_facts`` replaced) and through
``resume_gate``; the in-memory GitHub of tests/test_codex_worker.py holds the card, PR and blocking review.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from headless_pr_workflow.dispatcher import codex_worker, rules
from headless_pr_workflow.dispatcher.codex_worker import claim
from headless_pr_workflow.dispatcher.codex_worker_queue import scheduler_new_work
from headless_pr_workflow.dispatcher.in_flight import resume_gate
from tests.test_codex_worker import BOT, CONFIG, H1, REPO, Gate, gh, handed_off, settings  # noqa: F401
from tests.test_dispatcher_scheduler import AFTER, epic, failed, feature, issue, passed, waits_for
from tests.test_dispatcher_scheduler_unblocked import MERGED, REFINED_AGAIN, UNBLOCKED, NO_BLOCKER
from tests.test_dispatcher_write_block import PO

ROOT = Path(__file__).resolve().parents[1]
STORY = 5
ENV = {"WIP_LIMIT_IMPLEMENTATION": "2", "READY_BUFFER_MIN": "2", "READY_BUFFER_MAX": "4", "DISPATCHER_LOGIN": BOT,
       "CODEX_BOOKKEEPING_LOGIN": BOT, "DECISION_BLOCKER_PO_LOGIN": PO}  # fmt: skip
STOP = (f"[RESUME SKIP] #{STORY}: refinement older than the PO's /unblock; no fix round, conflict round, /review "
        "or /merge until it is re-refined")  # fmt: skip
STALE = f"[RESUME SKIP] #{STORY}: stale spec record"


def codex(**kw) -> dict:
    """Story 5, an ``executor:codex`` story under Epic 10 and Feature 20."""

    return {**issue(STORY, **kw), "executor": "executor:codex"}


def answered(*, reasons=("summary-before-unblock",), refinement=None, **kw) -> dict:
    """Story 5 after the PO's ``/unblock``: not refined, its reasons and the answered blocker."""

    return codex(refined=False, ready=False, refinement=passed(AFTER) if refinement is None else refinement,
                 blocker=UNBLOCKED, reasons=list(reasons), **kw)  # fmt: skip


def facts(story: dict, *, feature_refined: bool = True) -> dict:
    return {"ok": True, "block": "facts", "operation": "read", "result": "read", "epics": [epic()],
            "issues": [feature(refined=feature_refined), story], "error": None}  # fmt: skip


@pytest.fixture
def read_facts_returns(monkeypatch):
    def use(rows: dict) -> None:
        class Read:
            result = "read"
            error = None

            def to_dict(self) -> dict:
                return rows

        monkeypatch.setattr("headless_pr_workflow.dispatcher.facts.read_facts", lambda *a, **k: Read())

    return use


def in_flight(gh, status: str) -> None:  # noqa: F811
    """Story 5 in flight: its PR #12 at the handed-off head H1, which a PO review with blockers names."""

    handed_off(gh, status=status)
    gh.review(12, H1)


def queue(gh, env=None) -> list[dict]:  # noqa: F811
    return codex_worker.read_queue(gh, scheduler_new_work(gh, REPO, env or ENV), BOT, PO, env or ENV)


def do_claim(gh, settings, env=None):  # noqa: F811
    env = env or ENV
    return claim(gh, REPO, owner="po-laptop", run="r2", eligibility=Gate(), now=lambda: gh.at, config=CONFIG,
                 settings=settings, env=env, new_work=scheduler_new_work(gh, REPO, env))  # fmt: skip


STOPPED = {
    "refinement-failed": (facts(answered(reasons=["no-passing-summary"], refinement=failed(REFINED_AGAIN))), STOP),
    "waits-for-unmerged-spec": (facts(answered(reasons=["no-passing-summary"],
                                               refinement=waits_for(REFINED_AGAIN, state="not-merged"))), STOP),
    "feature-not-refined": (facts(answered(), feature_refined=False), STOP),
    "stale-record-refinement-failed": (facts(codex(stale=True, refinement=failed(AFTER))), STALE),
}
REFINED = {
    "unblocked": facts(answered()),
    "spec-merged": facts(answered(reasons=["no-passing-summary"],
                                  refinement=waits_for(REFINED_AGAIN, merged_at=MERGED))),
    "stale-record": facts(answered(stale=True)),
}
ALLOWED = {
    "no-answered-blocker": facts(codex(refined=False, ready=False, refinement=failed(AFTER),
                                       reasons=["no-passing-summary"])),
    "refined-after-unblock": facts(codex(refinement=passed(REFINED_AGAIN), blocker=UNBLOCKED)),
    "exemption": facts(codex(refinement=passed(AFTER), blocker=UNBLOCKED)),
    "no-blocker-state": facts(codex(refined=False, ready=False, refinement=passed(AFTER), blocker=NO_BLOCKER,
                                    reasons=["summary-before-unblock"])),
}
STATUSES = ["In implementation", "In review"]


# ── AC 1, AC 2, AC 5, AC 9: a story the gate stops is not continued ──────────


@pytest.mark.parametrize("status", STATUSES)
@pytest.mark.parametrize("case", list(STOPPED))
def test_regression_a_story_in_flight_that_the_gate_stops_is_not_queued(gh, read_facts_returns, capsys, status,
                                                                         case):  # noqa: F811
    # On main at 0fb769b the worker queued implement for every case here (the facts table of #1071).
    rows, line = STOPPED[case]
    read_facts_returns(rows)
    in_flight(gh, status)
    assert queue(gh) == []
    assert line in capsys.readouterr().err


@pytest.mark.parametrize("status", STATUSES)
@pytest.mark.parametrize("case", ["refinement-failed", "waits-for-unmerged-spec"])
def test_claim_writes_no_claim_for_a_stopped_story_and_reports_nothing_queued(gh, settings, read_facts_returns,
                                                                            capsys, status, case):  # noqa: F811
    read_facts_returns(STOPPED[case][0])
    in_flight(gh, status)
    before = len(gh.marks(STORY))
    result = do_claim(gh, settings)
    assert result.result == "idle", result
    assert len(gh.marks(STORY)) == before and gh.writes() == []
    assert STOP in capsys.readouterr().err


def test_claim_goes_on_to_the_next_queued_item(gh, settings, read_facts_returns):  # noqa: F811
    rows = facts(answered(reasons=["no-passing-summary"], refinement=failed(REFINED_AGAIN)))
    rows["issues"].append({**issue(7, refined=False, ready=False), "executor": "executor:codex"})  # due to refine
    read_facts_returns(rows)
    in_flight(gh, "In review")
    gh.story(7, "Backlog", "type:story", "executor:codex")
    assert [(i["issue"], i["command"]) for i in queue(gh)] == [(7, "refine")]
    result = do_claim(gh, settings)
    assert result.result == "claimed" and result.fields["invocation"]["command"] == "refine"
    assert result.fields["issue"] == 7 and not [m for m in gh.marks(STORY) if m.fields.get("run") == "r2"]


def test_status_lists_no_stopped_story(gh, read_facts_returns, monkeypatch):  # noqa: F811
    read_facts_returns(STOPPED["refinement-failed"][0])
    in_flight(gh, "In review")
    monkeypatch.setattr(codex_worker, "scheduler_new_work", scheduler_new_work)
    result = codex_worker.status(gh, REPO, config=CONFIG, env=ENV)
    assert result.fields["items"] == []


# ── AC 3: the scheduler's refine action still replaces the entry ─────────────


@pytest.mark.parametrize("status", STATUSES)
@pytest.mark.parametrize("case", list(REFINED))
def test_a_refine_action_of_the_scheduler_still_queues_refine(gh, read_facts_returns, status, case):  # noqa: F811
    read_facts_returns(REFINED[case])
    in_flight(gh, status)
    assert [(i["issue"], i["command"]) for i in queue(gh)] == [(STORY, "refine")]


# ── AC 7: today's paths ──────────────────────────────────────────────────────


@pytest.mark.parametrize("status", STATUSES)
@pytest.mark.parametrize("case", list(ALLOWED))
def test_a_story_in_flight_that_the_gate_allows_is_continued(gh, settings, read_facts_returns, status,
                                                             case):  # noqa: F811
    read_facts_returns(ALLOWED[case])
    in_flight(gh, status)
    assert queue(gh) == [{"issue": STORY, "status": status, "command": "implement"}]
    result = do_claim(gh, settings)
    assert result.result == "claimed" and result.fields["invocation"]["fix_round"]["reviewed_head"] == H1


# ── AC 6: invalid limits ─────────────────────────────────────────────────────


INVALID = [{"WIP_LIMIT_IMPLEMENTATION": ""}, {"READY_BUFFER_MIN": "x"}, {"CONTINUE_DRAFT_AFTER_MINUTES": "0"}]


@pytest.mark.parametrize("bad", INVALID, ids=lambda b: next(iter(b)))
def test_invalid_limits_queue_no_new_work_and_still_stop_the_story(gh, read_facts_returns, capsys, bad):  # noqa: F811
    read_facts_returns(STOPPED["refinement-failed"][0])
    in_flight(gh, "In review")
    env = {k: v for k, v in {**ENV, **bad}.items() if v != ""}
    assert queue(gh, env) == []
    err = capsys.readouterr().err
    assert STOP in err and "no new work" in err and next(iter(bad)) in err


@pytest.mark.parametrize("bad", INVALID, ids=lambda b: next(iter(b)))
def test_invalid_limits_still_continue_a_story_the_gate_allows(gh, read_facts_returns, bad):  # noqa: F811
    read_facts_returns(ALLOWED["no-answered-blocker"])
    in_flight(gh, "In review")
    env = {k: v for k, v in {**ENV, **bad}.items() if v != ""}
    assert queue(gh, env) == [{"issue": STORY, "status": "In review", "command": "implement"}]


def test_invalid_limits_with_unreadable_facts_make_claim_unreadable(gh, settings, monkeypatch):  # noqa: F811
    class Read:
        result = "unreadable"
        error = "HTTP 502"

    monkeypatch.setattr("headless_pr_workflow.dispatcher.facts.read_facts", lambda *a, **k: Read())
    in_flight(gh, "In review")
    env = {k: v for k, v in ENV.items() if k != "WIP_LIMIT_IMPLEMENTATION"}
    result = do_claim(gh, settings, env)
    assert result.result == "unreadable" and "HTTP 502" in result.error and gh.writes() == []


# ── AC 4: one rule, and the same answer as the gate ──────────────────────────


@pytest.mark.parametrize("status", STATUSES)
@pytest.mark.parametrize("rows", [*(r for r, _ in STOPPED.values()), *REFINED.values(), *ALLOWED.values()],
                         ids=[*STOPPED, *REFINED, *ALLOWED])  # fmt: skip
def test_parity_a_story_the_gate_stops_never_has_implement_in_the_queue(gh, read_facts_returns, status,
                                                                         rows):  # noqa: F811
    read_facts_returns(rows)
    in_flight(gh, status)
    commands = [i["command"] for i in queue(gh) if i["issue"] == STORY]
    if not resume_gate(STORY, facts=rows, read_facts=True)["allowed"]:
        assert "implement" not in commands
    else:
        assert commands == ["implement"]


def test_the_worker_has_no_copy_of_the_rule():
    source = (ROOT / "src" / "headless_pr_workflow" / "dispatcher" / "codex_worker_queue.py").read_text(encoding="utf-8")
    assert "resume_gate(" in source
    for word in ("refine_after_unblock_gate", "spec_record_gate", "summary-before-unblock", "no-passing-summary",
                 "unblocked_at"):
        assert word not in source, word


# ── AC 8: documents and registry ─────────────────────────────────────────────


def test_the_registry_and_documents_name_the_worker():
    by_name = {rule.name: rule for rule in rules.RULES}
    for name in ("resume_gate", "refine_after_unblock", "stale_spec_gate"):
        assert "codex-worker" in by_name[name].entry_points, name
        assert "tests/test_codex_worker_refine_after_unblock.py" in by_name[name].tests, name
    decisions = (ROOT / "docs" / "DISPATCHER-DECISIONS.md").read_text(encoding="utf-8")
    for name in ("resume_gate", "refine_after_unblock", "stale_spec_gate"):
        row = next(line for line in decisions.splitlines() if line.startswith(f"| `{name}` |"))
        assert "codex-worker" in row and "test_codex_worker_refine_after_unblock.py" in row, name
    worker = (ROOT / "docs" / "DISPATCHER-CODEX-WORKER.md").read_text(encoding="utf-8")
    assert "resume_gate" in worker and "[RESUME SKIP] #<n>" in worker and "#1071" in worker
