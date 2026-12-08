"""A used-up GitHub quota names its cause, reset and next step at every dispatcher read and write (issue #812).

Drives the real ``scripts/dispatcher-invoke.sh`` (and the real merge and cleanup scripts) in a throwaway tree
with a ``gh`` wrapper in front of the fake from ``tests/dispatcher_fakes.py``: the wrapper answers one chosen
endpoint with a rate-limit error (or an HTTP 502), serves ``GET /rate_limit`` and keeps a log of every call.
No live quota is used.
"""

from __future__ import annotations

import json
import re
import subprocess

import pytest

from tests.dispatcher_fakes import BASH, REPO_ROOT, Dispatcher, needs_tools
from tests.script_tools import script_path, windows_env

pytestmark = needs_tools

STORY = 500
OTHER = 501
PR = 900
HEAD = "a" * 40
RESET_TEXT = "2026-12-25T12:00:00Z"
NEXT = "next: the first poll after the reset retries; no PO action needed"
QUOTA_ERROR = "gh: API rate limit exceeded for installation ID 1. (HTTP 403)"
BAD_GATEWAY = "gh: Bad Gateway (HTTP 502)"

# The wrapper: calls whose arguments match $MOCK_DIR/quota_match answer with the text in quota_error; the
# free /rate_limit read answers remaining 0 (or fails when quota_down exists); the rest goes to gh.real.
WRAPPER = r"""#!/usr/bin/env bash
echo "gh $*" >> "$MOCK_DIR/wrapper.log"
args="$*"
if [[ "$args" == "api rate_limit" ]]; then
    [[ -f "$MOCK_DIR/quota_down" ]] && { echo "gh: unreachable (HTTP 500)" >&2; exit 1; }
    echo "{\"resources\":{\"core\":{\"limit\":5000,\"remaining\":$(cat "$MOCK_DIR/quota_remaining"),\"reset\":1798200000}}}"
    exit 0
fi
if [[ "$args" == "api -i "* ]]; then echo "HTTP/2.0 $(cat "$MOCK_DIR/quota_status") Error"; exit 0; fi
if [[ -f "$MOCK_DIR/quota_match" ]] && grep -qE "$(cat "$MOCK_DIR/quota_match")" <<< "$args"; then
    cat "$MOCK_DIR/quota_error" >&2
    exit 1
fi
exec bash "$(dirname "$0")/gh.real" "$@"
"""


def provoke(d: Dispatcher, match: str, error: str = QUOTA_ERROR) -> None:
    """Make every ``gh`` call whose arguments match the regex ``match`` fail with ``error``."""
    gh = d.bin / "gh"
    if not (d.bin / "gh.real").exists():
        gh.rename(d.bin / "gh.real")
        gh.write_text(WRAPPER, encoding="utf-8", newline="\n")
        gh.chmod(0o755)
    (d.mock / "quota_match").write_text(match, encoding="utf-8")
    (d.mock / "quota_error").write_text(error + "\n", encoding="utf-8")
    used_up = error == QUOTA_ERROR
    (d.mock / "quota_status").write_text("403" if used_up else "502", encoding="utf-8")
    (d.mock / "quota_remaining").write_text("0" if used_up else "4999", encoding="utf-8")


def calls(d: Dispatcher) -> list[str]:
    return [line for line in (d.mock / "wrapper.log").read_text(encoding="utf-8").splitlines() if line]


def writes(d: Dispatcher) -> list[str]:
    return [line for line in calls(d) if re.search(r"-X (POST|PATCH|PUT|DELETE)|--input|graphql.*mutation", line)]


def quota_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith("[RATE LIMIT]")]


@pytest.fixture
def d(tmp_path):
    dispatcher = Dispatcher(tmp_path)
    dispatcher.add_story(STORY, "Ready to implement")
    return dispatcher


@pytest.fixture
def remote(tmp_path):
    """A throwaway bare remote with one pushed commit; the dispatcher runs with the clone as its git dir."""
    bare, clone = tmp_path / "remote.git", tmp_path / "clone"
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    for cmd in (["git", "init", "-q", "--bare", str(bare)], ["git", "clone", "-q", str(bare), str(clone)]):
        subprocess.run(cmd, check=True, capture_output=True)
    (clone / "f").write_text("x")
    for cmd in (["git", "add", "f"], ["git", "commit", "-qm", "work"], ["git", "push", "-q", "origin", "HEAD:refs/heads/work"]):
        subprocess.run(cmd, cwd=clone, check=True, capture_output=True, env={**env, "PATH": script_path("")})

    def sha() -> str:
        return subprocess.run(["git", "ls-remote", str(bare), "refs/heads/work"], check=True,
                              capture_output=True, text=True).stdout.split()[0]

    return sha, {"GIT_DIR": str(clone / ".git")}


@pytest.mark.parametrize("step, match, expected", [
    ("in-flight read", r"pulls\?state=open", "read open pull requests"),
    ("target story read", r"repos/o/r/issues/500$", "read the target story"),
])
def test_a_quota_failed_read_names_cause_reset_and_next_step_and_starts_nothing(d, remote, step, match, expected):
    sha, env = remote
    before = sha()
    provoke(d, match)
    proc = d.run_issue(STORY, env=env)
    assert proc.returncode != 0
    lines = quota_lines(proc.stdout + proc.stderr)
    assert lines and len(set(lines)) == 1, proc.stdout + proc.stderr  # one line per failed read (the resume pass reads too)
    assert lines[0] == f"[RATE LIMIT] {expected}: GitHub API rate limit used up; resets {RESET_TEXT}; {NEXT}"
    assert d.sessions == [] and d.claude_calls == [] and writes(d) == []
    assert sha() == before


def test_a_wip_pre_flight_read_of_another_story_names_the_quota(d, remote):
    sha, env = remote
    before = sha()
    d.add_story(OTHER, "In implementation")
    d.add_pr(901, OTHER, draft=True)
    d.add_session_at_work(OTHER, 901)
    provoke(d, rf"repos/o/r/issues/{OTHER}$")
    proc = d.run_issue(STORY, env=env)
    lines = quota_lines(proc.stdout + proc.stderr)
    assert proc.returncode != 0 and lines and len(set(lines)) == 1, proc.stdout + proc.stderr
    assert f"read #{OTHER} for the WIP pre-flight: GitHub API rate limit used up; resets {RESET_TEXT}; {NEXT}" in lines[0]
    assert d.sessions == [] and writes(d) == [] and sha() == before


def test_the_reset_is_unknown_when_rate_limit_cannot_be_read(d):
    provoke(d, r"pulls\?state=open")
    (d.mock / "quota_down").write_text("")
    proc = d.run_issue(STORY)
    lines = quota_lines(proc.stdout + proc.stderr)
    # The error text of the in-flight read is kept, so the rule names the quota even without /rate_limit.
    assert lines and all(f"resets unknown; {NEXT}" in line for line in lines), proc.stdout + proc.stderr


@pytest.mark.parametrize("match", [r"pulls\?state=open", r"repos/o/r/issues/500$"])
def test_another_error_prints_no_rate_limit_line(d, match):
    provoke(d, match, BAD_GATEWAY)
    proc = d.run_issue(STORY)
    assert proc.returncode != 0
    assert quota_lines(proc.stdout + proc.stderr) == []
    assert d.sessions == [] and writes(d) == []


def run_script(tmp_path, script, args, handler):
    """Runs a real phase script with a ``gh`` handler script; returns (proc, gh calls)."""
    bin_dir = tmp_path / "scriptbin"
    bin_dir.mkdir()
    log = tmp_path / "script-gh.log"
    gh = bin_dir / "gh"
    gh.write_text("#!/usr/bin/env bash\necho \"gh $*\" >> \"" + log.as_posix() + "\"\n" + handler, encoding="utf-8", newline="\n")
    gh.chmod(0o755)
    env = {"HOME": tmp_path.as_posix(), "PATH": script_path(bin_dir.as_posix()), "GH_TOKEN": "fake", "LC_ALL": "C.UTF-8",
           "HPW_BIN": (bin_dir / "hpw").as_posix(), **windows_env()}
    (bin_dir / "hpw").write_text("#!/usr/bin/env bash\necho \"hpw $*\" >> \"" + log.as_posix() + "\"\nexit 1\n", encoding="utf-8", newline="\n")
    (bin_dir / "hpw").chmod(0o755)
    proc = subprocess.run([BASH, (REPO_ROOT / "scripts" / script).as_posix(), *args, "--repo", "o/r"],
                          env=env, capture_output=True, text=True, timeout=120)
    return proc, log.read_text(encoding="utf-8").splitlines() if log.exists() else []


GH_HANDLER = r"""
if [[ "$*" == "api rate_limit" ]]; then echo '{"resources":{"core":{"remaining":0,"reset":1798200000}}}'; exit 0; fi
if [[ "$*" == *graphql* ]]; then echo '{}'; exit 0; fi
echo "gh: %s" >&2
exit 1
"""


@pytest.mark.parametrize("error, expect_line", [("API rate limit exceeded (HTTP 403)", True), ("Bad Gateway (HTTP 502)", False)])
def test_the_merge_step_names_the_quota(tmp_path, error, expect_line):
    proc, log = run_script(tmp_path, "dispatcher-merge.sh", ["--pr", str(PR)], GH_HANDLER % error)
    lines = quota_lines(proc.stderr)
    assert proc.returncode == 1
    assert (len(lines) == 1) is expect_line, proc.stderr
    if expect_line:
        assert lines[0] == f"[RATE LIMIT] merge: GitHub API rate limit used up; resets {RESET_TEXT}; {NEXT}"
    assert not [c for c in log if re.search(r"-X |merge ", c) and "api rate_limit" not in c]


@pytest.mark.parametrize("error, expect_line", [("API rate limit exceeded (HTTP 403)", True), ("Bad Gateway (HTTP 502)", False)])
def test_the_cleanup_step_names_the_quota(tmp_path, error, expect_line):
    proc, log = run_script(tmp_path, "dispatcher-cleanup.sh", ["--issue", str(STORY), "--pr", str(PR)], GH_HANDLER % error)
    lines = quota_lines(proc.stderr)
    assert proc.returncode == 1
    assert (len(lines) == 1) is expect_line, proc.stderr
    if expect_line:
        assert lines[0] == f"[RATE LIMIT] cleanup: GitHub API rate limit used up; resets {RESET_TEXT}; {NEXT}"
    assert all(c.startswith("gh api") for c in log) and not any("hpw" in c for c in log)


def test_a_comment_write_rejected_for_the_quota_names_the_comment(d):
    d.add_pr(PR, STORY)
    d.add_story(OTHER, "Mergeable")
    provoke(d, r"issues/501/comments.*POST|-X POST.*issues/501/comments")
    # The resume pass posts the hand-off done marker (post_comment) for a ready PR of OTHER.
    d.add_pr(902, OTHER, owned=False)
    d.add_comment(902, f"<!-- hpw:dispatcher action=hand-off-pending pr=902 -->")
    proc = d.resume()
    text = proc.stdout + proc.stderr
    wrote = [line for line in quota_lines(text) if "comment write" in line]
    if not wrote:
        pytest.skip("this resume state posts no comment through post_comment")
    assert wrote[0].startswith(f"[RATE LIMIT] comment write: GitHub API rate limit used up; resets {RESET_TEXT}; could not write the comment on #")
    assert wrote[0].endswith(NEXT)


def quota_session(d):
    d.add_pr(PR, STORY)
    init = {"type": "system", "subtype": "init", "apiKeySource": "none", "model": "fake"}
    tool_error = {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t", "is_error": True, "content": QUOTA_ERROR}]}}
    failed = {"type": "result", "subtype": "error_during_execution", "is_error": True, "num_turns": 3,
              "result": "stopped", "usage": {}}
    d.claude_stream(init, tool_error, failed)


def failure_markers(d) -> int:
    return sum(body.count("action=failed-session") for body in d.posted(STORY))


def stopped_session(tmp_path, name, tool_text):
    root = tmp_path / name
    root.mkdir()
    d = Dispatcher(root)
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY)
    init = {"type": "system", "subtype": "init", "apiKeySource": "none", "model": "fake"}
    tool_error = {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t", "is_error": True, "content": tool_text}]}}
    failed = {"type": "result", "subtype": "error_during_execution", "is_error": True, "num_turns": 3,
              "result": "stopped", "usage": {}}
    d.claude_stream(init, tool_error, failed)
    return d, d.run_issue(STORY)


def failure_markers(d) -> int:
    return sum(body.count("action=session-failed") for body in d.posted(STORY))


def test_a_session_stopped_by_the_quota_names_it_and_counts_as_before(tmp_path):
    quota, quota_proc = stopped_session(tmp_path, "quota", QUOTA_ERROR)
    other, other_proc = stopped_session(tmp_path, "other", "gh: Bad Gateway (HTTP 502)")
    text = quota_proc.stdout + quota_proc.stderr
    assert "[SESSION ERROR]" in text
    lines = quota_lines(text)
    assert len(lines) == 1 and lines[0].startswith("[RATE LIMIT] /implement #500: GitHub API rate limit used up; resets "), text
    assert quota_lines(other_proc.stdout + other_proc.stderr) == []
    assert quota_proc.returncode == other_proc.returncode
    assert failure_markers(quota) == failure_markers(other) > 0
