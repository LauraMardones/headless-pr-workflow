"""The *``/implement`` answer* rule and the PR draft state (issue #823, Feature #878 → F4.1, F4.4).

One case per item of AC 1 to AC 5, over comments and draft events as plain data.
"""

from __future__ import annotations

from typing import Any

import pytest

from headless_pr_workflow.dispatcher.facts import _Facts
from headless_pr_workflow.dispatcher.gateway import GatewayError
from headless_pr_workflow.dispatcher.implement_answer import (candidate_answer, decide_implement_answer, draft_at,
                                                              implement_declaration, read_implement_answer)

PO = "LauraMardones"
BOT = "hpw-automation[bot]"
STORY = 992


def _facts() -> _Facts:
    return _Facts(None, {"DECISION_BLOCKER_PO_LOGIN": PO})  # type: ignore[arg-type]


def comment(body: str, at: str, *, login: str = PO, kind: str = "User", association: str = "OWNER", n: int = 0) -> dict[str, Any]:
    return {"body": body, "created_at": at, "user": {"login": login, "type": kind}, "author_association": association,
            "html_url": f"https://github.com/o/r/issues/{STORY}#issuecomment-{n or at}"}  # fmt: skip


def declaration(*, declared_by: str = f"claude-code (/implement #{STORY})", letters: str = "AB", type_: str = "decision",
                spec_letter: str = "", question: str = "Which way?") -> str:  # fmt: skip
    lines = ["## Blocked Declaration", f"Type: {type_}", "Checked: docs/PROJECT-STATUS.md", f"Question: {question}", "Options:"]
    lines += [f"{x}) option {x} — consequence" for x in letters]
    lines += ["Recommendation: " + letters[0]]
    if declared_by:
        lines.append(f"Declared by: {declared_by}")
    for x in letters:
        command = "`/spec 519` in Claude Code or Codex" if x == spec_letter else "`/unblock` (a reply on GitHub)"
        lines.append(f"Next step {x}: {command}, then /implement {STORY} continues")
    return "\n".join(lines)


def blocker(at: str = "2026-12-20T15:00:00Z", **kwargs: Any) -> dict[str, Any]:
    return comment(declaration(**kwargs), at, login=BOT, kind="Bot", association="NONE", n=1)


def pr(*, draft: bool = True, created: str = "2026-12-20T14:00:00Z") -> dict[str, Any]:
    return {"number": 994, "state": "open", "draft": draft, "created_at": created, "body": f"Closes #{STORY}"}


READY_AFTER = [{"event": "ready_for_review", "created_at": "2026-12-20T16:30:00Z"}]


class Gateway:
    def __init__(self, events: Any = None, *, error: bool = False) -> None:
        self.events, self.error, self.calls = events if events is not None else [], error, 0

    def pr_draft_events(self, number: int) -> list[dict[str, Any]]:
        self.calls += 1
        if self.error:
            raise GatewayError(f"read draft events of PR #{number}", "boom")
        return self.events


def answer(comments: list[dict[str, Any]], *, prs: list[dict[str, Any]] | None = None, events: Any = None,
           gateway: Gateway | None = None) -> dict[str, Any] | None:  # fmt: skip
    gw = gateway or Gateway(events)
    return read_implement_answer(gw, _facts(), STORY, comments, [pr()] if prs is None else prs)  # type: ignore[arg-type]


# ── AC 1: yes, and what it returns ──────────────────────────────────────────


def test_issue_992_shape_upper_case_letter_and_unblock_in_one_comment():
    reply = comment("Decision B\n/unblock", "2026-12-20T16:10:00Z", n=7)
    found = answer([blocker(), reply], prs=[pr(draft=False)], events=READY_AFTER)
    assert found == {"letter": "B", "declaration_url": blocker()["html_url"], "declared_at": "2026-12-20T15:00:00Z",
                     "reply_url": reply["html_url"], "unblocked_at": "2026-12-20T16:10:00Z", "pr": 994}  # fmt: skip


def test_issue_775_shape_lower_case_letters_and_unblock_in_a_later_comment():
    story = blocker("2026-12-07T10:00:00Z", declared_by="claude-code-opus (/implement #992)", letters="abc")
    reply = comment("decision a — go with the spec change", "2026-12-07T10:06:00Z", n=8)
    later = comment("/unblock", "2026-12-07T10:07:00Z", n=9)
    found = answer([comment("unrelated", "2026-12-07T09:00:00Z"), story, reply, later], prs=[pr(created="2026-12-07T09:30:00Z")])
    assert found is not None and found["letter"] == "a"
    assert (found["reply_url"], found["unblocked_at"]) == (reply["html_url"], "2026-12-07T10:07:00Z")


def test_declared_by_without_hash_names_the_story():
    found = answer([blocker(declared_by=f"codex (/implement {STORY})"), comment("Decision A\n/unblock", "2026-12-20T16:00:00Z")])
    assert found is not None and found["letter"] == "A"


def test_the_answering_unblock_is_the_first_in_or_after_the_letter():
    # An /unblock before the letter does not answer; the first one after it does.
    comments = [blocker(), comment("/unblock", "2026-12-20T15:30:00Z"), comment("Decision A", "2026-12-20T16:00:00Z"),
                comment("/unblock", "2026-12-20T16:05:00Z"), comment("/unblock", "2026-12-20T17:00:00Z")]  # fmt: skip
    found = answer(comments)
    assert found is not None and found["unblocked_at"] == "2026-12-20T16:05:00Z"


# ── AC 2: the draft state at a time ─────────────────────────────────────────


@pytest.mark.parametrize(("events", "draft", "expected"), [
    ([{"event": "ready_for_review", "created_at": "2026-12-20T17:00:00Z"}], False, True),
    ([{"event": "convert_to_draft", "created_at": "2026-12-20T17:00:00Z"}], True, False),
    ([{"event": "ready_for_review", "created_at": "2026-12-20T15:00:00Z"}], False, False),
    ([{"event": "convert_to_draft", "created_at": "2026-12-20T15:00:00Z"}], True, True),
    ([{"event": "convert_to_draft", "created_at": "2026-12-20T18:00:00Z"},
      {"event": "ready_for_review", "created_at": "2026-12-20T17:00:00Z"}], True, True),
    ([], True, True),
    ([], False, False),
    (None, True, False),
    ([{"event": "ready_for_review"}], True, False),
])  # fmt: skip
def test_draft_at(events, draft, expected):
    assert draft_at(events, "2026-12-20T16:00:00Z", draft=draft) is expected


def test_unreadable_events_count_as_not_a_draft():
    assert answer([blocker(), comment("Decision A\n/unblock", "2026-12-20T16:00:00Z")], gateway=Gateway(error=True)) is None


# ── AC 3: stays yes, until a newer decision declaration ─────────────────────


def test_stays_yes_after_ready_for_review_and_a_later_unblock():
    comments = [blocker(), comment("Decision B\n/unblock", "2026-12-20T16:10:00Z"), comment("/unblock", "2026-12-21T09:00:00Z")]
    found = answer(comments, prs=[pr(draft=False)], events=READY_AFTER)
    assert found is not None and found["unblocked_at"] == "2026-12-20T16:10:00Z"


def test_becomes_no_after_a_newer_decision_declaration():
    comments = [blocker(), comment("Decision B\n/unblock", "2026-12-20T16:10:00Z"), blocker("2026-12-21T09:00:00Z")]
    assert answer(comments) is None


def test_becomes_no_after_a_newer_refine_decision_declaration():
    comments = [blocker(), comment("Decision B\n/unblock", "2026-12-20T16:10:00Z"),
                blocker("2026-12-21T09:00:00Z", declared_by=f"claude-code (/refine {STORY})")]  # fmt: skip
    assert answer(comments) is None


# ── AC 4: the no cases ──────────────────────────────────────────────────────

REPLY = comment("Decision A\n/unblock", "2026-12-20T16:00:00Z")


@pytest.mark.parametrize("comments", [
    pytest.param([blocker(declared_by=f"claude-code (/refine {STORY})"), REPLY], id="declared-by-refine"),
    pytest.param([blocker(declared_by=""), REPLY], id="no-declared-by"),
    pytest.param([blocker(declared_by="claude-code (/implement #9920)"), REPLY], id="another-story"),
    pytest.param([blocker(declared_by="claude-code (/implement #775)"), REPLY], id="another-story-775"),
    pytest.param([blocker(type_="external"), REPLY], id="not-a-decision"),
    pytest.param([blocker(spec_letter="A"), REPLY], id="next-step-names-spec"),
    pytest.param([blocker(), comment("I prefer the first option.\n/unblock", "2026-12-20T16:00:00Z")], id="prose"),
    pytest.param([blocker(), comment("Decision A\nDecision B\n/unblock", "2026-12-20T16:00:00Z")], id="two-letters"),
    pytest.param([blocker(), comment("Decision A", "2026-12-20T16:00:00Z"),
                  comment("Decision B\n/unblock", "2026-12-20T16:01:00Z")], id="two-letters-two-comments"),
    pytest.param([blocker(), comment("Decision C\n/unblock", "2026-12-20T16:00:00Z")], id="letter-not-offered"),
    pytest.param([blocker(), comment("Decision A\n/unblock", "2026-12-20T16:00:00Z", login="someone", association="MEMBER")],
                 id="letter-and-unblock-not-po"),
    pytest.param([blocker(), comment("Decision A", "2026-12-20T16:00:00Z", login="someone", association="MEMBER"),
                  comment("/unblock", "2026-12-20T16:01:00Z")], id="letter-not-po"),
    pytest.param([blocker(), comment("Decision A", "2026-12-20T16:00:00Z"),
                  comment("/unblock", "2026-12-20T16:01:00Z", login="someone", association="MEMBER")], id="unblock-not-po"),
    pytest.param([blocker(), comment("Decision A", "2026-12-20T16:00:00Z")], id="no-unblock"),
    pytest.param([comment(declaration(), "2026-12-20T15:00:00Z", login="stranger", association="NONE"), REPLY],
                 id="untrusted-declaration"),
    pytest.param([REPLY], id="no-declaration"),
])  # fmt: skip
def test_no(comments):
    assert answer(comments) is None


def test_no_without_a_linked_open_pr():
    assert answer([blocker(), REPLY], prs=[]) is None
    assert answer([blocker(), REPLY], prs=[{**pr(), "body": "Closes #9920"}]) is None


def test_no_when_the_pr_was_ready_for_review_at_the_unblock():
    assert answer([blocker(), REPLY], prs=[pr(draft=False)]) is None


def test_no_when_the_pr_was_ready_at_the_unblock_and_is_a_draft_now():
    events = [{"event": "ready_for_review", "created_at": "2026-12-20T14:30:00Z"},
              {"event": "convert_to_draft", "created_at": "2026-12-20T17:00:00Z"}]  # fmt: skip
    assert answer([blocker(), REPLY], prs=[pr(draft=True)], events=events) is None


def test_no_when_the_pr_was_opened_after_the_unblock():
    assert answer([blocker(), REPLY], prs=[pr(created="2026-12-20T16:30:00Z")]) is None


def test_implement_declaration_recognizes_the_story():
    facts = _facts()
    assert implement_declaration(facts, blocker(), STORY)
    assert not implement_declaration(facts, blocker(), 99)
    assert not implement_declaration(facts, blocker(type_="dependency"), STORY)


# ── Issue #1065: the waiver blocker of a fix round is never an answer ───────


@pytest.mark.parametrize("question", [
    "waive the listed findings for this PR",
    "Waive the listed findings for this PR",
    "Should the PO WAIVE the findings?",
    "Are the listed findings waived for this PR?",
])  # fmt: skip
def test_a_waiver_question_is_not_an_implement_declaration(question):
    facts = _facts()
    assert not implement_declaration(facts, blocker(question=question), STORY)
    assert answer([blocker(question=question), REPLY]) is None


def test_a_waiver_named_only_in_an_option_is_still_an_implement_declaration():
    body = declaration().replace("A) option A — consequence", "A) waive the finding — it is tracked in a follow-up")
    waiver_option = comment(body, "2026-12-20T15:00:00Z", login=BOT, kind="Bot", association="NONE", n=1)
    assert "waive" in body and implement_declaration(_facts(), waiver_option, STORY)
    found = answer([waiver_option, REPLY])
    assert found is not None and found["letter"] == "A"


def test_a_newer_waiver_blocker_after_an_answered_declaration_gives_no_answer():
    comments = [blocker(), comment("Decision B\n/unblock", "2026-12-20T16:10:00Z"),
                blocker("2026-12-21T09:00:00Z", question="waive the listed findings for this PR"),
                comment("Decision A\n/unblock", "2026-12-21T10:00:00Z")]  # fmt: skip
    assert answer(comments) is None


# ── AC 5: no extra GitHub call without a candidate ──────────────────────────


@pytest.mark.parametrize("comments", [
    pytest.param([], id="no-comments"),
    pytest.param([blocker()], id="no-reply"),
    pytest.param([blocker(declared_by=f"claude-code (/refine {STORY})"), REPLY], id="refine"),
    pytest.param([blocker(), comment("Decision C\n/unblock", "2026-12-20T16:00:00Z")], id="letter-not-offered"),
])  # fmt: skip
def test_draft_events_are_not_read_without_a_candidate(comments):
    gateway = Gateway(READY_AFTER)
    assert answer(comments, gateway=gateway) is None
    assert gateway.calls == 0


def test_draft_events_are_not_read_without_a_linked_pr():
    gateway = Gateway(READY_AFTER)
    assert answer([blocker(), REPLY], prs=[], gateway=gateway) is None
    assert gateway.calls == 0


def test_draft_events_are_read_once_for_a_candidate():
    gateway = Gateway([])
    assert answer([blocker(), REPLY], gateway=gateway) is not None
    assert gateway.calls == 1


def test_pure_parts_need_no_gateway():
    found = candidate_answer(_facts(), [blocker(), REPLY], STORY)
    assert found is not None
    assert decide_implement_answer(found, pr(), []) == {**found, "pr": 994}
    assert decide_implement_answer(None, pr(), []) is None
    assert decide_implement_answer(found, None, []) is None


# ── the gateway read ────────────────────────────────────────────────────────


def test_gateway_reads_only_the_draft_events_of_every_page(monkeypatch):
    from headless_pr_workflow.dispatcher.gateway import GhGateway

    gateway = GhGateway("o/r")
    calls: list[list[str]] = []
    pages = ('[{"event": "labeled", "created_at": "2026-12-20T14:00:00Z"},'
             ' {"event": "ready_for_review", "created_at": "2026-12-20T16:30:00Z"}]'
             '[{"event": "convert_to_draft", "created_at": "2026-12-20T17:00:00Z"}]')  # fmt: skip
    monkeypatch.setattr(gateway, "_run", lambda step, args: calls.append(args) or pages)
    assert gateway.pr_draft_events(994) == [{"event": "ready_for_review", "created_at": "2026-12-20T16:30:00Z"},
                                            {"event": "convert_to_draft", "created_at": "2026-12-20T17:00:00Z"}]  # fmt: skip
    assert calls == [["api", "--paginate", "repos/o/r/issues/994/events?per_page=100"]]


def test_gateway_raises_on_unparsable_events(monkeypatch):
    from headless_pr_workflow.dispatcher.gateway import GhGateway

    gateway = GhGateway("o/r")
    monkeypatch.setattr(gateway, "_run", lambda step, args: "{not json")
    with pytest.raises(GatewayError):
        gateway.pr_draft_events(994)
