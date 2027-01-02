"""The lane slots of model sessions (issue #1230, Feature #1203 → F4.2): ``hpw dispatcher session-slot take|release|status``."""

# Every model session the dispatcher starts first takes the slot of its lane: ``invoke_executor_command()`` in
# ``scripts/dispatcher-invoke.sh``, the one place a session starts, takes it before the failure stop, the usage limit
# and the allowance, and releases it when the session ends (success, failure, timeout or usage-limit pause). Lane
# ``long`` and lane ``short`` run one session each, and the dispatcher runs two at most (ADR-012 amendment, #1229).
# The limits are constants, not settings, so neither a pull request's files nor a session's workspace can raise them
# (lesson ``guard-settings-need-a-trusted-base.md``).
#
# * ``take``: ``taken`` when the lane is free and fewer than two sessions run; else ``refused`` (exit 1) with reason
#   ``two-sessions-running`` or ``lane-busy`` and the ``[SESSION SLOT]`` line on stderr. A kind the table does not
#   name is ``unknown-kind`` (exit 2): it starts nothing until the table names it (fail closed).
# * ``release``: frees the lane's slot held by ``--pid``; a free slot stays free (exit 0), and a slot another live
#   process holds is kept (exit 1, ``held-by-other``).
# * ``status``: the held slots.
#
# The slots are files in a directory of the job (``$RUNNER_TEMP/hpw-session-slots``), never in the ``actions/cache``
# state, so a restored snapshot never carries a slot into another run. Outside GitHub Actions (a local run, the test
# fakes) with no ``RUNNER_TEMP`` the directory is ``$HOME/.hpw-session-slots``; in Actions with no ``RUNNER_TEMP``
# every take is refused (exit 2). A slot names its holder, the dispatcher's shell process (``--pid``); a slot whose
# holder has ended (also a reused process number with a different start time) is free. Take and release run under
# the one-writer lock of #1220 (``state.file_lock``), so two takes at once give a slot to exactly one.

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping

from .state import file_lock, lock_wait_seconds

BLOCK = "session-slot"
LANES = ("long", "short")
SESSIONS_PER_LANE = 1  # one model session in each lane
MAX_SESSIONS = 2  # two model sessions in the dispatcher at once, also under pacing
# The lane of each session kind (the slash command's name). A kind this table does not name gets ``long`` when it
# writes code and ``short`` otherwise (spec #726 → Delegated to the Tech Lead), once it is added here.
KIND_LANES = {
    "implement": "long",  # also a fix round and a conflict round
    "refine": "short",
    "review": "short",
    "catch-all-sort": "short",
}
EXIT_REFUSED = 1
EXIT_ERROR = 2


@dataclass
class SlotResult:
    operation: str
    result: str  # taken | refused | released | kept | read | invalid | unreadable
    kind: str = ""
    number: int = 0
    lane: str = ""
    reason: str = ""  # lane-busy | two-sessions-running | unknown-kind | held-by-other | ""
    held: list[dict[str, Any]] = field(default_factory=list)
    error: str = ""

    @property
    def exit_code(self) -> int:
        if self.result in ("taken", "released", "read"):
            return 0
        return EXIT_REFUSED if self.result in ("refused", "kept") else EXIT_ERROR

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.exit_code == 0, "block": BLOCK, "operation": self.operation, "result": self.result,
                "taken": self.result == "taken", "lane": self.lane, "kind": self.kind, "number": self.number,
                "reason": self.reason, "held": self.held, "error": self.error or None}

    def line(self) -> str:
        """The human line on stderr: the refusal, or the error; empty when the operation succeeded."""

        who = f"{self.kind} #{self.number}" if self.number else self.kind or self.lane or self.operation
        if self.reason == "lane-busy":
            return f"[SESSION SLOT] {who}: not started; {self.lane} lane busy"
        if self.reason == "two-sessions-running":
            return f"[SESSION SLOT] {who}: not started; two model sessions running"
        if self.reason == "held-by-other":
            return f"[SESSION SLOT] {self.lane} lane: not released; another process holds it"
        if self.exit_code == EXIT_ERROR:
            return f"[SESSION SLOT ERROR] {who}: {self.error}" + ("; starting nothing" if self.operation == "take" else "")
        return ""


def lane_of(kind: str) -> str:
    """The lane of a session kind, or ``""`` for a kind the table does not name."""

    return KIND_LANES.get(kind, "")


def slot_dir(env: Mapping[str, str]) -> Path | None:
    """The job's slot directory, or ``None`` when the job has none (fail closed)."""

    temp = (env.get("RUNNER_TEMP") or "").strip()
    if temp:
        return Path(temp) / "hpw-session-slots"
    home = (env.get("HOME") or "").strip()
    if env.get("GITHUB_ACTIONS") == "true" or not home:
        return None
    return Path(home) / ".hpw-session-slots"


def _proc_stat(pid: int) -> tuple[str, str]:
    """The state letter and start time of a process from ``/proc``, or empty strings where ``/proc`` has none."""

    try:
        fields = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()
    except (OSError, IndexError):
        return "", ""
    return fields[0], fields[19] if len(fields) > 19 else ""


def _alive_windows(pid: int) -> bool:
    import ctypes

    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    try:
        code = ctypes.c_ulong()
        return bool(kernel32.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def holder_alive(pid: int, start: str) -> bool:
    """Whether the process that took a slot still runs: the same number and, where ``/proc`` tells, the same start."""

    if pid <= 0:
        return False
    if os.name == "nt":
        return _alive_windows(pid)
    try:
        os.kill(pid, 0)
    except PermissionError:
        pass
    except OSError:
        return False
    state, now = _proc_stat(pid)
    return state != "Z" and not (start and now and now != start)


def process_start(pid: int) -> str:
    return _proc_stat(pid)[1]


def _held(directory: Path) -> list[dict[str, Any]]:
    """The slots whose holder still runs; a slot of an ended holder is removed. Raises ``ValueError`` when unreadable."""

    held = []
    for lane in LANES:
        path = directory / f"{lane}.json"
        try:
            slot = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        except (OSError, ValueError) as exc:
            raise ValueError(f"the {lane} slot cannot be read: {exc}") from exc
        if not isinstance(slot, dict) or not isinstance(slot.get("pid"), int):
            raise ValueError(f"the {lane} slot names no holder")
        if holder_alive(slot["pid"], str(slot.get("start") or "")):
            held.append(slot)
        else:
            path.unlink(missing_ok=True)
    return held


def _locked(env: Mapping[str, str], result: SlotResult, act: Any) -> SlotResult:
    directory = slot_dir(env)
    if directory is None:
        result.result, result.error = "unreadable", "the job has no slot directory (RUNNER_TEMP is not set)"
        return result
    with file_lock(directory / "slots.lock", lock_wait_seconds(env)) as taken:
        if not taken:
            result.result, result.error = "unreadable", "cannot take the session-slot lock"
            return result
        try:
            result.held = _held(directory)
            act(directory, result)
        except (OSError, ValueError) as exc:
            result.result, result.error = "unreadable", str(exc)
    return result


def take(kind: str, number: int, pid: int, env: Mapping[str, str], lane: str = "") -> SlotResult:
    result = SlotResult("take", "invalid", kind=kind, number=number, lane=lane_of(kind))
    if not result.lane:
        result.reason, result.error = "unknown-kind", f"the session kind {kind!r} has no lane"
        return result
    if lane and lane != result.lane:
        result.error = f"--lane {lane} is not the lane of {kind} ({result.lane})"
        return result

    def act(directory: Path, res: SlotResult) -> None:
        if len(res.held) >= MAX_SESSIONS:
            res.result, res.reason = "refused", "two-sessions-running"
        elif sum(slot.get("lane") == res.lane for slot in res.held) >= SESSIONS_PER_LANE:
            res.result, res.reason = "refused", "lane-busy"
        else:
            slot = {"lane": res.lane, "kind": kind, "number": number, "pid": pid, "start": process_start(pid)}
            tmp = directory / f".{res.lane}.json.tmp"
            tmp.write_text(json.dumps(slot), encoding="utf-8")
            os.replace(tmp, directory / f"{res.lane}.json")
            res.held.append(slot)
            res.result = "taken"

    return _locked(env, result, act)


def release(lane: str, pid: int, env: Mapping[str, str], kind: str = "") -> SlotResult:
    result = SlotResult("release", "invalid", kind=kind, lane=lane or lane_of(kind))
    if result.lane not in LANES:
        result.reason = "unknown-kind" if kind else ""
        result.error = f"the session kind {kind!r} has no lane" if kind else "--lane or --kind is required"
        return result

    def act(directory: Path, res: SlotResult) -> None:
        mine = [slot for slot in res.held if slot.get("lane") == res.lane]
        if mine and mine[0]["pid"] != pid:
            res.result, res.reason = "kept", "held-by-other"
            return
        (directory / f"{res.lane}.json").unlink(missing_ok=True)
        res.held = [slot for slot in res.held if slot.get("lane") != res.lane]
        res.result = "released"

    return _locked(env, result, act)


def status(env: Mapping[str, str]) -> SlotResult:
    def act(directory: Path, res: SlotResult) -> None:
        res.result = "read"

    return _locked(env, SlotResult("status", "read"), act)
