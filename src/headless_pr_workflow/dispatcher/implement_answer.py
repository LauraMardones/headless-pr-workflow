"""The *``/implement`` answer* rule (issue #823, Feature #878 → F4.1, F4.4).

Decides whether a PO reply answers a decision blocker ``/implement`` declared on a story with a draft PR.
The rule is pure; ``read_implement_answer`` reads the PR's draft events only for a candidate answer (AC 5).
"""

# ``implement_declaration`` recognizes an ``/implement`` session's own decision declaration, a waiver blocker
# left out (#1065); #1052 reuses it for the open declaration. ``candidate_answer``, ``draft_at`` and ``decide_implement_answer`` get no
# gateway, use no model and write nothing; events that cannot be read count as not a draft.
#
# The trust rule and the ``/unblock`` line are the ones of ``facts.py`` and ``write.py``; the declaration
# lines are the ones of ``session_blocker.py``. ``facts.py`` and ``session_blocker.py`` import this module
# (#1051, #1052), so their names are imported inside the functions to keep the import graph acyclic.

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from .gateway import Gateway, GatewayError
from .write import _author, po_unblocks

_DECISION_LETTER = re.compile(r"^[ \t]*Decision[ \t]+([A-Za-z])\b", re.I | re.M)
_NEXT_STEP_LETTER = re.compile(r"^[ \t]*Next step ([A-Za-z]):[ \t]*(.*)$", re.M)
_SPEC_COMMAND = re.compile(r"(?<![\w/])/spec\b")
DRAFT_EVENTS = {"ready_for_review": True, "convert_to_draft": False}  # the draft state before the event


def _at(comment: Mapping[str, Any]) -> str:
    return str(comment.get("created_at") or "")


def _body(comment: Mapping[str, Any]) -> str:
    return str(comment.get("body") or "")


def _decision_declaration(facts: Any, comment: Mapping[str, Any]) -> bool:
    from .session_blocker import _DECLARATION, _TYPE_LINE

    body = _body(comment)
    kind = _TYPE_LINE.search(body)
    return bool(facts.trusted(comment) and _DECLARATION.search(body) and kind and kind.group(1).lower() == "decision")


def implement_declaration(facts: Any, comment: Mapping[str, Any], story: int) -> bool:
    """``comment`` is a trusted ``Type: decision`` declaration whose ``Declared by:`` names ``/implement [#]<story>``.

    The waiver blocker of a fix round (a ``Question:`` line with a form of "waive", ``implement.md`` step 17) is
    never one (issue #1065); a waiver named only in an option does not exclude a declaration.
    """

    from .session_blocker import _DECLARED_BY, _WAIVER_QUESTION

    declared_by = _DECLARED_BY.search(_body(comment))
    return (_decision_declaration(facts, comment) and declared_by is not None
            and not _WAIVER_QUESTION.search(_body(comment))
            and re.search(rf"(?<![\w/])/implement\s+#?{int(story)}\b", declared_by.group(1)) is not None)  # fmt: skip


def newest_decision_declaration(facts: Any, comments: Iterable[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The newest trusted ``Type: decision`` Blocked Declaration, whoever declared it, or ``None``."""

    found = None
    for comment in comments:
        if _decision_declaration(facts, comment) and (found is None or _at(comment) >= _at(found)):
            found = comment
    return found


def next_steps(body: str) -> dict[str, str]:
    """``{letter: text}`` of the declaration's ``Next step <letter>:`` lines, the letter as written."""

    return {match.group(1): match.group(2) for match in _NEXT_STEP_LETTER.finditer(body)}


def candidate_answer(facts: Any, comments: list[Mapping[str, Any]], story: int) -> dict[str, Any] | None:
    """The comment conditions of AC 1, or ``None`` when one fails.

    Returns ``{letter, declaration_url, declared_at, reply_url, unblocked_at}``: ``letter`` as the
    declaration's ``Next step`` line writes it, ``reply_url`` the first PO comment that names it, and
    ``unblocked_at`` the PO's first standalone ``/unblock`` line in or after that comment.
    """

    declaration = newest_decision_declaration(facts, comments)
    if declaration is None or not implement_declaration(facts, declaration, story):
        return None
    since = _at(declaration)
    po = str(getattr(facts, "po_login", "") or "")
    replies = sorted((c for c in comments if po and _author(c) == po and _at(c) > since), key=_at)
    unblocks = [id(c) for c in po_unblocks(comments, po, since)]
    letters: set[str] = set()
    reply: Mapping[str, Any] | None = None
    unblock: Mapping[str, Any] | None = None
    for comment in replies:
        named = {letter.lower() for letter in _DECISION_LETTER.findall(_body(comment))}
        letters |= named
        if reply is None and named:
            reply = comment
        if reply is not None and id(comment) in unblocks:
            unblock = comment
            break
    if reply is None or unblock is None or len(letters) != 1:
        return None
    letter = letters.pop()
    steps = next_steps(_body(declaration))
    written = next((k for k in steps if k.lower() == letter), None)
    if written is None or _SPEC_COMMAND.search(steps[written]):
        return None
    return {"letter": written, "declaration_url": declaration.get("html_url"), "declared_at": since,
            "reply_url": reply.get("html_url"), "unblocked_at": _at(unblock)}  # fmt: skip


def draft_at(events: Any, at: str, *, draft: bool) -> bool:
    """Whether the PR was a draft at ``at``, from its draft events and its current ``draft`` state (AC 2).

    The first draft event after ``at`` tells the state before it; with no later event the current state
    holds. Events that cannot be read (``None``, not a list, an entry without a known event or a time)
    count as not a draft.
    """

    if not isinstance(events, list):
        return False
    later: list[tuple[str, bool]] = []
    for event in events:
        if not isinstance(event, Mapping) or event.get("event") not in DRAFT_EVENTS or not event.get("created_at"):
            return False
        if str(event["created_at"]) > at:
            later.append((str(event["created_at"]), DRAFT_EVENTS[str(event["event"])]))
    return min(later)[1] if later else bool(draft)


def decide_implement_answer(candidate: Mapping[str, Any] | None, pr: Mapping[str, Any] | None,
                            events: Any) -> dict[str, Any] | None:  # fmt: skip
    """The *``/implement`` answer* with the PR number, or ``None``: the PR must be open and a draft at the ``/unblock``."""

    if candidate is None or pr is None or str(pr.get("state") or "open") != "open":
        return None
    at = str(candidate["unblocked_at"])
    if str(pr.get("created_at") or "") > at or not draft_at(events, at, draft=bool(pr.get("draft"))):
        return None
    return {**candidate, "pr": pr.get("number")}


def read_implement_answer(gateway: Gateway, facts: Any, story: int, comments: list[Mapping[str, Any]],
                          prs: list[Mapping[str, Any]]) -> dict[str, Any] | None:  # fmt: skip
    """``decide_implement_answer`` over the story's linked open PR in ``prs``; reads draft events only for a candidate."""

    from .facts import linked_pr

    candidate = candidate_answer(facts, comments, story)
    pr = linked_pr(prs, story) if candidate is not None else None
    if candidate is None or pr is None:
        return None
    try:
        events: Any = gateway.pr_draft_events(int(pr["number"]))
    except GatewayError:
        events = None
    return decide_implement_answer(candidate, pr, events)
