"""Claude sessions run Claude Code on the subscription token (issue #314, ADR-012).
"""

# Drives the real ``scripts/dispatcher-invoke.sh`` end to end with the fakes in
# ``tests/dispatcher_fakes.py``: the fake ``claude`` on ``CLAUDE_BIN`` keeps the
# argv, stdin and environment of every call, and its stream-json output can be
# replaced per test. The allowance script is stubbed to ``start``.

from __future__ import annotations

import itertools
import json
import os
import signal
import subprocess
import time

import pytest

from tests.dispatcher_fakes import BASH, INVOKE, REPO_ROOT, Dispatcher, needs_tools

pytestmark = needs_tools

STORY = 500
PR = 900
HEAD = "a" * 40
NEW_HEAD = "b" * 40
TIERS = {"claude-code-haiku": "haiku", "claude-code-sonnet": "sonnet", "claude-code-opus": "opus"}

INIT = {"type": "system", "subtype": "init", "apiKeySource": "none", "model": "fake"}


def result(subtype="success", is_error=False, text="done", **extra):
    return {"type": "result", "subtype": subtype, "is_error": is_error, "num_turns": 4,
            "duration_ms": 12400, "result": text,
            "usage": {"input_tokens": 10, "cache_creation_input_tokens": 100,
                      "cache_read_input_tokens": 1000, "output_tokens": 7}, **extra}


_message_ids = itertools.count(1)


def tool_use(name, tool_input):
    """One assistant message (its own id, so its own turn) with a text block and one tool call."""
    return {"type": "assistant", "message": {"id": f"msg_{next(_message_ids)}", "content": [
        {"type": "text", "text": "working"},
        {"type": "tool_use", "id": "t", "name": name, "input": tool_input}]}}


def expected_argv(alias: str) -> list[str]:
    return ["-p", "--output-format", "stream-json", "--verbose",
            "--permission-mode", "bypassPermissions", "--strict-mcp-config",
            "--model", alias, "--max-turns", "61"]  # AGENT_MAX_TURNS=61 in the fakes


def base_argv(call) -> list[str]:
    """The argv of a call without the ``--settings <file>`` pair an /implement session gets (#1059)."""
    argv = list(call["argv"])
    if "--settings" in argv:
        i = argv.index("--settings")
        del argv[i:i + 2]
    return argv


@pytest.fixture
def d(tmp_path):
    """A Claude-tier story ready for implementation, with its PR already open."""
    dispatcher = Dispatcher(tmp_path)
    dispatcher.add_story(STORY, "Ready to implement")
    dispatcher.add_pr(PR, STORY)
    return dispatcher


def assert_failed_closed(d: Dispatcher, proc) -> None:
    """A failed /implement: blocker posted, no hand-off, no board write after E1's own."""
    assert proc.returncode != 0
    assert d.sessions == [f"implement {STORY}"]
    assert d.board_writes == []
    blockers = d.posted(STORY)
    assert len(blockers) == 1 and "## Blocked Declaration" in blockers[0]
    assert "[HANDOFF]" not in proc.stdout


# ── Starting a session (AC1–AC4) ────────────────────────────────────────────


@pytest.mark.parametrize("tier,alias", TIERS.items())
def test_session_starts_with_the_ac1_flags_and_the_tier_alias(tmp_path, tier, alias):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Ready to implement", executor=tier)
    d.add_pr(PR, STORY)

    proc = d.run_issue(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    calls = d.claude_calls
    assert len(calls) == 1
    assert base_argv(calls[0]) == expected_argv(alias)
    assert "--bare" not in calls[0]["argv"]
    assert d.session_providers == ["implement claude-code"]
    assert f"[HANDOFF] #{STORY}: handed to the Codex review loop" in proc.stdout


def test_prompt_on_stdin_is_the_substituted_command_file(d):
    proc = d.run_issue(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    raw = (REPO_ROOT / ".claude" / "commands" / "implement.md").read_bytes().decode("utf-8")
    raw = raw.replace("\r\n", "\n")  # a CRLF checkout on Windows
    # What `$(sed "s/\$ARGUMENTS/<n>/g" file)` gives: trailing newlines removed.
    # /implement ends with the turn-limit line (#808); AGENT_MAX_TURNS=61 in the fakes.
    assert d.claude_calls[0]["stdin"] == (
        raw.replace("$ARGUMENTS", str(STORY)).rstrip("\n")
        + "\n\nSession turn limit: 61; stop starting new work at turn 40.")


def test_review_of_a_codex_story_runs_on_opus(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "In review", executor="codex")
    d.add_pr(PR, STORY)

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.session_providers == ["review claude-code"]
    calls = d.claude_calls
    assert len(calls) == 1
    assert calls[0]["argv"] == expected_argv("opus")
    assert calls[0]["stdin"].startswith(f"Review PR #{PR}")


def test_session_inherits_gh_token(d):
    proc = d.run_issue(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.claude_calls[0]["env"]["GH_TOKEN"] == "fake-token"


# ── Token and metered-key guard (AC6–AC9) ───────────────────────────────────


def test_token_with_stray_whitespace_reaches_claude_cleaned(d):
    proc = d.run_issue(STORY, env={"CLAUDE_CODE_OAUTH_TOKEN": " sk-oat-SECRET-123 \t\r\n"})

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.claude_calls[0]["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == "sk-oat-SECRET-123"
    assert "sk-oat-SECRET-123" not in proc.stdout + proc.stderr


@pytest.mark.parametrize("token", ["", " \t\r\n "])
def test_missing_token_fails_before_claude_starts(d, token):
    proc = d.run_issue(STORY, env={"CLAUDE_CODE_OAUTH_TOKEN": token})

    assert proc.returncode != 0
    assert "Error: Secret 'CLAUDE_CODE_OAUTH_TOKEN' is not set in the environment." in proc.stderr
    assert d.claude_calls == []
    assert d.sessions == []
    assert len(d.posted(STORY)) == 1  # the mid-cycle blocker


def test_anthropic_variables_are_scrubbed_from_the_session(d):
    proc = d.run_issue(STORY, env={"ANTHROPIC_" + "API_KEY": "sk-ant-api-METERED",
                                   "ANTHROPIC_AUTH_TOKEN": "other", "ANTHROPIC_BASE_URL": "https://proxy.test"})

    assert proc.returncode == 0, proc.stdout + proc.stderr
    env = d.claude_calls[0]["env"]
    assert [k for k in env if k.startswith("ANTHROPIC_")] == []
    assert env["CLAUDE_CODE_OAUTH_TOKEN"] == "fake-subscription-token"


KEY_SENTINEL = "-----BEGIN-PRIVATE-KEY-SENTINEL-666-----"
BOARD_SENTINEL = "ghp_BOARD_TOKEN_SENTINEL_666"


def _everything_the_run_wrote(d, proc) -> str:
    """The run's stdout and stderr plus the text of every file it left in the sandbox."""

    text = [proc.stdout, proc.stderr]
    for path in d.tmp.rglob("*"):
        if path.is_file() and path.stat().st_size < 5_000_000:
            text.append(path.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(text)


@pytest.mark.parametrize("claude_ends", ["success", "failure"])
def test_666_the_app_key_and_the_board_token_never_reach_a_session_or_a_log(d, claude_ends):
    # AC 5 (issue #666, F3.5): APP_PRIVATE_KEY and the board-only PROJECT_TOKEN variable are in no session
    # environment and no log line, whether the session succeeds or fails.
    if claude_ends == "failure":
        d.claude_stream(INIT, result(subtype="error_during_execution", is_error=True, text="boom"))
    proc = d.run_issue(STORY, env={"APP_PRIVATE_KEY": KEY_SENTINEL, "HPW_BOARD_TOKEN": BOARD_SENTINEL})

    assert d.claude_calls, proc.stdout + proc.stderr
    for call in d.claude_calls:
        assert "APP_PRIVATE_KEY" not in call["env"] and "HPW_BOARD_TOKEN" not in call["env"]
        assert KEY_SENTINEL not in "".join(call["env"].values())
        assert BOARD_SENTINEL not in "".join(call["env"].values())
    seen = _everything_the_run_wrote(d, proc)
    assert KEY_SENTINEL not in seen and BOARD_SENTINEL not in seen
    assert "APP_PRIVATE_KEY=" not in seen


def test_723_the_run_pin_directory_never_reaches_a_session(d):
    # AC 1-3 (issue #723): an inherited DISPATCH_HPW_PIN_DIR is not in the session or probe environment, so
    # a dispatcher test run inside the session has no pin directory to remove. (The run itself removes its own
    # inherited directory at exit, so the directory's survival is not asserted here.)
    pin = d.tmp / "inherited-pin"
    (pin / "scripts").mkdir(parents=True)
    hpw = pin / "scripts" / "hpw"
    hpw.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    hpw.chmod(0o755)

    proc = d.run_issue(STORY, env={"DISPATCH_HPW_PIN_DIR": str(pin)})

    assert d.claude_calls, proc.stdout + proc.stderr
    for call in d.claude_calls:
        assert "DISPATCH_HPW_PIN_DIR" not in call["env"]


def test_666_the_session_scrub_names_both_denied_variables():
    text = (REPO_ROOT / "scripts" / "lib" / "claude-session.sh").read_text(encoding="utf-8")
    assert ("CLAUDE_SESSION_DENIED_VARS=(APP_PRIVATE_KEY HPW_BOARD_TOKEN DISPATCH_HPW_PIN_DIR DISPATCH_CHECKOUT_ROOT "
            "DISPATCHER_STATE_DIR USAGE_LIMIT_STATE_DIR ALLOWANCE_STATE_DIR)") in text
    allowance = (REPO_ROOT / "scripts" / "dispatcher-allowance.sh").read_text(encoding="utf-8")
    assert "claude_scrubbed_exec" in allowance  # the allowance probe runs through the same scrub


@pytest.mark.parametrize("source", ["ANTHROPIC_" + "API_KEY", "apiKeyHelper", None])
def test_api_key_source_other_than_none_fails_closed(d, source):
    init = dict(INIT, apiKeySource=source) if source else {k: v for k, v in INIT.items() if k != "apiKeySource"}
    d.claude_stream(init, result())

    proc = d.run_issue(STORY)

    assert_failed_closed(d, proc)
    shown = source if source else "missing"
    assert f"[SESSION ERROR] apiKeySource={shown}; only the subscription token may be used" in proc.stderr


@pytest.mark.parametrize("events,exit_code", [
    ([INIT, result("error_during_execution", True, "API Error: 401 OAuth access token is invalid")], 1),
    ([INIT, result("error_during_execution", True, "failed", api_error_status=401)], 1),
])
def test_rejected_token_fails_closed_with_the_setup_token_hint(d, events, exit_code):
    d.claude_stream(*events, exit_code=exit_code)

    proc = d.run_issue(STORY)

    assert_failed_closed(d, proc)
    assert ("the subscription token was rejected (401). Run 'claude setup-token' again and save the "
            "CLAUDE_CODE_OAUTH_TOKEN secret with nothing before or after the token") in proc.stderr


def test_token_never_appears_in_the_log(d):
    token = "sk-oat-VISIBLE-ONLY-TO-CLAUDE"
    d.claude_stream(INIT, tool_use("Bash", {"command": f"echo {token}"}), result(text=f"used {token}"))

    proc = d.run_issue(STORY, env={"CLAUDE_CODE_OAUTH_TOKEN": token})

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert token not in proc.stdout + proc.stderr
    assert "[turn 1/61] Bash: echo [redacted]" in proc.stderr


# ── Result handling (AC10–AC12) ─────────────────────────────────────────────


def test_success_returns_zero_with_the_result_text(d):
    d.claude_stream(INIT, result(text="IMPLEMENTED-AND-HANDED-OFF"))

    proc = d.run_issue(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "IMPLEMENTED-AND-HANDED-OFF" in proc.stdout
    assert f"✓ /implement completed for #{STORY}" in proc.stdout
    assert d.board_writes == []


@pytest.mark.parametrize("events,exit_code,reason", [
    ([INIT, result()], 1, "Claude Code exited with code 1"),
    ([INIT, tool_use("Bash", {"command": "ls"})], 0, "the stream has no result message"),
    ([INIT, result("error_max_turns", False, None)], 0, "result subtype error_max_turns, is_error false"),
    ([INIT, result("success", True)], 0, "result subtype success, is_error true"),
    (["not json", INIT, result("error_during_execution", True)], 0, "subtype error_during_execution"),
])
def test_unsuccessful_session_fails_closed(d, events, exit_code, reason):
    d.claude_stream(*events, exit_code=exit_code)

    proc = d.run_issue(STORY)

    assert_failed_closed(d, proc)
    assert "[SESSION ERROR]" in proc.stderr and reason in proc.stderr


def test_rate_limit_is_a_pause_with_its_own_line(d):
    d.claude_stream(INIT, result("error_during_execution", True, "limit reached", error="rate_limit"), exit_code=1)

    proc = d.run_issue(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"[SESSION RATE LIMIT] /implement #{STORY} stopped at a provider usage limit; resets unknown" in proc.stderr
    assert "#316" not in proc.stderr
    assert d.posted(STORY)[0].startswith("## Paused at a provider usage limit")


# ── Configurable turn limit (#808) ──────────────────────────────────────────

BOUNDS_LINE = "[SESSION BOUNDS] AGENT_MAX_TURNS '{}' is not a whole number from 60 to 150; using 60"


@pytest.mark.parametrize("value,limit,handoff", [
    ("110", 110, 73), ("150", 150, 100), ("60", 60, 40), ("", 60, 40)])
def test_808_valid_or_empty_limit_reaches_max_turns_prompt_and_start_line(d, value, limit, handoff):
    proc = d.run_issue(STORY, env={"AGENT_MAX_TURNS": value})

    assert proc.returncode == 0, proc.stdout + proc.stderr
    call = d.claude_calls[0]
    assert base_argv(call)[-2:] == ["--max-turns", str(limit)]
    assert f"at most {limit} turns (hand-off at {handoff}) and " in proc.stderr
    assert call["stdin"].endswith(
        f"Session turn limit: {limit}; stop starting new work at turn {handoff}.")
    assert "[SESSION BOUNDS]" not in proc.stderr


@pytest.mark.parametrize("value", ["151", "59", "abc", "60.5", "-1"])
def test_808_invalid_limit_falls_back_to_60_with_one_log_line(d, value):
    proc = d.run_issue(STORY, env={"AGENT_MAX_TURNS": value})

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert base_argv(d.claude_calls[0])[-2:] == ["--max-turns", "60"]
    assert proc.stderr.count("[SESSION BOUNDS]") == 1
    assert BOUNDS_LINE.format(value) in proc.stderr
    assert "at most 60 turns (hand-off at 40) and " in proc.stderr


def test_808_logged_value_is_cut_to_40_characters_without_control_characters(d):
    proc = d.run_issue(STORY, env={"AGENT_MAX_TURNS": "x\x1b[31m" + "y" * 60})

    assert BOUNDS_LINE.format("x[31m" + "y" * 35) in proc.stderr
    assert "\x1b" not in proc.stderr


def test_808_review_prompt_carries_no_turn_limit_line(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "In review", executor="codex")
    d.add_pr(PR, STORY)

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "Session turn limit" not in d.claude_calls[0]["stdin"]


def test_808_workflow_passes_the_repository_variable_to_the_invoke_step():
    text = (REPO_ROOT / ".github" / "workflows" / "dispatcher.yml").read_text(encoding="utf-8")
    step = text.split("- name: Run dispatcher invoke", 1)[1].split("\n      - name:", 1)[0]

    assert "AGENT_MAX_TURNS: ${{ vars.AGENT_MAX_TURNS }}" in step


# ── Wall clock (AC5) ────────────────────────────────────────────────────────


def test_session_past_the_wall_clock_is_stopped(d):
    d.claude_sleeps(180)

    started = time.monotonic()
    # The budget counts from the job start, so the pre-flight uses it too. 60 s
    # clears a pre-flight of about 30 s on Windows under `-n 4` (#428).
    proc = d.run_issue(STORY, env={"AGENT_MAX_WALLCLOCK_SECONDS": "60"})

    assert "not started: no time left" not in proc.stderr, (
        "the pre-flight used the whole wall-clock budget, so the session never started; "
        "raise AGENT_MAX_WALLCLOCK_SECONDS in this test\n" + proc.stderr)
    assert d.claude_calls, "the fake Claude Code session was never started\n" + proc.stderr
    assert time.monotonic() - started < 150
    assert_failed_closed(d, proc)
    assert "stopped by the wall-clock bound" in proc.stderr


def test_no_time_left_does_not_start_claude(d):
    proc = d.run_issue(STORY, env={"DISPATCH_JOB_START_TS": str(int(time.time()) - 1000),
                                   "AGENT_MAX_WALLCLOCK_SECONDS": "600"})

    assert proc.returncode != 0
    assert d.claude_calls == []
    assert "not started: no time left of AGENT_MAX_WALLCLOCK_SECONDS" in proc.stderr
    assert len(d.posted(STORY)) == 1


# ── Log (AC13) ──────────────────────────────────────────────────────────────


def test_log_has_one_line_per_tool_call_and_the_summary(d):
    d.claude_stream(
        INIT,
        tool_use("Bash", {"command": "git status"}),
        tool_use("Read", {"file_path": "README.md"}),
        tool_use("Bash", {"command": "x" * 300 + "\nsecond line"}),
        result(),
    )

    proc = d.run_issue(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    tool_lines = [line for line in proc.stderr.splitlines() if line.startswith("[turn ")]
    assert tool_lines == [
        "[turn 1/61] Bash: git status",
        '[turn 2/61] Read: {"file_path":"README.md"}',
        "[turn 3/61] Bash: " + "x" * 200,
    ]
    assert (f"[SESSION] /implement #{STORY} on sonnet: success, 4 turns, 12 s, apiKeySource none, "
            "input 1110 / output 7 tokens") in proc.stderr
    assert '"subtype": "init"' not in proc.stderr and '"subtype":"init"' not in proc.stderr


def test_stream_file_is_removed(d, tmp_path):
    proc = d.run_issue(STORY, env={"TMPDIR": tmp_path.as_posix()})

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert list(tmp_path.rglob("stream.jsonl")) == []


# ── Dry run (AC18) ──────────────────────────────────────────────────────────


def test_dry_run_names_claude_code_and_starts_nothing(d):
    proc = d.run_issue(STORY, "--dry-run")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"[DRY RUN] Would start Claude Code (sonnet) on the subscription for /implement {STORY}" in proc.stdout
    assert d.claude_calls == []


# ── Resume pass (#293) ──────────────────────────────────────────────────────


def test_resume_pass_sessions_run_on_claude_code(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)
    d.add_story(600, "Mergeable")
    d.add_pr(960, 600)
    d.on_session("implement", f"""
jq 'map(if .number == {PR} then .head.sha = "{NEW_HEAD}" else . end)' "$MOCK_DIR/pulls.json" > "$MOCK_DIR/p.tmp" && mv "$MOCK_DIR/p.tmp" "$MOCK_DIR/pulls.json"
jq '. + {{"ITEM_{STORY}": "In review"}}' "$MOCK_DIR/state.json" > "$MOCK_DIR/s.tmp" && mv "$MOCK_DIR/s.tmp" "$MOCK_DIR/state.json"
""")

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.session_providers == ["implement claude-code"]  # /merge and /cleanup start no session (#264)
    assert d.phases == ["merge 960", "cleanup 600"]
    assert [base_argv(call) for call in d.claude_calls] == [expected_argv("sonnet")]


# ── Live tool lines (#717) ──────────────────────────────────────────────────


def message(msg_id, *calls):
    return {"type": "assistant", "message": {"id": msg_id, "content": [
        {"type": "tool_use", "id": f"t{i}", "name": name, "input": tool_input}
        for i, (name, tool_input) in enumerate(calls)]}}


def test_717_tool_line_arrives_while_the_session_still_runs(d):
    d.claude_stream(INIT, message("m1", ("Bash", {"command": "pytest -q"})), result())
    d.claude_holds()
    proc = subprocess.Popen([BASH, INVOKE.as_posix(), "--repo", "o/r", "--issue", str(STORY)],
                            env=d.run_env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", start_new_session=True)
    seen = []
    try:
        deadline = time.monotonic() + 120
        for line in proc.stderr:
            seen.append(line)
            if line.startswith("[turn 1/61] Bash: pytest -q"):
                break
            assert time.monotonic() < deadline, "".join(seen)
        else:
            pytest.fail("the live line never came\n" + "".join(seen))
        assert proc.poll() is None, "the line came only after the session ended"
        d.claude_release()
        rest = proc.stderr.read()
        proc.wait(timeout=120)
    finally:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGKILL)
    assert proc.returncode == 0
    assert "[turn 1/61]" not in rest, "the tool line was printed twice"
    assert "[SESSION] " in rest


def test_717_two_calls_of_one_message_share_a_turn_number(d):
    d.claude_stream(
        INIT,
        message("m1", ("Bash", {"command": "a"}), ("Read", {"file_path": "f"})),
        message("m1", ("Bash", {"command": "same message again"})),
        message("m2", ("Bash", {"command": "b"})),
        result())

    proc = d.run_issue(STORY)

    assert [line for line in proc.stderr.splitlines() if line.startswith("[turn ")] == [
        "[turn 1/61] Bash: a", '[turn 1/61] Read: {"file_path":"f"}',
        "[turn 1/61] Bash: same message again", "[turn 2/61] Bash: b"]


@pytest.mark.parametrize("events,exit_code", [
    ([INIT, result("error_max_turns", True)], 0),
    ([INIT, {"type": "result", "subtype": "error_during_execution", "is_error": True}], 1),
])
def test_717_each_tool_line_is_printed_once_when_the_session_fails(d, events, exit_code):
    d.claude_stream(INIT, message("m1", ("Bash", {"command": "once"})), *events[1:], exit_code=exit_code)

    proc = d.run_issue(STORY)

    assert proc.returncode != 0
    assert proc.stderr.count("[turn 1/61] Bash: once") == 1
    assert "[SESSION ERROR]" in proc.stderr


def test_717_timeout_leaves_no_follower_and_prints_the_tool_line_once(d):
    d.claude_stream(INIT, message("m1", ("Bash", {"command": "before the stop"})))
    d.claude_sleeps(0)
    d.claude_holds()

    proc = d.run_issue(STORY, env={"AGENT_MAX_WALLCLOCK_SECONDS": "60"})

    assert proc.stderr.count("[turn 1/61] Bash: before the stop") == 1
    assert "stopped by the wall-clock bound" in proc.stderr


# ── The later limit and the run-log path line (issue #1237) ─────────────────

LIB = REPO_ROOT / "scripts" / "lib" / "claude-session.sh"


def lib(*args: str) -> subprocess.CompletedProcess:
    """Runs one function of ``scripts/lib/claude-session.sh`` with ``args``."""
    return subprocess.run([BASH, "-c", 'source "$0"; "$@"', str(LIB), *args],
                          capture_output=True, text=True, timeout=30)


@pytest.mark.parametrize(("limit", "handoff", "later"), [("60", "40", "52"), ("110", "73", "96"), ("150", "100", "131")])
def test_1237_the_settings_file_passes_the_later_limit_from_the_limit_argument(tmp_path, limit, handoff, later):
    (tmp_path / "turn-settings.json").write_text('{"later": 999}')  # a file already there never sets the value
    proc = lib("claude_turn_hook_args", str(tmp_path), "implement", limit, handoff)

    assert proc.returncode == 0 and proc.stdout == f"--settings {tmp_path}/turn-settings.json\n"
    command = json.loads((tmp_path / "turn-settings.json").read_text())["hooks"]["PostToolUse"][0]["hooks"][0]["command"]
    assert command.endswith(f"turn-count-hook.sh {limit} {handoff} {later} {tmp_path}")


def summary_call(next_value: str) -> dict:
    return tool_use("Bash", {"command": f"scripts/session-summary.sh --command implement --issue 1 --pr 2 --head abc "
                                        f"--checks x --blockers none --next {next_value} > /tmp/s.md"})


def work_dir(tmp_path, log_lines, *events):
    (tmp_path / "turn-hook.log").write_text("".join(f"[TURN HOOK] {line}\n" for line in log_lines))
    (tmp_path / "stream.jsonl").write_text("not json\n" + "".join(json.dumps(e) + "\n" for e in events))
    return str(tmp_path)


def test_1237_ac6_a_session_that_finishes_its_closing_steps_logs_the_closing_steps_path(tmp_path):
    work = work_dir(tmp_path, ["message sent at turn 73", "message sent at turn 74"],
                    INIT, summary_call("implementation"), tool_use("Bash", {"command": "git push"}),
                    summary_call("review"), result())
    proc = lib("claude_turn_hook_log", work)
    assert proc.returncode == 0
    assert proc.stdout.splitlines() == ["[TURN HOOK] message sent at turn 73", "[TURN HOOK] message sent at turn 74",
                                        "[TURN HOOK] path: closing-steps"]


def test_1237_ac6_a_session_that_hands_off_at_the_hand_off_point_logs_the_hand_off_path(tmp_path):
    work = work_dir(tmp_path, ["message sent at turn 73"], INIT, summary_call("implementation"), result())
    assert lib("claude_turn_hook_log", work).stdout.splitlines() == [
        "[TURN HOOK] message sent at turn 73", "[TURN HOOK] path: hand-off"]


def test_1237_ac6_a_session_that_reaches_the_later_limit_logs_its_turn_and_the_path(tmp_path):
    work = work_dir(tmp_path, ["message sent at turn 95", "later-limit message sent at turn 96"],
                    INIT, summary_call("implementation"), result())
    assert lib("claude_turn_hook_log", work).stdout.splitlines() == [
        "[TURN HOOK] message sent at turn 95", "[TURN HOOK] later-limit message sent at turn 96",
        "[TURN HOOK] path: hand-off"]


def test_1237_ac6_no_generated_handoff_is_the_unknown_path_and_no_hand_off_point_no_path_line(tmp_path):
    work = work_dir(tmp_path, ["message sent at turn 73"], INIT, tool_use("Bash", {"command": "echo --next review"}))
    assert lib("claude_turn_hook_log", work).stdout.splitlines()[-1] == "[TURN HOOK] path: unknown"
    work = work_dir(tmp_path, [], INIT, summary_call("review"))
    assert lib("claude_turn_hook_log", work).stdout == ""


def test_1237_ac7_no_readable_stream_is_a_failure_line_and_the_unknown_path(tmp_path):
    (tmp_path / "turn-hook.log").write_text("[TURN HOOK] message sent at turn 73\n")
    proc = lib("claude_turn_hook_log", str(tmp_path))
    assert proc.returncode == 0
    assert proc.stdout.splitlines() == ["[TURN HOOK] message sent at turn 73",
                                        "[TURN HOOK] stream.jsonl unreadable; path unknown", "[TURN HOOK] path: unknown"]


def test_1237_ac7_a_hook_line_that_could_not_be_written_reaches_the_run_log(tmp_path):
    (tmp_path / "turn-hook.failed").write_text("[TURN HOOK] log not writable: message sent at turn 73\n")
    (tmp_path / "stream.jsonl").write_text(json.dumps(summary_call("review")) + "\n")
    proc = lib("claude_turn_hook_log", str(tmp_path))
    assert proc.returncode == 0
    assert proc.stdout.splitlines() == ["[TURN HOOK] log not writable: message sent at turn 73",
                                        "[TURN HOOK] path: closing-steps"]


def test_1237_ac6_the_dispatcher_prints_the_path_line_after_a_session_past_the_hand_off_point(d):
    (d.mock / "claude_hook_input").write_text((json.dumps({"hook_event_name": "PostToolUse"}) + "\n") * 41)
    d.claude_stream(INIT, summary_call("review"), result())

    proc = d.run_issue(STORY, env={"AGENT_MAX_TURNS": "60"})

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "[TURN HOOK] message sent at turn 40" in proc.stderr
    assert "[TURN HOOK] path: closing-steps" in proc.stderr
