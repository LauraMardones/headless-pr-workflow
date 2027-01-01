"""The urgency re-check of a waiting weekly placement question (issue #1173, Feature #1162 → F18.3, spec #530 E14).

The ``urgency_recheck`` fact of ``hpw dispatcher facts read``, the scheduler's sort step with reason ``urgency-recheck``,
the re-check mode of ``/catch-all-sort``, the ``decision_blocker`` event of an escalation in ``notify`` and the escalated
row's absence from the next weekly list (``placement.plan``).
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from headless_pr_workflow.catch_all import CATCH_ALL_FEATURE
from headless_pr_workflow.dispatcher import cli, placement
from headless_pr_workflow.dispatcher.notify import decision_blocker_result
from headless_pr_workflow.dispatcher.scheduler import choose_next

from tests.test_dispatcher_catch_all_sort import busy_board, catch_all
from tests.test_dispatcher_facts_block import PO, FakeGateway, spec_line, story_body
from tests.test_dispatcher_scheduler import LIMITS, OPEN, chosen, decide, facts, skips

ROOT = Path(__file__).resolve().parent.parent
BOT = "hpw-automation[bot]"
CONDITIONS = ("security", "data-loss", "outage", "work-in-progress")


def weekly_blocker(number: int, delivery: str = "weekly list", declared_by: str = "claude-code (/catch-all-sort)") -> str:
    return (f"## Blocked Declaration\nType: decision\nBlocks: #{number}\nQuestion: Which home takes #{number}?\nOptions:\n"
            f"a) Epic #418.\nb) A new Epic.\nc) Close #{number} as not planned.\nRecommendation: a\n"
            f"Delivery: {delivery}\nDeclared by: {declared_by}\n"
            f"Next step a: run `/spec 418` in Claude Code or Codex; then the next `/refine {number}` resumes.\n"
            f"Next step b: run `/spec \"x\" {number}` in Claude Code or Codex; then the PO replies.\n"
            f"Next step c: reply `/unblock` on #{number} on GitHub; then the issue is closed.\n")  # fmt: skip


def escalation(condition: str = "security") -> str:
    return f"## Placement escalation\n\nDelivery: immediate — {condition}: the new comment reports a leaked token.\n"


ROUTINE = "Urgency check: routine — the new comment adds a reproduction, no urgent condition.\n"


# ── AC 1 and AC 2: the urgency_recheck fact ───────────────────────────────────


@pytest.fixture
def gw(monkeypatch):
    monkeypatch.setenv("DECISION_BLOCKER_PO_LOGIN", PO)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    g = FakeGateway()
    g.add_issue(10, ["type:epic", "prio:P1"], spec_line())
    return g


def read(capsys, gateway) -> dict[int, object]:
    assert cli.main(["facts", "read", "--repo", "o/r"], gateway_factory=lambda repo: gateway) == 0
    return {i["number"]: i["urgency_recheck"] for i in json.loads(capsys.readouterr().out)["issues"]}


def waiting(gw, number: int, *, feature: int = CATCH_ALL_FEATURE, blocker: str | None = None) -> None:
    gw.add_issue(number, ["type:task"], story_body(feature=feature))
    gw.comment(number, blocker or weekly_blocker(number), login=BOT, kind="Bot")


def comment_at(gw, number: int, index: int = -1) -> dict:
    return gw.list_comments(number)[index]


def test_ac1_a_trusted_comment_after_the_blocker_sets_the_fact(gw, capsys):
    waiting(gw, 40)
    gw.comment(40, "The token is live in the log.", login="someone", assoc="COLLABORATOR")
    newest = comment_at(gw, 40)

    assert read(capsys, gw)[40] == {"comment": newest["html_url"], "created_at": newest["created_at"]}


@pytest.mark.parametrize("name, later", [
    ("no comment after the blocker", []),
    ("an untrusted account", [("The token is live.", "outsider", "NONE", "User")]),
    ("an escalation", [(escalation(), BOT, "NONE", "Bot")]),
    ("a placement answer", [(f"{placement.ANSWER_HEADING}\n\nReply: https://x\nDecision a\n", BOT, "NONE", "Bot")]),
    ("a list comment", [(f"<!-- {placement.LIST_MARKER_PREFIX} week=2027-W01 issues=40 -->\n## Placement questions", BOT, "NONE", "Bot")]),
    ("an acknowledgement", [(f"<!-- {placement.ACK_MARKER_PREFIX} reply=7 -->\nRead the reply once.", BOT, "NONE", "Bot")]),
    ("a routine record", [(ROUTINE, BOT, "NONE", "Bot")]),
    ("a session summary", [("## Session Summary\nCommand: refine\nIssue / PR: #40", BOT, "NONE", "Bot")]),
    ("a PO answer", [("Decision a\n\n/unblock", PO, "NONE", "User")]),
    ("a lifted blocker", [("The token is live.", "someone", "MEMBER", "User"), ("Decision c\n/unblock", PO, "NONE", "User")]),
])  # fmt: skip
def test_ac1_comments_that_do_not_count_leave_the_fact_null(gw, capsys, name, later):
    waiting(gw, 40)
    for body, login, assoc, kind in later:
        gw.comment(40, body, login=login, assoc=assoc, kind=kind)

    assert read(capsys, gw)[40] is None, name


def test_ac1_a_comment_before_the_blocker_does_not_count(gw, capsys):
    gw.add_issue(40, ["type:task"], story_body(feature=CATCH_ALL_FEATURE))
    gw.comment(40, "The token is live.", login="someone", assoc="OWNER")
    gw.comment(40, weekly_blocker(40), login=BOT, kind="Bot")

    assert read(capsys, gw)[40] is None


@pytest.mark.parametrize("name, blocker, feature", [
    ("not a sort blocker", weekly_blocker(40, declared_by="claude-code (/implement 40)"), CATCH_ALL_FEATURE),
    ("an immediate blocker", weekly_blocker(40, delivery="immediate — outage: the poll is down."), CATCH_ALL_FEATURE),
    ("another Feature", weekly_blocker(40), 20),
])  # fmt: skip
def test_ac1_other_blockers_and_issues_have_no_fact(gw, capsys, name, blocker, feature):
    waiting(gw, 40, feature=feature, blocker=blocker)
    gw.comment(40, "The token is live.", login="someone", assoc="OWNER")

    assert read(capsys, gw)[40] is None, name


def issue_record(comments: list[dict], *, state: str = "open") -> dict:
    return {"number": 40, "title": "T40", "state": state, "html_url": "https://x/40",
            "body": story_body(feature=CATCH_ALL_FEATURE), "comments": comments}  # fmt: skip


def c(body: str, at: str, *, login: str = BOT, kind: str = "Bot", assoc: str = "NONE") -> dict:
    return {"user": {"login": login, "type": kind}, "author_association": assoc, "body": body, "created_at": at,
            "html_url": f"https://x/40#{at}", "id": int(re.sub(r"\D", "", at)[-6:])}  # fmt: skip


def owner(body: str, at: str) -> dict:
    return c(body, at, login="someone", kind="User", assoc="OWNER")


def test_ac1_a_closed_issue_has_no_fact():
    comments = [c(weekly_blocker(40), "2027-01-01T10:00:00Z"), owner("The token is live.", "2027-01-01T11:00:00Z")]

    assert placement.urgency_recheck(issue_record(comments), po_login=PO) is not None
    assert placement.urgency_recheck(issue_record(comments, state="closed"), po_login=PO) is None


def test_ac2_the_recheck_runs_once_per_counting_comment():
    blocker = c(weekly_blocker(40), "2027-01-01T10:00:00Z")
    first, second = owner("A log line.", "2027-01-01T11:00:00Z"), owner("Another.", "2027-01-01T11:30:00Z")
    routine = c(ROUTINE, "2027-01-01T12:00:00Z")
    later = owner("Now production is down.", "2027-01-01T13:00:00Z")

    def fact(*comments):
        return placement.urgency_recheck(issue_record([blocker, *comments]), po_login=PO)

    assert fact(first, second) == {"comment": second["html_url"], "created_at": second["created_at"]}  # two comments, one re-check
    assert fact(first, second) == fact(first, second)  # a repeated run asks the same
    assert fact(first, second, routine) is None
    assert fact(first, second, routine, later) == {"comment": later["html_url"], "created_at": later["created_at"]}
    escalated = c(escalation("outage"), "2027-01-01T14:00:00Z")
    assert fact(first, second, routine, later, escalated) is None
    assert placement.waiting_rows([issue_record([blocker, first, escalated])], po_login=PO) == []


# ── AC 3: the scheduler ───────────────────────────────────────────────────────

RECHECK = {"comment": "https://x/40#1", "created_at": "2027-01-01T11:00:00Z"}


def waiting_row(number: int, *, recheck: dict | None = RECHECK) -> dict:
    entry = catch_all(number, unsorted=False)
    entry.update(urgency_recheck=recheck, decision_blocker=OPEN, reasons=["open-decision-blocker"])
    return entry


def test_ac3_the_recheck_is_chosen_ahead_of_every_refinement():
    decision = decide(*busy_board(waiting_row(41)), flight=[23])

    assert chosen(decision) == ("sort", 41, 1, "urgency-recheck")
    assert decision.action["type"] == "task"
    assert decision.result == "sort"


def test_ac3_unsorted_issues_go_first_then_the_lowest_row():
    decision = decide(*busy_board(waiting_row(42), waiting_row(41), catch_all(45)))
    assert chosen(decision) == ("sort", 45, 1, "unsorted")

    decision = decide(*busy_board(waiting_row(42), waiting_row(41)))
    assert chosen(decision) == ("sort", 41, 1, "urgency-recheck")


@pytest.mark.parametrize("blocker", ["other_blocker", "dependency_blocker"])
def test_ac3_an_open_blocker_of_another_type_holds_the_row(blocker):
    held = waiting_row(41)
    held[blocker] = OPEN
    decision = decide(*busy_board(held, waiting_row(42)))

    assert skips(decision)[41] == "sort-held: open blocker"
    assert chosen(decision) == ("sort", 42, 1, "urgency-recheck")


def test_ac3_exclude_and_unreadable_facts_hold_the_row():
    unreadable = waiting_row(41)
    unreadable["reasons"] = ["unreadable: comments"]
    epics, issues = busy_board(unreadable, waiting_row(42), waiting_row(43))

    decision = choose_next(facts(epics, issues), in_implementation=[], limits=LIMITS, exclude=[42])

    assert skips(decision)[41] == "unreadable: comments"
    assert skips(decision)[42] == "excluded"
    assert chosen(decision) == ("sort", 43, 1, "urgency-recheck")


def test_ac3_a_waiting_row_without_the_fact_is_never_a_sort_candidate():
    epics = [{**busy_board()[0][1]}]
    issues = [issue for issue in busy_board()[1] if issue["number"] == CATCH_ALL_FEATURE] + [waiting_row(41, recheck=None)]
    decision = decide(epics, issues)

    assert decision.action is None or decision.action["kind"] != "sort"
    assert skips(decision)[41] == "open-decision-blocker"


def test_ac3_docs_name_the_reason_word_and_the_fact():
    scheduler_doc = (ROOT / "docs/commands/dispatcher-scheduler.md").read_text(encoding="utf-8")
    facts_doc = (ROOT / "docs/commands/dispatcher-facts.md").read_text(encoding="utf-8")

    assert "`urgency-recheck`" in scheduler_doc and "**Urgency re-check**" in scheduler_doc
    assert "**`urgency_recheck`**" in facts_doc and "`urgency_recheck`, `reasons`" in facts_doc


# ── AC 4: the re-check mode of /catch-all-sort ────────────────────────────────

TEXTS = {
    "command": ROOT / ".claude/commands/catch-all-sort.md",
    "pipeline": ROOT / "docs/REFINEMENT-PIPELINE.md",
}


@pytest.mark.parametrize("name", sorted(TEXTS))
def test_ac4_both_texts_state_the_recheck_mode(name):
    text = " ".join(TEXTS[name].read_text(encoding="utf-8").split())

    assert "## Placement escalation" in text
    assert "`Delivery: immediate — <security | data-loss | outage | work-in-progress>:" in text
    assert "`Urgency check: routine — <" in text
    for condition in CONDITIONS:
        assert f"`{condition}`" in text, condition
    assert "a doubt is routine" in text.lower()
    assert "exactly one comment" in text
    assert re.search(r"no body change, no sort entry, no label and no Session Summary", text)


# ── AC 5: notify ──────────────────────────────────────────────────────────────

BLOCKER = c(weekly_blocker(40), "2027-01-01T10:00:00Z")


def event(comments: list[dict], mode: str) -> dict:
    return decision_blocker_result(comments, mode, PO).to_dict()


@pytest.mark.parametrize("mode", ["scan", "open"])
@pytest.mark.parametrize("condition", CONDITIONS)
def test_ac5_an_escalation_makes_the_blocker_due_once(mode, condition):
    escalated = c(escalation(condition), "2027-01-01T12:00:00Z")
    comments = [BLOCKER, owner("A leaked token.", "2027-01-01T11:00:00Z"), escalated]

    first = event(comments, mode)
    assert first["event"] == "decision_blocker"
    assert first["since"] == escalated["created_at"]
    assert first["body"] == BLOCKER["body"]
    assert event(comments, mode)["since"] == first["since"]  # the same since on every call: sent once
    assert event([*comments, c(escalation(condition), "2027-01-01T13:00:00Z")], mode)["since"] == first["since"]


@pytest.mark.parametrize("mode", ["scan", "open"])
@pytest.mark.parametrize("name, comments", [
    ("a routine record", [BLOCKER, c(ROUTINE, "2027-01-01T12:00:00Z")]),
    ("an untrusted escalation", [BLOCKER, c(escalation(), "2027-01-01T12:00:00Z", login="outsider", kind="User")]),
    ("an escalation before the blocker", [c(escalation(), "2027-01-01T09:00:00Z"), BLOCKER]),
    ("an escalation after a lift", [BLOCKER, c("Decision c\n/unblock", "2027-01-01T11:00:00Z", login=PO, kind="User"),
                                    c(escalation(), "2027-01-01T12:00:00Z")]),
    ("no escalation", [BLOCKER, owner("A log line.", "2027-01-01T11:00:00Z")]),
])  # fmt: skip
def test_ac5_no_event_without_a_valid_escalation(mode, name, comments):
    assert event(comments, mode)["event"] is None, name


@pytest.mark.parametrize("module", ["notify.py", "facts.py"])
def test_ac5_notify_and_facts_define_no_pattern_of_their_own(module):
    text = (ROOT / "src/headless_pr_workflow/dispatcher" / module).read_text(encoding="utf-8")
    patterns = re.findall(r"re\.(?:compile|search|match|fullmatch|findall|finditer)\((.*)", text)

    for word in ("Delivery", "Declared by", "escalation", "Placement", "Urgency check"):
        assert not [p for p in patterns if word.lower() in p.lower()], (module, word)
    assert ("escalation_due" in text) if module == "notify.py" else ("urgency_recheck" in text)


# ── AC 6: the escalated row leaves every later list ───────────────────────────

MONDAY = datetime(2027, 1, 4, 7, tzinfo=timezone.utc)


def test_ac6_an_escalated_row_is_in_no_later_list():
    def record(number: int, *extra: dict) -> dict:
        blocker = {**c(weekly_blocker(number), "2027-01-01T10:00:00Z"), "html_url": f"https://x/{number}#b"}
        return {**issue_record([blocker, *extra]), "number": number, "title": f"T{number}", "html_url": f"https://x/{number}"}

    escalated = record(40, owner("Production is down.", "2027-01-01T11:00:00Z"), c(escalation("outage"), "2027-01-01T12:00:00Z"))
    other = record(41)

    result = placement.plan(MONDAY, [escalated, other], [], po_login=PO)
    assert [row.issue for row in result["rows"]] == [41]
    assert "#40" not in result["list"] and "#41" in result["list"]

    alone = placement.plan(MONDAY, [escalated], [], po_login=PO)
    assert alone["rows"] == [] and alone["list"] == ""
