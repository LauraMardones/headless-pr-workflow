"""The merge-step outcome (issue #681, Epic #519, Feature #526).

``scripts/dispatcher-invoke.sh`` runs ``scripts/dispatcher-merge.sh``, writes the comments and markers and keeps the
exit codes (ADR-014 §2). What follows its result is decided here, through ``hpw dispatcher merge-step <operation>``:

* ``merge``: what follows the merge script's exit code (``decide_merge``): the merge confirmation, a blocker, or the
  retry of a confirmation the script left pending (#348; the decision-document blocker of #502).
* ``confirmation``: whether a completed merge carries its confirmation, so cleanup may follow
  (``decide_confirmation``): a pending copy retried (#348), the dispatcher's own ``Merge gate:`` line, a decision
  document the PO merged by hand (#505, ``po_merged_decision``), a gap the PO waived with ``/unblock``, the
  give-up blocker standing, or a missing confirmation that is counted.

Every decision is the one today's Bash made; a fact that cannot be read is decided as Bash decided it, never as a
pass. The readers read lazily: a fact is read only when the decision needs it.
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from .gateway import Gateway, GatewayError
from .marker import list_markers, marker_holds
from .write import Result, Settings, evidence_gave_up_marker

BLOCK = "merge-step"

MERGE_OUTCOMES = ("merged", "confirmation_retry", "decision_documents", "merge_blocker")
CONFIRMATION_OUTCOMES = ("retry", "confirmed", "po_merged", "waived", "gave_up", "missing")

# The merge script's exit code for a PR that changes decision documents (ADR-011, #502).
DECISION_DOCUMENTS_RC = 3
# Source of the rule: scripts/dispatcher-merge.sh (decision documents, ADR-011); keep the two in step.
DECISION_DOCUMENT = re.compile(r"^(specs/[0-9]+-[^/]+/|docs/decisions/ADR-[^/]*\.md$)")
CONFIRMATION_PENDING = "action=evidence-pending item=merge-confirmation "
_EVIDENCE_PENDING = "action=evidence-pending"
_MERGE_GATE_LINE = re.compile(r"(^|\n)Merge gate:")


def _rc(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _bodies(comments: Any) -> list[str]:
    if not isinstance(comments, list):
        return []
    return [str(c.get("body") or "") for c in comments if isinstance(c, Mapping)]


# ── the merge-step outcome ────────────────────────────────────────────────────


def decide_merge(facts: Mapping[str, Any]) -> dict[str, Any]:
    """What follows ``scripts/dispatcher-merge.sh``; ``outcome`` is one of ``MERGE_OUTCOMES``.

    ``facts``: ``merge_rc`` (the script's exit code), ``merged`` (the PR is merged now) and ``confirmation_pending``
    (the dispatcher's own evidence-pending comment for ``merge-confirmation`` is on the PR). ``merged`` and
    ``confirmation_pending`` are needed only after a failure; a value that is not ``true`` (unread or unreadable)
    counts as no.

    * exit 0: ``merged``, the merge confirmation is settled next;
    * a failure after GitHub recorded the merge, when the script left the pending confirmation:
      ``confirmation_retry`` (#348), settled next like a completed merge;
    * exit 3: ``decision_documents``, the PO merges the PR personally (ADR-011, #502), a blocker;
    * any other failure, an unreadable exit code included: ``merge_blocker``. A failure after the merge with no
      pending confirmation (the #583 recovery of 2026-11-16) blocks too: nothing proves the confirmation will come.
    """

    rc = _rc(facts.get("merge_rc"))
    if rc == 0:
        return {"outcome": "merged"}
    if facts.get("merged") is True and facts.get("confirmation_pending") is True:
        return {"outcome": "confirmation_retry"}
    if rc == DECISION_DOCUMENTS_RC:
        return {"outcome": "decision_documents"}
    return {"outcome": "merge_blocker"}


def read_merge(gateway: Gateway, pr: int, merge_rc: int, *, env: Mapping[str, str] | None = None) -> Result:
    """``merge-step merge``: ``decide_merge``, reading the PR and its own comments only after a failure."""

    facts: dict[str, Any] = {"merge_rc": merge_rc, "merged": None, "confirmation_pending": None}
    if merge_rc != 0:
        try:
            facts["merged"] = gateway.pull_request(pr).get("merged_at") is not None
        except GatewayError:
            facts["merged"] = None
        if facts["merged"]:
            own = list_markers(gateway, pr, marker=CONFIRMATION_PENDING, env=env)
            facts["confirmation_pending"] = bool(own.fields["comments"]) if own.result == "read" else None
    return Result("merge", "read", fields={**decide_merge(facts), "facts": facts}, block=BLOCK)


# ── the merge confirmation ────────────────────────────────────────────────────


def _merged_by_po(pr: Any, issue: int, po_login: str) -> tuple[bool, str]:
    """The PR facts of ``po_merged_decision``: merged, its body closes ``issue`` and ``merged_by`` is ``po_login``."""

    if not isinstance(pr, Mapping):
        return False, "PR #{pr} could not be read for the PO-merge check; handled as an unconfirmed merge"
    body = str(pr.get("body") or "").lower()
    if pr.get("merged_at") is None or re.search(rf"(closes|fixes|resolves)\s+#{issue}\b", body) is None:
        return False, ""
    by = pr.get("merged_by")
    merger = str(by.get("login") or "") if isinstance(by, Mapping) else ""
    if not merger:
        return False, "merged_by of PR #{pr} is not readable; handled as an unconfirmed merge"
    return bool(po_login) and merger == po_login, ""


def po_merged_decision(pr: Any, files: Any, issue: int, po_login: str) -> tuple[bool, str]:
    """Issue #505: ``(True, "")`` when the PR is a decision-document PR the PO merged by hand (ADR-011).

    ``/merge`` refuses such a PR, so no ``Merge gate:`` confirmation can exist. ``pr`` is the pulls API object
    (``None`` when unreadable) and ``files`` its changed paths (``None`` when unreadable). The PR is merged, its body
    closes ``issue``, ``merged_by`` is ``po_login`` and a changed file is a decision document. A fact that cannot be
    read is not evidence: ``(False, <the reason to log>)``, with ``{pr}`` for the PR number.
    """

    by_po, reason = _merged_by_po(pr, issue, po_login)
    if not by_po:
        return False, reason
    if not isinstance(files, list):
        return False, "the changed files of PR #{pr} could not be read; handled as an unconfirmed merge"
    return any(DECISION_DOCUMENT.search(str(name)) for name in files), ""


def decide_confirmation(facts: Mapping[str, Any]) -> dict[str, Any]:
    """Whether a completed merge may go on to cleanup; ``outcome`` is one of ``CONFIRMATION_OUTCOMES``.

    ``facts``: ``retry_rc`` (``evidence_retry`` of the pending ``merge-confirmation`` copy: 0 posted now or earlier
    or nothing pending, 1 failed and retried next run, 2 retrying stopped), ``confirmed`` (the dispatcher's own
    comment with a ``Merge gate:`` line that is not a pending copy), ``po_merged`` (``po_merged_decision``),
    ``gave_up_posted`` (the dispatcher's give-up marker for ``merge-confirmation-missing`` is on the story) and
    ``gave_up_holds`` (that marker holds; an unreadable read counts as held). Unread or unreadable facts count as
    no, except ``gave_up_holds``.

    * a failed retry: ``retry`` with ``rc`` (the story stays in the merge step with that exit code);
    * ``confirmed``, ``po_merged`` or ``waived`` (the give-up blocker was lifted by ``/unblock``): cleanup follows;
    * ``gave_up``: the give-up blocker stands, no further failure is counted (exit 2);
    * ``missing``: the failure is counted (``evidence_record_failure``), cleanup waits.
    """

    rc = _rc(facts.get("retry_rc"))
    if rc != 0:
        return {"outcome": "retry", "rc": rc if rc is not None else 1}
    if facts.get("confirmed") is True:
        return {"outcome": "confirmed"}
    if facts.get("po_merged") is True:
        return {"outcome": "po_merged"}
    holds = facts.get("gave_up_holds") is not False
    if facts.get("gave_up_posted") is True and not holds:
        return {"outcome": "waived"}
    if holds:
        return {"outcome": "gave_up"}
    return {"outcome": "missing"}


def read_confirmation(
    gateway: Gateway, pr: int, issue: int, retry_rc: int, *, settings: Settings | None = None,
    env: Mapping[str, str] | None = None,
) -> Result:
    """``merge-step confirmation``: ``decide_confirmation``, reading each fact only when the decision needs it.

    ``notes`` lists the reasons a PO-merge fact could not be read (logged by the shim).
    """

    settings = settings or Settings.from_env(env)
    facts: dict[str, Any] = {"retry_rc": retry_rc}
    notes: list[str] = []

    def done() -> Result:
        return Result("confirmation", "read", fields={**decide_confirmation(facts), "facts": facts, "notes": notes},
                      block=BLOCK)  # fmt: skip

    if retry_rc != 0:
        return done()
    facts["confirmed"] = _confirmed(gateway, pr, env)
    if facts["confirmed"] is True:
        return done()
    facts["po_merged"] = _po_merged(gateway, pr, issue, settings.po_login, notes)
    if facts["po_merged"] is True:
        return done()
    marker = evidence_gave_up_marker("merge-confirmation-missing", f"pr{pr}")
    own = list_markers(gateway, issue, marker=marker, env=env)
    facts["gave_up_posted"] = bool(own.fields["comments"]) if own.result == "read" else None
    held = marker_holds(gateway, issue, marker, settings=settings, env=env)
    facts["gave_up_holds"] = None if held.result == "unreadable" else held.result == "holds"
    return done()


def _confirmed(gateway: Gateway, pr: int, env: Mapping[str, str] | None) -> bool | None:
    own = list_markers(gateway, pr, env=env)
    if own.result != "read":
        return None
    return any(_EVIDENCE_PENDING not in body and _MERGE_GATE_LINE.search(body) is not None
               for body in _bodies(own.fields["comments"]))  # fmt: skip


def _po_merged(gateway: Gateway, pr: int, issue: int, po_login: str, notes: list[str]) -> bool:
    try:
        data: Any = gateway.pull_request(pr)
    except GatewayError:
        data = None
    found, reason = _merged_by_po(data, issue, po_login)
    if found:
        try:
            files: Any = gateway.pr_files(pr)
        except GatewayError:
            files = None
        found, reason = po_merged_decision(data, files, issue, po_login)
    if reason:
        notes.append(reason.format(pr=pr))
    return found


__all__ = [
    "BLOCK", "CONFIRMATION_OUTCOMES", "MERGE_OUTCOMES", "decide_confirmation", "decide_merge", "po_merged_decision",
    "read_confirmation", "read_merge",
]
