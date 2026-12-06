"""Whether a decision-blocker or PO-blocker notification is due, and which queued events are drained (issue #771).

The one rule behind the Slack events ``decision_blocker`` and ``po_blocker`` (Epic #519 E1-E3, Feature #526). The Bash
shims in ``scripts/dispatcher-invoke.sh`` read the story's comments, ask ``hpw dispatcher notify`` and send only what it
returns, through ``scripts/dispatcher-notify-retry.sh`` and ``scripts/slack-notify.sh``; the Slack payload is built from
the returned comment body by ``scripts/lib/decision-blocker.sh``.

- ``scan``: after a failed executor session, the story's newest comment that is a ``## Blocked Declaration`` of
  ``Type: decision`` is due. Conflict and dependency blockers never are.
- ``open``: after a session that exited 0, the story's latest decision blocker is due while it is open (no standalone PO
  ``/unblock`` line after it, the one open-blocker rule of ``session_blocker.py``); a lifted one is not announced again.
  The event state of ``dispatcher-notify-retry.sh`` de-duplicates a blocker already registered.
- ``po_blocker``: the event for a blocker the dispatcher posted, keyed by its ``created_at``; it carries the declaration's
  next-step text without its label (``next_step.LABEL``).
- ``drain_due``: queued events are delivered before the script replaces itself with the next story's run, never under
  ``--dry-run``.

Result words and exit codes: ``read`` (0), ``unreadable`` (3: the input is not a JSON array of comments).
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from ..next_step import LABEL as NEXT_STEP_LABEL
from .facts import _Facts
from .session_blocker import decide_open_blocker
from .write import Result

BLOCK = "notify"
DECISION_EVENT = "decision_blocker"
PO_EVENT = "po_blocker"
MODES = ("scan", "open")

_UNBLOCK_LINE = re.compile(r"^\s*/unblock\s*$")


def _body(comment: Mapping[str, Any]) -> str:
    return str(comment.get("body") or "")


def _is_decision_declaration(comment: Mapping[str, Any]) -> bool:
    body = _body(comment)
    return "## Blocked Declaration" in body and "Type: decision" in body


def _po_unblock_after(comments: list[dict[str, Any]], po_login: str, since: str) -> str:
    """The time of the PO's latest standalone ``/unblock`` line after ``since``, ``""`` when there is none."""

    times = [str(c.get("created_at") or "") for c in comments
             if str((c.get("user") or {}).get("login") or "") == po_login and str(c.get("created_at") or "") > since
             and any(_UNBLOCK_LINE.match(line) for line in _body(c).split("\n"))]  # fmt: skip
    return max(times, default="")


def latest_decision_blocker(comments: list[dict[str, Any]], po_login: str) -> dict[str, Any] | None:
    """The story's latest decision blocker (the comment plus ``unblocked`` and ``unblocked_at``), or ``None`` without one.

    Open or not is the one open-blocker rule for ``decision`` declarations (``decide_open_blocker``). When it finds an
    open one, that is the comment; otherwise the newest trusted decision declaration, as unblocked.
    """

    facts = _Facts(None, {"DECISION_BLOCKER_PO_LOGIN": po_login})  # type: ignore[arg-type]  # trust needs no gateway
    open_one = decide_open_blocker(facts, comments, types=("decision",))
    chosen = None
    if open_one is not None:
        matching = [c for c in comments if c.get("html_url") == open_one["url"] and c.get("created_at") == open_one["created_at"]]
        chosen = matching[-1] if matching else None
    else:
        trusted = [c for c in comments if _is_decision_declaration(c) and facts.trusted(c)]
        chosen = trusted[-1] if trusted else None
    if chosen is None:
        return None
    unblocked_at = _po_unblock_after(comments, facts.po_login, str(chosen.get("created_at") or ""))
    return {**chosen, "unblocked": open_one is None, "unblocked_at": unblocked_at}


def decision_blocker_due(comments: list[dict[str, Any]], mode: str, po_login: str) -> dict[str, Any] | None:
    """The comment a ``decision_blocker`` event is due for in ``mode`` (``scan`` or ``open``), or ``None``."""

    if mode == "scan":
        matching = [c for c in comments if _is_decision_declaration(c)]
        return matching[-1] if matching else None
    blocker = latest_decision_blocker(comments, po_login)
    if blocker is None or blocker["unblocked"]:
        return None
    return blocker


def decision_blocker_result(comments: Any, mode: str, po_login: str) -> Result:
    """``notify decision-blocker``: ``event`` is ``decision_blocker`` with the declaration's ``since`` and ``body``, or ``None``."""

    if not isinstance(comments, list) or not all(isinstance(c, dict) for c in comments):
        return Result("decision-blocker", "unreadable", error="input: the comments are not a JSON array of objects",
                      fields={"event": None}, block=BLOCK)  # fmt: skip
    due = decision_blocker_due(comments, mode, po_login)
    if due is None:
        return Result("decision-blocker", "read", fields={"event": None}, block=BLOCK)
    return Result("decision-blocker", "read", block=BLOCK,
                  fields={"event": DECISION_EVENT, "since": str(due.get("created_at") or ""), "body": _body(due)})  # fmt: skip


def latest_blocker_result(comments: Any, po_login: str) -> Result:
    """``notify latest-blocker``: ``blocker`` is the story's latest decision blocker or ``None``."""

    if not isinstance(comments, list) or not all(isinstance(c, dict) for c in comments):
        return Result("latest-blocker", "unreadable", error="input: the comments are not a JSON array of objects",
                      fields={"blocker": None}, block=BLOCK)  # fmt: skip
    return Result("latest-blocker", "read", fields={"blocker": latest_decision_blocker(comments, po_login)}, block=BLOCK)


def po_blocker_event(repo: str, issue: int, title: str, blocker_type: str, unblocked_when: str, state: str,
                     cause: str = "", next_step: str = "") -> Result:
    """``notify po-blocker``: the ``po_blocker`` event context; ``next_step`` loses its label (#606)."""

    next_step = next_step.removeprefix(f"{NEXT_STEP_LABEL}: ")
    context = {"story_title": title, "issue_url": f"https://github.com/{repo}/issues/{issue}", "blocker_type": blocker_type,
               "unblocked_when": unblocked_when, "state": state, "cause": cause, "next_step": next_step}  # fmt: skip
    return Result("po-blocker", "read", fields={"event": PO_EVENT, "context": context}, block=BLOCK)


def drain_due(dry_run: bool) -> Result:
    """``notify drain-due``: queued events are delivered before the next story's run, never under ``--dry-run``."""

    return Result("drain-due", "read", fields={"due": not dry_run}, block=BLOCK)
