"""The turn-count hook of a dispatcher-started /implement session (issue #1059, Feature #488 → F4.4)."""

# Runs ``scripts/lib/turn-count-hook.sh`` alone, and through ``scripts/dispatcher-invoke.sh`` with the
# fake ``claude`` of ``tests/dispatcher_fakes.py``, which runs the hook of ``--settings`` on request.

from __future__ import annotations

import json
import subprocess

import pytest

from tests.dispatcher_fakes import BASH, REPO_ROOT, Dispatcher, needs_tools  # /refine gets no hook: tests/test_dispatcher_refine_session.py
from tests.test_dispatcher_claude_session import INIT, STORY, PR, result

pytestmark = needs_tools

HOOK = REPO_ROOT / "scripts" / "lib" / "turn-count-hook.sh"


LATER = {"60": "52", "110": "96", "150": "131"}
HAND_OFF = {"60": "40", "110": "73", "150": "100"}
CLOSING = "If your code is done and pushed (/implement step 14), do the closing steps before turn {later}"
PUSH = "push your branch and hand off with --next implementation as /implement step 14 describes."
NOW = "Turn {n} of {limit}: later limit {later} reached. Push your branch and hand off now with --next implementation"


def call(tmp_path, limit="110", handoff=None, event="PostToolUse", stdin=None, later=None):
    stdin = json.dumps({"hook_event_name": event, "tool_name": "Bash"}) if stdin is None else stdin
    handoff, later = handoff or HAND_OFF[limit], later or LATER[limit]
    return subprocess.run([BASH, str(HOOK), limit, handoff, later, str(tmp_path)], input=stdin,
                          capture_output=True, text=True, timeout=30)


def context(proc) -> str:
    return json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]


def log(tmp_path) -> list[str]:
    path = tmp_path / "turn-hook.log"
    return path.read_text().splitlines() if path.exists() else []


def test_the_count_and_the_message_before_the_hand_off_point(tmp_path):
    for n in range(1, 73):
        proc = call(tmp_path)
        assert proc.returncode == 0
        assert context(proc) == f"Turn {n} of 110; hand-off at turn 73."
    assert json.loads(proc.stdout)["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    assert log(tmp_path) == []


def test_the_hand_off_message_at_the_hand_off_point_and_after_it_is_logged_once_per_message(tmp_path):
    for _ in range(72):
        call(tmp_path)
    expected = ("Turn {n} of 110: hand-off point reached; start no new work. If your code is done and pushed "
                "(/implement step 14), do the closing steps before turn 96: self-review, conflict with main, CI and "
                "own-change test fixes, Ready for review, review request and Session Summary. Otherwise push your "
                "branch and hand off with --next implementation as /implement step 14 describes.")
    assert context(call(tmp_path)) == expected.format(n=73)
    assert context(call(tmp_path)) == expected.format(n=74)
    assert log(tmp_path) == ["[TURN HOOK] message sent at turn 73", "[TURN HOOK] message sent at turn 74"]


def at(tmp_path, n, limit="110"):
    (tmp_path / "turn-count").write_text(f"{n - 1}\n")
    return call(tmp_path, limit)


def test_ac1_before_the_hand_off_point_unchanged_from_it_both_the_closing_steps_and_the_hand_off(tmp_path):
    assert context(at(tmp_path, 72)) == "Turn 72 of 110; hand-off at turn 73."
    for n in (73, 80):
        proc = at(tmp_path, n)
        assert proc.returncode == 0
        assert CLOSING.format(later=96) in context(proc) and PUSH in context(proc)
        assert context(proc).startswith(f"Turn {n} of 110: hand-off point reached; start no new work.")


@pytest.mark.parametrize("limit", ["60", "110", "150"])
def test_ac4_from_the_later_limit_on_every_message_says_push_and_hand_off_now(tmp_path, limit):
    later = int(LATER[limit])
    below = context(at(tmp_path, later - 1, limit))
    assert CLOSING.format(later=later) in below and PUSH in below
    for n in (later, later + 1):
        message = context(at(tmp_path, n, limit))
        assert message.startswith(NOW.format(n=n, limit=limit, later=later))
        assert "closing steps" not in message
    assert log(tmp_path) == [f"[TURN HOOK] message sent at turn {later - 1}",
                             f"[TURN HOOK] later-limit message sent at turn {later}",
                             f"[TURN HOOK] later-limit message sent at turn {later + 1}"]


def test_the_later_limit_leaves_hook_calls_to_push_and_hand_off_before_the_turn_limit():
    assert {limit: int(limit) - int(later) for limit, later in LATER.items()} == {"60": 8, "110": 14, "150": 19}


def test_ac7_an_unwritable_log_still_exits_0_with_a_turn_hook_failure_line(tmp_path):
    (tmp_path / "turn-hook.log").mkdir()
    proc = at(tmp_path, 96)
    assert proc.returncode == 0 and context(proc).startswith("Turn 96 of 110: later limit 96 reached.")
    failure = "[TURN HOOK] log not writable: later-limit message sent at turn 96"
    assert proc.stderr.splitlines() == [failure]
    assert (tmp_path / "turn-hook.failed").read_text().splitlines() == [failure]


@pytest.mark.parametrize("later", ["", "x"])
def test_a_missing_or_bad_later_limit_is_a_bad_argument(tmp_path, later):
    proc = subprocess.run([BASH, str(HOOK), "110", "73", later, str(tmp_path)], input='{"hook_event_name": "PostToolUse"}',
                          capture_output=True, text=True, timeout=30)
    assert (proc.returncode, proc.stdout) == (0, "")
    assert log(tmp_path) == [f"[TURN HOOK] bad arguments: limit='110' handoff='73' later-limit='{later}' state-dir='{tmp_path}'"]
    assert not (tmp_path / "turn-count").exists()


def test_a_non_default_limit_sets_its_own_hand_off_point(tmp_path):
    for _ in range(39):
        assert "hand-off at turn 40" in context(call(tmp_path, "60"))
    assert "hand-off point reached" in context(call(tmp_path, "60"))


def test_a_failed_tool_call_counts_and_answers_with_its_own_event(tmp_path):
    call(tmp_path)
    proc = call(tmp_path, event="PostToolUseFailure")
    assert context(proc) == "Turn 2 of 110; hand-off at turn 73."
    assert json.loads(proc.stdout)["hookSpecificOutput"]["hookEventName"] == "PostToolUseFailure"


def test_a_damaged_count_file_exits_0_with_no_output_and_a_log_line(tmp_path):
    (tmp_path / "turn-count").write_text("many")
    proc = call(tmp_path)
    assert (proc.returncode, proc.stdout) == (0, "")
    assert log(tmp_path) == ["[TURN HOOK] count file damaged: 'many'"]


@pytest.mark.parametrize("stdin", ["", "not json", '{"tool_name": "Bash"}', '{"hook_event_name": "Stop"}'])
def test_unreadable_input_exits_0_with_no_output_and_a_log_line(tmp_path, stdin):
    proc = call(tmp_path, stdin=stdin)
    assert (proc.returncode, proc.stdout) == (0, "")
    assert len(log(tmp_path)) == 1 and log(tmp_path)[0].startswith("[TURN HOOK] ")
    assert not (tmp_path / "turn-count").exists()


def test_an_unwritable_state_directory_still_exits_0(tmp_path):
    proc = subprocess.run([BASH, str(HOOK), "110", "73", "96", str(tmp_path / "missing")],
                          input='{"hook_event_name": "PostToolUse"}', capture_output=True, text=True, timeout=30)
    assert (proc.returncode, proc.stdout) == (0, "")


def test_the_count_never_runs_behind_num_turns_of_a_stream_with_parallel_and_failed_calls(tmp_path):
    """Three tool calls in one turn, then two single-call turns, one of them failed: 5 hook calls, num_turns 3."""
    stream = [{"type": "assistant", "message": {"content": [
                  {"type": "tool_use", "id": f"t{i}", "name": "Bash", "input": {}} for i in range(3)]}},
              {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t3", "name": "Bash", "input": {}}]}},
              {"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t4", "name": "Bash", "input": {}}]}},
              {"type": "result", "num_turns": 3}]
    failed = {"t3"}
    for event in stream[:-1]:
        for block in event["message"]["content"]:
            proc = call(tmp_path, event="PostToolUseFailure" if block["id"] in failed else "PostToolUse")
    count = int((tmp_path / "turn-count").read_text())
    assert count == 5 and count >= stream[-1]["num_turns"]
    assert context(proc).startswith("Turn 5 of")


# ── Through the dispatcher ──────────────────────────────────────────────────

def hook_lines(*events):
    return "".join(json.dumps({"hook_event_name": e}) + "\n" for e in events)


@pytest.fixture
def d(tmp_path):
    dispatcher = Dispatcher(tmp_path)
    dispatcher.add_story(STORY, "Ready to implement")
    dispatcher.add_pr(PR, STORY)
    return dispatcher


def test_an_implement_session_gets_a_settings_file_that_runs_the_hook_with_the_runs_limit(d):
    (d.mock / "claude_hook_input").write_text(hook_lines("PostToolUse", "PostToolUseFailure"))
    d.claude_stream(INIT, result())

    proc = d.run_issue(STORY, env={"AGENT_MAX_TURNS": "110"})

    assert proc.returncode == 0, proc.stdout + proc.stderr
    call_ = d.claude_calls[0]
    assert call_["argv"][-2] == "--settings"
    hooks = json.loads(call_["settings"])["hooks"]
    assert set(hooks) == {"PostToolUse", "PostToolUseFailure"}
    command = hooks["PostToolUse"][0]["hooks"][0]["command"]
    assert hooks["PostToolUseFailure"][0]["hooks"][0]["command"] == command
    assert "turn-count-hook.sh 110 73 96 " in command
    lines = [json.loads(line)["hookSpecificOutput"]["additionalContext"] for line in call_["hook_out"].splitlines()]
    assert lines == ["Turn 1 of 110; hand-off at turn 73.", "Turn 2 of 110; hand-off at turn 73."]


def test_the_turn_hook_log_is_printed_to_stderr_after_the_session(d):
    (d.mock / "claude_hook_input").write_text("garbage\n" + hook_lines("PostToolUse"))
    d.claude_stream(INIT, result())

    proc = d.run_issue(STORY, env={"AGENT_MAX_TURNS": "60"})

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "[TURN HOOK] hook input is not JSON with a hook_event_name" in proc.stderr
