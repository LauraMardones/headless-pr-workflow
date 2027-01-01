"""The newest pytest run, the conflict check and the trusted accounts have one owner (issue #1124): AC 1 to AC 3, AC 5.

Each question is sent through its owner, its Python callers and its shell callers with the same facts, and every
caller must give one answer. The shell callers are the real functions of ``scripts/dispatcher-invoke.sh``, extracted
as ``tests/test_dispatcher_parity_review_loop.py`` does, run against a fake ``gh`` and the real ``hpw``.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from headless_pr_workflow.dispatcher import conflict_round
from headless_pr_workflow.dispatcher.in_flight import green_completed_at
from headless_pr_workflow.dispatcher.marker import resolve_logins, whoami
from headless_pr_workflow.dispatcher.session_blocker import _pytest_pending, post_implement_outcome
from headless_pr_workflow.dispatcher.write import trusted_logins
from tests.dispatcher_fakes import BASH, REPO_ROOT, needs_tools
from tests.script_tools import windows_env

INVOKE_TEXT = (REPO_ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
ON_WINDOWS = pytest.mark.skipif(
    sys.platform == "win32", reason="the real hpw runs gh through Python subprocess, which cannot start the bash gh fake")
HEAD = "c" * 40
VIEWER = "token-viewer"

FAKE_GH = """#!/usr/bin/env bash
path=""
for a in "$@"; do [[ "$a" == repos/* || "$a" == user ]] && path="$a"; done
echo "$*" >> "$FACTS/gh.log"
case "$path" in
    user) [[ -f "$FACTS/fail-user" ]] && exit 1; echo '{"login": "%s"}' ;;
    */pulls/5) [[ -f "$FACTS/fail-pr" ]] && exit 1; cat "$FACTS/pr.json" ;;
    *) echo "fake gh: unsupported $*" >&2; exit 1 ;;
esac
""" % VIEWER


def _function(name: str) -> str:
    match = re.search(rf"^{name}\(\) \{{(?: [^\n]*\}}\n|\n.*?^\}}\n)", INVOKE_TEXT, re.MULTILINE | re.DOTALL)
    assert match, f"{name} not found in scripts/dispatcher-invoke.sh"
    return match.group(0)


def bash(tmp: Path, functions: tuple[str, ...], body: str, env: dict[str, str] | None = None) -> tuple[int, str]:
    """Run ``body`` after the extracted ``functions``, with the fake ``gh`` and the real ``hpw``; ``(rc, stdout)``."""

    bin_dir = tmp / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH, encoding="utf-8", newline="\n")
    gh.chmod(0o755)
    hpw = tmp / "hpw"
    hpw.write_text("#!/usr/bin/env bash\n"
                   f'export PYTHONPATH="{(REPO_ROOT / "src").as_posix()}"\n'
                   f'exec "{Path(sys.executable).as_posix()}" '
                   "-c 'import sys; from headless_pr_workflow.cli import main; sys.exit(main())' \"$@\"\n",
                   encoding="utf-8", newline="\n")  # fmt: skip
    hpw.chmod(0o755)
    exports = "".join(f'export {key}="{value}"\n' for key, value in (env or {}).items())
    script = "\n".join(["set -uo pipefail", f'export FACTS="{tmp.as_posix()}"', f'export PATH="{bin_dir.as_posix()}:$PATH"',
                        'REPO="owner/repo"', f'HPW_BIN="{hpw.as_posix()}"', exports,
                        *(_function(name) for name in functions), body])  # fmt: skip
    clean = {k: v for k, v in windows_env().items() if k not in ("DISPATCHER_LOGIN", "CODEX_BOOKKEEPING_LOGIN",
                                                                  "DISPATCHER_MARKER_LOGINS")}  # fmt: skip
    proc = subprocess.run([BASH, "-c", script], capture_output=True, text=True, env=clean, timeout=120, check=False)
    return proc.returncode, proc.stdout.strip()


# ── AC 1 and AC 5: the newest pytest run ────────────────────────────────────


def run(status: str, conclusion: str | None, started: str, completed: str | None = None) -> dict[str, Any]:
    return {"name": "pytest", "status": status, "conclusion": conclusion, "started_at": started,
            "completed_at": completed}  # fmt: skip


SAME = "2026-12-28T10:00:00Z"
GREEN = run("completed", "success", SAME, "2026-12-28T10:05:00Z")
RED = run("completed", "failure", SAME, "2026-12-28T10:06:00Z")
RUNNING = run("in_progress", None, SAME)
OLDER_RED = run("completed", "failure", "2026-12-28T09:00:00Z", "2026-12-28T09:05:00Z")

# (case, check runs, the run every caller must choose)
CASES = [
    ("same-second-red-listed-last", [GREEN, RED], RED),
    ("same-second-green-listed-last", [RED, GREEN], GREEN),
    ("same-second-running-listed-last", [GREEN, RUNNING], RUNNING),
    ("same-second-green-after-running", [RUNNING, GREEN], GREEN),
    ("re-run-green-after-older-red", [GREEN, OLDER_RED], GREEN),
    ("no-pytest-run", [{**GREEN, "name": "lint"}], None),
]


def expected(chosen: dict[str, Any] | None) -> tuple[bool, str | None, bool]:
    """``(green, green time, pending)`` of the chosen run, read from that run alone."""

    if chosen is None:
        return False, None, False
    green = chosen["status"] == "completed" and chosen["conclusion"] == "success"
    return green, chosen["completed_at"] if green else None, chosen["status"] in ("queued", "in_progress")


@pytest.mark.parametrize(("case", "runs", "chosen"), CASES, ids=[c for c, _, _ in CASES])
def test_ac1_the_owner_and_both_callers_choose_the_same_run(case: str, runs: list[dict[str, Any]],
                                                             chosen: dict[str, Any] | None) -> None:  # fmt: skip
    document = {"check_runs": runs}
    assert conflict_round.newest_run(document) == chosen
    green, at, pending = expected(chosen)
    assert conflict_round.pytest_green(runs) is green
    assert green_completed_at(document) == at
    assert _pytest_pending(document) is pending


def test_ac1_the_reported_divergence_is_gone() -> None:
    """Two runs that started in the same second, a failed one listed last: no caller says green (#1124)."""

    document = {"check_runs": [GREEN, RED]}
    assert conflict_round.pytest_green(document["check_runs"]) is False
    assert green_completed_at(document) is None


def test_ac1_an_unreadable_document_is_neither_green_nor_pending() -> None:
    for document in (None, {}, {"check_runs": None}, "x"):
        assert conflict_round.newest_run(document) is None
        assert green_completed_at(document) is None and _pytest_pending(document) is False


def _draft_outcome_facts(runs: list[dict[str, Any]]) -> dict[str, Any]:
    return {"issue": 1, "reviewer": "codex", "executor": "executor:claude-code-opus", "session": {},
            "pr": {"number": 5, "draft": True, "head": HEAD}, "conflicts": False, "check_runs": {"check_runs": runs}}


@needs_tools
@pytest.mark.parametrize(("case", "runs", "chosen"), CASES, ids=[c for c, _, _ in CASES])
def test_ac5_the_shell_and_python_callers_give_one_answer_for_the_newest_run(
        tmp_path: Path, case: str, runs: list[dict[str, Any]], chosen: dict[str, Any] | None) -> None:
    green, _, pending = expected(chosen)
    document = json.dumps({"check_runs": runs})
    facts = json.dumps(_draft_outcome_facts(runs))
    rc, out = bash(tmp_path, (), "\n".join([
        f"\"$HPW_BIN\" dispatcher conflict-round pytest --head {HEAD} --input - <<< '{document}' | jq -c '.green'",
        f"\"$HPW_BIN\" dispatcher session-blocker outcome <<< '{facts}' | jq -r '.outcome'"]))
    assert rc == 0, out
    shell_green, shell_outcome = out.splitlines()
    python_outcome = post_implement_outcome(_draft_outcome_facts(runs))["outcome"]
    assert json.loads(shell_green) is green is conflict_round.pytest_green(runs)
    assert shell_outcome == python_outcome == ("draft_pending" if pending else "draft")


# ── AC 2 and AC 5: does the PR conflict with main ───────────────────────────

PRS = [
    ("mergeable-true", {"mergeable": True, "mergeable_state": "clean"}),
    ("mergeable-false", {"mergeable": False, "mergeable_state": "dirty"}),
    ("mergeable-null", {"mergeable": None, "mergeable_state": "unknown"}),
    ("mergeable-true-dirty", {"mergeable": True, "mergeable_state": "dirty"}),
    ("mergeable-null-dirty", {"mergeable": None, "mergeable_state": "dirty"}),
    ("mergeable-false-blocked", {"mergeable": False, "mergeable_state": "blocked"}),
]
SHELL_MERGEABILITY = ("pr_conflicts_with_main", "pr_mergeability")
SHELL_READ = ('word=$(pr_mergeability 5); echo "mergeability rc=$? word=$word"\n'
              'pr_conflicts_with_main 5; echo "conflicts rc=$?"')


def test_ac2_the_owner_gives_the_word() -> None:
    words = {case: conflict_round.mergeability_word({"number": 5, **pr}) for case, pr in PRS}
    assert words == {"mergeable-true": "clean", "mergeable-false": "conflicting", "mergeable-null": "unknown",
                     "mergeable-true-dirty": "conflicting", "mergeable-null-dirty": "conflicting",
                     "mergeable-false-blocked": "conflicting"}  # fmt: skip
    assert conflict_round.mergeability([]).fields == {"word": None}
    assert conflict_round.mergeability({}).fields == {"word": "unknown"}


@needs_tools
@ON_WINDOWS
@pytest.mark.parametrize(("case", "pr"), PRS, ids=[c for c, _ in PRS])
def test_ac2_ac5_the_shell_functions_give_the_word_of_conflict_round(tmp_path: Path, case: str,
                                                                    pr: dict[str, Any]) -> None:  # fmt: skip
    detail = {"number": 5, "head": {"sha": HEAD}, "state": "open", "draft": False, **pr}
    (tmp_path / "pr.json").write_text(json.dumps(detail), encoding="utf-8")
    rc, out = bash(tmp_path, SHELL_MERGEABILITY, SHELL_READ)
    word = conflict_round.mergeability_word(detail)
    assert rc == 0
    assert out.splitlines() == [f"mergeability rc=0 word={word}", f"conflicts rc={0 if word == 'conflicting' else 1}"]
    # The Python callers of the same rule: the conflict round and its outcome read the PR as conflicting alike.
    assert conflict_round._conflicting(detail) is (word == "conflicting")
    assert (conflict_round.decide_outcome(0, detail, None) == "conflicting") is (word == "conflicting")


@needs_tools
@ON_WINDOWS
def test_ac2_a_failed_read_gives_no_word(tmp_path: Path) -> None:
    (tmp_path / "fail-pr").write_text("", encoding="utf-8")
    rc, out = bash(tmp_path, SHELL_MERGEABILITY, SHELL_READ)
    assert rc == 0 and out.splitlines() == ["mergeability rc=1 word=", "conflicts rc=1"]


@needs_tools
@ON_WINDOWS
def test_ac2_a_body_that_is_no_pr_gives_no_word(tmp_path: Path) -> None:
    (tmp_path / "pr.json").write_text("[]", encoding="utf-8")
    rc, out = bash(tmp_path, SHELL_MERGEABILITY, SHELL_READ)
    assert rc == 0 and out.splitlines()[0].startswith("mergeability rc=") and out.splitlines()[0].endswith(" word=")
    assert out.splitlines()[0] != "mergeability rc=0 word=" and out.splitlines()[1] == "conflicts rc=1"


# ── AC 3 and AC 5: the accounts whose markers count ─────────────────────────


class _Viewer:
    """The gateway's login as ``GhGateway.viewer_login`` reads it: ``DISPATCHER_LOGIN``, else the token's login."""

    def __init__(self, env: dict[str, str]):
        self.login = env.get("DISPATCHER_LOGIN") or VIEWER

    def viewer_login(self) -> str:
        return self.login


LOGIN_CASES = [
    ("login-set-by-the-workflow", {"DISPATCHER_LOGIN": "hpw-automation[bot]", "CODEX_BOOKKEEPING_LOGIN": "pt-account"}),
    ("login-set-no-bookkeeping", {"DISPATCHER_LOGIN": "dispatcher-bot"}),
    ("login-from-the-token", {"CODEX_BOOKKEEPING_LOGIN": "pt-account"}),
    ("login-from-the-token-no-bookkeeping", {}),
    ("bookkeeping-is-the-login", {"DISPATCHER_LOGIN": "pt-account", "CODEX_BOOKKEEPING_LOGIN": "pt-account"}),
]


@needs_tools
@ON_WINDOWS
@pytest.mark.parametrize(("case", "env"), LOGIN_CASES, ids=[c for c, _ in LOGIN_CASES])
def test_ac3_ac5_resolve_dispatcher_login_gives_the_list_of_trusted_logins(tmp_path: Path, case: str,
                                                                          env: dict[str, str]) -> None:  # fmt: skip
    rc, out = bash(tmp_path, ("marker_block", "resolve_dispatcher_login"),
                   'DISPATCHER_LOGIN="${DISPATCHER_LOGIN:-}"; DISPATCHER_MARKER_LOGINS=""\n'
                   'resolve_dispatcher_login; echo "rc=$? login=$DISPATCHER_LOGIN list=$DISPATCHER_MARKER_LOGINS"',
                   env)  # fmt: skip
    login = env.get("DISPATCHER_LOGIN") or VIEWER
    owner = trusted_logins(login, env)
    assert rc == 0 and out == f"rc=0 login={login} list={owner}"
    # The Python callers of the same list.
    assert resolve_logins(_Viewer(env), "dispatcher", env) == owner
    assert whoami(_Viewer(env), env).fields["trusted"] == owner
    # A login set by the workflow asks GitHub for no login.
    gh_log = tmp_path / "gh.log"
    assert ("DISPATCHER_LOGIN" in env) is (not gh_log.exists() or "user" not in gh_log.read_text(encoding="utf-8"))


@needs_tools
@ON_WINDOWS
def test_ac3_an_unreadable_login_gives_no_list(tmp_path: Path) -> None:
    (tmp_path / "fail-user").write_text("", encoding="utf-8")
    rc, out = bash(tmp_path, ("marker_block", "resolve_dispatcher_login"),
                   'DISPATCHER_LOGIN=""; DISPATCHER_MARKER_LOGINS=""\n'
                   'resolve_dispatcher_login; echo "rc=$? list=$DISPATCHER_MARKER_LOGINS"')
    assert rc == 0 and out == "rc=1 list="
