"""Conflict-round rule: ``hpw dispatcher conflict-round`` (issue #683, ADR-014)."""

# The one owner of three decisions that ``scripts/lib/conflict-round.sh`` and
# ``scripts/dispatcher-invoke.sh`` made in Bash until #683:
#
# - ``decide_conflict_round``: what a review-loop story's linked PR needs (issue #449):
#   ``not-open``, ``fix-round-due``, ``unknown``, ``clean``, ``ownerless``,
#   ``ownerless-reported``, ``tried``, ``blocked`` or ``owed``. The poll and the resume pass
#   both call it through ``conflict_round_rule`` (``scripts/lib/conflict-round.sh``), so they
#   cannot disagree; ``decide_outcome`` is how a conflict round that ran ends.
# - ``decide_fix_round_limit``: whether a due fix round is above ``CODEX_FIX_ROUND_MAX``
#   (``fix_round_max`` reads the variable). The resume pass's fix round and ``plan_in_flight``
#   (the poll and the resume pass) both apply it.
# - ``pytest_green``: whether the newest ``pytest`` run on a head succeeded, decided by
#   ``checks_value``, the checks evaluation ``scripts/merge-gate-summary`` uses for its gate.
#
# Every function is pure: no gateway, no model, no write. A caller reads the facts and
# passes them in. Result words and exit codes follow ADR-014 → Decision → 2: ``read`` (0),
# ``unreadable`` (3: the facts cannot be read; the caller decides nothing this run).

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Sequence, cast

from ..github.pr_context import CheckSummary, RequiredStatusChecks
from .facts import _Facts
from .gateway import Gateway
from .in_flight import decide_fix_round
from .marker import decide_holds, decide_merge_owner, dispatcher_marker
from .session_blocker import decide_open_blocker
from .write import Result, logins_of

BLOCK = "conflict-round"

WORDS = ("not-open", "fix-round-due", "unknown", "clean", "ownerless", "ownerless-reported", "tried", "blocked",
         "owed")  # fmt: skip
OUTCOMES = ("session-failed", "conflicting", "not-green", "hand-off")

# The default of the repository variable CODEX_FIX_ROUND_MAX (issue #293); an empty value means the default.
DEFAULT_FIX_ROUND_MAX = 3
PYTEST_CHECK = "pytest"
# The merge gate's checks policy values (scripts/merge-gate-summary).
ABSENT_OK_POLICY_VALUES = {"absent", "present_non_required"}
REQUIRED_POLICY_VALUE = "present_required"


class InvalidMaximum(ValueError):
    """``CODEX_FIX_ROUND_MAX`` is not a whole number of one or more."""


def conflict_round_attempt_marker(pr: int, head: str) -> str:
    return dispatcher_marker(f"action=conflict-round-attempt pr={pr} head={head}")


def merge_owner_missing_marker(pr: int, head: str) -> str:
    return dispatcher_marker(f"action=merge-owner-missing pr={pr} head={head}")


def _conflicting(pr: Mapping[str, Any]) -> bool:
    return pr.get("mergeable") is False or pr.get("mergeable_state") == "dirty"


def mergeability_word(pr: Mapping[str, Any]) -> str:
    """``conflicting`` (``_conflicting``), ``unknown`` (``mergeable`` null: GitHub has not computed it) or ``clean``."""

    return "conflicting" if _conflicting(pr) else "unknown" if pr.get("mergeable") is None else "clean"


def mergeability(data: Any) -> Result:
    """``conflict-round mergeability`` (#1124): ``mergeability_word`` over one PR as GitHub returns it; ``unreadable``
    (3, no word) when the input is not a JSON object. ``pr_conflicts_with_main`` and ``pr_mergeability`` ask it."""

    if not isinstance(data, dict):
        return Result("mergeability", "unreadable", error="facts: the PR is not read", fields={"word": None},
                      block=BLOCK)  # fmt: skip
    return Result("mergeability", "read", fields={"word": mergeability_word(data)}, block=BLOCK)


def _newest_own(comments: Sequence[Mapping[str, Any]], login: str, marker: str) -> str | None:
    times = [str(c.get("created_at") or "") for c in comments
             if str((c.get("user") or {}).get("login") or "") in logins_of(login)
             and marker in str(c.get("body") or "").lower()]  # fmt: skip
    return max(times) if times else None


def decide_conflict_round(pr: Mapping[str, Any], story_comments: list[dict[str, Any]],
                          pr_comments: list[dict[str, Any]], *, dispatcher: str, bookkeeping: str,
                          po: str) -> str | None:  # fmt: skip
    """The one conflict-round rule (issue #449): the word for the PR as it is now, or ``None`` (unreadable).

    ``not-open``: the PR is closed or a draft. ``fix-round-due``: the one fix-round rule
    (``in_flight.decide_fix_round``) starts a round on the head (``start``). For a conflicting PR
    (``mergeable`` false or ``mergeable_state`` dirty): ``tried`` when the conflict-round attempt
    marker holds for the head (``marker.decide_holds``), ``blocked`` when the story has an open
    blocker (``session_blocker.decide_open_blocker``, any type; a dispatcher blocker whose markers
    name another head does not count, issue #409 AC 6), else ``owed``. ``unknown``: GitHub has
    not computed mergeability. A clean PR: ``clean`` when the head has merge-owner evidence
    (``marker.decide_merge_owner``), ``tried`` when the attempt marker holds,
    ``ownerless-reported`` when the dispatcher's missing-merge-owner blocker names the head, else
    ``ownerless``.

    ``dispatcher`` may be a comma-separated list: the logins whose dispatcher markers count
    (issue #666). ``None``: the dispatcher login is empty, or the fix-round facts cannot be read
    (an empty bookkeeping login) on a PR with a head; both callers read it as unreadable.
    """

    if str(pr.get("state") or "open") != "open" or bool(pr.get("draft")):
        return "not-open"
    dispatcher, bookkeeping = dispatcher.strip(), bookkeeping.strip()
    if not dispatcher:
        return None
    number = int(pr["number"])
    head = str((pr.get("head") or {}).get("sha") or "").lower()
    tried = decide_holds(story_comments, dispatcher, conflict_round_attempt_marker(number, head), po_login=po)[0]
    start = False
    if head:
        if not bookkeeping or not re.fullmatch(r"[0-9a-f]{7,40}", head):
            return None
        start = decide_fix_round(story_comments, pr_comments, pr=number, head=head, dispatcher=dispatcher,
                                 bookkeeping=bookkeeping, po=po)["start"]  # fmt: skip
    if start:
        return "fix-round-due"
    if _conflicting(pr):
        if tried == "holds":
            return "tried"
        trust = _Facts(cast(Gateway, None), {"DECISION_BLOCKER_PO_LOGIN": po})
        scope = {"bot": dispatcher, "head": head} if head else {}
        if decide_open_blocker(trust, story_comments, types=None, **scope) is not None:
            return "blocked"
        return "owed"
    if pr.get("mergeable") is None:
        return "unknown"
    if head and decide_merge_owner(pr_comments, dispatcher, number, head)[0] == "holds":
        return "clean"
    if tried == "holds":
        return "tried"
    if _newest_own(story_comments, dispatcher, merge_owner_missing_marker(number, head)) is not None:
        return "ownerless-reported"
    return "ownerless"


def _comment_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(c, dict) for c in value)


def decide(data: Any, *, dispatcher: str, bookkeeping: str, po: str) -> Result:
    """``conflict-round decide``: ``decide_conflict_round`` over facts a caller already read.

    Input: ``{"pr": <the PR as GitHub returns it from repos/<repo>/pulls/<n>>, "story_comments": [...],
    "pr_comments": [...]}``. Result ``read`` (0) with ``word`` and ``head``; ``unreadable`` (3) with no
    word when the PR or a comment list is not read, or the rule cannot decide (see the rule).
    """

    def unreadable(error: str) -> Result:
        return Result("decide", "unreadable", error=error, fields={"word": None, "head": None}, block=BLOCK)

    if not isinstance(data, dict) or not isinstance(data.get("pr"), dict):
        return unreadable("facts: the PR is not read")
    pr = data["pr"]
    number = pr.get("number")
    if isinstance(number, bool) or not isinstance(number, int) or number < 1:
        return unreadable("facts: the PR number is not read")
    for name in ("story_comments", "pr_comments"):
        if not _comment_list(data.get(name)):
            return unreadable(f"comments: {name} are not read")
    word = decide_conflict_round(pr, data["story_comments"], data["pr_comments"], dispatcher=dispatcher,
                                 bookkeeping=bookkeeping, po=po)  # fmt: skip
    if word is None:
        return unreadable("markers: the dispatcher or bookkeeping account is not known")
    head = str((pr.get("head") or {}).get("sha") or "")
    return Result("decide", "read", fields={"word": word, "head": head}, block=BLOCK)


# ── The checks evaluation and the pytest check on a head ────────────────────


def checks_value(status_checks: Sequence[CheckSummary], required_checks: RequiredStatusChecks,
                 policy_kind: str | None) -> str:  # fmt: skip
    """The merge gate's ``checks=`` value (``scripts/merge-gate-summary``), moved here by #683 as one source."""

    deciding = tuple(status_checks)
    if policy_kind == REQUIRED_POLICY_VALUE and required_checks.status != "unavailable" and required_checks.names:
        # A required policy defers to the required checks; other checks do not decide the gate.
        deciding = tuple(check for check in status_checks if check.name in required_checks.names)
    buckets = {check.bucket for check in deciding}
    if "failure" in buckets:
        return "fail(failing)"
    if "pending" in buckets:
        return "fail(pending)"
    if "unknown" in buckets:
        return "warn(unknown)"

    reported_names = {check.name for check in status_checks if check.name}
    if required_checks.status != "unavailable":
        if policy_kind == REQUIRED_POLICY_VALUE and not required_checks.names:
            return "fail(required-unconfigured)"
        if any(name not in reported_names for name in required_checks.names):
            return "fail(missing-required)"
    elif policy_kind == REQUIRED_POLICY_VALUE:
        return "fail(required-unavailable)"
    elif policy_kind is None:
        return "warn(unavailable)"

    if status_checks:
        return "pass"
    if policy_kind in ABSENT_OK_POLICY_VALUES:
        return "absent-ok"
    return "fail(missing-required)"


def _newest_by_name(check_runs: Iterable[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    newest: dict[str, Mapping[str, Any]] = {}
    for run in sorted((r for r in check_runs if isinstance(r, Mapping)), key=lambda r: str(r.get("started_at") or "")):
        newest[str(run.get("name") or "")] = run
    return newest


def newest_runs(check_runs: Iterable[Mapping[str, Any]]) -> list[CheckSummary]:
    """One summary per check name: its newest run by ``started_at`` (a re-run replaces the earlier run); of runs
    that started at the same time, the one listed last."""

    return [CheckSummary.from_raw(dict(run)) for run in _newest_by_name(check_runs).values()]


def newest_run(check_runs: Any, name: str = PYTEST_CHECK) -> Mapping[str, Any] | None:
    """The raw newest run named ``name``, chosen as ``newest_runs`` does, from a check-runs document
    (``{"check_runs": [...]}``) or a list of runs; ``None`` when there is none or no document (#1124).

    ``in_flight.green_completed_at`` and ``session_blocker._pytest_pending`` take the run from here, each keeping its
    own question about it."""

    runs = check_runs.get("check_runs") if isinstance(check_runs, Mapping) else check_runs
    return _newest_by_name(runs).get(name) if isinstance(runs, list) else None


def pytest_green(check_runs: Iterable[Mapping[str, Any]]) -> bool:
    """Whether the newest ``pytest`` run on the head completed with success (``implement.md`` step 16).

    The gate's ``checks_value`` with ``pytest`` the one required check decides failing, pending,
    unknown and absent runs; a hand-off also needs the run's own success, so a skipped ``pytest``
    run, which the gate passes, is not green here (as before #683). Other checks do not decide it.
    """

    runs = [run for run in newest_runs(check_runs) if run.name == PYTEST_CHECK]
    required = RequiredStatusChecks(names=(PYTEST_CHECK,), status="available")
    return checks_value(runs, required, REQUIRED_POLICY_VALUE) == "pass" and runs[0].bucket == "success"


def pytest(document: Any, head: str) -> Result:
    """``conflict-round pytest``: ``pytest_green`` over the head's check-runs document (``{"check_runs": [...]}``)."""

    if not isinstance(document, dict) or not isinstance(document.get("check_runs"), list):
        return Result("pytest", "unreadable", error="facts: the check runs are not read",
                      fields={"head": head, "green": False}, block=BLOCK)  # fmt: skip
    return Result("pytest", "read", fields={"head": head, "green": pytest_green(document["check_runs"])}, block=BLOCK)


# ── How a conflict round that ran ends ──────────────────────────────────────


def decide_outcome(session_rc: int, pr: Mapping[str, Any] | None, check_runs: Any, *, dry_run: bool = False) -> str:
    """What follows a conflict round's ``/implement`` session (issue #409 AC 6, issue #449).

    ``session-failed``: the session exited non-zero. Success is judged from the PR as it is now,
    not from a new head: ``conflicting`` when it still conflicts with main; ``not-green`` when the
    newest ``pytest`` run on the head did not succeed, or the check runs cannot be read (the round
    keeps the PR Ready for review even when its check is red, so a red head is not handed off);
    else ``hand-off``. A PR that cannot be read (``None``) counts as not conflicting, as before
    #683; its pytest check still decides. A dry run reads nothing and hands off.
    """

    if session_rc != 0:
        return "session-failed"
    if dry_run:
        return "hand-off"
    if pr is not None and _conflicting(pr):
        return "conflicting"
    runs = check_runs.get("check_runs") if isinstance(check_runs, dict) else None
    if not isinstance(runs, list) or not pytest_green(runs):
        return "not-green"
    return "hand-off"


def outcome(data: Any, session_rc: int) -> Result:
    """``conflict-round outcome``: ``decide_outcome`` over ``{"pr": <PR or null>, "check_runs": <doc or null>,
    "dry_run": <bool>}``; facts that cannot be read count as null."""

    data = data if isinstance(data, dict) else {}
    pr = data.get("pr") if isinstance(data.get("pr"), dict) else None
    word = decide_outcome(session_rc, pr, data.get("check_runs"), dry_run=data.get("dry_run") is True)
    return Result("outcome", "read", fields={"outcome": word}, block=BLOCK)


# ── The fix-round maximum ───────────────────────────────────────────────────


def fix_round_max(value: str | None) -> int:
    """``CODEX_FIX_ROUND_MAX``: an empty or unset value is the default; anything but a whole number >= 1 is invalid."""

    raw = (value or "").strip() or str(DEFAULT_FIX_ROUND_MAX)
    if not re.fullmatch(r"[1-9][0-9]*", raw):
        raise InvalidMaximum(f"CODEX_FIX_ROUND_MAX must be a whole number of one or more; got '{value}'.")
    return int(raw)


def decide_fix_round_limit(heads: Sequence[str], maximum: int) -> dict[str, Any]:
    """The round a due fix round would be (one per head with findings) and whether it is above ``maximum``.

    Only the bookkeeping job's findings markers count: a conflict round is not a fix round.
    """

    round_number = len(set(heads))
    return {"round": round_number, "maximum": maximum, "over": round_number > maximum}


def limit(data: Any, value: str | None) -> Result:
    """``conflict-round fix-round-max``: ``decide_fix_round_limit`` over the fix-round fields (``heads``)."""

    try:
        maximum = fix_round_max(value)
    except InvalidMaximum as exc:
        return Result("fix-round-max", "unreadable", error=str(exc), fields={"maximum": None}, block=BLOCK)
    heads = data.get("heads") if isinstance(data, dict) else None
    if not isinstance(heads, list) or not all(isinstance(h, str) for h in heads):
        return Result("fix-round-max", "unreadable", error="facts: the heads with findings are not read",
                      fields={"maximum": maximum}, block=BLOCK)  # fmt: skip
    return Result("fix-round-max", "read", fields=decide_fix_round_limit(heads, maximum), block=BLOCK)
