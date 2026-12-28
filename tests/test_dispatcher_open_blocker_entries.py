"""Every place reads a Blocked Declaration as the open-blocker rule does (issue #1122, Feature #525 → F1.2, F1.4).

``session_blocker.read_declaration`` is the one reading of whether a comment is a declaration and of which type, and
``session_blocker.decide_open_blocker`` the one rule for whether it is open. The same story comments go through the
owner, the facts (``decision_blocker``, ``other_blocker``), the board status (``status read``), the bookkeeping job
(``open_decision_blocker``), the Slack notice (``scan`` and ``open``), the scheduler and the Codex worker. The rows of
the story's table are ``ROWS``; ``docs/DISPATCHER-DECISIONS.md`` lists each as a divergence row resolved by #1122.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, cast

import pytest

from headless_pr_workflow import codex_review_bookkeeping as bookkeeping
from headless_pr_workflow.dispatcher import cli, in_flight, notify, session_blocker
from headless_pr_workflow.dispatcher.facts import _Facts
from headless_pr_workflow.dispatcher.gateway import Gateway
from headless_pr_workflow.dispatcher.scheduler import Limits, choose_next
from headless_pr_workflow.dispatcher.session_blocker import decide_open_blocker
from headless_pr_workflow.dispatcher.status import read_status
from tests.test_dispatcher_facts_block import PO, spec_line, story_body, summary
from tests.test_dispatcher_status import StatusGateway

REPO_ROOT = Path(__file__).resolve().parent.parent
STORY = 30
LIMITS = Limits(wip=2, buffer_min=0, buffer_max=0)


def declaration(kind: str, *extra: str) -> str:
    return "\n".join(["## Blocked Declaration", f"Type: {kind}", "Question: Which way?", *extra,
                      f"Declared by: claude-code (/implement #{STORY})", f"Blocks: #{STORY} — x"])  # fmt: skip


DECISION = declaration("decision")
CAPITAL = declaration("Decision")
RESOURCE_NAMING_DECISION = declaration("resource", "Unblocked when: a runner exists; this is not a Type: decision blocker")
PROSE = "A declaration starts with `## Blocked Declaration` and carries `Type: decision` on its own line."

# (row, the story's comments after its refinement, in the order GitHub lists them; ``None`` is the PO's
# ``/unblock``). ``newer-listed-first``: the declaration at the third time is listed before the older, answered one.
ROWS: list[tuple[str, list[tuple[str, int]]]] = [
    ("type-decision-capital-d", [(CAPITAL, 1)]),
    ("resource-naming-type-decision", [(RESOURCE_NAMING_DECISION, 1)]),
    ("prose-quoting-heading-and-type", [(PROSE, 1)]),
    ("newer-listed-first", [(DECISION, 3), (DECISION, 1), ("/unblock", 2)]),
]


def story(*, executor: str = "claude-code-opus", comments: list[tuple[str, int]] = ()) -> StatusGateway:  # type: ignore[assignment]
    gw = StatusGateway()
    gw.add_issue(10, ["type:epic", "prio:P1"], spec_line())
    gw.comment(10, summary())
    gw.add_issue(20, ["type:feature"], story_body(feature=20))
    gw.comment(20, summary())
    gw.add_issue(STORY, ["type:story", "prio:P2", f"executor:{executor}"], story_body())
    gw.comment(STORY, summary())
    refined_at = gw.comments[STORY][-1]["created_at"]
    for n, (body, minute) in enumerate(comments):
        gw.comment(STORY, body)
        gw.comments[STORY][-1].update(created_at=f"2026-11-02T10:{minute:02d}:00Z", html_url=f"https://x/{STORY}#c{n}")
    assert all(c["created_at"] > refined_at for c in gw.comments[STORY][1:])
    return gw


@pytest.fixture(autouse=True)
def _po(monkeypatch):
    monkeypatch.setenv("DECISION_BLOCKER_PO_LOGIN", PO)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.setattr(bookkeeping, "_po_login", lambda: PO)


def _facts() -> _Facts:
    return _Facts(cast(Gateway, None), {"DECISION_BLOCKER_PO_LOGIN": PO})


def book(comments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The comments in the shape the bookkeeping job reads them (``fetch_open_decision_blocker``)."""

    return [{"body": c["body"], "author": c["user"]["login"], "author_type": c["user"]["type"],
             "association": c["author_association"], "created_at": c["created_at"], "url": c["html_url"]}
            for c in comments]  # fmt: skip


def read_entry(gw: StatusGateway, capsys) -> dict[str, Any]:
    rc = cli.main(["facts", "read", "--repo", "o/r"], gateway_factory=lambda repo: gw)
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["result"] == "read"
    return out


def owner(comments: list[dict[str, Any]]) -> dict[str, Any]:
    """The owner's answers: an open decision blocker, an open blocker of the other types, any open blocker."""

    facts = _facts()
    decision = decide_open_blocker(facts, comments, types=("decision",))
    other = decide_open_blocker(facts, comments, types=("external", "resource", "conflict"))
    return {"decision": decision is not None, "other": other is not None,
            "blocked": decide_open_blocker(facts, comments) is not None,
            "posted": decision is not None or any(  # a decision declaration was posted, open or not (scan mode)
                (d := session_blocker.read_declaration(c["body"])) and d["type"] == "decision" for c in comments)}


def places(gw: StatusGateway, capsys) -> dict[str, Any]:
    comments = gw.list_comments(STORY)
    out = read_entry(gw, capsys)
    entry = next(i for i in out["issues"] if i["number"] == STORY)
    board = {i["number"]: i for i in read_status(gw, "o/r").fields["items"]}[STORY]
    return {
        "facts.decision_blocker": entry["decision_blocker"]["state"] == "open",
        "facts.other_blocker": entry["other_blocker"]["state"] == "open",
        "board": board["status"] == "Blocked",
        "bookkeeping": bookkeeping.open_decision_blocker(book(comments)) is not None,
        "notify.open": notify.decision_blocker_due(comments, "open", PO) is not None,
        "notify.scan": notify.decision_blocker_due(comments, "scan", PO) is not None,
    }


def expected(answer: dict[str, Any]) -> dict[str, Any]:
    return {"facts.decision_blocker": answer["decision"], "facts.other_blocker": answer["other"],
            "board": answer["blocked"], "bookkeeping": answer["decision"], "notify.open": answer["decision"],
            "notify.scan": answer["posted"]}  # fmt: skip


def started(gw: StatusGateway, capsys, executor: str) -> bool:
    decision = choose_next(read_entry(gw, capsys), in_implementation=[], limits=LIMITS, executor=executor)
    return bool(decision.action and decision.action.get("issue") == STORY)


# ── AC 1: every place follows the owner's reading ────────────────────────────


@pytest.mark.parametrize("row, comments", ROWS, ids=[r[0] for r in ROWS])
def test_ac1_every_place_follows_the_owners_reading(row, comments, capsys):
    gw = story(comments=comments)
    assert places(gw, capsys) == expected(owner(gw.list_comments(STORY))), row


def test_ac1_the_owners_answers_to_the_table():
    answers = {row: owner(story(comments=comments).list_comments(STORY)) for row, comments in ROWS}
    assert answers["type-decision-capital-d"] == {"decision": True, "other": False, "blocked": True, "posted": True}
    assert answers["resource-naming-type-decision"] == {"decision": False, "other": True, "blocked": True, "posted": False}
    assert answers["prose-quoting-heading-and-type"] == {"decision": False, "other": False, "blocked": False, "posted": False}
    assert answers["newer-listed-first"] == {"decision": True, "other": False, "blocked": True, "posted": True}


def test_ac1_the_dispatchers_failed_session_reads_the_type_as_the_owner():
    bot = "hpw-automation[bot]"
    body = "## Blocked Declaration\nType: External\nDeclared by: dispatcher\nBlocks: #30 — x"
    comments = [{"body": body, "created_at": "2026-11-02T10:01:00Z", "user": {"login": bot, "type": "Bot"}},
                {"body": "/unblock", "created_at": "2026-11-02T10:02:00Z", "user": {"login": PO, "type": "User"}}]
    assert in_flight.failed_session_unblocked(comments, bot, PO)
    prose = {**comments[0], "body": "quoting `## Blocked Declaration` with Type: external\nDeclared by: dispatcher"}
    assert not in_flight.failed_session_unblocked([prose, comments[1]], bot, PO)


# ── AC 2: an open `Type: Decision` declaration starts no work ────────────────


@pytest.mark.parametrize("executor", ["claude-code-opus", "codex"])
def test_ac2_a_capital_d_decision_declaration_starts_nothing(executor, capsys):
    side = "codex" if executor == "codex" else "claude"
    assert started(story(executor=executor), capsys, side)  # the control: without it the story starts
    assert not started(story(executor=executor, comments=[(CAPITAL, 1)]), capsys, side)


# ── AC 3: no other module reads the heading or the type text on its own ──────

_OWN_READING = [
    re.compile(r"""["']## Blocked Declaration["']\s+(not\s+)?in\b"""),
    re.compile(r"""["']Type: (decision|dependency|external|conflict|resource)["']\s+(not\s+)?in\b"""),
    re.compile(r"""f["']Type: \{[a-z_]+\}["']\s+(not\s+)?in\b"""),
    re.compile(r"""re\.compile\(r?["'][^"']*Type:"""),
    re.compile(r"""re\.compile\(r?["'][^"']*## Blocked Declaration"""),
]


def _modules() -> list[Path]:
    src = REPO_ROOT / "src/headless_pr_workflow"
    return sorted([*(src / "dispatcher").glob("*.py"), *src.glob("codex_review_bookkeeping*.py")])


def test_ac3_no_module_but_the_owner_reads_the_declaration_on_its_own():
    owner_file = REPO_ROOT / "src/headless_pr_workflow/dispatcher/session_blocker.py"
    assert len(_modules()) > 10
    for path in _modules():
        if path == owner_file:
            continue
        text = path.read_text(encoding="utf-8")
        for pattern in _OWN_READING:
            assert not pattern.search(text), f"{path.name}: {pattern.pattern}"


def test_ac3_the_check_finds_the_copies_this_story_removed():
    old = ('if "## Blocked Declaration" in body and "Type: decision" in body:',
           'any(f"Type: {kind}" in body for kind in kinds)',
           '_TYPE_EXTERNAL = re.compile(r"^[ \\t]*Type:\\s*external\\b", re.M | re.I)')
    for line in old:
        assert any(p.search(line) for p in _OWN_READING), line


# ── AC 4: a planted owner reading reaches every place ────────────────────────


def test_ac4_a_planted_reading_reaches_every_place(monkeypatch, capsys):
    """Each place reads through the owner: a planted reading that calls a marked note a decision changes them all."""

    def planted(body: str) -> dict[str, Any] | None:
        return {"type": "decision", "declared_by": "claude-code"} if "PLANTED" in body else None

    for module in (session_blocker, notify, in_flight):
        monkeypatch.setattr(module, "read_declaration", planted)
    gw = story(comments=[("a note, PLANTED", 1), (DECISION, 2)])
    now = places(gw, capsys)
    assert now == expected(owner(gw.list_comments(STORY)))
    assert now == {"facts.decision_blocker": True, "facts.other_blocker": False, "board": True, "bookkeeping": True,
                   "notify.open": True, "notify.scan": True}  # fmt: skip
    assert not started(gw, capsys, "claude")
