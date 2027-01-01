"""Codex review bookkeeping tests for the reply classifier, the receipt format, the status comment
and the not-served reply."""

from __future__ import annotations

import pytest
from dataclasses import replace
from headless_pr_workflow.codex_review_bookkeeping import ACTION_BLOCKER_EXTERNAL, ACTION_BLOCKER_RESOURCE, ACTION_MOVE_IN_IMPLEMENTATION, ACTION_MOVE_IN_MERGE, ACTION_NONE, ACTION_REQUEST_REVIEW, BookkeepingError, NOT_NEEDED, action_marker, decide, review_request_body, run_bookkeeping
from headless_pr_workflow.github import TimelineEvent
from headless_pr_workflow.review_policy import CODEX_REVIEW_TRIGGER_PHRASE, classify_codex_event, evaluate_codex_review, is_codex_review_request
from tests.github_scenarios import CODEX_CODE_REVIEW_USAGE_LIMIT_BODY, CODEX_RECEIPT_MARKER, CODEX_TASK_REPLY_BODY, CODEX_USAGE_LIMIT_BODY, HEAD_SHA, codex_clean_body, codex_comment, codex_findings_review, codex_pr_287_clean_body, codex_pr_298_findings_review, codex_pr_378_clean_receipt_body, codex_pr_378_findings_receipt_body, codex_status_body, commit_event, conversation_comment
from tests.test_codex_review_bookkeeping import (
    CLEAN_URL,
    FakeGitHub,
    NOW,
    PR,
    SIX_HOURS_AGO,
    STORY,
    TWO_HOURS_AGO,
    UNKNOWN_URL,
    ci_of,
    decision_for,
    job_request,
    pr,
    request,
    usage_limit,
)


# --- Recognizer additions ----------------------------------------------------


def test_classifier_recognizes_the_real_codex_payloads():
    assert classify_codex_event(codex_comment(codex_pr_287_clean_body())) == "clean"
    assert classify_codex_event(codex_comment(CODEX_USAGE_LIMIT_BODY)) == "usage-limit"
    assert classify_codex_event(codex_pr_298_findings_review()) == "findings"
    assert classify_codex_event(codex_comment(CODEX_TASK_REPLY_BODY)) == "unknown"


def test_classifier_recognizes_the_codex_usage_limit_reply_for_code_reviews():
    # The real reply of 2026-12-15 (PR #952), read as `unknown` before #1001.
    assert classify_codex_event(codex_comment(CODEX_CODE_REVIEW_USAGE_LIMIT_BODY)) == "usage-limit"


@pytest.mark.parametrize(
    "event",
    [
        pytest.param(
            codex_comment(CODEX_CODE_REVIEW_USAGE_LIMIT_BODY.replace("for code reviews.", "for something else.", 1)),
            id="other-continuation",
        ),
        pytest.param(
            codex_comment(CODEX_CODE_REVIEW_USAGE_LIMIT_BODY.replace("for code reviews.", "for code reviews", 1)),
            id="no-full-stop",
        ),
        pytest.param(codex_comment(f"{CODEX_RECEIPT_MARKER}\n\n{CODEX_CODE_REVIEW_USAGE_LIMIT_BODY}"), id="after-receipt-marker"),
        pytest.param(
            codex_comment(CODEX_CODE_REVIEW_USAGE_LIMIT_BODY, author="LauraMardones", author_type="User"), id="not-the-codex-bot"
        ),
    ],
)
def test_usage_limit_recognizer_fails_closed_for_other_text_or_accounts(event):
    assert classify_codex_event(event) != "usage-limit"


def test_classifier_recognizes_the_codex_progress_comment():
    running = codex_comment(codex_status_body())
    completed = codex_comment(codex_status_body(status="\u2705 **Completed** 2026-10-11T14:15:10Z"))

    assert classify_codex_event(running) == "status"
    assert classify_codex_event(completed) == "status"
    # Only the bot's own comment counts, and it never counts as a clean result.
    assert classify_codex_event(conversation_comment(codex_status_body(), created_at=TWO_HOURS_AGO)) is None
    assert evaluate_codex_review(pr(request(), running)).status == "missing"


def test_progress_comment_is_not_a_reply_so_the_request_stays_pending():
    # Codex posts the progress comment seconds after the first request and edits it afterwards.
    status = codex_comment(codex_status_body(HEAD_SHA[:7]), url=UNKNOWN_URL)
    waiting = decision_for(pr(request(TWO_HOURS_AGO), status))
    overdue = decision_for(pr(request(SIX_HOURS_AGO), status))
    answered = decision_for(pr(request(), status, codex_pr_298_findings_review(HEAD_SHA)))

    assert (waiting.action, waiting.codex_result) == (ACTION_NONE, "pending")
    assert (overdue.action, overdue.codex_result) == (ACTION_REQUEST_REVIEW, "pending")
    assert (answered.action, answered.codex_result) == (ACTION_MOVE_IN_IMPLEMENTATION, "findings")
    assert decision_for(pr(request(), status, codex_comment())).action == ACTION_MOVE_IN_MERGE


def test_classifier_ignores_other_authors_and_fails_closed_on_unknown_reviews():
    human = conversation_comment(codex_clean_body(), created_at=TWO_HOURS_AGO)
    impostor = codex_comment(codex_clean_body(), author_type="User")
    bare_review = replace(codex_findings_review(HEAD_SHA), body="")

    assert classify_codex_event(human) is None
    assert classify_codex_event(impostor) is None
    assert classify_codex_event(commit_event(HEAD_SHA)) is None
    assert classify_codex_event(bare_review) == "unknown"
    # A findings body posted as a comment, or a clean body submitted as a review, is not a known format.
    assert classify_codex_event(codex_comment(codex_pr_298_findings_review().body)) == "unknown"
    assert classify_codex_event(replace(codex_findings_review(HEAD_SHA), body=codex_clean_body())) == "unknown"


def test_review_request_is_a_non_bot_comment_whose_first_line_is_the_phrase():
    trailer = f"{CODEX_REVIEW_TRIGGER_PHRASE}\n\n---\n_Generated by [Claude Code](https://claude.ai/code)_"

    assert is_codex_review_request(request())
    assert is_codex_review_request(request(body=trailer))
    assert is_codex_review_request(job_request(1))
    assert not is_codex_review_request(request(body=f"Please {CODEX_REVIEW_TRIGGER_PHRASE}"))
    assert not is_codex_review_request(request(body=f"Note\n{CODEX_REVIEW_TRIGGER_PHRASE}"))
    assert not is_codex_review_request(request(body=f"{CODEX_REVIEW_TRIGGER_PHRASE} this file"))
    assert not is_codex_review_request(codex_comment(CODEX_REVIEW_TRIGGER_PHRASE))
    assert not is_codex_review_request(replace(codex_findings_review(HEAD_SHA), body=CODEX_REVIEW_TRIGGER_PHRASE))


def test_job_request_starts_with_the_phrase_and_carries_the_marker_on_a_later_line():
    lines = review_request_body(HEAD_SHA, ordinal=2).splitlines()

    assert lines[0] == CODEX_REVIEW_TRIGGER_PHRASE
    assert lines[-1] == action_marker(ACTION_REQUEST_REVIEW, HEAD_SHA, source="request-2")
    assert lines[-1].startswith("<!--") and lines[-1].endswith("-->")


# --- #382: receipt marker ------------------------------------------------------


def receipt_findings_review(body: str) -> TimelineEvent:
    return replace(codex_findings_review(HEAD_SHA), body=body)


def test_receipt_format_clean_comment_from_pr_378_is_a_clean_result():
    clean = codex_comment(codex_pr_378_clean_receipt_body(HEAD_SHA[:10]))
    summary = evaluate_codex_review(pr(request(), clean))
    decision = decision_for(pr(request(), clean))

    assert classify_codex_event(codex_comment(codex_pr_378_clean_receipt_body())) == "clean"
    assert (summary.status, summary.reason, summary.comment_url) == ("accepted", None, CLEAN_URL)
    assert summary.reviewed_commit_prefix == HEAD_SHA[:10]
    assert (decision.action, decision.codex_result) == (ACTION_MOVE_IN_MERGE, "clean")


def test_receipt_format_findings_review_from_pr_378_is_findings():
    findings = receipt_findings_review(codex_pr_378_findings_receipt_body(HEAD_SHA[:10]))
    decision = decision_for(pr(request(), findings))

    assert classify_codex_event(receipt_findings_review(codex_pr_378_findings_receipt_body())) == "findings"
    assert (decision.action, decision.codex_result) == (ACTION_MOVE_IN_IMPLEMENTATION, "findings")


def _receipt_clean(prefix: str = HEAD_SHA[:10]) -> str:
    return codex_pr_378_clean_receipt_body(prefix)


def _receipt_findings(prefix: str = HEAD_SHA[:10]) -> str:
    return codex_pr_378_findings_receipt_body(prefix)


UNKNOWN_RECEIPT_COMMENTS = [
    pytest.param(f"{CODEX_RECEIPT_MARKER}\n\nCodex could not complete this request.", id="marker-then-unknown-text"),
    pytest.param(CODEX_RECEIPT_MARKER, id="marker-only"),
    pytest.param(_receipt_clean().replace("receipt:v1", "receipt:v2"), id="v2-marker"),
    pytest.param(f"Note.\n\n{_receipt_clean()}", id="marker-not-at-start"),
    pytest.param(f"{CODEX_RECEIPT_MARKER}\n{_receipt_clean()}", id="marker-twice"),
    pytest.param(f"{CODEX_RECEIPT_MARKER}\n\n{CODEX_USAGE_LIMIT_BODY}", id="marker-then-usage-limit"),
    pytest.param(CODEX_TASK_REPLY_BODY, id="no-marker-unknown-text"),
]


@pytest.mark.parametrize("body", UNKNOWN_RECEIPT_COMMENTS)
def test_comment_in_an_unknown_receipt_format_stays_unknown_and_is_not_accepted(body):
    comment = codex_comment(body)
    summary = evaluate_codex_review(pr(request(), comment))

    assert classify_codex_event(comment) == "unknown"
    assert summary.status == "invalid"
    assert "in a format the recognizer does not know" in summary.reason


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(f"{CODEX_RECEIPT_MARKER}\n\n### Codex could not finish", id="marker-then-unknown-text"),
        pytest.param(CODEX_RECEIPT_MARKER, id="marker-only"),
        pytest.param(_receipt_findings().replace("receipt:v1", "receipt:v2"), id="v2-marker"),
        pytest.param(f"Note.\n\n{_receipt_findings()}", id="marker-not-at-start"),
        pytest.param(f"{CODEX_RECEIPT_MARKER}\n{_receipt_findings()}", id="marker-twice"),
        pytest.param(CODEX_TASK_REPLY_BODY, id="no-marker-unknown-text"),
    ],
)
def test_review_in_an_unknown_receipt_format_stays_unknown(body):
    assert classify_codex_event(receipt_findings_review(body)) == "unknown"


@pytest.mark.parametrize(
    "event",
    [
        pytest.param(conversation_comment(_receipt_clean(), created_at=TWO_HOURS_AGO), id="human"),
        pytest.param(codex_comment(_receipt_clean(), author="github-actions[bot]"), id="other-bot"),
        pytest.param(codex_comment(_receipt_clean(), author_type="User"), id="user-with-the-bot-login"),
    ],
)
def test_receipt_format_clean_body_from_another_account_is_not_accepted(event):
    assert classify_codex_event(event) is None
    assert evaluate_codex_review(pr(request(), event)).status == "missing"


# --- AC3 / AC4: clean result --------------------------------------------------


def test_clean_result_with_green_required_checks_moves_to_in_merge():
    decision = decision_for(pr(request(), codex_comment()))

    assert decision.action == ACTION_MOVE_IN_MERGE
    assert decision.codex_result == "clean"
    assert decision.codex_url == CLEAN_URL
    assert decision.summary_next == "merge"
    assert decision.summary_blockers == "none"
    assert decision.story == STORY and decision.head_sha == HEAD_SHA


def test_clean_result_waits_while_a_required_check_is_running():
    for checks in ("pending", "absent"):
        decision = decision_for(pr(request(), codex_comment(), checks=checks))

        assert decision.action == ACTION_NONE, checks
        assert decision.codex_result == "clean"
        assert "still running" in decision.reason


def test_clean_result_with_a_failed_required_check_moves_to_in_implementation():
    decision = decision_for(pr(request(), codex_comment(), checks="failure"))

    assert decision.action == ACTION_MOVE_IN_IMPLEMENTATION
    assert decision.summary_next == "implementation"
    assert decision.summary_blockers == "required check failed: pytest"
    assert "pytest" in decision.reason


@pytest.mark.parametrize("status", ["unavailable", "policy_required_unconfigured", "policy_inconsistent", "unknown"])
def test_clean_result_fails_when_required_check_state_cannot_be_read(status):
    context = pr(request(), codex_comment())
    # Built directly: conftest pins the repository policy, which would turn `unavailable` into a pass.
    unreadable = replace(ci_of(context), required_check_status=status, required_checks_satisfied=None)

    with pytest.raises(BookkeepingError) as error:
        decide(context, story_status="In review", ci=unreadable, now=NOW)

    assert error.value.step == "read required checks"
    assert f"`{status}`" in error.value.message


def test_clean_result_fails_when_required_checks_were_not_read():
    with pytest.raises(BookkeepingError):
        decide(pr(request(), codex_comment()), story_status="In review", ci=None, now=NOW)


def test_clean_result_agrees_with_the_approval_gate_when_a_usage_limit_reply_follows():
    context = pr(request(), codex_comment(), request(), usage_limit(TWO_HOURS_AGO))

    assert evaluate_codex_review(context).status == "accepted"
    assert decision_for(context).action == ACTION_MOVE_IN_MERGE


def status_comment(created_at: str = "2026-10-15T16:12:13Z", **body) -> TimelineEvent:
    return replace(codex_comment(codex_status_body(HEAD_SHA[:7], **body), url=UNKNOWN_URL), created_at=created_at)


COMPLETED = {"status": "✅ **Completed** 2026-10-15T16:12:13Z"}


@pytest.mark.parametrize("body", [{}, COMPLETED], ids=["running", "completed"])
def test_status_comment_after_a_clean_result_does_not_supersede_it(body):
    # #376: on PR #375 Codex created its status comment 4 s after the clean result.
    clean = replace(codex_comment(), created_at="2026-10-15T16:12:09Z")
    summary = evaluate_codex_review(pr(request(), clean, status_comment(**body)))

    assert (summary.status, summary.reason, summary.comment_url) == ("accepted", None, CLEAN_URL)


def test_status_comment_then_findings_or_unknown_comment_still_supersedes_a_clean_result():
    findings = evaluate_codex_review(pr(request(), codex_comment(), status_comment(), codex_findings_review(HEAD_SHA)))
    unknown = evaluate_codex_review(pr(request(), codex_comment(), status_comment(), codex_comment(CODEX_TASK_REPLY_BODY)))

    assert findings.status == "superseded"
    assert "newer Codex review submission" in findings.reason
    assert unknown.status == "superseded"
    assert "not a clean result" in unknown.reason


def test_status_body_posted_by_another_account_after_a_clean_result_has_no_effect():
    human = conversation_comment(codex_status_body(HEAD_SHA[:7]), created_at=TWO_HOURS_AGO)
    other_bot = codex_comment(codex_status_body(HEAD_SHA[:7]), author="github-actions[bot]")

    assert evaluate_codex_review(pr(request(), codex_comment(), human, other_bot)).status == "accepted"


def test_without_a_clean_result_the_reason_names_the_latest_non_status_codex_comment():
    task_reply = codex_comment(CODEX_TASK_REPLY_BODY, url="https://x/task-reply")
    unknown = evaluate_codex_review(pr(request(), task_reply, status_comment()))
    limited = evaluate_codex_review(pr(request(), usage_limit(TWO_HOURS_AGO), status_comment()))
    only_status = evaluate_codex_review(pr(request(), status_comment(), status_comment(**COMPLETED)))

    assert (unknown.status, unknown.comment_url) == ("invalid", "https://x/task-reply")
    assert "in a format the recognizer does not know" in unknown.reason
    assert (limited.status, limited.comment_url) == ("invalid", "https://x/usage-limit")
    assert "a usage-limit reply" in limited.reason
    assert (only_status.status, only_status.comment_url) == ("missing", None)


def test_bookkeeping_moves_a_clean_result_on_when_the_status_comment_follows_it():
    # The PR #375 timeline: clean result at 16:12:09Z, status comment created at 16:12:13Z.
    clean = replace(codex_comment(), created_at="2026-10-15T16:12:09Z")
    after = decision_for(pr(request(), clean, status_comment()))
    # The usual order: status comment created before the result and edited after it.
    before = decision_for(pr(request(), status_comment("2026-10-15T16:00:00Z", **COMPLETED), clean))

    assert (after.action, after.codex_result, after.codex_url) == (ACTION_MOVE_IN_MERGE, "clean", CLEAN_URL)
    assert (before.action, before.codex_result) == (ACTION_MOVE_IN_MERGE, "clean")


def test_clean_result_after_findings_on_the_same_head_moves_to_in_merge():
    decision = decision_for(pr(request(), codex_findings_review(HEAD_SHA), request(), codex_comment()))

    assert decision.action == ACTION_MOVE_IN_MERGE


def test_requested_changes_block_the_move_to_in_merge_despite_a_clean_codex_result():
    for checks in ("success", "failure"):
        context = pr(request(), codex_comment(), checks=checks, review_decision="CHANGES_REQUESTED")
        decision = decision_for(context)

        assert evaluate_codex_review(context).status == "accepted"
        assert (decision.action, decision.codex_result) == (ACTION_NONE, "clean")
        assert "CHANGES_REQUESTED" in decision.reason
        assert decision.marker is None

    github = FakeGitHub(pr(request(), codex_comment(), review_decision="CHANGES_REQUESTED"))
    assert run_bookkeeping(PR, github=github, now=NOW).applied == NOT_NEEDED
    assert github.pr_comments == [] and github.status == "In review"


# --- AC5: findings ------------------------------------------------------------


def test_findings_review_on_the_current_head_moves_to_in_implementation():
    review = codex_pr_298_findings_review(HEAD_SHA)
    decision = decision_for(pr(request(), review))

    assert decision.action == ACTION_MOVE_IN_IMPLEMENTATION
    assert decision.codex_result == "findings"
    assert decision.codex_url == review.url
    assert decision.summary_next == "implementation"
    assert review.url in decision.summary_blockers


def test_findings_review_wins_over_an_earlier_clean_result_on_the_same_head():
    decision = decision_for(pr(request(), codex_comment(), request(), codex_pr_298_findings_review(HEAD_SHA)))

    assert decision.action == ACTION_MOVE_IN_IMPLEMENTATION


# --- AC6 / AC7: usage limit and no answer --------------------------------------

# --- #715: the connector's "not served" reply is no answer ------------------------

NOT_SERVED_LINK = (
    "To use Codex here, [create a Codex account and connect to github]"
    "(https://chatgpt.com/codex/cloud/settings/connectors)."
)
NOT_SERVED_PLAIN = "To use Codex here, create a Codex account and connect to github."


def app_request(created_at: str = SIX_HOURS_AGO) -> TimelineEvent:
    return conversation_comment(
        CODEX_REVIEW_TRIGGER_PHRASE,
        created_at=created_at,
        author="hpw-automation[bot]",
        author_type="Bot",
        url="https://x/app-request",
    )


def not_served(created_at: str = SIX_HOURS_AGO, body: str = NOT_SERVED_LINK) -> TimelineEvent:
    return replace(codex_comment(body, url="https://x/not-served"), created_at=created_at)


@pytest.mark.parametrize("body", [NOT_SERVED_LINK, NOT_SERVED_PLAIN, f"  {NOT_SERVED_PLAIN}\n", NOT_SERVED_PLAIN.rstrip(".")])
def test_classifier_reads_the_not_served_reply_as_its_own_kind(body):
    assert classify_codex_event(codex_comment(body)) == "not-served"


@pytest.mark.parametrize(
    "body",
    [
        "To use Codex here, upgrade your plan.",
        f"{NOT_SERVED_PLAIN} Also something else.",
        f"Note: {NOT_SERVED_PLAIN}",
    ],
)
def test_other_bot_text_stays_unknown(body):
    assert classify_codex_event(codex_comment(body)) == "unknown"
    assert classify_codex_event(conversation_comment(NOT_SERVED_PLAIN, created_at=SIX_HOURS_AGO)) is None


def test_pr_714_app_request_and_not_served_reply_gets_a_job_request():
    decision = decision_for(pr(app_request(), not_served()))

    assert (decision.action, decision.codex_result) == (ACTION_REQUEST_REVIEW, "none")
    assert decision.requests_posted == 0
    assert review_request_body(HEAD_SHA, ordinal=1).count(f"action=request-review head={HEAD_SHA} source=request-1") == 1


def test_head_reads_pending_after_the_job_request_and_then_follows_the_result():
    waiting = decision_for(pr(app_request(), not_served(), job_request(1, TWO_HOURS_AGO)))
    clean = decision_for(pr(app_request(), not_served(), job_request(1, TWO_HOURS_AGO), codex_comment()))
    findings = decision_for(
        pr(app_request(), not_served(), job_request(1, TWO_HOURS_AGO), codex_pr_298_findings_review(HEAD_SHA))
    )

    assert (waiting.action, waiting.codex_result, waiting.requests_posted) == (ACTION_NONE, "pending", 1)
    assert (clean.action, clean.codex_result) == (ACTION_MOVE_IN_MERGE, "clean")
    assert (findings.action, findings.codex_result) == (ACTION_MOVE_IN_IMPLEMENTATION, "findings")


def test_not_served_replies_count_toward_the_request_bound():
    posted = (app_request(), not_served(), job_request(1), job_request(2), job_request(3))
    decision = decision_for(pr(*posted, not_served(SIX_HOURS_AGO)))

    assert decision.action == ACTION_BLOCKER_RESOURCE
    assert decision.requests_posted == 3


def test_another_unknown_reply_after_an_app_request_is_still_an_external_blocker():
    decision = decision_for(pr(app_request(), codex_comment(CODEX_TASK_REPLY_BODY, url=UNKNOWN_URL)))

    assert decision.action == ACTION_BLOCKER_EXTERNAL
    assert decision_for(pr(request(SIX_HOURS_AGO), usage_limit(TWO_HOURS_AGO))).action == ACTION_NONE
