"""The dispatch job's App installation token (issue #666, ADR-016, ADR-017).
"""

# Runs the real token broker (``scripts/lib/app_token.py``), the real shell library
# (``scripts/lib/app-token.sh``), the ``gh`` shim and the real ``dispatcher-workflow-step.sh``
# against a fake token source, a fake clock and a fake ``gh`` that records the token of each
# call. The fake ``gh`` rejects an App token older than 60 minutes, as GitHub does.
#
# AC 2 (every non-board call on a token the source issued, every board call on the board token),
# AC 3 (valid at 61, 125 and 179 minutes), AC 4 (a call made inside a session that started
# earlier), AC 6 (creation and renewal refused). Residual: the broker runs as the session's OS
# user, so a session could ask it for a token; only its environment and the logs are checked
# (F3.5, docs/DISPATCHER-CONFIG.md → GitHub App).

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from tests.script_tools import BASH, host_env, requires
from tests.test_dispatcher_workflow_step import Sandbox

REPO_ROOT = Path(__file__).resolve().parent.parent
STEP = REPO_ROOT / "scripts" / "dispatcher-workflow-step.sh"
LIB = REPO_ROOT / "scripts" / "lib"
KEY = "-----BEGIN-RSA-PRIVATE-KEY-SENTINEL-----"
BOARD = "board-pat-sentinel"
T0 = 1_800_000_000

pytestmark = [requires("jq"), pytest.mark.skipif(sys.platform == "win32", reason="the broker listens on a Unix socket")]

FAKE_GH = r"""#!/usr/bin/env bash
now=$(cat "$HPW_TEST_CLOCK")
token="${GH_TOKEN:-}"
if [[ "$token" == "$HPW_TEST_BOARD" ]]; then
    echo "$now board $*" >> "$HPW_TEST_GH_LOG"; exit 0
fi
issued=$(awk -v t="$token" '$1 == t { print $2 }' "$HPW_TEST_ISSUED" | tail -1)
if [[ -z "$issued" ]]; then echo "$now unknown $*" >> "$HPW_TEST_GH_LOG"; echo "HTTP 401" >&2; exit 1; fi
if (( now - issued >= 3600 )); then echo "$now expired $*" >> "$HPW_TEST_GH_LOG"; echo "HTTP 401" >&2; exit 1; fi
echo "$now app $*" >> "$HPW_TEST_GH_LOG"
"""

FAKE_SOURCE = r"""#!/usr/bin/env bash
cat > /dev/null    # the key arrives on stdin; it is never echoed
[[ -e "$HPW_TEST_DIR/refuse" ]] && { echo "boom" >&2; exit 1; }
n=$(( $(cat "$HPW_TEST_DIR/count" 2>/dev/null || echo 0) + 1 ))
echo "$n" > "$HPW_TEST_DIR/count"
echo "tok-$n $(cat "$HPW_TEST_CLOCK")" >> "$HPW_TEST_ISSUED"
echo "tok-$n"
"""


class Job:
    """A fake dispatch job: the broker started by the real step, and bash snippets that run inside it."""

    def __init__(self, tmp: Path, *, seed: bool = True):
        self.dir = tmp
        self.bin = tmp / "bin"
        self.bin.mkdir()
        (self.bin / "gh").write_text(FAKE_GH, newline="\n")
        (tmp / "source.sh").write_text(FAKE_SOURCE, newline="\n")
        for path in (self.bin / "gh", tmp / "source.sh"):
            path.chmod(0o755)
        self.clock, self.issued, self.log = tmp / "clock", tmp / "issued", tmp / "gh.log"
        self.github_env = tmp / "github_env"
        self.set_minute(0)
        self.issued.write_text(f"seed-0 {T0}\n")
        self.log.write_text("")
        self.seed = seed
        # An AF_UNIX path is limited to about 100 characters; pytest's tmp_path is longer.
        self.short = Path(tempfile.mkdtemp(prefix="hpw"))

    def set_minute(self, minute: float) -> None:
        self.clock.write_text(str(int(T0 + minute * 60)))

    def env(self, **extra: str) -> dict[str, str]:
        env = {**host_env(self.bin.as_posix()), "HPW_TEST_DIR": self.dir.as_posix(), "HPW_TEST_CLOCK": self.clock.as_posix(),
               "HPW_TEST_ISSUED": self.issued.as_posix(), "HPW_TEST_GH_LOG": self.log.as_posix(), "HPW_TEST_BOARD": BOARD,
               "HPW_PYTHON": sys.executable, "HPW_REAL_GH": (self.bin / "gh").as_posix(), "RUNNER_TEMP": self.short.as_posix()}
        sock = self.github_env.read_text().strip().split("=", 1)[1] if self.github_env.exists() and self.github_env.read_text().strip() else ""
        if sock:
            env["HPW_APP_TOKEN_SOCKET"] = sock
        return {**env, **extra}

    def start(self, **extra: str) -> subprocess.CompletedProcess:
        env = self.env(APP_ID="123", APP_PRIVATE_KEY=KEY, REPO="o/r", GITHUB_ENV=self.github_env.as_posix(),
                       HPW_APP_TOKEN_SOURCE=(self.dir / "source.sh").as_posix(), HPW_APP_TOKEN_MAX_SECONDS="90",
                       HPW_APP_TOKEN_CLOCK_FILE=self.clock.as_posix(), GH_TOKEN="seed-0" if self.seed else "")
        env.update(extra)
        return subprocess.run([BASH, STEP.as_posix(), "app-token"], env=env, capture_output=True, text=True, timeout=60)

    def sh(self, script: str, **extra: str) -> subprocess.CompletedProcess:
        # The job puts the gh shim first on PATH (app_token_env does it for each step that calls GitHub).
        full = f'source "{LIB.as_posix()}/app-token.sh"\nexport PATH="$APP_TOKEN_BIN:$PATH"\n{script}'
        return subprocess.run([BASH, "-c", full], env=self.env(**extra), capture_output=True, text=True, timeout=60)

    def calls(self) -> list[tuple[str, str]]:
        return [(line.split(" ", 2)[1], line.split(" ", 2)[2]) for line in self.log.read_text().splitlines()]


@pytest.fixture
def job(tmp_path):
    j = Job(tmp_path)
    proc = j.start()
    assert proc.returncode == 0, proc.stderr
    assert KEY not in proc.stdout + proc.stderr
    return j


def test_ac2_non_board_calls_use_the_token_the_source_issued_and_board_calls_the_board_token(job):
    proc = job.sh(
        'app_token_env invoke || exit 9\n'
        'gh api repos/o/r/issues/1/comments\n'                      # the poll / invoke step's call
        'app_token_require "session" || exit 8\n'
        'gh pr view 5\n'                                            # a session's call
        '"$APP_TOKEN_BIN/gh" auth git-credential get </dev/null\n'  # what `git push` runs
        'board_gh api graphql -f query=board\n'                     # the board fetch of the invoke script
        'gh api repos/o/r/pulls/5/merge\n',                         # a non-board call again, board token in the env
        HPW_BOARD_TOKEN=BOARD)
    assert proc.returncode == 0, proc.stderr
    kinds = [kind for kind, _ in job.calls()]
    assert kinds == ["app", "app", "app", "board", "app"], job.calls()
    assert job.calls()[3][1].startswith("api graphql")
    assert BOARD not in job.issued.read_text()  # the board token is never one the source issued


def test_ac2_the_gateway_runs_board_calls_with_the_board_token_and_others_with_the_environment(monkeypatch):
    from headless_pr_workflow.dispatcher import gateway as gw

    seen: list[dict | None] = []

    def fake_run(cmd, **kwargs):
        seen.append(kwargs.get("env"))
        return SimpleNamespace(returncode=0, stdout="{}", stderr="")

    monkeypatch.setattr(gw.subprocess, "run", fake_run)
    monkeypatch.setenv("GH_TOKEN", "app-token-value")
    monkeypatch.setenv("HPW_BOARD_TOKEN", BOARD)
    gateway = gw.GhGateway("o/r")
    gateway._run("non-board", ["api", "repos/o/r"])
    gateway._run("board", ["api", "graphql"], board=True)
    assert seen[0] is None  # inherits GH_TOKEN, the App's
    assert seen[1]["GH_TOKEN"] == BOARD and seen[1]["HPW_BOARD_CALL"] == "1"
    monkeypatch.delenv("HPW_BOARD_TOKEN")
    gateway._run("board without the board variable", ["api", "graphql"], board=True)
    assert seen[2]["GH_TOKEN"] == "app-token-value"  # a local run or a board writer job keeps its own token


@pytest.mark.parametrize("minute", [61, 125, 179])
def test_ac3_everything_that_starts_late_in_the_job_authenticates(job, minute):
    job.set_minute(minute)
    # Control: the token the job started with is rejected at that time.
    stale = subprocess.run([(job.bin / "gh").as_posix(), "api", "x"], env=job.env(GH_TOKEN="seed-0"), capture_output=True, text=True)
    assert stale.returncode == 1
    job.log.write_text("")
    for what, script in {
        "a session or phase start, then a gh call": 'app_token_require "phase" && gh api repos/o/r',
        "a gh call through the shim with a stale GH_TOKEN": 'GH_TOKEN=seed-0 gh api repos/o/r',
        "a git push (credential helper)": 'GH_TOKEN=seed-0 "$APP_TOKEN_BIN/gh" auth git-credential get </dev/null',
        "the script-only phase": 'app_token_env merge && gh api repos/o/r/pulls/5',
    }.items():
        proc = job.sh(script)
        assert proc.returncode == 0, (what, proc.stderr)
    assert [kind for kind, _ in job.calls()] == ["app"] * 4, job.calls()


def test_ac4_a_call_inside_a_session_that_started_an_hour_earlier_authenticates(job):
    job.set_minute(5)
    proc = job.sh(
        'app_token_require "session" || exit 9\n'
        'started="$GH_TOKEN"\n'
        'echo "key-in-env=$(env | grep -c APP_PRIVATE_KEY)"\n'
        'echo "$MINUTE_66" > "$HPW_TEST_CLOCK"\n'
        'gh api repos/o/r || exit 7\n'                                       # a gh call 61 minutes after the start
        '"$APP_TOKEN_BIN/gh" auth git-credential get </dev/null || exit 6\n'  # a git push 61 minutes after the start
        'echo "session-env-token-unchanged=$([[ "$started" == "$GH_TOKEN" ]] && echo yes || echo no)"\n',
        MINUTE_66=str(T0 + 66 * 60))
    assert proc.returncode == 0, proc.stderr
    assert "key-in-env=0" in proc.stdout
    assert [kind for kind, _ in job.calls()] == ["app", "app"]
    assert "session-env-token-unchanged=yes" in proc.stdout  # the session's copy is stale; the calls did not use it
    assert job.issued.read_text().count("tok-") == 1  # one renewal, asked for at call time, not the token of minute 5


def test_ac6_no_token_at_the_start_fails_the_step_and_names_the_credential(tmp_path):
    job = Job(tmp_path, seed=False)
    (tmp_path / "refuse").write_text("")
    proc = job.start()
    assert proc.returncode != 0
    assert "App installation token could not be created" in proc.stderr
    assert KEY not in proc.stdout + proc.stderr


def test_ac6_a_missing_key_names_the_secret_and_not_its_value(tmp_path):
    job = Job(tmp_path)
    proc = job.start(APP_PRIVATE_KEY="")
    assert proc.returncode != 0 and "APP_PRIVATE_KEY" in proc.stderr


def test_ac6_a_refused_renewal_in_the_middle_stops_the_phase_and_the_call(job):
    (job.dir / "refuse").write_text("")
    job.set_minute(51)  # the 50-minute margin has passed: the next use needs a new token
    phase = job.sh('app_token_require "the /merge phase" && echo started')
    assert phase.returncode == 1 and "started" not in phase.stdout
    assert "does not start" in phase.stderr and "the /merge phase" in phase.stderr
    call = job.sh('gh api repos/o/r')
    assert call.returncode == 1 and "did not run" in call.stderr
    assert job.calls() == []  # no gh call reached GitHub
    assert KEY not in phase.stdout + phase.stderr + call.stdout + call.stderr
    assert "tok-" not in phase.stderr + call.stderr


def test_ac6_a_step_without_the_broker_fails_closed_before_any_call(tmp_path):
    sb = Sandbox(tmp_path)
    for step in ("poll", "invoke", "git-auth", "trigger-check", "retry"):
        proc = sb.run(step, HPW_APP_TOKEN_MODE="app")
        assert proc.returncode != 0, step
        assert "App token broker is not running" in proc.stderr, step
    assert sb.calls() == []  # no poll, invoke, trigger-check or retry script ran, and no gh call
