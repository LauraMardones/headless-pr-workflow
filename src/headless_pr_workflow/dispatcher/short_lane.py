"""The short lane (issue #1221, Feature #1201 → F2.2-F2.5): merge and cleanup beside a running ``/implement`` session."""

# ``scripts/dispatcher-invoke.sh`` starts ``scripts/dispatcher-short-lane.sh`` of the run's start copy just before an
# ``/implement`` session (a first run, a fix round or a conflict round) and stops it after the session returns. The
# script runs ``run_lane`` (``hpw dispatcher short-lane run``): every ``SHORT_LANE_INTERVAL_SECONDS`` (default 180)
# it reads the lane's rule and runs one pass, ``dispatcher-invoke.sh --short-lane-pass`` of the same start copy. The
# pass is the resume pass with only the plan's merge and finish rows (``select_rows``), each behind a live read of
# ``read_enabled``; it starts no model session. This file holds the rule; the shell only calls it (ADR-014).
#
# ``read_enabled`` answers from live reads, never from a file of the workspace (lesson
# ``guard-settings-need-a-trusted-base.md``), in this order:
#
# * ``variable-false``: the repository variable ``DISPATCHER_SHORT_LANE`` is ``false``; the lane ends;
# * ``variable-unreadable``: ``DISPATCHER_SHORT_LANE`` or ``DISPATCHER_ENABLED`` cannot be read (fail closed);
#   a missing ``DISPATCHER_SHORT_LANE`` means on;
# * ``paused``: ``DISPATCHER_ENABLED`` is not ``true`` (the pause switch; a missing variable pauses);
# * ``failure-stop``: the failure stop holds or its markers cannot be read (``failure_stop.check``);
# * ``on``: the lane may merge and clean up now.
#
# Every line the lane adds to the run log starts with ``[SHORT LANE]`` and names the PR as ``PR #<n>`` where it
# concerns one (``line``); the lane also writes the lines to its own log, ``$RUNNER_TEMP/short-lane/<run id>.log``.

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable, Mapping, TextIO

from . import failure_stop
from .gateway import Gateway, GatewayError
from .write import Result, Settings

BLOCK = "short-lane"
LANE_COMMANDS = ("resume_in_merge_story", "resume_finish_story")  # merge first, then finish
LANE_VARIABLE = "DISPATCHER_SHORT_LANE"
PAUSE_VARIABLE = "DISPATCHER_ENABLED"
REASONS = ("on", "variable-false", "variable-unreadable", "paused", "failure-stop")
PREFIX = "[SHORT LANE]"
DEFAULT_INTERVAL_SECONDS = 180
DEFAULT_STOP_SECONDS = 900
STOP_POLL_SECONDS = 0.2
# Taken out of the pass's environment: they belong to the run's own process, whose exit removes them.
RUN_OWNED_ENV = ("DISPATCH_HPW_PIN_DIR", "DISPATCH_REGISTER_FAILURES_FILE")
_PR_LINE = re.compile(r"^\[SHORT LANE\] PR #([0-9]+):")


def line(text: str, pr: int | None = None) -> str:
    """One ``[SHORT LANE]`` line: ``[SHORT LANE] PR #<n>: <text>``, or ``[SHORT LANE] <text>`` with no PR."""

    text = " ".join(str(text).split())
    return f"{PREFIX} PR #{pr}: {text}" if pr else f"{PREFIX} {text}"


def _row_pr(row: Mapping[str, Any]) -> int | None:
    args = row.get("args") or []
    first = str(args[0]) if args else ""
    return int(first) if first.isdigit() and int(first) > 0 else None


def select_rows(plan: Any) -> list[dict[str, Any]]:
    """The plan's merge rows, then its finish rows, each in the plan's order; raises ``ValueError`` on a bad plan."""

    rows = plan.get("resume") if isinstance(plan, Mapping) else None
    if not isinstance(rows, list):
        raise ValueError("the in-flight plan has no resume rows")
    picked = [row for row in rows if isinstance(row, Mapping) and row.get("command") in LANE_COMMANDS]
    picked.sort(key=lambda row: LANE_COMMANDS.index(row["command"]))  # stable: the plan's order in each step
    return [{"command": row["command"], "number": int(row["number"]), "args": [str(a) for a in row.get("args") or []],
             "pr": _row_pr(row)} for row in picked]  # fmt: skip


def decide_enabled(lane: Any, pause: Any, stop_action: str | None, cause: str = "") -> dict[str, Any]:
    """The lane's answer from the read values.

    ``lane`` and ``pause`` are the variables' values, ``None`` for a missing variable, or an ``Exception`` for a
    read that failed. ``stop_action`` is the failure stop's action (``continue``, ``stop``, ``fail``), ``None``
    when it was not read. ``cause`` names the failed read or the stop's message.
    """

    if isinstance(lane, Exception):
        return _answer("variable-unreadable", f"{LANE_VARIABLE} could not be read ({lane})")
    if isinstance(lane, str) and lane.strip().lower() == "false":
        return _answer("variable-false", f"{LANE_VARIABLE} is false")
    if isinstance(pause, Exception):
        return _answer("variable-unreadable", f"{PAUSE_VARIABLE} could not be read ({pause})")
    if not isinstance(pause, str) or pause.strip() != "true":
        shown = "missing" if pause is None else repr(pause.strip())[:40]
        return _answer("paused", f"the pause switch is on ({PAUSE_VARIABLE} is {shown}, not true)")
    if stop_action != "continue":
        return _answer("failure-stop", cause or "the failure stop could not be read")
    return _answer("on", "")


def _answer(reason: str, cause: str) -> dict[str, Any]:
    return {"enabled": reason == "on", "reason": reason, "cause": cause}


def _read_variable(gateway: Gateway, name: str) -> Any:
    try:
        return gateway.repo_variable(name)
    except GatewayError as exc:
        return exc


def read_enabled(gateway: Gateway, *, settings: Settings | None = None, row: Mapping[str, Any] | None = None,
                 env: Mapping[str, str] | None = None) -> Result:
    """``short-lane enabled``: ``decide_enabled`` over live reads; ``line`` is the ``[SHORT LANE]`` line for ``row``.

    The failure stop is read only when both variables allow the lane. Exit 0 only when the lane is on.
    """

    lane = _read_variable(gateway, LANE_VARIABLE)
    pause = _read_variable(gateway, PAUSE_VARIABLE) if not isinstance(lane, Exception) else None
    action, cause = None, ""
    if not isinstance(lane, Exception) and not (isinstance(lane, str) and lane.strip().lower() == "false") \
            and isinstance(pause, str) and pause.strip() == "true":
        stop = failure_stop.check(gateway, settings=settings, env=env)
        action, cause = str(stop.fields.get("action") or "fail"), str(stop.fields.get("message") or stop.error or "")
    answer = decide_enabled(lane, pause, action, cause)
    pr = _row_pr(row) if row else None
    if answer["enabled"]:
        what = f"{row['command']} for #{row['number']}" if row else "a pass"
        answer["line"] = line(f"on; running {what}", pr)
    else:
        answer["line"] = line(f"merging nothing: {answer['reason']}: {answer['cause']}", pr)
    return Result("enabled", "read" if answer["enabled"] else "off", fields=answer, block=BLOCK)


def read_rows(text: str) -> Result:
    """``short-lane rows``: ``select_rows`` over the in-flight plan on stdin."""

    import json

    try:
        rows = select_rows(json.loads(text))
    except (ValueError, TypeError, KeyError) as exc:
        return Result("rows", "unreadable", error=f"in-flight plan: {exc}", fields={"rows": []}, block=BLOCK)
    return Result("rows", "read", fields={"rows": rows}, block=BLOCK)


def interval_seconds(env: Mapping[str, str]) -> tuple[int, str]:
    """``SHORT_LANE_INTERVAL_SECONDS`` (whole seconds, one or more), else the default and a line naming why."""

    text = (env.get("SHORT_LANE_INTERVAL_SECONDS") or "").strip()
    if not text:
        return DEFAULT_INTERVAL_SECONDS, ""
    if re.fullmatch(r"[1-9][0-9]*", text):
        return int(text), ""
    return DEFAULT_INTERVAL_SECONDS, line(f"SHORT_LANE_INTERVAL_SECONDS {text[:40]!r} is not a whole number of one "
                                          f"or more; using {DEFAULT_INTERVAL_SECONDS}")  # fmt: skip


def log_path(env: Mapping[str, str]) -> Path | None:
    """``$RUNNER_TEMP/short-lane/<run id>.log`` (``local`` without a run id); ``None`` outside Actions (no ``RUNNER_TEMP``)."""

    base = env.get("RUNNER_TEMP")
    if not base:
        return None
    run_id = re.sub(r"[^A-Za-z0-9_.-]", "_", env.get("GITHUB_RUN_ID") or "local")
    return Path(base) / "short-lane" / f"{run_id}.log"


class _Log:
    """Writes each lane line to the run log (``out``) and to the lane's own log file."""

    def __init__(self, path: Path | None, out: TextIO) -> None:
        self.out = out
        self.file: TextIO | None = None
        if path is None:
            return  # outside Actions the run log keeps the lines
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            self.file = path.open("a", encoding="utf-8")
        except OSError as exc:
            self.file = None
            self.emit(line(f"the lane's log file {path} could not be opened ({exc}); the run log keeps the lines"))

    def emit(self, text: str) -> None:
        print(text, file=self.out, flush=True)
        if self.file is not None:
            self.file.write(text + "\n")
            self.file.flush()

    def close(self) -> None:
        if self.file is not None:
            self.file.close()


def format_pass_output(lines: Any, emit: Callable[[str], None]) -> None:
    """Each line of a pass as a ``[SHORT LANE]`` line; a line after ``[SHORT LANE] PR #<n>:`` names that PR."""

    pr: int | None = None
    for raw in lines:
        text = raw.rstrip("\r\n")
        if not text.strip():
            continue
        match = _PR_LINE.match(text)
        if match:
            pr = int(match.group(1))
        emit(text if text.startswith(PREFIX) else line(text, pr))


def run_pass(bash: str, invoke: str, repo: str, env: Mapping[str, str], emit: Callable[[str], None]) -> int:
    """One pass: the start copy's ``dispatcher-invoke.sh --short-lane-pass``, its output as lane lines."""

    pass_env = {k: v for k, v in env.items() if k not in RUN_OWNED_ENV}
    proc = subprocess.Popen([bash, invoke, "--repo", repo, "--short-lane-pass"], env=pass_env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True, encoding="utf-8",
                            errors="replace")  # fmt: skip
    assert proc.stdout is not None
    format_pass_output(proc.stdout, emit)
    return proc.wait()


def _stopped(stop_file: Path, seconds: float, sleep: Callable[[float], None]) -> bool:
    """Wait up to ``seconds``; ``True`` as soon as the stop file exists."""

    deadline = time.monotonic() + seconds
    while not stop_file.exists():
        left = deadline - time.monotonic()
        if left <= 0:
            return False
        sleep(min(STOP_POLL_SECONDS, left))
    return True


def run_lane(gateway: Gateway, repo: str, stop_file: str, invoke: str, bash: str, *,
             env: Mapping[str, str] | None = None, settings: Settings | None = None, out: TextIO | None = None,
             sleep: Callable[[float], None] = time.sleep,
             pass_runner: Callable[..., int] = run_pass) -> int:
    """``short-lane run``: a pass every interval until the stop file exists or ``DISPATCHER_SHORT_LANE`` is false.

    A pass already running when the stop file appears finishes; no new pass starts. The lane reads its rule
    before every pass; an answer other than ``on`` runs no pass. Exit 1 when a pass failed, else 0.
    """

    env = dict(os.environ if env is None else env)
    log = _Log(log_path(env), out or sys.stdout)
    interval, warning = interval_seconds(env)
    if warning:
        log.emit(warning)
    stop, failed = Path(stop_file), False
    try:
        while not _stopped(stop, interval, sleep):
            answer = read_enabled(gateway, settings=settings, env=env).fields
            if not answer["enabled"]:
                log.emit(answer["line"].replace("merging nothing", "no pass", 1))
                if answer["reason"] == "variable-false":
                    log.emit(line("the lane ends: DISPATCHER_SHORT_LANE is false"))
                    break
                continue
            rc = pass_runner(bash, invoke, repo, env, log.emit)
            if rc != 0:
                failed = True
                log.emit(line(f"the pass exited {rc}; the next pass or the next run decides again"))
    finally:
        log.emit(line("the lane has ended"))
        log.close()
        try:
            Path(stop_file + DONE_SUFFIX).write_text("done\n", encoding="utf-8")
        except OSError:
            pass  # the stop waits for the process instead
    return 1 if failed else 0


DONE_SUFFIX = ".done"


def _alive(pid: int | None) -> bool:
    """Whether the lane process still runs; ``False`` where its pid cannot be checked (Windows: the done file)."""

    if not pid or os.name == "nt":
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True  # it exists under another account
    return True


def stop_seconds(env: Mapping[str, str]) -> int:
    """``SHORT_LANE_STOP_SECONDS`` (whole seconds), else the default."""

    text = (env.get("SHORT_LANE_STOP_SECONDS") or "").strip()
    return int(text) if re.fullmatch(r"[0-9]+", text) else DEFAULT_STOP_SECONDS


def stop_lane(stop_file: str, pid: int | None, *, env: Mapping[str, str] | None = None, out: TextIO | None = None,
              sleep: Callable[[float], None] = time.sleep) -> int:
    """``short-lane stop``: write the stop file and wait, at most ``SHORT_LANE_STOP_SECONDS``, for the lane to end.

    The lane has ended when its done file exists or its process is gone. Exit 0 when it ended; after the bound a
    ``[SHORT LANE]`` line says it is still running and the exit is 1 (the run goes on; the next run's resume pass
    finds what is left).
    """

    env = os.environ if env is None else env
    bound, stop, done = stop_seconds(env), Path(stop_file), Path(stop_file + DONE_SUFFIX)
    stop.write_text("stop\n", encoding="utf-8")
    deadline = time.monotonic() + bound
    while not done.exists() and (_alive(pid) or (os.name == "nt" and pid)) and time.monotonic() < deadline:
        sleep(STOP_POLL_SECONDS)
    if not done.exists() and _alive(pid):
        print(line(f"the lane is still running after {bound}s; the run goes on and the next run's resume pass "
                   "finds what is left"), file=out or sys.stdout, flush=True)  # fmt: skip
        return 1
    for path in (stop, done):
        path.unlink(missing_ok=True)
    return 0


__all__ = ["BLOCK", "DEFAULT_INTERVAL_SECONDS", "LANE_COMMANDS", "LANE_VARIABLE", "PAUSE_VARIABLE", "PREFIX",
           "REASONS", "decide_enabled", "format_pass_output", "interval_seconds", "line", "log_path",
           "read_enabled", "read_rows", "run_lane", "run_pass", "select_rows", "stop_lane", "stop_seconds"]
