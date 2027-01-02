"""The short lane's rule, ``src/headless_pr_workflow/dispatcher/short_lane.py`` (issue #1221)."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from headless_pr_workflow.dispatcher import short_lane  # noqa: E402
from headless_pr_workflow.dispatcher.cli import main  # noqa: E402
from headless_pr_workflow.dispatcher.gateway import GatewayError  # noqa: E402


class Gateway:
    """Repository variables only; the failure stop is patched per test."""

    def __init__(self, **variables):
        self.variables = variables
        self.reads: list[str] = []

    def repo_variable(self, name):
        self.reads.append(name)
        value = self.variables.get(name)
        if isinstance(value, Exception):
            raise value
        return value


@pytest.fixture
def stop(monkeypatch):
    state = {"action": "continue", "message": "[FAILURE STOP] clear"}

    class Result:
        error = None

        @property
        def fields(self):
            return dict(state)

    monkeypatch.setattr(short_lane.failure_stop, "check", lambda gateway, **kw: Result())
    return state


PLAN = {"resume": [
    {"step": "merge", "command": "resume_in_merge_story", "number": 1, "args": ["11"]},
    {"step": "merge", "command": "resume_in_merge_story", "number": 2, "args": ["12"]},
    {"step": "finish", "command": "resume_finish_story", "number": 3, "args": []},
    {"step": "fix_round", "command": "resume_fix_round", "number": 4, "args": ["b"]},
    {"step": "review", "command": "resume_review_story", "number": 5, "args": ["15"]},
]}


def test_rows_are_the_merge_rows_then_the_finish_rows_in_the_plans_order():
    shuffled = {"resume": [PLAN["resume"][2], PLAN["resume"][3], PLAN["resume"][1], PLAN["resume"][0]]}
    assert [(r["command"], r["number"], r["pr"]) for r in short_lane.select_rows(shuffled)] == [
        ("resume_in_merge_story", 2, 12), ("resume_in_merge_story", 1, 11), ("resume_finish_story", 3, None)]
    assert [r["number"] for r in short_lane.select_rows(PLAN)] == [1, 2, 3]
    with pytest.raises(ValueError):
        short_lane.select_rows({"in_flight": []})


@pytest.mark.parametrize("lane, pause, action, reason", [
    (None, "true", "continue", "on"),                      # a missing DISPATCHER_SHORT_LANE means on
    ("true", "true", "continue", "on"),
    ("false", "true", "continue", "variable-false"),
    (" FALSE ", "true", "continue", "variable-false"),
    (GatewayError("read", "HTTP 403"), "true", "continue", "variable-unreadable"),
    (None, GatewayError("read", "HTTP 500"), "continue", "variable-unreadable"),
    (None, "false", "continue", "paused"),
    (None, None, "continue", "paused"),                    # a missing pause switch pauses
    (None, "true", "stop", "failure-stop"),
    (None, "true", "fail", "failure-stop"),                # unreadable markers: fail closed
    (None, "true", None, "failure-stop"),
])
def test_the_enabled_decision_for_each_variable_state_and_check(lane, pause, action, reason):
    answer = short_lane.decide_enabled(lane, pause, action)
    assert answer["reason"] == reason
    assert answer["enabled"] is (reason == "on")
    assert reason in short_lane.REASONS


def test_read_enabled_reads_live_and_names_the_pr(stop):
    gateway = Gateway(DISPATCHER_ENABLED="true")
    result = short_lane.read_enabled(gateway, row={"command": "resume_in_merge_story", "number": 1, "args": ["11"]})
    assert result.exit_code == 0 and result.fields["enabled"] is True
    assert result.fields["line"] == "[SHORT LANE] PR #11: on; running resume_in_merge_story for #1"
    assert gateway.reads == ["DISPATCHER_SHORT_LANE", "DISPATCHER_ENABLED"]

    stop.update(action="stop", message="[FAILURE STOP] holds: 3 failed sessions")
    result = short_lane.read_enabled(gateway, row={"command": "resume_finish_story", "number": 3, "args": []})
    assert result.exit_code == 1
    assert result.fields["line"] == ("[SHORT LANE] merging nothing: failure-stop: [FAILURE STOP] holds: 3 failed "
                                     "sessions")


def test_read_enabled_does_not_read_the_failure_stop_when_a_variable_refuses(monkeypatch):
    monkeypatch.setattr(short_lane.failure_stop, "check", lambda *a, **k: pytest.fail("read the failure stop"))
    off = short_lane.read_enabled(Gateway(DISPATCHER_SHORT_LANE="false", DISPATCHER_ENABLED="true"))
    assert off.fields["reason"] == "variable-false"
    unreadable = short_lane.read_enabled(Gateway(DISPATCHER_SHORT_LANE=GatewayError("read", "HTTP 403")))
    assert unreadable.fields["reason"] == "variable-unreadable" and "HTTP 403" in unreadable.fields["line"]


def test_the_line_format():
    assert short_lane.line("merged  it", 7) == "[SHORT LANE] PR #7: merged it"
    assert short_lane.line("the lane has ended") == "[SHORT LANE] the lane has ended"


def test_pass_output_lines_are_marked_and_name_the_pr_of_their_row():
    lines = []
    short_lane.format_pass_output(["Checking for resumable work...\n", "\n", "[SHORT LANE] PR #11: on; running x\n",
                                   "[RESUME] #1: /merge PR #11\n"], lines.append)
    assert lines == ["[SHORT LANE] Checking for resumable work...", "[SHORT LANE] PR #11: on; running x",
                     "[SHORT LANE] PR #11: [RESUME] #1: /merge PR #11"]


def test_interval_and_stop_settings():
    assert short_lane.interval_seconds({}) == (180, "")
    assert short_lane.interval_seconds({"SHORT_LANE_INTERVAL_SECONDS": "30"}) == (30, "")
    seconds, warning = short_lane.interval_seconds({"SHORT_LANE_INTERVAL_SECONDS": "0"})
    assert seconds == 180 and warning.startswith("[SHORT LANE] SHORT_LANE_INTERVAL_SECONDS '0'")
    assert short_lane.stop_seconds({}) == 900 and short_lane.stop_seconds({"SHORT_LANE_STOP_SECONDS": "5"}) == 5
    assert short_lane.log_path({"RUNNER_TEMP": "/t", "GITHUB_RUN_ID": "42"}) == Path("/t/short-lane/42.log")


def run_lane(tmp_path, gateway, passes, stop_after=None):
    stop_file = tmp_path / "stop"
    calls = []

    def runner(bash, invoke, repo, env, emit):
        calls.append(invoke)
        assert "DISPATCH_HPW_PIN_DIR" in env  # removed by run_pass, which the fake replaces
        emit(f"pass {len(calls)}")
        if stop_after and len(calls) >= stop_after:
            stop_file.write_text("stop")
        return passes.pop(0) if passes else 0

    out = io.StringIO()
    env = {"RUNNER_TEMP": tmp_path.as_posix(), "GITHUB_RUN_ID": "9", "SHORT_LANE_INTERVAL_SECONDS": "1",
           "DISPATCH_HPW_PIN_DIR": "/pin"}
    rc = short_lane.run_lane(gateway, "o/r", stop_file.as_posix(), "/start/scripts/dispatcher-invoke.sh", "bash",
                             env=env, out=out, sleep=lambda s: None, pass_runner=runner)
    return rc, calls, out.getvalue().splitlines(), stop_file


def test_the_lane_runs_passes_until_the_stop_file_and_then_ends(tmp_path, stop, monkeypatch):
    monkeypatch.setattr(short_lane.time, "monotonic", iter(range(0, 10_000, 2)).__next__)
    rc, calls, out, stop_file = run_lane(tmp_path, Gateway(DISPATCHER_ENABLED="true"), [0, 0], stop_after=2)
    assert rc == 0 and calls == ["/start/scripts/dispatcher-invoke.sh"] * 2
    assert out == ["pass 1", "pass 2", "[SHORT LANE] the lane has ended"]  # run_pass marks a real pass
    assert (tmp_path / "short-lane" / "9.log").read_text().splitlines() == out
    assert Path(stop_file.as_posix() + ".done").exists()


def test_the_lane_ends_when_the_variable_is_false_and_skips_a_pass_while_paused(tmp_path, stop, monkeypatch):
    monkeypatch.setattr(short_lane.time, "monotonic", iter(range(0, 10_000, 2)).__next__)
    gateway = Gateway()
    reads = iter([None, "false"])  # the first pass finds the lane on and paused, the second the lane off
    gateway.repo_variable = lambda name: (next(reads) if name == "DISPATCHER_SHORT_LANE" else "false")
    rc, calls, out, _ = run_lane(tmp_path, gateway, [])
    assert rc == 0 and calls == []
    assert out[0].startswith("[SHORT LANE] no pass: paused: the pause switch is on")
    assert out[1:] == ["[SHORT LANE] no pass: variable-false: DISPATCHER_SHORT_LANE is false",
                       "[SHORT LANE] the lane ends: DISPATCHER_SHORT_LANE is false", "[SHORT LANE] the lane has ended"]


def test_a_failed_pass_is_named_and_the_lane_exits_1(tmp_path, stop, monkeypatch):
    monkeypatch.setattr(short_lane.time, "monotonic", iter(range(0, 10_000, 2)).__next__)
    rc, _, out, _ = run_lane(tmp_path, Gateway(DISPATCHER_ENABLED="true"), [3], stop_after=1)
    assert rc == 1
    assert "[SHORT LANE] the pass exited 3; the next pass or the next run decides again" in out


def test_run_pass_keeps_the_runs_own_files_out_of_the_pass(tmp_path):
    script = tmp_path / "invoke.sh"
    script.write_text('echo "pin=${DISPATCH_HPW_PIN_DIR:-unset} args=$*"\necho oops >&2\nexit 4\n')
    lines = []
    rc = short_lane.run_pass("bash", script.as_posix(), "o/r", {"PATH": "/usr/bin:/bin", "DISPATCH_HPW_PIN_DIR": "/p",
                                                                  "DISPATCH_REGISTER_FAILURES_FILE": "/f"}, lines.append)
    assert rc == 4
    assert lines == ["[SHORT LANE] pin=unset args=--repo o/r --short-lane-pass", "[SHORT LANE] oops"]


def test_stop_waits_for_the_done_file_and_reports_a_lane_past_its_bound(tmp_path, monkeypatch):
    stop_file = tmp_path / "lane"
    Path(stop_file.as_posix() + ".done").write_text("done")
    assert short_lane.stop_lane(stop_file.as_posix(), None, env={}) == 0
    assert not stop_file.exists()

    monkeypatch.setattr(short_lane, "_alive", lambda pid: True)
    out = io.StringIO()
    assert short_lane.stop_lane(stop_file.as_posix(), 123, env={"SHORT_LANE_STOP_SECONDS": "0"}, out=out) == 1
    assert out.getvalue().startswith("[SHORT LANE] the lane is still running after 0s")
    assert stop_file.exists()  # the lane still sees its stop file


def test_the_cli_rows_and_line_operations(monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(PLAN)))
    assert main(["short-lane", "rows", "--repo", "o/r"]) == 0
    assert [r["number"] for r in json.loads(capsys.readouterr().out)["rows"]] == [1, 2, 3]
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
    assert main(["short-lane", "rows", "--repo", "o/r"]) == 3
    assert json.loads(capsys.readouterr().out)["result"] == "unreadable"
    assert main(["short-lane", "line", "--repo", "o/r", "--pr", "4", "--text", "waited"]) == 0
    assert json.loads(capsys.readouterr().out)["line"] == "[SHORT LANE] PR #4: waited"


def test_the_cli_enabled_operation_prints_the_line(stop, capsys):
    gateway = Gateway(DISPATCHER_ENABLED="false")
    rc = main(["short-lane", "enabled", "--repo", "o/r", "--line", "--row",
               json.dumps({"command": "resume_in_merge_story", "number": 1, "args": ["11"]})],
              gateway_factory=lambda repo: gateway)
    assert rc == 1
    assert capsys.readouterr().out.startswith("[SHORT LANE] PR #11: merging nothing: paused")
