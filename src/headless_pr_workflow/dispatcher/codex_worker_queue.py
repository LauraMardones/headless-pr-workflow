"""Queue and in-flight reading of the local Codex worker (#528): what it may claim and what is in flight.

Reads the ``executor:codex`` cards it may claim, the work it already has in flight, the blocking reviews that make
a fix round (#536) and the scheduler's new work (#535). Imports only ``codex_worker_state``; ``codex_worker``
re-exports every name.
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from ..review_policy import CODEX_BOT_LOGIN, CODEX_EXECUTOR_LABEL
from .admission import classify_executable_type, executable_stories, executor_labels
from .facts import linked_pr
from .gateway import Gateway, GatewayError
from .marker import Unreadable, resolve_login
from .write import _by, log, logins_of, trusted_logins
from .codex_worker_state import (COMMANDS, CONTINUE_STATUS, Mark, NewWork, parse_marks, REVIEW_STATUS,
                                 _SUMMARY_BLOCKERS, _SUMMARY_COMMAND, _SUMMARY_NEXT, TRUSTED_ASSOCIATIONS)


# ── reads ─────────────────────────────────────────────────────────────────────


def read_queue(gateway: Gateway, new_work: NewWork, login: str, po_login: str | None = None,
               env: Mapping[str, str] | None = None) -> list[dict[str, Any]]:  # fmt: skip
    """The eligible ``executor:codex`` items, in claim order; raises ``GatewayError`` or ``Unreadable``."""

    cards = gateway.list_board_items().cards
    return _queue(cards, new_work(), _in_flight_issues(gateway, cards, login, po_login, env))


def _codex_issues(cards: list[Any]) -> list[int]:
    """Every board issue that carries ``executor:codex``, whatever its status or state: where a run's claims can be."""

    return sorted({card.number for card in cards if card.number is not None and CODEX_EXECUTOR_LABEL in card.labels})


def _codex_card(card: Any, executable: set[int] | None = None) -> bool:
    """An open card of an executable Story, Task or Bug whose one ``executor:`` label is ``executor:codex``.

    ``executable``: the open issues ``executable_stories`` classifies as a Story, Task or Bug, with the native
    type (issue #712); without it the labels alone are classified."""

    if not (card.number is not None and card.state == "open"
            and executor_labels(card.labels) == [CODEX_EXECUTOR_LABEL.split(":", 1)[1]]):  # fmt: skip
        return False
    return card.number in executable if executable is not None else classify_executable_type(card.labels)[0]


def _new_work_card(card: Any, action: Mapping[str, Any]) -> bool:
    """The scheduler's new work for this worker: one ``executor:`` label, ``executor:codex``, and the facts' Story,
    Task or Bug type, as in ``choose_next`` (issue #712). An answer with no type (a test's) is classified by
    ``classify_executable_type``."""

    from .facts import STORY_TYPES

    kind = action.get("type")  # the facts' type, the one the scheduler decided with
    return (executor_labels(card.labels) == [CODEX_EXECUTOR_LABEL.split(":", 1)[1]]
            and (kind in STORY_TYPES if kind else classify_executable_type(card.labels)[0]))  # fmt: skip


def _in_flight_issues(gateway: Gateway, cards: list[Any], login: str, po_login: str | None = None,
                      env: Mapping[str, str] | None = None) -> set[int]:  # fmt: skip
    """The cards with work in flight on GitHub, by number.

    An In implementation card has work in flight with this account's claims or an open linked PR. An In review card
    has it only for a fix round (#894): the board keeps a reviewed, non-draft PR In review, so the worker finds the
    round from the PR's facts (``_review_fix_round``).
    """

    statuses = (CONTINUE_STATUS, REVIEW_STATUS)
    if not any(card.status in statuses and _codex_card(card, {card.number}) for card in cards):
        return set()
    # The type is classified as for new work: the type: label, else the issue's native type (Codex finding 3, #712).
    executable = {int(s["number"]) for s in executable_stories(gateway.list_open_issues())}
    shown = {card.number: card.status for card in cards if card.status in statuses and _codex_card(card, executable)}
    if not shown:
        return set()
    open_prs = gateway.list_open_prs()
    found: set[int] = set()
    for number, status in sorted(shown.items()):
        pr = linked_pr(open_prs, number)
        if status == CONTINUE_STATUS:
            if pr is not None or _own_marks(gateway, number, login):
                found.add(number)
        elif pr is not None and _review_fix_round(gateway, pr, _own_marks(gateway, number, login), po_login, env):
            found.add(number)
    return found


def _review_fix_round(gateway: Gateway, pr: Mapping[str, Any], marks: list[Mark], po_login: str | None,
                      env: Mapping[str, str] | None = None) -> bool:  # fmt: skip
    """Whether an In review card with the open linked ``pr`` has a fix round for this account (#894).

    Either this account's latest attempt is a fix round that has not handed off (an interrupted or waiting round
    resumes), or the PR's current head is the head of this account's latest ``done`` end and a blocking review names
    it (``blocking_heads``, the rule of ``fix_round_for``). A head that someone else pushed starts no round. Raises
    ``GatewayError`` when the reviews cannot be read.
    """

    attempts: dict[str, Mark] = {}
    for mark in marks:
        if mark.action == "claim" and re.fullmatch(r"[1-9][0-9]*", mark.fields.get("attempt", "")):
            attempts.setdefault(mark.fields["attempt"], mark)
    if attempts:
        number = max(attempts, key=int)
        latest = attempts[number]
        handed = any(m.action == "end" and m.fields.get("attempt") == number and m.fields.get("run") == latest.get("run")
                     and m.fields.get("result") == "done" for m in marks)  # fmt: skip
        if latest.get("fix") and not handed:
            return True
    done = [m.get("head") for m in marks if m.action == "end" and m.fields.get("result") == "done"]
    head = str((pr.get("head") or {}).get("sha") or "").lower()
    if not (done and done[-1] and head and done[-1].lower() == head):
        return False
    return head in blocking_heads(gateway, int(pr["number"]), po_login, env)


def _queue(cards: list[Any], new_work: list[dict[str, Any]], in_flight: set[int]) -> list[dict[str, Any]]:
    """Work in flight first (the resume pass comes before new work), then the scheduler's new work in its order.

    The worker has no order of its own (#712): ``new_work`` is ``scheduler.codex_queue``, and work in flight is
    listed by number. A ``hold`` entry of ``new_work`` (``scheduler_new_work``) is a story ``in_flight.resume_gate``
    stops (#1071): its ``implement`` entry is dropped and the gate's ``[RESUME SKIP]`` line logged, unless the
    scheduler's ``refine`` action replaces it.
    """

    by_number = {card.number: card for card in cards if card.number is not None and card.state == "open"}
    queue = [{"issue": card.number, "status": card.status, "command": "implement"}
             for card in sorted(cards, key=lambda c: c.number or 0) if card.number in in_flight]  # fmt: skip
    holds = {int(a["issue"]): a for a in new_work if a.get("kind") == "hold"}
    seen = {item["issue"] for item in queue}
    for action in new_work:
        issue = int(action["issue"])
        card = by_number.get(issue)
        if card is None or action.get("kind") not in COMMANDS or not _new_work_card(card, action):
            continue
        if issue in seen:
            if action["kind"] == "refine":
                # A stale spec record is refined before the work in flight continues (Codex finding 1, #712).
                next(item for item in queue if item["issue"] == issue)["command"] = "refine"
            continue
        seen.add(issue)
        queue.append({"issue": issue, "status": card.status, "command": action["kind"]})
    kept = []
    for item in queue:
        hold = holds.get(item["issue"])
        if hold is not None and item["command"] == "implement":
            log(str(hold.get("log") or f"[RESUME SKIP] #{item['issue']}: {hold.get('reason')}"))
            continue
        kept.append(item)
    return kept


def _own_marks(gateway: Gateway, issue: int, login: str) -> list[Mark]:
    return parse_marks([c for c in gateway.list_comments(issue) if _by(c, login)])


def blocking_review(review: Mapping[str, Any], po_login: str | None, env: Mapping[str, str] | None = None) -> bool:
    """A formal review with blockers from a trusted reviewer other than Codex (Codex Cloud findings never count).

    Trusted are the PO, the ``TRUSTED_ASSOCIATIONS`` and the dispatcher's own review accounts (#955): the App and
    the ``CODEX_BOOKKEEPING_LOGIN`` account of ``trusted_logins``, whose association is ``CONTRIBUTOR``.
    """

    user = review.get("user") or {}
    login = str(user.get("login") or "")
    if not login or login == CODEX_BOT_LOGIN:
        return False
    if not ((po_login and login == po_login) or login in logins_of(trusted_logins("", env))
            or str(review.get("author_association") or "") in TRUSTED_ASSOCIATIONS):  # fmt: skip
        return False
    if review.get("state") == "CHANGES_REQUESTED":
        return True
    body = str(review.get("body") or "")
    found = _SUMMARY_BLOCKERS.search(body)
    return bool(_SUMMARY_COMMAND.search(body) and _SUMMARY_NEXT.search(body) and found
                and found.group(1).lower() not in ("", "none"))  # fmt: skip


def blocking_heads(gateway: Gateway, pr: int, po_login: str | None,
                   env: Mapping[str, str] | None = None) -> list[str]:  # fmt: skip
    """The reviewed heads of ``pr`` with a blocking review, oldest first, each once; raises ``GatewayError``."""

    heads: list[str] = []
    for review in gateway.pr_reviews(pr):
        head = str(review.get("commit_id") or "").lower()
        if head and head not in heads and blocking_review(review, po_login, env):
            heads.append(head)
    return heads


# ── refine queue entry (#535) ─────────────────────────────────────────────────


def work_in_flight(gateway: Gateway, facts: Mapping[str, Any], env: Mapping[str, str]) -> list[int]:
    """The open stories, tasks and bugs with work in flight: the numbers ``plan_in_flight`` puts in
    ``in_implementation`` or ``in_flight`` (issue #711)."""

    plan = in_flight_lists(gateway, facts, env)
    return sorted({*plan["in_implementation"], *plan["in_flight"]})


def in_flight_lists(gateway: Gateway, facts: Mapping[str, Any], env: Mapping[str, str]) -> dict[str, list[int]]:
    """``plan_in_flight``'s ``in_implementation`` and ``in_flight`` lists, the scheduler's inputs (issue #712).

    A shim: it reads the open PRs and the comments of a story with no PR, passes them to the one in-flight rule
    (``in_flight.plan_in_flight``) and returns its answer. Open PRs or open issues that cannot be read raise
    ``GatewayError``; needed comments of a story with an open linked PR that cannot be read hold its WIP place
    (``comments_unreadable``, issue #1085); the comments of a story with no PR that cannot be read add no blocker
    for that story, as before. ``CODEX_BOOKKEEPING_LOGIN`` names the bookkeeping account whose findings make a fix round due; unset, it is
    the authenticated account (``marker.resolve_login``).
    """

    from .facts import DEFAULT_PO_LOGIN, STORY_TYPES, linked_pr
    from .in_flight import add_draft_events, plan_in_flight

    minutes = continue_after_minutes(env)
    unread: set[int] = set()
    open_prs = gateway.list_open_prs()
    routing = {s["number"]: s for s in executable_stories(gateway.list_open_issues())}
    try:
        dispatcher = resolve_login(gateway, "dispatcher", env)
        # The bookkeeping account defaults to the authenticated account, as everywhere (Codex finding on PR #728).
        bookkeeping = resolve_login(gateway, "bookkeeping", env)
    except Unreadable as exc:
        raise GatewayError("resolve the dispatcher and bookkeeping logins", str(exc)) from exc
    rows: list[dict[str, Any]] = []
    for entry in facts.get("issues") or []:
        number = entry.get("number")
        if not isinstance(number, int) or entry.get("type") not in STORY_TYPES:
            continue
        pr = linked_pr(open_prs, number)
        route = {k: v for k, v in routing.get(number, {}).items() if k in ("executors", "review_loop")}
        if pr is not None:
            # The comments inflight_compute reads: the story's and the PR's for a review-loop story (a fix round
            # due holds a WIP place, issue #578), the story's for any other draft, none otherwise. A failed read
            # holds the place as in the Actions plan (fail closed, issue #1085) rather than free it.
            row = {"number": number, "pr": _plan_pr(pr), **route}
            try:
                if route.get("review_loop"):
                    row["story_comments"] = gateway.list_comments(number)
                    row["pr_comments"] = gateway.list_comments(int(pr["number"]))
                elif row["pr"]["draft"]:
                    row["story_comments"] = gateway.list_comments(number)
            except GatewayError as exc:
                log(f"[CODEX-WORKER] Warning: could not read the comments of #{number} or PR #{pr['number']}; it "
                    f"holds a WIP place in this run: {exc}")  # fmt: skip
                row.update(story_comments=None, pr_comments=None, comments_unreadable=True)
            # Only a Claude draft can be continued (continue_reason), so only its head's check runs are read (#745).
            if row["pr"]["draft"] and row["pr"]["head"] and any(
                    str(e).startswith("claude-code-") for e in route.get("executors") or []):
                try:
                    row["check_runs"] = gateway.check_runs(str(row["pr"]["head"]))
                except GatewayError as exc:
                    log(f"[CODEX-WORKER] Warning: could not read the check runs of PR #{pr['number']}; its draft "
                        f"holds a WIP place: {exc}")  # fmt: skip
                    unread.add(number)
            rows.append(row)
            continue
        try:
            comments = gateway.list_comments(number)
        except GatewayError as exc:
            log(f"[CODEX-WORKER] Warning: could not read the comments of #{number}; its blockers are not checked: {exc}")
            continue
        rows.append({"number": number, "pr": None, **route, "story_comments": comments})
    po = (env.get("DECISION_BLOCKER_PO_LOGIN") or "").strip() or DEFAULT_PO_LOGIN
    add_draft_events(gateway, rows, po)  # a draft answered by the PO is continued, as in the Actions plan (#1051)
    plan = plan_in_flight(rows, dispatcher=dispatcher, bookkeeping=bookkeeping, po=po, continue_after_minutes=minutes)
    # A Claude draft whose check runs could not be read holds a WIP and file-overlap place: the worker may start
    # less than the Actions scheduler, never more (fail closed, issue #745).
    return {"in_implementation": sorted({*plan["in_implementation"], *unread}),
            "in_flight": sorted(set(plan["in_flight"]) - unread)}


def continue_after_minutes(env: Mapping[str, str]) -> int:
    """``CONTINUE_DRAFT_AFTER_MINUTES`` (a whole number of 1 or more, default 60); ``ValueError`` names it otherwise."""

    from .in_flight import DEFAULT_CONTINUE_AFTER_MINUTES

    raw = env.get("CONTINUE_DRAFT_AFTER_MINUTES")
    if raw is None or raw == "":
        return DEFAULT_CONTINUE_AFTER_MINUTES
    if not re.fullmatch(r"[1-9][0-9]*", raw):
        raise ValueError(f"CONTINUE_DRAFT_AFTER_MINUTES must be a whole number of one or more; got '{raw}'")
    return int(raw)


def _plan_pr(pr: Mapping[str, Any]) -> dict[str, Any]:
    """The linked-PR fields of a ``plan_in_flight`` row."""

    return {"number": pr.get("number"), "draft": bool(pr.get("draft")), "head": (pr.get("head") or {}).get("sha")}


def scheduler_new_work(gateway: Gateway, repo: str, env: Mapping[str, str]) -> NewWork:
    """The new-work source: ``scheduler.codex_queue``, the scheduler's refinement and implementation start of
    ``executor:codex`` stories in its order (issues #535, #712).

    It reads the facts and the scheduler limits like the Actions scheduler, and the in-implementation and in-flight
    lists from PR facts (``in_flight_lists``), as ``scripts/dispatcher-invoke.sh::ask_scheduler`` does; the board
    status counts for neither (ADR-010). Limits that cannot be used queue no new work (fail closed). Work in flight
    is held back by ``holds``, also with such limits; facts that cannot be read raise ``GatewayError``.
    """

    from .facts import read_facts
    from .scheduler import InvalidLimits, choose_next, codex_queue, load_limits

    def new_work() -> list[dict[str, Any]]:
        invalid = None
        try:
            limits = load_limits(env)
            continue_after_minutes(env)
        except InvalidLimits as exc:
            invalid = f"scheduler limits: {exc}"
        except ValueError as exc:
            invalid = str(exc)
        read = read_facts(gateway, repo, env=env)
        if read.result != "read":
            raise GatewayError("read scheduler facts", read.error or "unreadable")
        facts = read.to_dict()
        stopped = holds(facts)
        if invalid is not None:
            log(f"[CODEX-WORKER] no new work: {invalid}")
            return stopped
        plan = in_flight_lists(gateway, facts, env)
        first = choose_next(facts, in_implementation=plan["in_implementation"], in_flight=plan["in_flight"],
                            limits=limits, executor="codex")  # fmt: skip
        codex = {i.get("number") for i in facts.get("issues") or [] if i.get("executor") == CODEX_EXECUTOR_LABEL}
        failed = next((s for s in first.skipped if s.get("issue") in codex
                       and str(s.get("reason") or "").startswith("unreadable")
                       and "comments" not in str(s.get("reason"))), None)  # fmt: skip
        # A story whose spec record or facts cannot be read: report the failed read and start nothing (fail
        # closed). Comments that cannot be read only skip that story, as on the Actions path.
        if failed:
            raise GatewayError(f"read the facts of #{failed['issue']}", str(failed["reason"]))
        return stopped + codex_queue(facts, in_implementation=plan["in_implementation"], in_flight=plan["in_flight"],
                                     limits=limits)  # fmt: skip

    return new_work


def holds(facts: Mapping[str, Any]) -> list[dict[str, Any]]:
    """A ``hold`` entry for each ``executor:codex`` story of ``facts`` that the spec part of ``in_flight.resume_gate``
    stops (#1071): a stale spec record or a refinement older than the PO's ``/unblock``. ``_queue`` drops its work
    in flight, so the worker and the Actions resume pass give one answer; the rule has no copy here."""

    from .in_flight import resume_gate

    found: list[dict[str, Any]] = []
    for entry in facts.get("issues") or []:
        number = entry.get("number")
        if not isinstance(number, int) or entry.get("executor") != CODEX_EXECUTOR_LABEL:
            continue
        gate = resume_gate(number, facts=facts, read_facts=True)
        if not gate["allowed"]:
            found.append({"kind": "hold", "issue": number, "reason": gate["reason"], "log": gate["log"]})
    return found
