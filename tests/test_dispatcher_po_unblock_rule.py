"""One reading of the PO's ``/unblock`` for every Python module (issue #1119, Feature #525 → F1.2, F1.4, F1.5).

``write.po_unblocks`` is the owner. AC 1: no other module under ``src/`` matches the line or repeats the account
and time test. AC 2: each place of the story's table answers as on ``6a8e788``; the ``_OLD_*`` functions are those
places as they read there, kept as the reference. AC 3: a planted owner answer reaches every place.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, cast

import pytest

from headless_pr_workflow import codex_review_bookkeeping as bookkeeping
from headless_pr_workflow.dispatcher import facts as facts_module
from headless_pr_workflow.dispatcher import failure_stop, implement_answer, notify, write
from headless_pr_workflow.dispatcher.facts import _Facts
from headless_pr_workflow.dispatcher.gateway import Gateway

REPO_ROOT = Path(__file__).resolve().parent.parent
PO = "the-po"
OTHER = "someone-else"
STORY = 1119
DECLARED = "2026-12-20T10:00:00Z"
REPLIED = "2026-12-20T10:01:00Z"
FIRST = "2026-12-20T10:05:00Z"
SECOND = "2026-12-20T10:10:00Z"
_LINE = re.compile(r"^\s*/unblock\s*$")  # the line of docs/PROJECT-STATUS.md, as on 6a8e788

DECLARATION = "\n".join([
    "## Blocked Declaration", "Type: decision", "Checked: docs/PROJECT-STATUS.md", "Question: Which way?", "Options:",
    "A) option A — consequence", "B) option B — consequence", "Recommendation: A",
    f"Declared by: claude-code (/implement #{STORY})",
    f"Next step A: `/unblock` (a reply on GitHub), then /implement {STORY} continues",
    f"Next step B: `/unblock` (a reply on GitHub), then /implement {STORY} continues",
])


def comment(body: str, at: str, login: str = PO, n: int = 0) -> dict[str, Any]:
    kind, association = ("Bot", "NONE") if login.endswith("[bot]") else ("User", "OWNER")
    return {"body": body, "created_at": at, "user": {"login": login, "type": kind}, "author_association": association,
            "html_url": f"https://github.com/o/r/issues/{STORY}#issuecomment-{n or at}"}  # fmt: skip


def story(*later: dict[str, Any]) -> list[dict[str, Any]]:
    """The declaration, the PO's answer naming a letter, then ``later``, in the order given."""

    return [comment(DECLARATION, DECLARED, "hpw-automation[bot]", 1), comment("Decision A", REPLIED, n=2), *later]


# (case, PO login, comments): the cases of AC 2.
CASES = [
    ("no-unblock", PO, story()),
    ("one", PO, story(comment("/unblock", FIRST))),
    ("two", PO, story(comment("/unblock", FIRST), comment("/unblock", SECOND))),
    ("at-the-declaration-time", PO, story(comment("/unblock", DECLARED))),
    ("another-account", PO, story(comment("/unblock", FIRST, OTHER))),
    ("word-in-prose", PO, story(comment("please /unblock this story", FIRST))),
    ("spaces-around-the-line", PO, story(comment("Thanks\n  \t/unblock \t\nbye", FIRST))),
    ("empty-po-login", "", story(comment("/unblock", FIRST))),
    ("not-in-time-order", PO, story(comment("/unblock", SECOND), comment("/unblock", FIRST))),
]


# ── the places as they read on 6a8e788 ──────────────────────────────────────


def _old_matches(c: dict[str, Any], po_login: str, since: str) -> bool:
    return (str((c.get("user") or {}).get("login") or "") == po_login and str(c.get("created_at") or "") > since
            and any(_LINE.match(line) for line in str(c.get("body") or "").split("\n")))  # fmt: skip


def _OLD_notify(comments: list[dict[str, Any]], po_login: str, since: str) -> str:
    return max((str(c.get("created_at") or "") for c in comments if _old_matches(c, po_login, since)), default="")


def _OLD_failure_stop(comments: list[dict[str, Any]], po_login: str, since: datetime) -> datetime | None:
    times = []
    for c in comments:
        at = failure_stop._time(c.get("created_at") or "")
        if (str((c.get("user") or {}).get("login") or "") == po_login and at is not None and at > since
                and any(_LINE.match(line) for line in str(c.get("body") or "").split("\n"))):  # fmt: skip
            times.append(at)
    return min(times) if times else None


def _OLD_facts(comments: list[dict[str, Any]], po_login: str, since: str) -> list[str]:
    return [str(c.get("created_at") or "") for c in comments if po_login and _old_matches(c, po_login, since)]


def _OLD_implement_answer(facts: Any, comments: list[dict[str, Any]], story_number: int) -> dict[str, Any] | None:
    ia = implement_answer
    declaration = ia.newest_decision_declaration(facts, comments)
    if declaration is None or not ia.implement_declaration(facts, declaration, story_number):
        return None
    since = ia._at(declaration)
    po = str(getattr(facts, "po_login", "") or "")
    replies = sorted((c for c in comments if po and write._author(c) == po and ia._at(c) > since), key=ia._at)
    letters: set[str] = set()
    reply = unblock = None
    for c in replies:
        named = {letter.lower() for letter in ia._DECISION_LETTER.findall(ia._body(c))}
        letters |= named
        if reply is None and named:
            reply = c
        if reply is not None and any(_LINE.match(line) for line in ia._body(c).split("\n")):
            unblock = c
            break
    if reply is None or unblock is None or len(letters) != 1:
        return None
    letter = letters.pop()
    steps = ia.next_steps(ia._body(declaration))
    written = next((k for k in steps if k.lower() == letter), None)
    if written is None or ia._SPEC_COMMAND.search(steps[written]):
        return None
    return {"letter": written, "declaration_url": declaration.get("html_url"), "declared_at": since,
            "reply_url": reply.get("html_url"), "unblocked_at": ia._at(unblock)}  # fmt: skip


def _OLD_bookkeeping(comments: list[dict[str, Any]], po_login: str) -> dict[str, Any] | None:
    declared = [c for c in comments if "## Blocked Declaration" in (c.get("body") or "")
                and "Type: decision" in (c.get("body") or "") and bookkeeping._trusted_declarer(c)]  # fmt: skip
    if not declared:
        return None
    latest = declared[-1]
    for c in comments:
        if (c.get("author") == po_login and (c.get("created_at") or "") > (latest.get("created_at") or "")
                and any(_LINE.match(line) for line in (c.get("body") or "").split("\n"))):  # fmt: skip
            return None
    return latest


# ── the places as they read now ─────────────────────────────────────────────


def _facts(po_login: str) -> _Facts:
    facts = _Facts(cast(Gateway, None), {"DECISION_BLOCKER_PO_LOGIN": po_login})
    facts.po_login = po_login  # the constructor puts the default in place of an empty login
    return facts


def book(comments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The comments in the shape the bookkeeping job reads them (``fetch_open_decision_blocker``)."""

    return [{"body": c["body"], "author": c["user"]["login"], "author_type": c["user"]["type"],
             "association": c["author_association"], "created_at": c["created_at"], "url": c["html_url"]}
            for c in comments]  # fmt: skip


def places(comments: list[dict[str, Any]], po_login: str, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    monkeypatch.setattr(bookkeeping, "_po_login", lambda: po_login)
    return {
        "notify": notify._po_unblock_after(comments, po_login, DECLARED),
        "failure_stop": failure_stop._first_unblock(comments, po_login, DECLARED),
        "facts": _facts(po_login)._unblock_times(comments, DECLARED),
        "implement_answer": implement_answer.candidate_answer(_facts(po_login), comments, STORY),
        "bookkeeping": bookkeeping.open_decision_blocker(book(comments)),
        "owner": write._po_unblocked_after(comments, po_login, DECLARED),
    }


def old_places(comments: list[dict[str, Any]], po_login: str, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    monkeypatch.setattr(bookkeeping, "_po_login", lambda: po_login)
    since = failure_stop._time(DECLARED)
    assert since is not None
    return {
        "notify": _OLD_notify(comments, po_login, DECLARED),
        "failure_stop": _OLD_failure_stop(comments, po_login, since),
        "facts": _OLD_facts(comments, po_login, DECLARED),
        "implement_answer": _OLD_implement_answer(_facts(po_login), comments, STORY),
        "bookkeeping": _OLD_bookkeeping(book(comments), po_login),
        "owner": any(_old_matches(c, po_login, DECLARED) for c in comments),
    }


# ── AC 1: one function ──────────────────────────────────────────────────────

PLACES = (notify, failure_stop, facts_module, implement_answer, bookkeeping)


def test_ac1_no_other_module_under_src_matches_the_unblock_line():
    owner = REPO_ROOT / "src/headless_pr_workflow/dispatcher/write.py"
    # The guard's copy patterns name ``_UNBLOCK_LINE`` to find copies of the rule (#1123); they do not apply it.
    copy_patterns = REPO_ROOT / "src/headless_pr_workflow/dispatcher/rules.py"
    for path in sorted((REPO_ROOT / "src").rglob("*.py")):
        if path == owner:
            continue
        text = path.read_text(encoding="utf-8")
        assert path == copy_patterns or "_UNBLOCK_LINE" not in text, path
        assert not re.search(r"/unblock\\s|\^\\s\*/unblock", text), path


@pytest.mark.parametrize("module", PLACES, ids=lambda m: m.__name__.rsplit(".", 1)[-1])
def test_ac1_every_place_reads_the_owner_function(module):
    assert module.po_unblocks is write.po_unblocks  # type: ignore[attr-defined]
    text = Path(cast(str, module.__file__)).read_text(encoding="utf-8")
    assert "def po_unblocks" not in text and ".match(line)" not in text


def test_ac1_the_owner_returns_the_po_unblock_comments_after_the_time_in_time_order():
    comments = story(comment("/unblock", SECOND, n=4), comment("/unblock", FIRST, OTHER), comment(" /unblock ", FIRST, n=3),
                     comment("/unblock", DECLARED, n=5))  # fmt: skip
    found = write.po_unblocks(comments, PO, DECLARED)
    assert [c["created_at"] for c in found] == [FIRST, SECOND]
    assert all(any(c is f for c in comments) for f in found)
    assert write.po_unblocks(comments, "", DECLARED) == []


def test_ac1_an_empty_po_login_matches_no_comment_without_an_author():
    """Before #1119 only ``facts`` failed closed here; the others matched a comment with no login."""

    orphan = {"body": "/unblock", "created_at": FIRST, "user": None}
    assert write.po_unblocks([orphan], "", DECLARED) == []
    assert write._po_unblocked_after([orphan], "", DECLARED) is False
    assert notify._po_unblock_after([orphan], "", DECLARED) == ""
    assert failure_stop._first_unblock([orphan], "", DECLARED) is None


# ── AC 2: the same answers as on 6a8e788 ────────────────────────────────────


@pytest.mark.parametrize("name, po_login, comments", CASES, ids=[c[0] for c in CASES])
def test_ac2_every_place_answers_as_before(name, po_login, comments, monkeypatch):
    now, before = places(comments, po_login, monkeypatch), old_places(comments, po_login, monkeypatch)
    # ``facts`` answers every time; its callers take the earliest or the latest, so the order is not part of it.
    now["facts"], before["facts"] = sorted(now["facts"]), sorted(before["facts"])
    assert now == before, name


def test_ac2_the_cases_cover_both_answers_in_every_place(monkeypatch):
    """The cases are not all alike: each place says yes for one of them and no for another."""

    answers = [places(comments, po_login, monkeypatch) for _, po_login, comments in CASES]
    for key in answers[0]:
        assert len({repr(a[key]) for a in answers}) > 1, key
    two = dict(zip([c[0] for c in CASES], answers))["not-in-time-order"]
    assert two["notify"] == SECOND and two["failure_stop"] == failure_stop._time(FIRST)
    assert two["implement_answer"]["unblocked_at"] == FIRST


# ── AC 3: a planted owner answer reaches every place ────────────────────────


def plant(monkeypatch: pytest.MonkeyPatch, answer: Callable[[list[Any]], list[Any]]) -> None:
    def planted(comments: Any, po_login: str, since: str) -> list[Any]:
        return answer(list(comments))

    monkeypatch.setattr(write, "po_unblocks", planted)
    for module in PLACES:
        monkeypatch.setattr(module, "po_unblocks", planted, raising=False)  # a place without it fails on the answer


def test_ac3_a_planted_unblock_reaches_every_place(monkeypatch):
    comments = story(comment("a note, no unblock line", FIRST, n=3))
    plant(monkeypatch, lambda found: [c for c in found if c["body"].startswith("a note")])
    now = places(comments, PO, monkeypatch)
    assert now["notify"] == FIRST
    assert now["failure_stop"] == failure_stop._time(FIRST)
    assert now["facts"] == [FIRST]
    assert now["implement_answer"] is not None and now["implement_answer"]["unblocked_at"] == FIRST
    assert now["bookkeeping"] is None
    assert now["owner"] is True


def test_ac3_a_planted_no_reaches_every_place(monkeypatch):
    comments = story(comment("/unblock", FIRST, n=3))
    plant(monkeypatch, lambda found: [])
    now = places(comments, PO, monkeypatch)
    assert now == {"notify": "", "failure_stop": None, "facts": [], "implement_answer": None,
                   "bookkeeping": book(comments)[0], "owner": False}  # fmt: skip
