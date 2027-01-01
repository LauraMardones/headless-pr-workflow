"""The dispatcher workflow's steps survive a session's branch switch (issue #1032, Epic #519 → E6).

The step script is read in full, so a session that changes it cannot break the invoke step's exit
code; the steps after invoke run the step script of the start commit's copy (``start-pin``).
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.dispatcher_fakes import BASH, needs_tools
from tests.script_tools import host_env
from tests.test_dispatcher_workflow_checkout import run_text, step, steps
from tests.test_dispatcher_workflow_step import Sandbox

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "scripts" / "dispatcher-workflow-step.sh"

pytestmark = needs_tools

LATER_STEPS = {
    "Notify usage limit reached": "usage-limit-notify",
    "Set cache save date": "cache-save-date",
    "Check the dispatch trigger": "trigger-check",
    "Retry actionable Slack notifications": "retry",
    "Report the API usage": "api-usage",
}
# The dispatcher job's own variables, which a test run inside that job would inherit.
HOST_ONLY = ("HPW_BIN", "HPW_START_DIR", "STATE_WRITER", "HPW_APP_TOKEN_MODE", "HPW_APP_TOKEN_SOCKET",
             "DISPATCHER_STATE_DIR", "USAGE_LIMIT_STATE_DIR")
PIN_STEP = "Copy the start commit's scripts"
# A stub that prints its marker line and its arguments to the step log.
MARKER = '#!/usr/bin/env bash\necho "{marker} $*" >> "$STEP_LOG"\n'


def run_line(workflow_step: str) -> str:
    """The one command of the step's `run:` (the comments that follow it belong to the next step)."""
    return run_text(step(workflow_step)).strip().splitlines()[0]


def longer(text: str) -> str:
    """The step script with a line 2 47 bytes longer, as PR #1030 made it (run 51783505484)."""
    first, second, rest = text.split("\n", 2)
    return "\n".join([first, second + " " + "x" * 46, rest])


# ── AC 1, AC 4: the invoke step keeps the dispatcher run's exit code ─────────


@pytest.fixture
def sb(tmp_path):
    return Sandbox(tmp_path)


@pytest.mark.parametrize("code", [0, 3])
def test_invoke_step_keeps_its_exit_code_when_a_session_makes_the_step_script_longer(sb, code):
    """On the unfixed script this ends with `line 308: syntax error near unexpected token ;;` and exit 2."""
    script = sb.scripts / SCRIPT.name
    replacement = sb.root / "longer.sh"
    replacement.write_text(longer(script.read_text()), newline="\n")
    # Written in place (same file, new content), the way a session's edit of the checkout's file lands.
    (sb.scripts / "dispatcher-invoke.sh").write_text(
        f'#!/usr/bin/env bash\ncat "{replacement.as_posix()}" > "{script.as_posix()}"\nexit {code}\n', newline="\n")
    result = sb.run("invoke")
    assert script.read_text() == replacement.read_text()
    assert "syntax error" not in result.stderr, result.stderr
    assert result.returncode == code, result.stderr


def test_the_step_script_body_is_one_group_with_nothing_after_it():
    lines = SCRIPT.read_text().rstrip("\n").split("\n")
    assert lines[-1] == "}; exit $?"
    assert lines.count("{") == 1 and lines.index("{") < lines.index("set -euo pipefail")


# ── AC 2: the later steps run the start commit's scripts ─────────────────────


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", cwd.as_posix(), "-c", "user.name=t", "-c", "user.email=t@example.com",
                           "-c", "commit.gpgsign=false", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def write_scripts(scripts: Path, marker: str, step_script: str) -> None:
    (scripts / SCRIPT.name).write_text(step_script, newline="\n")
    for name in ("dispatcher-trigger-check.sh", "dispatcher-notify-retry.sh", "hpw"):
        (scripts / name).write_text(MARKER.format(marker=f"{marker} {name}"), newline="\n")
    for path in scripts.iterdir():
        if path.is_file():
            path.chmod(0o755)


class Checkout:
    """A git checkout whose first commit is the run's start and whose `story` branch changes the scripts."""

    def __init__(self, tmp: Path):
        self.root = tmp / "checkout"
        self.scripts = self.root / "scripts"
        self.scripts.mkdir(parents=True)
        shutil.copytree(REPO_ROOT / "scripts" / "lib", self.scripts / "lib",
                        ignore=shutil.ignore_patterns("__pycache__"))  # fmt: skip
        write_scripts(self.scripts, "start", SCRIPT.read_text())
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "add", "-A")
        git(self.root, "commit", "-qm", "start")
        self.start = git(self.root, "rev-parse", "HEAD")
        git(self.root, "checkout", "-q", "-b", "story")
        write_scripts(self.scripts, "branch", '#!/usr/bin/env bash\necho "branch step script $*" >> "$STEP_LOG"\n')
        git(self.root, "commit", "-qam", "story branch")
        git(self.root, "checkout", "-q", "main")
        self.log = tmp / "step.log"
        self.env_file = tmp / "github_env"
        self.env_file.write_text("")
        self.runner_temp = tmp / "runner-temp"
        self.runner_temp.mkdir()

    def env(self, **extra) -> dict[str, str]:
        base = {k: v for k, v in host_env().items() if k not in HOST_ONLY}
        return {**base, "STEP_LOG": self.log.as_posix(), "GITHUB_ENV": self.env_file.as_posix(),
                "RUNNER_TEMP": self.runner_temp.as_posix(), "REPO": "o/r", **extra}

    def pin(self, **extra) -> subprocess.CompletedProcess:
        return subprocess.run([BASH, "scripts/dispatcher-workflow-step.sh", "start-pin"], cwd=self.root,
                              env=self.env(**extra), capture_output=True, text=True)

    def github_env(self) -> dict[str, str]:
        return dict(line.split("=", 1) for line in self.env_file.read_text().splitlines() if line)

    def run_step(self, workflow_step: str, **extra) -> subprocess.CompletedProcess:
        """The workflow step's own `run:` line, from the checkout, with the variables of $GITHUB_ENV."""
        return subprocess.run([BASH, "-c", run_line(workflow_step)], cwd=self.root,
                              env=self.env(**self.github_env(), **extra), capture_output=True, text=True)

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []


@pytest.fixture
def co(tmp_path):
    return Checkout(tmp_path)


def test_trigger_check_and_retry_run_the_start_commits_scripts_after_a_branch_switch(co):
    """On the unfixed script there is no start-pin step, and the steps run the story branch's script."""
    pinned = co.pin()
    assert pinned.returncode == 0, pinned.stderr
    start_dir = Path(co.github_env()["HPW_START_DIR"])
    assert start_dir.parent == co.runner_temp
    assert co.start in pinned.stderr
    git(co.root, "checkout", "-q", "story")  # what the session leaves behind
    for workflow_step in ("Check the dispatch trigger", "Retry actionable Slack notifications"):
        result = co.run_step(workflow_step)
        assert result.returncode == 0, result.stderr
    calls = co.calls()
    assert not [c for c in calls if c.startswith("branch")], calls
    assert "start dispatcher-trigger-check.sh --repo o/r --dry-run" in calls
    assert "start dispatcher-notify-retry.sh scan-job-blockers --repo o/r --dry-run" in calls
    assert "start dispatcher-notify-retry.sh run --repo o/r --dry-run" in calls
    assert "start hpw dispatcher catch-all-age --queue --repo o/r --dry-run" in calls
    # The checkout and its branch are left as the session left them.
    assert git(co.root, "rev-parse", "--abbrev-ref", "HEAD") == "story"
    assert git(co.root, "status", "--porcelain") == ""


STATE = '#!/usr/bin/env bash\necho "{marker} $DISPATCHER_STATE_DIR $USAGE_LIMIT_STATE_DIR" >> "$STEP_LOG"\n'


def test_the_copy_keeps_its_state_in_the_checkout_and_the_invoke_step_does_not_inherit_it(co):
    for marker, name in (("copy", "dispatcher-trigger-check.sh"), ("checkout", "dispatcher-invoke.sh")):
        (co.scripts / name).write_text(STATE.format(marker=marker), newline="\n")
        (co.scripts / name).chmod(0o755)
    git(co.root, "add", "-A")
    git(co.root, "commit", "-qm", "state stubs")
    assert co.pin().returncode == 0
    assert set(co.github_env()) == {"HPW_START_DIR", "HPW_START_CHECKOUT"}
    assert co.run_step("Check the dispatch trigger").returncode == 0
    assert co.run_step("Run dispatcher invoke").returncode == 0
    root = co.root.resolve().as_posix()
    assert co.calls() == [f"copy {root}/.dispatcher-state {root}/.dispatcher-usage", "checkout  "]


# ── AC 3: a failed pin stops the run before a session ────────────────────────


def test_an_unwritable_target_directory_fails_the_pin_with_the_reason(co, tmp_path):
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("")
    result = co.pin(RUNNER_TEMP=(blocker / "temp").as_posix())
    assert result.returncode == 2
    assert "start-pin: no temporary directory could be created; no session starts" in result.stderr
    assert "HPW_START_DIR" not in co.env_file.read_text()


def test_an_unreadable_start_commit_fails_the_pin_with_the_reason(co):
    shutil.rmtree(co.root / ".git")
    result = co.pin(GIT_CEILING_DIRECTORIES=co.root.parent.as_posix())
    assert result.returncode == 2
    assert "start-pin: the start commit is unreadable; no session starts" in result.stderr
    assert co.env_file.read_text() == ""
    assert list(co.runner_temp.iterdir()) == []


@pytest.mark.parametrize("workflow_step", list(LATER_STEPS))
def test_without_a_pin_the_later_steps_run_no_checkout_script(co, workflow_step):
    git(co.root, "checkout", "-q", "story")
    result = co.run_step(workflow_step)
    assert result.returncode != 0
    assert "the start-pin step did not run" in result.stderr
    assert co.calls() == []


def test_the_pin_step_runs_after_checkout_and_before_invoke():
    names = [name for name, _ in steps()]
    assert names.index("Checkout") < names.index(PIN_STEP) < names.index("Run dispatcher invoke")
    assert names.index(PIN_STEP) < names.index("Guard — check DISPATCHER_ENABLED")
    body = step(PIN_STEP)
    assert run_line(PIN_STEP) == "bash scripts/dispatcher-workflow-step.sh start-pin"
    assert "        if:" not in body  # every later step needs the copy, the always() ones too


@pytest.mark.parametrize(("workflow_step", "name"), list(LATER_STEPS.items()))
def test_the_steps_after_invoke_run_the_start_commits_step_script(workflow_step, name):
    assert run_line(workflow_step) == (
        f'bash "${{HPW_START_DIR:?the start-pin step did not run}}"/scripts/dispatcher-workflow-step.sh {name}')


def test_the_invoke_step_runs_the_checkouts_step_script():
    assert run_line("Run dispatcher invoke") == "bash scripts/dispatcher-workflow-step.sh invoke"
