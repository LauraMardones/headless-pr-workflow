"""The catch-all issues that wait too long: ``hpw dispatcher catch-all-age`` (issue #1013, Feature #912, F16.1 and F16.2)."""

# It reads the open issues under ``CATCH_ALL_FEATURE`` with ``read_facts`` and prints one ``[CATCH-ALL AGE]`` block,
# oldest first. A wait is read from facts alone; the rule has no write, no board read and queues nothing:
#   unsorted        more than 2 days since the issue's creation (the ``unsorted`` fact of #999);
#   unanswered      more than 5 days since the open decision blocker's comment;
#   waits-for-spec  more than 5 days since the PO's ``/unblock``, when the refinement after it does not pass and the
#                   spec it waits for is ``not-merged``. A spec that is ``unreadable`` is not listed as waiting.
# The ends of a wait (the spec merges, a refinement passes, the issue closes or leaves the Feature) are not tests of
# their own: the issue's facts stop showing the wait. A read failure prints ``unreadable: <reason>`` and exits 0.
# ``--queue`` (issue #1014, F16.3) also registers one ``catch_all_wait`` event for each item more than 120 hours old,
# through ``scripts/dispatcher-notify-retry.sh register`` (key ``catch_all_wait:<issue>:<since>``, so a later run adds none).

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..catch_all import CATCH_ALL_EPIC, CATCH_ALL_FEATURE
from ..next_step import CLAUDE_CODE, CODEX, GITHUB_REPLY, LABEL, render as render_next_step
from .facts import read_facts
from .gateway import Gateway, GatewayError
from .notify import catch_all_wait_event

BLOCK = "catch-all-age"
HEADER = "[CATCH-ALL AGE]"
UNSORTED_AFTER = timedelta(hours=48)
BLOCKER_AFTER = timedelta(hours=120)
EVENT = "catch_all_wait"
RETRY_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "dispatcher-notify-retry.sh"


def _parse(text: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _wait(entry: dict[str, Any], issue: dict[str, Any]) -> tuple[str, str, str, str] | None:
    """``(kind, since, detail, threshold)`` of the wait of one issue, or ``None``; an issue is at most one kind."""

    blocker, refinement = entry.get("decision_blocker"), entry.get("refinement")
    if not isinstance(blocker, dict) or not isinstance(refinement, dict):
        return None  # unreadable facts: not listed as waiting
    if entry.get("unsorted") is True:
        return "unsorted", str(issue.get("created_at") or ""), "no sort entry", "unsorted"
    if blocker.get("state") == "open":
        return "unanswered", str(blocker.get("created_at") or ""), str(blocker.get("url") or "no comment URL"), "blocker"
    unblocked_at, waits = blocker.get("unblocked_at"), refinement.get("waits_for_spec")
    if blocker.get("state") != "unblocked" or not isinstance(waits, dict) or waits.get("state") != "not-merged":
        return None
    after, since = _parse(refinement.get("created_at")), _parse(unblocked_at)
    if refinement.get("refine_check") == "pass" or after is None or since is None or after <= since:
        return None
    if waits.get("epic") is not None:
        spec = f"/spec {waits['epic']}"
    elif waits.get("pr") is not None:
        spec = f"spec PR #{waits['pr']}"
    else:
        spec = "/spec"
    return "waits-for-spec", str(unblocked_at), f"{spec} not merged", "blocker"


def refinement_spec(entry: dict[str, Any]) -> dict[str, Any]:
    waits = (entry.get("refinement") or {}).get("waits_for_spec")
    return waits if isinstance(waits, dict) else {}


def _unreadable(entry: dict[str, Any]) -> bool:
    """Whether a read failure hides the wait of this issue: its facts, or the spec its refinement waits for, are unreadable."""

    if str(next(iter(entry.get("reasons") or []), "")).startswith("unreadable"):
        return True
    if entry.get("feature") != CATCH_ALL_FEATURE:
        return False
    blocker, refinement = entry.get("decision_blocker"), entry.get("refinement")
    if not isinstance(blocker, dict) or not isinstance(refinement, dict):
        return True
    waits = refinement.get("waits_for_spec")
    return blocker.get("state") == "unblocked" and isinstance(waits, dict) and waits.get("state") == "unreadable"


def read_items(gateway: Gateway, repo: str, *, now: datetime | None = None) -> list[dict[str, Any]]:
    """The items that wait too long, oldest ``since`` first, ties by issue number; raises ``GatewayError`` on a read failure."""

    return read_outcome(gateway, repo, now=now)[0]


def read_outcome(gateway: Gateway, repo: str, *, now: datetime | None = None) -> tuple[list[dict[str, Any]], list[int]]:
    """``read_items`` plus the numbers of the open issues whose wait could not be read (absent from the list, not resolved)."""

    now = now or datetime.now(timezone.utc)
    result = read_facts(gateway, repo, epic=CATCH_ALL_EPIC)
    if result.result != "read":
        raise GatewayError("read catch-all facts", result.error or "facts unreadable")
    open_issues = {i["number"]: i for i in gateway.list_open_issues() if isinstance(i.get("number"), int)}
    items: list[dict[str, Any]] = []
    unreadable: list[int] = []
    for entry in result.fields["issues"]:
        issue = open_issues.get(entry.get("number"))
        if issue is not None and _unreadable(entry):
            unreadable.append(entry["number"])
        if issue is None or entry.get("feature") != CATCH_ALL_FEATURE:
            continue
        wait = _wait(entry, issue)
        since = _parse(wait[1]) if wait else None
        if wait is None or since is None:
            continue
        elapsed = now - since
        if elapsed <= (UNSORTED_AFTER if wait[3] == "unsorted" else BLOCKER_AFTER):
            continue
        items.append({"issue": entry["number"], "kind": wait[0], "since": wait[1], "days": elapsed.days, "detail": wait[2],
                      "url": issue.get("html_url"), "title": str(entry.get("title") or ""),
                      "spec": refinement_spec(entry)})  # fmt: skip
    return sorted(items, key=lambda i: (_parse(i["since"]), i["issue"])), sorted(unreadable)


def run(gateway: Gateway, repo: str, *, now: datetime | None = None) -> dict[str, Any]:
    """``{"result": "listed" | "none" | "unreadable", "items": [...], "unreadable": [issue numbers], "error"?}``."""

    try:
        items, unreadable = read_outcome(gateway, repo, now=now)
    except GatewayError as exc:
        return {"result": "unreadable", "items": [], "unreadable": [], "error": str(exc)}
    return {"result": "listed" if items else "none", "items": items, "unreadable": unreadable}


def next_step(item: dict[str, Any]) -> str:
    """The item's next step, rendered by ``hpw next-step``'s renderer (the one source), without its label."""

    number, kind, spec = item["issue"], item["kind"], item.get("spec") or {}
    if kind == "unanswered":
        step = render_next_step("/unblock", number, GITHUB_REPLY, "the dispatcher's next run starts /refine " + str(number))
    elif kind == "unsorted":
        step = render_next_step("/catch-all-sort", number, CLAUDE_CODE, "the sort entry or a decision blocker ends the wait")
    elif spec.get("pr") is not None:
        step = render_next_step("review and merge the spec PR", spec["pr"], GITHUB_REPLY, "the next `/refine <n>` resumes")
    elif spec.get("epic") is not None:
        step = render_next_step("/spec", spec["epic"], f"{CLAUDE_CODE} or {CODEX}",
                                "the PO merges the spec PR and the next `/refine <n>` resumes")  # fmt: skip
    else:
        step = render_next_step('/spec "<working title>"', number, f"{CLAUDE_CODE} or {CODEX}",
                                "the PO merges the spec PR and the next `/refine <n>` resumes")  # fmt: skip
    return step.removeprefix(f"{LABEL}: ")


def queue(outcome: dict[str, Any], repo: str, *, dry_run: bool = False, now: datetime | None = None) -> None:
    """Register one ``catch_all_wait`` event for each item more than 120 hours old; a failure only warns (the next cycle retries)."""

    now = now or datetime.now(timezone.utc)
    for item in outcome["items"] if outcome["result"] == "listed" else []:
        since = _parse(item["since"])
        if since is None or now - since <= BLOCKER_AFTER:
            continue
        context = catch_all_wait_event(repo, item, next_step(item)).fields["context"]
        argv = ["bash", str(RETRY_SCRIPT), "register", "--repo", repo, "--event", EVENT, "--issue", str(item["issue"]),
                "--since", item["since"], "--context", json.dumps(context)]  # fmt: skip
        if dry_run:
            argv.append("--dry-run")
        try:
            ok = subprocess.run(argv, stdout=subprocess.DEVNULL, check=False).returncode == 0
        except OSError:
            ok = False
        if not ok:
            print(f"{HEADER} Warning: could not register {EVENT}:{item['issue']}:{item['since']}", file=sys.stderr)


def human_lines(outcome: dict[str, Any]) -> list[str]:
    if outcome["result"] == "unreadable":
        return [f"{HEADER} unreadable: {outcome.get('error') or 'unknown'}"]
    items = outcome["items"]
    if not items:
        return [f"{HEADER} none"]
    count = len(items)
    lines = [f"{HEADER} {count} catch-all {'issue waits' if count == 1 else 'issues wait'} too long, oldest first:"]
    lines += [f"{HEADER} #{i['issue']} {i['kind']} {i['days']}d since {i['since']}: {i['detail']} — {i['title']}" for i in items]
    return lines


def json_line(outcome: dict[str, Any]) -> dict[str, Any]:
    items = [{k: i[k] for k in ("issue", "kind", "since", "days", "url", "title")} for i in outcome["items"]]
    data: dict[str, Any] = {"operation": BLOCK, "result": outcome["result"], "items": items,
                            "unreadable": outcome.get("unreadable") or []}
    if outcome.get("error"):
        data["error"] = outcome["error"]
    return data
