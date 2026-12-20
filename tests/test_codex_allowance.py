"""``scripts/codex-allowance.sh read|print`` and its module (issue #639, Feature #697)."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from headless_pr_workflow.dispatcher import codex_allowance as ca
from headless_pr_workflow.dispatcher import codex_reserve as cr
from tests.script_tools import find_bash, host_env, requires
from tests.test_codex_reserve import REPO, ReviewGitHub, claude_command  # noqa: F401

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "codex-allowance.sh"
FIVE, WEEK = 300, 10080
RESETS = 1795000000  # 2026-11-18T09:46:40Z
RESETS_ISO = datetime.fromtimestamp(RESETS, tz=timezone.utc).strftime(ca.ISO)

FAKE = r'''
import json, os, sys, time
log = open(os.environ["FAKE_LOG"], "a", encoding="utf-8")
mode = os.environ.get("FAKE_MODE", "good")
for line in sys.stdin:
    message = json.loads(line)
    log.write(message["method"] + "\n"); log.flush()
    if message["method"] == "initialize":
        print(json.dumps({"id": message["id"], "result": {}}), flush=True)
    elif message["method"] == "account/rateLimits/read":
        if mode == "silence":
            time.sleep(60)
        if mode == "error":
            print(json.dumps({"id": message["id"], "error": {"code": -1, "message": "no"}}), flush=True)
        else:
            print(json.dumps({"method": "account/rateLimits/updated", "params": {}}), flush=True)
            print(json.dumps({"id": message["id"], "result": json.loads(os.environ["FAKE_RESULT"])}), flush=True)
'''


def window(minutes, used, resets=RESETS):
    return {"usedPercent": used, "windowDurationMins": minutes, "resetsAt": resets}


def result(primary, secondary):
    return {"rateLimits": {"primary": primary, "secondary": secondary}}


GOOD = result(window(FIVE, 30), window(WEEK, 12.5))
SWAPPED = result(window(WEEK, 12.5), window(FIVE, 30))


@pytest.fixture
def fake_codex(tmp_path, monkeypatch):
    """A ``codex`` first on PATH whose ``app-server`` answers over stdio and logs every method."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    impl = tmp_path / "fake_app_server.py"
    impl.write_text(FAKE, encoding="utf-8")
    starts = tmp_path / "starts.log"
    log = tmp_path / "methods.log"
    if os.name == "nt":
        shim = bin_dir / "codex.cmd"
        shim.write_text(f'@echo off\r\necho %* >> "{starts}"\r\n"{sys.executable}" "{impl}"\r\n', encoding="utf-8")
    else:
        shim = bin_dir / "codex"
        shim.write_text(f'#!/bin/sh\necho "$@" >> "{starts}"\nexec "{sys.executable}" "{impl}"\n', encoding="utf-8")
        shim.chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("FAKE_RESULT", json.dumps(GOOD))
    monkeypatch.setenv("FAKE_MODE", "good")

    class Fake:
        methods = property(lambda self: log.read_text().split() if log.exists() else [])
        starts_file = starts

        def answer(self, payload, mode="good"):
            monkeypatch.setenv("FAKE_RESULT", json.dumps(payload))
            monkeypatch.setenv("FAKE_MODE", mode)

    return Fake()


@pytest.fixture
def target(tmp_path):
    return tmp_path / "home" / ".hpw" / "codex-allowance.json"


def env_for(target, **extra):
    return {"CODEX_ALLOWANCE_FILE": str(target), **extra}


def write_allowance(target, age=0, five=40, week=70, **overrides):
    read_at = datetime.now(timezone.utc) - timedelta(seconds=age)
    data = {"read_at": read_at.strftime(ca.ISO), "five_hour": {"remaining_percent": five, "resets_at": RESETS_ISO},
            "weekly": {"remaining_percent": week, "resets_at": RESETS_ISO}, **overrides}  # fmt: skip
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data), encoding="utf-8")
    return data


# ── AC 1: read ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("payload", [GOOD, SWAPPED], ids=["in-order", "swapped"])
def test_read_sends_three_methods_and_writes_the_mapped_file(fake_codex, target, payload, capsys):
    fake_codex.answer(payload)
    assert ca.main(["read"], env_for(target)) == 0
    assert fake_codex.methods == ["initialize", "initialized", "account/rateLimits/read"]
    data = json.loads(target.read_text(encoding="utf-8"))
    read_at = datetime.strptime(data.pop("read_at"), ca.ISO).replace(tzinfo=timezone.utc)
    assert abs((datetime.now(timezone.utc) - read_at).total_seconds()) < 60
    assert data == {"five_hour": {"remaining_percent": 70, "resets_at": RESETS_ISO},
                    "weekly": {"remaining_percent": 87.5, "resets_at": RESETS_ISO}}  # fmt: skip
    assert capsys.readouterr().out == ""
    assert [p.name for p in target.parent.iterdir()] == [target.name]  # no temporary file left


@requires("bash")
def test_read_through_the_script(fake_codex, target):
    proc = subprocess.run([find_bash(), SCRIPT.as_posix(), "read"], capture_output=True, encoding="utf-8",
                          env={**host_env(), **os.environ, "CODEX_ALLOWANCE_FILE": str(target)}, timeout=60)  # fmt: skip
    assert proc.returncode == 0 and proc.stdout == ""
    assert json.loads(target.read_text(encoding="utf-8"))["five_hour"]["remaining_percent"] == 70


# ── AC 2: read fails closed and keeps the old file ────────────────────────────

BAD_ANSWERS = {
    "window missing": result(window(FIVE, 30), None),
    "both windows are five-hour": result(window(FIVE, 30), window(FIVE, 30)),
    "other duration": result(window(FIVE, 30), window(1440, 30)),
    "used above 100": result(window(FIVE, 101), window(WEEK, 1)),
    "used below 0": result(window(FIVE, -1), window(WEEK, 1)),
    "used not a number": result(window(FIVE, "30"), window(WEEK, 1)),
    "used a bool": result(window(FIVE, True), window(WEEK, 1)),
    "resetsAt not a number": result(window(FIVE, 30, "soon"), window(WEEK, 1)),
    "no rateLimits": {"other": 1},
}


@pytest.mark.parametrize("payload", BAD_ANSWERS.values(), ids=BAD_ANSWERS.keys())
def test_read_with_a_changed_shape_exits_1_and_keeps_the_file(fake_codex, target, payload, capsys):
    write_allowance(target)
    before = target.read_bytes()
    fake_codex.answer(payload)
    assert ca.main(["read"], env_for(target)) == 1
    err = capsys.readouterr().err
    assert err.startswith("codex-allowance: ") and len(err.splitlines()) == 1
    assert target.read_bytes() == before


def test_read_with_an_error_answer_exits_1_and_keeps_the_file(fake_codex, target, capsys):
    write_allowance(target)
    before = target.read_bytes()
    fake_codex.answer(GOOD, mode="error")
    assert ca.main(["read"], env_for(target)) == 1
    assert "JSON-RPC error" in capsys.readouterr().err and target.read_bytes() == before


def test_read_with_no_answer_times_out_and_keeps_the_file(fake_codex, target, monkeypatch, capsys):
    write_allowance(target)
    before = target.read_bytes()
    fake_codex.answer(GOOD, mode="silence")
    monkeypatch.setattr(ca, "READ_TIMEOUT_SECONDS", 2.0)
    assert ca.main(["read"], env_for(target)) == 1
    assert "no app-server answer within 2 seconds" in capsys.readouterr().err
    assert target.read_bytes() == before


def test_read_timeout_stops_a_launcher_and_its_silent_child(fake_codex, target, tmp_path, monkeypatch, capsys):
    """A launcher that keeps the app-server as a child must not hold ``read`` past its timeout."""
    bin_dir = tmp_path / "bin"
    impl = tmp_path / "fake_app_server.py"
    if os.name == "nt":
        (bin_dir / "codex.cmd").write_text(f'@echo off\r\n"{sys.executable}" "{impl}"\r\n', encoding="utf-8")
    else:
        (bin_dir / "codex").write_text(f'#!/bin/sh\n"{sys.executable}" "{impl}"\nexit 0\n', encoding="utf-8")
    fake_codex.answer(GOOD, mode="silence")
    monkeypatch.setattr(ca, "READ_TIMEOUT_SECONDS", 1.0)
    started = time.monotonic()
    assert ca.main(["read"], env_for(target)) == 1
    assert time.monotonic() - started < 20  # the silent child sleeps 60 seconds
    assert "no app-server answer within 1 seconds" in capsys.readouterr().err


def test_read_without_codex_on_path_exits_1(target, monkeypatch, capsys):
    monkeypatch.setenv("PATH", str(target.parent))
    assert ca.main(["read"], env_for(target)) == 1
    assert "codex was not found" in capsys.readouterr().err and not target.exists()


# ── AC 3: print and the hook contract ─────────────────────────────────────────


def test_print_with_a_fresh_file_prints_the_two_windows(target, capsys):
    write_allowance(target, age=30)
    assert ca.main(["print"], env_for(target)) == 0
    out = capsys.readouterr().out
    assert len(out.strip().splitlines()) == 1
    assert json.loads(out) == {"five_hour": {"remaining_percent": 40, "resets_at": RESETS_ISO},
                               "weekly": {"remaining_percent": 70, "resets_at": RESETS_ISO}}  # fmt: skip


def hook_command(target_env=None):
    return f'"{find_bash()}" "{SCRIPT.as_posix()}" print'


@requires("bash")
def test_read_codex_allowance_accepts_the_print_command(target):
    write_allowance(target, age=10)
    env = {"CODEX_ALLOWANCE_COMMAND": hook_command(), **os.environ, "CODEX_ALLOWANCE_FILE": str(target)}
    argv = shlex.split(env["CODEX_ALLOWANCE_COMMAND"])
    proc = subprocess.run(argv, capture_output=True, encoding="utf-8", env={**host_env(), **os.environ,
                          "CODEX_ALLOWANCE_FILE": str(target)}, timeout=60)  # fmt: skip
    assert proc.returncode == 0 and json.loads(proc.stdout)["weekly"]["remaining_percent"] == 70
    reading = cr.read_codex_allowance({**env, "PATH": host_env()["PATH"]})
    assert (reading.five_hour.remaining, reading.weekly.remaining) == (40, 70)


# ── AC 4: print fails closed ──────────────────────────────────────────────────


def raw(target, text):
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")


def future(seconds):
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).strftime(ca.ISO)


def make_missing(target):
    pass


def make_not_json(target):
    raw(target, "{not json")


def make_window_missing(target):
    data = write_allowance(target)
    del data["weekly"]
    target.write_text(json.dumps(data), encoding="utf-8")


def make_percent_out_of_range(target):
    write_allowance(target, five=101)


def make_old(target):
    write_allowance(target, age=901)


FUTURE_MARGIN_SECONDS = 120  # well beyond the 60 s tolerance, whatever the delay before print reads the file


def make_future(target):
    write_allowance(target, read_at=future(FUTURE_MARGIN_SECONDS))


def make_no_read_at(target):
    data = write_allowance(target)
    del data["read_at"]
    target.write_text(json.dumps(data), encoding="utf-8")


def make_array(target):
    raw(target, "[]")


FAILING = {
    "missing": (make_missing, {}),
    "not json": (make_not_json, {}),
    "not an object": (make_array, {}),
    "window missing": (make_window_missing, {}),
    "percent out of range": (make_percent_out_of_range, {}),
    "no read_at": (make_no_read_at, {}),
    "older than 900 seconds": (make_old, {}),
    "more than 60 seconds ahead": (make_future, {}),
    "max age abc": (lambda t: write_allowance(t), {"CODEX_ALLOWANCE_MAX_AGE_SECONDS": "abc"}),
    "max age 30": (lambda t: write_allowance(t), {"CODEX_ALLOWANCE_MAX_AGE_SECONDS": "30"}),
    "max age negative": (lambda t: write_allowance(t), {"CODEX_ALLOWANCE_MAX_AGE_SECONDS": "-100"}),
    "max age fraction": (lambda t: write_allowance(t), {"CODEX_ALLOWANCE_MAX_AGE_SECONDS": "100.5"}),
}


@pytest.mark.parametrize("make, extra", FAILING.values(), ids=FAILING.keys())
def test_print_fails_with_nothing_on_stdout_and_one_line_on_stderr(target, make, extra, capsys):
    make(target)
    assert ca.main(["print"], env_for(target, **extra)) == 1
    out, err = capsys.readouterr()
    assert out == "" and err.startswith("codex-allowance: ") and len(err.splitlines()) == 1


def test_print_accepts_a_slightly_future_file_and_a_longer_max_age(target, capsys):
    write_allowance(target, read_at=future(30))
    assert ca.main(["print"], env_for(target)) == 0
    write_allowance(target, age=1200)
    assert ca.main(["print"], env_for(target)) == 1
    assert ca.main(["print"], env_for(target, CODEX_ALLOWANCE_MAX_AGE_SECONDS="1800")) == 0
    assert ca.main(["print"], env_for(target, CODEX_ALLOWANCE_MAX_AGE_SECONDS="")) == 1  # empty is the default


def test_more_than_60_seconds_ahead_case_survives_a_start_up_delay(target, capsys):
    delay = 5  # subprocess start-up on a loaded runner: the file is read this much later
    write_allowance(target, read_at=future(61 - delay))  # the old value, as seen after the delay
    assert ca.main(["print"], env_for(target)) == 0  # accepted: this is the flake
    write_allowance(target, read_at=future(FUTURE_MARGIN_SECONDS - delay))  # the new value, same delay
    capsys.readouterr()
    assert ca.main(["print"], env_for(target)) == 1
    out, err = capsys.readouterr()
    assert out == "" and err.startswith("codex-allowance: ") and len(err.splitlines()) == 1


@pytest.fixture
def gh() -> ReviewGitHub:
    return ReviewGitHub()


@requires("bash")
@pytest.mark.parametrize("make, extra", FAILING.values(), ids=FAILING.keys())
def test_eligibility_answers_allowance_unreadable_when_print_fails(gh, tmp_path, target, make, extra, capsys):
    make(target)
    env = {"CODEX_ALLOWANCE_COMMAND": hook_command(), "CLAUDE_ALLOWANCE_COMMAND": claude_command(tmp_path, 0),
           **os.environ, "CODEX_ALLOWANCE_FILE": str(target), **extra}  # fmt: skip
    rc = cr.main(["--repo", REPO, "--issue", "5", "--command", "implement"], env=env, gateway=gh)
    out = capsys.readouterr().out
    assert rc == 1 and json.loads(out)["reason"] == "allowance-unreadable"


# ── AC 5: print starts no codex ───────────────────────────────────────────────


@pytest.mark.parametrize("fresh", [True, False])
def test_print_starts_no_codex_process(fake_codex, target, fresh, capsys):
    if fresh:
        write_allowance(target)
    assert ca.main(["print"], env_for(target)) == (0 if fresh else 1)
    assert not fake_codex.starts_file.exists()


@requires("bash")
@pytest.mark.parametrize("fresh", [True, False])
def test_print_through_the_script_starts_no_codex_process(fake_codex, target, fresh):
    if fresh:
        write_allowance(target)
    proc = subprocess.run([find_bash(), SCRIPT.as_posix(), "print"], capture_output=True, encoding="utf-8",
                          env={**host_env(), **os.environ, "CODEX_ALLOWANCE_FILE": str(target)}, timeout=60)  # fmt: skip
    assert proc.returncode == (0 if fresh else 1)
    assert not fake_codex.starts_file.exists()


def test_bad_arguments_exit_2_with_a_usage_line(capsys):
    for argv in ([], ["bogus"], ["read", "print"]):
        assert ca.main(argv, {}) == 2
        assert "usage:" in capsys.readouterr().err


# ── AC 6: docs ────────────────────────────────────────────────────────────────


def test_the_docs_name_the_hook_the_variables_and_the_launchers_read():
    docs = (REPO_ROOT / "docs" / "DISPATCHER-CODEX-WORKER.md").read_text(encoding="utf-8")
    assert 'CODEX_ALLOWANCE_COMMAND="bash /home/po/dev/headless-pr-workflow/scripts/codex-allowance.sh print"' in docs
    assert "`CODEX_ALLOWANCE_FILE`" in docs and "`~/.hpw/codex-allowance.json`" in docs
    assert "`CODEX_ALLOWANCE_MAX_AGE_SECONDS`" in docs and "| `900` |" in docs
    # The WSL launcher reads the allowance before each claim; the 5-minute Windows job is gone (#788).
    assert "`scripts/codex-run.sh` runs `scripts/codex-allowance.sh read` outside the sandbox" in docs
    assert "every 5 minutes" not in docs and "Git/bin/bash.exe" not in docs
    assert "codex-allowance-reader" not in docs


def test_the_script_is_executable_with_lf_endings():
    assert b"\r" not in SCRIPT.read_bytes()
    if os.name != "nt":
        assert os.access(SCRIPT, os.X_OK)
