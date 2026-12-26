"""A draft PR left by a failed or silent /implement session is continued; a failed session's head gets an owner (issue #578).

The PO's answer to an ``/implement`` decision blocker continues the draft too, with the plan's log text (issue #1051).

Drives the real ``scripts/dispatcher-invoke.sh`` with the fakes in ``tests/dispatcher_fakes.py``.
The pure rule is tested in ``tests/test_dispatcher_in_flight.py``.
"""

from __future__ import annotations

import pytest

from tests.dispatcher_fakes import PO, Dispatcher, needs_tools

pytestmark = needs_tools

STORY = 500
PR = 900
HEAD = "a" * 40
NEW_HEAD = "b" * 40
EXTERNAL = "## Blocked Declaration\nType: external\nDeclared by: dispatcher\nBlocks: #500"
ATTEMPT = f"<!-- hpw:dispatcher action=continue-attempt pr={PR} head={HEAD} -->"


def owner_marker(head: str) -> str:
    return f"<!-- hpw:dispatcher action=merge-owner pr={PR} head={head} -->"


def push(head: str) -> str:
    """A session script that moves the PR head, as a pushed commit does."""

    return (f"jq 'map(if .number == {PR} then .head.sha = \"{head}\" else . end)' \"$MOCK_DIR/pulls.json\" "
            f"> \"$MOCK_DIR/p.tmp\" && mv \"$MOCK_DIR/p.tmp\" \"$MOCK_DIR/pulls.json\"\n")


def ready() -> str:
    return (f"jq 'map(if .number == {PR} then .draft = false else . end)' \"$MOCK_DIR/pulls.json\" "
            f"> \"$MOCK_DIR/p.tmp\" && mv \"$MOCK_DIR/p.tmp\" \"$MOCK_DIR/pulls.json\"\n")


@pytest.fixture
def d(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY, draft=True)
    d.set_pytest(HEAD, "success", completed_at="2026-10-13T10:05:00Z")  # far older than the wait
    # A continued session ends as /implement does: the PR is Ready for review.
    d.on_session("implement", ready())
    return d


def marked(d, marker: str) -> bool:
    return any(marker in c for c in d.posted(PR) + d.posted(STORY))


def test_ac1_ac4_a_failed_session_is_continued_after_the_po_unblock_once_per_head(d):
    d.add_comment(STORY, EXTERNAL)

    proc = d.resume()  # before the /unblock: nothing starts
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [] or all("implement" not in s for s in d.sessions)

    d.add_comment(STORY, "/unblock", login=PO)
    proc = d.resume()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert [s for s in d.sessions if s.startswith("implement")] == [f"implement {STORY}"] or len(d.sessions) == 1
    assert f"[RESUME] #{STORY}: continue /implement on PR #{PR} (failed session after /unblock)" in proc.stdout
    assert any(ATTEMPT in c for c in d.posted(STORY))
    assert len(d.pull_requests) == 1  # no new PR

    proc = d.resume()  # the same head is not continued again (AC 4)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(d.sessions) == 1 and "continue /implement" not in proc.stdout


def test_ac2_a_silent_stop_is_continued_with_no_po_action(d):
    proc = d.resume()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(d.sessions) == 1
    assert f"[RESUME] #{STORY}: continue /implement on PR #{PR} (silent stop after 60 minutes)" in proc.stdout


def test_798_a_paused_draft_with_a_red_check_is_continued_and_logs_the_pause(d):
    """Issue #798 (AC 4): the paused row starts /implement on the existing PR and names the pause, not a failed session."""

    d.set_pytest(HEAD, "failure")
    d.add_comment(STORY, (f"## Paused at a provider usage limit\n\n- Step: `/implement {STORY}` for #{STORY}\n"
                          f"- Branch: story-{STORY}\n- PR: #{PR}, head `{HEAD}`\n- Resets: 2026-10-13T09:00Z\n\n"
                          f"Next: /implement starts again for #{STORY} on a later poll, once the usage limit and the "
                          "allowance check allow it, and continues on the existing branch and PR.\n\nNo PO action is needed.\n"))
    proc = d.resume()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(d.sessions) == 1 and len(d.pull_requests) == 1
    assert f"[RESUME] #{STORY}: continue /implement on PR #{PR} (paused at a provider usage limit)" in proc.stdout
    assert "failed session after /unblock" not in proc.stdout


DECISION = (f"## Blocked Declaration\nType: decision\nQuestion: Which way?\nOptions:\nA) a — x\nB) b — y\n"
            f"Recommendation: A\nDeclared by: claude-code (/implement #{STORY})\n"
            f"Next step A: `/unblock` (a reply on GitHub), then /implement {STORY} continues\n"
            f"Next step B: `/unblock` (a reply on GitHub), then /implement {STORY} continues")


def test_1051_the_pos_answer_to_an_implement_decision_is_continued_and_logs_the_plans_text(d):
    """Issue #1051 (AC 7): a draft with a red check is continued after the PO's answer; the text is the plan's row's."""

    d.set_pytest(HEAD, "failure")
    d.add_comment(STORY, DECISION)
    d.add_comment(STORY, "Decision A\n\n/unblock", login=PO)
    proc = d.resume()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(d.sessions) == 1 and len(d.pull_requests) == 1
    assert f"[RESUME] #{STORY}: continue /implement on PR #{PR} (the PO's answer to its decision blocker)" in proc.stdout
    assert any(ATTEMPT in c for c in d.posted(STORY))


@pytest.mark.parametrize("check", ["failure", "pending", "absent"])
def test_ac2_a_draft_pr_without_a_green_check_is_not_continued(d, check):
    d.set_pytest(HEAD, check)
    proc = d.resume()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [] and "[RESUME] " not in proc.stdout


def test_ac3_a_parked_draft_pr_holds_no_wip_place(d):
    """The #606 case: a draft PR with no session at work no longer makes the scheduler skip an overlapping story."""

    d.set_pytest(HEAD, "pending")
    proc = d.resume()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == []


def test_ac5_a_failed_continued_session_fails_the_run_and_posts_the_blocker(d):
    d.fail("implement")
    proc = d.resume()
    assert proc.returncode != 0
    assert any(c.startswith("## Blocked Declaration") and "Type: external" in c for c in d.posted(STORY))
    assert any(ATTEMPT in c for c in d.posted(STORY))  # a session that ran records the attempt, whatever the result


def test_a_start_refused_by_the_usage_limit_records_no_attempt_and_a_later_run_continues(d):
    """Codex finding: the attempt marker must not be consumed by a start that never happened."""

    proc = d.resume(env={"USAGE_LIMIT_SESSIONS_PER_DAY": "0"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [] and not marked(d, ATTEMPT)

    proc = d.resume()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(d.sessions) == 1 and marked(d, ATTEMPT)


def test_a_draft_of_an_executor_without_a_provider_row_is_skipped_without_comment_or_blocker(tmp_path):
    """Codex finding: executor:codex stays with its own worker; the Actions dispatcher starts nothing and posts nothing."""

    d = Dispatcher(tmp_path)
    d.add_story(STORY, "In implementation", executor="codex")
    d.add_pr(PR, STORY, draft=True)
    d.set_pytest(HEAD, "success", completed_at="2026-10-13T10:05:00Z")

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [] and d.posted(STORY) == [] and d.posted(PR) == []


def test_ac6_an_invalid_wait_stops_the_run_with_no_blocker(d):
    proc = d.resume(env={"CONTINUE_DRAFT_AFTER_MINUTES": "soon"})
    assert proc.returncode == 1
    assert "CONTINUE_DRAFT_AFTER_MINUTES must be a whole number of one or more" in proc.stderr
    assert d.sessions == [] and not [c for c in d.posted(STORY) if c.startswith("## Blocked Declaration")]


def test_ac10_a_failed_continued_session_that_pushed_a_head_leaves_the_owner_marker_after_the_blocker(d):
    d.fail("implement")
    d.on_failed_session("implement", push(NEW_HEAD))
    proc = d.resume()
    assert proc.returncode != 0
    story = d.posted(STORY)
    assert any(c.startswith("## Blocked Declaration") for c in story)
    assert any(owner_marker(NEW_HEAD) in c for c in d.posted(PR))
    assert not any(owner_marker(HEAD) in c for c in d.posted(PR))


def test_ac10_a_failed_session_that_pushed_nothing_leaves_no_owner_marker(d):
    d.fail("implement")
    proc = d.resume()
    assert proc.returncode != 0
    assert not any("action=merge-owner " in c for c in d.posted(PR))


def test_ac10_a_failed_fix_round_that_pushed_a_head_leaves_the_owner_marker(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY, draft=True)
    d.add_findings(PR, HEAD)
    d.fail("implement")
    d.on_failed_session("implement", push(NEW_HEAD))
    proc = d.resume()
    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert any(owner_marker(NEW_HEAD) in c for c in d.posted(PR))


def test_ac10_a_failed_conflict_round_that_pushed_a_head_leaves_the_owner_marker(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "In review")
    d.add_pr(PR, STORY, draft=False, owned=True, mergeable=False, mergeable_state="dirty")
    d.set_gates(PR, "conflicting")
    d.fail("implement")
    d.on_failed_session("implement", push(NEW_HEAD))
    proc = d.resume()
    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert any(owner_marker(NEW_HEAD) in c for c in d.posted(PR))


def test_ac11_a_head_with_no_dispatcher_session_behind_it_still_gets_the_merge_owner_missing_blocker(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, head=NEW_HEAD, owned=False)
    proc = d.resume()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"PR #{PR} head {NEW_HEAD[:7]} has no merge-owner evidence; blocker posted" in proc.stdout
    assert d.phases == []


def test_813_a_turn_budget_handoff_waits_for_the_unblock_then_continues_on_the_same_pr(d):
    """After a planned handoff (blocker open) nothing starts; the PO's /unblock continues on the same PR, no second PR."""

    d.add_comment(STORY, "## Blocked Declaration\nType: external\nDeclared by: dispatcher\nBlocks: #500\n"
                  "Cause: /implement stopped at its turn budget (turn limit 110, hand-off at 73)")
    assert d.resume().returncode == 0 and d.sessions == []

    d.add_comment(STORY, "/unblock", login=PO)
    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert len(d.sessions) == 1 and len(d.pull_requests) == 1
    assert f"continue /implement on PR #{PR}" in proc.stdout


def test_880_the_unblock_blocker_on_a_failed_draft_is_lifted_by_the_po_unblock_and_continues_the_draft(d):
    """Issue #880 AC 3: the draft-case blocker names /unblock and stays a dispatcher Type: external declaration,
    so the PO's /unblock makes ``continue_reason`` answer ``failed`` and the same draft PR is continued."""

    d.fail("implement")
    assert d.resume().returncode == 1  # the silent-stop continuation fails and leaves PR #900 a draft
    [blocker] = [c for c in d.posted(STORY) if c.startswith("## Blocked Declaration")]
    assert "Type: external\nDeclared by: dispatcher" in blocker and "action=session-failed " in blocker
    assert f"Next step: reply `/unblock` on #{STORY} on GitHub; then the dispatcher continues /implement {STORY} on draft PR #{PR}" in blocker
    assert "`/implement" not in blocker
    assert d.resume().returncode == 0 and len(d.sessions) == 1  # nothing starts before the PO's reply

    d.fail("implement", failing=False)
    d.add_comment(STORY, "/unblock", login=PO)
    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"[RESUME] #{STORY}: continue /implement on PR #{PR} (failed session after /unblock)" in proc.stdout
    assert len(d.sessions) == 2 and len(d.pull_requests) == 1
