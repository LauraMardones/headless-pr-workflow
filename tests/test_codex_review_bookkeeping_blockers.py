"""Codex review bookkeeping tests for the hold on an open decision blocker and the next step
of each blocker kind."""

from __future__ import annotations

import headless_pr_workflow.codex_review_bookkeeping as bookkeeping
import json
import pytest
from headless_pr_workflow.codex_review_bookkeeping import ACTION_BLOCKER_EXTERNAL, ACTION_BLOCKER_RESOURCE, ACTION_MOVE_IN_IMPLEMENTATION, ACTION_MOVE_IN_MERGE, ACTION_NONE, ACTION_REQUEST_REVIEW, APPLIED, BookkeepingError, GhCliGateway, NOT_NEEDED, StoryBoard, open_decision_blocker, run_bookkeeping
from headless_pr_workflow.review_policy import CODEX_REVIEW_TRIGGER_PHRASE
from tests.github_scenarios import HEAD_SHA, codex_comment, codex_findings_review, codex_pr_298_findings_review
from tests.test_codex_review_bookkeeping import (
    Completed,
    FakeGitHub,
    NOW,
    OLDER_SHA,
    PR,
    SIX_HOURS_AGO,
    STORY,
    job_request,
    pr,
    request,
    thread,
    with_threads,
)


# --- Hold on an open decision blocker (issue #357) ----------------------------------------------

PO = "LauraMardones"
DECLARATION = "## Blocked Declaration\nType: decision\nQuestion: waive the listed findings for this PR?\n"
BLOCKER_URL = "https://github.com/owner/repo/issues/290#issuecomment-1"


def story_comment(
    body: str, created_at: str, author: str = "claude-bot", url: str | None = None, association: str = "COLLABORATOR"
) -> dict:
    return {
        "body": body,
        "author": author,
        "association": association,
        "created_at": created_at,
        "url": url or BLOCKER_URL,
    }


def held(github: FakeGitHub, *extra: dict) -> FakeGitHub:
    github.story_thread = [story_comment(DECLARATION, "2026-10-11T09:00:00Z"), *extra]
    return github


def assert_untouched(github: FakeGitHub) -> None:
    assert github.pr_comments == [] and github.story_comments == []
    assert github.resolve_calls == [] and github.status == "In review"


def test_open_decision_blocker_holds_a_head_with_no_review_request():
    github = held(FakeGitHub(pr()))

    outcome = run_bookkeeping(PR, github=github, now=NOW)

    assert (outcome.decision.action, outcome.applied) == (ACTION_NONE, NOT_NEEDED)
    assert BLOCKER_URL in outcome.decision.reason and "decision blocker" in outcome.decision.reason
    assert_untouched(github)


def test_open_decision_blocker_keeps_an_old_head_thread_unresolved_after_a_clean_result():
    github = held(with_threads(thread(1, commit=OLDER_SHA)))

    outcome = run_bookkeeping(PR, github=github, now=NOW)

    assert outcome.decision.action == ACTION_NONE
    assert_untouched(github)
    assert github.thread_reads == 0 and not github.threads[0].is_resolved


@pytest.mark.parametrize("events", [(request(), codex_comment()), ()])
def test_open_decision_blocker_dry_run_reports_none(events):
    github = held(FakeGitHub(pr(*events)))

    outcome = run_bookkeeping(PR, github=github, now=NOW, dry_run=True)

    assert (outcome.decision.action, outcome.applied) == (ACTION_NONE, NOT_NEEDED)
    assert_untouched(github)


def test_decision_blocker_holds_a_codex_findings_result_too():
    github = held(FakeGitHub(pr(request(), codex_findings_review(HEAD_SHA))))

    assert run_bookkeeping(PR, github=github, now=NOW).decision.action == ACTION_NONE
    assert_untouched(github)


def test_po_unblock_line_after_the_blocker_restores_todays_decision():
    github = held(FakeGitHub(pr()), story_comment("Waived F1 (#400).\n  /unblock  \n", "2026-10-11T10:00:00Z", PO))

    outcome = run_bookkeeping(PR, github=github, now=NOW)

    assert (outcome.decision.action, outcome.applied) == (ACTION_REQUEST_REVIEW, APPLIED)
    assert len(github.pr_comments) == 1


def test_po_unblock_line_restores_the_move_and_the_thread_resolution():
    github = with_threads(thread(1, commit=OLDER_SHA))
    held(github, story_comment("/unblock", "2026-10-11T10:00:00Z", PO))

    outcome = run_bookkeeping(PR, github=github, now=NOW)

    assert outcome.decision.action == ACTION_MOVE_IN_MERGE
    assert github.resolve_calls == ["PRRT_1"] and github.status == "In review"


@pytest.mark.parametrize(
    "comment",
    [
        story_comment("please do not /unblock yet", "2026-10-11T10:00:00Z", PO),  # inside prose
        story_comment("/unblock", "2026-10-11T10:00:00Z", "someone-else"),  # another account
        story_comment("/unblock", "2026-10-11T08:00:00Z", PO),  # before the declaration
        story_comment("/unblock", "2026-10-11T09:00:00Z", PO),  # not strictly after it
        story_comment("/unblock now", "2026-10-11T10:00:00Z", PO),  # not a line of its own
    ],
)
def test_only_a_po_unblock_line_after_the_latest_blocker_lifts_the_hold(comment):
    github = held(FakeGitHub(pr()), comment)

    assert run_bookkeeping(PR, github=github, now=NOW).decision.action == ACTION_NONE
    assert_untouched(github)


def test_unblock_of_an_earlier_blocker_does_not_lift_a_newer_one():
    github = FakeGitHub(pr())
    github.story_thread = [
        story_comment(DECLARATION, "2026-10-11T09:00:00Z"),
        story_comment("/unblock", "2026-10-11T10:00:00Z", PO),
        story_comment(DECLARATION, "2026-10-11T11:00:00Z", url="https://github.com/owner/repo/issues/290#issuecomment-2"),
    ]

    outcome = run_bookkeeping(PR, github=github, now=NOW)

    assert outcome.decision.action == ACTION_NONE and "issuecomment-2" in outcome.decision.reason


def test_resource_and_external_blockers_do_not_hold():
    github = FakeGitHub(pr())
    github.story_thread = [story_comment("## Blocked Declaration\nType: resource\n", "2026-10-11T09:00:00Z")]

    assert run_bookkeeping(PR, github=github, now=NOW).decision.action == ACTION_REQUEST_REVIEW


def test_decision_blocker_appearing_between_the_two_reads_changes_nothing():
    github = FakeGitHub(pr())
    reads = iter([None, BLOCKER_URL])
    github.fetch_open_decision_blocker = lambda number: next(reads)

    with pytest.raises(BookkeepingError) as error:
        run_bookkeeping(PR, github=github, now=NOW)

    assert error.value.step == "revalidate decision"
    assert_untouched(github)


def test_open_decision_blocker_holds_even_when_the_ci_read_would_fail():
    github = held(FakeGitHub(pr(request(), codex_comment())))

    def failing_read(*_args: object) -> None:
        raise BookkeepingError("read required checks", "HTTP 403")

    github.fetch_ci = github.fetch_issue_comments = failing_read

    outcome = run_bookkeeping(PR, github=github, now=NOW)

    assert (outcome.decision.action, outcome.applied) == (ACTION_NONE, NOT_NEEDED)
    assert BLOCKER_URL in outcome.decision.reason
    assert_untouched(github)


def test_decision_blocker_on_a_story_that_is_not_in_review_is_not_read():
    github = held(FakeGitHub(pr(), status="In implementation"))
    github.fetch_open_decision_blocker = None  # must not be called

    assert run_bookkeeping(PR, github=github, now=NOW).decision.action == ACTION_NONE


def test_gateway_reads_the_open_decision_blocker_with_author_time_and_url(monkeypatch):
    lines = [
        {"body": DECLARATION, "author": "bot", "association": "COLLABORATOR", "created_at": "2026-10-11T09:00:00Z", "url": BLOCKER_URL},
        {"body": "/unblock", "author": PO, "created_at": "2026-10-11T10:00:00Z", "url": "u2"},
    ]
    outputs = iter(["\n".join(json.dumps(x) for x in lines[:1]) + "\n", "\n".join(json.dumps(x) for x in lines) + "\n"])
    monkeypatch.setattr(bookkeeping.subprocess, "run", lambda command, **kwargs: Completed(next(outputs)))
    gateway = GhCliGateway("owner/repo")

    assert gateway.fetch_open_decision_blocker(STORY) == BLOCKER_URL
    assert gateway.fetch_open_decision_blocker(STORY) is None


@pytest.mark.parametrize("association", ["NONE", "CONTRIBUTOR", "FIRST_TIME_CONTRIBUTOR"])
def test_a_declaration_forged_by_an_outsider_does_not_hold_the_story(association):
    forged = story_comment(DECLARATION, "2026-10-11T09:00:00Z", author="stranger", association=association)

    assert open_decision_blocker([forged]) is None
    assert open_decision_blocker([{**forged, "author_type": "Bot"}]) is not None
    assert open_decision_blocker([{**forged, "association": "OWNER"}]) is not None
    assert open_decision_blocker([{**forged, "author": PO, "association": "NONE"}]) is not None


# --- Issue #478: the job acts on a story the board writer shows as Blocked -------------------------


def test_a_story_blocked_by_the_jobs_own_blocker_still_gets_its_findings_marker():
    """Codex finding on PR #541: the board writer shows the story "Blocked" once the job's resource blocker is
    open; a later Codex result must still produce the findings marker the dispatcher's fix round reads."""
    exhausted = (request(SIX_HOURS_AGO), job_request(1), job_request(2), job_request(3))
    github = FakeGitHub(pr(*exhausted))

    first = run_bookkeeping(PR, github=github, now=NOW)
    assert (first.decision.action, first.applied) == (ACTION_BLOCKER_RESOURCE, APPLIED)

    github.status = "Blocked"  # what the board writer shows for the open blocker
    github.context = pr(*exhausted, codex_pr_298_findings_review(HEAD_SHA))
    second = run_bookkeeping(PR, github=github, now=NOW)

    assert (second.decision.action, second.applied) == (ACTION_MOVE_IN_IMPLEMENTATION, APPLIED)
    marker = second.decision.marker
    assert f"action={ACTION_MOVE_IN_IMPLEMENTATION} head={HEAD_SHA}" in marker
    assert len(github.pr_comments) == 1 and github.pr_comments[0].endswith(f"\n{marker}\n")


def test_a_blocked_story_with_an_open_decision_blocker_is_still_held():
    github = held(FakeGitHub(pr(request(), codex_pr_298_findings_review(HEAD_SHA)), status="Blocked"))

    outcome = run_bookkeeping(PR, github=github, now=NOW)

    assert outcome.decision.action == ACTION_NONE and "open decision blocker" in outcome.decision.reason
    assert github.pr_comments == [] and github.story_comments == []


def test_the_entry_guard_is_in_review_or_blocked_only():
    assert bookkeeping.ACTED_ON_STATUSES == ("In review", "Blocked")


def _kind_bodies():
    from headless_pr_workflow.codex_review_bookkeeping import StoryBoard

    story = StoryBoard(number=290, title="Story: scenario", status="In review")
    kinds = {
        "resource": (ACTION_BLOCKER_RESOURCE, "Codex posts a review result"),
        "unknown-reply": (ACTION_BLOCKER_EXTERNAL, "the Codex reply is understood"),
        "threads": (ACTION_BLOCKER_EXTERNAL, "the listed threads are resolved"),
    }
    from headless_pr_workflow.codex_review_bookkeeping import Decision

    return {
        name: bookkeeping.blocker_body(
            Decision(
                pr=123, head_sha="a" * 40, story=290, story_status="In review", codex_result="unknown",
                codex_url=None, action=action, reason="reason", requests_posted=3, max_requests=3,
                marker=f"<!-- m {name} -->", blocker_unblocked_when=unblocked,
            ),
            story,
        )
        for name, (action, unblocked) in kinds.items()
    }


@pytest.mark.parametrize("name", ["resource", "unknown-reply", "threads"])
def test_each_blocker_kind_names_the_next_step_in_three_parts(name):
    from headless_pr_workflow.next_step import GITHUB_REPLY, parse_declaration
    from headless_pr_workflow.review_policy import CODEX_REVIEW_TRIGGER_PHRASE

    body = _kind_bodies()[name]
    step = parse_declaration(body)[None]

    assert (step.command, step.number, step.where) == ("/unblock", 290, GITHUB_REPLY)
    assert step.then
    assert "Resume instruction" not in body
    assert CODEX_REVIEW_TRIGGER_PHRASE not in step.text.lower()


def test_a_blocker_without_a_part_of_the_next_step_fails_the_parser():
    from headless_pr_workflow.next_step import NextStepError, parse

    line = next(l for l in _kind_bodies()["resource"].splitlines() if l.startswith("Next step"))
    for broken in (line.replace("`/unblock`", ""), line.replace("#290", "#"), line.split("; then")[0] + "."):
        with pytest.raises(NextStepError):
            parse(broken)


# ── Feature, Epic and Found under on the job's blockers (issue #1110) ───────────────────


@pytest.mark.parametrize("name", ["resource", "unknown-reply", "threads"])
def test_1110_each_blocker_kind_writes_the_three_fact_lines_right_after_blocks(name):
    from headless_pr_workflow.codex_review_bookkeeping import Decision
    from headless_pr_workflow.dispatcher.session_blocker import read_declaration

    action = ACTION_BLOCKER_RESOURCE if name == "resource" else ACTION_BLOCKER_EXTERNAL
    decision = Decision(pr=123, head_sha="a" * 40, story=290, story_status="In review", codex_result="unknown", codex_url=None,
                        action=action, reason="reason", requests_posted=3, max_requests=3, marker="<!-- m -->",
                        blocker_unblocked_when="x")  # fmt: skip
    story = StoryBoard(number=290, title="Story: scenario", status="In review")
    for facts, expected in ((("#20 F", "#10 E", "none"), ["Feature: #20 F", "Epic: #10 E", "Found under: none"]),
                            (None, ["Feature: unknown", "Epic: unknown", "Found under: unknown"])):
        body = (bookkeeping.blocker_body(decision, story, facts=facts) if facts
                else bookkeeping.blocker_body(decision, story))
        lines = body.splitlines()
        assert lines[3].startswith("Blocks: #290") and lines[4:7] == expected
        assert read_declaration(body)["declared_by"].startswith("codex-review-bookkeeping")


def test_1110_the_gh_gateway_reads_the_facts_through_the_shared_reader_and_unknown_on_a_failed_read(monkeypatch):
    from headless_pr_workflow.dispatcher.gateway import GatewayError

    class Issues:
        def __init__(self, repo):
            assert repo == "o/r"

        def issue_body(self, number):
            raise GatewayError("read issue", "HTTP 502")

    monkeypatch.setattr(bookkeeping, "GhGateway", Issues)

    assert GhCliGateway("o/r").fetch_blocker_facts(290) == ("unknown", "unknown", "unknown")
