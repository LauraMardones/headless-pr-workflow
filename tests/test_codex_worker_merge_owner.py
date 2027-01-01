"""Local Codex worker tests: the worker writes the merge-owner marker for the head its own done
record names (#886).
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from headless_pr_workflow.dispatcher import codex_worker
from headless_pr_workflow.dispatcher.codex_worker import finish, record_progress
from headless_pr_workflow.dispatcher.gateway import GatewayError
from headless_pr_workflow.dispatcher.marker import decide_merge_owner, merge_owner_evidence, merge_owner_marker
from tests.test_codex_worker import (  # noqa: F401
    BOT, BRANCH, CONFIG, H1, H2, REPO, REPO_ROOT, T0, _env, _scheduler, do_claim, gh, handed_off, settings,
)


# ── #886: the worker writes the merge-owner marker for the head its own done record names ──


def merge_owner_comments(gh, pr=12, head=H1):
    return [c for c in gh.comments.get(pr, []) if merge_owner_marker(pr, head) in c["body"].lower()]


def hand_off(gh, settings, *, head=H1, pr=12, command="implement", record_pr=True):
    """A Codex session claims #5, pushes ``head`` on PR ``pr`` and finishes with ``done``; returns the result."""

    gh.story(5)
    if command == "refine":
        scheduler = codex_worker.scheduler_new_work
        codex_worker.scheduler_new_work = lambda gateway, repo, env: lambda: [{"kind": "refine", "issue": 5}]
        try:
            assert do_claim(gh, settings, run="r1").result == "claimed"
        finally:
            codex_worker.scheduler_new_work = scheduler
    else:
        assert do_claim(gh, settings, run="r1").result == "claimed"
    gh.branches[BRANCH] = head
    gh.add_pr(pr, BRANCH, head, body="Closes #5")
    record_progress(gh, REPO, 5, 1, "r1", branch=BRANCH, head=head, pr=pr if record_pr else None, settings=settings,
                    env={}, config=CONFIG, now=lambda: gh.at)
    return do_finish(gh, settings, head=head)


def do_finish(gh, settings, *, head=H1, result="done"):
    return finish(gh, REPO, 5, 1, "r1", result=result, reason="handoff", head=head, settings=settings, env={},
                  config=CONFIG, now=lambda: gh.at)


@pytest.mark.parametrize("record_pr", [True, False], ids=["recorded-pr", "linked-pr"])
def test_886_ac1_ac7_a_done_hand_off_posts_one_merge_owner_marker_for_its_head(gh, settings, record_pr):
    done = hand_off(gh, settings, record_pr=record_pr)
    assert done.result == "written" and done.exit_code == 0
    assert done.fields["merge_owner"] == {"result": "written", "issue": 5, "pr": 12, "head": H1}
    assert len(merge_owner_comments(gh)) == 1 and merge_owner_comments(gh)[0]["user"]["login"] == BOT
    assert merge_owner_evidence(gh, 12, H1, env={}).result == "holds"
    # A replay posts no second marker and no second end.
    posts = len(gh.posts())
    again = do_finish(gh, settings)
    assert again.result == "already" and again.fields["merge_owner"]["result"] == "already"
    assert len(gh.posts()) == posts and len(merge_owner_comments(gh)) == 1


def test_886_ac1_an_abbreviated_done_head_marks_the_full_pr_head(gh, settings):
    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.add_pr(12, BRANCH, H1, body="Closes #5")
    record_progress(gh, REPO, 5, 1, "r1", branch=BRANCH, head=H1, pr=12, settings=settings, env={}, config=CONFIG,
                    now=lambda: gh.at)
    done = do_finish(gh, settings, head=H1[:7].upper())
    assert done.fields["merge_owner"]["result"] == "written" and len(merge_owner_comments(gh)) == 1


def test_886_ac4_a_failed_marker_write_keeps_the_end_and_the_next_claim_catches_up(gh, settings):
    gh.post_modes = ["ok", "ok", *["fail"] * 10]  # the claim and the progress land; the end lands, the marker fails
    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.branches[BRANCH] = H1
    gh.add_pr(12, BRANCH, H1, body="Closes #5")
    record_progress(gh, REPO, 5, 1, "r1", branch=BRANCH, head=H1, pr=12, settings=settings, env={}, config=CONFIG,
                    now=lambda: gh.at)
    gh.post_modes = ["ok", *["fail"] * 10]
    done = do_finish(gh, settings)
    gh.post_modes = []
    assert done.result == "written" and done.exit_code == 0  # the end is recorded; the marker is not
    assert done.fields["merge_owner"]["result"] == "failed" and done.fields["merge_owner"]["error"]
    assert [m.get("result") for m in gh.marks(5) if m.action == "end"] == ["done"] and merge_owner_comments(gh) == []
    # AC 2: the next scheduled run writes the marker before it claims anything; a second run writes nothing more.
    first = do_claim(gh, settings, run="r2")
    assert first.fields["merge_owner"] == [{"result": "written", "issue": 5, "pr": 12, "head": H1}]
    assert len(merge_owner_comments(gh)) == 1 and merge_owner_evidence(gh, 12, H1, env={}).result == "holds"
    posts = len(gh.posts())
    second = do_claim(gh, settings, run="r3")
    assert second.fields["merge_owner"] == [{"result": "already", "issue": 5, "pr": 12, "head": H1}]
    assert len(gh.posts()) == posts and len(merge_owner_comments(gh)) == 1


def test_886_a_lost_response_on_the_marker_write_posts_one_marker(gh, settings):
    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.add_pr(12, BRANCH, H1, body="Closes #5")
    record_progress(gh, REPO, 5, 1, "r1", branch=BRANCH, head=H1, pr=12, settings=settings, env={}, config=CONFIG,
                    now=lambda: gh.at)
    gh.post_modes = ["ok", "lost"]
    done = do_finish(gh, settings)
    assert done.fields["merge_owner"]["result"] in ("written", "already") and len(merge_owner_comments(gh)) == 1
    do_claim(gh, settings, run="r2")
    assert len(merge_owner_comments(gh)) == 1


def test_886_ac2_the_catch_up_marks_a_handed_off_head_with_no_evidence_once(gh, settings):
    handed_off(gh, status="In review", owner=False)
    first = do_claim(gh, settings, run="r2")
    assert first.result == "idle" and first.fields["merge_owner"][0]["result"] == "written"
    assert len(merge_owner_comments(gh)) == 1
    second = do_claim(gh, settings, run="r3")
    assert second.fields["merge_owner"][0]["result"] == "already" and len(merge_owner_comments(gh)) == 1


def test_886_ac2_an_evidence_pending_copy_counts_as_evidence(gh, settings):
    handed_off(gh, status="In review", owner=False)
    gh.add(12, f"{codex_worker.dispatcher_marker(f'action=evidence-pending item=merge-owner head={H1} key=x')}")
    result = do_claim(gh, settings, run="r2")
    assert result.fields["merge_owner"][0]["result"] == "already" and merge_owner_comments(gh) == []


def _pushed_by_someone_else(gh):
    gh.branches[BRANCH] = H2
    gh.prs[12]["head"]["sha"] = H2


def _no_done_record(gh):
    gh.comments[5] = [c for c in gh.comments[5] if "action=codex-end" not in c["body"]]


def _done_by_another_account(gh):
    gh.comments[5] = [c for c in gh.comments[5] if "action=codex-end" not in c["body"]]
    gh.add(5, codex_worker.dispatcher_marker(f"action=codex-end issue=5 attempt=1 run=r1 result=done reason=handoff "
                                             f"head={H1}"), login="someone-else")


def _a_later_wait_after_a_new_push(gh):
    _pushed_by_someone_else(gh)
    gh.add(5, codex_worker.dispatcher_marker(
        f"action=codex-claim issue=5 attempt=2 owner=po-laptop run=r2 command=implement pr=12 branch={BRANCH} head={H1}"))
    gh.add(5, codex_worker.dispatcher_marker(
        f"action=codex-end issue=5 attempt=2 run=r2 result=wait reason=usage-limit head={H2}"))


@pytest.mark.parametrize("facts", [
    pytest.param(_pushed_by_someone_else, id="head-pushed-after-the-hand-off"),
    pytest.param(_no_done_record, id="no-done-record"),
    pytest.param(_done_by_another_account, id="done-record-of-another-account"),
    pytest.param(_a_later_wait_after_a_new_push, id="latest-done-names-an-older-head"),
])
def test_886_ac3_a_head_no_done_record_of_this_account_names_gets_no_marker(gh, settings, facts):
    handed_off(gh, status="In review", owner=False)
    facts(gh)
    result = do_claim(gh, settings, run="r9")
    assert result.fields["merge_owner"] == [] and gh.comments.get(12, []) == []


def test_886_ac3_a_done_that_landed_after_another_runs_recovery_gets_no_marker(gh, settings):
    """Codex finding on PR #907: the late ``done`` stays on the issue, but it ends nothing, so no catch-up marks it."""

    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.branches[BRANCH] = H1
    gh.add_pr(12, BRANCH, H1, body="Closes #5")
    gh.at = T0 + timedelta(hours=5)
    seen = {}
    # The owner read its attempt as open; another run's interruption and new claim reach GitHub first.
    gh.before_post = lambda: seen.setdefault("recovery", do_claim(gh, settings, run="r2", at=gh.at))
    late = do_finish(gh, settings)
    gh.before_post = None
    assert seen["recovery"].result == "claimed" and late.result == "not-owner"
    assert [m.get("result") for m in gh.marks(5) if m.action == "end" and m.get("run") == "r1"] == ["wait", "done"]
    later = do_claim(gh, settings, run="r3")
    assert later.fields["merge_owner"] == [] and merge_owner_comments(gh) == []
    assert merge_owner_evidence(gh, 12, H1, env={}).result == "absent"


def test_886_ac3_a_head_pushed_after_the_hand_off_keeps_only_the_handed_off_heads_marker(gh, settings):
    hand_off(gh, settings)
    _pushed_by_someone_else(gh)
    do_claim(gh, settings, run="r2")
    assert merge_owner_comments(gh, head=H2) == [] and merge_owner_evidence(gh, 12, env={}).result == "absent"


def test_886_a_refinement_hand_off_and_a_wait_post_no_marker(gh, settings):
    refined = hand_off(gh, settings, command="refine", record_pr=False)
    assert refined.fields["merge_owner"] == {"result": "skipped", "reason": "refine-attempt"}
    do_claim(gh, settings, run="r2")  # the catch-up skips a refinement's done record too
    assert gh.comments.get(12, []) == []


def test_886_a_wait_end_posts_no_marker(gh, settings):
    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.add_pr(12, BRANCH, H1, body="Closes #5")
    stopped = do_finish(gh, settings, result="wait")
    assert stopped.fields["merge_owner"] == {"result": "skipped", "reason": "not-done"} and gh.comments.get(12, []) == []


def test_886_a_hand_off_with_no_pr_posts_nothing_and_reports_it(gh, settings):
    gh.story(5)
    do_claim(gh, settings, run="r1")
    done = do_finish(gh, settings)
    assert done.result == "written" and done.fields["merge_owner"] == {"result": "skipped", "reason": "no-pr"}


def test_886_unreadable_pr_comments_in_the_catch_up_never_stop_the_claim(gh, settings):
    handed_off(gh, status="In review", owner=False)
    gh.story(6)
    real = gh.list_comments

    def broken(number):
        if number == 12:
            raise GatewayError("read comments on #12", "HTTP 502")
        return real(number)

    gh.list_comments = broken
    result = do_claim(gh, settings, run="r2")
    assert result.result == "claimed" and result.fields["issue"] == 6
    assert result.fields["merge_owner"][0]["result"] == "failed" and gh.comments.get(12, []) == []


def test_886_ac5_ac6_the_dispatchers_merge_owner_read_holds_for_the_workers_marker(gh, settings):
    """End to end over fakes: the worker runs as the PO's account (``CODEX_BOOKKEEPING_LOGIN``); the dispatcher, as
    another account, reads the PR's merge-owner evidence with the unchanged ``decide_merge_owner`` and
    ``trusted_logins``, the read ``scripts/dispatcher-merge.sh`` gates its script-only ``/merge`` on."""

    hand_off(gh, settings)
    comments = gh.list_comments(12)
    dispatcher_env = {"CODEX_BOOKKEEPING_LOGIN": BOT}
    from headless_pr_workflow.dispatcher.write import trusted_logins

    assert decide_merge_owner(comments, trusted_logins("hpw-automation[bot]", dispatcher_env), 12, H1)[0] == "holds"
    assert decide_merge_owner(comments, trusted_logins("hpw-automation[bot]", {}), 12, H1)[0] == "absent"
    assert decide_merge_owner(comments, trusted_logins("hpw-automation[bot]", dispatcher_env), 12, H2)[0] == "absent"
    assert merge_owner_evidence(gh, 12, env={}).result == "holds"  # the PR's current head, read as the merge does


def test_886_ac6_the_docs_name_the_worker_as_a_merge_owner_writer():
    policy = (REPO_ROOT / "docs" / "MERGE-POLICY.md").read_text(encoding="utf-8")
    config = (REPO_ROOT / "docs" / "DISPATCHER-CODEX-WORKER.md").read_text(encoding="utf-8") + "\n## "
    for doc in (policy, config):
        assert "codex-end result=done" in doc and "#886" in doc
    section = config[config.index("## Local Codex worker"):]
    section = section[:section.index("\n## ", 3)]
    assert "`merge_owner`" in section and "catch-up" in section
