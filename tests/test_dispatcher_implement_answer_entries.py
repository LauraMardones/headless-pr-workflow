"""The *``/implement`` answer* through its two entries: ``facts read`` and ``in-flight plan`` (issue #1051).

One set of comments, PR and draft events goes through ``hpw dispatcher facts read`` (no ``summary-before-unblock``),
``hpw dispatcher in-flight plan`` (``continue`` with reason ``decision``) and the Codex worker's
``codex_worker_queue.in_flight_lists``. The rule itself is tested in tests/test_dispatcher_implement_answer.py.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from headless_pr_workflow.dispatcher import cli, implement_answer, rules
from headless_pr_workflow.dispatcher.codex_worker_queue import in_flight_lists
from headless_pr_workflow.dispatcher.gateway import GatewayError
from headless_pr_workflow.dispatcher.in_flight import continue_attempt_marker, plan, resume_gate
from headless_pr_workflow.dispatcher.scheduler import Limits, choose_next
from headless_pr_workflow.dispatcher.status import derive_status
from tests.test_dispatcher_facts_block import PO, FakeGateway, spec_line, story_body, summary

BOT, BK = "hpw-automation[bot]", "hpw-bk"
STORY, PR, HEAD = 30, 94, "a" * 40
EXECUTOR = "claude-code-opus"
LIMITS = Limits(wip=2, buffer_min=0, buffer_max=0)
CREATED = "2026-11-01T00:00:00Z"  # the PR, before every comment
LATER = "2026-11-03T00:00:00Z"  # a draft event after the /unblock
READY = [{"event": "ready_for_review", "created_at": LATER}]
CONVERTED = [{"event": "convert_to_draft", "created_at": LATER}]
TEXT = f"continue /implement on PR #{PR} (the PO's answer to its decision blocker)"


def declaration(declared_by: str = f"claude-code (/implement #{STORY})", spec_letter: str = "",
                question: str = "Which way?") -> str:  # fmt: skip
    lines = ["## Blocked Declaration", "Type: decision", f"Question: {question}", "Options:", "A) a — x", "B) b — y",
             "Recommendation: A", f"Declared by: {declared_by}"]  # fmt: skip
    for x in "AB":
        command = "`/spec 10` in Claude Code or Codex" if x == spec_letter else "`/unblock` (a reply on GitHub)"
        lines.append(f"Next step {x}: {command}, then /implement {STORY} continues")
    return "\n".join(lines)


class Gateway(FakeGateway):
    """The facts fake with the open PRs, the PR's draft events and the reads of the in-flight lists."""

    def __init__(self, *, draft: bool = True, events: Any = (), linked: bool = True) -> None:
        super().__init__()
        self.prs = [{"number": PR, "state": "open", "draft": draft, "created_at": CREATED, "body": f"Closes #{STORY}",
                     "head": {"sha": HEAD}}] if linked else []  # fmt: skip
        self.events = list(events) if isinstance(events, tuple) else events

    def list_open_prs(self):
        self.calls.append("open prs")
        return self.prs

    def pr_draft_events(self, number):
        self.calls.append(f"events {number}")
        if self.events is None:
            raise GatewayError(f"read draft events of PR #{number}", "HTTP 500")
        return self.events

    def viewer_login(self):
        return BOT

    def check_runs(self, sha):
        return {"check_runs": []}  # no pytest run: only the decision reason can continue the draft


def story(gw: Gateway, *, declared_by: str | None = None, spec_letter: str = "",
          reply: str = "Decision A\n\n/unblock", question: str = "Which way?") -> Gateway:  # fmt: skip
    gw.add_issue(10, ["type:epic", "prio:P1"], spec_line())
    gw.add_issue(STORY, ["type:story", "prio:P2", f"executor:{EXECUTOR}"], story_body())
    gw.comment(STORY, summary())
    gw.comment(STORY, declaration(declared_by or f"claude-code (/implement #{STORY})", spec_letter, question), login=BOT, kind="Bot")
    gw.comment(STORY, reply)
    return gw


@pytest.fixture(autouse=True)
def _po(monkeypatch):
    monkeypatch.setenv("DECISION_BLOCKER_PO_LOGIN", PO)
    monkeypatch.delenv("GH_TOKEN", raising=False)


def read(gw: Gateway, capsys) -> dict[str, Any]:
    rc = cli.main(["facts", "read", "--repo", "o/r"], gateway_factory=lambda repo: gw)
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["result"] == "read"
    return out


def entry(out: dict[str, Any]) -> dict[str, Any]:
    return next(i for i in out["issues"] if i["number"] == STORY)


def rows(gw: Gateway, *, pr_comments: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    pr = gw.prs[0] if gw.prs else None
    return [{"number": STORY, "title": "x", "executors": [EXECUTOR], "review_loop": True,
             "pr": pr and {"number": PR, "draft": pr["draft"], "head": HEAD}, "story_comments": gw.list_comments(STORY),
             "pr_comments": pr_comments or [], "green_completed_at": None}]  # fmt: skip


def planned(gw: Gateway, **kw: Any) -> dict[str, Any]:
    result = plan(rows(gw, **kw), dispatcher=BOT, bookkeeping=BK, po=PO, gateway=gw)  # type: ignore[arg-type]
    assert result.result == "read", result.error
    return result.fields


def reasons(fields: dict[str, Any]) -> dict[int, str]:
    return {int(e["number"]): str(e["reason"]) for e in fields["continue"]}


# ── AC 1, AC 2: an answer keeps the story refined and continues its draft ────


def test_ac1_ac2_an_answer_keeps_the_story_refined_and_continues_the_draft(capsys):
    gw = story(Gateway())
    facts = entry(read(gw, capsys))
    assert "summary-before-unblock" not in facts["reasons"] and facts["refined"] and facts["ready"]
    fields = planned(gw)
    assert reasons(fields) == {STORY: "decision"} and fields["in_implementation"] == [STORY]
    assert fields["continue"][0]["args"] == ["start", str(PR), HEAD, "decision", "60", TEXT]
    assert [r["command"] for r in fields["resume"]] == ["resume_continue_draft"]


def test_ac1_the_story_stays_refined_after_the_pr_is_ready_for_review(capsys):
    gw = story(Gateway(draft=False, events=READY))
    assert "summary-before-unblock" not in entry(read(gw, capsys))["reasons"]


def test_ac1_a_newer_decision_declaration_ends_the_exemption(capsys):
    gw = story(Gateway())
    gw.comment(STORY, declaration(), login=BOT, kind="Bot")
    facts = entry(read(gw, capsys))
    assert "open-decision-blocker" in facts["reasons"] and not facts["refined"]
    assert reasons(planned(gw)) == {}


def test_ac2_a_continue_attempt_on_the_head_stops_it_and_a_later_unblock_lifts_it(capsys):
    gw = story(Gateway())
    gw.comment(STORY, continue_attempt_marker(PR, HEAD), login=BOT, kind="Bot")
    fields = planned(gw)
    assert reasons(fields) == {} and fields["in_flight"] == [STORY]
    gw.comment(STORY, "/unblock")
    assert reasons(planned(gw)) == {STORY: "decision"}


def test_ac2_an_open_blocker_stops_it(capsys):
    gw = story(Gateway())
    gw.comment(STORY, "## Blocked Declaration\nType: external\nDeclared by: dispatcher", login=BOT, kind="Bot")
    assert reasons(planned(gw)) == {}


def test_ac2_a_due_fix_round_comes_first(capsys):
    gw = story(Gateway())
    findings = {"user": {"login": BK}, "created_at": LATER,
                "body": f"<!-- hpw:codex-review-bookkeeping action=move-in-implementation head={HEAD} -->"}  # fmt: skip
    fields = planned(gw, pr_comments=[findings])
    assert reasons(fields) == {} and [e["number"] for e in fields["fix_round"]] == [STORY]


def test_ac2_the_plan_command_reads_the_draft_events_only_for_a_candidate(tmp_path, capsys):
    gw = story(Gateway())
    path = tmp_path / "rows.json"
    path.write_text(json.dumps(rows(gw)), encoding="utf-8")
    argv = ["in-flight", "plan", "--repo", "o/r", "--input", str(path), "--dispatcher", BOT, "--bookkeeping", BK]
    assert cli.main(argv, gateway_factory=lambda repo: gw) == 0
    out = json.loads(capsys.readouterr().out)
    assert reasons(out) == {STORY: "decision"} and f"events {PR}" in gw.calls
    plain = story(Gateway(), reply="Thanks\n\n/unblock")
    path.write_text(json.dumps(rows(plain)), encoding="utf-8")
    assert cli.main(argv, gateway_factory=lambda repo: plain) == 0
    assert reasons(json.loads(capsys.readouterr().out)) == {} and f"events {PR}" not in plain.calls


# ── AC 5: what is not an answer, through both entries ────────────────────────

NOT_ANSWERS = {
    "declared-by-refine": dict(declared_by=f"claude-code (/refine #{STORY})"),
    "no-linked-open-pr": dict(gateway=dict(linked=False)),
    "waiver-on-a-ready-pr": dict(gateway=dict(draft=False)),
    "waiver-later-converted-to-draft": dict(gateway=dict(draft=True, events=CONVERTED)),
    "waiver-question-on-a-draft-pr": dict(gateway=dict(draft=True), question="waive the listed findings for this PR"),
    "chosen-option-names-spec": dict(spec_letter="A"),
    "no-single-decision-letter": dict(reply="Decision A\nDecision B\n\n/unblock"),
    "draft-events-unreadable": dict(gateway=dict(events=None)),
}


def not_answer(case: str) -> Gateway:
    kw = dict(NOT_ANSWERS[case])
    return story(Gateway(**kw.pop("gateway", {})), **kw)


@pytest.mark.parametrize("case", NOT_ANSWERS)
def test_ac5_facts_keep_summary_before_unblock(case, capsys):
    facts = entry(read(not_answer(case), capsys))
    assert "summary-before-unblock" in facts["reasons"] and not facts["refined"]


@pytest.mark.parametrize("case", NOT_ANSWERS)
def test_ac5_the_plan_lists_no_decision_reason(case):
    gw = not_answer(case)
    fields = planned(gw)
    assert reasons(fields) == {} and STORY not in fields["in_implementation"]


def test_ac5_open_prs_that_cannot_be_read_keep_summary_before_unblock(capsys):
    gw = story(Gateway())
    gw.list_open_prs = lambda: (_ for _ in ()).throw(GatewayError("read open PRs", "HTTP 500"))  # type: ignore[method-assign]
    facts = entry(read(gw, capsys))
    assert "summary-before-unblock" in facts["reasons"] and not facts["refined"]


# ── AC 3: one rule for both entries ──────────────────────────────────────────


def test_ac3_both_entries_ask_the_one_registered_rule(monkeypatch, capsys):
    rule = next(r for r in rules.RULES if r.name == "implement_answer")
    assert rule.owner.endswith("dispatcher/implement_answer.py") and rule.duplicates == ()
    found = {"letter": "A", "pr": PR}
    monkeypatch.setattr(implement_answer, "decide_implement_answer", lambda *a, **k: found)
    gw = not_answer("draft-events-unreadable")  # a candidate the real rule rejects
    assert "summary-before-unblock" not in entry(read(gw, capsys))["reasons"]
    assert reasons(planned(gw)) == {STORY: "decision"}
    monkeypatch.setattr(implement_answer, "decide_implement_answer", lambda *a, **k: None)
    gw = story(Gateway())  # an answer the replaced rule rejects
    assert "summary-before-unblock" in entry(read(gw, capsys))["reasons"]
    assert reasons(planned(gw)) == {}


# ── AC 4: answer, continued session, Ready for review ────────────────────────


def board(facts: dict[str, Any], gw: Gateway) -> str:
    pr = gw.prs[0]
    return derive_status({"type": "story", "state": "open", "refined": facts["refined"], "ready": facts["ready"],
                          "stale": facts["stale"], "parent_open_epic": True, "spec_merged": True,
                          "prs": [{"number": PR, "draft": pr["draft"], "gates_pass": False}]})[0]  # fmt: skip


def test_ac4_sequence_answer_continued_session_ready_for_review(capsys):
    gw = story(Gateway())
    before = read(gw, capsys)
    assert resume_gate(STORY, facts=before, read_facts=True)["allowed"]
    assert reasons(planned(gw)) == {STORY: "decision"}
    decision = choose_next(before, in_implementation=[STORY], limits=LIMITS, in_flight=[])
    assert not (decision.action and decision.action["kind"] == "refine" and decision.action["issue"] == STORY)
    # The continued session marks the PR Ready for review and the dispatcher writes its attempt marker.
    gw.prs[0]["draft"], gw.events = False, READY
    gw.comment(STORY, continue_attempt_marker(PR, HEAD), login=BOT, kind="Bot")
    after = read(gw, capsys)
    facts = entry(after)
    assert "summary-before-unblock" not in facts["reasons"] and facts["refined"]
    assert resume_gate(STORY, facts=after, read_facts=True)["allowed"]
    assert board(facts, gw) == "In review"
    decision = choose_next(after, in_implementation=[], limits=LIMITS, in_flight=[STORY])
    assert not (decision.action and decision.action["kind"] == "refine" and decision.action["issue"] == STORY)


# ── AC 6: the Codex worker's lists ───────────────────────────────────────────


def test_ac6_the_codex_worker_lists_put_the_answered_story_in_implementation(capsys):
    gw = story(Gateway())
    env = {"DECISION_BLOCKER_PO_LOGIN": PO, "CODEX_BOOKKEEPING_LOGIN": BK}
    assert in_flight_lists(gw, read(gw, capsys), env) == {"in_implementation": [STORY], "in_flight": []}  # type: ignore[arg-type]
    plain = story(Gateway(), reply="Thanks\n\n/unblock")
    assert in_flight_lists(plain, read(plain, capsys), env) == {"in_implementation": [], "in_flight": [STORY]}  # type: ignore[arg-type]
