"""The merge-step outcome (issue #681, Epic #519, Feature #526)."""

# ``scripts/dispatcher-invoke.sh`` runs ``scripts/dispatcher-merge.sh``, writes the comments and markers and keeps the
# exit codes (ADR-014 §2). What follows its result is decided here, through ``hpw dispatcher merge-step <operation>``:
#
# * ``merge``: what follows the merge script's exit code (``decide_merge``): the merge confirmation, a blocker, or the
#   retry of a confirmation the script left pending (#348; the decision-document blocker of #502).
# * ``confirmation``: whether a completed merge carries its confirmation, so cleanup may follow
#   (``decide_confirmation``): a pending copy retried (#348), the dispatcher's own ``Merge gate:`` line, a decision
#   document the PO merged by hand (#505, ``po_merged_decision``), a gap the PO waived with ``/unblock``, the
#   give-up blocker standing, or a missing confirmation that is counted.
# * ``owner``: what is posted when neither the merge-owner marker nor its pending copy could be written (#540).
# * ``decision-documents``: which changed paths are decision documents (``decision_documents``, #1125), the one rule
#   the merge script asks before it merges and ``po_merged_decision`` reads.
#
# Each answer also carries ``post`` (#778): what the dispatcher posts and logs for the outcome (``merge_post``,
# ``confirmation_post``, ``owner_unwritten_post``). The shims in ``scripts/dispatcher-invoke.sh`` print its lines, post
# its blocker through ``hpw dispatcher session-blocker declare`` (#684, which renders the next-step line), count its
# failure and return its ``rc``.
#
# Every decision is the one today's Bash made; a fact that cannot be read is decided as Bash decided it, never as a
# pass. The readers read lazily: a fact is read only when the decision needs it.

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable, Mapping

from .conflict_round import merge_owner_missing_marker
from .facts import closes_issue
from .gateway import Gateway, GatewayError
from .marker import attempt_marker, list_markers, marker_holds
from .merge_hold_reminder import remind
from .write import Result, Settings, evidence_gave_up_marker

BLOCK = "merge-step"

MERGE_OUTCOMES = ("merged", "confirmation_retry", "decision_documents", "held", "merge_blocker")
CONFIRMATION_OUTCOMES = ("retry", "confirmed", "po_merged", "waived", "gave_up", "missing")

# The merge script's exit code for a PR that changes decision documents (ADR-011, #502).
DECISION_DOCUMENTS_RC = 3
# The merge script's exit code for a merge the PO's merge hold holds, or an unreadable hold (merge_hold.py, #1225).
HELD_RC = 4
_HOLD_LINE = re.compile(r"^Merge hold: #(\d+) since ([^\s;]+)")
# Decision documents (ADR-011) and lessons (spec #617): the PO merges a PR that changes one. The one rule (#1125):
# scripts/dispatcher-merge.sh asks ``hpw dispatcher merge-step decision-documents`` instead of holding a copy.
DECISION_DOCUMENT = re.compile(r"^(specs/[0-9]+-[^/]+/|docs/decisions/ADR-[^/]*\.md$|docs/lessons/)")
CONFIRMATION_PENDING = "action=evidence-pending item=merge-confirmation "
_EVIDENCE_PENDING = "action=evidence-pending"
_MERGE_GATE_LINE = re.compile(r"(^|\n)Merge gate:")
# Shown in the decision-document blocker before "and <k> more" (#502): the Slack text cap never cuts the PR number.
DECISION_FILES_SHOWN = 5
CLAUDE_OR_CODEX = "Claude Code or Codex"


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
    * exit 4: ``held``, the PO's merge hold (#1225): no blocker, no count, no marker; the next merge pass tries again;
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
    if rc == HELD_RC:
        return {"outcome": "held"}
    return {"outcome": "merge_blocker"}


def decision_documents(paths: Iterable[str]) -> list[str]:
    """The paths among ``paths`` that are decision documents or lessons (``DECISION_DOCUMENT``), in their order."""

    return [path for path in paths if DECISION_DOCUMENT.search(path)]


def read_decision_documents(raw: bytes) -> Result:
    """``merge-step decision-documents``: the decision documents among the changed paths, one per line (#1125).

    Input that is not UTF-8 cannot be read (``unreadable``, exit 3), so the merge script blocks the merge.
    """

    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return Result("decision-documents", "unreadable", error=f"read input: {exc}", fields={"files": None},
                      block=BLOCK)  # fmt: skip
    return Result("decision-documents", "read", fields={"files": decision_documents(text.split("\n"))}, block=BLOCK)


def read_merge(
    gateway: Gateway, pr: int, merge_rc: int, *, issue: int = 0, head: str = "", files: str = "", log_prefix: str = "",
    env: Mapping[str, str] | None = None, hold: tuple[str, str] = ("", ""), repo: str = "", dry_run: bool = False,
) -> Result:
    """``merge-step merge``: ``decide_merge``, reading the PR and its own comments only after a failure, with ``post``.

    A ``held`` outcome whose hold has been on for 4 hours also registers the one ``merge_hold_reminder`` of that hold
    (``merge_hold_reminder.remind``, #1226); a failed registration only warns, and the outcome stays ``held``.
    """

    facts: dict[str, Any] = {"merge_rc": merge_rc, "merged": None, "confirmation_pending": None}
    if merge_rc != 0:
        try:
            facts["merged"] = gateway.pull_request(pr).get("merged_at") is not None
        except GatewayError:
            facts["merged"] = None
        if facts["merged"]:
            own = list_markers(gateway, pr, marker=CONFIRMATION_PENDING, env=env)
            facts["confirmation_pending"] = bool(own.fields["comments"]) if own.result == "read" else None
    decided = decide_merge(facts)
    post = merge_post(decided["outcome"], {"pr": pr, "issue": issue, "head": head, "files": files,
                                            "log_prefix": log_prefix, "hold": hold})  # fmt: skip
    remind(gateway, repo, pr, decided["outcome"], hold, dry_run=dry_run)
    return Result("merge", "read", fields={**decided, "facts": facts, "post": post}, block=BLOCK)


# ── what the dispatcher posts (#778) ──────────────────────────────────────────


def _post(*, log: list[str] | None = None, error: list[str] | None = None, rc: int = 0,
          blocker: dict[str, Any] | None = None, count_failure: dict[str, Any] | None = None) -> dict[str, Any]:
    """``log`` (stdout lines), ``error`` (stderr lines), ``rc`` (the shim's return code), ``blocker`` (``null``, or
    ``type``, ``marker``, ``reason``, ``unblocked_when``, ``state`` and ``next`` = command, number, where, then) and
    ``count_failure`` (``null``, or the arguments of ``evidence_record_failure``)."""

    return {"log": log or [], "error": error or [], "rc": rc, "blocker": blocker, "count_failure": count_failure}


def _blocker(*, type_: str = "", marker: str = "", reason: str = "", unblocked_when: str = "", state: str = "",
             next_step: tuple[str, str, str, str] = ("", "", "", "")) -> dict[str, Any]:
    return {"type": type_, "marker": marker, "reason": reason, "unblocked_when": unblocked_when, "state": state,
            "next": list(next_step)}  # fmt: skip


def files_line(path: str) -> str:
    """The decision documents the merge script names on stderr (``Files: <path> ...``, #502), from the file the shim
    saved it in; empty when no such line exists or the file cannot be read."""

    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace") if path else ""
    except OSError:
        return ""
    return next((line.rsplit("Files: ", 1)[1] for line in text.splitlines() if "Files: " in line), "")


def hold_line(path: str) -> tuple[str, str]:
    """The hold the merge script names on stderr (``Merge hold: #<issue> since <time>``, #1225): ``(issue, since)``,
    ``("", "")`` for an unreadable hold, no such line or a file that cannot be read."""

    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace") if path else ""
    except OSError:
        return "", ""
    found = next((m for m in map(_HOLD_LINE.match, text.splitlines()) if m), None)
    return (found.group(1), found.group(2)) if found else ("", "")


def decision_files_text(files: str) -> str:
    """The first ``DECISION_FILES_SHOWN`` files of the merge script's ``Files:`` line, then "and <k> more" (#502)."""

    names = files.split()
    if len(names) > DECISION_FILES_SHOWN:
        return ", ".join(names[:DECISION_FILES_SHOWN]) + f", and {len(names) - DECISION_FILES_SHOWN} more"
    return ", ".join(names)


def merge_post(outcome: str, facts: Mapping[str, Any]) -> dict[str, Any]:
    """What the dispatcher posts after ``decide_merge``'s ``outcome`` (#778).

    ``facts``: ``pr``, ``issue``, ``head`` (the head the merge ran on, empty when unknown), ``files`` (the merge
    script's ``Files:`` line, space-separated), ``log_prefix`` and ``hold`` (``hold_line``). ``merged`` and
    ``confirmation_retry`` log a line and return 0, so the confirmation is settled next. ``held`` (#1225) logs the one
    ``[MERGE HOLD]`` line and returns 0 with no blocker, no failure count and no marker; the shim ends the PR's
    merge step there and the run goes on. ``decision_documents`` posts the decision-document blocker
    (ADR-011, #502) and any other outcome the generic merge blocker; both carry the merge-attempt marker of the head
    and return 1 (the shim exits 1).
    """

    pr, issue, head, prefix = facts.get("pr"), facts.get("issue"), str(facts.get("head") or ""), facts.get("log_prefix") or ""
    if outcome == "merged":
        return _post(log=[f"✓ /merge completed for PR #{pr}"])
    if outcome == "confirmation_retry":
        return _post(log=[f"{prefix}[RESUME] #{issue}: PR #{pr} is merged but its confirmation comment was not posted; "
                          "retried on a later run"])  # fmt: skip
    if outcome == "held":
        hold_issue, since = (list(facts.get("hold") or ()) + ["", ""])[:2]
        text = f"held by #{hold_issue} since {since or 'unknown'}" if hold_issue else "held: the hold could not be read"
        return _post(log=[f"{prefix}[MERGE HOLD] PR #{pr} {text}"])
    marker = attempt_marker("merge", int(pr), head) if head and isinstance(pr, int) else ""
    if outcome == "decision_documents":
        files = decision_files_text(str(facts.get("files") or ""))
        return _post(rc=1, blocker=_blocker(
            marker=marker,
            reason=f"PR #{pr} changes decision documents (ADR-011; lessons: spec #617): "
                   f"{files or '(files not reported)'}. The PO reviews and merges it personally in GitHub. This is a "
                   "planned step, not a failure.",
            unblocked_when=f"The PO has reviewed and merged PR #{pr} in GitHub, then replies with a line that is exactly "
                           "/unblock.",
            state=f"waiting for the PO to review and merge PR #{pr}; the story stays in the merge step",
            next_step=("/unblock", str(issue), "a reply on GitHub",
                       f"the dispatcher continues after the PO has reviewed and merged PR #{pr} in GitHub")))
    return _post(rc=1, blocker=_blocker(marker=marker, next_step=("/merge", str(pr), "", "")))


def confirmation_post(outcome: str | None, facts: Mapping[str, Any], fields: Mapping[str, Any]) -> dict[str, Any]:
    """What the dispatcher posts after ``decide_confirmation``'s ``outcome`` (#778); ``rc`` is the shim's return code.

    0: cleanup may follow (``confirmed``, ``po_merged``, ``waived``); 1: the confirmation is still missing and the story
    stays in the merge step; 2: retrying stopped, waiting for the PO's ``/unblock`` (``gave_up``). ``retry`` returns the
    retry's ``rc``. ``missing`` counts the failure (``count_failure``; the shim returns what
    ``evidence_record_failure`` returns). An outcome that cannot be decided (``None``, unreadable) waits for the next
    run with the retry's code, or 1, and counts nothing. ``facts``: ``pr``, ``issue``, ``retry_rc``, ``merged_at``
    (empty when unreadable), ``log_prefix`` and ``notes`` (logged first, on stderr).
    """

    pr, issue, prefix = facts.get("pr"), facts.get("issue"), facts.get("log_prefix") or ""
    notes = [f"{prefix}[RESUME] #{issue}: {note}" for note in facts.get("notes") or [] if note]
    if outcome == "retry":
        return _post(error=notes, rc=_rc(fields.get("rc")) or 1)
    if outcome == "confirmed":
        return _post(error=notes)
    if outcome == "po_merged":
        return _post(error=notes, log=[f"{prefix}[RESUME] #{issue}: PR #{pr} changes decision documents and the PO merged "
                                       "it; no merge confirmation from the dispatcher is expected"])  # fmt: skip
    if outcome == "waived":
        return _post(error=notes, log=[f"{prefix}[RESUME] #{issue}: the missing merge confirmation on PR #{pr} was waived "
                                       "with /unblock"])  # fmt: skip
    if outcome == "gave_up":
        return _post(error=notes, rc=2, log=[
            f"{prefix}[RESUME SKIP] #{issue}: PR #{pr} is merged but carries no merge confirmation from the dispatcher; "
            "retrying stopped, waiting for a PO /unblock line"])
    if outcome == "missing":
        return _post(rc=1, error=[*notes, f"{prefix}[RESUME SKIP] #{issue}: PR #{pr} is merged but carries no merge "
                                          "confirmation from the dispatcher; cleanup waits"],
                     count_failure={"item": "merge-confirmation-missing", "ref": f"pr{pr}",
                                     "what": f"the merge confirmation on PR #{pr} (no confirmation and no pending text exist)",
                                     "target": str(pr), "since": str(facts.get("merged_at") or ""), "kind": "merge-gate"})
    rc = _rc(facts.get("retry_rc")) or 1
    return _post(rc=rc, error=[*notes, f"{prefix}[RESUME SKIP] #{issue}: the merge confirmation on PR #{pr} could not be "
                                      "decided; cleanup waits for the next run"])  # fmt: skip


def owner_unwritten_post(issue: int, pr: int, head: str, cause: str) -> dict[str, Any]:
    """What the dispatcher posts when neither the merge-owner marker nor its pending copy could be written (#540, #778).

    No later run could tell that this head is the session's own, so the run stops (``rc`` 1, an unexpected exit that
    sends ``dispatcher_error``) instead of advancing without ownership, and says the true reason on the story now with
    the marker the next run reads (``merge_owner_missing_marker``), so it does not post a neutral blocker. Every path
    that records merge ownership (new work, a fix round, a failed session) gets this one answer.
    """

    short = head[:7]
    return _post(rc=1, error=[
        f"Error: could not record merge ownership or its pending copy on PR #{pr}; stopping before the hand-off so the "
        "story does not advance without it."], blocker=_blocker(
        type_="resource", marker=merge_owner_missing_marker(pr, head),
        unblocked_when=f"the PO merges PR #{pr} by hand with /merge {pr} and then runs /cleanup {pr} "
                       "(docs/TAKEOVER-RULES.md → Merge Takeover)",
        state=f"the merge-owner record could not be written for head {short} on PR #{pr} (the dispatcher's own session "
              f"pushed it, but the comment write failed after 6 attempts); cause: {cause or 'unknown'}; the dispatcher "
              "does not merge it",
        next_step=("/merge", str(pr), CLAUDE_OR_CODEX, f"the PO runs /cleanup {pr} (Merge Takeover)")))


def read_owner(issue: int, pr: int, head: str, cause: str) -> Result:
    """``merge-step owner``: ``owner_unwritten_post`` under ``post``; reads nothing."""

    return Result("owner", "read", fields={"outcome": "unwritten", "post": owner_unwritten_post(issue, pr, head, cause)},
                  block=BLOCK)  # fmt: skip


# ── the merge confirmation ────────────────────────────────────────────────────


def _merged_by_po(pr: Any, issue: int, po_login: str) -> tuple[bool, str]:
    """The PR facts of ``po_merged_decision``: merged, its body closes ``issue`` and ``merged_by`` is ``po_login``."""

    if not isinstance(pr, Mapping):
        return False, "PR #{pr} could not be read for the PO-merge check; handled as an unconfirmed merge"
    if pr.get("merged_at") is None or not closes_issue(str(pr.get("body") or ""), issue):  # the one rule (#1118)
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
    return bool(decision_documents(str(name) for name in files)), ""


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
    gateway: Gateway, pr: int, issue: int, retry_rc: int, *, settings: Settings | None = None, log_prefix: str = "",
    env: Mapping[str, str] | None = None,
) -> Result:
    """``merge-step confirmation``: ``decide_confirmation``, reading each fact only when the decision needs it.

    ``notes`` lists the reasons a PO-merge fact could not be read; ``post`` (``confirmation_post``) logs them first.
    """

    settings = settings or Settings.from_env(env)
    facts: dict[str, Any] = {"retry_rc": retry_rc}
    notes: list[str] = []
    pr_data: dict[str, Any] = {}

    def done() -> Result:
        decided = decide_confirmation(facts)
        post = confirmation_post(decided["outcome"], {"pr": pr, "issue": issue, "retry_rc": retry_rc, "notes": notes,
                                                      "merged_at": pr_data.get("merged_at"), "log_prefix": log_prefix},
                                 decided)  # fmt: skip
        return Result("confirmation", "read", fields={**decided, "facts": facts, "notes": notes, "post": post},
                      block=BLOCK)  # fmt: skip

    if retry_rc != 0:
        return done()
    facts["confirmed"] = _confirmed(gateway, pr, env)
    if facts["confirmed"] is True:
        return done()
    facts["po_merged"] = _po_merged(gateway, pr, issue, settings.po_login, notes, pr_data)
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


def _po_merged(gateway: Gateway, pr: int, issue: int, po_login: str, notes: list[str], read: dict[str, Any]) -> bool:
    """``po_merged_decision`` read through the gateway; ``read`` keeps the PR (its ``merged_at`` for the count)."""
    try:
        data: Any = gateway.pull_request(pr)
    except GatewayError:
        data = None
    if isinstance(data, Mapping):
        read.update(data)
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
    "BLOCK", "CONFIRMATION_OUTCOMES", "MERGE_OUTCOMES", "confirmation_post", "decide_confirmation", "decide_merge",
    "decision_files_text", "files_line", "hold_line", "merge_post", "owner_unwritten_post", "po_merged_decision", "read_confirmation", "read_merge",
    "read_owner",
]
