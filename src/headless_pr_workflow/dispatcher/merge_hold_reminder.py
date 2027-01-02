"""The Slack reminder for a merge hold left on (issue #1226, Feature #1202 → F3.3): whether it is due, and its event."""

# ``merge_step.read_merge`` asks ``remind`` after every merge step. The reminder is due only when the step has just
# held a PR (outcome ``held`` of #1225), the merge script named the hold (``Merge hold: #<issue> since <time>``), its
# ``since`` is an ISO 8601 time and ``now - since`` is at least ``REMINDER_AFTER`` (4 hours; 3 hours 59 minutes is not
# due). An unreadable hold, a hold whose issue or ``since`` is unknown, and any other outcome are not due.
#
# A due reminder registers one ``merge_hold_reminder`` event through ``scripts/dispatcher-notify-retry.sh register``,
# as ``catch_all_age._register`` does for ``catch_all_wait``: key ``merge_hold_reminder:<issue>:<since>``, so a later
# run, a second held PR or a repeated merge pass adds none, and a label removed and added again (a new ``since``) is a
# new event. A failed registration prints one ``[NOTIFY] Warning:`` line on stderr and never changes the merge
# outcome; the next merge pass tries again. The retry script drops the record when ``hpw dispatcher merge-step hold``
# no longer names the hold (``resolved()``). Nothing here writes the label, a comment, a marker or a blocker.
# Under the dispatcher's dry run the merge script does not run, so no ``held`` outcome arises; ``dry_run`` also skips
# every read and the call.

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from ..next_step import LABEL, TERMINAL, render as render_next_step
from .gateway import Gateway, GatewayError

EVENT = "merge_hold_reminder"
REMINDER_AFTER = timedelta(hours=4)
RETRY_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "dispatcher-notify-retry.sh"
THEN = "the dispatcher's next merge pass merges the held PR"


def now() -> datetime:
    """The clock ``remind`` reads when none is given; tests replace it."""

    return datetime.now(timezone.utc)


def parse_since(since: Any) -> datetime | None:
    """``since`` as an aware time, or ``None`` when it is not an ISO 8601 time (``unknown``, empty, garbage)."""

    try:
        parsed = datetime.fromisoformat(str(since).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


def reminder_due(outcome: str, hold: tuple[str, str], at: datetime) -> bool:
    """The due rule: a ``held`` outcome whose hold names an issue and a ``since`` at least 4 hours before ``at``."""

    issue, since = (list(hold or ()) + ["", ""])[:2]
    parsed = parse_since(since)
    return outcome == "held" and str(issue).isdigit() and parsed is not None and at - parsed >= REMINDER_AFTER


def next_step(repo: str, issue: int) -> str:
    """The reminder's next step from the shared renderer, without its label: a terminal command that removes the label.

    Only removing the label ends the hold (a reply does not), so the step is the ``gh`` command, with the issue and the
    repository in it; a terminal step names no number of its own (PO's Decision B on #1226)."""

    command = f"gh issue edit {issue} --repo {repo} --remove-label merge-hold"
    return render_next_step(command, None, TERMINAL, THEN).removeprefix(f"{LABEL}: ")


def context(repo: str, issue: int, title: str, since: str, prs: list[int], at: datetime) -> dict[str, Any]:
    """The event context: ``issue``, ``issue_title``, ``issue_url``, ``since``, ``hours``, ``prs`` and ``next_step``."""

    parsed = parse_since(since)
    hours = int((at - parsed).total_seconds() // 3600) if parsed is not None else 0
    return {"issue": issue, "issue_title": title, "issue_url": f"https://github.com/{repo}/issues/{issue}",
            "since": since, "hours": hours, "prs": prs, "next_step": next_step(repo, issue)}  # fmt: skip


def register(repo: str, issue: int, since: str, ctx: dict[str, Any], runner: Callable[..., Any] = subprocess.run) -> bool:
    """Register the event through the retry script; ``False`` (and one warning on stderr) when that fails."""

    argv = ["bash", str(RETRY_SCRIPT), "register", "--repo", repo, "--event", EVENT, "--issue", str(issue),
            "--since", since, "--context", json.dumps(ctx)]  # fmt: skip
    try:
        ok = runner(argv, stdout=subprocess.DEVNULL, check=False).returncode == 0
    except OSError:
        ok = False
    if not ok:
        print(f"[NOTIFY] Warning: could not register {EVENT}:{issue}:{since}", file=sys.stderr)
    return ok


def remind(gateway: Gateway, repo: str, pr: int, outcome: str, hold: tuple[str, str], *, at: datetime | None = None,
           dry_run: bool = False) -> bool:  # fmt: skip
    """Register the reminder when it is due; ``True`` only when it was registered. Never raises for a failed read."""

    at = at or now()
    if dry_run or not repo or not reminder_due(outcome, hold, at):
        return False
    issue, since = int(hold[0]), hold[1]
    try:
        title = gateway.issue_title(issue)
    except GatewayError:
        title = "(unknown)"
    return register(repo, issue, since, context(repo, issue, title, since, [pr], at))


__all__ = ["EVENT", "REMINDER_AFTER", "context", "reminder_due", "next_step", "now", "parse_since", "register", "remind"]
