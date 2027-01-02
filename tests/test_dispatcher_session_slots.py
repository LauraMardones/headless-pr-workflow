"""The lane slots of model sessions (issue #1230, Feature #1203 → F4.2).

The rule is ``src/headless_pr_workflow/dispatcher/session_slots.py`` (``hpw dispatcher session-slot``); the start
tests drive the real ``scripts/dispatcher-invoke.sh`` with the fakes of ``tests/dispatcher_fakes.py``, whose slot
directory is ``$HOME/.hpw-session-slots`` under the test's temporary directory.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from headless_pr_workflow.dispatcher import session_slots
from headless_pr_workflow.dispatcher.cli import main
from headless_pr_workflow.dispatcher.state import file_lock
from tests.dispatcher_fakes import HAVE_TOOLS, REPO_ROOT, Dispatcher

needs_tools = pytest.mark.skipif(not HAVE_TOOLS, reason="requires bash, jq and timeout")

STORY = 500
PR = 900
INIT = {"type": "system", "subtype": "init", "apiKeySource": "none", "model": "fake"}
OK = (INIT, {"type": "result", "subtype": "success", "is_error": False, "num_turns": 1, "duration_ms": 10,
             "result": "done"})
LIMITED = (INIT, {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1760000000}},
           {"type": "result", "subtype": "error_during_execution", "is_error": True, "num_turns": 2,
            "duration_ms": 1000, "result": "limit reached", "error": "rate_limit"})


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    return {"RUNNER_TEMP": tmp_path.as_posix()}


def ended_pid() -> int:
    proc = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True,
                          check=True)  # fmt: skip
    return int(proc.stdout)


def hold(directory: Path, lane: str, kind: str, number: int, pid: int | None = None) -> None:
    """A slot held by ``pid`` (default: this test process, which runs for the whole test)."""

    pid = pid or os.getpid()
    directory.mkdir(parents=True, exist_ok=True)
    slot = {"lane": lane, "kind": kind, "number": number, "pid": pid, "start": session_slots.process_start(pid)}
    (directory / f"{lane}.json").write_text(json.dumps(slot), encoding="utf-8")


# ── AC 3: the kinds, their lanes and the limits ─────────────────────────────


def test_the_limits_are_one_per_lane_and_two_in_all():
    assert session_slots.LANES == ("long", "short")
    assert session_slots.SESSIONS_PER_LANE == 1
    assert session_slots.MAX_SESSIONS == 2


@pytest.mark.parametrize(("kind", "lane"), [
    ("implement", "long"), ("refine", "short"), ("review", "short"), ("catch-all-sort", "short"),
    ("merge", ""), ("cleanup", ""), ("spec", ""), ("", ""), ("Implement", ""),
])
def test_each_session_kind_has_its_lane(kind: str, lane: str):
    assert session_slots.lane_of(kind) == lane


def test_the_table_names_every_kind_the_dispatcher_starts():
    source = (REPO_ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
    assert "run_session_then_end catch-all-sort" in source
    for kind in ("implement", "review"):
        assert f'invoke_executor_command "{kind}"' in source
    assert set(session_slots.KIND_LANES) == {"implement", "refine", "review", "catch-all-sort"}


def test_an_unknown_kind_is_refused_and_takes_nothing(env, tmp_path):
    result = session_slots.take("merge", 7, os.getpid(), env)

    assert (result.result, result.reason, result.exit_code) == ("invalid", "unknown-kind", 2)
    assert result.line() == "[SESSION SLOT ERROR] merge #7: the session kind 'merge' has no lane; starting nothing"
    assert not (tmp_path / "hpw-session-slots").exists()


# ── AC 1: a busy lane and two running sessions refuse a start ───────────────


def test_a_second_session_in_a_busy_lane_is_refused(env):
    assert session_slots.take("review", 5, os.getpid(), env).result == "taken"

    result = session_slots.take("refine", 6, os.getpid(), env)

    assert (result.result, result.reason, result.exit_code) == ("refused", "lane-busy", 1)
    assert result.line() == "[SESSION SLOT] refine #6: not started; short lane busy"


def test_a_third_session_while_both_lanes_run_is_refused(env, tmp_path):
    directory = tmp_path / "hpw-session-slots"
    assert session_slots.take("implement", 1, os.getpid(), env).result == "taken"
    assert session_slots.take("review", 2, os.getpid(), env).result == "taken"

    for kind in ("implement", "refine"):
        result = session_slots.take(kind, 3, os.getpid(), env)
        assert (result.result, result.reason) == ("refused", "two-sessions-running")
        assert result.line() == f"[SESSION SLOT] {kind} #3: not started; two model sessions running"
    assert sorted(path.name for path in directory.glob("*.json")) == ["long.json", "short.json"]


def test_the_lane_given_with_a_take_must_be_the_kinds_lane(env):
    assert session_slots.take("review", 5, os.getpid(), env, lane="long").exit_code == 2
    assert session_slots.take("review", 5, os.getpid(), env, lane="short").result == "taken"


def test_in_github_actions_without_runner_temp_every_take_is_refused(tmp_path):
    result = session_slots.take("implement", 1, os.getpid(), {"GITHUB_ACTIONS": "true", "HOME": tmp_path.as_posix()})

    assert (result.result, result.exit_code) == ("unreadable", 2)
    assert "RUNNER_TEMP" in result.error


def test_outside_github_actions_the_slots_live_under_home(tmp_path):
    assert session_slots.slot_dir({"HOME": tmp_path.as_posix()}) == tmp_path / ".hpw-session-slots"
    assert session_slots.slot_dir({"RUNNER_TEMP": "/t", "HOME": "/h"}) == Path("/t") / "hpw-session-slots"
    assert session_slots.slot_dir({}) is None


def test_an_unreadable_slot_refuses_the_start(env, tmp_path):
    directory = tmp_path / "hpw-session-slots"
    directory.mkdir()
    (directory / "long.json").write_text("{not json", encoding="utf-8")

    result = session_slots.take("review", 5, os.getpid(), env)

    assert (result.result, result.exit_code) == ("unreadable", 2)


# ── AC 2: an ended holder frees its slot; a release frees only its own slot ──


def test_a_slot_of_an_ended_process_is_free(env, tmp_path):
    hold(tmp_path / "hpw-session-slots", "long", "implement", 1, pid=ended_pid())

    assert session_slots.status(env).held == []
    assert session_slots.take("implement", 2, os.getpid(), env).result == "taken"


@pytest.mark.skipif(not Path("/proc/self/stat").exists(), reason="needs /proc for the start time")
def test_a_reused_process_number_with_another_start_time_is_free(env, tmp_path):
    directory = tmp_path / "hpw-session-slots"
    hold(directory, "long", "implement", 1)
    slot = json.loads((directory / "long.json").read_text(encoding="utf-8"))
    (directory / "long.json").write_text(json.dumps({**slot, "start": "1"}), encoding="utf-8")

    assert session_slots.take("implement", 2, os.getpid(), env).result == "taken"


def test_a_release_frees_the_slot_and_a_free_slot_stays_free(env):
    session_slots.take("review", 5, os.getpid(), env)

    assert session_slots.release("", os.getpid(), env, kind="review").result == "released"
    assert session_slots.release("short", os.getpid(), env).result == "released"
    assert session_slots.take("review", 6, os.getpid(), env).result == "taken"


def test_a_release_keeps_a_slot_another_live_process_holds(env, tmp_path):
    with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]) as other:
        try:
            hold(tmp_path / "hpw-session-slots", "short", "review", 5, pid=other.pid)
            result = session_slots.release("short", os.getpid(), env)
            assert (result.result, result.reason, result.exit_code) == ("kept", "held-by-other", 1)
            assert [slot["pid"] for slot in session_slots.status(env).held] == [other.pid]
        finally:
            other.kill()


def _cli_take(env: dict[str, str], holder: int) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "headless_pr_workflow.dispatcher", "session-slot", "take", "--kind", "implement",
         "--number", "1", "--pid", str(holder), "--json"],
        env={**os.environ, **env, "PYTHONPATH": (REPO_ROOT / "src").as_posix()},
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)  # fmt: skip


def test_two_takes_at_once_give_the_slot_to_exactly_one(env, tmp_path):
    directory = tmp_path / "hpw-session-slots"
    directory.mkdir()
    # Both takes wait on the #1220 lock this test holds, then race for the slot once it is let go.
    with file_lock(directory / "slots.lock", 5) as taken:
        assert taken
        procs = [_cli_take(env, os.getpid()) for _ in range(2)]
    outs = [proc.communicate(timeout=60) for proc in procs]

    results = sorted(json.loads(out)["result"] for out, _err in outs)
    assert results == ["refused", "taken"]
    assert sorted(proc.returncode for proc in procs) == [0, 1]
    assert any("[SESSION SLOT] implement #1: not started; long lane busy" in err for _out, err in outs)


# ── the command surface ──────────────────────────────────────────────────────


def test_the_cli_prints_json_with_the_held_slots(env, monkeypatch, capsys):
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    assert main(["session-slot", "take", "--kind", "review", "--number", "5", "--pid", str(os.getpid()),
                 "--json"]) == 0  # fmt: skip
    out = json.loads(capsys.readouterr().out)
    assert {key: out[key] for key in ("taken", "lane", "kind", "reason")} == {
        "taken": True, "lane": "short", "kind": "review", "reason": ""}
    assert [slot["number"] for slot in out["held"]] == [5]

    assert main(["session-slot", "status"]) == 0
    assert capsys.readouterr().out == f"[SESSION SLOT] short lane: review #5 (pid {os.getpid()})\n"
    assert main(["session-slot", "take", "--kind", "bogus", "--number", "1", "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["reason"] == "unknown-kind"


def test_an_unexpected_failure_is_exit_2_never_a_refusal(env, monkeypatch, capsys):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(session_slots, "take", lambda *a, **k: 1 / 0)

    assert main(["session-slot", "take", "--kind", "review", "--number", "5"]) == 2
    assert "[SESSION SLOT ERROR] review #5: unexpected ZeroDivisionError" in capsys.readouterr().err


# ── through scripts/dispatcher-invoke.sh ────────────────────────────────────


@pytest.fixture
def d(tmp_path: Path) -> Dispatcher:
    dispatcher = Dispatcher(tmp_path)
    dispatcher.add_story(STORY, "Ready to implement")
    dispatcher.add_pr(PR, STORY)
    dispatcher.claude_stream(*OK)
    return dispatcher


def slots(d: Dispatcher) -> Path:
    return d.tmp / ".hpw-session-slots"


@needs_tools
def test_a_second_short_lane_session_is_refused_and_counts_and_probes_nothing(d):
    hold(slots(d), "short", "review", 77)

    proc = d.run_refine(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"[SESSION SLOT] refine #{STORY}: not started; short lane busy" in proc.stderr
    assert d.sessions == [] and d.usage_count == 0 and d.allowance_calls == 0
    assert d.slack_calls == []


@needs_tools
def test_a_third_session_while_both_lanes_run_is_refused_through_the_dispatcher(d):
    hold(slots(d), "long", "implement", 76)
    hold(slots(d), "short", "review", 77)

    proc = d.run_issue(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"[SESSION SLOT] implement #{STORY}: not started; two model sessions running" in proc.stderr
    assert d.sessions == [] and d.usage_count == 0 and d.allowance_calls == 0
    assert d.board_writes == [] and d.slack_calls == []
    # A repeated run while the slots are held refuses again, with no notification.
    again = d.run_issue(STORY)
    assert "two model sessions running" in again.stderr and d.sessions == [] and d.slack_calls == []


def assert_released(d: Dispatcher, proc) -> None:
    assert d.sessions == [f"implement {STORY}"], proc.stdout + proc.stderr
    assert not (slots(d) / "long.json").exists(), "the slot was not released when the session ended"


@needs_tools
def test_the_slot_is_released_after_a_successful_session(d):
    assert_released(d, d.run_issue(STORY))


@needs_tools
def test_the_slot_is_released_after_a_failed_session(d):
    d.fail("implement")

    assert_released(d, d.run_issue(STORY))


@needs_tools
def test_the_slot_is_released_after_a_usage_limit_pause(d):
    d.claude_stream(*LIMITED, exit_code=1)

    proc = d.run_issue(STORY)

    assert "[SESSION RATE LIMIT]" in proc.stdout + proc.stderr
    assert_released(d, proc)


@needs_tools
def test_the_slot_is_released_after_a_session_timeout(d):
    d.claude_sleeps(180)

    # As in tests/test_dispatcher_claude_session.py: 60 s clears the pre-flight, and the session is stopped at it.
    proc = d.run_issue(STORY, env={"AGENT_MAX_WALLCLOCK_SECONDS": "60"})

    assert "not started: no time left" not in proc.stderr, proc.stderr
    assert_released(d, proc)
