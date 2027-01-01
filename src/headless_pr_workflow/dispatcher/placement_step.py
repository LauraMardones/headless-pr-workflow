"""The weekly placement list and the PO's reply, written: the one caller of ``placement.plan`` (issue #1171, Feature #1162)."""

# ``hpw dispatcher catch-all-age --queue`` runs it on every enabled cycle (``step_retry``). One run reads the open issues
# under the catch-all Feature (``CATCH_ALL_FEATURE``) with their comments and the comments of the Feature's issue once,
# calls ``placement.plan`` and writes what the plan returns, unchanged: the list comment on the Feature's issue with one
# ``placement_list`` Slack event, and for each unacknowledged PO reply its ``## Placement answer`` comments on the answered
# issues, then its acknowledgement on the Feature's issue (the write order of ``placement.py``). It decides nothing: due,
# rows and every text come from the plan. The answer comments already on the issues join the Feature's comments as the
# plan's input, so their markers keep a later cycle from writing a second copy.
#
# Fail closed: a read that fails, or a plan that cannot run, writes nothing. A failed write is left to the next cycle (the
# marker of the text is then still missing); a failed list post registers no event. A failed registration after a posted
# list is tried again by every later cycle of that week: the week's list comment is registered again (the retry script's
# ``register`` is idempotent per key, so a registered event is queued once). Every line goes to stderr as
# ``[PLACEMENT] ...``; under ``--dry-run`` it prints what it would post and posts and registers nothing.

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from ..catch_all import CATCH_ALL_FEATURE
from ..next_step import GITHUB_REPLY, LABEL, render as render_next_step
from . import placement
from .gateway import Gateway, GatewayError, mask_tokens
from .write import Settings, write_comment

HEADER = "[PLACEMENT]"
EVENT = "placement_list"
RETRY_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "dispatcher-notify-retry.sh"
Register = Callable[[list[str]], bool]


def _say(line: str) -> None:
    print(mask_tokens(f"{HEADER} {line}"), file=sys.stderr)


def read(gateway: Gateway) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """``(issues, placement)`` for ``placement.plan``; raises ``GatewayError`` on a read failure.

    ``issues`` are the open issues whose ``Feature group:`` line names the catch-all Feature, each with its comments;
    ``placement`` is the comments of the Feature's issue plus the answer comments already on those issues.
    """

    issues: list[dict[str, Any]] = []
    for issue in gateway.list_open_issues():
        number = issue.get("number")
        feature = placement._FEATURE_GROUP.search(str(issue.get("body") or ""))
        if not isinstance(number, int) or not feature or int(feature.group(1)) != CATCH_ALL_FEATURE:
            continue
        issues.append({"number": number, "title": issue.get("title") or "", "state": issue.get("state") or "open",
                       "html_url": issue.get("html_url") or "", "body": issue.get("body") or "",
                       "comments": gateway.list_comments(number)})  # fmt: skip
    answers = [c for i in issues for c in i["comments"] if f"<!-- {placement.ANSWER_MARKER_PREFIX} " in str(c.get("body") or "")]
    return issues, [*gateway.list_comments(CATCH_ALL_FEATURE), *answers]


def next_step() -> str:
    """The Slack message's next step, rendered by ``hpw next-step``'s renderer (the one source), without its label."""

    step = render_next_step("#<n>: Decision <letter>", CATCH_ALL_FEATURE, GITHUB_REPLY,
                            "the dispatcher's next cycle posts a Placement answer on each issue you named")  # fmt: skip
    return step.removeprefix(f"{LABEL}: ")


def event_context(week: str, rows: list[placement.Row], url: str) -> dict[str, Any]:
    """The ``placement_list`` event context: week, count, the list comment's URL, one row per issue and the next step."""

    return _context(week, [{"issue": r.issue, "title": r.title} for r in rows], url)


def _context(week: str, rows: list[dict[str, Any]], url: str) -> dict[str, Any]:
    return {"week": week, "count": len(rows), "url": url, "rows": rows, "instructions": placement.REPLY_INSTRUCTIONS,
            "next_step": next_step()}  # fmt: skip


def _register(argv: list[str]) -> bool:
    try:
        return subprocess.run(argv, stdout=subprocess.DEVNULL, check=False).returncode == 0
    except OSError:
        return False


def _queue(repo: str, week: str, context: dict[str, Any], register: Register | None) -> None:
    """Register the week's ``placement_list`` event, keyed ``placement_list:<feature>:<week>``; a failure only warns."""

    argv = ["bash", str(RETRY_SCRIPT), "register", "--repo", repo, "--event", EVENT, "--issue", str(CATCH_ALL_FEATURE),
            "--since", week, "--context", json.dumps(context)]  # fmt: skip
    if not (register or _register)(argv):
        _say(f"Warning: could not register {EVENT}:{CATCH_ALL_FEATURE}:{week}")


def posted_list(week: str, issues: list[dict[str, Any]], comments: list[dict[str, Any]], po_login: str) -> dict[str, Any] | None:
    """The event context of the week's list comment already on the Feature's issue, or ``None`` when there is none.

    The rows are the issues its marker names, with the titles of this read; a later cycle registers it again, so a
    registration that failed after the post is retried (issue #1171, review of PR #1189)."""

    found = [item for item in placement.list_comments(comments, po_login=po_login) if item["week"] == week]
    if not found:
        return None
    titles = {i["number"]: i["title"] for i in issues}
    listed = [{"issue": n, "title": titles.get(n, "")} for n in found[-1]["issues"]]
    return _context(week, listed, str(found[-1]["comment"].get("html_url") or ""))


def _post(gateway: Gateway, number: int, body: str, what: str, settings: Settings | None) -> str | None:
    """Post ``body`` with the verified write; the comment's URL, or ``None`` after an error line."""

    outcome = write_comment(gateway, number, body, settings=settings)
    if outcome.result not in ("written", "already"):
        _say(f"Error: could not post {what} on #{number}: {outcome.error or outcome.result}")
        return None
    url = str(outcome.fields.get("url") or "")
    _say(f"{what} posted on #{number}: {url}")
    return url


def run(gateway: Gateway, repo: str, *, dry_run: bool = False, now: datetime | None = None, env: dict[str, str] | None = None,
        settings: Settings | None = None, register: Register | None = None) -> dict[str, Any]:  # fmt: skip
    """Post the due list and the texts of each unacknowledged reply; ``{"result": "done" | "unreadable", "posted": [...]}``."""

    now = now or datetime.now(timezone.utc)
    po_login = placement.po_login_of(os.environ if env is None else env)
    try:
        issues, comments = read(gateway)
    except GatewayError as exc:
        _say(f"Error: cannot read the catch-all issues or comments: {exc}; nothing posted")
        return {"result": "unreadable", "posted": [], "error": str(exc)}
    try:
        planned = placement.plan(now, issues, comments, po_login=po_login)
    except Exception as exc:  # noqa: BLE001 — a plan that cannot run writes nothing
        _say(f"Error: the placement plan cannot run: {exc}; nothing posted")
        return {"result": "unreadable", "posted": [], "error": str(exc)}

    posted: list[str] = []
    due, rows = planned["due"], planned["rows"]
    if not due["due"]:
        _say(f"nothing due: {due['reason']}")
        context = posted_list(due["week"], issues, comments, po_login)
        if context is not None and not dry_run:
            _queue(repo, due["week"], context, register)
    elif dry_run:
        _say(f"[DRY RUN] would post the list for {due['week']} on #{CATCH_ALL_FEATURE} and register {EVENT}:\n{planned['list']}")
    else:
        url = _post(gateway, CATCH_ALL_FEATURE, planned["list"], f"list for {due['week']}", settings)
        if url is not None:
            posted.append(url)
            _queue(repo, due["week"], event_context(due["week"], rows, url), register)

    for reply in planned["replies"]:
        if dry_run:
            for issue, text in reply.answers.items():
                _say(f"[DRY RUN] would post the answer to reply {reply.comment_id} on #{issue}:\n{text}")
            _say(f"[DRY RUN] would post the acknowledgement of reply {reply.comment_id} on #{CATCH_ALL_FEATURE}:\n{reply.ack}")
            continue
        answered = [_post(gateway, issue, text, f"answer to reply {reply.comment_id}", settings) for issue, text in reply.answers.items()]
        posted += [url for url in answered if url is not None]
        if None in answered:
            continue  # the acknowledgement completes a reply: it waits until every answer is on its issue
        url = _post(gateway, CATCH_ALL_FEATURE, reply.ack, f"acknowledgement of reply {reply.comment_id}", settings)
        if url is not None:
            posted.append(url)
    return {"result": "done", "posted": posted}
