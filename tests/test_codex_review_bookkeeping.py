"""Codex review loop: the shared helpers and constants, the bookkeeping decision, its idempotency, the mutation guards, the summary and the run line (#292)."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import headless_pr_workflow.codex_review_bookkeeping as bookkeeping
from headless_pr_workflow import cli
from headless_pr_workflow.catalog import find_command
from headless_pr_workflow.ci_summary import CiSummary, summarize_ci
from headless_pr_workflow.codex_review_bookkeeping import (
    ACTION_BLOCKER_EXTERNAL,
    ACTION_BLOCKER_RESOURCE,
    ACTION_MOVE_IN_IMPLEMENTATION,
    ACTION_MOVE_IN_MERGE,
    ACTION_NONE,
    ACTION_REQUEST_REVIEW,
    ALREADY_PRESENT,
    APPLIED,
    AUTOMATION_DEVIATION,
    DRY_RUN,
    NOT_NEEDED,
    BookkeepingConfig,
    BookkeepingError,
    TOKEN_SCOPES_DOC,
    THREAD_RESOLVE_TOKEN_ENV,
    GhCliGateway,
    RemainingThread,
    ResolvedThread,
    ReviewThreadFact,
    StoryBoard,
    action_marker,
    classify_threads,
    decide,
    missing_scope_message,
    open_decision_blocker,
    parse_story_board,
    review_request_body,
    run_bookkeeping,
    run_session_summary,
)
from headless_pr_workflow.github import GHCommandError, PullRequestContext, RequiredStatusChecks, TimelineEvent
from headless_pr_workflow.review_policy import (
    CODEX_REVIEW_TRIGGER_PHRASE,
    classify_codex_event,
    evaluate_codex_review,
    is_codex_review_request,
)

from tests.github_scenarios import (
    CODEX_BOT,
    CODEX_RECEIPT_MARKER,
    CODEX_TASK_REPLY_BODY,
    CODEX_USAGE_LIMIT_BODIES,
    CODEX_USAGE_LIMIT_BODY,
    HEAD_SHA,
    OLD_SHA,
    build_check,
    build_pr_context,
    codex_clean_body,
    codex_comment,
    codex_findings_review,
    codex_pr_287_clean_body,
    codex_pr_298_findings_review,
    codex_pr_378_clean_receipt_body,
    codex_pr_378_findings_receipt_body,
    codex_status_body,
    commit_event,
    conversation_comment,
    force_push_event,
    linked_story,
)


NOW = datetime(2026, 10, 11, 12, 0, tzinfo=timezone.utc)
SIX_HOURS_AGO = "2026-10-11T06:00:00Z"
TWO_HOURS_AGO = "2026-10-11T10:00:00Z"
STORY = 290
PR = 123
CLEAN_URL = "https://github.com/owner/repo/pull/123#issuecomment-1"
UNKNOWN_URL = "https://github.com/owner/repo/pull/123#issuecomment-77"


def request(created_at: str = TWO_HOURS_AGO, *, body: str | None = None, url: str | None = None) -> TimelineEvent:
    return conversation_comment(
        CODEX_REVIEW_TRIGGER_PHRASE if body is None else body,
        created_at=created_at,
        url=url or f"https://github.com/owner/repo/pull/123#issuecomment-request-{created_at}",
    )


def job_request(ordinal: int, created_at: str = SIX_HOURS_AGO, *, head: str = HEAD_SHA) -> TimelineEvent:
    return request(created_at, body=review_request_body(head, ordinal=ordinal), url=f"https://x/request-{ordinal}")


def usage_limit(created_at: str, body: str = CODEX_USAGE_LIMIT_BODY) -> TimelineEvent:
    return replace(codex_comment(body, url="https://x/usage-limit"), created_at=created_at)


# Each known usage-limit reply: the 2026-09-27 one and the code-review one of 2026-12-15 (#1001).
USAGE_LIMIT_BODIES = pytest.mark.parametrize("body", CODEX_USAGE_LIMIT_BODIES, ids=("usage-limits", "for-code-reviews"))


def pr(*events: TimelineEvent, checks: str = "success", **overrides) -> PullRequestContext:
    """An open, ready PR on HEAD_SHA closing one Claude-implemented story, with `events` after the last push."""

    overrides.setdefault("linked_issues", (linked_story("executor:claude-code-sonnet", number=STORY),))
    overrides.setdefault("timeline", (commit_event(OLD_SHA), commit_event(HEAD_SHA), *events))
    statuses = {
        "success": ("COMPLETED", "SUCCESS"),
        "failure": ("COMPLETED", "FAILURE"),
        "pending": ("IN_PROGRESS", None),
    }
    status_checks = ()
    if checks in statuses:
        status, conclusion = statuses[checks]
        status_checks = (build_check(name="pytest", bucket=checks, status=status, conclusion=conclusion),)
    return build_pr_context(number=PR, head_ref_oid=HEAD_SHA, status_checks=status_checks, **overrides)


def ci_of(context: PullRequestContext, *, required: RequiredStatusChecks | None = None) -> CiSummary:
    required = required or RequiredStatusChecks(names=("pytest",), status="configured")
    return summarize_ci(context, required_checks=required)


def decision_for(context: PullRequestContext, *, status: str | None = "In review", now: datetime = NOW, **config):
    return decide(context, story_status=status, ci=ci_of(context), now=now, config=BookkeepingConfig(**config))


class FakeGitHub:
    """In-memory GitHub: comments the job posts are visible to its next read. It has no status write (#478)."""

    def __init__(self, context: PullRequestContext, *, status: str | None = "In review") -> None:
        self.context = context
        self.status = status
        self.story_comments: list[str] = []
        self.blocker_facts = ("#7 Feature F", "#6 Epic E", "none")
        self.story_thread: list[dict] = []  # story comments with author and time, for the decision blocker
        self.pr_comments: list[str] = []
        self.posted_at = "2026-10-11T12:00:00Z"
        self.threads: list[ReviewThreadFact] = []
        self.thread_reads = 0
        self.thread_read_error: BookkeepingError | None = None
        self.resolve_calls: list[str] = []
        self.fail_resolve_of: str | None = None
        self.order: list[str] = []

    def fetch_review_threads(self, context: PullRequestContext) -> tuple[ReviewThreadFact, ...]:
        self.thread_reads += 1
        if self.thread_read_error:
            raise self.thread_read_error
        return tuple(self.threads)

    def resolve_review_thread(self, thread_id: str) -> None:
        if thread_id == self.fail_resolve_of:
            self.fail_resolve_of = None
            raise BookkeepingError("resolve review thread", f"GitHub did not confirm that review thread {thread_id} is resolved")
        self.resolve_calls.append(thread_id)
        self.order.append(f"resolve:{thread_id}")
        self.threads = [replace(thread, is_resolved=True) if thread.id == thread_id else thread for thread in self.threads]

    def fetch_context(self, number: int) -> PullRequestContext:
        return self.context

    def fetch_ci(self, context: PullRequestContext) -> CiSummary:
        return ci_of(context)

    def fetch_story(self, number: int) -> StoryBoard:
        return StoryBoard(number, "Story: scenario", self.status)

    def fetch_issue_comments(self, number: int) -> tuple[str, ...]:
        return tuple(self.story_comments)

    def fetch_open_decision_blocker(self, number: int) -> str | None:
        blocker = open_decision_blocker(self.story_thread)
        return blocker["url"] if blocker else None

    def fetch_blocker_facts(self, number: int) -> tuple[str, str, str]:
        return self.blocker_facts

    def post_comment(self, number: int, body: str) -> str:
        if number == PR:
            url = f"https://github.com/owner/repo/pull/{PR}#issuecomment-job-{len(self.pr_comments)}"
            self.pr_comments.append(body)
            self.order.append("summary")
            event = conversation_comment(body, created_at=self.posted_at, url=url)
            self.context = replace(self.context, timeline=(*self.context.timeline, event))
            return url
        self.story_comments.append(body)
        return f"https://github.com/owner/repo/issues/{number}#issuecomment-job-{len(self.story_comments)}"

    def session_summary(self, arguments: tuple[str, ...]) -> str:
        return "## Session Summary\n" + " ".join(arguments) + "\n"

    def list_open_ready_prs(self) -> tuple[int, ...]:
        return (PR,)




@USAGE_LIMIT_BODIES
def test_usage_limit_reply_waits_for_the_back_off_then_re_requests_once(body):
    before = decision_for(pr(request(SIX_HOURS_AGO), usage_limit(TWO_HOURS_AGO, body)))
    after = decision_for(pr(request(SIX_HOURS_AGO), usage_limit(SIX_HOURS_AGO, body)))

    assert (before.action, before.codex_result) == (ACTION_NONE, "usage-limit")
    assert before.codex_url == "https://x/usage-limit"
    assert (after.action, after.codex_result) == (ACTION_REQUEST_REVIEW, "usage-limit")


def test_unanswered_request_waits_for_the_back_off_then_re_requests_once():
    before = decision_for(pr(request(TWO_HOURS_AGO)))
    after = decision_for(pr(request(SIX_HOURS_AGO)))

    assert (before.action, before.codex_result) == (ACTION_NONE, "pending")
    assert "pending" in before.reason
    assert (after.action, after.codex_result) == (ACTION_REQUEST_REVIEW, "pending")


def test_back_off_is_measured_from_exactly_the_configured_hours():
    context = pr(request("2026-10-11T07:00:00Z"))

    assert decision_for(context).action == ACTION_REQUEST_REVIEW
    assert decision_for(context, now=NOW.replace(hour=11, minute=59)).action == ACTION_NONE
    assert decision_for(context, retry_hours=6).action == ACTION_NONE
    assert decision_for(pr(request(TWO_HOURS_AGO)), retry_hours=2).action == ACTION_REQUEST_REVIEW


@USAGE_LIMIT_BODIES
def test_new_request_after_a_usage_limit_reply_is_pending_again(body):
    decision = decision_for(pr(request(SIX_HOURS_AGO), usage_limit(SIX_HOURS_AGO, body), job_request(1, TWO_HOURS_AGO)))

    assert (decision.action, decision.codex_result) == (ACTION_NONE, "pending")
    assert decision.requests_posted == 1


# --- AC8: no request for the current head ---------------------------------------


def test_no_request_for_the_current_head_posts_one_request_and_no_move():
    decision = decision_for(pr())

    assert (decision.action, decision.codex_result) == (ACTION_REQUEST_REVIEW, "none")
    assert decision.summary_next is None


def test_codex_result_naming_an_older_commit_posts_one_request_and_no_move():
    stale_clean = codex_comment(codex_clean_body(OLD_SHA[:10]))
    stale_findings = codex_pr_298_findings_review(OLD_SHA)
    before_push = pr(
        timeline=(commit_event(OLD_SHA), request(SIX_HOURS_AGO), codex_comment(codex_clean_body(OLD_SHA[:10])), commit_event(HEAD_SHA))
    )
    force_pushed = pr(
        timeline=(commit_event(OLD_SHA), request(SIX_HOURS_AGO), codex_findings_review(OLD_SHA), force_push_event(before=OLD_SHA, after=HEAD_SHA))
    )

    for context in (pr(stale_clean), pr(stale_findings), before_push, force_pushed):
        decision = decision_for(context)

        assert (decision.action, decision.codex_result) == (ACTION_REQUEST_REVIEW, "none")
        assert decision.requests_posted == 0


# --- AC9: request bound ---------------------------------------------------------


@USAGE_LIMIT_BODIES
def test_resource_blocker_once_the_job_posted_the_maximum_number_of_requests(body):
    posted = (request(SIX_HOURS_AGO), job_request(1), job_request(2), job_request(3))
    unanswered = decision_for(pr(*posted))
    usage_limited = decision_for(pr(*posted, usage_limit(SIX_HOURS_AGO, body)))

    for decision in (unanswered, usage_limited):
        assert decision.action == ACTION_BLOCKER_RESOURCE
        assert decision.requests_posted == 3 and decision.max_requests == 3
        assert decision.marker == action_marker(ACTION_BLOCKER_RESOURCE, HEAD_SHA)


def test_request_bound_counts_only_the_jobs_own_requests_for_the_current_head():
    # Requests by `/implement` and job requests for an older head do not count.
    old_head = (commit_event(OLD_SHA), job_request(1, head=OLD_SHA), job_request(2, head=OLD_SHA), commit_event(HEAD_SHA))
    context = pr(timeline=(*old_head, request(SIX_HOURS_AGO), request(SIX_HOURS_AGO), job_request(1), job_request(2)))
    decision = decision_for(context)

    assert decision.action == ACTION_REQUEST_REVIEW
    assert decision.requests_posted == 2


def test_request_bound_waits_for_the_back_off_and_follows_the_configured_maximum():
    posted = (request(SIX_HOURS_AGO), job_request(1), job_request(2), job_request(3, TWO_HOURS_AGO))

    assert decision_for(pr(*posted)).action == ACTION_NONE
    assert decision_for(pr(request(SIX_HOURS_AGO), job_request(1)), max_requests=1).action == ACTION_BLOCKER_RESOURCE
    assert decision_for(pr(*posted[:3], job_request(3)), max_requests=4).action == ACTION_REQUEST_REVIEW


# --- AC10: unknown reply ----------------------------------------------------------


def test_unknown_reply_posts_an_external_blocker_and_no_move():
    decision = decision_for(pr(request(), codex_comment(CODEX_TASK_REPLY_BODY, url=UNKNOWN_URL)))

    assert decision.action == ACTION_BLOCKER_EXTERNAL
    assert decision.codex_result == "unknown"
    assert decision.codex_url == UNKNOWN_URL
    assert UNKNOWN_URL in decision.reason
    assert decision.summary_next is None


def test_clean_comment_the_gate_rejects_is_an_external_blocker():
    edited = codex_comment(editor="someone-else", editor_type="User")
    decision = decision_for(pr(request(), edited))

    assert decision.action == ACTION_BLOCKER_EXTERNAL
    assert "edited by another account" in decision.reason


# --- AC11: when the job does not act -----------------------------------------------


@pytest.mark.parametrize(
    ("overrides", "status", "expected"),
    [
        ({}, "In implementation", "Story #290 is `In implementation`, not `In review` or `Blocked`."),
        ({}, "Mergeable", "Story #290 is `Mergeable`, not `In review` or `Blocked`."),
        ({}, "in review", "not `In review`"),
        ({}, None, "not set on the project board"),
        ({"is_draft": True}, "In review", "PR is a draft."),
        ({"state": "CLOSED"}, "In review", "PR is closed, not open."),
        ({"state": "MERGED"}, "In review", "PR is merged, not open."),
        ({"linked_issues": (linked_story("executor:codex"),)}, "In review", "carries `executor:codex`"),
        ({"linked_issues": ()}, "In review", "PR has no linked story."),
        ({"linked_issues": (linked_story(),)}, "In review", "has no `executor:` label"),
        (
            {"linked_issues": (linked_story("executor:claude-code-sonnet", "executor:codex"),)},
            "In review",
            "has 2 `executor:` labels",
        ),
        (
            {"linked_issues": (linked_story("executor:claude-code-sonnet"), linked_story("executor:claude-code-haiku", number=291))},
            "In review",
            "more than one linked story",
        ),
    ],
)
def test_no_action_with_the_reason_reported(overrides, status, expected):
    decision = decision_for(pr(request(), codex_comment(), **overrides), status=status)

    assert decision.action == ACTION_NONE
    assert expected in decision.reason
    assert decision.marker is None


def test_incomplete_pr_read_is_an_error_not_a_decision():
    context = pr(request(), codex_comment(), review_evidence_error="PR timeline pagination could not be followed to the end")

    with pytest.raises(BookkeepingError) as error:
        decision_for(context)

    assert error.value.step == "read PR"
    with pytest.raises(BookkeepingError):
        run_bookkeeping(PR, github=FakeGitHub(context), now=NOW)


def test_unreadable_timestamp_is_an_error():
    with pytest.raises(BookkeepingError):
        decision_for(pr(request("not-a-time")))


# --- AC12: idempotency ---------------------------------------------------------------


def test_second_run_posts_no_second_session_summary():
    # Issue #478: the story stays `In review` until the board writer runs; the summary's marker stops a second hand-off.
    github = FakeGitHub(pr(request(), codex_comment()))

    first = run_bookkeeping(PR, github=github, now=NOW)
    second = run_bookkeeping(PR, github=github, now=NOW)

    assert (first.decision.action, first.applied) == (ACTION_MOVE_IN_MERGE, APPLIED)
    assert first.comment_urls == (f"https://github.com/owner/repo/pull/{PR}#issuecomment-job-0",)
    assert (second.decision.action, second.applied, second.comment_urls) == (ACTION_MOVE_IN_MERGE, ALREADY_PRESENT, ())
    assert len(github.pr_comments) == 1
    assert github.status == "In review"
    assert github.pr_comments[0].endswith(f"\n{first.decision.marker}\n")


def test_findings_post_the_summary_and_marker_once_and_write_no_status():
    github = FakeGitHub(pr(request(), codex_pr_298_findings_review(HEAD_SHA)))

    first = run_bookkeeping(PR, github=github, now=NOW)
    second = run_bookkeeping(PR, github=github, now=NOW)

    assert (first.decision.action, first.applied) == (ACTION_MOVE_IN_IMPLEMENTATION, APPLIED)
    assert (second.decision.action, second.applied, second.comment_urls) == (ACTION_MOVE_IN_IMPLEMENTATION, ALREADY_PRESENT, ())
    (summary,) = github.pr_comments
    assert summary.endswith(f"\n{first.decision.marker}\n") and "--next implementation" in summary
    assert github.status == "In review"


def test_second_run_posts_no_second_request():
    github = FakeGitHub(pr(request(SIX_HOURS_AGO)))

    first = run_bookkeeping(PR, github=github, now=NOW)
    second = run_bookkeeping(PR, github=github, now=NOW)

    assert (first.decision.action, first.applied) == (ACTION_REQUEST_REVIEW, APPLIED)
    assert (second.decision.action, second.decision.codex_result) == (ACTION_NONE, "pending")
    assert second.decision.requests_posted == 1
    assert github.pr_comments == [review_request_body(HEAD_SHA, ordinal=1)]
    assert github.story_comments == []


@pytest.mark.parametrize(
    ("events", "action", "blocker_type"),
    [
        ((request(), codex_comment(CODEX_TASK_REPLY_BODY, url=UNKNOWN_URL)), ACTION_BLOCKER_EXTERNAL, "external"),
        ((request(SIX_HOURS_AGO), job_request(1), job_request(2), job_request(3)), ACTION_BLOCKER_RESOURCE, "resource"),
    ],
)
def test_second_run_posts_no_second_blocker(events, action, blocker_type):
    github = FakeGitHub(pr(*events))

    first = run_bookkeeping(PR, github=github, now=NOW)
    second = run_bookkeeping(PR, github=github, now=NOW)

    assert (first.decision.action, first.applied) == (action, APPLIED)
    assert (second.decision.action, second.applied, second.comment_urls) == (action, ALREADY_PRESENT, ())
    assert len(github.story_comments) == 1
    assert github.pr_comments == [] and github.status == "In review"

    lines = github.story_comments[0].splitlines()
    assert lines[:2] == ["## Blocked Declaration", f"Type: {blocker_type}"]
    assert lines[2].startswith("Declared by: codex-review-bookkeeping")
    assert lines[3] == "Blocks: #290 — Story: scenario"
    assert lines[4:7] == ["Feature: #7 Feature F", "Epic: #6 Epic E", "Found under: none"]
    assert lines[7].startswith("Unblocked when: ")
    assert lines[8] == "Owner: PO (@LauraMardones)"
    assert lines[9].startswith("State of in-progress work: PR #123 at head ")
    assert lines[10].startswith("Next step: ")
    assert "Resume instruction" not in github.story_comments[0]
    assert lines[11] == first.decision.marker
    if action == ACTION_BLOCKER_EXTERNAL:
        assert UNKNOWN_URL in github.story_comments[0]


def test_blocker_for_one_head_does_not_suppress_the_blocker_for_the_next_head():
    github = FakeGitHub(pr(request(), codex_comment(CODEX_TASK_REPLY_BODY, url=UNKNOWN_URL)))
    github.story_comments.append(f"old\n{action_marker(ACTION_BLOCKER_EXTERNAL, OLD_SHA, source=UNKNOWN_URL)}\n")

    assert run_bookkeeping(PR, github=github, now=NOW).applied == APPLIED
    assert len(github.story_comments) == 2


def test_dry_run_reports_the_decision_and_mutates_nothing():
    scenarios = (
        pr(request(), codex_comment()),
        pr(request(SIX_HOURS_AGO)),
        pr(request(), codex_comment(CODEX_TASK_REPLY_BODY, url=UNKNOWN_URL)),
    )
    for context in scenarios:
        github = FakeGitHub(context)

        outcome = run_bookkeeping(PR, github=github, now=NOW, dry_run=True)

        assert outcome.applied == DRY_RUN and outcome.comment_urls == ()
        assert outcome.decision.action != ACTION_NONE
        assert github.pr_comments == [] and github.story_comments == []


def test_the_job_has_no_status_write_and_needs_no_board_option():
    # Issue #478 (AC 4): a board without an `Mergeable` option does not stop the hand-off.
    github = FakeGitHub(pr(request(), codex_comment()))

    outcome = run_bookkeeping(PR, github=github, now=NOW)

    assert (outcome.decision.action, outcome.applied) == (ACTION_MOVE_IN_MERGE, APPLIED)
    assert len(github.pr_comments) == 1 and github.pr_comments[0].endswith(f"\n{outcome.decision.marker}\n")
    for gateway in (bookkeeping.GitHubGateway, GhCliGateway):
        assert not hasattr(gateway, "set_story_status")
    source = Path(bookkeeping.__file__).read_text(encoding="utf-8")
    assert "updateProjectV2ItemFieldValue" not in source and "Mergeable" not in source


def test_story_that_left_in_review_during_the_run_is_not_moved():
    github = FakeGitHub(pr(request(), codex_comment()))
    statuses = iter(["In review", "In implementation"])
    fetch_story = github.fetch_story

    def changing(number: int) -> StoryBoard:
        return replace(fetch_story(number), status=next(statuses))

    github.fetch_story = changing

    with pytest.raises(BookkeepingError) as error:
        run_bookkeeping(PR, github=github, now=NOW)

    assert error.value.step == "revalidate decision"
    assert "Story #290 is `In implementation`" in error.value.message
    assert github.pr_comments == []


NEW_HEAD = "1823d34d30e18e32b8cab3519a1be75737fa873e"
MUTATING_SCENARIOS = {
    "move-in-merge": (request(), codex_comment()),
    "move-in-implementation": (request(), codex_pr_298_findings_review(HEAD_SHA)),
    "request-review": (request(SIX_HOURS_AGO),),
    "blocker-external": (request(), codex_comment(CODEX_TASK_REPLY_BODY, url=UNKNOWN_URL)),
    "blocker-resource": (request(SIX_HOURS_AGO), job_request(1), job_request(2), job_request(3)),
}


def _changing_pr(github: FakeGitHub, **changes) -> None:
    """The first read sees the fixture; every later read sees the PR with `changes`."""

    first = github.context
    reads = []

    def fetch_context(number: int) -> PullRequestContext:
        reads.append(number)
        return first if len(reads) == 1 else replace(first, **changes)

    github.fetch_context = fetch_context


@pytest.mark.parametrize("action", sorted(MUTATING_SCENARIOS))
def test_commit_pushed_during_the_run_stops_every_mutation(action):
    github = FakeGitHub(pr(*MUTATING_SCENARIOS[action]))
    assert run_bookkeeping(PR, github=github, now=NOW, dry_run=True).decision.action == action
    _changing_pr(github, head_ref_oid=NEW_HEAD)

    with pytest.raises(BookkeepingError) as error:
        run_bookkeeping(PR, github=github, now=NOW)

    assert error.value.step == "revalidate decision"
    assert HEAD_SHA in error.value.message and NEW_HEAD in error.value.message
    assert "nothing was posted or moved" in error.value.message
    assert github.pr_comments == [] and github.story_comments == []
    assert github.status == "In review"


@pytest.mark.parametrize("changes", [{"is_draft": True}, {"state": "CLOSED"}, {"state": "MERGED"}])
def test_pr_that_stopped_being_open_and_ready_during_the_run_is_not_touched(changes):
    github = FakeGitHub(pr(request(), codex_comment()))
    _changing_pr(github, **changes)

    with pytest.raises(BookkeepingError) as error:
        run_bookkeeping(PR, github=github, now=NOW)

    assert error.value.step == "revalidate decision"
    assert "now `none`" in error.value.message
    assert github.pr_comments == []


def test_required_check_that_fails_during_the_run_stops_the_move_to_in_merge():
    # A rerun flips the check on the same head: no push is involved.
    github = FakeGitHub(pr(request(), codex_comment()))
    _changing_pr(github, status_checks=pr(checks="failure").status_checks)

    with pytest.raises(BookkeepingError) as error:
        run_bookkeeping(PR, github=github, now=NOW)

    assert error.value.step == "revalidate decision"
    assert "was `move-in-merge`" in error.value.message and "now `move-in-implementation`" in error.value.message
    assert github.pr_comments == [] and github.status == "In review"


def test_codex_findings_arriving_during_the_run_stop_the_move_to_in_merge():
    github = FakeGitHub(pr(request(), codex_comment()))
    later = pr(request(), codex_comment(), request(), codex_pr_298_findings_review(HEAD_SHA))
    _changing_pr(github, timeline=later.timeline)

    with pytest.raises(BookkeepingError) as error:
        run_bookkeeping(PR, github=github, now=NOW)

    assert error.value.step == "revalidate decision"
    assert "was `move-in-merge`" in error.value.message and "now `move-in-implementation`" in error.value.message
    assert github.pr_comments == [] and github.status == "In review"


def test_codex_answer_arriving_during_the_run_stops_a_re_request():
    github = FakeGitHub(pr(request(SIX_HOURS_AGO)))
    _changing_pr(github, timeline=pr(request(SIX_HOURS_AGO), codex_comment()).timeline)

    with pytest.raises(BookkeepingError):
        run_bookkeeping(PR, github=github, now=NOW)

    assert github.pr_comments == []


def test_everything_is_read_and_decided_again_immediately_before_the_mutation():
    github = FakeGitHub(pr(request(), codex_comment()))
    calls = []
    for name in ("fetch_context", "fetch_story", "fetch_ci", "fetch_issue_comments", "post_comment"):
        original = getattr(github, name)
        setattr(github, name, lambda *args, _name=name, _original=original: (calls.append(_name), _original(*args))[1])

    run_bookkeeping(PR, github=github, now=NOW)

    assert calls == [
        "fetch_context",
        "fetch_story",
        "fetch_ci",
        "fetch_issue_comments",
        "fetch_context",
        "fetch_story",
        "fetch_ci",
        "fetch_issue_comments",
        "post_comment",
    ]


def test_ineligible_pr_reads_no_board_state_or_story_comments():
    github = FakeGitHub(pr(request(), codex_comment(), is_draft=True))
    github.fetch_story = github.fetch_ci = github.fetch_issue_comments = None  # must not be called

    outcome = run_bookkeeping(PR, github=github, now=NOW)

    assert (outcome.decision.action, outcome.decision.reason) == (ACTION_NONE, "PR is a draft.")


# --- AC14: Session Summary -------------------------------------------------------------


@pytest.mark.skipif(shutil.which("bash") is None, reason="bash is not available")
@pytest.mark.parametrize(
    ("events", "checks", "next_step", "blockers"),
    [
        ((request(), codex_comment()), "success", "merge", "none"),
        ((request(), codex_comment()), "failure", "implementation", "required check failed: pytest"),
        (
            (request(), codex_findings_review(HEAD_SHA)),
            "success",
            "implementation",
            "Codex review findings: https://github.com/owner/repo/pull/123#pullrequestreview-1",
        ),
    ],
)
def test_posted_session_summary_is_the_unmodified_script_output(events, checks, next_step, blockers):
    github = FakeGitHub(pr(*events, checks=checks))
    github.session_summary = run_session_summary

    outcome = run_bookkeeping(PR, github=github, now=NOW)

    decision = outcome.decision
    expected = run_session_summary((
        "--command", "review",
        "--issue", str(STORY),
        "--pr", str(PR),
        "--head", HEAD_SHA,
        "--checks", decision.summary_checks,
        "--blockers", blockers,
        "--next", next_step,
        "--deviation", AUTOMATION_DEVIATION,
    ))  # fmt: skip
    posted = github.pr_comments[0]
    # The script output is posted unchanged; only the hidden idempotency marker follows it.
    assert posted == f"{expected}\n{decision.marker}\n"
    assert expected.splitlines() == [
        "## Session Summary",
        "Command: review",
        f"Issue/PR: #{STORY} / #{PR}",
        f"Head: {HEAD_SHA}",
        f"Checks: {decision.summary_checks}",
        f"Blockers: {blockers}",
        f"Next: {next_step}",
        "Deviation: produced by the codex-review-bookkeeping job without a model session",
    ]


def test_session_summary_failure_is_reported_and_nothing_is_moved(monkeypatch):
    github = FakeGitHub(pr(request(), codex_comment()))

    def broken(arguments):
        raise BookkeepingError("generate Session Summary", "bash not found")

    github.session_summary = broken

    with pytest.raises(BookkeepingError):
        run_bookkeeping(PR, github=github, now=NOW)

    assert github.pr_comments == []




class Completed:
    def __init__(self, stdout: str = "", returncode: int = 0, stderr: str = "") -> None:
        self.stdout, self.returncode, self.stderr = stdout, returncode, stderr

GRANTED = "but your token has only been granted the: ['project', 'repo', 'workflow'] scopes."
SCOPE_HELP = "Please modify your token's scopes at: https://github.com/settings/tokens."


def refused(field: str, *scopes: str) -> str:
    """One refused field in GitHub's wording, as in the failed runs on PR #328."""

    return (
        "Your token has not been granted the required scopes to execute this query. "
        f"The '{field}' field requires one of the following scopes: {list(scopes)}, {GRANTED} {SCOPE_HELP}"
    )

OLDER_SHA = "ab667c97d9bec69cd3c444fc8f4a1c3cdbffc864"
MIDDLE_SHA = "1823d34d30e18e32b8cab3519a1be75737fa873e"
THREAD_BASE = f"https://github.com/owner/repo/pull/{PR}#discussion_r"


def thread(
    number: int,
    *,
    codex: bool = True,
    commit: str | None = OLD_SHA,
    resolved: bool = False,
    outdated: bool = False,
    opener: str | None = None,
) -> ReviewThreadFact:
    return ReviewThreadFact(
        id=f"PRRT_{number}",
        url=f"{THREAD_BASE}{number}",
        is_resolved=resolved,
        is_outdated=outdated,
        opener=opener or (CODEX_BOT if codex else "LauraMardones"),
        opener_is_codex=codex,
        review_commit=commit,
    )


def with_threads(*threads: ReviewThreadFact, events=None) -> FakeGitHub:
    github = FakeGitHub(pr(*(events or (request(), codex_comment()))))
    github.threads = list(threads)
    return github


def blocker_of(github: FakeGitHub) -> str:
    (body,) = github.story_comments
    return body

# --- Run provenance (issue #814) -----------------------------------------------------------------

RUN_URL = "https://github.com/LauraMardones/headless-pr-workflow/actions/runs/9001"


def test_the_summary_carries_the_run_line_after_the_unchanged_marker(capsys):
    github = with_threads(thread(1, commit=OLDER_SHA))

    outcome = run_bookkeeping(PR, github=github, now=NOW, run_url=RUN_URL)

    (summary,) = github.pr_comments
    marker = outcome.decision.marker
    assert marker.startswith(f"<!-- hpw:codex-review-bookkeeping action={ACTION_MOVE_IN_MERGE} head={HEAD_SHA}")
    assert summary.endswith(f"{marker}\nRun: {RUN_URL}\n")
    # One line per resolved thread, after the resolution was confirmed.
    assert capsys.readouterr().err.splitlines() == [f"[THREAD RESOLVED] thread=PRRT_1 pr={PR} head={HEAD_SHA} run={RUN_URL}"]


def test_no_run_line_without_a_run_url_and_the_log_line_reads_a_dash(capsys):
    github = with_threads(thread(1, commit=OLDER_SHA))

    run_bookkeeping(PR, github=github, now=NOW)

    assert "Run:" not in github.pr_comments[0]
    assert capsys.readouterr().err.strip().endswith("run=-")


def test_a_failed_resolution_logs_no_thread_resolved_line(capsys):
    github = with_threads(thread(1, commit=OLDER_SHA), thread(2, commit=MIDDLE_SHA))
    github.fail_resolve_of = "PRRT_2"

    with pytest.raises(BookkeepingError):
        run_bookkeeping(PR, github=github, now=NOW, run_url=RUN_URL)

    lines = capsys.readouterr().err.splitlines()
    assert len(lines) == 1 and "thread=PRRT_1 " in lines[0]


def test_the_review_request_and_the_blocker_carry_the_run_line_after_the_marker():
    request_github = FakeGitHub(pr(request(SIX_HOURS_AGO)))
    run_bookkeeping(PR, github=request_github, now=NOW, run_url=RUN_URL)
    (body,) = request_github.pr_comments
    assert body.endswith(f"{action_marker(ACTION_REQUEST_REVIEW, HEAD_SHA, source='request-1')}\nRun: {RUN_URL}\n")
    assert body.splitlines()[0] == CODEX_REVIEW_TRIGGER_PHRASE

    blocker_github = FakeGitHub(pr(request(), codex_comment(CODEX_TASK_REPLY_BODY, url=UNKNOWN_URL)))
    run_bookkeeping(PR, github=blocker_github, now=NOW, run_url=RUN_URL)
    (blocker,) = blocker_github.story_comments
    assert blocker.endswith(f"{action_marker(ACTION_BLOCKER_EXTERNAL, HEAD_SHA, source=UNKNOWN_URL)}\nRun: {RUN_URL}\n")


def test_the_cli_passes_the_run_url_from_the_environment(monkeypatch):
    seen = {}

    def fake_run(pr, **kwargs):
        seen.update(kwargs)
        raise bookkeeping.BookkeepingError("stop", "stop")

    monkeypatch.setattr(cli, "run_bookkeeping", fake_run)
    monkeypatch.setattr(cli, "GhCliGateway", lambda repo: object())
    monkeypatch.setenv("RUN_URL", RUN_URL)
    cli.main(["codex-review-bookkeeping", "5", "--repo", "o/r"])
    assert seen["run_url"] == RUN_URL
