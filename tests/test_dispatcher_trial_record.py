"""The normal-flow trial record (issue #811): `hpw dispatcher trial record` and its dispatcher call."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from headless_pr_workflow.dispatcher import cli, trial
from headless_pr_workflow.dispatcher.gateway import GatewayError
from headless_pr_workflow.dispatcher.write import Settings
from tests.dispatcher_fakes import BASH, REPO_ROOT, needs_tools
from tests.script_tools import windows_env

REPO = "owner/repo"
BOT = "hpw-bot"
STORY = 811
RUN_URL = "https://github.com/owner/repo/actions/runs/42"
ENV = {"DISPATCHER_ENABLED": "true", "DECISION_BLOCKER_PO_LOGIN": "po"}

GOOD_BODY = """Parent epic: #160 Epic
## Goal

x

## Dependencies

Hard depends on:

- #700

Soft depends on:

- #808

## Decisions

None.

## Technical Notes

Session fit: two modules and one test file fit 60 turns.
"""


class FakeGateway:
    def __init__(self, body: str = GOOD_BODY, *, states: dict[int, str] | None = None) -> None:
        self.bodies = {STORY: body}
        self.comments: dict[int, list[dict[str, Any]]] = {trial.TRIAL_EPIC: [], STORY: []}
        self.states = states if states is not None else {700: "closed"}
        self.posts: list[tuple[int, str]] = []
        self.fail_post = False
        self.fail_read = False
        self.events: list[str] | None = None

    def viewer_login(self) -> str:
        return BOT

    def list_comments(self, number: int) -> list[dict[str, Any]]:
        if self.fail_read:
            raise GatewayError(f"read comments of #{number}", "HTTP 502")
        return list(self.comments.setdefault(number, []))

    def post_comment(self, number: int, body: str) -> dict[str, Any]:
        if self.fail_post:
            raise GatewayError(f"post comment on #{number}", "HTTP 403")
        n = sum(len(c) for c in self.comments.values()) + 1
        comment = {"id": n, "user": {"login": BOT, "type": "Bot"}, "body": body,
                   "created_at": f"2026-12-08T10:00:{n:02d}Z", "html_url": f"https://example/c/{n}"}  # fmt: skip
        self.comments.setdefault(number, []).append(comment)
        self.posts.append((number, body))
        if self.events is not None:
            self.events.append(f"post #{number}")
        return comment

    def issue_body(self, number: int) -> str:
        return self.bodies[number]

    def issue_state(self, number: int) -> str:
        return self.states.get(number, "open")


def _settings() -> Settings:
    return Settings(retry_delay=0, sleep=lambda _s: None)


def _passing(_repo: str, _story: int) -> tuple[str, str]:
    return "pass", "refine-check exit 0"


def _record(gw: FakeGateway, *, round_: str = "first", run: str = "42", turns: int = 60, wallclock: int = 10800,
            allowance: str = "start", env: dict[str, str] | None = None, size_gate=_passing):
    return trial.record_start(gw, REPO, STORY, round_, run, RUN_URL, turns=turns, wallclock=wallclock,
                              allowance=allowance, env=env or ENV, size_gate=size_gate, settings=_settings())  # fmt: skip


def _starts(gw: FakeGateway) -> list[str]:
    return [c["body"] for c in gw.comments[trial.TRIAL_EPIC] if "action=trial-start" in c["body"]]


# ── AC 1: the rules document ─────────────────────────────────────────────────


def test_rules_document_names_every_check_the_bounds_and_the_record_format() -> None:
    doc = (REPO_ROOT / "docs" / "NORMAL-FLOW-TRIAL.md").read_text(encoding="utf-8")
    assert len(trial.CHECK_IDS) == 7
    for check_id in trial.CHECK_IDS:
        assert f"`{check_id}`" in doc, check_id
    for text in ("AGENT_MAX_TURNS", "AGENT_MAX_WALLCLOCK_SECONDS", "action=trial-start", "action=trial-rules",
                 "## Record format", "Restart"):
        assert text in doc, text
    config = (REPO_ROOT / "docs" / "DISPATCHER-CONFIG.md").read_text(encoding="utf-8")
    assert "NORMAL-FLOW-TRIAL.md" in config and "[TRIAL RECORD ERROR]" in config


# ── AC 6: the refine commands ask for the Session fit line ──────────────────


@pytest.mark.parametrize("kind", ["story", "task", "bug"])
def test_refine_commands_ask_for_the_session_fit_line(kind: str) -> None:
    text = (REPO_ROOT / ".claude" / "commands" / f"refine-{kind}.md").read_text(encoding="utf-8")
    assert "`Session fit: <reason the scope and reading fit the configured budget>`" in text


# ── AC 2, AC 3, AC 7: the records ───────────────────────────────────────────


def test_eligible_start_writes_the_rules_record_first_then_one_candidate_record() -> None:
    gw = FakeGateway()
    result = _record(gw)
    assert result.result == "written" and result.exit_code == 0
    bodies = [body for number, body in gw.posts if number == trial.TRIAL_EPIC]
    assert len(bodies) == 2
    assert "action=trial-rules" in bodies[0] and all(f"`{c}`" in bodies[0] for c in trial.CHECK_IDS)
    record = bodies[1]
    tid = trial.trial_id(60, 10800)
    assert f"action=trial-start trial={tid} seq=1 story={STORY} round=first run=42" in record
    assert "Result: eligible" in record and f"Run: {RUN_URL}" in record
    assert "AGENT_MAX_TURNS=60, AGENT_MAX_WALLCLOCK_SECONDS=10800" in record and "Story: #811 (Epic #160)" in record
    for check_id in trial.CHECK_IDS:
        assert re.search(rf"\| `{check_id}` \| pass \| \S", record), check_id
    assert "Session fit: two modules" in record and "closed: #700" in record


def _fail_case(check_id: str) -> dict[str, Any]:
    body, states, kwargs = GOOD_BODY, None, {}
    if check_id == "ready-to-implement":
        kwargs["round_"] = "resume"
    elif check_id == "no-open-hard-dependency":
        states = {700: "open"}
    elif check_id == "size-gate":
        kwargs["size_gate"] = lambda _r, _s: ("fail", "refine-check exit 1: files_affected")
    elif check_id == "session-fit":
        body = GOOD_BODY.replace("Session fit: two modules and one test file fit 60 turns.\n", "")
    elif check_id == "allowance":
        kwargs["allowance"] = "pause"
    elif check_id == "dispatcher-enabled":
        kwargs["env"] = {**ENV, "DISPATCHER_ENABLED": "false"}
    elif check_id == "no-po-action-pending":
        body = GOOD_BODY.replace("## Decisions\n\nNone.", "## Decisions\n\nDecision-document PR: PO merge (ADR-011 item 5)")
    return {"body": body, "states": states, "kwargs": kwargs}


@pytest.mark.parametrize("check_id", trial.CHECK_IDS)
def test_a_failing_check_is_recorded_as_an_exclusion_naming_it(check_id: str) -> None:
    case = _fail_case(check_id)
    gw = FakeGateway(case["body"], states=case["states"])
    result = _record(gw, **case["kwargs"])
    assert result.result == "written"
    assert result.fields["eligible"] is False and result.fields["failing"] == [check_id]
    (record,) = _starts(gw)
    assert f"Result: excluded ({check_id})" in record
    assert re.search(rf"\| `{check_id}` \| fail \| \S", record)


def test_missing_session_fit_is_recorded_as_no_session_fit_reason() -> None:
    gw = FakeGateway(_fail_case("session-fit")["body"])
    _record(gw)
    assert "no session-fit reason" in _starts(gw)[0]


def test_session_fit_is_read_from_the_latest_refine_session_summary() -> None:
    gw = FakeGateway(_fail_case("session-fit")["body"])
    gw.comments[STORY].append({"user": {"login": BOT}, "created_at": "2026-12-08T09:00:00Z",
                               "body": "## Session Summary\nCommand: refine\nSession fit: one file\nNext action: Ready"})  # fmt: skip
    assert _record(gw).fields["eligible"] is True


def test_an_open_blocker_fails_no_po_action_pending() -> None:
    gw = FakeGateway()
    gw.comments[STORY].append({"user": {"login": BOT, "type": "Bot"}, "created_at": "2026-12-08T09:00:00Z",
                               "html_url": "https://example/b", "body": "## Blocked Declaration\nType: decision\n"})  # fmt: skip
    assert _record(gw).fields["failing"] == ["no-po-action-pending"]


def test_records_are_sequenced_and_a_resume_round_of_a_candidate_is_eligible() -> None:
    gw = FakeGateway()
    _record(gw, run="41")
    result = _record(gw, round_="resume", run="42")
    assert result.fields["seq"] == 2 and result.fields["eligible"] is True
    assert len([b for _n, b in gw.posts if "action=trial-rules" in b]) == 1


def test_a_changed_bound_starts_a_new_trial_id_with_its_own_rules_record() -> None:
    gw = FakeGateway()
    first = _record(gw, run="41")
    second = _record(gw, run="42", turns=110)
    assert first.fields["trial"] != second.fields["trial"] == trial.trial_id(110, 10800)
    assert second.fields["seq"] == 1
    rules = [b for _n, b in gw.posts if "action=trial-rules" in b]
    assert len(rules) == 2 and f"trial={second.fields['trial']} turns=110" in rules[1]
    assert trial.trial_id(60, 10800) != trial.trial_id(60, 7200)


def test_a_changed_rule_starts_a_new_trial_id(monkeypatch: pytest.MonkeyPatch) -> None:
    before = trial.trial_id(60, 10800)
    monkeypatch.setattr(trial, "RULES_VERSION", "2")
    assert trial.trial_id(60, 10800) != before


# ── AC 5: replay ─────────────────────────────────────────────────────────────


def test_a_replayed_run_posts_no_second_record() -> None:
    gw = FakeGateway()
    _record(gw)
    posts = len(gw.posts)
    replay = _record(gw)
    assert replay.result == "already" and replay.exit_code == 0 and replay.fields["seq"] == 1
    assert len(gw.posts) == posts


def test_a_record_by_another_account_is_not_taken_as_this_start() -> None:
    gw = FakeGateway()
    _record(gw)
    forged = dict(gw.comments[trial.TRIAL_EPIC][-1], user={"login": "someone"})
    gw.comments[trial.TRIAL_EPIC] = [forged]
    assert _record(gw).result == "written"


# ── AC 4: a failed write ─────────────────────────────────────────────────────


def test_a_failed_write_gives_failed_with_its_cause() -> None:
    gw = FakeGateway()
    gw.fail_post = True
    result = _record(gw)
    assert result.result == "failed" and result.exit_code == 1 and "HTTP 403" in (result.error or "")


def test_an_unreadable_epic_gives_failed() -> None:
    gw = FakeGateway()
    gw.fail_read = True
    result = _record(gw)
    assert result.result == "failed" and "HTTP 502" in (result.error or "") and gw.posts == []


def test_cli_prints_one_json_line_and_exits_one_on_a_failed_write(capsys: pytest.CaptureFixture[str],
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    gw = FakeGateway()
    gw.fail_post = True
    monkeypatch.setattr(trial, "run_size_gate", _passing)
    for key, value in ENV.items():
        monkeypatch.setenv(key, value)
    rc = cli.main(["trial", "record", "--repo", REPO, "--story", str(STORY), "--round", "first", "--run", "42",
                   "--run-url", RUN_URL, "--turns", "60", "--wallclock", "10800", "--allowance", "start",
                   "--attempts", "1"], gateway_factory=lambda _r: gw, settings=_settings())  # fmt: skip
    out = json.loads(capsys.readouterr().out)
    assert rc == 1 and out["block"] == "trial" and out["result"] == "failed" and out["error"]


def test_cli_takes_the_run_and_its_url_from_the_actions_environment(capsys: pytest.CaptureFixture[str],
                                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    gw = FakeGateway()
    monkeypatch.setattr(trial, "run_size_gate", _passing)
    for key, value in {**ENV, "GITHUB_RUN_ID": "42", "GITHUB_SERVER_URL": "https://github.com",
                       "GITHUB_REPOSITORY": REPO}.items():
        monkeypatch.setenv(key, value)
    rc = cli.main(["trial", "record", "--repo", REPO, "--story", str(STORY), "--round", "first", "--turns", "60",
                   "--wallclock", "10800", "--allowance", "start"], gateway_factory=lambda _r: gw, settings=_settings())  # fmt: skip
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["run"] == "42" and RUN_URL in gw.posts[-1][1]


def test_an_unset_dispatcher_enabled_passes_behind_the_guard_step() -> None:
    gw = FakeGateway()
    env = {k: v for k, v in ENV.items() if k != "DISPATCHER_ENABLED"}
    result = _record(gw, env=env)
    assert result.result == "written" and result.fields["eligible"] is True


def test_cli_rejects_an_unknown_round(capsys: pytest.CaptureFixture[str]) -> None:
    rc = cli.main(["trial", "record", "--repo", REPO, "--story", "1", "--round", "later", "--run", "1",
                   "--run-url", RUN_URL, "--turns", "60", "--wallclock", "1"])  # fmt: skip
    assert rc == 2 and json.loads(capsys.readouterr().out)["result"] == "invalid"


# ── AC 2, AC 4: the dispatcher writes the record before the session ─────────


def _function(text: str, name: str) -> str:
    match = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", text, re.MULTILINE | re.DOTALL)
    assert match, f"{name} not found"
    return match.group(0)


def _run_start(tmp_path: Path, hpw_rc: int, command: str = "implement", fix: str = "false",
               conflict: str = "false") -> tuple[int, str, str]:
    source = (REPO_ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
    (tmp_path / "commands").mkdir()
    (tmp_path / "commands" / f"{command}.md").write_text("task $ARGUMENTS\n", encoding="utf-8")
    log = tmp_path / "events.log"
    hpw = tmp_path / "hpw"
    hpw.write_text(f"#!/usr/bin/env bash\necho \"record $*\" >> '{log.as_posix()}'\n"
                   f"echo '{{\"result\": \"{'written' if hpw_rc == 0 else 'failed'}\", \"error\": \"HTTP 403\"}}'\n"
                   f"exit {hpw_rc}\n", encoding="utf-8")  # fmt: skip
    hpw.chmod(0o755)
    script = "\n".join([
        "set -uo pipefail",
        "declare -A EXECUTOR_PROVIDER=([x]=claude-code) EXECUTOR_MODEL=([x]=opus) EXECUTOR_ROUTING=([x]=sub:TOKEN)",
        f"EXECUTOR_LABEL=x TOKEN=t DRY_RUN=false REPO={REPO} HPW_BIN='{hpw.as_posix()}' COMMANDS_DIR='{(tmp_path / 'commands').as_posix()}'",
        "AGENT_MAX_TURNS=60 AGENT_TURN_HANDOFF=40 AGENT_MAX_WALLCLOCK_SECONDS=10800 GITHUB_RUN_ID=42",
        f"FIX_ROUND_SESSION={fix} CONFLICT_ROUND_SESSION={conflict} USAGE_GATE_JSON='{{\"action\": \"start\"}}'",
        "check_failure_stop() { :; }; check_usage_limit() { :; }; check_subscription_allowance() { :; }",
        "claude_clean_token() { printf '%s' \"$1\"; }; app_token_require() { :; }; record_session_start() { :; }",
        f"run_claude_code_session() {{ echo \"session $4\" >> '{log.as_posix()}'; }}",
        _function(source, "invoke_executor_command"),
        f"invoke_executor_command {command} {STORY}; echo \"rc=$?\"",
    ])
    proc = subprocess.run([BASH, "-c", script], capture_output=True, text=True, env=windows_env(), timeout=120,
                          check=False)  # fmt: skip
    rc = int(re.search(r"rc=(\d+)", proc.stdout).group(1))  # type: ignore[union-attr]
    return rc, log.read_text(encoding="utf-8") if log.exists() else "", proc.stderr


@needs_tools
def test_dispatcher_writes_the_trial_record_before_the_implement_session(tmp_path: Path) -> None:
    rc, events, _err = _run_start(tmp_path, 0)
    lines = events.splitlines()
    assert rc == 0 and len(lines) == 3
    assert lines[0] == ("record dispatcher trial record --repo owner/repo --story 811 --round first "
                        "--turns 60 --wallclock 10800 --allowance start")
    assert lines[1] == "session implement"
    assert lines[2].startswith("record dispatcher short-lane stop ")  # the short lane beside /implement (#1221)


@needs_tools
@pytest.mark.parametrize(("fix", "conflict", "round_"), [("true", "false", "resume"), ("true", "true", "conflict")])
def test_a_fix_or_conflict_round_is_recorded_with_its_round(tmp_path: Path, fix: str, conflict: str,
                                                             round_: str) -> None:
    rc, events, _err = _run_start(tmp_path, 0, fix=fix, conflict=conflict)
    assert rc == 0 and f"--round {round_} " in events.splitlines()[0]


@needs_tools
def test_a_failed_trial_record_starts_no_session_and_logs_the_cause(tmp_path: Path) -> None:
    rc, events, err = _run_start(tmp_path, 1)
    assert rc == 1 and "session" not in events
    assert "[TRIAL RECORD ERROR] the normal-flow trial record for /implement #811 could not be written" in err
    assert "HTTP 403" in err and "starting no session" in err


@needs_tools
def test_a_review_start_writes_no_trial_record(tmp_path: Path) -> None:
    rc, events, _err = _run_start(tmp_path, 1, command="review")
    assert rc == 0 and events.splitlines() == ["session review"]


@pytest.mark.skipif(sys.platform == "win32", reason="the fake gh is a shell script, which Python cannot start on Windows")
def test_the_size_gate_runs_refine_check_from_the_dispatchers_pinned_export(tmp_path: Path) -> None:
    """The dispatcher runs `hpw` from an export of its start commit (#497); refine-check must be in it."""
    script = (REPO_ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
    pathspec = re.search(r'archive "\$_hpw_pin_commit"([^|]*)\|', script).group(1).split()  # type: ignore[union-attr]
    pin = tmp_path / "pin"
    pin.mkdir()
    archive = subprocess.run(["git", "-C", str(REPO_ROOT), "archive", "HEAD", *pathspec], capture_output=True,
                             check=True)  # fmt: skip
    subprocess.run(["tar", "-x", "-C", str(pin)], input=archive.stdout, check=True)
    assert (pin / "src" / "headless_pr_workflow" / "catch_all.py").is_file() and (pin / "tests").is_dir()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    (fake_bin / "gh").write_text('#!/bin/sh\necho "fake gh reached" >&2\nexit 1\n')
    (fake_bin / "gh").chmod(0o755)
    code = ("from headless_pr_workflow.dispatcher import trial; import json; "
            "print(json.dumps([trial.__file__, trial.run_size_gate('owner/repo', 811)]))")
    env = {**os.environ, "PYTHONPATH": str(pin / "src"), "DISPATCH_CHECKOUT_ROOT": str(REPO_ROOT), "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}"}
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, check=True)
    module, (status, evidence) = json.loads(done.stdout)
    assert Path(module).resolve().is_relative_to(pin.resolve())
    # refine-check ran from the export and reached its first GitHub read, not "can't open file".
    assert status == "unreadable" and "fake gh reached" in evidence, evidence


def _fake_refine_check(monkeypatch: pytest.MonkeyPatch, returncode: int, stdout: str = "") -> list[dict[str, str]]:
    seen: list[dict[str, str]] = []

    def run(_cmd, **kwargs):
        seen.append(kwargs["env"])
        return subprocess.CompletedProcess(_cmd, returncode, stdout, "")

    monkeypatch.setattr(trial.subprocess, "run", run)
    return seen


def test_the_size_gate_hands_the_checkout_root_to_refine_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / ".git").mkdir()
    monkeypatch.setenv("DISPATCH_CHECKOUT_ROOT", str(tmp_path))
    seen = _fake_refine_check(monkeypatch, 0)
    assert trial.run_size_gate("owner/repo", 1) == ("pass", "refine-check exit 0")
    assert seen[0]["REFINE_CHECK_FILE_SIZE_ROOT"] == str(tmp_path)
    seen = _fake_refine_check(monkeypatch, 1, "refine-check: fail\nfiles_affected: fail x\n")
    assert trial.run_size_gate("owner/repo", 1) == ("fail", "refine-check exit 1: files_affected")


@pytest.mark.parametrize("root", [None, "not-a-checkout"])
def test_the_size_gate_is_unreadable_without_a_git_checkout_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                  root: str | None) -> None:
    if root is None:
        monkeypatch.delenv("DISPATCH_CHECKOUT_ROOT", raising=False)
    else:
        (tmp_path / root).mkdir()
        monkeypatch.setenv("DISPATCH_CHECKOUT_ROOT", str(tmp_path / root))
    seen = _fake_refine_check(monkeypatch, 0)
    status, evidence = trial.run_size_gate("owner/repo", 1)
    assert status == "unreadable" and "DISPATCH_CHECKOUT_ROOT" in evidence and not seen
