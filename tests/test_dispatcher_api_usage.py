"""The `[API USAGE]` line (issue #661): the gateway counts its `gh` calls, `api-usage` reports them."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from headless_pr_workflow.dispatcher.gateway import GatewayError, GhGateway

ROOT = Path(__file__).resolve().parents[1]
STEP = ROOT / "scripts" / "dispatcher-workflow-step.sh"
BASH = shutil.which("bash") or "bash"
LINE = re.compile(
    r"^\[API USAGE\] workflow=(?P<workflow>.*) event=(?P<event>\S+) job=(?P<job>\S+) calls=(?P<calls>\d+) "
    r"\(rest=(?P<rest>\d+) graphql=(?P<graphql>\d+)\) remaining=(?P<remaining>\S+) resets=(?P<resets>\S+)$"
)

# A Python stand-in for `gh`: answers rate_limit, fails `api fail`, else answers `{}`.
FAKE_GH = """\
import sys
args = sys.argv[1:]
if args[:2] == ["api", "rate_limit"]:
    sys.stdout.write('{"resources": {"core": {"remaining": 4210, "reset": 1764410400}}}')
elif args[:2] == ["api", "fail"]:
    sys.stderr.write("HTTP 500")
    sys.exit(1)
else:
    sys.stdout.write("{}")
"""


@pytest.fixture
def gateway(tmp_path):
    script = tmp_path / "fake_gh.py"
    script.write_text(FAKE_GH)
    return GhGateway("o/r", gh_command=(sys.executable, str(script)))


def drive(gateway):
    gateway._run("a", ["api", "repos/o/r/issues"])
    gateway._run("b", ["api", "graphql", "-f", "query=x"])
    with pytest.raises(GatewayError):
        gateway._run("c", ["api", "fail"])
    gateway._run("d", ["issue", "view", "1"])
    gateway._run("e", ["api", "graphql"])
    gateway.rate_limit_reset()


def test_the_gateway_counts_rest_and_graphql_calls_failures_included_and_not_rate_limit(gateway, tmp_path, monkeypatch):
    log = tmp_path / "calls.log"
    monkeypatch.setenv("HPW_API_CALL_LOG", str(log))
    drive(gateway)
    assert log.read_text().splitlines() == ["rest", "graphql", "rest", "rest", "graphql"]


def test_without_the_variable_nothing_is_written_and_calls_work(gateway, tmp_path, monkeypatch):
    monkeypatch.delenv("HPW_API_CALL_LOG", raising=False)
    monkeypatch.chdir(tmp_path)
    drive(gateway)
    assert list(tmp_path.glob("*.log")) == []


def test_an_unwritable_count_file_does_not_fail_a_call(gateway, tmp_path, monkeypatch):
    monkeypatch.setenv("HPW_API_CALL_LOG", str(tmp_path / "no-dir" / "calls.log"))
    assert gateway._run("a", ["api", "x"]) == "{}"


def run_step(tmp_path, *, call_log=None, rate_limit="ok"):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    if rate_limit == "ok":
        body = 'echo \'{"resources":{"core":{"remaining":4210,"reset":1764410400}}}\''
    else:
        body = "echo boom >&2; exit 1" if rate_limit == "fail" else "echo 'not json'"
    gh.write_text(f"#!/usr/bin/env bash\n{body}\n", newline="\n")
    gh.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "GITHUB_WORKFLOW": "Board status",
           "GITHUB_EVENT_NAME": "issues", "GITHUB_JOB": "write"}
    env.pop("HPW_API_CALL_LOG", None)
    if call_log is not None:
        env["HPW_API_CALL_LOG"] = str(call_log)
    return subprocess.run([BASH, STEP.as_posix(), "api-usage"], env=env, capture_output=True, text=True)


def parse(result):
    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    lines = [line for line in result.stderr.splitlines() if line.startswith("[API USAGE]")]
    assert len(lines) == 1
    match = LINE.match(lines[0])
    assert match, lines[0]
    return match.groupdict()


def test_the_step_reports_the_counted_calls_through_a_real_gateway_run(gateway, tmp_path, monkeypatch):
    log = tmp_path / "calls.log"
    monkeypatch.setenv("HPW_API_CALL_LOG", str(log))
    drive(gateway)
    line = parse(run_step(tmp_path, call_log=log))
    assert line == {"workflow": "Board status", "event": "issues", "job": "write", "calls": "5", "rest": "3",
                    "graphql": "2", "remaining": "4210", "resets": "2025-11-29T10:00:00Z"}


@pytest.mark.parametrize("rate_limit", ["fail", "garbage"])
def test_an_unreadable_rate_limit_is_unknown_and_exits_zero(tmp_path, rate_limit):
    log = tmp_path / "calls.log"
    log.write_text("rest\n")
    line = parse(run_step(tmp_path, call_log=log, rate_limit=rate_limit))
    assert (line["calls"], line["remaining"], line["resets"]) == ("1", "unknown", "unknown")


def test_a_missing_or_unset_or_empty_call_file_is_zero_calls(tmp_path):
    assert parse(run_step(tmp_path, call_log=tmp_path / "absent.log"))["calls"] == "0"
    assert parse(run_step(tmp_path))["calls"] == "0"
    empty = tmp_path / "empty.log"
    empty.write_text("")
    assert parse(run_step(tmp_path, call_log=empty))["calls"] == "0"


@pytest.mark.parametrize(
    ("path", "job"),
    [(".github/workflows/dispatcher.yml", "dispatch"), (".github/workflows/dispatcher.yml", "board-status"),
     (".github/workflows/board-status.yml", "board-status")],
)  # fmt: skip
def test_each_writing_job_ends_with_an_always_api_usage_step_and_sets_the_log(path, job):
    text = (ROOT / path).read_text()
    block = re.search(rf"^  {job}:\n(.*?)(?=^  \S|\Z)", text, re.S | re.M).group(1)
    assert re.search(r"^      HPW_API_CALL_LOG: \S+$", block, re.M)
    last = block.rstrip().split("      - name:")[-1]
    assert "if: always()" in last
    assert "dispatcher-workflow-step.sh api-usage" in last
