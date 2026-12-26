"""An /implement session that ends in its own decision blocker on a draft PR is not counted as failed (issue #1052).

Unit tests for ``open_implement_declaration``, ``read_session_blocker --pr`` and the outcome ``draft_own_decision`` of
``post_implement_outcome`` in ``dispatcher/session_blocker.py``, and the real ``scripts/dispatcher-invoke.sh`` driven
with the fakes in ``tests/dispatcher_fakes.py`` (AC 2).
"""

from __future__ import annotations

from typing import Any

import pytest

from headless_pr_workflow.dispatcher.session_blocker import post_implement_outcome, read_session_blocker
from tests.dispatcher_fakes import HAVE_TOOLS, Dispatcher

needs_tools = pytest.mark.skipif(not HAVE_TOOLS, reason="requires bash, jq and timeout")

STORY = 500
PR = 900
PO = "LauraMardones"
URL = "https://x/declaration"
HEAD = "abcdef1234567"
T0, T1 = "2026-12-26T10:00:00Z", "2026-12-26T11:00:00Z"
WAIVER_QUESTION = "Question: waive the listed findings for this PR"  # .claude/commands/implement.md step 17


def declaration(by: str = f"Claude Code (implementer, Opus) (/implement {STORY})", kind: str = "decision",
                question: str = "Question: which option?", at: str = T0, login: str = "member",
                association: str = "MEMBER") -> dict[str, Any]:
    return {"user": {"login": login}, "author_association": association, "created_at": at, "html_url": URL,
            "body": f"## Blocked Declaration\nType: {kind}\nDeclared by: {by}\nUnblocked when: the PO answers\n"
                    f"{question}\nOptions:\nA) one — a\nB) two — b\nRecommendation: A because\n"}


def reply(body: str, at: str = T1, login: str = PO) -> dict[str, Any]:
    return {"user": {"login": login}, "author_association": "OWNER", "created_at": at, "body": body}


class Comments:
    def __init__(self, comments: list[dict[str, Any]] | None) -> None:
        self.comments = comments

    def list_comments(self, number: int) -> list[dict[str, Any]]:
        if self.comments is None:
            from headless_pr_workflow.dispatcher.gateway import GatewayError

            raise GatewayError("list comments", "HTTP 502")
        return self.comments if number == STORY else []


def read(comments: list[dict[str, Any]] | None) -> dict[str, Any]:
    return read_session_blocker(Comments(comments), STORY, env={"DECISION_BLOCKER_PO_LOGIN": PO},  # type: ignore[arg-type]
                                pr=PR).to_dict()


DRAFT = {"number": PR, "draft": True, "head": HEAD}
PENDING = {"check_runs": [{"name": "pytest", "status": "in_progress", "conclusion": None, "started_at": T1}]}
BUDGET = {"limit": 110, "handoff": 73}


def outcome(session: Any, **facts: Any) -> dict[str, Any]:
    out = post_implement_outcome({"issue": STORY, "reviewer": "codex", "executor": "claude-code-opus", "pr": DRAFT,
                                  "head_before": "", "session": session, "conflicts": False, "due": False,
                                  "no_push": None, "check_runs": None, **facts})  # fmt: skip
    return {"outcome": out["outcome"], **out["post"]}


# ── the read (AC 1, AC 4, AC 6) ──────────────────────────────────────────────


def test_read_with_a_pr_reports_the_open_implement_declaration():
    out = read([declaration()])

    assert out["result"] == "read" and out["outcome"] == "none"
    assert out["own_decision"] == {"url": URL, "declared_by": f"Claude Code (implementer, Opus) (/implement {STORY})",
                                   "created_at": T0}


@pytest.mark.parametrize("comments", [
    pytest.param([declaration(), reply("Decision A\n/unblock")], id="lifted-by-the-po"),
    pytest.param([declaration(by=f"Claude Code (/refine {STORY})")], id="declared-by-refine"),
    pytest.param([declaration(by="Claude Code (/implement 501)")], id="another-story"),
    pytest.param([declaration(by="dispatcher")], id="the-dispatcher"),
    pytest.param([declaration(kind="external")], id="not-a-decision"),
    pytest.param([declaration(login="stranger", association="NONE")], id="untrusted"),
    pytest.param([declaration(question=WAIVER_QUESTION)], id="waiver-blocker"),
    pytest.param([], id="no-declaration"),
])
def test_read_reports_no_own_decision_for_a_lifted_other_or_waiver_declaration(comments):
    out = read(comments)

    assert out["result"] == "read" and "own_decision" not in out


def test_a_waiver_named_only_in_an_option_still_counts():
    out = read([declaration(question="Question: which option?\nC) waive it — later")])

    assert out["own_decision"]["url"] == URL


def test_an_unreadable_read_reports_no_own_decision():
    out = read(None)

    assert out["result"] == "unreadable" and "own_decision" not in out


# ── the outcome (AC 1, AC 3, AC 4, AC 6) ─────────────────────────────────────

OWN = {"outcome": "none", "own_decision": {"url": URL, "declared_by": f"/implement {STORY}", "created_at": T0}}
LOG = [f"[HANDOFF] #{STORY}: /implement stopped for its own decision blocker on draft PR #{PR}: {URL}; no dispatcher blocker"]


@pytest.mark.parametrize("check_runs", [None, PENDING], ids=["no-pending-check", "pending-check"])
def test_ac1_ac3_a_draft_with_its_own_decision_blocker_posts_nothing_and_logs_one_line(check_runs):
    out = outcome(OWN, check_runs=check_runs)

    assert out["outcome"] == "draft_own_decision"
    assert out["blocker"] is None and out["error"] is None and out["note"] is None
    assert out["log"] == LOG


def test_ac4_a_conflict_keeps_draft_conflict_also_with_an_open_declaration():
    out = outcome(OWN, conflicts=True)

    assert out["outcome"] == "draft_conflict" and out["blocker"] is not None


def test_ac4_a_turn_budget_hand_off_keeps_its_draft_blocker_also_with_an_open_declaration():
    out = outcome({**OWN, "turn_budget": BUDGET}, check_runs=PENDING)

    assert out["outcome"] == "draft" and "turn limit 110, hand-off at 73" in out["blocker"]["reason"]


@pytest.mark.parametrize("check_runs, expected", [(PENDING, "draft_pending"), (None, "draft")])
@pytest.mark.parametrize("session", [{"outcome": "none"}, None, "garbage", {"outcome": "none", "own_decision": "x"}],
                         ids=["no-declaration", "unreadable", "not-an-object", "malformed"])
def test_ac4_without_an_open_declaration_the_draft_outcomes_stay(session, check_runs, expected):
    assert outcome(session, check_runs=check_runs)["outcome"] == expected


@pytest.mark.parametrize("comments", [
    pytest.param([declaration(), reply("Decision A\n/unblock")], id="lifted-by-the-po"),
    pytest.param([declaration(by=f"Claude Code (/refine {STORY})")], id="declared-by-refine"),
    pytest.param([declaration(question=WAIVER_QUESTION)], id="waiver-blocker"),
])
@pytest.mark.parametrize("facts, expected", [
    ({"check_runs": PENDING}, "draft_pending"), ({}, "draft"), ({"conflicts": True}, "draft_conflict"),
])
def test_ac4_ac6_read_then_outcome_keeps_todays_outcome(comments, facts, expected):
    """The read's answer, as the shim passes it, gives no new outcome for a lifted, /refine or waiver declaration."""

    assert outcome(read(comments), **facts)["outcome"] == expected


def test_read_then_outcome_gives_the_new_outcome_for_an_open_implement_declaration():
    out = outcome(read([declaration()]))

    assert out["outcome"] == "draft_own_decision" and out["log"] == LOG


# ── the dispatcher run (AC 2) ────────────────────────────────────────────────


def session_declares(d: Dispatcher) -> None:
    """The /implement session posts its own decision declaration on the story and leaves the PR a draft."""

    body = (f"## Blocked Declaration\\nType: decision\\nDeclared by: Claude Code (implementer, Opus) (/implement {STORY})\\n"
            "Unblocked when: the PO answers\\nQuestion: which option?\\nOptions:\\nA) one — a\\nB) two — b\\n")
    d.on_session("implement", f"""f="$MOCK_DIR/comments_{STORY}.json"; [[ -f "$f" ]] || echo '[]' > "$f"
jq '. + [{{"user":{{"login":"hpw-bot"}},"author_association":"COLLABORATOR","html_url":"{URL}","body":"{body}","created_at":"2026-10-13T11:00:00Z"}}]' "$f" > "$f.tmp" && mv "$f.tmp" "$f"
""")


@needs_tools
@pytest.mark.parametrize("pytest_result", ["success", "pending", "failure"])
def test_ac2_the_run_posts_no_blocker_counts_no_failure_and_notifies_once(tmp_path, pytest_result):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Ready to implement", executor="claude-code-opus")
    d.add_pr(PR, STORY, draft=True)
    d.set_pytest("a" * 40, pytest_result)
    session_declares(d)

    proc = d.run_issue(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [f"implement {STORY}"]
    assert [b for b in d.posted(STORY) if "## Blocked Declaration" in b] == []
    assert not any("action=session-failed" in b or "action=failure-stop" in b for b in d.posted(STORY) + d.posted(PR))
    assert [e["event"] for e in d.queued_events] == ["decision_blocker"]  # no po_blocker; the decision notified once
    assert f"[HANDOFF] #{STORY}: /implement stopped for its own decision blocker on draft PR #{PR}: {URL}; " \
           "no dispatcher blocker" in proc.stdout
    assert "still a draft after /implement" not in proc.stdout + proc.stderr
    assert d.board_writes == []


@needs_tools
def test_ac2_without_the_declaration_the_draft_blocker_stays(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Ready to implement", executor="claude-code-opus")
    d.add_pr(PR, STORY, draft=True)

    proc = d.run_issue(STORY)

    assert proc.returncode != 0
    assert len([b for b in d.posted(STORY) if "## Blocked Declaration" in b]) == 1
    assert "stopped for its own decision blocker" not in proc.stdout
