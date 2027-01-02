"""Whether a decision-blocker, PO-blocker or closure notification is due, and which queued events are drained (issues #771, #772); a weekly catch-all sort blocker is never due (#1172)."""

# The one rule behind the Slack events ``decision_blocker`` and ``po_blocker`` (Epic #519 E1-E3, Feature #526). The Bash
# shims in ``scripts/dispatcher-invoke.sh`` read the story's comments, ask ``hpw dispatcher notify`` and send only what it
# returns, through ``scripts/dispatcher-notify-retry.sh`` and ``scripts/slack-notify.sh``; the Slack payload is built from
# the returned comment body by ``scripts/lib/decision-blocker.sh``.
#
# - ``scan``: after a failed executor session, the story's newest comment that is a ``## Blocked Declaration`` of
#   ``Type: decision`` is due. Conflict and dependency blockers never are.
# - weekly: in both modes, no event is due when the comment the mode picks is a trusted catch-all sort blocker with
#   ``Delivery: weekly list`` (``placement.is_weekly_sort_blocker``, issue #1172): the weekly placement list delivers it. In
#   ``scan`` an older declaration is never used instead. Every other decision blocker stays due.
# - escalation: a weekly sort blocker that is still open and has a trusted ``## Placement escalation`` with a
#   ``Delivery: immediate`` line after it (``placement.escalation_due``, issue #1173) is due in both modes, with the
#   oldest escalation's ``created_at`` as ``since`` and the blocker's body, so the event state sends it once.
# - ``open``: after a session that exited 0, the story's latest decision blocker is due while it is open (no standalone PO
#   ``/unblock`` line after it, the one open-blocker rule of ``session_blocker.py``); a lifted one is not announced again.
#   The event state of ``dispatcher-notify-retry.sh`` de-duplicates a blocker already registered.
# - ``po_blocker``: the event for a blocker the dispatcher posted, keyed by its ``created_at``; it carries the declaration's
#   next-step text without its label (``next_step.LABEL``).
# - ``catch_all_wait``, ``catch_all_overdue``, ``placement_list_missed``: the event contexts that
#   ``catch_all_age.queue`` registers (issues #1014, #1180); each row carries the ``issue`` and ``since`` that resolve it.
# - ``closure``: after a story finishes, whether its Feature (``feature_closure_confirmation``) and that Feature's Epic
#   (``epic_closure_approval``) are complete. The board is read through the gateway when the rule is asked, so stories
#   finished earlier in the same pass count; the stories listed as finished count as Done whatever the board says. The
#   standing catch-all Feature and Epic (``catch_all.py``, issue #550) never get an event.
# - ``drain_due``: queued events are delivered before the script replaces itself with the next story's run, never under
#   ``--dry-run``.
#
# Result words and exit codes: ``read`` (0), ``unreadable`` (3: the input is not a JSON array of comments).

from __future__ import annotations

import re
from typing import Any, Mapping

from ..catch_all import CATCH_ALL_EPIC, CATCH_ALL_FEATURE
from ..next_step import CLAUDE_CODE, CODEX, LABEL as NEXT_STEP_LABEL, render as render_next_step
from .facts import _FEATURE_GROUP, _PARENT_EPIC, _Facts
from .gateway import BoardCard, Gateway, GatewayError, mask_tokens
from .placement import is_weekly_sort_blocker, escalation_due
from .session_blocker import decide_open_blocker, placement_answers, read_declaration
from .write import Result, po_unblocks

BLOCK = "notify"
DECISION_EVENT = "decision_blocker"
PO_EVENT = "po_blocker"
FEATURE_EVENT = "feature_closure_confirmation"
EPIC_EVENT = "epic_closure_approval"
MODES = ("scan", "open")

def _body(comment: Mapping[str, Any]) -> str:
    return str(comment.get("body") or "")


def _is_decision_declaration(comment: Mapping[str, Any]) -> bool:
    """A ``Type: decision`` declaration, read by the one reading, ``session_blocker.read_declaration`` (#1122)."""

    declared = read_declaration(_body(comment))
    return declared is not None and declared["type"] == "decision"


def _po_unblock_after(comments: list[dict[str, Any]], po_login: str, since: str,
                      blocker: Mapping[str, Any] | None = None) -> str:
    """The time of the latest lift after ``since``: the PO's ``/unblock`` (``write.po_unblocks``) or, after a catch-all
    sort ``blocker``, the automation's placement answer (``session_blocker.placement_answers``, #1177); ``""`` without one."""

    found = [*po_unblocks(comments, po_login, since), *placement_answers(comments, blocker or {})]
    return max(str(c.get("created_at") or "") for c in found) if found else ""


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
    unblocked_at = _po_unblock_after(comments, facts.po_login, str(chosen.get("created_at") or ""), chosen)
    return {**chosen, "unblocked": open_one is None, "unblocked_at": unblocked_at}


def decision_blocker_due(comments: list[dict[str, Any]], mode: str, po_login: str) -> dict[str, Any] | None:
    """The comment a ``decision_blocker`` event is due for in ``mode`` (``scan`` or ``open``), or ``None``."""

    if mode == "scan":
        matching = [c for c in comments if _is_decision_declaration(c)]
        blocker = matching[-1] if matching else None
    else:
        blocker = latest_decision_blocker(comments, po_login)
        if blocker is not None and blocker["unblocked"]:
            blocker = None
    if blocker is None:
        return None
    if _waits_for_weekly_list(blocker, po_login):
        found = escalation_due(comments, po_login=po_login)
        if found is None or found["blocker"].get("html_url") != blocker.get("html_url"):
            return None
        return {**blocker, "created_at": found["escalation"].get("created_at")}  # the escalation asks at once (#1173)
    return blocker


def _waits_for_weekly_list(comment: Mapping[str, Any], po_login: str) -> bool:
    """A trusted catch-all sort blocker with ``Delivery: weekly list``: the weekly placement list delivers it (#1172)."""

    facts = _Facts(None, {"DECISION_BLOCKER_PO_LOGIN": po_login})  # type: ignore[arg-type]  # trust needs no gateway
    return facts.trusted(dict(comment)) and is_weekly_sort_blocker(_body(comment))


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


def catch_all_wait_event(repo: str, item: dict[str, Any], next_step: str) -> Result:
    """The ``catch_all_wait`` event context of one item of the catch-all age list (#1014); ``next_step`` loses its label."""

    context = {"issue": item["issue"], "issue_title": item["title"], "issue_url": f"https://github.com/{repo}/issues/{item['issue']}",
               "kind": item["kind"], "since": item["since"], "days": item["days"],
               "next_step": next_step.removeprefix(f"{NEXT_STEP_LABEL}: ")}  # fmt: skip
    return Result("catch-all-wait", "read", fields={"event": "catch_all_wait", "context": context}, block=BLOCK)


def _age_rows(repo: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per catch-all age item: ``issue``, ``title``, ``url``, whole ``days`` and ``since`` (the resolution key, #1180)."""

    return [{"issue": i["issue"], "title": i["title"], "url": f"https://github.com/{repo}/issues/{i['issue']}",
             "days": i["days"], "since": i["since"]} for i in items]  # fmt: skip


def catch_all_overdue_event(repo: str, week: str, list_url: str, items: list[dict[str, Any]], next_step: str) -> Result:
    """The ``catch_all_overdue`` context: the ``unanswered`` rows first delivered by the list of ``week`` (#1180, F19.3)."""

    rows = _age_rows(repo, items)
    context = {"week": week, "list_url": list_url, "count": len(rows), "rows": rows,
               "next_step": next_step.removeprefix(f"{NEXT_STEP_LABEL}: ")}  # fmt: skip
    return Result("catch-all-overdue", "read", fields={"event": "catch_all_overdue", "context": context}, block=BLOCK)


def placement_list_missed_event(repo: str, week: str, items: list[dict[str, Any]], next_step: str) -> Result:
    """The ``placement_list_missed`` context: the ``missed-delivery`` rows in the run's ISO ``week`` (#1180, F19.4)."""

    rows = _age_rows(repo, items)
    context = {"week": week, "count": len(rows), "rows": rows, "next_step": next_step.removeprefix(f"{NEXT_STEP_LABEL}: ")}
    return Result("placement-list-missed", "read", fields={"event": "placement_list_missed", "context": context}, block=BLOCK)


def drain_due(dry_run: bool) -> Result:
    """``notify drain-due``: queued events are delivered before the next story's run, never under ``--dry-run``."""

    return Result("drain-due", "read", fields={"due": not dry_run}, block=BLOCK)


# ── closure ───────────────────────────────────────────────────────────────────

def _first_number(pattern: re.Pattern[str], body: str) -> int | None:
    """The number of the first line of ``body`` that starts with the label of ``pattern`` (a quoted line does not count)."""

    match = pattern.search(body)
    return int(match.group(1)) if match else None


def _stories_of(cards: list[BoardCard], feature: int) -> list[BoardCard]:
    return [c for c in cards if c.number is not None and _first_number(_FEATURE_GROUP, c.body) == feature]


def _done(card: BoardCard, finished: set[int]) -> bool:
    return card.number in finished or card.status == "Done"


def _title(gateway: Gateway, number: int, kind: str) -> str:
    try:
        return gateway.issue_title(number) or f"{kind} #{number}"
    except GatewayError:
        return f"{kind} #{number}"


CLOSURE_THEN = (
    "the PO replies yes on GitHub once the technical summary appears and runs /verify-closure {n} again to close the issue; "
    "no sends it back for rework and leaves it open"
)


def _event(gateway: Gateway, repo: str, event: str, number: int, kind: str) -> dict[str, Any]:
    next_step = render_next_step(
        "/verify-closure", number, f"{CLAUDE_CODE} or {CODEX}",
        f"{CLOSURE_THEN.format(n=number)}")  # fmt: skip
    context = {
        f"{kind.lower()}_title": _title(gateway, number, kind),
        "summary_url": f"https://github.com/{repo}/issues/{number}",
        "issue": number,
        "next_step": next_step,
    }
    return {"event": event, "issue": number, "context": context}


def closure_decision(gateway: Gateway, repo: str, story: int, story_body: str, finished: set[int]) -> tuple[list[dict[str, Any]], list[str]]:
    """The closure events due after ``story`` finished and the log lines; raises ``GatewayError`` when the board cannot be read."""

    finished = finished | {story}
    feature = _first_number(_FEATURE_GROUP, story_body)
    if feature is None:
        return [], []
    cards = gateway.list_board_items().cards
    stories = _stories_of(cards, feature)
    if not stories or sum(_done(c, finished) for c in stories) < len(stories):
        return [], []
    events: list[dict[str, Any]] = []
    log: list[str] = []
    if feature == CATCH_ALL_FEATURE:
        log.append(f"Feature #{feature} is the standing catch-all Feature: no {FEATURE_EVENT}.")
    else:
        log.append(f"Feature #{feature}: all {len(stories)} stories Done. Queuing Slack notification ({FEATURE_EVENT}).")
        events.append(_event(gateway, repo, FEATURE_EVENT, feature, "Feature"))
    try:
        epic = _first_number(_PARENT_EPIC, gateway.issue_body(feature))
    except GatewayError:
        epic = None
    if epic is None:
        return events, log
    if epic == CATCH_ALL_EPIC:
        log.append(f"Epic #{epic} is the standing catch-all Epic: no {EPIC_EVENT}.")
        return events, log
    features = sorted({c.number for c in cards if c.number is not None and _first_number(_PARENT_EPIC, c.body) == epic})
    if not features:
        return events, log
    for number in features:
        group = _stories_of(cards, number)
        if group and sum(_done(c, finished) for c in group) < len(group):
            return events, log
    log.append(f"Epic #{epic}: all features complete. Queuing Slack notification ({EPIC_EVENT}).")
    events.append(_event(gateway, repo, EPIC_EVENT, epic, "Epic"))
    return events, log


def closure_result(gateway: Gateway, repo: str, story: int, story_body: str, finished: list[int], dry_run: bool) -> Result:
    """``notify closure``: ``events`` (event, issue, context) due after ``story`` finished, and the ``log`` lines to print."""

    if dry_run:
        feature = _first_number(_FEATURE_GROUP, story_body)
        log = [] if feature is None else [f"[DRY RUN] Would check feature #{feature} closure after #{story} Done"]
        return Result("closure", "read", fields={"events": [], "log": log}, block=BLOCK)
    try:
        events, log = closure_decision(gateway, repo, story, story_body, set(finished))
    except GatewayError as exc:
        return Result("closure", "unreadable", error=mask_tokens(f"board: {exc}"), fields={"events": [], "log": []}, block=BLOCK)
    return Result("closure", "read", fields={"events": events, "log": log}, block=BLOCK)
