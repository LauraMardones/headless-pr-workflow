"""Dispatcher tests for retryable merge and cleanup evidence of the review loop (issue #348)."""

from __future__ import annotations

import pytest

from tests.dispatcher_fakes import BOT, needs_tools
from tests.test_dispatcher_review_loop import (  # noqa: F401
    STORY, PR, HEAD, NEW_HEAD, new_head_on_implement, OWNER_MARKER, CONFIRMATION, CLOSING, pending, count_of, LABELLED, labels_of, leave_pending_cleanup_summary, d,
)


@needs_tools
def test_348_owner_marker_and_pending_copy_both_failing_stops_before_the_hand_off(d):
    """No durable record exists: the run fails loudly and the story does not advance to review."""
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY)
    new_head_on_implement(d)
    d.fail_comment_writes(PR, 6)  # three marker attempts and three pending attempts

    proc = d.run_issue(STORY)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "could not record merge ownership or its pending copy" in proc.stderr
    # no hand-off was recorded; the story gets the one blocker of issue #540 with the true reason
    [blocker] = d.posted(STORY)
    assert blocker.startswith("## Blocked Declaration") and "the merge-owner record could not be written" in blocker
    assert f"action=merge-owner-missing pr={PR} " in blocker
    assert d.posted(PR) == []


@needs_tools
def test_348_ac1_failed_owner_marker_write_is_left_pending_for_the_head_the_session_produced(d):
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY)
    new_head_on_implement(d)
    d.fail_comment_writes(PR, 3)  # the three marker attempts fail, the pending comment works

    proc = d.run_issue(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.board_writes == []
    comments = d.posted(PR)
    assert len(comments) == 1 and f"action=evidence-pending item=merge-owner head={NEW_HEAD} " in comments[0]
    assert OWNER_MARKER.replace(HEAD, NEW_HEAD) not in comments[0]  # the marker itself is not posted yet


@needs_tools
def test_348_ac1_pending_owner_marker_is_posted_for_the_current_head_before_the_merge(d):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, owned=False)
    d.add_comment(PR, pending("merge-owner", OWNER_MARKER, HEAD))

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.posted(PR) == [OWNER_MARKER]
    assert d.phases == [f"merge {PR}", f"cleanup {STORY}"]

    # Idempotent: the marker is on the PR now, so a retry posts nothing more.
    d.set_status(STORY, "Mergeable")
    d.add_pr(PR, STORY, owned=False)
    assert d.resume().returncode == 0
    assert d.posted(PR) == [OWNER_MARKER]


@needs_tools
def test_348_ac1_pending_owner_marker_for_another_head_is_never_posted(d):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, head=NEW_HEAD)  # the head moved on after the session
    d.add_comment(PR, pending("merge-owner", OWNER_MARKER, HEAD))

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.posted(PR) == []
    assert f"[RESUME SKIP] #{STORY}: the merge-owner evidence on #{PR} is for head aaaaaaa, not bbbbbbb" in proc.stdout


@needs_tools
def test_348_ac5_pending_comments_of_another_account_are_ignored(d):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY)
    d.add_comment(PR, pending("merge-owner", OWNER_MARKER, HEAD), login="someone-else")

    assert d.resume().returncode == 0
    assert d.posted(PR) == []


@needs_tools
def test_348_ac2_pending_merge_confirmation_is_posted_once_before_cleanup(d):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, state="closed", merged=True)
    d.add_comment(PR, pending("merge-confirmation", CONFIRMATION, HEAD))

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.posted(PR) == [CONFIRMATION]
    assert d.phases == [f"cleanup {STORY}"]
    assert d.board_writes == []

    # A second retry finds the confirmation and posts nothing.
    d.set_status(STORY, "Mergeable")
    assert d.resume().returncode == 0
    assert d.posted(PR) == [CONFIRMATION]


@needs_tools
def test_348_ac4_confirmation_that_is_already_posted_is_not_posted_again(d):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, state="closed", merged=True)
    d.add_comment(PR, pending("merge-confirmation", CONFIRMATION, HEAD))
    d.add_comment(PR, CONFIRMATION)  # the first write succeeded although it looked failed

    assert d.resume().returncode == 0
    assert d.posted(PR) == []
    assert d.phases == [f"cleanup {STORY}"]


@needs_tools
def test_348_ac2_confirmation_written_by_another_account_is_not_proof(d):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, state="closed", merged=True)
    d.add_comment(PR, pending("merge-confirmation", CONFIRMATION, HEAD))
    d.add_comment(PR, CONFIRMATION, login="someone-else")

    assert d.resume().returncode == 0
    assert d.posted(PR) == [CONFIRMATION]


@needs_tools
def test_348_ac2_merge_script_failing_after_a_completed_merge_is_not_a_merge_blocker(d):
    """The script merged, then failed to post the confirmation: the PR is merged and the script exits 1."""
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY)
    d.fail("merge")
    d.on_session("merge", """jq 'map(.state = "closed" | .merged_at = "2026-10-13T09:30:00Z")' "$MOCK_DIR/pulls.json" > "$MOCK_DIR/p.tmp" && mv "$MOCK_DIR/p.tmp" "$MOCK_DIR/pulls.json"\n""")
    d.add_comment(PR, OWNER_MARKER)
    d.add_comment(PR, pending("merge-confirmation", CONFIRMATION, HEAD))

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert not any("Blocked Declaration" in b for b in d.posted(STORY))
    assert d.posted(PR) == [CONFIRMATION]
    assert d.phases == [f"merge {PR}", f"cleanup {STORY}"] and d.board_writes == []
    assert "its confirmation comment was not posted; retried on a later run" in proc.stdout


@needs_tools
def test_348_merge_script_failing_after_a_merge_without_pending_evidence_still_blocks(d):
    """A failure that left no pending confirmation (e.g. summary generation) must not be treated as retryable."""
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY)
    d.fail("merge")
    d.on_session("merge", """jq 'map(.state = "closed" | .merged_at = "2026-10-13T09:30:00Z")' "$MOCK_DIR/pulls.json" > "$MOCK_DIR/p.tmp" && mv "$MOCK_DIR/p.tmp" "$MOCK_DIR/pulls.json"\n""")
    d.add_comment(PR, OWNER_MARKER)

    proc = d.resume()

    assert any("Blocked Declaration" in b for b in d.posted(STORY)), proc.stdout + proc.stderr
    assert d.phases == [f"merge {PR}"] and d.status(STORY) != "Done"



@needs_tools
def test_348_ac3_pending_cleanup_summary_is_posted_once_on_a_done_story(d):
    d.add_story(STORY, "Done", labels=LABELLED)
    d.add_comment(STORY, pending("cleanup-summary", CLOSING))

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.posted(STORY) == [CLOSING]
    assert d.phases == [] and d.sessions == []

    assert "evidence:pending" not in labels_of(d, STORY)

    assert d.resume().returncode == 0
    assert d.posted(STORY) == [CLOSING]  # nothing posted twice


@needs_tools
def test_348_ac3_pending_cleanup_summary_is_recovered_however_old_it_is(d):
    """No dispatcher run for months after /cleanup left the pending copy: the label still leads back to it."""
    d.add_story(STORY, "Done", labels=LABELLED)
    d._write(f"comments_{STORY}.json", [{"user": {"login": BOT}, "created_at": "2026-01-02T00:00:00Z",
                                          "body": pending("cleanup-summary", CLOSING)}])

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.posted(STORY) == [CLOSING]
    assert "evidence:pending" not in labels_of(d, STORY)


@needs_tools
def test_348_ac3_pending_cleanup_summary_of_another_account_is_ignored(d):
    d.add_story(STORY, "Done", labels=LABELLED)
    d.add_comment(STORY, pending("cleanup-summary", CLOSING), login="someone-else")

    assert d.resume().returncode == 0
    assert d.posted(STORY) == []
    assert "evidence:pending" not in labels_of(d, STORY)  # nothing of the dispatcher's own is pending


@needs_tools
@pytest.mark.parametrize("label_exists", [False, True])  # GitHub answers 404 when adding a label the repo lacks
def test_348_ac3_cleanup_that_left_the_pending_copy_labels_the_done_story_for_a_later_run(d, label_exists):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, state="closed", merged=True)
    if label_exists:
        (d.mock / "repo_labels").write_text("evidence:pending\n", encoding="utf-8", newline="\n")
    leave_pending_cleanup_summary(d)
    d.fail("cleanup")

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.board_writes == [] and "evidence:pending" in labels_of(d, STORY)
    assert (d.mock / "repo_labels").read_text(encoding="utf-8").splitlines() == ["evidence:pending"]
    assert d.posted(STORY) == []

    d.fail("cleanup", False)
    (d.mock / "on_cleanup.sh").unlink()
    d.close_issue(STORY)  # the merged PR closed it; only the evidence:pending label leads back (#475)
    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.posted(STORY) == [CLOSING]
    assert d.phases == [f"cleanup {STORY}"]  # the story is Done: cleanup is not run again
    assert "evidence:pending" not in labels_of(d, STORY)


@needs_tools
def test_348_ac3_pending_copy_without_the_label_goes_back_to_in_merge(d):
    """The label write failed too: nothing would lead a later run back to the Done story."""
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, state="closed", merged=True)
    leave_pending_cleanup_summary(d)
    d.fail("cleanup")
    (d.mock / "fail_labels").write_text("")

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.status(STORY) == "Mergeable"
    assert "evidence:pending" not in labels_of(d, STORY)


@needs_tools
def test_348_ac6_ac7_a_write_that_keeps_failing_gives_up_after_three_runs_with_one_blocker(d):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, state="closed", merged=True)
    d.add_comment(PR, pending("merge-confirmation", CONFIRMATION, HEAD))
    d.fail_comment_writes(PR, 1000)

    for run in (1, 2):
        proc = d.resume()
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert d.status(STORY) == "Mergeable" and d.phases == []  # cleanup waits for the evidence
        assert len(d.slack_calls) == 0 and not any("Blocked Declaration" in b for b in d.posted(STORY))
    assert count_of(d, STORY, "action=evidence-retry-failed") == 2

    third = d.resume()
    assert third.returncode == 0, third.stdout + third.stderr
    blockers = [b for b in d.posted(STORY) if "## Blocked Declaration" in b]
    assert len(blockers) == 1 and "Type: external" in blockers[0]
    # One retried message (#359); the drain after the resume item delivers it in the run (#349).
    assert len(d.slack_calls) == 1 and [(e["event"], e["delivered"]) for e in d.queued_events] == [("po_blocker", True)]

    # Retrying has stopped: no further write attempt, no second blocker, no second Slack message.
    writes = len([line for line in (d.mock / "gh.log").read_text().splitlines() if f"issues/{PR}/comments" in line and "POST" in line])
    queued = len(d.queued_events)
    fourth = d.resume()
    assert fourth.returncode == 0, fourth.stdout + fourth.stderr
    assert len([b for b in d.posted(STORY) if "## Blocked Declaration" in b]) == 1
    assert len(d.queued_events) == queued
    assert "retrying stopped after 3 runs" in fourth.stdout
    assert writes == len([line for line in (d.mock / "gh.log").read_text().splitlines() if f"issues/{PR}/comments" in line and "POST" in line])
