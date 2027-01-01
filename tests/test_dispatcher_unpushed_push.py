"""A stopped dispatcher /implement session's unpushed commits reach the remote (issue #511).

Drives the real ``scripts/dispatcher-invoke.sh`` with the fakes in ``tests/dispatcher_fakes.py``;
``git`` is the real one, pointed (``GIT_DIR`` / ``GIT_WORK_TREE``) at a work clone with a bare
local remote, so the runner checkout is never touched.
"""

from __future__ import annotations

import subprocess

import pytest

from tests.dispatcher_fakes import PO, Dispatcher, needs_tools

pytestmark = needs_tools

STORY = 500
PR = 900
HEAD = "a" * 40
BRANCH = f"claude/issue-{STORY}-the-story"
PUSHED_NOTE = ("pytest was not run on the pushed head; a draft PR with a red or missing pytest check "
               "is the normal state during implementation")
EXTERNAL = "## Blocked Declaration\nType: external\nDeclared by: dispatcher\nBlocks: #500"
LIMITED = ({"type": "system", "subtype": "init", "apiKeySource": "none", "model": "fake"},
           {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1760000000}},
           {"type": "result", "subtype": "error_during_execution", "is_error": True, "num_turns": 2,
            "duration_ms": 1000, "result": "limit reached", "error": "rate_limit"})


def git(cwd, *args):
    out = subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


class Repo:
    """A work clone of a bare remote; ``env`` points the dispatcher's git at it."""

    def __init__(self, tmp_path, branch=BRANCH, upstream=True):
        self.remote = tmp_path / "remote.git"
        self.work = tmp_path / "work"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.remote)], check=True)
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.work)], check=True)
        git(self.work, "remote", "add", "origin", str(self.remote))
        (self.work / "f.txt").write_text("base\n")
        git(self.work, "add", "f.txt")
        git(self.work, "commit", "-qm", "base")
        git(self.work, "push", "-q", "origin", "main")
        if branch != "main":
            git(self.work, "checkout", "-q", "-b", branch)
            if upstream:
                git(self.work, "push", "-q", "-u", "origin", branch)
        self.env = {"GIT_DIR": str(self.work / ".git"), "GIT_WORK_TREE": str(self.work)}

    def commit(self, name="x"):
        (self.work / f"{name}.txt").write_text(name)
        git(self.work, "add", f"{name}.txt")
        git(self.work, "commit", "-qm", f"commit {name}")

    def script(self, *names):
        """Bash for a session script: commit ``names`` in the work clone."""
        return "".join(f'cd "{self.work}" && echo {n} > {n}.txt && git add {n}.txt && '
                       f'git -c user.email=t@t -c user.name=t commit -qm "commit {n}"\n' for n in names)

    def remote_has(self, branch=BRANCH):
        out = subprocess.run(["git", "-C", str(self.remote), "rev-parse", "--verify", "-q", branch],
                             capture_output=True, text=True)
        return out.stdout.strip() if out.returncode == 0 else None

    def head(self):
        return git(self.work, "rev-parse", "HEAD")

    def head_files(self):
        return git(self.work, "ls-tree", "-r", "--name-only", "HEAD")

    def branch(self):
        return git(self.work, "rev-parse", "--abbrev-ref", "HEAD")


def blocker(d):
    return next(c for c in d.posted(STORY) if c.startswith("## Blocked Declaration"))


def state_line(body):
    return next(line for line in body.splitlines() if line.startswith("State of in-progress work:"))


@pytest.fixture
def e1(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Ready to implement")
    d.fail("implement")
    return d


@pytest.fixture
def lim(tmp_path):
    """A story whose session stops at the provider usage limit (no ``fail``: the stream ends it)."""

    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Ready to implement")
    d.claude_stream(*LIMITED, exit_code=1)
    return d


def run_e1(d, repo, **kw):
    return d.run_issue(STORY, env=repo.env, **kw)


def test_ac1_ac12_error_stop_pushes_the_commits_and_names_the_count(e1, tmp_path):
    """Regression (AC 12): on main as it was, the commit stayed local and the blocker named no count."""

    repo = Repo(tmp_path)
    e1.on_failed_session("implement", repo.script("one", "two"))

    proc = run_e1(e1, repo)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert repo.remote_has() == repo.head()
    state = state_line(blocker(e1))
    assert "2 commit(s) pushed" in state and f"branch {BRANCH}" in state and repo.head()[:7] in state
    assert "no uncommitted changes" in state and PUSHED_NOTE in state  # AC 9
    assert f"[SESSION PUSH] #{STORY}: pushed 2 commit(s) to {BRANCH}" in proc.stderr


def test_ac3_nothing_pending_pushes_nothing(e1, tmp_path):
    repo = Repo(tmp_path)
    before = repo.remote_has()

    proc = run_e1(e1, repo)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    state = state_line(blocker(e1))
    assert "none pending" in state and PUSHED_NOTE not in state
    assert repo.remote_has() == before
    assert f"[SESSION PUSH] #{STORY}: none pending" in proc.stderr


def test_ac4_a_branch_without_a_remote_branch_is_pushed_with_an_upstream(e1, tmp_path):
    repo = Repo(tmp_path, upstream=False)
    e1.on_failed_session("implement", repo.script("one"))
    assert repo.remote_has() is None

    proc = run_e1(e1, repo)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert repo.remote_has() == repo.head()
    assert git(repo.work, "rev-parse", "--abbrev-ref", "@{upstream}") == f"origin/{BRANCH}"
    assert "1 commit(s) pushed" in state_line(blocker(e1)) and f"branch {BRANCH}" in state_line(blocker(e1))


def test_ac5_a_refused_push_keeps_the_exit_code_and_posts_the_blocker(e1, tmp_path):
    repo = Repo(tmp_path)
    hook = repo.remote / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho 'refused by the test remote' >&2\nexit 1\n")
    hook.chmod(0o755)
    e1.on_failed_session("implement", repo.script("one"))
    before = repo.remote_has()

    proc = run_e1(e1, repo)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    state = state_line(blocker(e1))
    assert "push failed:" in state and "1 commit(s) not on the remote" in state and PUSHED_NOTE not in state
    assert repo.remote_has() == before
    assert "[SESSION PUSH] #500: push failed:" in proc.stderr
    assert proc.stderr.count("[SESSION PUSH]") == 1  # no retry loop


def test_ac6_uncommitted_changes_are_named_and_left_alone(e1, tmp_path):
    repo = Repo(tmp_path)
    e1.on_failed_session("implement", repo.script("one") + f'echo wip > "{repo.work}/wip.txt"\n'
                         f'echo changed >> "{repo.work}/f.txt"\n')

    proc = run_e1(e1, repo)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "uncommitted changes were left in the working tree" in state_line(blocker(e1))
    status = git(repo.work, "status", "--porcelain")
    assert "?? wip.txt" in status and "M f.txt" in status
    assert git(repo.work, "rev-list", "--count", "HEAD") == "2"  # nothing was committed by the dispatcher
    assert (repo.remote_has() == repo.head())


@pytest.mark.parametrize("branch", ["main", "claude/issue-5000-other", "claude/other-work", "claude/issue-50"])
def test_ac7_a_branch_that_is_not_the_story_branch_is_not_pushed(e1, tmp_path, branch):
    repo = Repo(tmp_path, branch=branch)
    e1.on_failed_session("implement", repo.script("one"))
    before = repo.remote_has(branch)

    proc = run_e1(e1, repo)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "no story branch checked out; nothing pushed" in state_line(blocker(e1))
    assert repo.remote_has(branch) == before


def test_ac7_a_detached_head_is_not_pushed(e1, tmp_path):
    repo = Repo(tmp_path)
    git(repo.work, "checkout", "-q", "--detach")
    e1.on_failed_session("implement", repo.script("one"))

    proc = run_e1(e1, repo)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "no story branch checked out; nothing pushed" in state_line(blocker(e1))
    assert repo.remote_has() != repo.head()


def test_ac2_ac10_a_usage_limit_stop_pushes_and_is_no_failed_session(lim, tmp_path):
    e1 = lim
    repo = Repo(tmp_path)
    e1.add_pr(PR, STORY, draft=True)
    e1.on_session("implement", repo.script("one"))

    proc = run_e1(e1, repo)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert repo.remote_has() == repo.head()
    pause = e1.posted(STORY)[0]
    assert pause.startswith("## Paused at a provider usage limit")
    assert "- Pushed when the session stopped: 1 commit(s) pushed, no uncommitted changes" in pause
    assert PUSHED_NOTE in pause
    assert not any(c.startswith("## Blocked Declaration") for c in e1.posted(STORY))
    assert "[FAILURE STOP] recorded" not in proc.stdout  # record_failed_session was not called


def test_ac2_a_usage_limit_stop_with_nothing_pending_says_so(lim, tmp_path):
    e1 = lim
    repo = Repo(tmp_path)

    proc = run_e1(e1, repo)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "- Pushed when the session stopped: none pending, no uncommitted changes" in e1.posted(STORY)[0]


def test_ac10_the_merge_owner_marker_names_the_pushed_head_after_an_error_stop(tmp_path):
    """The PR head moves with the push (the fake PR is moved by the session script); the marker names it."""

    d = Dispatcher(tmp_path)
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY, draft=True)
    d.set_pytest(HEAD, "success", completed_at="2026-10-13T10:05:00Z")
    d.add_comment(STORY, EXTERNAL)
    d.add_comment(STORY, "/unblock", login=PO)
    repo = Repo(tmp_path)
    new = "b" * 40
    d.fail("implement")
    d.on_failed_session("implement", repo.script("one") + (
        f"jq 'map(if .number == {PR} then .head.sha = \"{new}\" else . end)' \"$MOCK_DIR/pulls.json\" "
        f"> \"$MOCK_DIR/p.tmp\" && mv \"$MOCK_DIR/p.tmp\" \"$MOCK_DIR/pulls.json\"\n"))

    proc = d.resume(env=repo.env)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert repo.remote_has() == repo.head()
    assert "1 commit(s) pushed" in state_line(blocker(d))
    assert any(f"action=merge-owner pr={PR} head={new}" in c for c in d.posted(PR))
    # AC 11: the attempt marker still names the head the session started from.
    assert any(f"action=continue-attempt pr={PR} head={HEAD}" in c for c in d.posted(STORY))


def test_continue_path_pushes_a_failed_session_s_commits(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY, draft=True)
    d.set_pytest(HEAD, "success", completed_at="2026-10-13T10:05:00Z")
    repo = Repo(tmp_path)
    d.fail("implement")
    d.on_failed_session("implement", repo.script("one", "two"))

    proc = d.resume(env=repo.env)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert repo.remote_has() == repo.head()
    assert "2 commit(s) pushed" in state_line(blocker(d))


def test_continue_path_usage_limit_stop_pushes_and_records_the_owner(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY, draft=True)
    d.set_pytest(HEAD, "success", completed_at="2026-10-13T10:05:00Z")
    repo = Repo(tmp_path)
    d.claude_stream(*LIMITED, exit_code=1)
    new = "b" * 40
    d.on_session("implement", repo.script("one") + (
        f"jq 'map(if .number == {PR} then .head.sha = \"{new}\" else . end)' \"$MOCK_DIR/pulls.json\" "
        f"> \"$MOCK_DIR/p.tmp\" && mv \"$MOCK_DIR/p.tmp\" \"$MOCK_DIR/pulls.json\"\n"))

    proc = d.resume(env=repo.env)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert repo.remote_has() == repo.head()
    assert "- Pushed when the session stopped: 1 commit(s) pushed" in d.posted(STORY)[0]
    assert any(f"action=merge-owner pr={PR} head={new}" in c for c in d.posted(PR))  # AC 10


def test_ac8_a_failed_fix_round_pushes_nothing(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY, draft=True)
    d.add_findings(PR, HEAD)
    repo = Repo(tmp_path)
    d.fail("implement")
    d.on_failed_session("implement", repo.script("one"))
    before = repo.remote_has()

    proc = d.resume(env=repo.env)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert repo.remote_has() == before
    assert "[SESSION PUSH]" not in proc.stderr
    assert "commit(s) pushed" not in blocker(d)


def test_ac8_a_failed_conflict_round_pushes_nothing(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "In review")
    d.add_pr(PR, STORY, draft=False, owned=True, mergeable=False, mergeable_state="dirty")
    d.set_gates(PR, "conflicting")
    repo = Repo(tmp_path)
    d.fail("implement")
    d.on_failed_session("implement", repo.script("one"))
    before = repo.remote_has()

    proc = d.resume(env=repo.env)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert repo.remote_has() == before
    assert "[SESSION PUSH]" not in proc.stderr


def test_ac8_a_usage_limit_stop_in_a_fix_round_pushes_nothing_and_keeps_the_old_record(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)
    repo = Repo(tmp_path)
    d.claude_stream(*LIMITED, exit_code=1)
    d.on_session("implement", repo.script("one"))
    before = repo.remote_has()

    proc = d.resume(env=repo.env)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert repo.remote_has() == before
    assert "- Not pushed when the session stopped: 1 commit(s)" in d.posted(STORY)[0]


def test_813_a_draft_pr_after_implement_pushes_the_commits_and_names_the_count(tmp_path):
    """The `draft` outcome runs the push before its blocker; the exit code stays 1 and no failed-session marker is posted."""

    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY, draft=True)
    repo = Repo(tmp_path)
    d.on_session("implement", repo.script("one", "two"))

    proc = run_e1(d, repo)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert repo.remote_has() == repo.head()
    assert "2 commit(s) pushed" in state_line(blocker(d))
    assert not any("action=session-failed" in b for b in d.posted(STORY))


def test_813_the_merge_owner_marker_names_the_head_pushed_on_the_draft_outcome(tmp_path):
    """The handoff push moves the PR head; the head it creates gets its merge-owner marker before the blocker."""

    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY, draft=True)
    repo = Repo(tmp_path)
    new = "b" * 40
    d.on_session("implement", repo.script("one"))
    # The PR head moves only when the dispatcher's push reaches the remote, after E1 recorded the old head.
    hook = repo.remote / "hooks" / "post-update"
    hook.write_text(
        f"#!/bin/sh\njq 'map(if .number == {PR} then .head.sha = \"{new}\" else . end)' \"{d.mock.as_posix()}/pulls.json\" "
        f"> \"{d.mock.as_posix()}/p.tmp\" && mv \"{d.mock.as_posix()}/p.tmp\" \"{d.mock.as_posix()}/pulls.json\"\n")
    hook.chmod(0o755)

    proc = run_e1(d, repo)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "1 commit(s) pushed" in state_line(blocker(d))
    assert [c for c in d.posted(PR) if f"action=merge-owner pr={PR} head={new}" in c]
