"""The PO's merge hold (issue #1225, Feature #1202 → F3.1): whether the dispatcher may merge a PR right now."""

# While any issue of the repository, open or closed, carries the label ``merge-hold``, the dispatcher merges no PR.
# ``scripts/dispatcher-merge.sh`` asks ``hpw dispatcher merge-step hold`` after the merge gate and the head check pass
# and right before ``hpw merge-pr --execute``, and exits 4 for ``held`` and ``unreadable`` (and when ``hpw`` fails or
# prints no usable answer). The label is read live at that call, so a label the PO sets after a run started still
# holds the merge. Only the PO adds or removes it; no pull request can change it (lesson
# ``guard-settings-need-a-trusted-base.md``). The hold can only stop a merge, never allow one:
#
# * ``clear``: no issue carries the label (a label that was removed, and a pull request carrying it, do not count);
# * ``held``: at least one issue carries it. The answer names the issue whose standing label is oldest (ties: the
#   lower issue number); a standing time that cannot be read is sorted last and printed as ``unknown``. A timeline
#   that cannot be read never turns a present label into ``clear``;
# * ``unreadable``: the issue list cannot be read; the merge script decides it as ``held``.
#
# The standing label of an issue is its newest ``labeled`` event of ``merge-hold`` with no later ``unlabeled`` event;
# its time is that event's ``created_at``.

from __future__ import annotations

from typing import Any, Iterable, Mapping

from .gateway import Gateway, GatewayError
from .write import Result

BLOCK = "merge-step"
HOLD_LABEL = "merge-hold"
HOLD_RESULTS = ("clear", "held", "unreadable")
UNKNOWN = "unknown"


def standing_since(events: Iterable[Mapping[str, Any]], label: str = HOLD_LABEL) -> str | None:
    """The ``created_at`` of the newest ``labeled`` event of ``label`` with no later ``unlabeled`` event.

    ``events`` are in the order of the issue events API (oldest first). ``None`` when no such event exists or its
    time is empty.
    """

    since: str | None = None
    for event in events:
        name = (event.get("label") or {}).get("name") if isinstance(event.get("label"), Mapping) else event.get("label")
        if name != label:
            continue
        if event.get("event") == "labeled":
            since = str(event.get("created_at") or "") or None
        elif event.get("event") == "unlabeled":
            since = None
    return since


def decide_hold(issues: Any, timelines: Mapping[int, Any]) -> dict[str, Any]:
    """The hold answer from the labelled issues and their ``merge-hold`` events.

    ``issues``: the REST issue list for the label (``None`` when it could not be read); pull requests are dropped
    here too. ``timelines``: issue number → its label events, or ``None`` when they could not be read. An issue whose
    events can be read and show no standing label (removed between the two reads) does not hold.
    """

    if not isinstance(issues, list):
        return {"result": "unreadable", "issue": None, "since": None, "holds": []}
    holds: list[dict[str, Any]] = []
    for item in issues:
        number = item.get("number") if isinstance(item, Mapping) else None
        if not isinstance(number, int) or isinstance(number, bool) or "pull_request" in item:
            continue
        events = timelines.get(number)
        if isinstance(events, list):
            since = standing_since(e for e in events if isinstance(e, Mapping))
            if since is None:
                continue
        else:
            since = UNKNOWN
        holds.append({"issue": number, "since": since})
    holds.sort(key=lambda h: (h["since"] == UNKNOWN, h["since"], h["issue"]))
    if not holds:
        return {"result": "clear", "issue": None, "since": None, "holds": []}
    return {"result": "held", "issue": holds[0]["issue"], "since": holds[0]["since"], "holds": holds}


def read_hold(gateway: Gateway) -> Result:
    """``merge-step hold``: ``decide_hold`` over a live read of the labelled issues and their label events.

    The answer is produced for every read (exit 0); ``result`` carries ``clear``, ``held`` or ``unreadable``.
    """

    try:
        issues: Any = gateway.issues_with_label(HOLD_LABEL)
    except GatewayError as exc:
        return Result("hold", "read", fields=decide_hold(None, {}), error=str(exc), block=BLOCK)
    timelines: dict[int, Any] = {}
    for item in issues:
        number = item.get("number") if isinstance(item, Mapping) else None
        if not isinstance(number, int) or "pull_request" in item:
            continue
        try:
            timelines[number] = gateway.issue_label_events(number)
        except GatewayError:
            timelines[number] = None
    return Result("hold", "read", fields=decide_hold(issues, timelines), block=BLOCK)


__all__ = ["BLOCK", "HOLD_LABEL", "HOLD_RESULTS", "UNKNOWN", "decide_hold", "read_hold", "standing_since"]
