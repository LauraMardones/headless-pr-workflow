"""In-flight rule: ``hpw dispatcher in-flight plan`` (issue #475, ADR-010, ADR-014)."""

# Decides which resume step each open Story, Task or Bug is in, and the two lists
# for ``hpw dispatcher scheduler next``, from facts the caller has read: the
# linked PR, its merge gates, the comments of the story and the PR. No board
# status is read. ``plan_in_flight`` is pure: it gets no gateway, uses no model
# and writes nothing. ``scripts/lib/in-flight.sh`` reads the facts and calls it,
# for ``scripts/dispatcher-poll.sh`` and the resume pass of
# ``scripts/dispatcher-invoke.sh``.
#
# Markers count only on comments of the given accounts, as in Block 2
# (``marker.py``): the dispatcher's own markers on the dispatcher's account, the
# findings marker on the bookkeeping job's account, ``/unblock`` on the PO's.
#
# ``hpw dispatcher in-flight linked`` is the linked-PR rule (``facts.linked_pr``,
# issue #556) for the Bash callers: ``scripts/lib/in-flight.sh`` and the
# ``find_linked_pr_json`` / ``find_merged_linked_pr`` shims of the invoke script.
#
# ``hpw dispatcher in-flight fix-round`` is the one fix-round rule (``decide_fix_round``,
# issue #630): whether a fix round is due on the PR's current head, already
# attempted there, or the attempt superseded by later findings. ``plan_in_flight``
# calls it for ``fix_round``; the resume pass's fix round, its hand-off check and
# ``conflict_round_rule`` (poll and resume) call the command (issue #652).
#
# ``hpw dispatcher in-flight hand-off`` is the one pending hand-off rule (``hand_off_pending``,
# issue #648): whether an earlier run left a hand-off on the PR to finish, matched by PR, not by
# head. ``plan_in_flight`` calls it for ``hand_off``; the resume pass's ``complete_pending_hand_off``
# calls the command.
#
# ``resume_rows`` is the resume pass's one list (issue #774): each in-flight row in today's order (merge,
# finish, fix round, continue draft, pending hand-off, review) with the resume step's command and the
# arguments it needs. ``scripts/dispatcher-invoke.sh`` ``run_resume_pass`` is one loop that runs them, and
# the poll reads the same plan, so the two entries cannot pick different steps for a row.
#
# ``fix_round_branch`` and ``continue_branch`` choose what the fix-round and continue-draft steps run for their
# row (issue #775): the plan's ``fix_round`` and ``continue`` entries carry the ``branch`` and the step's ``args``
# (the branch first), so ``resume_fix_round`` and ``resume_continue_draft`` only run the chosen branch.
# ``review_branch`` does the same for the review step (issue #776): ``resume_review_story`` runs the branch it chose.
#
# ``hpw dispatcher in-flight gate`` is the resume gate (``resume_gate``, issue #773):
# whether the resume pass may start a fix round, conflict round, ``/review`` or
# ``/merge`` for an in-flight story. The resume pass's ``load_story_context`` and
# ``resume_session_allowed`` call it.
#
# ``hpw dispatcher in-flight repeat-pass`` is the repeated-pass rule (``repeat_pass``, issue #1216): whether the
# run takes the work in flight again before its next new work. ``continue_with_next_new_work`` in
# ``scripts/dispatcher-invoke.sh`` calls it after a finished story.
#
# Result words and exit codes: ``read`` (0), ``unreadable`` (3: the input file
# cannot be read or is not a list of rows).

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Sequence, cast

from . import implement_answer
from .facts import _Facts, linked_pr
from .gateway import Gateway, GatewayError
from .admission import classify_executable_type, executor_labels, review_path
from .marker import decide_holds, dispatcher_marker
from .scheduler import refine_after_unblock_gate, spec_record_gate
from .session_blocker import open_session_finding, read_declaration
from .status import other_blocker_open
from .usage_gate import PAUSE_HEADING
from .write import Result, _author, _by, _po_unblocked_after

BLOCK = "in-flight"
OPERATION = "plan"

# The marker the codex-review-bookkeeping job writes when it records findings (review_policy.py).
FINDINGS_MARKER = "<!-- hpw:codex-review-bookkeeping action=move-in-implementation head="
STEPS = ("merge", "finish", "fix_round", "hand_off", "review", "continue")
# The resume pass's order and the command of each step (issue #774). The merge step runs /merge on the
# plan's PR, re-read fresh; the finish step closes the plan's merged PR; the hand-off step posts the done
# marker on the plan's ready PR once the marker, read again, is still pending.
RESUME_STEPS = (("merge", "resume_in_merge_story"), ("finish", "resume_finish_story"),
                ("fix_round", "resume_fix_round"), ("continue", "resume_continue_draft"),
                ("hand_off", "resume_pending_hand_off"), ("review", "resume_review_story"))  # fmt: skip
DEFAULT_CONTINUE_AFTER_MINUTES = 60  # CONTINUE_DRAFT_AFTER_MINUTES default (issue #578)
_DECLARED_BY_DISPATCHER = re.compile(r"^[ \t]*Declared by:[ \t]*dispatcher[ \t]*$", re.M | re.I)
# The continue step's log text for each reason (#1051): ``resume_continue_draft`` logs the plan's text.
CONTINUE_WHY = {"decision": "the PO's answer to its decision blocker", "failed": "failed session after /unblock",
                "paused": "paused at a provider usage limit", "silent": "silent stop after {minutes} minutes"}  # fmt: skip


def hand_off_pending_prefix(pr: int) -> str:
    """``hand_off_pending_prefix`` of ``scripts/dispatcher-invoke.sh``: the pending marker up to ``head=``."""

    return dispatcher_marker(f"action=hand-off-pending pr={pr} head=").split("head=")[0]


def hand_off_done_marker(pr: int) -> str:
    return dispatcher_marker(f"action=hand-off-done pr={pr}")


def fix_round_attempt_text(pr: int, head: str) -> str:
    """The fix-round attempt marker the invoke script posts for ``head`` on PR ``pr`` (issue #357)."""

    return dispatcher_marker(f"action=fix-round-attempt pr={pr} head={head.strip().lower()}")


def _newest_findings(pr_comments: Sequence[Mapping[str, Any]], head: str, bookkeeping: str) -> str | None:
    """The ``created_at`` of the newest findings marker the bookkeeping job posted for ``head``, or ``None``.

    An empty head or bookkeeping login finds none."""

    if not head or not bookkeeping:
        return None
    wanted = f"{FINDINGS_MARKER}{head} "
    times = [str(c.get("created_at") or "") for c in pr_comments
             if _author(c) == bookkeeping and wanted in str(c.get("body") or "").lower()]  # fmt: skip
    return max(times) if times else None


def decide_fix_round(story_comments: Sequence[Mapping[str, Any]], pr_comments: Sequence[Mapping[str, Any]], *,
                     pr: int, head: str, dispatcher: str, bookkeeping: str, po: str) -> dict[str, Any]:
    """The one fix-round rule (issue #630): due, attempted, superseded, for PR ``pr`` at ``head``.

    ``due``: a comment of ``bookkeeping`` on the PR carries the findings marker for ``head``
    (``plan_in_flight`` and the hand-off check of the invoke script). ``attempt``: the
    ``decide_holds`` word of the dispatcher's fix-round attempt marker for ``head`` on the story
    (a later PO ``/unblock`` lifts it). ``superseded``: the attempt holds and a findings marker
    for ``head`` is newer (issue #357). ``attempted``: the attempt holds and is not superseded.
    ``start``: due and not attempted, so a fix-round session starts (``resume_fix_round`` and
    the ``fix-round-due`` word of ``conflict_round_rule``). Divergence 4 of #556: a tried round
    stays ``due``, so ``plan_in_flight`` keeps its WIP place in ``fix_round``, and the conflict
    rule reads ``start``. ``heads``: every head with findings, unique and sorted (the round
    count of ``resume_fix_round``). Matching ignores case. The callers since #652: the poll and
    the resume pass through ``plan_in_flight`` and ``conflict_round_rule``, the resume pass's fix
    round and the hand-off check through ``hpw dispatcher in-flight fix-round``.
    """

    head = head.strip().lower()
    moves = _newest_findings(pr_comments, head, bookkeeping)
    word, attempt = decide_holds(list(story_comments), dispatcher, fix_round_attempt_text(pr, head), po_login=po)
    attempt_at = str((attempt or {}).get("created_at") or "")
    superseded = word == "holds" and moves is not None and moves > attempt_at
    attempted = word == "holds" and not superseded
    heads = sorted({m.group(1).lower() for c in pr_comments if _author(c) == bookkeeping
                    for m in re.finditer(re.escape(FINDINGS_MARKER) + r"([0-9a-fA-F]+) ", str(c.get("body") or ""),
                                         re.I)})  # fmt: skip
    return {"pr": pr, "head": head, "due": moves is not None, "attempt": word, "attempted": attempted,
            "superseded": superseded, "start": moves is not None and not attempted, "heads": heads,
            "findings_at": moves, "attempt_at": attempt_at or None}  # fmt: skip


_FIX_ROUND_EMPTY = {"due": None, "attempt": None, "attempted": None, "superseded": None, "start": None,
                    "heads": None, "findings_at": None, "attempt_at": None}  # fmt: skip


def _comment_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(c, dict) for c in value)


def fix_round(data: Any, *, dispatcher: str, bookkeeping: str, po: str) -> Result:
    """``in-flight fix-round``: ``decide_fix_round`` over facts a caller already read.

    Input: ``{"pr": <the PR as GitHub returns it, or {"number", "head"}>, "story_comments": [...],
    "pr_comments": [...]}``. Result ``read`` (0) with the rule's fields. Fails closed with
    ``unreadable`` (3) and no decision when the PR facts (number, head SHA), a comment list
    (left out or ``null`` means not read) or a marker account (an empty dispatcher or bookkeeping
    login) cannot be read: no fix round starts and no attempt is assumed absent.
    """

    operation = "fix-round"

    def unreadable(error: str, pr: Any = None, head: Any = None) -> Result:
        return Result(operation, "unreadable", error=error, block=BLOCK,
                      fields={"pr": pr, "head": head, **_FIX_ROUND_EMPTY})  # fmt: skip

    if not isinstance(data, dict):
        return unreadable("input: not a JSON object")
    pr = data.get("pr")
    if not isinstance(pr, dict):
        return unreadable("facts: the PR is not read")
    raw_head = pr.get("head")
    head = str((raw_head.get("sha") if isinstance(raw_head, dict) else raw_head) or "").strip().lower()
    number = pr.get("number")
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        return unreadable("facts: the PR number is not read", head=head or None)
    if not re.fullmatch(r"[0-9a-f]{7,40}", head):
        return unreadable("facts: the PR head SHA is not read", number)
    for name in ("story_comments", "pr_comments"):
        if not _comment_list(data.get(name)):
            return unreadable(f"comments: {name} are not read", number, head)
    if not dispatcher.strip() or not bookkeeping.strip():
        return unreadable("markers: the dispatcher or bookkeeping account is not known", number, head)
    fields = decide_fix_round(data["story_comments"], data["pr_comments"], pr=number, head=head,
                              dispatcher=dispatcher.strip(), bookkeeping=bookkeeping.strip(), po=po.strip())  # fmt: skip
    return Result(operation, "read", fields=fields, block=BLOCK)


def decide_hand_off(story_comments: Sequence[Mapping[str, Any]], pr: int, dispatcher: str,
                    po: str) -> tuple[str, dict[str, Any] | None]:
    """The ``decide_holds`` word and deciding comment of the newest own hand-off-pending marker for ``pr``.

    The marker is matched by PR, not by head (issue #478): any head counts. A later PO ``/unblock``
    (``unblocked``) or a later own done marker (``cancelled``) lifts it. An empty login finds none."""

    if not dispatcher:
        return "absent", None
    return decide_holds(list(story_comments), dispatcher, hand_off_pending_prefix(pr), po_login=po,
                        cancel=hand_off_done_marker(pr))  # fmt: skip


def hand_off_pending(story_comments: Sequence[Mapping[str, Any]], pr: int, dispatcher: str, po: str) -> bool:
    """The one pending hand-off rule (issue #648): the newest own pending marker for ``pr`` holds.

    The callers: the poll and the resume pass through ``plan_in_flight`` (the ``hand_off`` step),
    the resume pass's ``complete_pending_hand_off`` through ``hpw dispatcher in-flight hand-off``."""

    return decide_hand_off(story_comments, pr, dispatcher, po)[0] == "holds"


def hand_off(data: Any, *, dispatcher: str, po: str) -> Result:
    """``in-flight hand-off``: ``hand_off_pending`` over facts a caller already read (issue #648).

    Input: ``{"pr": <the PR as GitHub returns it, or {"number"}>, "story_comments": [...]}``. Result
    ``read`` (0) with ``pr``, ``pending`` (the rule), ``word`` (``holds``, ``absent``, ``unblocked`` or
    ``cancelled``) and ``pending_at`` (the deciding comment's ``created_at``). Fails closed with
    ``unreadable`` (3) and no decision when the PR number, the story's comments (left out or ``null``
    means not read) or the dispatcher account (an empty login) cannot be read: no hand-off is completed.
    """

    operation = "hand-off"

    def unreadable(error: str, pr: Any = None) -> Result:
        return Result(operation, "unreadable", error=error, block=BLOCK,
                      fields={"pr": pr, "pending": None, "word": None, "pending_at": None})  # fmt: skip

    if not isinstance(data, dict):
        return unreadable("input: not a JSON object")
    pr = data.get("pr")
    if not isinstance(pr, dict):
        return unreadable("facts: the PR is not read")
    number = pr.get("number")
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        return unreadable("facts: the PR number is not read")
    if not _comment_list(data.get("story_comments")):
        return unreadable("comments: story_comments are not read", number)
    if not dispatcher.strip():
        return unreadable("markers: the dispatcher account is not known", number)
    word, comment = decide_hand_off(data["story_comments"], number, dispatcher.strip(), po.strip())
    return Result(operation, "read", block=BLOCK,
                  fields={"pr": number, "pending": word == "holds", "word": word,
                          "pending_at": (comment or {}).get("created_at")})  # fmt: skip


def continue_attempt_marker(pr: int, head: str) -> str:
    """``continue_attempt_marker`` of ``scripts/dispatcher-invoke.sh``: one attempt per PR head (issue #578)."""

    return dispatcher_marker(f"action=continue-attempt pr={pr} head={head}")


def _parse_time(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def failed_session_unblocked(story_comments: list[dict[str, Any]], dispatcher: str, po: str) -> bool:
    """The newest dispatcher ``Type: external`` declaration is lifted by a standalone PO ``/unblock`` posted after it."""

    found = [c for c in story_comments if dispatcher and _by(c, dispatcher)
             and (declared := read_declaration(str(c.get("body") or ""))) is not None and declared["type"] == "external"
             and _DECLARED_BY_DISPATCHER.search(str(c.get("body") or ""))]  # fmt: skip
    if not found:
        return False
    return _po_unblocked_after(story_comments, po, max(str(c.get("created_at") or "") for c in found))


def paused_at_usage_limit(story_comments: list[dict[str, Any]], number: int, pr: int, head: str,
                          dispatcher: str) -> bool:
    """The story's newest ``## Paused at a provider usage limit`` comment is the dispatcher's pause of ``/implement``
    (issue #798): step ``/implement <n>`` with no round, the ``/implement starts again`` next step (not a fix round's,
    whose step line is the same) and the PR ``pr`` at ``head``. A pause for another step or an older head, or a newest
    pause record by another account, is not one."""

    pauses = [(str(c.get("created_at") or ""), i, c) for i, c in enumerate(story_comments)
              if str(c.get("body") or "").startswith(PAUSE_HEADING)]  # fmt: skip
    if not pauses or not dispatcher:
        return False
    newest = max(pauses)[2]
    lines = [line.strip() for line in str(newest.get("body") or "").splitlines()]
    return (_by(newest, dispatcher) and f"- Step: `/implement {number}` for #{number}" in lines
            and f"- PR: #{pr}, head `{head}`" in lines
            and any(line.startswith(f"Next: /implement starts again for #{number} ") for line in lines))


def green_completed_at(check_runs: Any) -> str | None:
    """The one green-time selection (issue #745): the ``completed_at`` of the newest ``pytest`` check run on a
    head (``conflict_round.newest_run``, #1124), when that run completed with success; else ``None`` (red, pending,
    absent or no document). ``check_runs`` is the commit's check-runs document (``{"check_runs": [...]}``)."""

    from .conflict_round import newest_run  # the one newest-run selection (#1124); conflict_round imports this module

    newest = newest_run(check_runs) if isinstance(check_runs, Mapping) else None
    if newest and newest.get("status") == "completed" and newest.get("conclusion") == "success":
        return newest.get("completed_at") or None
    return None


def add_draft_events(gateway: Gateway, rows: Sequence[dict[str, Any]], po: str) -> None:
    """Add ``draft_events`` to each draft row whose story comments carry a candidate *``/implement`` answer* (#1051).

    The plan command's and the Codex worker's read before the pure plan: ``gateway.pr_draft_events``, ``None`` when
    it cannot be read (the rule then gives no answer). A row with no candidate is not read.
    """

    trust = _Facts(cast(Gateway, None), {"DECISION_BLOCKER_PO_LOGIN": po})
    for row in rows:
        pr, comments = row.get("pr") or {}, row.get("story_comments")
        if not pr.get("draft") or pr.get("number") is None or not isinstance(comments, list) \
                or implement_answer.candidate_answer(trust, comments, int(row["number"])) is None:
            continue
        try:
            row["draft_events"] = gateway.pr_draft_events(int(pr["number"]))
        except GatewayError:
            row["draft_events"] = None


def continue_reason(row: Mapping[str, Any], *, dispatcher: str, po: str, trust: _Facts,
                    after_minutes: int, now: datetime) -> str | None:
    """``"decision"``, ``"failed"``, ``"paused"`` or ``"silent"`` when the draft PR of ``row`` is continued, else
    ``None`` (issue #578, E10).

    Decision (#1051): the PO's ``/unblock`` is an *``/implement`` answer* (``implement_answer.decide_implement_answer``
    on the row's ``draft_events``, #823), whatever the head's ``pytest`` check and with no wait.
    Failed session: the newest dispatcher ``Type: external`` declaration is lifted by the PO's ``/unblock``.
    Paused (issue #798): the story's newest pause record is the dispatcher's pause of ``/implement`` on this PR head
    (``paused_at_usage_limit``), whatever the head's ``pytest`` check; no timer, the usage limit and the allowance
    check refuse every start before the reset. Silent stop: the newest ``pytest`` check run on the head completed with success at least ``after_minutes``
    ago (``green_completed_at``). Both need no other open blocker (decision or not) and no ``continue-attempt``
    marker for this PR head that no later ``/unblock`` lifted.
    """

    pr, comments = row.get("pr") or {}, row.get("story_comments")
    head = str(pr.get("head") or "")
    if not dispatcher or comments is None or not head or pr.get("number") is None:
        return None
    # An executor the Actions dispatcher cannot start (executor:codex has no provider row) stays with its own worker.
    if any(not str(label).startswith("claude-code-") for label in row.get("executors") or []):
        return None
    comments = list(comments)
    if trust.decision_blocker(comments)["state"] == "open" or other_blocker_open(trust, comments, po_unblock=True):
        return None
    if decide_holds(comments, dispatcher, continue_attempt_marker(int(pr["number"]), head), po_login=po)[0] == "holds":
        return None
    answer = implement_answer.candidate_answer(trust, comments, int(row["number"]))
    if implement_answer.decide_implement_answer(answer, pr, row.get("draft_events")) is not None:
        return "decision"
    if failed_session_unblocked(comments, dispatcher, po):
        return "failed"
    if paused_at_usage_limit(comments, int(row["number"]), int(pr["number"]), head, dispatcher):
        return "paused"
    # A row that carries ``green_completed_at`` keeps it; else the time comes from the row's check-runs document.
    given = row.get("green_completed_at") if "green_completed_at" in row else green_completed_at(row.get("check_runs"))
    green = _parse_time(given)
    if green is not None and now - green >= timedelta(minutes=after_minutes):
        return "silent"
    return None


def _entry(row: Mapping[str, Any]) -> dict[str, Any]:
    pr = row.get("pr") or {}
    return {"number": int(row["number"]), "title": str(row.get("title") or ""),
            "executors": list(row.get("executors") or []),
            "pr": int(pr["number"]) if pr.get("number") is not None else None,
            "head": pr.get("head") or None}  # fmt: skip


def fix_round_branch(entry: Mapping[str, Any], fields: Mapping[str, Any], limit: Mapping[str, Any]) -> dict[str, Any]:
    """The branch of the fix-round step for a row with a fix round due (issue #775), in today's order.

    ``over-max``: the round (one per head with findings, ``conflict_round.decide_fix_round_limit``, #683) is above
    the maximum; no session, the ``Type: resource`` blocker is posted once. ``attempted``: the round was already
    tried on this head (``decide_fix_round``, #357: a newer findings marker supersedes the attempt and a later PO
    ``/unblock`` lifts it); the step completes a pending hand-off (#648; the round that ended without a push
    records its attempt before the hand-off), else asks the conflict-round rule (#449: a tried round does not hide
    an owed conflict round or a head left without a merge owner), else skips. ``start``: ``/implement`` on the PR.
    The story already holds its WIP place, so no WIP or file-overlap check runs; the allowance check still does.
    ``args``: the branch, the PR, its head, then the round and the maximum.
    """

    branch = "over-max" if limit["over"] else "attempted" if fields["attempted"] else "start"
    return {"branch": branch, "args": [branch, str(entry["pr"]), str(entry["head"]), str(limit["round"]),
                                       str(limit["maximum"])]}  # fmt: skip


def continue_branch(entry: Mapping[str, Any], reason: str, minutes: int) -> dict[str, Any]:
    """The branch of the continue-draft step for a draft PR ``continue_reason`` lists (issue #775).

    ``no-executor``: the story has no single ``executor:`` label, so the draft cannot be continued. ``start``:
    ``/implement`` again on the existing branch and PR (#578, E10); the step writes one ``continue-attempt``
    marker per head after a session that ran, never before the start, so a start refused by the usage limit or
    the allowance, or a pause at a provider limit, leaves the draft eligible. ``args``: the branch, the PR, its
    head, the reason (``decision``, ``failed``, ``paused`` or ``silent``), the minutes of
    ``CONTINUE_DRAFT_AFTER_MINUTES`` and the step's log text (``CONTINUE_WHY``, #1051).
    """

    branch = "start" if len(entry["executors"]) == 1 else "no-executor"
    why = CONTINUE_WHY[reason].format(minutes=minutes)
    return {"branch": branch, "args": [branch, str(entry["pr"]), str(entry["head"]), reason, str(minutes),
                                       f"continue /implement on PR #{entry['pr']} ({why})"]}  # fmt: skip


def review_branch(entry: Mapping[str, Any]) -> dict[str, Any]:
    """The branch of the review step for a non-draft PR outside the merge step (issue #776), in today's order.

    The path is the one review-routing rule (``admission.review_path``, #709). ``loop``: a review-loop story waits
    for Codex Cloud, so no ``/review`` session starts; the step asks the conflict-round rule (#409: a conflict
    round may be owed after another merge; #449: a stopped session may have left the head without a merge owner).
    ``no-single-executor``: the story has not exactly one ``executor:`` label, so no reviewer can be picked.
    ``no-reviewer``: the one label has no ``REVIEW_EXECUTOR_ROUTING`` or ``CODEX_REVIEW_LOOP_ROUTING`` row.
    ``start``: ``/review`` on the PR under ``REVIEW_EXECUTOR_ROUTING``'s executor (#315: the PR was implemented
    outside the dispatcher, so no review loop answers it); one attempt per head (the step's ``review-attempt``
    marker, read again before the session), and the merge step follows when the PR's gates then pass (#475).
    ``args``: the branch, the PR, its head, then the reviewer (``start``), the first label (``no-reviewer``) or
    the label count (``no-single-executor``).
    """

    executors = list(entry["executors"])
    route = review_path(executors)
    branch = ("loop" if route["path"] == "loop" else "no-single-executor" if len(executors) != 1
              else "start" if route["path"] == "session" else "no-reviewer")  # fmt: skip
    extra = {"start": route["review_executor"], "no-reviewer": executors[0] if executors else "",
             "no-single-executor": str(len(executors))}.get(branch)  # fmt: skip
    return {"branch": branch, "args": [branch, str(entry["pr"]), str(entry["head"]),
                                       *([] if extra is None else [extra])]}  # fmt: skip


def _resume_args(step: str, entry: Mapping[str, Any]) -> list[str]:
    if step in ("fix_round", "continue"):
        return [str(a) for a in entry.get("args") or []]
    if step == "review":
        return review_branch(entry)["args"]
    if step in ("merge", "hand_off"):
        return [str(entry["pr"])]
    if step == "finish" and entry.get("merged_pr") is not None:
        return [str(entry["merged_pr"])]
    return []


def resume_rows(steps: Mapping[str, Sequence[Mapping[str, Any]]]) -> list[dict[str, Any]]:
    """The resume pass's rows (issue #774): ``{step, command, number, args}`` in ``RESUME_STEPS`` order.

    The selection that ``resume_in_merge_story`` (merge or finish) and ``resume_pending_hand_off`` made
    in Bash is this plan's: a row's step names the one command that runs for it, with its arguments. The
    fix-round and continue-draft rows pass the entry's ``args``, the chosen branch first (issue #775); a review row
    passes ``review_branch``'s (issue #776).
    """

    return [{"step": step, "command": command, "number": int(entry["number"]), "args": _resume_args(step, entry)}
            for step, command in RESUME_STEPS for entry in steps.get(step) or []]  # fmt: skip


def plan_in_flight(rows: Sequence[Mapping[str, Any]], *, dispatcher: str, bookkeeping: str, po: str,
                   continue_after_minutes: int = DEFAULT_CONTINUE_AFTER_MINUTES,
                   now: datetime | None = None, fix_round_max: int | None = None) -> dict[str, Any]:
    """The resume steps and the scheduler lists. Pure: the same rows give the same plan.

    A row: ``number``, ``title``, ``executors``, ``review_loop`` (one ``executor:`` label with a
    ``CODEX_REVIEW_LOOP_ROUTING`` row), ``pr`` (the linked open PR ``{"number", "draft", "head"}``, or
    ``None``), ``merged`` (no open linked PR, and a merged linked PR among the closed PRs read),
    ``gates_pass`` (the merge gates of the non-draft PR pass on its head, ignoring mergeability), and
    ``story_comments`` / ``pr_comments`` (``None`` when not read), ``comments_unreadable`` (a read of the
    story's or the PR's comments failed), and ``green_completed_at`` (the ``completed_at`` of the newest ``pytest``
    check run on the PR head when it succeeded, else ``None``) or, instead, ``check_runs`` (the head's
    check-runs document, from which ``green_completed_at()`` selects it). An empty login finds no marker of it.
    ``merged_pr`` (optional) is the merged linked PR's number, the finish step's argument. ``draft_events``
    (optional) are the draft PR's draft events, which ``add_draft_events`` reads for a candidate answer (#1051).

    The one source of the in-flight step, the merged-PR finish and the draft/ready signal (issue #708):
    the poll and the resume pass read it through ``scripts/lib/in-flight.sh`` and the
    ``find_merged_linked_pr`` shim, the board through ``status.derive_status``. A story with no PR whose
    comments could not be read is in ``in_flight``: it may carry an open blocker, so it is kept out of new
    work (fail closed). A story with an open PR outside the merge step whose comments could not be read is
    in ``in_implementation`` too, whatever its step (issue #1085).

    A draft PR is in ``in_implementation`` only when a session is about to work on it: a fix round is due, or
    the ``continue`` step lists it (issue #578). Every other draft PR is in ``in_flight``: no WIP place, no
    file-overlap place, never started as new work.

    ``resume`` is ``resume_rows`` of the steps: the resume pass's one ordered list (issue #774). A ``fix_round``
    entry adds ``branch`` and ``args`` (``fix_round_branch``), a ``continue`` entry too (``continue_branch``):
    the branch the step runs and its arguments (issue #775). A ``review`` row's arguments are ``review_branch``'s (#776).

    The fix-round maximum (``CODEX_FIX_ROUND_MAX``, issue #683) is applied here with the one rule,
    ``conflict_round.decide_fix_round_limit`` (``fix_round_max`` ``None``: the default): a due round
    above it stays in ``fix_round``, with ``over_max`` true, so the resume pass's fix round, which asks
    the same rule, starts no session and posts the resource blocker once; the story keeps its WIP place
    as before #683.
    """

    from .conflict_round import DEFAULT_FIX_ROUND_MAX, decide_fix_round_limit  # imports us

    fix_round_max = DEFAULT_FIX_ROUND_MAX if fix_round_max is None else fix_round_max

    now = now or datetime.now(timezone.utc)

    trust = _Facts(cast(Gateway, None), {"DECISION_BLOCKER_PO_LOGIN": po})
    steps: dict[str, list[dict[str, Any]]] = {name: [] for name in STEPS}
    implementing: set[int] = set()
    flight: set[int] = set()
    for row in sorted(rows, key=lambda r: int(r["number"])):
        number = int(row["number"])
        pr = row.get("pr")
        story_comments = row.get("story_comments")
        if not pr:
            if row.get("merged"):
                merged = row.get("merged_pr")
                steps["finish"].append({**_entry(row), "merged_pr": None if merged is None else int(merged)})
            elif row.get("comments_unreadable"):
                flight.add(number)  # an unknown blocker: never started as new work this run (issue #708)
            elif story_comments is not None and other_blocker_open(trust, list(story_comments), po_unblock=True):
                flight.add(number)  # an open non-decision blocker: never started again until /unblock
            elif story_comments is not None and open_session_finding(trust, list(story_comments)) is not None:
                flight.add(number)  # a finding with no PR (issue #507): never started again until /unblock
            continue
        draft = bool(pr.get("draft"))
        head = str(pr.get("head") or "")
        if not draft and row.get("gates_pass"):
            # A ready PR that passes the current-head gates is in the merge step
            # even when an older fix or hand-off marker is still present.
            flight.add(number)
            steps["merge"].append(_entry(row))
            continue
        if row.get("comments_unreadable"):
            # Comments the rule needs could not be read: the story holds a WIP and file-overlap place, so a
            # failed read never frees one (fail closed, issue #1085); its resume step is decided below as before.
            implementing.add(number)
        pr_comments = row.get("pr_comments")
        # Comments that cannot be read add no fix round: the review step then asks the conflict
        # rule, which reads them again and skips the story this run when they stay unreadable.
        if row.get("review_loop") and dispatcher and story_comments is not None and pr_comments is not None:
            fields = decide_fix_round(story_comments, pr_comments, pr=int(pr["number"]), head=head,
                                      dispatcher=dispatcher, bookkeeping=bookkeeping, po=po)  # fmt: skip
            if fields["due"]:
                limit = decide_fix_round_limit(fields["heads"], fix_round_max)
                entry = _entry(row)
                steps["fix_round"].append({**entry, "over_max": limit["over"],
                                           **fix_round_branch(entry, fields, limit)})  # fmt: skip
                implementing.add(number)
                continue
            if not draft and hand_off_pending(list(story_comments), int(pr["number"]), dispatcher, po):
                steps["hand_off"].append(_entry(row))
                flight.add(number)  # a ready PR: in flight, not counted for the WIP limit (AC 8)
                continue
        if draft:
            reason = continue_reason(row, dispatcher=dispatcher, po=po, trust=trust,
                                     after_minutes=continue_after_minutes, now=now)
            if reason:
                entry = _entry(row)
                steps["continue"].append({**entry, "reason": reason, "minutes": continue_after_minutes,
                                          **continue_branch(entry, reason, continue_after_minutes)})  # fmt: skip
                implementing.add(number)
            else:
                flight.add(number)  # no session at work: no WIP place, never started as new work (issue #578)
            continue
        flight.add(number)
        steps["review"].append(_entry(row))
    return {**steps, "resume": resume_rows(steps), "in_implementation": sorted(implementing),
            "in_flight": sorted(flight - implementing)}


def resume_gate(number: int, *, labels: Sequence[str] | None = None, native: str = "",
                executors: Sequence[str] = (), facts: Mapping[str, Any] | None = None,
                read_facts: bool = False) -> dict[str, Any]:  # fmt: skip
    """Whether the resume pass may start a session for story ``number`` (issue #773). Pure.

    Two parts, asked where the resume pass asks them today. The story part (``labels`` given, from
    ``load_story_context``): the item must be an executable Story, Task or Bug (``classify_executable_type``)
    whose first ``executor:`` label is one of ``executors`` (the dispatcher's ``EXECUTOR_ROUTING`` rows). The spec
    part (``read_facts``, from ``resume_session_allowed`` before a fix round, conflict round, ``/review`` or
    ``/merge``): ``facts`` is the output of ``hpw dispatcher facts read`` (#283), read once per run; when it is not
    a ``read`` result no such session starts in this run. A story with no entry has no parent Epic or no merged
    spec and is never stale; otherwise the scheduler's ``spec_record_gate`` decides, so new work and the resume
    pass skip the same stories (F2.7), and then its ``refine_after_unblock_gate``: an answered decision blocker
    whose refinement after the ``/unblock`` has not passed stops the session (#824). Finishing a merged PR asks only
    the story part, so it is never held back.

    Fields: ``allowed``; ``reason`` (``not-executable``, ``no-executor``, ``facts-unreadable``, the entry's
    ``unreadable: <step>``, ``stale-record`` or ``refine-after-unblock``; ``None`` when allowed); ``detail``, the
    skip in words; ``log``, the ``[RESUME SKIP]`` line of the spec part (``None`` for the story part, whose callers
    log ``detail``); and ``stderr``, whether that line goes to the error stream.
    """

    def skip(reason: str, detail: str, line: str | None = None, stderr: bool = True) -> dict[str, Any]:
        return {"allowed": False, "reason": reason, "detail": detail, "log": line and f"[RESUME SKIP] {line}",
                "stderr": stderr}  # fmt: skip

    if labels is not None:
        executable, detail = classify_executable_type(list(labels), native)
        if not executable:
            return skip("not-executable", f"not an executable Story, Task, or Bug ({detail})")
        found = executor_labels(list(labels))
        if not found or found[0] not in executors:
            return skip("no-executor", "no known executor: label")
    if read_facts:
        if not isinstance(facts, Mapping) or facts.get("result") != "read":
            error = str((facts or {}).get("error") or "") if isinstance(facts, Mapping) else ""
            error = error or "hpw dispatcher facts read gave no read result"
            return skip("facts-unreadable", f"facts unreadable: {error}",
                        f"facts unreadable: {error}; no in-flight session in this run")  # fmt: skip
        entry = next((i for i in facts.get("issues") or [] if isinstance(i, Mapping) and i.get("number") == number),
                     None)  # fmt: skip
        reason = spec_record_gate(entry) if entry is not None else None
        if reason and reason.startswith("unreadable:"):
            detail = reason.removeprefix("unreadable:").strip()
            return skip(reason, f"facts unreadable ({detail})",
                        f"#{number}: facts unreadable ({detail}); trying again on the next run")  # fmt: skip
        if reason and entry is not None:
            record = str((entry.get("record") or {}).get("commit") or "none")
            epic = next((e for e in facts.get("epics") or []
                         if isinstance(e, Mapping) and e.get("number") == (entry.get("epic") or 0)), {})  # fmt: skip
            current = str((epic.get("spec") or {}).get("commit") or "unknown")
            return skip(reason, "stale spec record",
                        f"#{number}: stale spec record ({record[:7]} is older than the Epic's {current[:7]}); "
                        "no fix round, conflict round, /review or /merge until it is re-refined", stderr=False)
        if entry is not None and refine_after_unblock_gate(entry):
            return skip("refine-after-unblock", "refinement older than the PO's /unblock",
                        f"#{number}: refinement older than the PO's /unblock; no fix round, conflict round, /review "
                        "or /merge until it is re-refined", stderr=False)  # fmt: skip
    return {"allowed": True, "reason": None, "detail": None, "log": None, "stderr": False}


def gate(data: Any, number: int, *, executors: Sequence[str] = ()) -> Result:
    """``resume_gate`` for the Bash callers. ``data``: ``{"labels", "native"}`` for the story part, and/or
    ``{"facts": <facts read output or null>}`` for the spec part."""

    operation = "gate"
    if not isinstance(data, dict):
        return Result(operation, "unreadable", error="input: not an object", block=BLOCK)
    labels = data.get("labels")
    if labels is not None and (not isinstance(labels, list) or not all(isinstance(x, str) for x in labels)):
        return Result(operation, "unreadable", error="input: labels must be a list of names", block=BLOCK)
    fields = resume_gate(number, labels=labels, native=str(data.get("native") or ""), executors=executors,
                         facts=data.get("facts"), read_facts="facts" in data)  # fmt: skip
    return Result(operation, "read", fields=fields, block=BLOCK)


def plan(rows: Any, *, dispatcher: str, bookkeeping: str, po: str,
         continue_after_minutes: int = DEFAULT_CONTINUE_AFTER_MINUTES, now: datetime | None = None,
         fix_round_max: int | None = None, gateway: Gateway | None = None) -> Result:
    """``plan_in_flight`` over the caller's rows; with ``gateway``, ``add_draft_events`` reads first (#1051)."""

    if not isinstance(rows, list) or not all(isinstance(r, dict) and "number" in r for r in rows):
        return Result(OPERATION, "unreadable", error="input: not a list of rows with a number", block=BLOCK)
    try:
        if gateway is not None:
            add_draft_events(gateway, rows, po)
        fields = plan_in_flight(rows, dispatcher=dispatcher, bookkeeping=bookkeeping, po=po,
                                continue_after_minutes=continue_after_minutes, now=now, fix_round_max=fix_round_max)
    except (TypeError, ValueError, KeyError) as exc:
        return Result(OPERATION, "unreadable", error=f"input: {exc}", block=BLOCK)
    return Result(OPERATION, "read", fields=fields, block=BLOCK)


def linked(data: Any) -> Result:
    """The linked open PR and the merged linked PR of each issue, from PR lists the caller has read.

    Input: ``{"issues": [n, ...], "open": [PR, ...], "closed": [PR, ...]}`` (``closed`` may be left out).
    Fields: ``linked`` maps each issue number (a string) to its linked open PR as GitHub returned it, or
    ``None``; ``merged`` maps it to the number of the first merged linked PR among ``closed``, or ``None``.
    """

    operation = "linked"
    try:
        issues = [int(n) for n in data["issues"]]
        open_prs, closed = data["open"], data.get("closed") or []
        if not isinstance(open_prs, list) or not isinstance(closed, list) \
                or not all(isinstance(p, dict) for p in [*open_prs, *closed]):
            raise ValueError("open and closed must be lists of PRs")
    except (TypeError, ValueError, KeyError) as exc:
        return Result(operation, "unreadable", error=f"input: {exc}", block=BLOCK)
    found = {str(n): linked_pr(open_prs, n) for n in issues}
    merged = {str(n): (lambda pr: int(pr["number"]) if pr else None)(linked_pr(closed, n, merged=True))
              for n in issues}  # fmt: skip
    return Result(operation, "read", fields={"linked": found, "merged": merged}, block=BLOCK)


REPEAT_PASS_ENDS = ("finished", "skip", "failed")


def repeat_pass(end: str, *, dry_run: bool, scheduled: bool = True) -> Result:
    """Whether the run runs the resume pass again before it asks the scheduler for new work (issue #1216). Pure.

    ``end`` is how the run's last story ended: ``finished`` (its ``/implement`` session ended and the story was
    handed off to the review loop, ``continue_with_next_new_work``), ``skip`` (skipped without a session,
    ``skip_story_and_continue``) or ``failed`` (a failed session, a stop at the usage limit or no review path).
    Only a finished story in a scheduled run (``--repo`` only, as the workflow starts it) that is not a dry run
    (and every story it chains to) repeats the pass; a run started by hand for one ``--issue`` keeps its order for every story it chains to; the chained run starts with no
    ``--issue``, so it runs the resume pass (merge, finish, fix rounds, continued drafts, hand-offs, review, then
    conflict rounds) and then one fresh scheduler decision, as at the start of a run (Feature #1200 → Decisions).
    After a skip the run asks the scheduler with no pass, a failed story ends the run, and a dry run prints what it
    would exec and runs no pass. Fields: ``repeat_pass`` and ``reason``; an unknown ``end`` is ``unreadable``.
    """

    operation = "repeat-pass"
    if end not in REPEAT_PASS_ENDS:
        return Result(operation, "unreadable", error=f"--end: expected one of {', '.join(REPEAT_PASS_ENDS)}; "
                      f"got {end!r}", block=BLOCK)  # fmt: skip
    if end != "finished":
        reason = "a skip repeats no pass" if end == "skip" else "a failed story ends the run"
    else:
        reason = "a dry run runs no pass" if dry_run else "the work in flight first, then the scheduler"
        reason = reason if scheduled or dry_run else "a run for one --issue repeats no pass"
    return Result(operation, "read", fields={"repeat_pass": end == "finished" and not dry_run and scheduled,
                                             "reason": reason},
                  block=BLOCK)  # fmt: skip
