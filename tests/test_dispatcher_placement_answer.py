"""A ``## Placement answer`` by the automation account lifts a catch-all sort blocker (issue #1177, Feature #1162 → F18.6).

``decide_open_blocker`` over the fixtures of AC 1 to AC 4, ``hpw dispatcher facts read`` and the scheduler's refine gate
over one issue's comments (AC 5), and ``notify.latest_decision_blocker`` over the same comments. The answer is the text
``placement._answer_text`` writes (#1170); the blockers are those of ``tests/test_dispatcher_placement.py``.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from headless_pr_workflow.catch_all import CATCH_ALL_FEATURE
from headless_pr_workflow.dispatcher import cli, notify
from headless_pr_workflow.dispatcher.facts import _Facts
from headless_pr_workflow.dispatcher.placement import _answer_text
from headless_pr_workflow.dispatcher.scheduler import refine_after_unblock_gate
from headless_pr_workflow.dispatcher.session_blocker import decide_open_blocker, placement_answers
from headless_pr_workflow.dispatcher.write import APP_LOGIN

from tests.test_dispatcher_facts_block import FakeGateway, spec_line, story_body, summary
from tests.test_dispatcher_placement import B1148, PO

ISSUE = 1148
REPLY_ID = 8123456789
REPLY_URL = f"https://github.com/LauraMardones/headless-pr-workflow/issues/{CATCH_ALL_FEATURE}#issuecomment-{REPLY_ID}"
BLOCKED_AT = "2026-12-31T13:06:54Z"
ANSWERED_AT = "2027-01-04T09:30:00Z"
APP = {"login": APP_LOGIN, "type": "Bot"}
ANSWER = _answer_text(REPLY_ID, REPLY_URL, PO, ISSUE, f"#{ISSUE}: Decision c", "c")
_ids = iter(range(50_000, 10**6))


def comment(body: str, at: str, *, user: dict | None = None, assoc: str = "NONE") -> dict[str, Any]:
    n = next(_ids)
    return {"id": n, "user": user or APP, "author_association": assoc, "created_at": at, "body": body,
            "html_url": f"https://github.com/o/r/issues/{ISSUE}#issuecomment-{n}"}  # fmt: skip


def facts() -> _Facts:
    return _Facts(None, {"DECISION_BLOCKER_PO_LOGIN": PO})  # type: ignore[arg-type]  # trust needs no gateway


def decide(*comments: dict[str, Any]) -> dict[str, Any] | None:
    return decide_open_blocker(facts(), list(comments), types=("decision",))


def blocker(body: str = B1148, at: str = BLOCKED_AT) -> dict[str, Any]:
    return comment(body, at)


def answer(body: str = ANSWER, at: str = ANSWERED_AT, **kw: Any) -> dict[str, Any]:
    return comment(body, at, **kw)


# ── AC 1: the automation's answer lifts; one missing condition keeps it open ─


def test_the_automation_answer_lifts_the_sort_blocker():
    sort = blocker()
    assert decide(sort) is not None
    assert decide(sort, answer()) is None
    assert placement_answers([sort, answer()], sort)[0]["created_at"] == ANSWERED_AT


MISSING = {
    "heading": ANSWER.replace("## Placement answer\n", ""),
    "heading as prose": ANSWER.replace("## Placement answer\n", "See ## Placement answer\n"),
    "marker": ANSWER.replace(f"<!-- hpw:placement-answer reply={REPLY_ID} issue={ISSUE} -->\n", ""),
    "marker of another prefix": ANSWER.replace("hpw:placement-answer", "hpw:placement-ack"),
    "reply line": ANSWER.replace(f"Reply: {REPLY_URL}\n", ""),
    "reply on another issue": ANSWER.replace(f"/issues/{CATCH_ALL_FEATURE}#", f"/issues/{CATCH_ALL_FEATURE + 1}#"),
    "reply on the issue itself": ANSWER.replace(f"/issues/{CATCH_ALL_FEATURE}#", f"/issues/{ISSUE}#"),
    "reply to another comment": ANSWER.replace(f"#issuecomment-{REPLY_ID}", f"#issuecomment-{REPLY_ID + 1}"),
    "reply that is no comment link": ANSWER.replace(f"#issuecomment-{REPLY_ID}", ""),
    "decision line": ANSWER.replace("Decision c\n", ""),
    "decision line with no letter": ANSWER.replace("Decision c\n", "Decision\n"),
}


@pytest.mark.parametrize("missing", list(MISSING), ids=list(MISSING))
def test_an_answer_that_lacks_one_condition_lifts_nothing(missing):
    sort = blocker()
    assert decide(sort, answer(MISSING[missing])) is not None


def test_an_answer_at_the_blockers_own_time_lifts_nothing():
    assert decide(blocker(), answer(at=BLOCKED_AT)) is not None


# ── AC 2: only the automation account lifts ──────────────────────────────────


COPIES = {
    "the PO": ({"login": PO, "type": "User"}, "OWNER"),
    "an owner": ({"login": "owner2", "type": "User"}, "OWNER"),
    "a member": ({"login": "member", "type": "User"}, "MEMBER"),
    "a collaborator": ({"login": "collab", "type": "User"}, "COLLABORATOR"),
    "another bot": ({"login": "github-actions[bot]", "type": "Bot"}, "NONE"),
    "the App's name without [bot]": ({"login": "hpw-automation", "type": "User"}, "NONE"),
}


@pytest.mark.parametrize("who", list(COPIES), ids=list(COPIES))
def test_the_same_answer_by_another_account_lifts_nothing(who):
    user, assoc = COPIES[who]
    copy = answer(user=user, assoc=assoc)
    assert facts().trusted(copy) or who == "the App's name without [bot]"  # trusted as a commenter, still no lift
    assert decide(blocker(), copy) is not None


def test_a_po_unblock_keeps_lifting_the_sort_blocker():
    unblock = comment("Decision c\n/unblock", ANSWERED_AT, user={"login": PO, "type": "User"}, assoc="OWNER")
    assert decide(blocker(), unblock) is None


# ── AC 3: only a catch-all sort blocker lifts ────────────────────────────────


OTHER_BLOCKERS = {
    "ADR-009 refinement": B1148.replace("Tech Lead (catch-all sort)", "Tech Lead (/refine 1148)"),
    "/implement": B1148.replace("Tech Lead (catch-all sort)", "Claude Code (/implement 1148)"),
    "/review": B1148.replace("Tech Lead (catch-all sort)", "Claude Code (/review 1200)"),
    "another type": B1148.replace("Type: decision", "Type: external"),
}


@pytest.mark.parametrize("kind", list(OTHER_BLOCKERS), ids=list(OTHER_BLOCKERS))
def test_an_answer_after_a_blocker_that_is_no_sort_blocker_lifts_nothing(kind):
    other = blocker(OTHER_BLOCKERS[kind])
    comments = [other, answer()]
    assert decide_open_blocker(facts(), comments, types=None) is not None
    assert placement_answers(comments, other) == []


# ── AC 4: order ───────────────────────────────────────────────────────────────


def test_an_answer_older_than_the_blocker_lifts_nothing():
    assert decide(answer(at="2026-12-30T00:00:00Z"), blocker()) is not None


def test_a_new_sort_blocker_after_an_answer_is_open():
    newer = blocker(at="2027-01-05T00:00:00Z")
    found = decide(blocker(), answer(), newer)
    assert found is not None and found["created_at"] == "2027-01-05T00:00:00Z"


# ── AC 5: the state and the time agree in every reader ───────────────────────


@pytest.fixture
def gw(monkeypatch):
    monkeypatch.setenv("DECISION_BLOCKER_PO_LOGIN", PO)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    g = FakeGateway()
    g.add_issue(10, ["type:epic", "prio:P1"], spec_line())
    return g


def read_entry(capsys, gateway, number: int) -> dict[str, Any]:
    assert cli.main(["facts", "read", "--repo", "o/r"], gateway_factory=lambda repo: gateway) == 0
    return next(i for i in json.loads(capsys.readouterr().out)["issues"] if i["number"] == number)


def sorted_issue(gw, number: int, *, login: str = APP_LOGIN, kind: str = "Bot", assoc: str = "NONE") -> None:
    gw.add_issue(number, ["type:task"], story_body(feature=CATCH_ALL_FEATURE))
    gw.comment(number, summary())
    gw.comment(number, B1148, login=APP_LOGIN, kind="Bot")
    gw.comment(number, ANSWER, login=login, kind=kind, assoc=assoc)


def test_facts_report_the_blocker_unblocked_at_the_answer_and_the_scheduler_resumes_the_refinement(gw, capsys):
    sorted_issue(gw, 30)
    answered_at = gw.comments[30][-1]["created_at"]

    entry = read_entry(capsys, gw, 30)

    assert entry["decision_blocker"]["state"] == "unblocked"
    assert entry["decision_blocker"]["unblocked_at"] == answered_at
    assert "open-decision-blocker" not in entry["reasons"] and "summary-before-unblock" in entry["reasons"]
    assert refine_after_unblock_gate(entry) == "unblocked"


@pytest.mark.parametrize("login,kind,assoc", [(PO, "User", "OWNER"), ("github-actions[bot]", "Bot", "NONE"),
                                              ("member", "User", "MEMBER")])  # fmt: skip
def test_facts_keep_the_blocker_open_for_a_copy_by_another_account(gw, capsys, login, kind, assoc):
    sorted_issue(gw, 31, login=login, kind=kind, assoc=assoc)

    entry = read_entry(capsys, gw, 31)

    assert (entry["decision_blocker"]["state"], entry["decision_blocker"]["unblocked_at"]) == ("open", None)
    assert "open-decision-blocker" in entry["reasons"] and refine_after_unblock_gate(entry) is None


def test_notify_reports_the_blocker_unblocked_at_the_answer_and_no_event_is_due():
    comments = [blocker(), answer()]
    latest = notify.latest_decision_blocker(comments, PO)
    assert latest is not None and (latest["unblocked"], latest["unblocked_at"]) == (True, ANSWERED_AT)
    assert notify.decision_blocker_due(comments, "open", PO) is None


def test_notify_keeps_the_blocker_open_for_a_copy_by_the_po():
    comments = [blocker(), answer(user={"login": PO, "type": "User"}, assoc="OWNER")]
    latest = notify.latest_decision_blocker(comments, PO)
    assert latest is not None and (latest["unblocked"], latest["unblocked_at"]) == (False, "")
    assert notify.decision_blocker_due(comments, "open", PO) is not None


def test_facts_and_notify_take_the_same_time_for_an_answer_and_a_later_po_unblock():
    later = comment("/unblock", "2027-01-06T00:00:00Z", user={"login": PO, "type": "User"}, assoc="OWNER")
    comments = [blocker(), answer(), later]
    assert facts().decision_blocker(comments)["unblocked_at"] == "2027-01-06T00:00:00Z"
    assert notify.latest_decision_blocker(comments, PO)["unblocked_at"] == "2027-01-06T00:00:00Z"
