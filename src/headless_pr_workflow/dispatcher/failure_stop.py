"""The failure stop (issue #503, Epic #160 spec → E8, Feature #560 → F1.4)."""

# After ``FAILED_SESSIONS_STOP_THRESHOLD`` failed model sessions within
# ``WINDOW_HOURS``, the dispatcher starts no new session until the PO posts a
# standalone ``/unblock`` line on the issue that carries the ``failure-stop``
# marker. Everything is read from GitHub comments of the dispatcher's own account
# (ADR-014 → Block 2), never from the runner cache, so a lost cache neither lifts
# the stop nor resets the count.
#
# - Each failed session leaves ``action=session-failed`` in the failure blocker
#   comment the dispatcher posts on the story.
# - The failure that brings the count to the threshold also leaves
#   ``action=failure-stop`` in that comment.
# - A stop holds while a ``failure-stop`` marker has no later standalone PO
#   ``/unblock`` line on the same issue (the ``marker holds`` rule), however long ago
#   that issue was closed (issues #1107, #1145).
# - The label ``STOP_LABEL`` on the issue finds a stop on an old closed issue. It is only
#   an index: the marker and the ``/unblock`` decide. ``record`` adds it, every ``check``
#   repairs it and removes it when it is no longer needed; a failed label write changes
#   no decision. Unlabelled closed issues are read for ``STOP_HOLD_DAYS`` only.
# - Failures recorded before the ``/unblock`` that lifted a stop do not count
#   toward the next stop.
#
# What the caller does with each result is decided here too (issue #770): ``check`` returns
# ``action`` (``continue``, ``stop`` with exit 0, or ``fail`` with exit 1) and the log ``message``;
# ``record`` returns the log ``message`` and, when this failure records the stop, the ``notice``
# and the Slack ``event`` context. The dispatcher script only prints and exits.
#
# Result words and exit codes: ``clear``, ``recorded``, ``dry-run`` (0), ``holds``
# (1), ``invalid`` (2), ``unreadable`` (3).

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping

from ..next_step import NextStepError, render
from .gateway import Gateway, GatewayError, mask_tokens
from .marker import Unreadable, dispatcher_marker, marker_text, resolve_logins
from .write import EXIT_INVALID, EXIT_NO, EXIT_OK, EXIT_UNREADABLE, Result, Settings, _by, po_unblocks, write_label

BLOCK = "failure-stop"
THRESHOLD_VARIABLE = "FAILED_SESSIONS_STOP_THRESHOLD"
WINDOW_HOURS = 24
STOP_HOLD_DAYS = 7  # how far back closed issues without ``STOP_LABEL`` are read; no limit on how long a stop holds
STOP_LABEL = "dispatcher:failure-stop"
FAILED_ACTION = "session-failed"
STOP_ACTION = "failure-stop"
STEPS = ("implement", "review", "refine", "catch-all-sort")

_THRESHOLD = re.compile(r"[0-9]+")
_MARKER = re.compile(r"<!-- hpw:dispatcher action=(session-failed|failure-stop)((?: [A-Za-z0-9_.-]+=[^\s]+)*) -->")
_RUN_URL = re.compile(r"https?://[^\s]+")

_EXIT = {"clear": EXIT_OK, "recorded": EXIT_OK, "dry-run": EXIT_OK, "holds": EXIT_NO,
         "invalid": EXIT_INVALID, "unreadable": EXIT_UNREADABLE}  # fmt: skip


@dataclass
class StopResult(Result):
    block: str = BLOCK
    fields: dict[str, Any] = field(default_factory=dict)

    @property
    def exit_code(self) -> int:
        return _EXIT.get(self.result, EXIT_NO)


def _summary(fields: Mapping[str, Any]) -> str:
    return f"{fields.get('count')} of {fields.get('threshold')} failed sessions in the last {fields.get('window_hours')} hours"


def _decide_check(result: StopResult) -> StopResult:
    """The dispatcher's reaction to a check: keep going, stop with exit 0, or fail the job."""

    f = result.fields
    if result.result in ("clear", "dry-run"):
        f.update(action="continue", message=f"[FAILURE STOP] clear: {_summary(f)}")
    elif result.result == "holds":
        where = f.get("stop_url") or "the failure-stop comment"
        f.update(action="stop", message=(
            f"[FAILURE STOP] holds: {f['count']} failed sessions reached the threshold {f['threshold']} within "
            f"{f['window_hours']} hours; no session starts. The PO restarts the dispatcher with a standalone "
            f"/unblock line on #{f['stop_issue']} ({where})"))  # fmt: skip
    else:
        text = result.error or "FAILED_SESSIONS_STOP_THRESHOLD is not a whole number of one or more"
        if result.result == "invalid":
            f.update(action="fail", message=f"[FAILURE STOP ERROR] {text} — starting nothing")
        else:
            f.update(action="fail", message=f"[FAILURE STOP ERROR] the failure markers could not be read ({text}) — starting nothing")
    return result


class InvalidThreshold(ValueError):
    pass


def parse_threshold(env: Mapping[str, str] | None = None) -> int:
    """A whole number of one or more in decimal digits; no default (like the WIP and usage limits)."""

    env = os.environ if env is None else env
    raw = env.get(THRESHOLD_VARIABLE)
    if raw is None or raw == "":
        raise InvalidThreshold(f"{THRESHOLD_VARIABLE} is not set")
    if not _THRESHOLD.fullmatch(raw) or int(raw) < 1:
        raise InvalidThreshold(f"{THRESHOLD_VARIABLE}={raw!r} is not a whole number of one or more")
    return int(raw)


def _time(text: str) -> datetime | None:
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fields_of(text: str) -> dict[str, str]:
    return dict(part.split("=", 1) for part in text.split())


def _first_unblock(comments: list[dict[str, Any]], po_login: str, since: str) -> datetime | None:
    """The time of the PO's first ``/unblock`` after the marker time ``since`` (``write.po_unblocks``), or ``None``."""

    times = [at for c in po_unblocks(comments, po_login, since) if (at := _time(c.get("created_at") or "")) is not None]
    return min(times) if times else None


@dataclass
class _State:
    threshold: int
    failures: list[dict[str, Any]]
    holding: list[dict[str, Any]]
    lifted: dict[int, datetime]  # issue -> its newest lifting ``/unblock``
    titles: dict[int, str]
    labelled: set[int]  # the issues that carry ``STOP_LABEL``

    @property
    def reset(self) -> datetime | None:
        return max(self.lifted.values(), default=None)


def _read(gateway: Gateway, threshold: int, settings: Settings, env: Mapping[str, str] | None,
          moment: datetime) -> _State:
    """Every marker of the dispatcher's own account that can count; raises ``Unreadable``.

    Read are the open issues, the issues with ``STOP_LABEL`` whatever their age (issue #1145), and, for a
    stop whose label is not written yet, the issues closed within ``STOP_HOLD_DAYS``. A closed issue adds its
    ``failure-stop`` markers only: a marker with no later PO ``/unblock`` holds the stop as on an open issue, and
    the PO's ``/unblock`` after one still moves the cutoff of the count. Its failures do not count."""

    login = resolve_logins(gateway, "dispatcher", env)
    lookback = moment - timedelta(days=STOP_HOLD_DAYS)
    try:
        open_issues = gateway.list_open_issues()
        with_label = gateway.issues_with_label(STOP_LABEL)
        recently_closed = gateway.list_issues_closed_since(_iso(lookback))
    except GatewayError as exc:
        raise Unreadable(str(exc)) from None
    labelled = {issue["number"] for issue in with_label if isinstance(issue.get("number"), int)}
    state = _State(threshold, [], [], {}, {}, labelled)
    seen: set[int] = set()
    for issue, is_open in [(i, True) for i in open_issues] + [(i, False) for i in [*with_label, *recently_closed]]:
        number = issue.get("number")
        if not isinstance(number, int) or number in seen:
            continue
        closed_at = _time(issue.get("closed_at") or "")
        if not is_open and number not in labelled and closed_at is not None and closed_at < lookback:
            continue  # updated recently but closed before the lookback, and no label names a stop on it
        seen.add(number)
        if is_open:
            state.titles[number] = str(issue.get("title") or "")
        if issue.get("comments") == 0:
            continue  # the list says the issue has no comment: nothing to read
        try:
            comments = gateway.list_comments(number)
        except GatewayError as exc:
            raise Unreadable(str(exc)) from None
        _add_markers(state, number, comments, login, settings.po_login, count_failures=is_open)
    return state


def _add_markers(state: _State, number: int, comments: list[dict[str, Any]], login: str, po_login: str, *,
                 count_failures: bool) -> None:
    for c in comments:
        at = _time(c.get("created_at") or "")
        if not _by(c, login) or at is None:
            continue  # a marker counts only from the dispatcher's own account
        for action, rest in _MARKER.findall(str(c.get("body") or "")):
            if action == FAILED_ACTION:
                if count_failures:
                    values = _fields_of(rest)
                    state.failures.append({"issue": number, "step": values.get("step", ""),
                                           "run_url": values.get("run_url", ""), "at": at})  # fmt: skip
                continue
            lifted = _first_unblock(comments, po_login, str(c.get("created_at") or ""))
            if lifted is None:
                state.holding.append({"issue": number, "at": at, "url": c.get("html_url") or c.get("url")})
            else:
                state.lifted[number] = max(lifted, state.lifted.get(number, lifted))


def _write_stop_label(gateway: Gateway, number: int, settings: Settings, *, add: bool) -> str:
    """Add or remove ``STOP_LABEL``; the text for the ``message`` when the write failed, else empty."""

    result = write_label(gateway, number, STOP_LABEL, add=add, settings=settings)
    if result.exit_code == EXIT_OK:
        return ""
    cause = " ".join(mask_tokens(result.error or "unknown cause").split())
    change = "added to" if add else "removed from"
    return f"; the label {STOP_LABEL} could not be {change} #{number} ({cause}); the next check tries again"


def _sync_labels(gateway: Gateway, state: _State, settings: Settings, moment: datetime) -> str:
    """Label every issue whose stop holds, and clean up where no stop needs the label any more.

    After the ``/unblock`` the label stays for ``WINDOW_HOURS``: until then that ``/unblock`` still sets the
    cutoff of the failure count, so an old closed issue must still be found."""

    holding = {stop["issue"] for stop in state.holding}
    unneeded = {n for n in state.labelled - holding
                if n not in state.lifted or state.lifted[n] < moment - timedelta(hours=WINDOW_HOURS)}
    failed = [_write_stop_label(gateway, n, settings, add=True) for n in sorted(holding - state.labelled)]
    failed += [_write_stop_label(gateway, n, settings, add=False) for n in sorted(unneeded)]
    return "".join(failed)


def _counted(state: _State, now: datetime) -> list[dict[str, Any]]:
    start = now - timedelta(hours=WINDOW_HOURS)
    rows = [f for f in state.failures if f["at"] > start and (state.reset is None or f["at"] > state.reset)]
    return sorted(rows, key=lambda f: f["at"])


def _sessions(rows: list[dict[str, Any]], titles: Mapping[int, str]) -> list[dict[str, Any]]:
    return [{"issue": r["issue"], "title": titles.get(r["issue"], ""), "step": r["step"], "run_url": r["run_url"],
             "at": _iso(r["at"])} for r in rows]  # fmt: skip


def _base(threshold: int | None, rows: list[dict[str, Any]], titles: Mapping[int, str]) -> dict[str, Any]:
    return {"threshold": threshold, "count": len(rows), "window_hours": WINDOW_HOURS, "sessions": _sessions(rows, titles)}


NOW_VARIABLE = "FAILURE_STOP_NOW"


def _now(now: datetime | None, env: Mapping[str, str] | None = None) -> datetime:
    """The clock of the window. ``FAILURE_STOP_NOW`` (an ISO time) fixes it for tests that
    run the invoke script against a fake GitHub with a fixed clock, like ``USAGE_LIMIT_TODAY``."""

    if now is None:
        fixed = _time((os.environ if env is None else env).get(NOW_VARIABLE, ""))
        now = fixed or datetime.now(timezone.utc)
    return now.astimezone(timezone.utc)


def check(
    gateway: Gateway, *, dry_run: bool = False, settings: Settings | None = None,
    env: Mapping[str, str] | None = None, now: datetime | None = None,
) -> StopResult:
    """``holds`` while a stop is recorded and not lifted; ``clear`` otherwise. Keeps ``STOP_LABEL`` up to date."""

    try:
        threshold = parse_threshold(env)
    except InvalidThreshold as exc:
        return _decide_check(StopResult("check", "invalid", error=str(exc), fields=_base(None, [], {})))
    if dry_run:
        return _decide_check(StopResult("check", "dry-run", fields=_base(threshold, [], {})))
    settings = settings or Settings.from_env(env)
    moment = _now(now, env)
    try:
        state = _read(gateway, threshold, settings, env, moment)
    except Unreadable as exc:
        return _decide_check(StopResult("check", "unreadable", error=f"read failure markers: {exc}",
                                        fields=_base(threshold, [], {})))  # fmt: skip
    result = _decide_check(_check_result(state, moment))
    result.fields["message"] += _sync_labels(gateway, state, settings, moment)
    return result


def _check_result(state: _State, moment: datetime) -> StopResult:
    if state.holding:
        stop = max(state.holding, key=lambda s: s["at"])
        rows = [f for f in state.failures
                if stop["at"] - timedelta(hours=WINDOW_HOURS) < f["at"] <= stop["at"]
                and (state.reset is None or f["at"] > state.reset)]  # fmt: skip
        rows.sort(key=lambda f: f["at"])
        return StopResult("check", "holds", fields={
            **_base(state.threshold, rows, state.titles), "stop_issue": stop["issue"], "stop_url": stop["url"],
            "stop_at": _iso(stop["at"])})  # fmt: skip
    return StopResult("check", "clear", fields=_base(state.threshold, _counted(state, moment), state.titles))


class InvalidRecord(ValueError):
    pass


def validate_record(issue: int, step: str, run_url: str) -> None:
    if issue < 1:
        raise InvalidRecord("--issue must be a positive integer")
    if step not in STEPS:
        raise InvalidRecord(f"--step must be one of {', '.join(STEPS)}")
    if not _RUN_URL.fullmatch(run_url or "") or "-->" in run_url:
        raise InvalidRecord("--run-url must be one http(s) URL without whitespace")


def failed_marker(issue: int, step: str, run_url: str) -> str:
    return dispatcher_marker(marker_text(FAILED_ACTION, [("issue", str(issue)), ("step", step), ("run_url", run_url)]))


def stop_marker(issue: int, threshold: int) -> str:
    return dispatcher_marker(marker_text(STOP_ACTION, [("issue", str(issue)), ("threshold", str(threshold)),
                                                       ("window_hours", str(WINDOW_HOURS))]))  # fmt: skip


def _restart_text(issue: int, url: str) -> str:
    """The PO's next step comes from the one shared source (issue #606); with no rendered line
    the message keeps a plain restart sentence."""

    try:
        line = render("/unblock", issue, "a reply on GitHub", "the dispatcher starts sessions again on its next run")
    except NextStepError:
        line = ""
    return f"Fix the cause first. {line or f'Post a standalone /unblock line on #{issue}.'} {url}"


def _decide_record(issue: int, step: str, repo: str, result: StopResult) -> StopResult:
    """The log line after a failed session, and the notice and Slack context when the stop is reached."""

    f = result.fields
    if result.result == "dry-run":
        return result
    if result.result != "recorded":
        text = result.error or f"exit {result.exit_code}"
        f["message"] = f"[FAILURE STOP ERROR] could not count the failed /{step} for #{issue} ({text}); the next failure counts it"
        return result
    f["message"] = f"[FAILURE STOP] recorded the failed /{step} for #{issue}: {f['count']} of {f['threshold']} in the last {f['window_hours']} hours"
    if f["reached"]:
        issue_url = f"https://github.com/{repo}/issues/{issue}"
        f["notice"] = (f"[FAILURE STOP] stop recorded on #{issue}: no new session starts until the PO posts a "
                       "standalone /unblock line there")  # fmt: skip
        f["event"] = {"threshold": f["threshold"], "window_hours": f["window_hours"],
                      "settings_url": f"https://github.com/{repo}/settings/variables/actions",
                      "issue_url": issue_url,
                      "sessions": [{**x, "issue_url": f"https://github.com/{repo}/issues/{x['issue']}"}
                                   for x in f["sessions"]],
                      "restart": _restart_text(issue, issue_url)}  # fmt: skip
    return result


def record(
    gateway: Gateway, issue: int, step: str, run_url: str, *, dry_run: bool = False,
    settings: Settings | None = None, env: Mapping[str, str] | None = None, now: datetime | None = None,
    repo: str = "",
) -> StopResult:
    """The marker text for the failure comment, and whether this failure reaches the threshold.

    The command writes no comment: the caller adds ``marker`` to the failure blocker
    comment it posts. When the stop is reached it adds ``STOP_LABEL`` to the issue; a
    failed label write is only named in ``message``. ``reached`` is true when the count, this failure included,
    is at or above the threshold and no stop holds yet, so a failure recorded
    while the comments could not be read is caught by the next one.
    """

    validate_record(issue, step, run_url)
    moment = _now(now, env)
    failed = failed_marker(issue, step, run_url)
    try:
        threshold = parse_threshold(env)
    except InvalidThreshold as exc:
        return _decide_record(issue, step, repo, StopResult("record", "invalid", error=str(exc),
                          fields={**_base(None, [], {}), "marker": failed, "reached": False}))  # fmt: skip
    if dry_run:
        return _decide_record(issue, step, repo, StopResult(
            "record", "dry-run", fields={**_base(threshold, [], {}), "marker": "", "reached": False}))
    settings = settings or Settings.from_env(env)
    try:
        state = _read(gateway, threshold, settings, env, moment)
    except Unreadable as exc:
        return _decide_record(issue, step, repo, StopResult("record", "unreadable", error=f"read failure markers: {exc}",
                          fields={**_base(threshold, [], {}), "marker": failed, "reached": False}))  # fmt: skip
    rows = _counted(state, moment) + [{"issue": issue, "step": step, "run_url": run_url, "at": moment}]
    reached = not state.holding and len(rows) >= threshold
    marker = f"{failed}\n{stop_marker(issue, threshold)}" if reached else failed
    label_error = _write_stop_label(gateway, issue, settings, add=True) if reached else ""
    result = _decide_record(issue, step, repo, StopResult("record", "recorded", fields={
        **_base(threshold, rows, state.titles), "marker": marker, "reached": reached,
        "holds": bool(state.holding)}))  # fmt: skip
    result.fields["message"] += label_error
    return result
