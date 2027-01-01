"""The weekly placement rule (#1170, Feature #1162, Epic #530 E14): waiting rows, due, list text, replies and record texts.

The blockers are the text of #1146, #1147 and #1148 as of 2027-01-01 (the Proposals sections shortened), stored as strings
because the issues change. Every "now" is an argument; no test reads the clock, a file of the rule or the network.
"""

from __future__ import annotations

import ast
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

from headless_pr_workflow.dispatcher import placement as p

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "src/headless_pr_workflow/dispatcher/placement.py"
RULE = ROOT / "src/headless_pr_workflow/dispatcher/session_blocker.py"  # the one wired caller: the lift of #1177
PO = "LauraMardones"
BOT = {"login": "hpw-automation[bot]", "type": "Bot"}
PO_USER = {"login": PO, "type": "User"}

B1146 = """## Blocked Declaration
Type: decision
Blocks: #1146
Feature: #538 Feature: Catch-all: work found outside an Epic's scope
Epic: #530 Epic: Standing catch-all: maintenance and out-of-scope findings
Found under: #306 Epic: Tech Lead: from spec merge to ready stories without the PO
Question: The finding changes how specs, refinement and the templates describe criteria (described behaviour). That fails the general line of spec #530; it is not allowed maintenance (M5/M7). Which home takes it? #306, where it was found, is closed and cannot be a home.
Options:
a) Epic #418 (merged spec): Feature "One verdict per independently verifiable criterion" with the draft criteria below.
b) A new Epic "Criteria that give each outcome its own verdict", with the goal paragraph below.
c) Close #1146 as not planned.
Recommendation: a
Effect on Epic: #306 Epic: Tech Lead: from spec merge to ready stories without the PO
a) #306's goal is unchanged; #306 is closed and its closure does not wait for this.
b) #306's goal is unchanged; #306 is closed and its closure does not wait for this.
c) #306's goal is unchanged; #306 is closed and its closure does not wait for this.
Next step a: run `/spec 418` in Claude Code or Codex; then the PO merges the spec PR and the next `/refine 1146` resumes.
Next step b: run `/spec "Criteria that give each outcome its own verdict" 1146` in Claude Code or Codex; then the PO replies `Home: #<epic>` with `/unblock` on #1146.
Next step c: reply `/unblock` on #1146 on GitHub; then the resumed `/refine 1146` closes the issue as not planned.

Proposals (not scope): the draft criteria and the goal paragraph are proposals.
a) Draft criteria for Feature "One verdict per independently verifiable criterion" under #418:
- A new or changed criterion that joins outcomes which can pass or fail separately is split.
"""
B1147 = """## Blocked Declaration
Type: decision
Blocks: #1147
Feature: #538 Feature: Catch-all: work found outside an Epic's scope
Epic: #530 Epic: Standing catch-all: maintenance and out-of-scope findings
Found under: #306 Epic: Tech Lead: from spec merge to ready stories without the PO
Question: The finding changes how specs and refinement describe acceptance criteria (setup, pass condition, evidence source, missing-event rule). That is a change to described behaviour and fails the general line of spec #530; it is not allowed maintenance (M5/M7). Which home takes it? #306, where it was found, is closed and cannot be a home.
Options:
a) Epic #617 (merged spec; its scope covers the spec template, the Definition of Ready and the refinement lenses): Feature "Evidence for each acceptance criterion" with the draft criteria below.
b) A new Epic "Evidence for each acceptance criterion", with the goal paragraph below.
c) Close #1147 as not planned.
Recommendation: a
Effect on Epic: #306 Epic: Tech Lead: from spec merge to ready stories without the PO
a) #306's goal is unchanged; #306 is closed and its closure does not wait for this.
Next step a: run `/spec 617` in Claude Code or Codex; then the PO merges the spec PR and the next `/refine 1147` resumes.
Next step b: run `/spec "Evidence for each acceptance criterion" 1147` in Claude Code or Codex; then the PO replies `Home: #<epic>` with `/unblock` on #1147.
Next step c: reply `/unblock` on #1147 on GitHub; then the resumed `/refine 1147` closes the issue as not planned.

## Session Summary
Command: catch-all-sort
Issue / PR: #1147
Catch-all sort: decision general-line
"""
B1148 = """## Blocked Declaration
Type: decision
Checked: docs/PROJECT-STATUS.md, docs/decisions/ADR-*.md; no existing decision found
Question: Where does the repository-wide review and rewrite of acceptance criteria across open issues belong, given that it is not allowed maintenance?
Options:
a) Open Epic #418 (Fewer review rounds and reliable tests) — Feature "Review open criteria for one result and usable evidence"; needs a `/spec 418` change.
b) A new Epic "Acceptance criteria quality across open issues" — needs `/spec` with a working title.
c) Close the issue as not planned — the rules from #1146 and #1147 would then be applied only as each issue is refined.
Recommendation: b) No open Epic's spec names acceptance-criteria review as its area, so the finding needs its own Epic.
Effect on Epic: #306 Epic: Tech Lead: from spec merge to ready stories without the PO
a) No change to the goal of #306; #306 is already closed and stays closed, and its history is not edited.
Declared by: Tech Lead (catch-all sort)
Blocks: #1148 — Task: Review and update acceptance criteria across open issues
Feature: #538 Feature: Catch-all: work found outside an Epic's scope
Unblocked when: the PO replies on #1148 with `Decision a`, `Decision b` (then `Home: #<epic>`) or `Decision c`, and a line `/unblock`.
Next step a: run `/spec 418` in Claude Code or Codex; then the PO merges the spec PR and the next `/refine 1148` resumes.
Next step b: run `/spec "Acceptance criteria review across open issues" 1148` in Claude Code or Codex; then the PO replies `Home: #<epic>` with `/unblock` on #1148.
Next step c: reply `/unblock` on #1148 on GitHub; then the dispatcher's next run starts `/refine 1148` and closes the issue as not planned.
"""
BODY = "Parent epic: #530 Epic\nFeature group: #538 Feature: Catch-all\n\n## Goal\nx\n"
T = {1146: "2026-12-31T12:51:44Z", 1147: "2026-12-31T13:01:02Z", 1148: "2026-12-31T13:06:54Z"}
SORT_TITLES = {1146: "Story: Give each independently verifiable outcome its own acceptance criterion",
               1147: "Story: Specify usable evidence for each acceptance criterion before work starts",
               1148: "Task: Review and update acceptance criteria across open issues"}  # fmt: skip
_ids = iter(range(9000, 10**6))


def comment(body: str, at: str, *, user: dict | None = None, assoc: str = "CONTRIBUTOR", id_: int | None = None, url: str | None = None):
    n = id_ or next(_ids)
    return {"id": n, "user": user or BOT, "author_association": assoc, "created_at": at, "body": body,
            "html_url": url or f"https://github.com/o/r/issues/1#issuecomment-{n}"}  # fmt: skip


def issue(number: int, blocker: str, **over):
    base = {"number": number, "title": SORT_TITLES[number], "state": "open", "body": BODY,
            "html_url": f"https://github.com/o/r/issues/{number}",
            "comments": [comment(blocker, T[number])]}  # fmt: skip
    return {**base, **over}


def three():
    return [issue(1146, B1146), issue(1147, B1147), issue(1148, B1148)]


def at(y, mo, d, h=0, mi=0, s=0):
    return datetime(y, mo, d, h, mi, s, tzinfo=timezone.utc)


def rows(issues):
    return p.waiting_rows(issues, po_login=PO)


def list_comment(week: str, numbers: str, when: str, *, user=BOT):
    return comment(f"<!-- hpw:placement-list week={week} issues={numbers} -->\nrows", when, user=user)


def po_reply(body: str, when: str, **kw):
    return comment(body, when, user=PO_USER, assoc="OWNER", **kw)


# ── AC 1: waiting rows ───────────────────────────────────────────────────────


def test_three_fixture_blockers_are_waiting_oldest_first():
    assert [r.issue for r in rows(list(reversed(three())))] == [1146, 1147, 1148]


def test_a_blocker_without_delivery_line_and_with_weekly_list_wait():
    weekly = B1146.replace("Recommendation: a\n", "Recommendation: a\nDelivery: weekly list\n")
    assert [r.issue for r in rows([issue(1146, weekly)])] == [1146]
    assert [r.issue for r in rows([issue(1146, B1146)])] == [1146]


@pytest.mark.parametrize("condition", ["security", "data-loss", "outage", "work-in-progress"])
def test_an_immediate_delivery_blocker_is_excluded(condition):
    immediate = B1146.replace("Recommendation: a\n", f"Recommendation: a\nDelivery: immediate — {condition}: a reason\n")
    assert rows([issue(1146, immediate)]) == []


def test_a_trusted_escalation_after_the_blocker_excludes_the_row():
    esc = "## Placement escalation\nDelivery: immediate — outage: the build is down\n"
    later = issue(1146, B1146)
    later["comments"].append(comment(esc, "2027-01-01T08:00:00Z"))
    assert rows([later]) == []


def test_an_escalation_by_an_untrusted_account_does_not_exclude_the_row():
    esc = "## Placement escalation\nDelivery: immediate — outage: the build is down\n"
    other = issue(1146, B1146)
    other["comments"].append(comment(esc, "2027-01-01T08:00:00Z", user={"login": "stranger", "type": "User"}, assoc="NONE"))
    assert [r.issue for r in rows([other])] == [1146]


def test_an_escalation_before_the_blocker_does_not_exclude_the_row():
    esc = "## Placement escalation\nDelivery: immediate — outage: the build is down\n"
    other = issue(1146, B1146)
    other["comments"].insert(0, comment(esc, "2026-12-30T08:00:00Z"))
    assert [r.issue for r in rows([other])] == [1146]


def test_a_lifted_blocker_is_not_a_row():
    lifted = issue(1146, B1146)
    lifted["comments"].append(po_reply("Decision a\n/unblock", "2027-01-01T08:00:00Z"))
    assert rows([lifted]) == []


def test_a_closed_issue_and_an_issue_of_another_feature_are_not_rows():
    assert rows([issue(1146, B1146, state="closed")]) == []
    assert rows([issue(1146, B1146, body="Parent epic: #530\nFeature group: #600 Feature: other\n")]) == []


@pytest.mark.parametrize("declared_by", ["Claude Code (/implement 1146)", "Tech Lead (/refine 1146)"])
def test_a_blocker_that_is_not_a_sort_blocker_is_not_a_row(declared_by):
    other = B1148.replace("Declared by: Tech Lead (catch-all sort)", f"Declared by: {declared_by}")
    assert rows([issue(1148, other)]) == []


def test_the_newest_open_blocker_decides_when_it_is_not_a_sort_blocker():
    refine = B1148.replace("Declared by: Tech Lead (catch-all sort)", "Declared by: Tech Lead (/refine 1146)")
    both = issue(1146, B1146)
    both["comments"].append(comment(refine, "2027-01-01T09:00:00Z"))
    assert rows([both]) == []


def test_a_non_decision_blocker_is_not_a_row():
    external = B1146.replace("Type: decision", "Type: external")
    assert rows([issue(1146, external)]) == []


def test_the_row_copies_the_blocker_lines_verbatim():
    row = rows([issue(1148, B1148)])[0]
    assert row.question.startswith("Question: Where does the repository-wide review")
    assert row.recommendation == "Recommendation: b) No open Epic's spec names acceptance-criteria review as its area, so the finding needs its own Epic."
    assert len(row.options) == 3 and row.options[0].startswith("a) Open Epic #418")
    assert sorted(row.next_steps) == ["a", "b", "c"]


# ── AC 2: due ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("now,week", [(at(2026, 12, 28, 6), "2026-W53"), (at(2027, 1, 3, 23, 59, 59), "2026-W53"),
                                      (at(2027, 1, 4, 6), "2027-W01"), (at(2026, 12, 27, 12), "2026-W52")])  # fmt: skip
def test_iso_week_at_the_year_boundary(now, week):
    assert p.iso_week(now) == week


def test_due_at_monday_six_and_not_a_second_before():
    waiting = rows(three())
    assert p.is_due(at(2027, 1, 4, 5, 59, 59), waiting, [])["due"] is False
    assert p.is_due(at(2027, 1, 4, 6, 0, 0), waiting, [])["due"] is True
    assert p.is_due(at(2027, 1, 4, 6, 0, 0), waiting, [])["week"] == "2027-W01"


def test_due_on_the_first_check_after_monday_including_the_week_end():
    waiting = rows(three())
    assert p.is_due(at(2027, 1, 6, 14), waiting, [])["due"] is True
    assert p.is_due(at(2027, 1, 3, 23, 59, 59), waiting, [])["week"] == "2026-W53"


def test_no_waiting_row_is_never_due():
    assert p.is_due(at(2027, 1, 4, 9), [], [])["due"] is False


def test_a_week_with_its_list_is_not_due_again_and_a_missing_list_is_due_at_the_next_check():
    waiting = rows(three())
    lists = p.list_comments([list_comment("2027-W01", "1146,1147,1148", "2027-01-04T06:05:00Z")], po_login=PO)
    assert p.is_due(at(2027, 1, 4, 6, 10), waiting, lists)["due"] is False
    assert p.is_due(at(2027, 1, 6, 6, 10), waiting, lists)["due"] is False
    other_week = p.list_comments([list_comment("2026-W53", "1146", "2026-12-28T06:05:00Z")], po_login=PO)
    assert p.is_due(at(2027, 1, 4, 6, 10), waiting, other_week)["due"] is True
    assert p.is_due(at(2027, 1, 4, 6, 20), waiting, [])["due"] is True


def test_a_list_marker_by_an_untrusted_account_is_not_a_list():
    stranger = list_comment("2027-W01", "1146", "2027-01-04T06:05:00Z", user={"login": "x", "type": "User"})
    stranger["author_association"] = "NONE"
    assert p.list_comments([stranger], po_login=PO) == []


# ── AC 3: list text ──────────────────────────────────────────────────────────


def test_list_text_has_marker_rows_oldest_first_and_verbatim_lines():
    waiting = rows(list(reversed(three())))
    text = p.list_text("2027-W01", waiting, [])
    assert text.startswith("<!-- hpw:placement-list week=2027-W01 issues=1146,1147,1148 -->\n")
    assert [text.index(f"### #{n} ") for n in (1146, 1147, 1148)] == sorted(text.index(f"### #{n} ") for n in (1146, 1147, 1148))
    for row in waiting:
        assert f"[{row.title}]({row.url})" in text
        assert row.question in text and row.recommendation in text
        for line in row.options + tuple(row.next_steps.values()):
            assert line in text
    assert text.count("Recommendation: a\n") == 2 and "Recommendation: b) No open Epic's spec" in text
    assert "Next step c: reply `/unblock` on #1147 on GitHub;" in text and "Next step a: run `/spec 418`" in text
    assert "First listed" not in text
    assert "#<n>: Decision <letter>" in text and "keeps waiting" in text and "no blanket approval" in text.lower()


def test_marker_issue_numbers_are_ascending_whatever_the_row_order():
    young = issue(1146, B1146)
    young["comments"][0]["created_at"] = "2027-01-01T01:00:00Z"
    waiting = rows([young, issue(1147, B1147)])
    assert [r.issue for r in waiting] == [1147, 1146]
    assert p.list_text("2027-W01", waiting, []).startswith("<!-- hpw:placement-list week=2027-W01 issues=1146,1147 -->")


def test_a_row_named_by_an_earlier_list_states_the_date_of_the_first_list():
    lists = p.list_comments([list_comment("2026-W53", "1146", "2026-12-28T06:05:00Z"),
                             list_comment("2027-W01", "1146,1147", "2027-01-04T06:05:00Z")], po_login=PO)  # fmt: skip
    text = p.list_text("2027-W02", rows(three()), lists)
    first, second, third = (text[text.index(f"### #{n} "):].split("\n\n")[0] for n in (1146, 1147, 1148))
    assert "First listed: 2026-12-28" in first
    assert "First listed: 2027-01-04" in second
    assert "First listed" not in third


# ── AC 4 and 5: replies ──────────────────────────────────────────────────────


def delivered(numbers="1146,1147,1148"):
    return list_comment("2027-W01", numbers, "2027-01-04T06:05:00Z")


def read(reply_body: str, *, extra=(), issues=None, user=None, numbers="1146,1147,1148"):
    reply = po_reply(reply_body, "2027-01-04T09:00:00Z", id_=777, url="https://github.com/o/r/issues/538#issuecomment-777")
    if user:
        reply.update(user=user, author_association="NONE")
    return p.read_replies(issues or three(), [delivered(numbers), reply, *extra], po_login=PO)


def test_a_reply_that_answers_two_of_three_applies_those_two_and_lists_no_third():
    (reply,) = read("#1146: Decision a\n#1148: Decision c")
    assert [(a["issue"], a["letter"]) for a in reply.applied] == [(1146, "a"), (1148, "c")]
    assert reply.pending == []
    assert "#1147" not in reply.ack


def test_a_blank_line_is_skipped_and_an_unblock_line_is_free_text():
    (reply,) = read("#1147: Decision b\n\n/unblock\n")
    assert [(a["issue"], a["letter"]) for a in reply.applied] == [(1147, "b")]
    assert [x["line"] for x in reply.pending] == ["/unblock"]


def test_two_different_letters_for_one_issue_are_pending_and_nothing_applies_to_it():
    (reply,) = read("#1146: Decision a\n#1146: Decision b\n#1147: Decision a")
    assert [(a["issue"], a["letter"]) for a in reply.applied] == [(1147, "a")]
    assert [(x["issue"], "more than one letter" in x["reason"]) for x in reply.pending] == [(1146, True)]


def test_the_same_letter_twice_plus_a_different_one_is_pending():
    (reply,) = read("#1146: Decision a\n#1146: Decision a\n#1146: Decision b")
    assert reply.applied == [] and reply.pending[0]["issue"] == 1146


def test_the_same_letter_twice_applies_once():
    (reply,) = read("#1146: Decision a\n#1146: Decision a")
    assert [(a["issue"], a["letter"]) for a in reply.applied] == [(1146, "a")]


def test_an_unknown_letter_is_pending_with_its_reason():
    (reply,) = read("#1146: Decision d")
    assert reply.applied == [] and "Next step d:" in reply.pending[0]["reason"]


def test_an_issue_that_is_not_in_a_list_is_pending():
    (reply,) = read("#1147: Decision a\n#999: Decision a", numbers="1146")
    assert reply.applied == []
    assert {x["issue"] for x in reply.pending} == {1147, 999}
    assert all("not a waiting row of a delivered list" in x["reason"] for x in reply.pending)


@pytest.mark.parametrize("text", ["all", "as recommended", "Decision a", "#1146 Decision a", "#1146: a", "approve all as recommended"])
def test_free_text_is_pending_and_applies_nothing(text):
    (reply,) = read(text)
    assert reply.applied == [] and reply.pending and reply.pending[0]["issue"] is None
    assert reply.pending[0]["line"] == text and "nothing applies" in reply.pending[0]["reason"]
    assert reply.answers == {}


def test_a_comment_by_another_account_is_no_reply_at_all():
    assert read("#1146: Decision a", user={"login": "stranger", "type": "User"}) == []
    assert read("#1146: Decision a", user={"login": "hpw-automation[bot]", "type": "Bot"}) == []


def test_an_empty_po_login_matches_no_reply():
    assert p.read_replies(three(), [delivered(), po_reply("#1146: Decision a", "2027-01-04T09:00:00Z", id_=1)], po_login="") == []


def test_a_reply_before_any_list_is_not_read():
    early = po_reply("#1146: Decision a", "2027-01-04T05:00:00Z", id_=1)
    assert p.read_replies(three(), [early, delivered()], po_login=PO) == []


def test_a_row_lifted_before_the_reply_is_not_waiting_at_the_reply():
    lifted = issue(1146, B1146)
    lifted["comments"].append(po_reply("/unblock", "2027-01-04T08:00:00Z", id_=5))
    (reply,) = read("#1146: Decision a", issues=[lifted])
    assert reply.applied == [] and "not a waiting row" in reply.pending[0]["reason"]


def test_a_blocker_declared_after_the_list_was_not_delivered_by_it():
    fresh = issue(1146, B1146)
    fresh["comments"][0]["created_at"] = "2027-01-04T08:00:00Z"
    (reply,) = read("#1146: Decision a", issues=[fresh])
    assert reply.applied == []


def test_an_unblock_line_in_the_same_reply_does_not_lift_the_row_it_answers():
    own = issue(1146, B1146)
    own["comments"].append(po_reply("Decision a\n/unblock", "2027-01-04T09:00:00Z", id_=6))
    (reply,) = read("#1146: Decision a\n/unblock", issues=[own])
    assert [a["issue"] for a in reply.applied] == [1146]


def test_the_po_login_comes_from_the_variable_with_the_default():
    assert p.po_login_of({"DECISION_BLOCKER_PO_LOGIN": " someone "}) == "someone"
    assert p.po_login_of({"DECISION_BLOCKER_PO_LOGIN": ""}) == "LauraMardones" == p.po_login_of({})


# ── AC 6: record texts ───────────────────────────────────────────────────────


def test_acknowledgement_and_answers_carry_their_markers_and_facts():
    (reply,) = read("#1146: Decision a\n#1147: Decision x\nall")
    assert reply.ack.startswith("<!-- hpw:placement-ack reply=777 -->\n")
    assert "- #1146: Decision a" in reply.ack and "- #1147: unknown letter `x`" in reply.ack and "- `all`: not a" in reply.ack
    assert list(reply.answers) == [1146]
    text = reply.answers[1146]
    assert text.startswith("<!-- hpw:placement-answer reply=777 issue=1146 -->\n## Placement answer\n")
    assert "https://github.com/o/r/issues/538#issuecomment-777" in text and f"@{PO}" in text
    assert "`#1146: Decision a`" in text and re.search(r"^Decision a$", text, re.M)


def test_a_reply_with_its_acknowledgement_yields_no_text():
    ack = comment("<!-- hpw:placement-ack reply=777 -->\nx", "2027-01-04T09:01:00Z")
    assert read("#1146: Decision a", extra=[ack]) == []


def test_an_answer_already_written_is_not_returned_again_but_the_others_are():
    done = comment("<!-- hpw:placement-answer reply=777 issue=1146 -->\n## Placement answer", "2027-01-04T09:01:00Z")
    (reply,) = read("#1146: Decision a\n#1147: Decision b", extra=[done])
    assert list(reply.answers) == [1147] and reply.ack.startswith("<!-- hpw:placement-ack reply=777 -->")


def test_each_reply_gets_its_own_texts():
    second = po_reply("#1147: Decision c", "2027-01-05T09:00:00Z", id_=778)
    replies = read("#1146: Decision a", extra=[second])
    assert [r.comment_id for r in replies] == [777, 778]
    assert "reply=778 issue=1147" in replies[1].answers[1147]


# ── plan ─────────────────────────────────────────────────────────────────────


def test_plan_returns_rows_due_list_and_replies():
    out = p.plan(at(2027, 1, 4, 6), three(), [], po_login=PO)
    assert [r.issue for r in out["rows"]] == [1146, 1147, 1148] and out["due"]["due"] and out["replies"] == []
    assert out["list"].startswith("<!-- hpw:placement-list week=2027-W01 issues=1146,1147,1148 -->")
    quiet = p.plan(at(2027, 1, 4, 5, 59, 59), three(), [], po_login=PO)
    assert quiet["list"] == "" and quiet["due"]["due"] is False


# ── AC 7: pure and unwired ───────────────────────────────────────────────────


def test_module_opens_no_file_network_or_program_and_reads_no_clock():
    text = MODULE.read_text()
    for forbidden in ("open(", "subprocess", "socket", "urllib", "requests", "os.environ", ".now(", "time.time", "gateway."):
        assert forbidden not in text, forbidden
    tree = ast.parse(text)
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            imported.add((node.module or "").split(".")[0])
    assert imported <= set(sys.stdlib_module_names), imported


READ_ONLY_CALLERS = {
    "scripts/placement-replay",  # the counting tool of #1174 applies the due rule and writes nothing
    "src/headless_pr_workflow/dispatcher/notify.py",  # reads is_weekly_sort_blocker (#1172) and escalation_due (#1173)
    "src/headless_pr_workflow/dispatcher/facts.py",  # reads urgency_recheck for the fact of the same name (#1173)
    "src/headless_pr_workflow/dispatcher/catch_all_age.py",  # reads first_delivery for the age clocks (#1179)
}
WRITING_CALLER = {"src/headless_pr_workflow/dispatcher/placement_step.py"}  # the one caller that posts what the plan returns (#1171)


def test_no_other_caller_in_src_scripts_or_workflows():
    pattern = re.compile(r"dispatcher[./]placement\b|from \.placement\b|from \. import .*\bplacement\b|import placement\b")
    callers = []
    for base, suffixes in (("src", {".py"}), ("scripts", {".py", ".sh", ""}), (".github", {".yml", ".yaml"})):
        for path in (ROOT / base).rglob("*"):
            if path.is_file() and path not in (MODULE, RULE) and path.suffix in suffixes and "__pycache__" not in path.parts:
                if pattern.search(path.read_text(errors="ignore")):
                    callers.append(str(path.relative_to(ROOT)))
    assert sorted(set(callers) - READ_ONLY_CALLERS - WRITING_CALLER) == []


def _untrusted(body: str):
    stranger = comment(body, "2027-01-04T09:01:00Z", user={"login": "stranger", "type": "User"})
    stranger["author_association"] = "NONE"
    return stranger


def test_a_forged_acknowledgement_marker_by_an_untrusted_account_suppresses_nothing():
    (reply,) = read("#1146: Decision a", extra=[_untrusted("<!-- hpw:placement-ack reply=777 -->")])
    assert list(reply.answers) == [1146]


def test_a_forged_answer_marker_by_an_untrusted_account_suppresses_nothing():
    forged = _untrusted("<!-- hpw:placement-answer reply=777 issue=1146 -->")
    (reply,) = read("#1146: Decision a", extra=[forged])
    assert list(reply.answers) == [1146]


# ── first delivery (#1179, Feature #1163 → F19.1) ───────────────────────────

WEEKLY = B1146.replace("Recommendation: a\n", "Recommendation: a\nDelivery: weekly list\n")
ESC = "## Placement escalation\nDelivery: immediate — outage: the build is down\n"


def delivery(blocker: str, placement=(), extra=()):
    found = issue(1146, blocker)
    return p.first_delivery(1146, [*found["comments"], *extra], list(placement), po_login=PO)


def test_first_delivery_of_a_weekly_row_is_the_first_list_naming_it_not_a_later_one():
    first = list_comment("2027-W01", "1146,1147", "2027-01-04T06:05:00Z")
    second = list_comment("2027-W02", "1146", "2027-01-11T06:05:00Z")
    got = delivery(WEEKLY, [second, first])
    assert (got["via"], got["at"], got["week"], got["url"]) == ("list", first["created_at"], "2027-W01", first["html_url"])
    assert got["blocker_at"] == T[1146]


def test_a_list_before_the_blocker_or_not_naming_the_issue_or_untrusted_is_no_delivery():
    before = list_comment("2026-W52", "1146", "2026-12-28T06:05:00Z")
    other = list_comment("2027-W01", "1147", "2027-01-04T06:05:00Z")
    forged = list_comment("2027-W01", "1146", "2027-01-04T06:06:00Z", user={"login": "stranger", "type": "User"})
    forged["author_association"] = "NONE"
    got = delivery(WEEKLY, [before, other, forged])
    assert (got["via"], got["at"], got["url"], got["blocker_at"]) == ("none", "", "", T[1146])


def test_a_row_escalated_before_any_list_is_delivered_by_the_escalation():
    esc = comment(ESC, "2027-01-02T08:00:00Z")
    got = delivery(WEEKLY, [list_comment("2027-W01", "1146", "2027-01-04T06:05:00Z")], [esc])
    assert (got["via"], got["at"], got["url"]) == ("escalation", esc["created_at"], esc["html_url"])


def test_an_escalation_after_the_first_list_keeps_the_list_as_first_delivery():
    first = list_comment("2027-W01", "1146", "2027-01-04T06:05:00Z")
    got = delivery(WEEKLY, [first], [comment(ESC, "2027-01-05T08:00:00Z")])
    assert (got["via"], got["at"]) == ("list", first["created_at"])


@pytest.mark.parametrize("blocker", [
    B1146,  # no Delivery: line (a blocker from before #1172)
    B1146.replace("Recommendation: a\n", "Recommendation: a\nDelivery: immediate — outage: x\n"),
    WEEKLY.replace("Found under:", "Declared by: Claude Code (/implement 1146)\nFound under:"),  # no sort blocker
])
def test_a_blocker_that_is_no_explicit_weekly_sort_blocker_is_delivered_by_itself(blocker):
    got = delivery(blocker, [list_comment("2027-W01", "1146", "2027-01-04T06:05:00Z")])
    assert (got["via"], got["at"], got["url"]) == ("blocker", T[1146], got["blocker_url"]) and got["url"]


def test_no_open_decision_blocker_has_no_delivery():
    assert delivery(B1146, extra=[po_reply("/unblock", "2027-01-02T08:00:00Z")]) is None
