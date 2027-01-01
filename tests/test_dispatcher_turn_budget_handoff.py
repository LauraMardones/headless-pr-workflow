"""A turn-budget hand-off names its cause, keeps its work and continues on the same PR after /unblock (issue #813).

Drives the real ``scripts/dispatcher-invoke.sh`` with the fakes in ``tests/dispatcher_fakes.py``; ``git`` is the real
one, pointed at a work clone with a bare local remote (``Repo`` of ``tests/test_dispatcher_unpushed_push.py``).
"""

from __future__ import annotations

import pytest

from tests.dispatcher_fakes import PO, Dispatcher, needs_tools
from tests.test_dispatcher_unpushed_push import BRANCH, Repo

pytestmark = needs_tools

STORY = 500
PR = 900
HANDOFF = ("## Session Summary\nCommand: implement\nIssue: #500\nNext: implementation\n"
           "Deviations: turn limit 110, hand-off at 73; the continuation finishes the tests")
MAX_TURNS = ({"type": "system", "subtype": "init", "apiKeySource": "none", "model": "fake"},
             {"type": "result", "subtype": "error_max_turns", "is_error": True, "num_turns": 61, "duration_ms": 1000,
              "result": "max turns"})


def failed_markers(d, story):
    return [b for b in d.posted(story) if "action=session-failed" in b]


def blocker(d):
    return next(c for c in d.posted(STORY) if c.startswith("## Blocked Declaration"))


def line(body, prefix):
    return next(x for x in body.splitlines() if x.startswith(prefix))


@pytest.fixture
def handed_off(tmp_path):
    """A story whose /implement session pushed nothing, left one local commit and one dirty file, and ended its draft PR."""

    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY, draft=True)
    d.add_comment(PR, HANDOFF)
    repo = Repo(tmp_path)
    d.on_session("implement", repo.script("one") + f'echo dirty > "{repo.work}/dirty.txt"\n')
    return d, repo


def test_ac1_ac2_the_handoff_pushes_the_commits_names_the_cause_and_the_unblock_step(handed_off):
    d, repo = handed_off

    proc = d.run_issue(STORY, env=repo.env)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert repo.remote_has() == repo.head()
    body = blocker(d)
    state = line(body, "State of in-progress work:")
    assert "1 commit(s) pushed" in state and f"branch {BRANCH}" in state
    assert "uncommitted changes were left in the working tree (never committed or pushed)" in state
    assert (repo.work / "dirty.txt").exists() and "dirty.txt" not in repo.head_files()
    assert "turn limit 110, hand-off at 73" in body
    assert "/unblock" in line(body, "Next step:")
    assert failed_markers(d, STORY) == []  # a planned handoff is no failed session (no E8 count)


def test_ac3_the_chain_blocks_then_continues_on_the_same_branch_and_pr_after_unblock(handed_off):
    d, repo = handed_off
    d.run_issue(STORY, env=repo.env)
    assert d.sessions == [f"implement {STORY}"]

    proc = d.resume(env=repo.env)  # the blocker is open: no silent-stop continuation
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [f"implement {STORY}"]

    d.add_comment(STORY, "/unblock", login=PO)
    proc = d.resume(env=repo.env)

    assert proc.returncode in (0, 1), proc.stdout + proc.stderr
    assert d.sessions == [f"implement {STORY}"] * 2
    assert len(d.pull_requests) == 1
    assert repo.branch() == BRANCH


@pytest.mark.parametrize("handoff", [None, "## Session Summary\nCommand: implement\nNext: implementation\nno budget here"])
def test_without_the_handoff_text_the_blocker_stays_generic(tmp_path, handoff):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY, draft=True)
    if handoff:
        d.add_comment(PR, handoff)
    repo = Repo(tmp_path)

    proc = d.run_issue(STORY, env=repo.env)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "turn limit" not in blocker(d) and "turn budget" not in blocker(d)
    assert failed_markers(d, STORY) == []


def test_ac4_a_hard_error_max_turns_stop_counts_once_toward_e8_and_a_planned_handoff_counts_zero(tmp_path):
    (tmp_path / "hard").mkdir()
    (tmp_path / "planned").mkdir()
    d = Dispatcher(tmp_path / "hard")
    d.add_story(11, "Ready to implement")
    d.add_pr(111, 11)
    d.claude_stream(*MAX_TURNS, exit_code=1)
    proc = d.run_issue(11)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert len(failed_markers(d, 11)) == 1

    planned = Dispatcher(tmp_path / "planned")
    planned.add_story(12, "Ready to implement")
    planned.add_pr(112, 12, draft=True)
    planned.add_comment(112, HANDOFF)
    proc = planned.run_issue(12)
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert failed_markers(planned, 12) == []
