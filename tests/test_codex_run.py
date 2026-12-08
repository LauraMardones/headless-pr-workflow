"""Tests for scripts/codex-run.sh, the scheduled WSL 2 launcher of the local Codex worker (issue #788).

The launcher runs from a copy of the script next to fake ``codex-worker.sh`` and ``codex-allowance.sh``
scripts, with a fake ``codex`` first on ``PATH``: no network, no real ``codex``, ``gh`` or WSL. Each fake
appends one line to a log naming the tokens it can see (never their values), so the order of the steps and
the token boundary can be read back.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from tests.script_tools import BASH, requires, run_tree, script_path, windows_env

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "codex-run.sh"
REPO = "o/r"

TOKENS = {
    "GH_TOKEN": "gh-secret-value-788",
    "CLAUDE_CODE_OAUTH_TOKEN": "claude-secret-value-788",
    "OPENAI_API_KEY": "openai-secret-value-788",
    "CODEX_API_KEY": "codex-secret-value-788",
    "ANTHROPIC_API_KEY": "anthropic-secret-value-788",  # any *_API_KEY name stays out of the session
}

SEEN = ('for v in GH_TOKEN CLAUDE_CODE_OAUTH_TOKEN OPENAI_API_KEY CODEX_API_KEY ANTHROPIC_API_KEY; do '
        '[ -n "${!v:-}" ] && printf " has:%s" "$v"; done')

FAKE_ALLOWANCE = f"""#!/usr/bin/env bash
{{ printf 'allowance %s' "$*"; {SEEN}; printf '\\n'; }} >> "$FAKE_LOG"
exit "${{FAKE_ALLOWANCE_EXIT:-0}}"
"""

FAKE_WORKER = f"""#!/usr/bin/env bash
{{ printf 'worker %s' "$*"; {SEEN}; printf '\\n'; }} >> "$FAKE_LOG"
printf '%s\\n' "$FAKE_CLAIM_LINE"
exit "${{FAKE_CLAIM_EXIT:-0}}"
"""

FAKE_CODEX = f"""#!/usr/bin/env bash
{{ printf 'codex %s' "$1"; {SEEN}; printf '\\n'; }} >> "$FAKE_LOG"
printf '%s' "${{!#}}" > "$FAKE_PROMPT"
printf '%s\\n' "$@" > "$FAKE_ARGS"
if [ -n "${{FAKE_CODEX_SLEEP:-}}" ]; then exec sleep "$FAKE_CODEX_SLEEP"; fi
exit "${{FAKE_CODEX_EXIT:-0}}"
"""

INVOCATION = {
    "fix_round": None, "repo": REPO, "issue": 5, "attempt": 1, "owner": "po-laptop", "run": "r1",
    "command": "implement", "command_file": ".claude/commands/implement.md", "branch_prefix": "codex/issue-5-",
    "resume": None,
    "progress": f"scripts/codex-worker.sh progress --repo {REPO} --issue 5 --attempt 1 --run r1 --branch <branch> --head <full-sha> [--pr <n>]",
    "finish": f"scripts/codex-worker.sh finish --repo {REPO} --issue 5 --attempt 1 --run r1 --result done --head <full-sha> | --result wait --reason <word> [--until <iso>]",
}  # fmt: skip


def claim_line(result: str, **fields) -> str:
    ok = result in ("claimed", "continued", "dry-run")
    return json.dumps({"ok": ok, "block": "codex-worker", "operation": "claim", "result": result, "error": None,
                       **fields})  # fmt: skip


def _write(path: Path, text: str, executable: bool = False) -> None:
    path.write_bytes(text.encode("utf-8"))
    if executable:
        path.chmod(0o755)


@pytest.fixture
def launcher(tmp_path):
    """A checkout with the real launcher and fake neighbours; ``run`` starts it and returns the outcome."""

    scripts = tmp_path / "checkout" / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy(SCRIPT, scripts / "codex-run.sh")
    _write(scripts / "codex-allowance.sh", FAKE_ALLOWANCE)
    _write(scripts / "codex-worker.sh", FAKE_WORKER)
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    _write(fake_bin / "codex", FAKE_CODEX, executable=True)
    home = tmp_path / "home"
    home.mkdir()
    subprocess.run(["git", "init", "-q", str(tmp_path / "checkout")], check=True)
    log, prompt, args_file = tmp_path / "steps.log", tmp_path / "prompt.txt", tmp_path / "args.txt"

    class Run:
        def __init__(self, proc: subprocess.CompletedProcess, seconds: float):
            self.code, self.out, self.err, self.seconds = proc.returncode, proc.stdout, proc.stderr, seconds
            self.steps = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
            self.prompt = prompt.read_text(encoding="utf-8") if prompt.exists() else None
            self.args = args_file.read_text(encoding="utf-8").splitlines()[:-1] if args_file.exists() else None

        def step(self, name: str) -> list[str]:
            return [s for s in self.steps if s.startswith(name + " ")]

    def run(line: str, *args: str, claim_exit: int = 0, script: Path | None = None, **env) -> Run:
        full_env = {**windows_env(), **TOKENS, "PATH": script_path(str(fake_bin)), "HOME": home.as_posix(),
                    "HPW_REPO": REPO, "FAKE_LOG": log.as_posix(), "FAKE_PROMPT": prompt.as_posix(),
                    "FAKE_ARGS": args_file.as_posix(),
                    "FAKE_CLAIM_LINE": line, "FAKE_CLAIM_EXIT": str(claim_exit), **env}  # fmt: skip
        start = time.monotonic()
        proc = run_tree([BASH, str(script or scripts / "codex-run.sh"), *args], timeout=120,
                        capture_output=True, text=True, env=full_env)  # fmt: skip
        return Run(proc, time.monotonic() - start)

    run.checkout = tmp_path / "checkout"
    run.home = home
    return run


pytestmark = requires("bash", "jq")


# ── AC 1: allowance read and claim, outside the sandbox, before any codex exec ──


def test_a_claimed_item_runs_the_allowance_read_then_the_claim_then_one_codex_exec(launcher):
    r = launcher(claim_line("claimed", issue=5, attempt=1, invocation=INVOCATION))
    assert r.code == 0, r.out + r.err
    assert [s.split(" ")[0] for s in r.steps] == ["allowance", "worker", "codex"]
    assert r.steps[0].startswith("allowance read")
    assert r.steps[1].startswith(f"worker claim --repo {REPO}") and "--dry-run" not in r.steps[1]
    assert r.steps[2].startswith("codex exec")
    assert "codex-run: allowance read: ok" in r.out and "codex-run: claim: claimed #5" in r.out
    assert "codex-run: codex exec: started for #5" in r.out and "codex-run: codex exec: ended (exit 0)" in r.out


def test_the_repository_defaults_to_the_hpw_repository(launcher):
    r = launcher(claim_line("idle", skipped=[]), HPW_REPO="")
    assert r.step("worker") == ["worker claim --repo LauraMardones/headless-pr-workflow has:GH_TOKEN "
                                "has:CLAUDE_CODE_OAUTH_TOKEN has:OPENAI_API_KEY has:CODEX_API_KEY "
                                "has:ANTHROPIC_API_KEY"]  # fmt: skip


# ── AC 2: no codex exec for idle, a refusal, an unreadable or timed-out check, or a dry run ──


@pytest.mark.parametrize("line, exit_code, words", [
    (claim_line("idle", skipped=[]), 1, "claim: idle"),
    (claim_line("waiting", skipped=[{"issue": 5, "reason": "codex-reserve"}]), 1, "claim: waiting (#5 codex-reserve)"),
    (claim_line("waiting", skipped=[{"issue": 5, "reason": "allowance-unreadable"}]), 1, "#5 allowance-unreadable"),
    (claim_line("waiting", skipped=[{"issue": 5, "reason": "eligibility-unreadable"}]), 1, "#5 eligibility-unreadable"),
    (claim_line("refused", reason="api-key-set", error="check environment: OPENAI_API_KEY is set; unset it"), 1,
     "claim: refused (api-key-set; check environment: OPENAI_API_KEY is set; unset it)"),
])  # fmt: skip
def test_no_session_starts_when_the_claim_has_no_item(launcher, line, exit_code, words):
    r = launcher(line, claim_exit=exit_code)
    assert r.code == 0, r.out + r.err
    assert r.step("codex") == [] and r.prompt is None
    assert words in r.out and "codex-run: codex exec not started" in r.out


def test_a_dry_run_passes_dry_run_to_the_claim_and_starts_no_session(launcher):
    r = launcher(claim_line("dry-run", issue=5, attempt=1, invocation=INVOCATION), "--dry-run")
    assert r.code == 0, r.out + r.err
    assert r.step("worker")[0].startswith(f"worker claim --repo {REPO} --dry-run")
    assert r.step("codex") == [] and "claim: dry-run #5 (nothing written to GitHub)" in r.out


def test_a_failed_allowance_read_still_lets_the_claim_record_the_wait_and_exits_non_zero(launcher):
    r = launcher(claim_line("waiting", skipped=[{"issue": 5, "reason": "allowance-unreadable"}]), claim_exit=1,
                 FAKE_ALLOWANCE_EXIT="1")  # fmt: skip
    assert r.code == 1
    assert [s.split(" ")[0] for s in r.steps] == ["allowance", "worker"]
    assert "allowance read: failed (exit 1)" in r.out and "#5 allowance-unreadable" in r.out


@pytest.mark.parametrize("line, exit_code", [
    (claim_line("unreadable", error="read the board: HTTP 502"), 3),
    (claim_line("failed", error="write the claim"), 1),
    ("not json", 1),
    ("", 0),
    (claim_line("claimed", issue=5), 0),  # claimed without an invocation
])  # fmt: skip
def test_an_unreadable_or_failed_claim_starts_no_session_and_exits_non_zero(launcher, line, exit_code):
    r = launcher(line, claim_exit=exit_code)
    assert r.code == 1
    assert r.step("codex") == [] and "codex exec not started" in r.out


# ── AC 3: one codex exec with the invocation JSON in the prompt ──


def test_the_invocation_json_reaches_the_prompt_once(launcher):
    r = launcher(claim_line("continued", issue=5, attempt=1, invocation=INVOCATION))
    assert r.code == 0 and len(r.step("codex")) == 1
    assert json.dumps(INVOCATION, separators=(",", ":")) in r.prompt
    for word in ("invocation.command_file", "invocation.resume", "invocation.progress", "invocation.finish",
                 "do not run `claim` again", "never open a new branch or PR"):
        assert word in r.prompt, word


def test_a_failing_session_exits_with_its_code(launcher):
    r = launcher(claim_line("claimed", issue=5, attempt=1, invocation=INVOCATION), FAKE_CODEX_EXIT="7")
    assert r.code == 7 and "codex exec: failed (exit 7)" in r.out


# ── issue #828: git write in the sandbox, approval never, no wider sandbox ──


def test_codex_exec_gets_the_git_directory_writable_and_approval_never(launcher):
    r = launcher(claim_line("claimed", issue=5, attempt=1, invocation=INVOCATION))
    git_dir = (launcher.checkout / ".git").resolve().as_posix()
    assert r.args[0] == "exec"
    assert r.args[r.args.index("--add-dir") + 1] == git_dir
    assert 'approval_policy="never"' in r.args and r.args[r.args.index("-c") + 1] == 'approval_policy="never"'
    assert f"git directory {git_dir} writable, approval never" in r.out


def test_the_writable_directory_is_the_common_git_directory_of_a_linked_worktree(launcher, tmp_path):
    main = tmp_path / "main-clone"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q", str(main)], check=True)
    subprocess.run([*git, "-C", str(main), "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    subprocess.run([*git, "-C", str(main), "worktree", "add", "-q", str(launcher.checkout / "wt")], check=True)
    # the launcher's own checkout stays a repository of its own; run it from inside the worktree
    scripts = launcher.checkout / "wt" / "scripts"
    scripts.mkdir()
    for name in ("codex-run.sh", "codex-allowance.sh", "codex-worker.sh"):
        shutil.copy(launcher.checkout / "scripts" / name, scripts / name)
    r = launcher(claim_line("claimed", issue=5, attempt=1, invocation=INVOCATION), script=scripts / "codex-run.sh")
    assert r.args[r.args.index("--add-dir") + 1] == (main / ".git").resolve().as_posix()


def test_the_launcher_widens_neither_the_sandbox_nor_the_network(launcher):
    r = launcher(claim_line("claimed", issue=5, attempt=1, invocation=INVOCATION))
    joined = " ".join(r.args)
    for banned in ("danger-full-access", "--dangerously-bypass-approvals-and-sandbox", "--sandbox", "-s ",
                   "--full-auto", "network", "http", ".com"):
        assert banned not in joined, banned
    text = SCRIPT.read_text(encoding="utf-8")
    for banned in ("danger-full-access", "dangerously-bypass", "codeload", "pypi.org"):
        assert banned not in text.replace("`danger-full-access`", ""), banned


def test_no_git_directory_means_no_session(launcher):
    shutil.rmtree(launcher.checkout / ".git")
    r = launcher(claim_line("claimed", issue=5, attempt=1, invocation=INVOCATION), GIT_CEILING_DIRECTORIES=launcher.checkout.parent.as_posix())
    assert r.code == 1 and r.step("codex") == [] and "cannot find the git directory" in r.out


# ── AC 4 and AC 5: API keys and the Claude token never reach codex exec; GH_TOKEN does ──


def test_the_session_gets_gh_token_only_and_the_claim_keeps_the_claude_token(launcher):
    r = launcher(claim_line("claimed", issue=5, attempt=1, invocation=INVOCATION))
    assert r.step("codex") == ["codex exec has:GH_TOKEN"]
    assert "has:CLAUDE_CODE_OAUTH_TOKEN" in r.step("worker")[0]
    assert "has:CLAUDE_CODE_OAUTH_TOKEN" in r.step("allowance")[0]


def test_no_token_value_appears_in_any_output_or_the_prompt(launcher):
    r = launcher(claim_line("claimed", issue=5, attempt=1, invocation=INVOCATION))
    for value in TOKENS.values():
        assert value not in r.out and value not in r.err and value not in r.prompt
        assert value not in "\n".join(r.steps)


# ── AC 6: the four-hour bound ──


def test_the_default_bound_is_four_hours():
    text = SCRIPT.read_text(encoding="utf-8")
    assert "DEFAULT_TIMEOUT=14400" in text and 'timeout --kill-after=60 "$TIMEOUT"' in text


@pytest.mark.skipif(os.name == "nt", reason="Git Bash's timeout cannot stop a Windows child process tree reliably")
def test_a_session_that_reaches_the_bound_is_stopped_and_exits_non_zero(launcher):
    r = launcher(claim_line("claimed", issue=5, attempt=1, invocation=INVOCATION), CODEX_RUN_TIMEOUT_SECONDS="1",
                 FAKE_CODEX_SLEEP="30")  # fmt: skip
    assert r.code == 124 and r.seconds < 20
    assert "stopped at the 1s bound; the claim lease and the worker's recovery resume #5" in r.out


@pytest.mark.parametrize("value", ["0", "abc", "-5", "1.5"])
def test_an_invalid_bound_starts_nothing(launcher, value):
    r = launcher(claim_line("claimed", issue=5, attempt=1, invocation=INVOCATION), CODEX_RUN_TIMEOUT_SECONDS=value)
    assert r.code == 2 and r.steps == []


# ── the script itself and the ~/.hpw/codex-run.sh link ──


def test_an_unknown_argument_is_a_usage_error(launcher):
    r = launcher(claim_line("idle"), "--now")
    assert r.code == 2 and "usage:" in r.err and r.steps == []


@pytest.mark.skipif(os.name == "nt", reason="symbolic links need extra rights on Windows")
def test_the_hpw_link_runs_the_repository_script(launcher):
    link = launcher.home / ".hpw" / "codex-run.sh"
    link.parent.mkdir()
    link.symlink_to(launcher.checkout / "scripts" / "codex-run.sh")
    r = launcher(claim_line("idle", skipped=[]), script=link)
    assert r.code == 0 and [s.split(" ")[0] for s in r.steps] == ["allowance", "worker"]


def test_the_script_is_executable_with_lf_endings():
    assert b"\r" not in SCRIPT.read_bytes()
    mode = subprocess.run(["git", "ls-files", "-s", "scripts/codex-run.sh"], cwd=REPO_ROOT, capture_output=True,
                          text=True, check=True).stdout.split(" ")[0]  # fmt: skip
    assert mode == "100755"
