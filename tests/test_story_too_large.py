"""The "story too large for one session" record of a planned handoff (issue #730, Epic #733 E7).

Pure tests of ``dispatcher/story_too_large.py`` and of the blocker ``session_blocker._post_for`` posts, plus
``read_session_blocker --pr`` with a fake gateway: no network, no model.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from headless_pr_workflow.dispatcher import session_blocker as sb
from headless_pr_workflow.dispatcher.facts import files_affected
from headless_pr_workflow.dispatcher.gateway import GatewayError
from headless_pr_workflow.dispatcher.story_too_large import (HEADING, MARKER_NAME, build_record, parse_record,
                                                             record_marker, record_text)

ROOT = Path(__file__).resolve().parents[1]
PO = "LauraMardones"
HEAD = "abcdef1234567890"
DRAFT = {"number": 9, "draft": True, "head": HEAD}


def body_listing(paths: list[str]) -> str:
    return "## Goal\n\nx\n\n## Files affected\n\n" + "".join(f"- `{p}`\n" for p in paths) + "\n## Technical Notes\n\n- y\n"


def summary(command: str = "implement", *, login: str = "hpw-automation", association: str = "CONTRIBUTOR",
            kind: str = "Bot", extra: str = "", at: str = "2026-12-01T10:00:00Z") -> dict[str, Any]:
    return {"user": {"login": login, "type": kind}, "author_association": association, "created_at": at,
            "body": f"## Session Summary\nCommand: {command}\nIssue / PR: #712\n{extra}"}


HANDOFF = "Next: implementation\nDeviations: turn limit 110, hand-off at 73\n"


def trusted(comment: dict[str, Any]) -> bool:
    return sb._Facts(None, {"DECISION_BLOCKER_PO_LOGIN": PO}).trusted(comment)  # type: ignore[arg-type]


def posted(**facts: Any) -> dict[str, Any]:
    out = sb.post_implement_outcome({"issue": 712, "reviewer": "codex", "pr": None, "head_before": "", "session": None,
                                     "conflicts": False, "due": False, "no_push": None, **facts})
    return {"outcome": out["outcome"], **out["post"]}


LISTED_712 = [f"src/f{i}.py" for i in range(10)]
CHANGED_712 = [f"src/f{i}.py" for i in range(5)]


# ── AC 1: the record in the blocker ──────────────────────────────────────────

def test_ac1_a_planned_handoff_blocker_carries_the_record_with_712s_numbers() -> None:
    record = build_record(712, body_listing(LISTED_712), CHANGED_712, [summary(), summary(extra=HANDOFF)], trusted)
    budget = {"outcome": "none", "turn_budget": {"limit": 110, "handoff": 73, "record": record}}
    out = posted(pr=DRAFT, session=budget, executor="claude-code-opus")
    blocker = out["blocker"]

    assert out["outcome"] == "draft" and blocker["failed"] is False
    assert blocker["reason"].startswith("/implement stopped at its turn budget (turn limit 110, hand-off at 73); "
                                        "PR #9 stays a draft with the session's pushed work; ")
    assert blocker["reason"].endswith(
        f"{HEADING}: story #712; listed files: 10; PR changed files: 5 ({', '.join(CHANGED_712)}); /implement sessions: 2")
    assert blocker["marker"] == "<!-- hpw:story-too-large story=712 listed=10 pr_files=5 sessions=2 -->"
    assert blocker["unblocked_when"] == "the PO replies /unblock on #712; /implement then continues on the same branch and PR #9"
    assert blocker["next"] == ["/unblock", "712", "a reply on GitHub", "/implement 712 continues on the same branch and PR #9"]
    assert "\n" not in blocker["reason"] and "\n" not in blocker["marker"]
    declared = sb.blocker_declaration("mid-cycle", 712, "T", "dispatcher", step="implement", **{
        k: blocker[k] for k in ("marker", "reason", "unblocked_when", "state")}, next_step=tuple(blocker["next"]))
    assert declared["body"].endswith("\n\n" + blocker["marker"]) and parse_record(declared["body"])["listed"] == 10


def test_ac1_710s_numbers_and_a_path_with_whitespace_stay_on_one_line() -> None:
    record = build_record(710, body_listing([f"a{i}" for i in range(11)]), [f"b{i}" for i in range(20)] + ["c\nd"],
                          [summary(extra=HANDOFF)], trusted)
    assert record_marker(record) == "<!-- hpw:story-too-large story=710 listed=11 pr_files=21 sessions=1 -->"
    assert "\n" not in record_text(record) and "c d" in record_text(record)


def test_ac1_a_turn_budget_fact_without_a_record_still_writes_one_as_unreadable() -> None:
    blocker = posted(pr=DRAFT, session={"outcome": "none", "turn_budget": {"limit": 110, "handoff": 73}})["blocker"]
    assert f"{HEADING}: story #712; listed files: unreadable" in blocker["reason"]
    assert blocker["marker"] == "<!-- hpw:story-too-large story=712 listed=unreadable pr_files=unreadable sessions=unreadable -->"


# ── AC 2: no record outside a planned handoff ────────────────────────────────

@pytest.mark.parametrize("facts", [
    {"pr": DRAFT, "session": {"outcome": "none"}},
    {"pr": DRAFT, "session": {"outcome": "none"}, "executor": "claude-code-opus"},
    {"pr": DRAFT, "session": None},
    {"pr": DRAFT, "conflicts": True, "session": {"outcome": "none", "turn_budget": {"limit": 110, "handoff": 73}}},
    {"pr": DRAFT, "check_runs": {"check_runs": [{"name": "pytest", "status": "queued", "started_at": "t"}]}},
    {"pr": None, "session": {"outcome": "none"}},
    {"pr": {**DRAFT, "draft": False}, "head_before": HEAD, "due": True, "no_push": {}},
    {"pr": {**DRAFT, "draft": False}},
])
def test_ac2_no_record_and_no_marker_outside_a_planned_handoff(facts: dict[str, Any]) -> None:
    out = posted(**facts)
    assert out["outcome"] in ("draft", "draft_conflict", "draft_pending", "no_pr", "pushed_nothing", "hand_off")
    blocker = out["blocker"] or {}
    assert HEADING not in str(blocker.get("reason")) and MARKER_NAME not in str(blocker.get("marker"))
    assert HEADING not in str(out["note"]) and all(HEADING not in line for line in out["log"])


# ── AC 3: the facts and the unreadable form ──────────────────────────────────

def test_ac3_the_listed_count_is_files_affected_and_none_listed_without_the_section() -> None:
    body = body_listing(["`a.py` (note)", "b.py", "c.py"])
    assert build_record(1, body, [], [], trusted)["listed"] == len(files_affected(body)) == 3
    for empty in ("## Goal\n\nno section\n", "## Files affected\n\n## Next\n"):
        record = build_record(1, empty, [], [], trusted)
        assert record["listed"] == "none" and "listed files: none listed;" in record_text(record)
        assert "listed=none " in record_marker(record)


def test_ac3_only_trusted_implement_summaries_count_as_sessions() -> None:
    comments = [summary(), summary(extra=HANDOFF),
                summary(login=PO, association="NONE", kind="User"),
                summary("review"), summary("refine"),
                summary(login="stranger", association="NONE", kind="User"),
                {"user": {"login": "hpw-automation", "type": "Bot"}, "body": "Command: implement without a summary heading"}]
    assert build_record(1, "", [], comments, trusted)["sessions"] == 3


def test_ac3_an_unreadable_fact_is_written_unreadable() -> None:
    record = build_record(5, None, None, None, trusted)
    assert record_marker(record) == "<!-- hpw:story-too-large story=5 listed=unreadable pr_files=unreadable sessions=unreadable -->"
    assert record_text(record) == (f"{HEADING}: story #5; listed files: unreadable; PR changed files: unreadable; "
                                   "/implement sessions: unreadable")


class Gateway:
    """A fake gateway: each read returns its value or raises the ``GatewayError`` it holds."""

    def __init__(self, story: Any, pr: Any, body: Any = "", files: Any = ()) -> None:
        self.values = {"story": story, "pr": pr, "body": body, "files": files}

    def _get(self, key: str) -> Any:
        value = self.values[key]
        if isinstance(value, Exception):
            raise value
        return list(value) if isinstance(value, (list, tuple)) else value

    def list_comments(self, number: int) -> list[dict[str, Any]]:
        return self._get("story" if number == 712 else "pr")

    def issue_body(self, number: int) -> str:
        assert number == 712
        return self._get("body")

    def pr_files(self, number: int) -> list[str]:
        assert number == 9
        return self._get("files")


def read(gateway: Gateway) -> dict[str, Any]:
    return sb.read_session_blocker(gateway, 712, env={"DECISION_BLOCKER_PO_LOGIN": PO}, pr=9).to_dict()  # type: ignore[arg-type]


def test_ac3_read_with_pr_adds_the_record_to_the_turn_budget_fact() -> None:
    out = read(Gateway([summary()], [summary(extra=HANDOFF)], body_listing(LISTED_712), CHANGED_712))
    assert out["result"] == "read" and out["outcome"] == "none"
    assert out["turn_budget"]["limit"] == 110 and out["turn_budget"]["record"] == {
        "story": 712, "listed": 10, "pr_files": 5, "paths": CHANGED_712, "sessions": 2}
    assert "turn_budget" not in read(Gateway([summary()], [summary(extra="Next: review\n")], "", []))


@pytest.mark.parametrize("broken, fact", [("body", "listed"), ("files", "pr_files")])
def test_ac3_a_gateway_error_on_the_body_or_the_pr_files_is_unreadable_and_the_blocker_is_posted(broken: str,
                                                                                                fact: str) -> None:
    values: dict[str, Any] = {"body": body_listing(LISTED_712), "files": CHANGED_712, broken: GatewayError("read", "boom")}
    out = read(Gateway([], [summary(extra=HANDOFF)], **values))
    record = out["turn_budget"]["record"]
    assert record[fact] == "unreadable" and record["sessions"] == 1
    blocker = posted(pr=DRAFT, session=out)["blocker"]
    assert blocker["failed"] is False and f"{fact}=unreadable" in blocker["marker"]


def test_ac3_unreadable_comments_write_sessions_unreadable_or_keep_the_blocker() -> None:
    out = read(Gateway([summary(extra=HANDOFF)], GatewayError("read", "boom"), body_listing(LISTED_712), CHANGED_712))
    assert out["result"] == "read" and out["turn_budget"]["record"]["sessions"] == "unreadable"
    unread = read(Gateway(GatewayError("read", "boom"), [summary(extra=HANDOFF)]))
    assert unread["result"] == "unreadable" and "turn_budget" not in unread
    nothing = read(Gateway([], GatewayError("read", "boom")))
    assert nothing["result"] == "unreadable"
    blocker = posted(pr=DRAFT, session=None)["blocker"]
    assert blocker is not None and blocker["failed"] is False


# ── AC 4: the round trip ─────────────────────────────────────────────────────

@pytest.mark.parametrize("record", [
    build_record(712, body_listing(LISTED_712), CHANGED_712, [summary()], trusted),
    build_record(3, "no section", [], [], trusted),
    build_record(4, None, None, None, trusted),
])
def test_ac4_a_record_round_trips_through_its_marker(record: dict[str, Any]) -> None:
    text = f"Cause: {record_text(record)}\n\n{record_marker(record)}"
    assert parse_record(text) == {k: record[k] for k in ("story", "listed", "pr_files", "sessions")}


@pytest.mark.parametrize("text", [
    "", "no marker here", "<!-- hpw:dispatcher action=x -->",
    "<!-- hpw:story-too-large story=7 listed=3 pr_files=2 -->",
    "<!-- hpw:story-too-large story=x listed=3 pr_files=2 sessions=1 -->",
    "<!-- hpw:story-too-large story=7 listed=many pr_files=2 sessions=1 -->",
    "<!-- hpw:story-too-large story=7 listed=3 pr_files=none sessions=1 -->",
    "<!-- hpw:story-too-large story=7 listed=3 pr_files=2 sessions=1 extra=1 -->",
])
def test_ac4_no_marker_or_a_malformed_marker_parses_to_none(text: str) -> None:
    assert parse_record(text) is None


# ── AC 5: the documentation ──────────────────────────────────────────────────

def test_ac5_the_review_loop_doc_describes_the_record_in_the_turn_budget_entry() -> None:
    doc = (ROOT / "docs" / "DISPATCHER-REVIEW-LOOP.md").read_text(encoding="utf-8")
    [entry] = [line for line in doc.splitlines() if line.startswith("- turn-budget hand-off (issue #813")]
    assert HEADING in entry and MARKER_NAME in entry
    for fact in ("listed=<count|none|unreadable>", "pr_files=<count|unreadable>", "sessions=<count|unreadable>",
                 "story=<n>", "`unreadable`", "Only a planned handoff gets the record"):
        assert fact in entry
