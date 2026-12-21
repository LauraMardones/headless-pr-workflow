"""A used-up GitHub quota stops the invoke script's reads with a named cause (issue #838, spec #160 → E12).
"""

# Drives the real ``scripts/dispatcher-invoke.sh`` with the fakes in ``tests/dispatcher_fakes.py``. A wrapper
# around the fake ``gh`` fails one read the way ``gh`` does when the quota is used up (HTTP 403, "API rate limit
# exceeded") or with a ``502``. The line itself is built by ``hpw dispatcher rate-limit report`` (issue #812, see
# ``tests/test_dispatcher_rate_limit.py``); this file tests the call sites: one line per failed read on a quota
# error, none on another error, no session and no GitHub write afterwards.

from __future__ import annotations

import json
import os
import subprocess

import pytest

from tests.dispatcher_fakes import BASH, Dispatcher, needs_tools
from tests.phase_script_fakes import PhaseHarness

pytestmark = needs_tools

STORY = 500
OTHER = 501
PR = 900
HEAD = "a" * 40
RESET = "2026-12-25T12:00:00Z"
NEXT = "next: the first poll after the reset retries; no PO action needed"

WRAPPER = r"""#!/usr/bin/env bash
# Fails the reads whose arguments match $MOCK_DIR/quota_match from the $MOCK_DIR/quota_from-th such call on.
case "${1:-} ${2:-}" in
    "api rate_limit")
        echo "gh $*" >> "$MOCK_DIR/gh.log"
        [[ "$(cat "$MOCK_DIR/quota_kind")" == quota ]] \
            && echo '{"resources":{"core":{"limit":5000,"remaining":0,"reset":1798200000}}}' \
            || echo '{"resources":{"core":{"limit":5000,"remaining":5000,"reset":1798200000}}}'
        exit 0 ;;
esac
if [[ "$*" =~ $(cat "$MOCK_DIR/quota_match") ]]; then
    n=$(( $(cat "$MOCK_DIR/quota_calls" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$MOCK_DIR/quota_calls"
    if (( n >= $(cat "$MOCK_DIR/quota_from") )); then
        echo "gh $* (failed)" >> "$MOCK_DIR/gh.log"
        if [[ "$(cat "$MOCK_DIR/quota_kind")" == quota ]]; then
            echo "gh: API rate limit exceeded for user ID 1. If you reach out to GitHub Support (HTTP 403)" >&2
        else
            echo "gh: Bad Gateway (HTTP 502)" >&2
        fi
        exit 1
    fi
fi
exec bash "$(dirname "$0")/gh.real" "$@"
"""


@pytest.fixture
def d(tmp_path):
    return Dispatcher(tmp_path)


def fail_read(d: Dispatcher, match: str, kind: str, from_call: int = 1) -> None:
    """Fail the ``gh`` calls whose arguments match ``match``, from the ``from_call``-th on, as ``kind``: quota or 502."""
    gh = d.bin / "gh"
    gh.rename(d.bin / "gh.real")
    gh.write_text(WRAPPER, encoding="utf-8", newline="\n")
    gh.chmod(0o755)
    for name, value in (("quota_match", match), ("quota_kind", kind), ("quota_from", str(from_call))):
        (d.mock / name).write_text(value, encoding="utf-8")


def writes(d: Dispatcher) -> list[str]:
    """Every write the run made to GitHub: a board status, a posted comment, or a ``gh`` mutation."""
    calls = [line for line in d._log("gh.log") if " -X " in line or "--input" in line or "itemId=" in line]
    posted = [body for n in (STORY, OTHER, PR, PR + 1) for body in d.posted(n)]
    return calls + posted + d.board_writes


def rate_limit_lines(proc) -> list[str]:
    return [line for line in (proc.stdout + proc.stderr).splitlines() if line.startswith("[RATE LIMIT]")]


def in_flight_read(d: Dispatcher):
    d.add_story(STORY, "In review", executor="codex")
    d.add_pr(PR, STORY, draft=False, owned=True)
    d.set_gates(PR, "pass")
    fail_read(d, r"pulls\?state=open", "quota")
    return d.resume()


def facts_read(d: Dispatcher, kind: str):
    d.add_story(STORY, "In review", executor="codex")
    d.add_pr(PR, STORY, draft=False, owned=True)
    d.set_gates(PR, "pass")
    fail_read(d, r"issues\?state=open", kind, from_call=3)  # the first two listings are the board pre-sync and the in-flight read
    return d.resume()


def wip_read(d: Dispatcher, kind: str):
    files = "## Files affected\n\n- `scripts/a.sh`\n"
    d.add_story(STORY, "Ready to implement", body=files)
    d.add_session_at_work(OTHER, PR + 1, body=files)  # a session about to work on its draft PR holds a WIP place (#478)
    fail_read(d, rf"api repos/o/r/issues/{OTHER}$", kind)
    return d.run_issue(STORY)


def test_the_in_flight_read_names_the_quota_stop_and_starts_nothing(d):
    proc = in_flight_read(d)

    assert rate_limit_lines(proc) == [
        f"[RATE LIMIT] read open pull requests: GitHub API rate limit used up; resets {RESET}; {NEXT}"]
    assert d.sessions == [] and d.phases == [] and writes(d) == []


def test_the_in_flight_read_prints_no_rate_limit_line_for_a_502(d):
    d.add_story(STORY, "In review", executor="codex")
    d.add_pr(PR, STORY, draft=False, owned=True)
    d.set_gates(PR, "pass")
    fail_read(d, r"pulls\?state=open", "502")

    proc = d.resume()

    assert rate_limit_lines(proc) == []
    assert d.sessions == [] and d.phases == [] and writes(d) == []


def test_the_facts_read_names_the_quota_stop_and_starts_nothing(d):
    proc = facts_read(d, "quota")

    assert rate_limit_lines(proc) == [f"[RATE LIMIT] read the facts: GitHub API rate limit used up; resets {RESET}; {NEXT}"]
    assert d.sessions == [] and d.phases == [] and writes(d) == []


def test_the_facts_read_prints_no_rate_limit_line_for_a_502(d):
    proc = facts_read(d, "502")

    assert rate_limit_lines(proc) == []
    assert d.sessions == [] and d.phases == [] and writes(d) == []


def test_the_wip_preflight_read_names_the_quota_stop_and_starts_nothing(d):
    proc = wip_read(d, "quota")

    assert proc.returncode == 1
    assert rate_limit_lines(proc) == [
        f"[RATE LIMIT] WIP pre-flight read of #{OTHER}: GitHub API rate limit used up; resets {RESET}; {NEXT}"]
    assert f"could not read #{OTHER} for the WIP pre-flight of #{STORY}; /implement not started." in proc.stderr
    assert d.sessions == [] and writes(d) == []


def test_the_wip_preflight_read_prints_no_rate_limit_line_for_a_502(d):
    proc = wip_read(d, "502")

    assert proc.returncode == 1 and rate_limit_lines(proc) == []
    assert d.sessions == [] and writes(d) == []


# ── The writes and the session stop (issue #839) ─────────────────────────────

QUOTA_ERROR = "gh: API rate limit exceeded for user ID 1. If you reach out to GitHub Support (HTTP 403)"
BAD_GATEWAY = "gh: Bad Gateway (HTTP 502)"
INIT = {"type": "system", "subtype": "init", "apiKeySource": "none", "model": "fake"}


def session_failure(text: str) -> dict:
    return {"type": "result", "subtype": "error_during_execution", "is_error": True, "num_turns": 1,
            "duration_ms": 1000, "result": text}


def comment_write(d: Dispatcher, kind: str):
    """A failed /implement session whose blocker comment on the story is refused by GitHub as ``kind``."""
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY)
    d.claude_stream(INIT, session_failure("could not finish"), exit_code=1)
    fail_read(d, rf"issues/{STORY}/comments.*(POST|--input)|(POST|--input).*issues/{STORY}/comments", kind)
    return d.run_issue(STORY)


def test_the_comment_write_names_the_quota_stop_and_the_comment_it_could_not_write(d):
    proc = comment_write(d, "quota")

    assert rate_limit_lines(proc), proc.stderr
    line = rate_limit_lines(proc)[0]
    assert line.startswith("[RATE LIMIT] comment write: GitHub API rate limit used up — "), line
    assert f"#{STORY} ## Blocked Declaration" in line and f"resets {RESET}; {NEXT}" in line
    assert len(rate_limit_lines(proc)) == 1


def test_the_comment_write_prints_no_rate_limit_line_for_a_502(d):
    proc = comment_write(d, "502")

    assert "was not written" in proc.stderr and rate_limit_lines(proc) == []


def session_stop(d: Dispatcher, text: str):
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY)
    d.claude_stream(INIT, session_failure(text), exit_code=1)
    return d.run_issue(STORY)


def session_failures(d: Dispatcher) -> int:
    return sum(body.count("action=session-failed") for body in d.posted(STORY))


def test_a_session_that_stops_on_the_quota_names_that_cause_and_counts_as_before(tmp_path):
    for name in ("plain", "quota"):
        (tmp_path / name).mkdir()
    plain, quota = Dispatcher(tmp_path / "plain"), Dispatcher(tmp_path / "quota")
    fail_read(quota, r"matches nothing", "quota")  # only the quota reading: GET /rate_limit shows 0 left
    before = session_stop(plain, "could not finish")
    after = session_stop(quota, "API Error: 403 API rate limit exceeded")

    assert rate_limit_lines(before) == []
    assert rate_limit_lines(after) == [
        f"[RATE LIMIT] /implement #{STORY}: GitHub API rate limit used up; resets {RESET}; {NEXT}"]
    assert f"[SESSION ERROR] /implement #{STORY}" in after.stderr
    assert after.returncode == before.returncode
    assert session_failures(plain) == session_failures(quota) == 1


def test_a_session_that_stops_on_a_502_prints_no_rate_limit_line(d):
    proc = session_stop(d, "API Error: 502 Bad Gateway")

    assert rate_limit_lines(proc) == [] and "[SESSION ERROR]" in proc.stderr


# ── The merge and the cleanup scripts ────────────────────────────────────────

REPO = "o/r"
MERGE_PR = 77
CLEANUP_ISSUE = 12
GATE = "Merge gate: policy=pass(present_non_required), checks=absent-ok, approval=formal, threads=none, mergeable=yes, head=aaaaaaa"
RATE_LIMIT_BODY = {"resources": {"core": {"limit": 5000, "remaining": 0, "reset": 1798200000}}}


def gh_error_json(stderr: str) -> str:
    return json.dumps({"ok": False, "error": "gh-command-failed", "returncode": 1, "stderr": stderr})


def merge_run(tmp_path, error: str):
    h = PhaseHarness(tmp_path)
    h.fixture(f"repos/{REPO}/pulls/{MERGE_PR}/files", [{"filename": "src/a.py"}])
    h.fixture(f"repos/{REPO}/pulls/{MERGE_PR}",
              {"state": "open", "draft": False, "merged_at": None, "head": {"sha": HEAD, "ref": "claude/issue-1-x"}})
    h.fixture("user", {"login": "bot"})
    h.fixture(f"repos/{REPO}/issues/{MERGE_PR}/comments", [
        {"user": {"login": "bot"}, "body": f"<!-- hpw:dispatcher action=merge-owner pr={MERGE_PR} head={HEAD} -->"}])
    h.fixture("rate_limit", RATE_LIMIT_BODY)
    h.set("gate_line", GATE + "\n")
    h.set("hpw_merge-pr.json", gh_error_json(error))
    h.set("hpw_merge-pr.rc", "1")
    h.git("init", "-q", "-b", "main")
    h.git("commit", "-q", "--allow-empty", "-m", "init")
    return h, h.run("dispatcher-merge.sh", "--pr", str(MERGE_PR), "--repo", REPO)


def cleanup_run(tmp_path, error: str):
    h = PhaseHarness(tmp_path)
    h.fixture(f"repos/{REPO}/pulls/{MERGE_PR}", {"merged_at": "2026-10-13T00:00:00Z"})
    h.fixture("rate_limit", RATE_LIMIT_BODY)
    h.set("hpw_branch-cleanup.json", json.dumps({"ok": True, "deleted": [], "kept": [], "manual_commands": []}))
    h.set("hpw_post-merge-sync.stderr", error + "\n")
    h.set("hpw_post-merge-sync.rc", "1")
    return h, h.run("dispatcher-cleanup.sh", "--issue", str(CLEANUP_ISSUE), "--repo", REPO, "--pr", str(MERGE_PR))


def test_the_merge_names_the_quota_stop(tmp_path):
    h, proc = merge_run(tmp_path, QUOTA_ERROR)

    assert proc.returncode == 1 and "hpw merge-pr did not confirm a merge" in proc.stderr
    assert rate_limit_lines(proc) == [f"[RATE LIMIT] merge: GitHub API rate limit used up; resets {RESET}; {NEXT}"]
    assert h.posts == []


def test_the_merge_prints_no_rate_limit_line_for_a_502(tmp_path):
    h, proc = merge_run(tmp_path, BAD_GATEWAY)

    assert proc.returncode == 1 and "HTTP 502" in proc.stderr and rate_limit_lines(proc) == []


def test_the_cleanup_names_the_quota_stop(tmp_path):
    h, proc = cleanup_run(tmp_path, QUOTA_ERROR)

    assert proc.returncode == 1 and "post-merge-sync produced no report" in proc.stdout
    assert rate_limit_lines(proc) == [f"[RATE LIMIT] cleanup: GitHub API rate limit used up; resets {RESET}; {NEXT}"]


def test_the_cleanup_prints_no_rate_limit_line_for_a_502(tmp_path):
    h, proc = cleanup_run(tmp_path, BAD_GATEWAY)

    assert proc.returncode == 1 and rate_limit_lines(proc) == []


# ── The provoked run: every named step, in a throwaway copy ───────────────────


def remote_branch(tmp_path) -> tuple[str, str]:
    """A throwaway bare remote with one branch; its commit before the run."""
    remote = tmp_path / "remote.git"
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}
    subprocess.run(["git", "init", "-q", "--bare", "-b", "claude/issue-1-x", remote.as_posix()], check=True, env=env)
    work = tmp_path / "work"
    subprocess.run(["git", "clone", "-q", remote.as_posix(), work.as_posix()], check=True, env=env, capture_output=True)
    subprocess.run(["git", "-C", work.as_posix(), "commit", "-q", "--allow-empty", "-m", "work"], check=True, env=env)
    subprocess.run(["git", "-C", work.as_posix(), "push", "-q", "origin", "HEAD"], check=True, env=env, capture_output=True)
    return remote.as_posix(), remote_head(remote.as_posix())


def remote_head(remote: str) -> str:
    return subprocess.run(["git", "-C", remote, "rev-parse", "claude/issue-1-x"], check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.mark.parametrize("step", ["read open pull requests", "read the facts", "WIP pre-flight read", "merge", "cleanup",
                                  "comment write"])
def test_the_provoked_run_names_every_step_and_leaves_the_remote_branch_unchanged(tmp_path, step):
    (tmp_path / "t").mkdir()
    remote, before = remote_branch(tmp_path)
    if step == "read open pull requests":
        proc = in_flight_read(Dispatcher(tmp_path / "t"))
    elif step == "read the facts":
        proc = facts_read(Dispatcher(tmp_path / "t"), "quota")
    elif step == "WIP pre-flight read":
        proc = wip_read(Dispatcher(tmp_path / "t"), "quota")
    elif step == "merge":
        proc = merge_run(tmp_path / "t", QUOTA_ERROR)[1]
    elif step == "cleanup":
        proc = cleanup_run(tmp_path / "t", QUOTA_ERROR)[1]
    else:
        proc = comment_write(Dispatcher(tmp_path / "t"), "quota")

    lines = rate_limit_lines(proc)
    assert len(lines) == 1 and f"resets {RESET}; {NEXT}" in lines[0] and "GitHub API rate limit used up" in lines[0]
    assert lines[0].startswith(f"[RATE LIMIT] {step}") or step == "WIP pre-flight read" and "WIP pre-flight read of" in lines[0]
    assert remote_head(remote) == before
