"""The Codex allowance reader and its hook (issue #639, Feature #697)."""

# ``read`` runs outside the Codex sandbox: it asks ``codex app-server`` for the rate limits and writes them to a file.
# ``print`` is the ``CODEX_ALLOWANCE_COMMAND`` hook: it prints that file in the hook contract's JSON, or fails when the
# file is missing, malformed, too old or from the future, so the eligibility hook answers ``allowance-unreadable``
# (fail-closed, ADR-012). ``print`` only reads the file and starts no process.

from __future__ import annotations

import json
import os
import queue
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path

PROG = "codex-allowance"
READ_TIMEOUT_SECONDS = 30.0
DEFAULT_MAX_AGE_SECONDS = 900
MIN_MAX_AGE_SECONDS = 60
FUTURE_TOLERANCE_SECONDS = 60
WINDOWS = {300: "five_hour", 10080: "weekly"}
ISO = "%Y-%m-%dT%H:%M:%SZ"
USAGE = f"usage: {PROG} read|print"


class AllowanceError(Exception):
    """A reason for a non-zero exit; the message is the one stderr line."""


def allowance_file(env: Mapping[str, str]) -> Path:
    override = (env.get("CODEX_ALLOWANCE_FILE") or "").strip()
    return Path(override) if override else Path.home() / ".hpw" / "codex-allowance.json"


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and value == value


def _percent(value: object) -> bool:
    return _number(value) and 0 <= value <= 100  # type: ignore[operator]


def _iso(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.strptime(value, ISO)
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc)


def parse_rate_limits(result: object) -> dict[str, dict[str, object]]:
    """Map the ``account/rateLimits/read`` result to the two windows, matched by window length."""

    limits = result.get("rateLimits") if isinstance(result, dict) else None
    if not isinstance(limits, dict):
        raise AllowanceError("the app-server answer has no rateLimits object")
    found: dict[str, dict[str, object]] = {}
    for slot in ("primary", "secondary"):
        window = limits.get(slot)
        if not isinstance(window, dict):
            continue
        minutes = window.get("windowDurationMins")
        name = WINDOWS.get(minutes) if _number(minutes) and minutes == int(minutes) else None  # type: ignore[arg-type]
        if name is None:
            raise AllowanceError(f"the {slot} window has an unexpected windowDurationMins: {minutes!r}")
        used, resets = window.get("usedPercent"), window.get("resetsAt")
        if not _percent(used):
            raise AllowanceError(f"the {name} window has an invalid usedPercent: {used!r}")
        if not _number(resets):
            raise AllowanceError(f"the {name} window has an invalid resetsAt: {resets!r}")
        try:
            resets_at = datetime.fromtimestamp(resets, tz=timezone.utc).strftime(ISO)  # type: ignore[arg-type]
        except (OverflowError, OSError, ValueError):
            raise AllowanceError(f"the {name} window has an invalid resetsAt: {resets!r}") from None
        if name in found:
            raise AllowanceError(f"the {name} window appears twice")
        found[name] = {"remaining_percent": 100 - used, "resets_at": resets_at}  # type: ignore[operator]
    for name in WINDOWS.values():
        if name not in found:
            raise AllowanceError(f"the app-server answer has no {name} window")
    return found


def _rpc(method: str, request_id: int | None = None, params: dict | None = None) -> str:
    message: dict[str, object] = {"jsonrpc": "2.0", "method": method}
    if request_id is not None:
        message["id"] = request_id
    if params is not None:
        message["params"] = params
    return json.dumps(message) + "\n"


def _await_answer(lines: queue.Queue, request_id: int, deadline: float) -> object:
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AllowanceError(f"no app-server answer within {READ_TIMEOUT_SECONDS:g} seconds")
        try:
            line = lines.get(timeout=remaining)
        except queue.Empty:
            raise AllowanceError(f"no app-server answer within {READ_TIMEOUT_SECONDS:g} seconds") from None
        if line is None:
            raise AllowanceError("the app-server closed its output without an answer")
        try:
            message = json.loads(line)
        except ValueError:
            continue
        if not isinstance(message, dict) or message.get("id") != request_id or "method" in message:
            continue  # a notification or another message
        if "error" in message:
            raise AllowanceError("the app-server answered with a JSON-RPC error")
        return message.get("result")


def query_rate_limits(timeout: float | None = None) -> dict[str, dict[str, object]]:
    """Start ``codex app-server``, send exactly three messages and return the mapped windows."""

    seconds = READ_TIMEOUT_SECONDS if timeout is None else timeout
    codex = shutil.which("codex")
    if not codex:
        raise AllowanceError("codex was not found on PATH")
    try:
        proc = subprocess.Popen([codex, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, encoding="utf-8", errors="replace",
                                **_tree_popen_kwargs())  # fmt: skip
    except (OSError, ValueError) as exc:
        raise AllowanceError(f"codex app-server did not start: {type(exc).__name__}") from None
    lines: queue.Queue = queue.Queue()

    def pump() -> None:
        try:
            for line in proc.stdout:  # type: ignore[union-attr]
                lines.put(line)
        except (OSError, ValueError):
            pass
        lines.put(None)

    reader = threading.Thread(target=pump, daemon=True)
    reader.start()
    deadline = time.monotonic() + seconds
    try:
        try:
            assert proc.stdin is not None
            proc.stdin.write(_rpc("initialize", 1, {"clientInfo": {"name": "hpw-codex-allowance", "version": "1"}}))
            proc.stdin.flush()
            _await_answer(lines, 1, deadline)
            proc.stdin.write(_rpc("initialized"))
            proc.stdin.write(_rpc("account/rateLimits/read", 2))
            proc.stdin.flush()
        except OSError:
            raise AllowanceError("the app-server closed its input") from None
        return parse_rate_limits(_await_answer(lines, 2, deadline))
    finally:
        _stop(proc, reader)


def _tree_popen_kwargs() -> dict[str, object]:
    """Put ``codex`` in its own process group, so a launcher and its children can be stopped together."""

    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    return {"start_new_session": True}


def _kill_tree(proc: subprocess.Popen) -> None:
    """Kill ``proc`` and every process it started (a ``codex`` launcher such as a Windows ``.cmd`` shim)."""

    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=10, check=False)  # fmt: skip
        except (OSError, subprocess.SubprocessError):
            pass
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
    try:
        proc.kill()
    except OSError:
        pass


def _stop(proc: subprocess.Popen, reader: threading.Thread) -> None:
    try:
        if proc.stdin:
            proc.stdin.close()
    except OSError:
        pass
    _kill_tree(proc)
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass
    # The pipe closes once the whole tree is gone; closing it while the reader still holds it could block.
    reader.join(timeout=5)
    if not reader.is_alive():
        try:
            if proc.stdout:
                proc.stdout.close()
        except (OSError, ValueError):
            pass


def write_file(path: Path, windows: dict[str, dict[str, object]], now: datetime | None = None) -> None:
    """Write the allowance file through a temporary file in the same folder and a rename."""

    stamp = (now or datetime.now(timezone.utc)).strftime(ISO)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=path.name + ".",
                                         suffix=".tmp", delete=False)  # fmt: skip
    try:
        with handle:
            json.dump({"read_at": stamp, **windows}, handle)
            handle.write("\n")
        os.replace(handle.name, path)
    except BaseException:
        try:
            os.unlink(handle.name)
        except OSError:
            pass
        raise


def run_read(env: Mapping[str, str]) -> int:
    try:
        windows = query_rate_limits()
        write_file(allowance_file(env), windows)
    except AllowanceError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        print(f"{PROG}: the allowance file could not be written: {type(exc).__name__}", file=sys.stderr)
        return 1
    return 0


def max_age(env: Mapping[str, str]) -> int:
    raw = (env.get("CODEX_ALLOWANCE_MAX_AGE_SECONDS") or "").strip()
    if not raw:
        return DEFAULT_MAX_AGE_SECONDS
    if not (raw.isascii() and raw.isdigit()) or int(raw) < MIN_MAX_AGE_SECONDS:
        raise AllowanceError(f"CODEX_ALLOWANCE_MAX_AGE_SECONDS must be a whole number of {MIN_MAX_AGE_SECONDS} or more")
    return int(raw)


def _window(data: dict, name: str) -> dict[str, object]:
    window = data.get(name)
    if not isinstance(window, dict):
        raise AllowanceError(f"the allowance file has no {name} window")
    remaining, resets = window.get("remaining_percent"), window.get("resets_at")
    if not _percent(remaining):
        raise AllowanceError(f"the {name} window has an invalid remaining_percent")
    if _iso(resets) is None:
        raise AllowanceError(f"the {name} window has an invalid resets_at")
    return {"remaining_percent": remaining, "resets_at": resets}


def load_fresh(env: Mapping[str, str], now: datetime | None = None) -> dict[str, dict[str, object]]:
    limit = max_age(env)
    path = allowance_file(env)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        raise AllowanceError("the allowance file is missing or cannot be read") from None
    except ValueError:
        raise AllowanceError("the allowance file is not JSON") from None
    if not isinstance(data, dict):
        raise AllowanceError("the allowance file is not a JSON object")
    read_at = _iso(data.get("read_at"))
    if read_at is None:
        raise AllowanceError("the allowance file has no valid read_at")
    windows = {name: _window(data, name) for name in WINDOWS.values()}
    age = ((now or datetime.now(timezone.utc)) - read_at).total_seconds()
    if age > limit:
        raise AllowanceError(f"the allowance file is {int(age)} seconds old, the maximum age is {limit}")
    if age < -FUTURE_TOLERANCE_SECONDS:
        raise AllowanceError(f"the allowance file is {int(-age)} seconds in the future")
    return windows


def run_print(env: Mapping[str, str]) -> int:
    try:
        windows = load_fresh(env)
    except AllowanceError as exc:
        print(f"{PROG}: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(windows))
    return 0


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    environment = os.environ if env is None else env
    if len(args) != 1 or args[0] not in ("read", "print"):
        print(USAGE, file=sys.stderr)
        return 2
    return run_read(environment) if args[0] == "read" else run_print(environment)


if __name__ == "__main__":
    sys.exit(main())
