"""The cleanup outcome and the cleanup retry (issue #754, Epic #519, Feature #526)."""

# ``scripts/dispatcher-invoke.sh`` runs ``scripts/dispatcher-cleanup.sh``, writes the ``evidence:pending`` label and the
# comments and keeps the exit codes (ADR-014 §2). What follows is decided here, through
# ``hpw dispatcher cleanup-retry <operation>``:
#
# * ``outcome``: after a failed cleanup script, whether the closing summary is recorded on the story (``decide_cleanup``):
#   the summary is on it, or only its pending copy is and the label leads a later run back (the shim writes the label and
#   asks again with ``--label-rc``), or nothing is and the failure is counted (#348).
# * ``list``: which labelled stories' pending summaries are retried (``cleanup_retry_issues``).
# * ``retry``: after one story's retry, whether the label comes off (``decide_cleanup_retry``).
#
# Every decision is the one today's Bash made; a fact that cannot be read is decided as Bash decided it, never as a
# pass: nothing is retried this run, the failure is counted, the label stays.

from __future__ import annotations

import re
from typing import Any, Mapping

from .gateway import Gateway, GatewayError
from .marker import list_markers
from .write import Result

BLOCK = "cleanup-retry"

PENDING_LABEL = "evidence:pending"
CLEANUP_OUTCOMES = ("recorded", "label_pending", "unrecorded")
RETRY_OUTCOMES = ("remove_label", "keep_label")

_CLOSING_SUMMARY = re.compile(r"(^|\n)Command: cleanup\n")
_PENDING_COPY = "action=evidence-pending item=cleanup-summary "


def _rc(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


# ── the cleanup outcome ───────────────────────────────────────────────────────


def decide_cleanup(facts: Mapping[str, Any]) -> dict[str, Any]:
    """What follows a failed ``scripts/dispatcher-cleanup.sh``; ``outcome`` is one of ``CLEANUP_OUTCOMES``.

    ``facts``: ``summary`` (the dispatcher's own closing summary, ``Command: cleanup``, is on the story), ``pending``
    (only its evidence-pending copy is) and ``label_rc`` (exit code of the shim's label write, absent before it ran).
    A value that is not ``true`` (unread or unreadable) counts as no.

    * ``recorded``: the summary is on the story, or its pending copy is and the label is now on the story;
    * ``label_pending``: only the pending copy is on the story and the label is not written yet: the shim writes it
      and asks again with ``label_rc``;
    * ``unrecorded``: nothing leads a later run back to the summary (a failed label write included): the failure is
      counted and the finish step of the next run reruns cleanup.
    """

    if facts.get("summary") is True:
        return {"outcome": "recorded"}
    if facts.get("pending") is not True:
        return {"outcome": "unrecorded"}
    label_rc = _rc(facts.get("label_rc"))
    if label_rc is None:
        return {"outcome": "label_pending"}
    return {"outcome": "recorded" if label_rc == 0 else "unrecorded"}


def read_outcome(gateway: Gateway, issue: int, label_rc: int | None = None, *, env: Mapping[str, str] | None = None) -> Result:
    """``cleanup-retry outcome``: ``decide_cleanup``, reading the dispatcher's own comments on the story.

    With ``label_rc`` the pending copy was already found by the first call, so nothing is read again.
    """

    facts: dict[str, Any] = {"summary": None, "pending": None, "label_rc": label_rc}
    if label_rc is not None:
        facts.update(summary=False, pending=True)
    else:
        own = list_markers(gateway, issue, env=env)
        if own.result == "read":
            bodies = [str(c.get("body") or "") for c in own.fields["comments"] if isinstance(c, Mapping)]
            facts["summary"] = any(_CLOSING_SUMMARY.search(body) for body in bodies)
            facts["pending"] = any(_PENDING_COPY in body for body in bodies)
    return Result("outcome", "read", fields={**decide_cleanup(facts), "facts": facts}, block=BLOCK)


# ── the cleanup retry ─────────────────────────────────────────────────────────


def cleanup_retry_issues(issues: Any) -> list[int]:
    """The stories whose pending cleanup summary is retried: every issue of the label listing that is not a pull request.

    Not a list gives nothing to retry.
    """

    if not isinstance(issues, list):
        return []
    return [i["number"] for i in issues
            if isinstance(i, Mapping) and i.get("pull_request") is None
            and isinstance(i.get("number"), int) and not isinstance(i.get("number"), bool)]  # fmt: skip


def read_list(gateway: Gateway) -> Result:
    """``cleanup-retry list``: ``cleanup_retry_issues`` over the issues carrying the label, closed ones included."""

    try:
        issues = cleanup_retry_issues(gateway.issues_with_label(PENDING_LABEL))
    except GatewayError as exc:
        return Result("list", "unreadable", error=str(exc), fields={"issues": []}, block=BLOCK)
    return Result("list", "read", fields={"issues": issues}, block=BLOCK)


def decide_cleanup_retry(facts: Mapping[str, Any]) -> dict[str, Any]:
    """After the retry of one story's pending summary; ``outcome`` is one of ``RETRY_OUTCOMES``.

    ``facts``: ``retry_rc`` (``evidence_retry``: 0 posted now or earlier, or nothing of the dispatcher's own is pending;
    1 still missing; 2 retrying stopped). The label comes off only after 0; any other or unreadable code leaves it,
    so a later run comes back.
    """

    return {"outcome": "remove_label" if _rc(facts.get("retry_rc")) == 0 else "keep_label"}


def read_retry(retry_rc: int) -> Result:
    return Result("retry", "read", fields={**decide_cleanup_retry({"retry_rc": retry_rc}), "facts": {"retry_rc": retry_rc}},
                  block=BLOCK)  # fmt: skip


__all__ = [
    "BLOCK", "CLEANUP_OUTCOMES", "PENDING_LABEL", "RETRY_OUTCOMES", "cleanup_retry_issues", "decide_cleanup",
    "decide_cleanup_retry", "read_list", "read_outcome", "read_retry",
]
