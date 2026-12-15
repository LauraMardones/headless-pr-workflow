"""Local Codex worker tests: the eligibility hook, the CLI contract and the documented protocol (issue #528,
AC 6 and AC 7).
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest

from headless_pr_workflow.dispatcher import cli, codex_worker

from tests.script_tools import find_bash, host_env, requires
from tests.test_codex_worker import (  # noqa: F401
    BRANCH, H1, H2, REPO, REPO_ROOT, T0, _env, _scheduler, claims, do_claim, gh, interrupted, settings,
)


# ── AC 6: the eligibility hook and the CLI contract ───────────────────────────


def gate_command(tmp_path: Path, code: int, stdout: str = "", sleep: float = 0) -> str:
    script = tmp_path / "gate.py"
    script.write_text(f"import sys, time\ntime.sleep({sleep})\nprint({stdout!r})\nsys.exit({code})\n", encoding="utf-8")
    return f'"{Path(sys.executable).as_posix()}" "{script.as_posix()}"'


@pytest.mark.parametrize("code, stdout, expected", [
    (0, "", (True, "eligible")),
    (1, '{"reason": "weekly-reserve"}', (False, "weekly-reserve")),
    (1, "no", (False, "ineligible")),
    (1, '{"reason": "has space"}', (False, "ineligible")),
    (2, "", (False, "eligibility-unreadable")),
])
def test_the_eligibility_hook_fails_closed(tmp_path, code, stdout, expected):
    assert codex_worker.command_gate(gate_command(tmp_path, code, stdout))(REPO, 5, "implement") == expected


@pytest.mark.parametrize("command", [None, "", "   ", "/no/such/gate-command", '"unbalanced'])
def test_a_missing_or_broken_hook_command_is_not_eligible(command):
    eligible, reason = codex_worker.command_gate(command)(REPO, 5, "implement")
    assert eligible is False and reason in ("eligibility-unconfigured", "eligibility-unreadable")


def test_the_hook_receives_the_item(tmp_path):
    script = tmp_path / "gate.py"
    out = tmp_path / "argv.json"
    script.write_text(f"import json, sys\nopen({str(out)!r}, 'w').write(json.dumps(sys.argv[1:]))\n", encoding="utf-8")
    codex_worker.command_gate(f'"{Path(sys.executable).as_posix()}" "{script.as_posix()}"')(REPO, 5, "implement")
    assert json.loads(out.read_text()) == ["--repo", REPO, "--issue", "5", "--command", "implement"]


def test_a_hook_that_does_not_answer_in_time_is_unreadable(tmp_path):
    command = gate_command(tmp_path, 0, sleep=5)
    assert codex_worker.command_gate(command, timeout=0.5)(REPO, 5, "implement") == (False, "eligibility-unreadable")


def run_cli(gh, settings, capsys, *argv):
    rc = cli.main(["codex-worker", *argv], gateway_factory=lambda repo: gh, settings=settings)
    out, _ = capsys.readouterr()
    lines = out.splitlines()
    assert len(lines) == 1, out
    return rc, json.loads(lines[0])


def test_the_cli_claims_with_the_configured_hook_and_prints_one_json_line(gh, settings, capsys, monkeypatch, tmp_path):
    gh.story(5)
    monkeypatch.setenv("CODEX_WORKER_ID", "po-laptop")
    monkeypatch.setenv("CODEX_WORKER_ELIGIBILITY_COMMAND", gate_command(tmp_path, 0))
    rc, out = run_cli(gh, settings, capsys, "claim", "--repo", REPO, "--run", "r1")
    assert rc == 0 and out["ok"] is True and out["block"] == "codex-worker" and out["result"] == "claimed"
    assert out["invocation"]["issue"] == 5 and out["owner"] == "po-laptop"
    rc, out = run_cli(gh, settings, capsys, "progress", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r1",
                      "--branch", BRANCH, "--head", H1, "--pr", "12")
    assert rc == 0 and out["result"] == "written"
    rc, out = run_cli(gh, settings, capsys, "finish", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r1",
                      "--result", "wait", "--reason", "usage-limit", "--until", "2026-11-13T18:00:00+01:00")
    assert rc == 0 and out["result"] == "written"
    [end] = [m for m in gh.marks(5) if m.action == "end"]
    assert end.fields["until"] == "2026-11-13T17:00:00Z"
    rc, out = run_cli(gh, settings, capsys, "status", "--repo", REPO)
    assert rc == 0 and out["items"][0]["ended"] == "wait"


def test_the_cli_without_a_hook_waits(gh, settings, capsys):
    gh.story(5)
    rc, out = run_cli(gh, settings, capsys, "claim", "--repo", REPO, "--owner", "pc")
    assert rc == 1 and out["result"] == "waiting" and out["skipped"][0]["reason"] == "eligibility-unconfigured"


@pytest.mark.parametrize("argv", [
    ["claim", "--repo", REPO],  # no owner
    ["claim", "--repo", REPO, "--owner", "has space"],
    ["claim", "--repo", "bad", "--owner", "pc"],
    ["progress", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--branch", "claude/issue-5-x", "--head", H1],
    ["progress", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--branch", "codex/issue-5-", "--head", H1],
    ["progress", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--branch", BRANCH, "--head", "main"],
    ["progress", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--branch", BRANCH, "--head", H1[:7]],
    ["finish", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--result", "done", "--head", H1[:7]],
    ["finish", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--result", "wait", "--reason", "x",
     "--head", H1[:12]],
    ["finish", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--result", "done"],
    ["finish", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--result", "wait"],
    ["finish", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--result", "wait", "--reason", "a b"],
    ["finish", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--result", "wait", "--reason", "x",
     "--until", "tomorrow"],
    ["finish", "--repo", REPO, "--issue", "5", "--attempt", "0", "--run", "r", "--result", "done", "--head", H1],
])
def test_invalid_arguments_exit_2_without_github_calls(gh, settings, capsys, argv):
    rc, out = run_cli(gh, settings, capsys, *argv)
    assert rc == 2 and out["result"] == "invalid" and out["block"] == "codex-worker" and gh.calls == []


def test_a_handed_off_head_in_another_spelling_still_stops_a_new_attempt(gh, settings, capsys):
    head = "ab" * 20
    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.branches[BRANCH] = head
    rc, out = run_cli(gh, settings, capsys, "finish", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r1",
                      "--result", "done", "--head", head.upper())
    assert rc == 0 and out["result"] == "written"
    [end] = [m for m in gh.marks(5) if m.action == "end"]
    assert end.fields["head"] == head
    later = do_claim(gh, settings, run="r2")
    assert later.fields["skipped"] == [{"issue": 5, "reason": "handed-off-on-head"}] and len(claims(gh)) == 1


def test_a_recorded_head_that_names_the_remote_head_another_way_is_not_diverged(gh, settings):
    interrupted(gh, progress=False)
    gh.add(5, codex_worker.dispatcher_marker(
        f"action=codex-progress issue=5 attempt=1 run=r1 pr=12 branch={BRANCH} head={H2[:7]}"))
    result = do_claim(gh, settings, run="r2", at=T0 + timedelta(hours=5))
    assert result.result == "claimed" and result.fields["invocation"]["resume"] == {"pr": 12, "branch": BRANCH,
                                                                                  "head": H2}


def test_an_invalid_lease_setting_exits_2(gh, settings, capsys, monkeypatch):
    monkeypatch.setenv("CODEX_WORKER_LEASE_MINUTES", "0")
    rc, out = run_cli(gh, settings, capsys, "status", "--repo", REPO)
    assert rc == 2 and "CODEX_WORKER_LEASE_MINUTES" in out["error"]


@requires("bash")
def test_the_scheduled_task_script_passes_through_to_hpw(tmp_path):
    fake = tmp_path / "hpw"
    fake.write_text('#!/usr/bin/env bash\necho "{\\"args\\": \\"$*\\"}"\nexit 3\n', encoding="utf-8", newline="\n")
    fake.chmod(0o755)
    env = {**host_env(), "HPW_BIN": str(fake)}
    script = str(REPO_ROOT / "scripts" / "codex-worker.sh")
    done = subprocess.run([find_bash(), script, "claim", "--repo", REPO], capture_output=True, text=True, env=env,
                          timeout=60)
    assert done.returncode == 3 and json.loads(done.stdout) == {"args": f"dispatcher codex-worker claim --repo {REPO}"}
    bad = subprocess.run([find_bash(), script, "merge", "--repo", REPO], capture_output=True, text=True, env=env,
                         timeout=60)
    assert bad.returncode == 2 and bad.stdout == ""


# ── AC 7: the documentation names the same protocol ───────────────────────────


def test_the_dispatcher_config_documents_the_worker_protocol():
    doc = (REPO_ROOT / "docs" / "DISPATCHER-CODEX-WORKER.md").read_text(encoding="utf-8") + "\n## "
    section = doc[doc.index("## Local Codex worker"):]
    section = section[:section.index("\n## ", 3)]
    for word in ("codex-claim", "codex-progress", "codex-renew", "codex-end", "codex-wait", "CODEX_WORKER_ID", "CODEX_WORKER_RUN_ID",
                 "CODEX_WORKER_ELIGIBILITY_COMMAND", "CODEX_WORKER_LEASE_MINUTES", "CODEX_WORKER_RETRY_MINUTES",
                 "scripts/codex-worker.sh claim", "interrupted", "usage-limit", "eligibility-unconfigured",
                 "lowest comment id", "OPENAI_API_KEY", codex_worker.CONTINUE_STATUS, "scheduler.codex_queue"):
        assert word in section, word
    for reason in ("head-diverged", "branch-missing", "pr-closed", "pr-missing", "pr-branch-mismatch", "foreign-pr",
                   "ambiguous-branch", "ambiguous-pr", "conflicting-claim", "retry-later", "handed-off-on-head",
                   "lease-held", "not-queued"):
        assert f"`{reason}`" in section, reason
    assert f"{codex_worker.DEFAULT_LEASE_MINUTES}" in section and f"{codex_worker.DEFAULT_RETRY_MINUTES}" in section
