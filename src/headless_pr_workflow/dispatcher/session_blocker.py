"""Session-blocker rule: ``hpw dispatcher session-blocker read`` (issue #533, ADR-014)."""

# Decides, for a story whose ``/implement`` session ended without a linked open PR,
# whether the story has an open Blocked Declaration that the dispatcher did not
# post. ``open_session_blocker`` is pure: it gets no gateway, uses no model and
# writes nothing. ``read_session_blocker`` reads the story's comments once.
#
# A declaration counts when its comment is trusted (``_Facts.trusted``), carries a
# ``Type:`` line of a Blocked Status Protocol type and a ``Declared by:`` line that
# is not an automation value, and nothing lifts it: a PO ``/unblock`` line or a
# trusted ``Unblocked`` comment after it. The newest such declaration is reported.
#
# Issue #507: the rule also reports ``finding``: the newest trusted ``Command: implement`` Session Summary
# says ``Next: finding`` (a session that ended without a PR because its result is a finding) and no PO
# ``/unblock`` line follows it. An open blocker wins over a finding. ``open_session_finding`` is that rule;
# ``scripts/lib/in-flight.sh`` reaches it through ``plan_in_flight``.
#
# Result words and exit codes: ``read`` (0; ``outcome`` is ``open_blocker``, ``finding`` or
# ``none``), ``unreadable`` (3: the comments could not be read; the caller keeps
# its own blocker, so the rule fails closed).
#
# ``decide_open_blocker`` (issue #646) is the one rule "open blocker"; since
# #649 every caller reaches it: ``open_session_blocker`` here,
# ``status.other_blocker_open``, ``facts._Facts`` (``decision_blocker``, ``dependency_blocker``,
# ``other_blocker``, #1122), ``notify.latest_decision_blocker``,
# ``codex_review_bookkeeping.open_decision_blocker`` (#1122), and the
# shell through ``session-blocker decide`` (``conflict_round_rule`` in
# ``scripts/lib/conflict-round.sh`` and ``latest_decision_blocker_json`` in
# ``scripts/dispatcher-invoke.sh``). The declaration types, the declarers to leave out and the conflict
# round's head filter are caller inputs. ``hpw dispatcher session-blocker
# decide`` runs it over comments a caller already read (``--input``), ``open``
# over the story's comments read from GitHub. Both give ``read`` (0; ``outcome``
# ``open`` or ``none``) or ``unreadable`` (3; ``outcome`` ``unreadable``: the
# input or the comments could not be read, so the caller fails closed).
# Issue #1177: ``placement_answers`` is the second lift of a catch-all sort decision blocker: the automation account's
# ``## Placement answer`` that links the PO's reply on the catch-all Feature's issue. ``decide_open_blocker``,
# ``facts._Facts._unblock_times`` and ``notify._po_unblock_after`` read it, so the state and the time of the lift agree.
# ``read_declaration`` (issue #1122) is the one reading of whether a comment is a declaration and of which
# type; those callers, ``notify``'s ``scan`` and ``in_flight.failed_session_unblocked`` use it.
#
# Issue #709: ``post_implement_outcome`` is the one rule for what the end of an ``/implement`` session of a story on
# the Codex review loop leads to (no PR, a draft PR, a round that pushed nothing, or a hand-off), and
# ``no_push_round_expected`` the one rule for whether a fix round that pushed nothing is allowed; it recognizes a
# review request with ``review_policy.is_codex_review_request``. ``hpw dispatcher session-blocker outcome`` runs both
# over facts ``hand_off_to_codex_review_loop`` in ``scripts/dispatcher-invoke.sh`` read; that shim keeps the writes
# and the exit code.
#
# Issue #1052: with ``--pr``, ``read`` also reports ``own_decision``: the story's open trusted ``Type: decision``
# declaration by ``/implement <n>`` (``implement_answer.implement_declaration``, open by ``decide_open_blocker``), a
# waiver blocker left out. ``post_implement_outcome`` then gives a draft PR the outcome ``draft_own_decision``.
#
# Issue #684: ``blocker_declaration`` is the one rule for the blocker the dispatcher posts after a failed step (a conflict
# with the WIP limit or file overlap, a failed or stopped session, a caller-named type). ``hpw dispatcher session-blocker
# declare`` gives its body and the facts a caller registers; ``post_blocker`` in ``scripts/dispatcher-invoke.sh`` posts it.

from __future__ import annotations

import os
import re
from typing import Any, Iterable, Mapping

from ..catch_all import CATCH_ALL_FEATURE
from ..github.pr_context import TimelineEvent
from ..next_step import NextStepError, render
from ..review_policy import is_codex_review_request
from .facts import _Facts
from .gateway import Gateway, GatewayError
from .story_too_large import build_record, record_marker, record_text, unreadable_record
from .write import Result, _by, _po_unblocked_after, by_app, log

BLOCK = "session-blocker"
OPERATION = "read"

BLOCKED_TYPES = ("decision", "dependency", "external", "conflict", "resource")
# The automation values of ``Declared by:``: DECLARED_BY of scripts/dispatcher-invoke.sh and of codex_review_bookkeeping.py.
AUTOMATION_DECLARERS = ("dispatcher", "codex-review-bookkeeping")
_TYPE_LINE = re.compile(r"^[ \t]*Type:\s*([A-Za-z]+)\b", re.M)
_DECLARED_BY = re.compile(r"^[ \t]*Declared by:[ \t]*(.+?)[ \t]*$", re.M)
_UNBLOCKED_LINE = re.compile(r"^\s*Unblocked\b(?!\s+when\b)", re.M | re.I)
_DECLARATION = re.compile(r"^## Blocked Declaration", re.M)
_SUMMARY_COMMAND_IMPLEMENT = re.compile(r"^[ \t]*Command:[ \t]*implement[ \t]*$", re.M | re.I)
_SUMMARY_NEXT = re.compile(r"^[ \t]*Next:[ \t]*([A-Za-z]+)[ \t]*$", re.M | re.I)
_TURN_BUDGET = re.compile(r"turn limit\s+(\d+),\s*hand-off at\s+(\d+)", re.I)
_MARKER_HEAD = re.compile(r"<!-- hpw:dispatcher [^>]*\bhead=([0-9a-fA-F]+)")
# implement.md step 17's waiver blocker; ``implement_answer.implement_declaration`` is its one reader (#1065)
_ANSWER_REPLY = re.compile(
    rf"^[ \t]*Reply:[ \t]*https://github\.com/[^/\s]+/[^/\s]+/issues/{CATCH_ALL_FEATURE}#issuecomment-(\d+)[ \t]*$", re.M)
_ANSWER_DECISION = re.compile(r"^[ \t]*Decision[ \t]+[A-Za-z][ \t]*$", re.M)
_WAIVER_QUESTION = re.compile(r"^[ \t]*Question:.*\bwaiv", re.M | re.I)


def read_declaration(body: str) -> dict[str, str | None] | None:
    """Whether ``body`` is a Blocked Declaration, as ``{type, declared_by}``, or ``None`` (issue #1122).

    The one reading of the declaration format (``PROJECT-STATUS.md`` → Declaration format): a line that starts with
    the ``## Blocked Declaration`` heading; ``type`` is the first ``Type:`` line in lower case and ``declared_by`` the
    first ``Declared by:`` line (``None`` without one). Prose that quotes the heading inside a line is no declaration.
    Whether it is open is ``decide_open_blocker``'s question.
    """

    if not _DECLARATION.search(body):
        return None
    type_match, by_match = _TYPE_LINE.search(body), _DECLARED_BY.search(body)
    return {"type": type_match.group(1).lower() if type_match else None,
            "declared_by": by_match.group(1) if by_match else None}  # fmt: skip


def _lifts(body: str) -> bool:
    """A trusted ``Unblocked`` comment that is not itself a declaration (its ``Unblocked when:`` field is no resolution)."""

    return "## Blocked Declaration" not in body and _UNBLOCKED_LINE.search(body) is not None


def placement_answers(comments: Iterable[Mapping[str, Any]], blocker: Mapping[str, Any]) -> list[Mapping[str, Any]]:
    """The ``## Placement answer`` comments that lift ``blocker`` as a PO ``/unblock`` does, in time order (issue #1177).

    Only a catch-all sort decision blocker (``placement._is_sort_blocker``) is lifted. An answer counts when it is by
    the automation account (``write.by_app``: ``APP_LOGIN``, no other login), comes strictly after the blocker, has the
    ``## Placement answer`` heading line, the ``placement`` answer marker, a ``Reply:`` line that links a comment on the
    catch-all Feature's issue whose id is the marker's ``reply=``, and a ``Decision <letter>`` line. Pure: the PO's
    reply is not read again here; the resumed session does that.
    """

    from .placement import _ANSWER_MARKER, ANSWER_HEADING, _is_sort_blocker  # placement imports this module

    if not _is_sort_blocker(str(blocker.get("body") or "")):
        return []
    since = str(blocker.get("created_at") or "")
    heading = re.compile(rf"^{re.escape(ANSWER_HEADING)}[ \t]*$", re.M)
    found = []
    for comment in comments:
        body = str(comment.get("body") or "")
        marker, reply = _ANSWER_MARKER.search(body), _ANSWER_REPLY.search(body)
        if (by_app(comment) and str(comment.get("created_at") or "") > since and heading.search(body)
                and marker and reply and marker.group(1) == reply.group(1) and _ANSWER_DECISION.search(body)):
            found.append(comment)
    return sorted(found, key=lambda c: str(c.get("created_at") or ""))


def open_session_blocker(facts: _Facts, comments: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The newest open non-dispatcher Blocked Declaration as ``{type, declared_by, url, created_at}``, or ``None``.

    A thin shim (issue #649): ``decide_open_blocker`` decides, with the automation declarers left out as this
    caller's input (#556 → Decisions, case (7)). A declaration without a ``Declared by:`` line is no session
    blocker: it names no declarer to leave out.
    """

    named = [c for c in comments
             if (declared := read_declaration(str(c.get("body") or ""))) is None or declared["declared_by"]]
    return decide_open_blocker(facts, named, exclude_declarers=AUTOMATION_DECLARERS)


def open_session_finding(facts: _Facts, comments: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The open finding as ``{url, created_at}``, or ``None`` (issue #507).

    The newest trusted ``## Session Summary`` with ``Command: implement`` decides: ``Next: finding`` makes the
    story's result a finding, any other ``Next:`` (a later session that opened a PR) supersedes it. A later
    standalone PO ``/unblock`` line lifts it. Pure: no gateway, no model, no write.
    """

    newest: dict[str, Any] | None = None
    for comment in comments:
        body = str(comment.get("body") or "")
        if not (facts.trusted(comment) and "## Session Summary" in body and _SUMMARY_COMMAND_IMPLEMENT.search(body)):
            continue
        if newest is None or str(comment.get("created_at") or "") >= str(newest.get("created_at") or ""):
            newest = comment
    if newest is None:
        return None
    next_match = _SUMMARY_NEXT.search(str(newest.get("body") or ""))
    if not next_match or next_match.group(1).lower() != "finding":
        return None
    since = str(newest.get("created_at") or "")
    if facts.po_login and _po_unblocked_after(comments, facts.po_login, since):
        return None
    return {"url": newest.get("html_url"), "created_at": since}


def turn_budget_handoff(facts: _Facts, comments: list[dict[str, Any]]) -> dict[str, int] | None:
    """``{limit, handoff}`` when the newest trusted ``Command: implement`` Session Summary is ``Next: implementation``
    and names ``turn limit <limit>, hand-off at <handoff>`` (``.claude/commands/implement.md`` step 14), else ``None``
    (issue #813). Pure: no gateway, no model, no write."""

    newest: dict[str, Any] | None = None
    for comment in comments:
        body = str(comment.get("body") or "")
        if not (facts.trusted(comment) and "## Session Summary" in body and _SUMMARY_COMMAND_IMPLEMENT.search(body)):
            continue
        if newest is None or str(comment.get("created_at") or "") >= str(newest.get("created_at") or ""):
            newest = comment
    body = str((newest or {}).get("body") or "")
    next_match = _SUMMARY_NEXT.search(body)
    budget = _TURN_BUDGET.search(body)
    if not (next_match and next_match.group(1).lower() == "implementation" and budget):
        return None
    return {"limit": int(budget.group(1)), "handoff": int(budget.group(2))}


def open_implement_declaration(facts: _Facts, comments: list[dict[str, Any]], story: int) -> dict[str, Any] | None:
    """The story's open ``Type: decision`` declaration by ``/implement <story>`` as ``{url, declared_by, created_at}``,
    or ``None`` (issue #1052). ``implement_declaration`` (#823) says who declared it and leaves out the waiver blocker of
    a fix round (a ``Question:`` line with a form of "waive", #1065), and ``decide_open_blocker`` whether it is open; a
    declaration of anyone else does not count. Pure: no gateway, no model, no write."""

    from .implement_answer import implement_declaration

    def kept(comment: dict[str, Any]) -> bool:
        body = str(comment.get("body") or "")
        return not _DECLARATION.search(body) or implement_declaration(facts, comment, story)

    found = decide_open_blocker(facts, [c for c in comments if kept(c)], types=("decision",),
                                exclude_declarers=AUTOMATION_DECLARERS)  # fmt: skip
    return None if found is None else {key: found[key] for key in ("url", "declared_by", "created_at")}


def _story_too_large(gateway: Gateway, facts: _Facts, story: int, pr: int, comments: list[dict[str, Any]],
                     pr_comments: list[dict[str, Any]] | None) -> dict[str, Any]:
    """The planned-handoff record (issue #730): a fact that cannot be read is written ``unreadable``."""

    def read(what: Any) -> Any:
        try:
            return what()
        except GatewayError as exc:
            log(f"[SESSION-BLOCKER] story-too-large fact unreadable: {exc}")
            return None

    return build_record(story, read(lambda: gateway.issue_body(story)), read(lambda: gateway.pr_files(pr)),
                        None if pr_comments is None else [*comments, *pr_comments], facts.trusted)


def read_session_blocker(gateway: Gateway, story: int, *, env: Mapping[str, str] | None = None,
                         pr: int | None = None) -> Result:
    env = os.environ if env is None else env
    pr_error: GatewayError | None = None
    try:
        comments = gateway.list_comments(story)
    except GatewayError as exc:
        log(f"[SESSION-BLOCKER] unreadable: {exc}")
        return Result(OPERATION, "unreadable", error=str(exc), fields={"outcome": "none"}, block=BLOCK)
    try:
        pr_comments: list[dict[str, Any]] | None = gateway.list_comments(pr) if pr else []
    except GatewayError as exc:
        pr_error, pr_comments = exc, None
    facts = _Facts(gateway, env)
    if pr:
        budget = turn_budget_handoff(facts, [*comments, *(pr_comments or [])])
        if budget is None and pr_error is not None:
            log(f"[SESSION-BLOCKER] unreadable: {pr_error}")
            return Result(OPERATION, "unreadable", error=str(pr_error), fields={"outcome": "none"}, block=BLOCK)
        if budget:
            budget["record"] = _story_too_large(gateway, facts, story, pr, comments, pr_comments)
        own = open_implement_declaration(facts, list(comments), story)
        return Result(OPERATION, "read", fields={"outcome": "none", **({"turn_budget": budget} if budget else {}),
                                                 **({"own_decision": own} if own else {})}, block=BLOCK)  # fmt: skip
    blocker = open_session_blocker(facts, list(comments))
    if blocker is not None:
        return Result(OPERATION, "read", fields={"outcome": "open_blocker", **blocker}, block=BLOCK)
    finding = open_session_finding(facts, list(comments))
    if finding is not None:
        return Result(OPERATION, "read", fields={"outcome": "finding", **finding}, block=BLOCK)
    return Result(OPERATION, "read", fields={"outcome": "none"}, block=BLOCK)


def _declared_by_any(declared_by: str, declarers: Iterable[str]) -> bool:
    name = declared_by.strip().lower()
    return any(name == value.lower() or name.startswith(f"{value.lower()} ") for value in declarers)


def _stale_for_head(comment: dict[str, Any], bot: str, head: str) -> bool:
    """A declaration of ``bot`` whose dispatcher markers all name another head (the conflict round's filter)."""

    if not (bot and head and _by(comment, bot)):
        return False
    heads = [h.lower() for h in _MARKER_HEAD.findall(str(comment.get("body") or ""))]
    return bool(heads) and head.lower() not in heads


def decide_open_blocker(
    facts: _Facts, comments: list[dict[str, Any]], *, types: Iterable[str] | None = BLOCKED_TYPES,
    exclude_declarers: Iterable[str] = (), bot: str = "", head: str = "", refine_pass_at: str = "",
    po_unblock: bool = True,
) -> dict[str, Any] | None:
    """The newest open Blocked Declaration as ``{type, declared_by, url, created_at}``, or ``None`` (issue #646).

    A declaration counts when its comment is trusted (``facts.trusted``, or the ``bot`` login), has a
    ``## Blocked Declaration`` heading and a ``Type:`` in ``types`` (``None``: any declaration, with or
    without a ``Type:`` line), and its ``Declared by:`` is not one of ``exclude_declarers``. An automation
    declaration counts unless the caller leaves it out (#556 → Decisions, case (7)). With ``bot`` and
    ``head``, a declaration of ``bot`` whose dispatcher markers all name another head does not count.

    It stays open until a later standalone PO ``/unblock`` line lifts it (every type), or, for every
    type except ``decision``, a later trusted ``Unblocked`` comment (``PROJECT-STATUS.md`` → Resolution).
    A catch-all sort decision blocker is also lifted by the automation's ``placement_answers`` (#1177).
    ``refine_pass_at``: the time of a passing refine Session Summary, which lifts an earlier
    ``dependency`` declaration (#529). Pure: no gateway, no model, no write.
    """

    wanted = None if types is None else {t.lower() for t in types}
    excluded = list(exclude_declarers)
    found: dict[str, Any] | None = None
    for comment in comments:
        body = str(comment.get("body") or "")
        trusted = facts.trusted(comment) or bool(bot) and _by(comment, bot)
        declared = read_declaration(body)
        if not (trusted and declared):
            continue
        kind, declared_by = declared["type"], declared["declared_by"]
        if wanted is not None and kind not in wanted:
            continue
        if (declared_by and excluded and _declared_by_any(declared_by, excluded)) or _stale_for_head(comment, bot, head):
            continue
        since = str(comment.get("created_at") or "")
        if po_unblock and (facts.po_login and _po_unblocked_after(comments, facts.po_login, since)
                           or kind == "decision" and placement_answers(comments, comment)):
            continue
        if kind != "decision" and any(
            facts.trusted(c) and str(c.get("created_at") or "") > since and _lifts(str(c.get("body") or ""))
            for c in comments
        ):
            continue
        if kind == "dependency" and refine_pass_at and refine_pass_at > since:
            continue
        if found is None or since >= found["created_at"]:
            found = {"type": kind, "declared_by": declared_by, "url": comment.get("html_url"), "created_at": since}
    return found


def _open_result(operation: str, blocker: dict[str, Any] | None) -> Result:
    if blocker is None:
        return Result(operation, "read", fields={"outcome": "none"}, block=BLOCK)
    return Result(operation, "read", fields={"outcome": "open", **blocker}, block=BLOCK)


def _unreadable(operation: str, error: str) -> Result:
    return Result(operation, "unreadable", error=error, fields={"outcome": "unreadable"}, block=BLOCK)


def decide_open_blocker_result(facts: _Facts, comments: Any, **inputs: Any) -> Result:
    """``session-blocker decide``: the rule over comments a caller already read; a non-list input is unreadable."""

    if not isinstance(comments, list) or not all(isinstance(c, dict) for c in comments):
        return _unreadable("decide", "input: the comments are not a JSON array of objects")
    return _open_result("decide", decide_open_blocker(facts, comments, **inputs))


def read_open_blocker(gateway: Gateway, story: int, *, env: Mapping[str, str] | None = None, **inputs: Any) -> Result:
    """``session-blocker open``: the rule over the story's comments; a failed read is unreadable (fail closed)."""

    env = os.environ if env is None else env
    try:
        comments = gateway.list_comments(story)
    except GatewayError as exc:
        log(f"[SESSION-BLOCKER] open: unreadable: {exc}")
        return _unreadable("open", str(exc))
    return _open_result("open", decide_open_blocker(_Facts(gateway, env), list(comments), **inputs))


# ── After /implement (issue #709) ────────────────────────────────────────────

WAITING_FOR_PO = "waiting for the PO's decision"
POST_WAIVER = "post-waiver round: the PO's /unblock follows the decision blocker"
OUTCOMES = ("open_blocker", "finding", "no_pr", "draft_conflict", "draft", "draft_own_decision", "draft_pending", "waits_for_po",
            "missing_request", "pushed_nothing", "hand_off")  # fmt: skip


PENDING_STATUSES = ("queued", "in_progress")


def _pytest_pending(check_runs: Any) -> bool:
    """The newest ``pytest`` check run (``conflict_round.newest_run``, #1124) of the head's check-runs document is
    queued or in progress; red, absent and an unreadable document (``None``) are not pending (issue #841)."""

    from .conflict_round import newest_run  # the one newest-run selection (#1124); conflict_round imports this module

    newest = newest_run(check_runs) if isinstance(check_runs, Mapping) else None
    return newest is not None and newest.get("status") in PENDING_STATUSES


def _review_request_after(comments: list[Any] | None, since: str) -> bool:
    """A PR conversation comment created after ``since`` that ``is_codex_review_request`` recognizes."""

    return any(
        isinstance(c, Mapping) and str(c.get("created_at") or "") > since
        and is_codex_review_request(TimelineEvent(kind="comment", author_type=str((c.get("user") or {}).get("type") or ""),
                                                  body=str(c.get("body") or "")))
        for c in comments or []
    )  # fmt: skip


def no_push_round_expected(blocker: Mapping[str, Any] | None, blocker_before: str, fix_markers: list[Any] | None,
                           pr_comments: list[Any] | None) -> dict[str, Any]:
    """Whether a fix round that pushed no commit is expected (issue #357): ``{expected, reason, missing_request}``.

    ``blocker`` is the story's latest decision blocker (``latest_decision_blocker_json``: ``created_at``,
    ``unblocked``, ``unblocked_at``), ``blocker_before`` its ``created_at`` before the session. Expected when a
    decision blocker declared during the session is still open (only Out of scope findings remain), or when the
    PO's ``/unblock`` follows it (the post-waiver round) while no later bookkeeping findings marker
    (``fix_markers``) moved the story back and a fresh review request follows the ``/unblock``. The post-waiver round
    without that request is ``missing_request``. Unreadable markers (``None``) expect nothing; unreadable PR comments
    (``None``) hold no request.
    """

    out: dict[str, Any] = {"expected": False, "reason": "", "missing_request": False}
    if not isinstance(blocker, Mapping):
        return out
    if blocker.get("unblocked") is True:
        since = str(blocker.get("unblocked_at") or "")
        if not isinstance(fix_markers, list) or any(
                isinstance(m, Mapping) and str(m.get("created_at") or "") > since for m in fix_markers):
            return out
        if not _review_request_after(pr_comments, since):
            return {**out, "missing_request": True}
        return {**out, "expected": True, "reason": POST_WAIVER}
    if str(blocker.get("created_at") or "") != blocker_before:
        return {**out, "expected": True, "reason": WAITING_FOR_PO}
    return out


def _pr_marker(pr: Mapping[str, Any]) -> str:
    """The fix-round attempt marker of the PR's head (``dispatcher_marker "action=fix-round-attempt pr=<n> head=<sha>"``)."""
    return f"<!-- hpw:dispatcher action=fix-round-attempt pr={pr.get('number')} head={pr.get('head') or ''} -->"


def _blocker_post(*, failed: bool = False, marker: str = "", reason: str = "", unblocked_when: str = "",
                  next_step: tuple[str, str, str, str] | None = None) -> dict[str, Any]:
    """A blocker to post: the arguments of ``post_mid_cycle_blocker`` (``failed`` adds the failure-stop markers)."""
    command, number, where, then = next_step or ("", "", "", "")
    return {"failed": failed, "marker": marker, "reason": reason, "unblocked_when": unblocked_when, "state": "",
            "next": [command, number, where, then]}


def continues_draft(executor: Any) -> bool:
    """Whether the dispatcher's continue step starts for the story's executor (``in_flight.continue_reason``: only a
    ``claude-code-`` label); an absent or unreadable executor keeps the manual ``/implement`` text (issue #880)."""

    return isinstance(executor, str) and executor.startswith("claude-code-")


def draft_continue_parts(issue: Any, pr: Any) -> dict[str, Any]:
    """The unblock condition and next step of a mid-cycle blocker on a stopped dispatcher draft (issue #880): the PO's
    ``/unblock`` reply, after which the dispatcher continues ``/implement`` on the same branch and draft PR. The PO is
    never told to run ``/implement``: a manual session leaves a head with no merge owner (#724)."""

    return {"unblocked_when": f"the PO replies /unblock on #{issue}; the dispatcher then continues /implement {issue} "
                              f"on the same branch and PR #{pr}",
            "next_step": ("/unblock", str(issue), "a reply on GitHub",
                          f"the dispatcher continues /implement {issue} on draft PR #{pr} on its next run")}


def _post_for(outcome: str, facts: Mapping[str, Any], fields: Mapping[str, Any]) -> dict[str, Any]:
    """What the dispatcher posts for ``outcome`` (issue #777): ``log`` (stdout lines), ``error`` (a stderr line),
    ``note`` (a story comment recording the fix-round attempt, or ``null``) and ``blocker`` (``null``, or the parts of
    the blocker to post: ``failed``, ``marker``, ``reason``, ``unblocked_when``, ``state``, ``next`` = command, number,
    where, then). A blocker means the shim exits 1; ``blocker_declaration`` renders the next-step line."""

    issue = facts.get("issue")
    pr = facts.get("pr") if isinstance(facts.get("pr"), Mapping) else {}
    n, head = pr.get("number"), str(pr.get("head") or "")
    short = head[:7]
    session = facts.get("session") if isinstance(facts.get("session"), Mapping) else {}
    post: dict[str, Any] = {"log": [], "error": None, "note": None, "blocker": None}
    if outcome == "open_blocker":
        post["log"] = [f"[HANDOFF] #{issue}: /implement ended without a PR; open Blocked Declaration (Type: {session.get('type')}) "
                       f"from {session.get('declared_by')}: {session.get('url')}; no dispatcher blocker"]
    elif outcome == "finding":
        post["log"] = [f"[HANDOFF] #{issue}: /implement ended without a PR; finding recorded in {session.get('url')}; "
                       "no dispatcher blocker, ready to read and close"]
    elif outcome == "no_pr":
        post["error"] = f"Error: No linked open PR found for #{issue} after /implement."
        post["blocker"] = _blocker_post(failed=True)
    elif outcome == "draft_conflict":
        post["error"] = (f"Error: PR #{n} for #{issue} is still a draft after /implement: it conflicts with main, "
                         "so no CI run can start.")
        reason = (f"PR #{n} conflicts with main (merge conflict with main); GitHub starts no CI run for a conflicting PR, "
                  "so the required pytest check cannot run until it is resolved")
        if continues_draft(facts.get("executor")):
            post["blocker"] = _blocker_post(reason=reason, **draft_continue_parts(issue, n))
        else:
            post["blocker"] = _blocker_post(
                reason=reason, unblocked_when="the PR branch is merged with main and the conflict resolved",
                next_step=("/implement", str(issue), CLAUDE_OR_CODEX,
                           f"the PR conflict with main is resolved on the PR branch; the PO then replies /unblock on #{issue} "
                           "and the dispatcher resumes the story"))
    elif outcome == "draft_own_decision":
        own = session.get("own_decision") if isinstance(session.get("own_decision"), Mapping) else {}
        post["log"] = [f"[HANDOFF] #{issue}: /implement stopped for its own decision blocker on draft PR #{n}: "
                       f"{own.get('url')}; no dispatcher blocker"]
    elif outcome == "draft_pending":
        post["log"] = [f"[HANDOFF] #{issue}: /implement completed; draft PR #{n} waits for pytest on head {short}; "
                       "no dispatcher blocker, the silent-stop rule continues it"]
    elif outcome == "draft":
        post["error"] = f"Error: PR #{n} for #{issue} is still a draft after /implement."
        budget = session.get("turn_budget") if isinstance(session.get("turn_budget"), Mapping) else None
        if budget:
            # Issue #730: a planned handoff carries the "story too large for one session" record and its marker.
            record = budget.get("record") if isinstance(budget.get("record"), Mapping) else unreadable_record(int(issue) if str(issue).isdigit() else 0)
            post["blocker"] = _blocker_post(
                reason=f"/implement stopped at its turn budget (turn limit {budget.get('limit')}, hand-off at {budget.get('handoff')}); "
                       f"PR #{n} stays a draft with the session's pushed work; {record_text(record)}",
                marker=record_marker(record),
                unblocked_when=f"the PO replies /unblock on #{issue}; /implement then continues on the same branch and PR #{n}",
                next_step=("/unblock", str(issue), "a reply on GitHub",
                           f"/implement {issue} continues on the same branch and PR #{n}"))
        elif continues_draft(facts.get("executor")):
            post["blocker"] = _blocker_post(**draft_continue_parts(issue, n))
        else:
            post["blocker"] = _blocker_post()
    elif outcome in ("waits_for_po", "hand_off"):
        # A round with only Out of scope findings (the session declared a decision blocker) or the post-waiver round (the
        # PO's /unblock follows the blocker) pushes nothing by design (issue #357): record the attempt so the round does
        # not start again on this head.
        if outcome == "waits_for_po" or fields.get("attempt") is True:
            post["note"] = (f"Dispatcher: /implement completed on PR #{n} at head {short} without a new commit "
                            f"({fields.get('reason')}); no further fix round starts on this head until the PR has a new "
                            f"head or the PO posts /unblock.\n\n{_pr_marker(pr)}")
        if outcome == "waits_for_po":
            post["log"] = [f"#{issue}: the round pushed nothing and waits for the PO's decision.",
                           f"[HANDOFF] #{issue}: waiting for the PO on PR #{n}; no review request, no status change"]
        else:
            if fields.get("due") is True:
                post["log"].append(f"#{issue}: findings are already recorded for the new head {short}; the next run starts the fix round.")
            post["log"].append(f"[HANDOFF] #{issue}: handed to the Codex review loop ({facts.get('reviewer')}) on PR #{n}; "
                               "no /review session started")
    elif outcome == "missing_request":
        post["error"] = (f"Error: the post-waiver /implement for #{issue} pushed nothing and posted no review request on PR "
                         f"#{n} after the PO's /unblock.")
        post["blocker"] = _blocker_post(
            marker=_pr_marker(pr),
            reason=f"the post-waiver /implement pushed no commit and posted no review request on PR #{n} after the PO's "
                   f"/unblock; the latest Codex result on head {short} is still the waived findings",
            unblocked_when=f"a review request for head {short} is posted on PR #{n} and the PO posts /unblock",
            next_step=("/implement", str(issue), CLAUDE_OR_CODEX,
                       f"the review request for head {short} is posted on PR #{n}; the PO then replies /unblock on #{issue} "
                       "and the dispatcher resumes the story"))
    elif outcome == "pushed_nothing":
        post["error"] = (f"Error: /implement for #{issue} pushed no new commit to PR #{n}; the findings recorded for head "
                         f"{short} are still open.")
        post["blocker"] = _blocker_post(marker=_pr_marker(pr))
    if post["blocker"] and facts.get("push_state"):
        post["blocker"]["state"] = str(facts["push_state"])
    return post


def post_implement_outcome(facts: Mapping[str, Any]) -> dict[str, Any]:
    """The outcome of ``_outcome`` with what the dispatcher posts for it, under ``post`` (issue #777)."""

    fields = _outcome(facts)
    return {**fields, "post": _post_for(fields["outcome"], facts, fields)}


def _outcome(facts: Mapping[str, Any]) -> dict[str, Any]:
    """What the end of an /implement session leads to, for a story handed to the Codex review loop (issue #709).

    ``facts``: ``issue`` and ``reviewer`` (named in the log lines of ``post``), ``executor`` (the story's executor
    label: a ``claude-code-`` one gives a draft blocker the ``/unblock`` next step, issue #880), ``pr`` (the linked open PR ``{number, draft, head}``, or ``null``), ``head_before`` (its head before
    the session, or empty), ``session`` (``session-blocker read`` output, ``null`` when unreadable), ``conflicts``
    (the draft PR conflicts with main), ``due`` (a fix round is due on the head) and ``no_push`` (the inputs of
    ``no_push_round_expected``, or ``null``). ``outcome`` is one of ``OUTCOMES``:

    * no PR: ``open_blocker`` or ``finding`` (the story's own record stays), else ``no_pr`` (a blocker; an unreadable
      ``session`` fails closed to it);
    * a draft PR: ``draft_conflict`` or ``draft`` (a blocker), or with no conflict and no turn-budget hand-off in
      ``session``: ``draft_own_decision`` (no blocker) when ``session`` reports the story's open ``own_decision``
      (issue #1052), else ``draft_pending`` (no blocker) when the newest ``pytest`` run in ``check_runs`` (the head's
      check-runs document, ``null`` when unreadable) is queued or in progress (issue #841);
    * a due round on the head the PR had before the session (nothing pushed): ``waits_for_po`` (attempt recorded, no
      hand-off), ``missing_request`` or ``pushed_nothing`` (a blocker), or ``hand_off`` with ``attempt`` (the
      post-waiver round: attempt recorded, then handed off);
    * otherwise ``hand_off``; ``due`` stays true when findings are already recorded for a new head.
    """

    pr = facts.get("pr")
    if not isinstance(pr, Mapping) or not pr.get("number"):
        session = facts.get("session")
        word = session.get("outcome") if isinstance(session, Mapping) else None
        return {"outcome": word if word in ("open_blocker", "finding") else "no_pr"}
    if pr.get("draft") is True:
        if facts.get("conflicts") is True:
            return {"outcome": "draft_conflict"}
        session = facts.get("session") if isinstance(facts.get("session"), Mapping) else {}
        if session.get("turn_budget"):
            return {"outcome": "draft"}
        if isinstance(session.get("own_decision"), Mapping):
            return {"outcome": "draft_own_decision"}
        return {"outcome": "draft_pending" if _pytest_pending(facts.get("check_runs")) else "draft"}
    head, before = str(pr.get("head") or "").lower(), str(facts.get("head_before") or "").lower()
    due = facts.get("due") is True
    if not (due and before and before == head):
        return {"outcome": "hand_off", "due": due, "attempt": False}
    inputs = facts.get("no_push") if isinstance(facts.get("no_push"), Mapping) else {}
    rule = no_push_round_expected(inputs.get("blocker"), str(inputs.get("blocker_before") or ""),
                                  inputs.get("fix_markers"), inputs.get("pr_comments"))  # fmt: skip
    if rule["expected"]:
        if rule["reason"] == WAITING_FOR_PO:
            return {"outcome": "waits_for_po", "reason": rule["reason"]}
        return {"outcome": "hand_off", "due": False, "attempt": True, "reason": rule["reason"]}
    return {"outcome": "missing_request" if rule["missing_request"] else "pushed_nothing"}


def post_implement_outcome_result(facts: Any) -> Result:
    """``session-blocker outcome``: the rule over facts a caller read; a non-object input is unreadable."""

    if not isinstance(facts, Mapping):
        return _unreadable("outcome", "input: the facts are not a JSON object")
    return Result("outcome", "read", fields=post_implement_outcome(facts), block=BLOCK)


# ── The blocker after a failed step (issue #684) ─────────────────────────────

BLOCKER_KINDS = ("conflict", "mid-cycle", "once")
CLAUDE_OR_CODEX = "Claude Code or Codex"


def _next_step_line(command: str, number: str, where: str, then: str) -> str:
    """The ``Next step:`` line from the one shared source (``next_step.render``, the code of ``hpw next-step render``).

    A part the source rejects gives no line, so the blocker is posted without the field (issue #606).
    """

    try:
        return render(command, number, where, then)
    except NextStepError as exc:
        log(f"Warning: could not render the next step for the blocker (command '{command}', number '{number}'): {exc}; "
            "it is posted without one.")
        return ""


UNKNOWN_FACT = "unknown"


def blocker_declaration(kind: str, issue: int, title: str, declared_by: str, *, type_: str = "", step: str = "",
                        marker: str = "", reason: str = "", unblocked_when: str = "", state: str = "",
                        next_step: tuple[str, str, str, str] = ("", "", "", ""), draft_pr: str = "",
                        executor: str = "", facts: tuple[str, str, str] = (UNKNOWN_FACT,) * 3) -> dict[str, Any]:
    """The Blocked Declaration the dispatcher posts after a failed step, as ``{body, type, unblocked_when, state, ...}``.

    One rule for the three paths that post one (issue #684): ``conflict`` (a WIP limit or file overlap: type
    ``conflict``, no PO event), ``mid-cycle`` (a failed or stopped session: type ``external``, defaults from the
    failed ``step``) and ``once`` (a caller-named ``type_``). An empty part takes the kind's default. ``next_step``
    is ``(command, number, where, then)``. ``register`` says whether the caller queues the ``po_blocker`` event.
    ``draft_pr`` (a failed ``/implement`` session whose linked open PR, read when the blocker is posted, is a draft) with
    a ``claude-code-`` ``executor`` gives a mid-cycle ``/implement`` blocker with no caller-named next step (the
    conflict round names its own) the ``/unblock`` condition and next step (issue #880). ``facts`` is the issue's
    ``(Feature, Epic, Found under)`` from the shared reader (issue #1110); the caller reads them, a part not read is ``unknown``.
    """

    n = str(issue)
    if kind == "conflict":
        type_ = "conflict"
        state = state or "none"
        next_step = ("/implement", n, CLAUDE_OR_CODEX, "the story starts once the stated condition holds")
        log_line = f"BLOCKED: posting conflict blocker on #{n}"
    elif kind == "mid-cycle":
        type_ = "external"
        if draft_pr and step == "implement" and not next_step[0] and continues_draft(executor):
            parts = draft_continue_parts(n, draft_pr)
            unblocked_when, next_step = parts["unblocked_when"], parts["next_step"]
        unblocked_when = unblocked_when or f"/{step} completes successfully for #{n} with exit code 0"
        state = state or f"execution loop halted after /{step} failed; board reflects last successful state"
        command, number, where, then = next_step
        next_step = (command or f"/{step}", number or n, where or CLAUDE_OR_CODEX,
                     then or f"the PO replies /unblock on #{n} and the dispatcher resumes the story")
        log_line = f"MID-CYCLE FAILURE: posting blocker on #{n} (/{step} failed)"
    elif kind == "once":
        log_line = f"BLOCKED: posting {type_} blocker on #{n}"
    else:
        raise ValueError(f"kind must be one of {', '.join(BLOCKER_KINDS)}: {kind}")
    line = _next_step_line(*next_step)
    body = (f"## Blocked Declaration\nType: {type_}\nDeclared by: {declared_by}\nBlocks: #{n} — {title}\n"
            f"Feature: {facts[0]}\nEpic: {facts[1]}\nFound under: {facts[2]}\n"
            f"Unblocked when: {unblocked_when}\nOwner: PO (@LauraMardones)\nState of in-progress work: {state}")
    if line:
        body += "\n" + line
    if reason:
        body += f"\nCause: {reason}"
    if marker:
        body += "\n\n" + marker
    return {"body": body, "type": type_, "unblocked_when": unblocked_when, "state": state, "reason": reason,
            "next_step": line, "register": kind != "conflict", "log": log_line}  # fmt: skip


def blocker_declaration_result(kind: str, issue: int, title: str, declared_by: str, **parts: Any) -> Result:
    """``session-blocker declare``: the declaration to post; an unknown kind or a missing part is unreadable."""

    if kind not in BLOCKER_KINDS:
        return _unreadable("declare", f"kind must be one of {', '.join(BLOCKER_KINDS)}: {kind}")
    if kind == "mid-cycle" and not parts.get("step"):
        return _unreadable("declare", "mid-cycle needs the failed step")
    if kind == "once" and not (parts.get("type_") and parts.get("unblocked_when") and parts.get("state")):
        return _unreadable("declare", "once needs the type, the unblock condition and the state")
    if kind == "conflict" and not parts.get("unblocked_when"):
        return _unreadable("declare", "conflict needs the unblock condition")
    return Result("declare", "read", fields=blocker_declaration(kind, issue, title, declared_by, **parts), block=BLOCK)
