"""The usage-limit pause and the subscription allowance gate (issue #682, Epic #519, Feature #526)."""

# ``scripts/dispatcher-invoke.sh`` reads the allowance and the usage limit through ``scripts/dispatcher-allowance.sh`` and
# ``scripts/dispatcher-usage-limit.sh``, posts the comments, runs the hand-off and keeps the session start and the exit
# codes (ADR-014 §2). What follows is decided here, through ``hpw dispatcher usage-gate <operation>``:
#
# * ``allowance``: whether a session may start after the allowance script (``decide_allowance``), and the comment a
#   refusal leaves.
# * ``usage-limit``: whether a session may start after the usage-limit script (``decide_usage_limit``), and the comment a
#   refusal leaves.
# * ``limit-stop``: whether a finished session's stream shows a provider usage limit stop, and its reset time
#   (``limit_stop``); ``claude_limit_stop`` (``scripts/lib/claude-session.sh``) asks it.
# * ``pause``: what a session stopped at a provider usage limit leaves behind (``decide_pause``): whether a pushed fix-round
#   head is handed off first, and the one ``## Paused at a provider usage limit`` comment.
#
# Every decision is the one today's Bash made; a fact that cannot be read is decided as Bash decided it, never as a pass.
# The answer is one JSON object: ``action`` (``start`` or ``stop``), ``exit`` (the shell exit code of a stop), ``stdout``
# and ``stderr`` (the lines to print, in order), ``post`` and ``comment`` (the comment to post).
#
# ``model_selection`` and ``session_bounds`` stay in ``scripts/dispatcher-invoke.sh``: they are values of the session start
# (``EXECUTOR_MODEL``, ``AGENT_MAX_TURNS``), and ADR-014 leaves the session start to Bash.

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Mapping

from .gateway import Gateway
from .marker import list_markers
from .write import Result

BLOCK = "usage-gate"

ALLOWANCE_HEADING = "## Subscription allowance check"
USAGE_LIMIT_HEADING = "## Usage limit"
PAUSE_HEADING = "## Paused at a provider usage limit"

_PAUSE_UNKNOWN_RESET = "unknown — the dispatcher checks the allowance on every poll"
_PYTEST_NOT_RUN = ("pytest was not run on the pushed head; a draft PR with a red or missing pytest check is the "
                   "normal state during implementation")


def _text(value: Any) -> str:
    """A value as ``jq -r`` interpolates it."""

    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value == int(value) and abs(value) < 1e17:
        return str(int(value))
    if isinstance(value, (list, dict)):
        return json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    return str(value)


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _start() -> dict[str, Any]:
    return {"action": "start", "exit": 0, "stdout": [], "stderr": [], "post": False, "comment": ""}


def _stop(code: int, stdout: list[str], stderr: list[str], comment: str = "", post: bool = False) -> dict[str, Any]:
    return {"action": "stop", "exit": code, "stdout": stdout, "stderr": stderr, "post": post, "comment": comment}


def _fix_round_line(facts: Mapping[str, Any]) -> str:
    return (f"{facts.get('resumed_round', '')} not started; story stays in {facts.get('resumed_place', '')} and the "
            f"{facts.get('resumed_round', '')} is tried again on a later run")


def _newest_own_body(gateway: Gateway | None, issue: int, env: Mapping[str, str] | None) -> str:
    """The body of the newest comment of the dispatcher's own account; empty when none or unreadable (then it posts)."""

    if gateway is None:
        return ""
    own = list_markers(gateway, issue, env=env)
    comments = own.fields.get("comments") if own.result == "read" else None
    if not isinstance(comments, list) or not comments:
        return ""
    return str(comments[-1].get("body") or "") if isinstance(comments[-1], Mapping) else ""


# ── the subscription allowance gate ───────────────────────────────────────────


def allowance_comment(step: str, issue: int, decision: Mapping[str, Any]) -> str:
    """The comment a refusal or an unreadable allowance leaves on the story."""

    def window(label: str, value: Any) -> tuple[str, Mapping[str, Any]]:
        return label, value if isinstance(value, Mapping) else {}

    read = [w for w in (window("five-hour window", decision.get("five_hour")), window("weekly window", decision.get("weekly")))
            if w[1].get("remaining_percent") is not None]
    below = [w for w in read if _number(w[1]["remaining_percent"]) and _number(w[1].get("reserve_percent"))
             and w[1]["remaining_percent"] < w[1]["reserve_percent"]]
    refuse = decision.get("decision") == "refuse"
    if refuse:
        head = f"/{step} was not started for #{issue}: the subscription allowance is below the reserve the PO set."
    else:
        head = f"/{step} was not started for #{issue}: the subscription allowance could not be read, so nothing starts."
    shown = below if refuse else read
    lines = [f"- {label}: {_text(w.get('remaining_percent'))}% left, reserve {_text(w.get('reserve_percent'))}%, "
             f"resets {_text(w.get('resets_at')) if w.get('resets_at') is not None else 'unknown'}"
             for label, w in shown]
    parts = ["## Subscription allowance check", "", head, ""]
    if lines:
        parts += lines + [""]
    parts += [f"Reason: {_text(decision.get('reason'))}", "",
              f"The story stays at its current step. The dispatcher tries /{step} again on a later poll."]
    return "\n".join(parts)


def decide_allowance(facts: Mapping[str, Any], gateway: Gateway | None = None, *,
                     env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """What follows ``scripts/dispatcher-allowance.sh``.

    ``facts``: ``step``, ``issue``, ``rc`` (the script's exit code), ``decision`` (its stdout, parsed or not),
    ``fix_round`` (the start is a fix round), ``resumed_round`` and ``resumed_place`` (the words of a fix round's line).

    * exit 0: ``start``;
    * exit 1 (refuse): a stop with exit 0; before ``/implement`` nothing is written (the scheduler or the resume pass
      tries again), before any other step one comment, unless it is already the story's newest for the step (#293);
    * any other exit, or a script output with no decision: a stop with exit 1 (fail closed), with the same comment
      before a step other than ``/implement``.
    """

    rc = _int(facts.get("rc"))
    if rc == 0:
        return _start()
    step, issue = str(facts.get("step", "")), int(facts.get("issue") or 0)
    decision = facts.get("decision")
    if not (isinstance(decision, Mapping) and isinstance(decision.get("decision"), str)):
        decision = {"decision": "error", "reason": f"allowance check exited {_text(rc)} without a decision",
                    "five_hour": {}, "weekly": {}}
        rc = 2
    implement = step == "implement"
    fix_round = facts.get("fix_round") is True
    stdout: list[str] = []
    stderr: list[str] = []
    post = not implement
    if rc == 1:
        if implement and fix_round:
            stdout.append(f"[RESERVE SKIP] #{issue}: {_fix_round_line(facts)}")
        elif implement:
            stdout.append(f"[RESERVE SKIP] #{issue}: /implement not started; the scheduler may choose the story again on a later poll")
        else:
            stdout.append(f"[RESERVE SKIP] #{issue}: /{step} not started; commenting on the story")
    else:
        stderr.append(f"[ALLOWANCE ERROR] #{issue}: /{step} not started: {_text(decision.get('reason'))}")
        if implement and fix_round:
            stderr.append(f"#{issue} stays in {facts.get('resumed_place', '')}; the {facts.get('resumed_round', '')} is tried again on a later run")
        elif implement:
            stderr.append(f"#{issue}: /implement not started; the scheduler may choose the story again on a later poll")
    comment = ""
    if post:
        newest = _newest_own_body(gateway, issue, env)
        if newest.startswith(ALLOWANCE_HEADING) and f"/{step} was not started for #{issue}:" in newest:
            stdout.append(f"#{issue}: the allowance comment for /{step} is already the newest comment; not posting it again")
            post = False
        else:
            comment = allowance_comment(step, issue, decision)
    return _stop(0 if rc == 1 else 1, stdout, stderr, comment, post)


def read_allowance(gateway: Gateway, facts: Mapping[str, Any], *, env: Mapping[str, str] | None = None) -> Result:
    return Result("allowance", "read", fields=decide_allowance(facts, gateway, env=env), block=BLOCK)


# ── the daily usage limit ─────────────────────────────────────────────────────


def usage_limit_comment(step: str, issue: int, count: str, limit: str) -> str:
    if limit:
        head = (f"/{step} was not started for #{issue}: the dispatcher has started {count} of {limit} sessions today, "
                "the daily limit the PO set. New sessions start again at 00:00 UTC.")
    else:
        head = (f"/{step} was not started for #{issue}: USAGE_LIMIT_SESSIONS_PER_DAY is not set or is not a whole number "
                "of zero or more, so nothing starts.")
    return (f"## Usage limit\n\n{head}\n\nThe story stays at its current step. "
            f"The dispatcher tries /{step} again on a later poll.\n")


def decide_usage_limit(facts: Mapping[str, Any], gateway: Gateway | None = None, *,
                       env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """What follows ``scripts/dispatcher-usage-limit.sh check``.

    ``facts``: ``step``, ``issue``, ``rc``, ``output`` (the script's stdout, ``<count> <limit>``), ``fix_round``,
    ``resumed_round`` and ``resumed_place``.

    * exit 0: ``start``;
    * exit 1 (refuse): a stop with exit 0 and ``notify`` set (the first stop of a UTC day is announced once); before
      ``/implement`` nothing is written, before any other step one comment unless it is already the newest for the step;
    * any other exit: a stop with exit 1, with the same comment (empty count and limit) before a step other than
      ``/implement``.
    """

    rc = _int(facts.get("rc"))
    if rc == 0:
        return _start()
    step, issue = str(facts.get("step", "")), int(facts.get("issue") or 0)
    words = str(facts.get("output") or "").split()
    count, limit = (words + ["", ""])[0], (words + ["", ""])[1]
    implement = step == "implement"
    fix_round = facts.get("fix_round") is True
    stdout: list[str] = []
    stderr: list[str] = []
    post = not implement
    refuse = rc == 1
    if refuse:
        stdout.append(f"[USAGE LIMIT SKIP] #{issue}: /{step} not started; {count} of {limit} sessions today")
        target = stdout
    else:
        count = limit = ""
        target = stderr
    if implement and fix_round:
        target.append(f"#{issue} stays in {facts.get('resumed_place', '')}; the {facts.get('resumed_round', '')} is tried again on a later run")
    elif implement:
        target.append(f"#{issue}: /implement not started; the scheduler may choose the story again on a later poll")
    comment = ""
    if post:
        newest = _newest_own_body(gateway, issue, env)
        if newest.startswith(USAGE_LIMIT_HEADING) and f"/{step} was not started for #{issue}:" in newest:
            stdout.append(f"#{issue}: the usage limit comment for /{step} is already the newest comment; not posting it again")
            post = False
        else:
            comment = usage_limit_comment(step, issue, count, limit)
    answer = _stop(0 if refuse else 1, stdout, stderr, comment, post)
    answer["notify"] = refuse
    return answer


def read_usage_limit(gateway: Gateway, facts: Mapping[str, Any], *, env: Mapping[str, str] | None = None) -> Result:
    return Result("usage-limit", "read", fields=decide_usage_limit(facts, gateway, env=env), block=BLOCK)


# ── the pause at a provider usage limit ───────────────────────────────────────


def _reset_text(reset_ts: Any) -> str:
    try:
        moment = datetime.fromtimestamp(int(str(reset_ts)), tz=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return _PAUSE_UNKNOWN_RESET
    return moment.strftime("%Y-%m-%dT%H:%MZ")


def paused_comment(facts: Mapping[str, Any], next_text: str, round_text: str) -> str:
    step, target, issue = facts.get("step", ""), facts.get("target", ""), facts.get("issue", "")
    pr_number, pr_head = str(facts.get("pr_number") or ""), str(facts.get("pr_head") or "")
    pr_text = f"#{pr_number}, head `{pr_head}`" if pr_number else "no PR yet"
    dirty_text = "uncommitted changes" if facts.get("dirty") is True else "no uncommitted changes"
    reset_ts = facts.get("reset_ts")
    reset = _reset_text(reset_ts) if reset_ts not in (None, "") else _PAUSE_UNKNOWN_RESET
    lines = [PAUSE_HEADING, "",
             f"- Step: `/{step} {target}` for #{issue}{f' ({round_text})' if round_text else ''}",
             f"- Branch: {facts.get('branch') or 'unknown'}",
             f"- PR: {pr_text}",
             f"- Resets: {reset}"]
    push_text = str(facts.get("push_text") or "")
    if push_text:
        lines.append(f"- Pushed when the session stopped: {push_text}, {dirty_text}")
        if (_int(facts.get("push_pushed")) or 0) > 0:
            lines.append(f"- {_PYTEST_NOT_RUN}")
        lines += ["", "Only pushed commits survive; uncommitted changes are never committed or pushed and are redone by the next start.", ""]
    else:
        lines += [f"- Not pushed when the session stopped: {facts.get('unpushed', 0)} commit(s), {dirty_text}", "",
                  "Only pushed commits survive; anything not pushed is redone by the next start.", ""]
    lines += [f"Next: {next_text}", "", "No PO action is needed."]
    return "\n".join(lines) + "\n"


def decide_pause(facts: Mapping[str, Any], gateway: Gateway | None = None, *,
                 env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """What a session stopped at a provider usage limit leaves behind; the run exits 0 and starts no other session.

    ``facts``: ``step``, ``target``, ``issue``, ``conflict_round``, ``fix_round``, ``fix_round_start_head``, ``pr_number``,
    ``pr_head``, ``pr_draft``, ``branch``, ``reset_ts``, ``unpushed``, ``dirty``, ``push_text`` and ``push_pushed`` (empty
    when no push ran), ``handed_off`` (true once the shim ran the hand-off ``handoff_due`` asked for) and
    ``continue_session`` (true when the stopped session continued a draft PR, issue #798).

    * a conflict round is never resumed: the record is for information only (#449);
    * a continued ``/implement`` whose PR is still a draft pauses as ``/implement`` (#798), so the in-flight plan
      continues it again after the reset; once its PR is Ready for review it is handed off as a fix round;
    * a fix round that pushed a new head before the stop (#446) owes the merge-owner record and the hand-off
      (``handoff_due``), unless its PR is still a draft: then the head is not ready for review and nothing is handed off;
    * no board status is named (#478); the comment is not posted again when it is already the story's newest for the
      step and PR (``post``).
    """

    step, issue = str(facts.get("step", "")), int(facts.get("issue") or 0)
    pr_head = str(facts.get("pr_head") or "")
    start_head = str(facts.get("fix_round_start_head") or "")
    round_text = ""
    handoff_due = False
    if step == "implement" and facts.get("conflict_round") is True:
        round_text = "conflict round"
        next_text = ("the story stays where it is. The next run decides from the PR as it is then: a fresh conflict round "
                     "while the PR still conflicts with main, or one blocker when the PR is clean but its head has no "
                     "merge-owner evidence.")
    elif (step == "implement" and facts.get("fix_round") is True
          and not (facts.get("continue_session") is True and facts.get("pr_draft") is True)):
        next_text = "the fix round is tried again on a later poll, once the usage limit and the allowance check allow it."
        if start_head and pr_head and pr_head.lower() != start_head.lower():
            if facts.get("pr_draft") is True:
                next_text = (f"the fix round pushed head `{pr_head}` but the PR is still a draft, so the head is not ready "
                             "for review: no merge owner is recorded and nothing is handed off. The unfinished handoff is "
                             "not continued by this run.")
            elif facts.get("handed_off") is True:
                next_text = (f"the fix round pushed head `{pr_head}` before the stop; it was recorded as the merge owner's "
                             "head and handed off to the Codex review loop in this run. Codex reviews it, and any findings "
                             "start a new fix round.")
            else:
                handoff_due = True
    elif step == "refine":
        next_text = (f"a later `--refine {issue}` starts a fresh session from the issue as it is on GitHub then, once the "
                     "usage limit and the allowance check allow it. Nothing is written to the board.")
    elif step == "catch-all-sort":
        next_text = (f"the scheduler chooses the sort step for #{issue} again on a later poll while the issue is unsorted, "
                     "once the usage limit and the allowance check allow it. Nothing is written to the board.")
    elif step == "implement":
        next_text = (f"/implement starts again for #{issue} on a later poll, once the usage limit and the allowance check "
                     "allow it, and continues on the existing branch and PR.")
    else:
        next_text = (f"the story stays in \"In review\" and /{step} is tried again on a later poll, once the usage limit "
                     "and the allowance check allow it.")
    comment = paused_comment(facts, next_text, round_text)
    pr_number = str(facts.get("pr_number") or "")
    pr_text = f"#{pr_number}, head `{pr_head}`" if pr_number else "no PR yet"
    stdout: list[str] = []
    post = True
    newest = _newest_own_body(gateway, issue, env) if not handoff_due else ""
    if (newest.startswith(PAUSE_HEADING) and f"- Step: `/{step} {facts.get('target', '')}` for #{issue}" in newest
            and f"- PR: {pr_text}" in newest):
        stdout.append(f"#{issue}: the pause record for /{step} is already the newest comment; not posting it again")
        post = False
    return {"action": "stop", "exit": 0, "handoff_due": handoff_due, "next": next_text, "stdout": stdout, "stderr": [],
            "post": post and not handoff_due, "comment": comment}


def read_pause(gateway: Gateway, facts: Mapping[str, Any], *, env: Mapping[str, str] | None = None) -> Result:
    return Result("pause", "read", fields=decide_pause(facts, gateway, env=env), block=BLOCK)


__all__ = [
    "BLOCK", "allowance_comment", "decide_allowance", "decide_pause", "decide_usage_limit", "paused_comment",
    "read_allowance", "read_pause", "read_usage_limit", "usage_limit_comment",
]


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def limit_stop(events_text: str) -> str | None:
    """Whether a finished session's stream-json was stopped by a provider usage limit (issue #316, moved by #713).

    Returns ``None`` for everything else, and the reset time in Unix seconds (``""`` when the stream has none) for a
    limit stop. A limit stop is a final ``result`` that is not a success and carries ``rate_limit`` or
    ``rate_limit_error`` in ``error``, ``subtype``, ``error_type`` or ``error_category`` (or ``api_error_status`` 429),
    or a ``rate_limit_event`` whose ``rate_limit_info.status`` is ``rejected`` when the stream has no successful
    result. The reset time is ``rate_limit_info.resetsAt`` of the last rejected event, else the latest
    ``unifiedWindows.*.resetsAt`` of a window at or above utilization 1. A line that is not JSON makes the stream
    unreadable, which is no limit stop.
    """

    events: list[Any] = []
    for line in events_text.splitlines():
        if not line.strip():
            continue
        try:
            events.append(json.loads(line))
        except ValueError:
            return None
    if any(event is not None and not isinstance(event, dict) for event in events):
        return None
    objects = [event for event in events if event is not None]
    results = [event for event in objects if event.get("type") == "result"]
    res = results[-1] if results else None
    rate_events = [event for event in objects if event.get("type") == "rate_limit_event"]

    def info(event: Mapping[str, Any]) -> Mapping[str, Any]:
        value = event.get("rate_limit_info")
        return value if isinstance(value, dict) else {}

    rejected = [event for event in rate_events if info(event).get("status") == "rejected"]
    rej = rejected[-1] if rejected else None
    failed = res is None or res.get("is_error") is True or res.get("subtype") != "success"
    by_result = (res is not None and failed
                 and (any(res.get(key) in ("rate_limit", "rate_limit_error")
                          for key in ("error", "subtype", "error_type", "error_category"))
                      or res.get("api_error_status") == 429))
    by_event = rej is not None and failed
    if not (by_result or by_event):
        return None

    reset: Any = None
    if rej is not None and _is_number(info(rej).get("resetsAt")):
        reset = info(rej)["resetsAt"]
    else:
        windows = info(rate_events[-1]).get("unifiedWindows") if rate_events else None
        values = list(windows.values()) if isinstance(windows, dict) else windows if isinstance(windows, list) else []
        resets = [w["resetsAt"] for w in values if isinstance(w, dict) and _is_number(w.get("utilization"))
                  and w["utilization"] >= 1 and _is_number(w.get("resetsAt"))]
        reset = max(resets) if resets else None
    return "" if reset is None else str(int(reset))
