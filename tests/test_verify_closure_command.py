import re
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest

from headless_pr_workflow import catch_all
from headless_pr_workflow.catch_all import CATCH_ALL_EPIC, CATCH_ALL_FEATURE
from headless_pr_workflow.next_step import NextStep, parse_declaration
from headless_pr_workflow.closure_verification import (
    CATCH_ALL_CHOICE,
    CATCH_ALL_HEADING,
    CatchAllCandidate,
    CatchAllIssue,
    CatchAllRead,
    listed_catch_all_issues,
    CheckResult,
    CiRun,
    REQUIRED_CHECK_COMMANDS,
    ClosureDeclined,
    NO_SPEC_LINE,
    PO_CHECK,
    Spec,
    SpecCriterion,
    criteria_check_command,
    criteria_check_result,
    read_epic_spec,
    ClosurePartialFailure,
    Comment,
    EvidenceRow,
    Issue,
    PullRequest,
    TechnicalSummary,
    VerificationBlocked,
    continue_closure,
    parse_issue_number,
    verify_closure,
    LESSON_PROPOSALS_HEADING,
    POST_MORTEM_HEADING,
    LessonProposal,
    lesson_proposals_section,
    parse_technical_summary,
    post_mortem_check_command,
    post_mortem_check_result,
    summary_section,
)


SHA = "a" * 40
RUN_URL = "https://example.test/actions/runs/1"
SUMMARY_TIME = "2026-08-09T10:00:00Z"
CONFIRMATION_TIME = "2026-08-09T10:01:00Z"
FACTS = "| Child | Type |\n|---|---|\n| #11 | type:story |\nTotals: 1 children"


@pytest.fixture
def github() -> Mock:
    target = Issue(
        10,
        "Feature",
        "OPEN",
        frozenset({"type:feature"}),
        declared_criteria=("Criterion one",),
    )
    child = Issue(11, "Story", "CLOSED", frozenset({"type:story"}), 10)
    client = Mock()
    client.repository_name.return_value = "LauraMardones/headless-pr-workflow"
    client.issue.return_value = target
    client.native_children.return_value = [child]
    client.metadata_children.return_value = [child]
    client.linked_pull_requests.return_value = [PullRequest(20, True, "b" * 40)]
    client.main_sha.return_value = SHA
    client.summary_urls.return_value = []
    client.ci_pytest_runs.return_value = [CiRun(SHA, "completed", "success", RUN_URL)]
    client.catch_all_issues.return_value = CatchAllRead((), True)
    return client


@pytest.fixture
def local() -> Mock:
    checkout = Mock()
    checkout.head_sha.return_value = SHA
    checkout.epic_spec.return_value = None
    checkout.evidence_rows.return_value = [
        EvidenceRow("Criterion one", "PASS", ("src/example.py:1-5",))
    ]
    checkout.check_results.return_value = [
        CheckResult("python -m pytest tests/test_verify_closure_command.py", "PASS"),
        post_mortem_check_result(10, 0, FACTS),
    ]
    return checkout


@pytest.mark.parametrize("argument", ["", "1 2", "0", "-1", "abc", "--json"])
def test_invalid_arguments_fail_before_collaborators_are_called(
    argument: str, github: Mock, local: Mock
) -> None:
    with pytest.raises(VerificationBlocked, match="exactly one positive integer"):
        verify_closure(argument, github, local)
    github.repository_name.assert_not_called()
    local.head_sha.assert_not_called()


def test_positive_issue_number_is_accepted() -> None:
    assert parse_issue_number("232") == 232


def test_feature_success_inventories_children_and_only_merged_prs(
    github: Mock, local: Mock
) -> None:
    github.linked_pull_requests.return_value = [
        PullRequest(20, True, "b" * 40),
        PullRequest(21, False, None),
    ]

    result = verify_closure("10", github, local)

    assert result.target_type == "type:feature"
    assert [item.issue.number for item in result.inventory] == [11]
    assert [pr.number for pr in result.inventory[0].merged_prs] == [20]
    assert result.should_post_summary is True
    github.native_children.assert_called_once_with(10)
    github.metadata_children.assert_called_once_with(10)


def test_epic_success_requires_closed_feature_children(
    github: Mock, local: Mock
) -> None:
    epic = Issue(
        10,
        "Epic",
        "OPEN",
        frozenset({"type:epic"}),
        declared_criteria=("Criterion one",),
    )
    feature = Issue(11, "Feature", "CLOSED", frozenset({"type:feature"}), 10)
    github.issue.return_value = epic
    github.native_children.return_value = [feature]
    github.metadata_children.return_value = [feature]

    result = verify_closure("10", github, local)

    assert result.target_type == "type:epic"
    assert result.inventory[0].issue == feature


@pytest.mark.parametrize(
    "labels",
    [frozenset(), frozenset({"type:story"}), frozenset({"type:feature", "type:epic"})],
)
def test_invalid_or_ambiguous_target_type_blocks(
    labels: frozenset[str], github: Mock, local: Mock
) -> None:
    github.issue.return_value = Issue(10, "Target", "OPEN", labels)
    with pytest.raises(VerificationBlocked, match="exactly one supported type"):
        verify_closure("10", github, local)


def test_stale_sha_blocks_before_inventory(github: Mock, local: Mock) -> None:
    local.head_sha.return_value = "c" * 40
    with pytest.raises(VerificationBlocked, match="does not match remote main"):
        verify_closure("10", github, local)
    github.native_children.assert_not_called()


def test_conflicting_child_sources_block(github: Mock, local: Mock) -> None:
    native = Issue(11, "Story", "CLOSED", frozenset({"type:story"}), 10)
    conflicting = replace(native, title="Different child data")
    github.native_children.return_value = [native]
    github.metadata_children.return_value = [conflicting]
    with pytest.raises(VerificationBlocked, match="conflicting parent evidence"):
        verify_closure("10", github, local)


def test_open_child_feature_blocks_epic(github: Mock, local: Mock) -> None:
    epic = Issue(
        10,
        "Epic",
        "OPEN",
        frozenset({"type:epic"}),
        declared_criteria=("Criterion one",),
    )
    feature = Issue(11, "Feature", "OPEN", frozenset({"type:feature"}), 10)
    github.issue.return_value = epic
    github.native_children.return_value = [feature]
    github.metadata_children.return_value = [feature]
    with pytest.raises(VerificationBlocked, match="open or invalid child Features"):
        verify_closure("10", github, local)


def test_mixed_type_child_blocks_epic(github: Mock, local: Mock) -> None:
    epic = Issue(
        10,
        "Epic",
        "OPEN",
        frozenset({"type:epic"}),
        declared_criteria=("Criterion one",),
    )
    feature = Issue(
        11,
        "Ambiguous Feature",
        "CLOSED",
        frozenset({"type:feature", "type:epic"}),
        10,
    )
    github.issue.return_value = epic
    github.native_children.return_value = [feature]
    github.metadata_children.return_value = [feature]

    with pytest.raises(VerificationBlocked, match="open or invalid child Features"):
        verify_closure("10", github, local)


def test_missing_declared_criterion_row_blocks(github: Mock, local: Mock) -> None:
    target = replace(
        github.issue.return_value,
        declared_criteria=("Criterion one", "Criterion two"),
    )
    github.issue.return_value = target
    with pytest.raises(VerificationBlocked, match="exactly match declared criteria"):
        verify_closure("10", github, local)


def test_extra_criterion_row_blocks(github: Mock, local: Mock) -> None:
    local.evidence_rows.return_value = [
        EvidenceRow("Criterion one", "PASS", ("src/example.py:1",)),
        EvidenceRow("Undeclared criterion", "PASS", ("src/example.py:2",)),
    ]
    with pytest.raises(VerificationBlocked, match="exactly match declared criteria"):
        verify_closure("10", github, local)


def test_empty_evidence_for_declared_criterion_blocks(
    github: Mock, local: Mock
) -> None:
    local.evidence_rows.return_value = [EvidenceRow("Criterion one", "PASS", ())]
    with pytest.raises(VerificationBlocked, match="criterion is not proven"):
        verify_closure("10", github, local)


def test_failed_criterion_blocks(github: Mock, local: Mock) -> None:
    local.evidence_rows.return_value = [
        EvidenceRow("Criterion one", "FAIL", ("test failed",))
    ]
    with pytest.raises(VerificationBlocked, match="criterion is not proven"):
        verify_closure("10", github, local)


def test_environment_limited_check_blocks(github: Mock, local: Mock) -> None:
    local.check_results.return_value = [
        CheckResult("python -m pytest tests/test_verify_closure_command.py", "BLOCKED")
    ]
    with pytest.raises(VerificationBlocked, match="check is BLOCKED"):
        verify_closure("10", github, local)


def test_missing_required_checks_blocks_arbitrary_passing_command(
    github: Mock, local: Mock
) -> None:
    local.check_results.return_value = [
        CheckResult("echo not-the-required-tests", "PASS")
    ]
    with pytest.raises(VerificationBlocked, match="required check is missing") as error:
        verify_closure("10", github, local)
    assert "python -m pytest tests/test_verify_closure_command.py" in str(error.value)


def test_full_local_suite_is_not_a_required_check() -> None:
    assert REQUIRED_CHECK_COMMANDS == {
        "python -m pytest tests/test_verify_closure_command.py"
    }


def test_success_records_ci_row_with_run_url_and_sha(github: Mock, local: Mock) -> None:
    result = verify_closure("10", github, local)
    assert CheckResult(f"CI pytest on {SHA}", "PASS", RUN_URL) in result.checks
    github.ci_pytest_runs.assert_called_once_with(SHA)


def _ci(*runs: CiRun, github: Mock, local: Mock) -> None:
    github.ci_pytest_runs.return_value = list(runs)


@pytest.mark.parametrize(
    ("runs", "message"),
    [
        ([], rf"check is BLOCKED: CI pytest on {SHA} \(no CI run for {SHA}"),
        (
            [CiRun("b" * 40, "completed", "success", RUN_URL)],
            rf"no CI run for {SHA} \(runs found only for {'b' * 40}\)",
        ),
        (
            [CiRun(SHA, "queued", None, RUN_URL)],
            f"{RUN_URL} is queued; run again when CI finishes",
        ),
        (
            [CiRun(SHA, "in_progress", None, RUN_URL)],
            f"{RUN_URL} is in_progress; run again when CI finishes",
        ),
        ([CiRun(SHA, "completed", "failure", RUN_URL)], f"check is FAIL.*{RUN_URL}"),
        ([CiRun(SHA, "completed", "timed_out", RUN_URL)], f"check is FAIL.*{RUN_URL}"),
        (
            [CiRun(SHA, "completed", "cancelled", RUN_URL)],
            f"check is BLOCKED.*{RUN_URL}",
        ),
        (
            [CiRun(SHA, "completed", "skipped", RUN_URL)],
            f"check is BLOCKED.*{RUN_URL}",
        ),
        (
            [
                CiRun(SHA, "completed", "success", RUN_URL, attempt=1),
                CiRun(SHA, "in_progress", None, "https://example.test/r2", attempt=2),
            ],
            "r2 is in_progress",
        ),
        (
            [
                CiRun(SHA, "completed", "failure", RUN_URL, attempt=1),
                CiRun(SHA, "completed", "success", "https://example.test/r2", attempt=2),
            ],
            None,
        ),
        (
            # distinct runs: an older run at attempt 2 must not beat a newer run at attempt 1
            [
                CiRun(SHA, "completed", "success", RUN_URL, attempt=2, run_id=10),
                CiRun(SHA, "in_progress", None, "https://example.test/r2", attempt=1, run_id=20),
            ],
            "r2 is in_progress",
        ),
        (
            [
                CiRun(SHA, "completed", "success", RUN_URL, attempt=2, run_id=10),
                CiRun(SHA, "completed", "failure", "https://example.test/r2", attempt=1, run_id=20),
            ],
            "check is FAIL.*r2",
        ),
        (
            [
                CiRun(SHA, "completed", "failure", RUN_URL, attempt=3, run_id=10),
                CiRun(SHA, "completed", "success", "https://example.test/r2", attempt=1, run_id=20),
            ],
            None,
        ),
    ],
)
def test_ci_failure_modes_fail_closed(
    github: Mock, local: Mock, runs: list[CiRun], message: str | None
) -> None:
    _ci(*runs, github=github, local=local)
    if message is None:
        verify_closure("10", github, local)
        return
    with pytest.raises(VerificationBlocked, match=message):
        verify_closure("10", github, local)


def test_unreadable_ci_data_blocks_naming_the_failing_read(
    github: Mock, local: Mock
) -> None:
    github.ci_pytest_runs.side_effect = RuntimeError("HTTP 403 check-runs")
    with pytest.raises(VerificationBlocked, match="CI data cannot be read: HTTP 403"):
        verify_closure("10", github, local)


def test_ci_row_for_another_sha_is_not_accepted(github: Mock, local: Mock) -> None:
    local.check_results.return_value = [
        *local.check_results.return_value,
        CheckResult(f"CI pytest on {'b' * 40}", "PASS", RUN_URL),
    ]
    github.ci_pytest_runs.return_value = [CiRun("b" * 40, "completed", "success", RUN_URL)]
    with pytest.raises(VerificationBlocked, match="no CI run"):
        verify_closure("10", github, local)


def test_tests_workflow_runs_on_pull_request_and_push_to_main() -> None:
    import re
    from pathlib import Path

    workflow = (
        Path(__file__).resolve().parents[1] / ".github/workflows/tests.yml"
    ).read_text(encoding="utf-8")
    assert re.search(r"^on:\n  pull_request:\n(?:    .*\n)*?    branches: \[main\]\n  push:\n    branches: \[main\]\n", workflow, re.M)
    assert workflow.count("name: pytest\n") == 1
    assert "run: python -m pytest -n auto --shard-index ${{ matrix.part }} --shard-count 3" in workflow


def test_changed_main_on_final_refresh_blocks(github: Mock, local: Mock) -> None:
    github.main_sha.side_effect = [SHA, "d" * 40]
    with pytest.raises(VerificationBlocked, match="main changed during verification"):
        verify_closure("10", github, local)


def test_changed_criteria_on_final_refresh_blocks(github: Mock, local: Mock) -> None:
    initial = github.issue.return_value
    refreshed = replace(
        initial,
        declared_criteria=("Criterion one", "New criterion"),
    )
    github.issue.side_effect = [initial, refreshed]

    with pytest.raises(
        VerificationBlocked, match="declared criteria changed during verification"
    ):
        verify_closure("10", github, local)
    github.summary_urls.assert_not_called()


def test_repeated_verification_returns_existing_summary(
    github: Mock, local: Mock
) -> None:
    url = (
        "https://github.com/LauraMardones/headless-pr-workflow/issues/10#issuecomment-1"
    )
    github.summary_urls.return_value = [url]

    result = verify_closure("10", github, local)

    assert result.should_post_summary is False
    assert result.existing_summary_url == url
    github.summary_urls.assert_called_once_with(
        f"<!-- verify-closure:issue=10;main={SHA} -->"
    )


def test_duplicate_authoritative_summaries_block(github: Mock, local: Mock) -> None:
    github.summary_urls.return_value = ["url-1", "url-2"]
    with pytest.raises(VerificationBlocked, match="multiple authoritative summaries"):
        verify_closure("10", github, local)


@pytest.fixture
def closure_github() -> Mock:
    client = Mock()
    client.repository_name.return_value = "LauraMardones/headless-pr-workflow"
    client.issue.return_value = Issue(
        10, "Feature", "OPEN", frozenset({"type:feature"})
    )
    client.main_sha.return_value = SHA
    client.technical_summaries.return_value = [
        TechnicalSummary(
            10,
            "type:feature",
            SHA,
            SUMMARY_TIME,
            "https://example.test/summary",
            ("python -m pytest tests/test_verify_closure_command.py",),
        )
    ]
    client.comments.return_value = [
        Comment(
            "LauraMardones",
            "yes",
            CONFIRMATION_TIME,
            "https://example.test/confirmation",
        )
    ]
    client.child_features.return_value = []
    client.closing_evidence_urls.return_value = []
    client.post_closing_evidence.return_value = "https://example.test/closing"
    return client


def test_valid_feature_confirmation_closes_and_posts_evidence(
    closure_github: Mock,
) -> None:
    result = continue_closure("10", closure_github)

    assert result.action == "CLOSED"
    closure_github.close_issue.assert_called_once_with(10)
    body = closure_github.post_closing_evidence.call_args.args[1]
    assert f"<!-- verify-closure-close:issue=10;main={SHA} -->" in body
    assert "Close result: closed" in body
    assert "https://example.test/confirmation" in body


def test_valid_epic_approval_rechecks_closed_features(closure_github: Mock) -> None:
    closure_github.issue.return_value = Issue(
        10, "Epic", "OPEN", frozenset({"type:epic"})
    )
    closure_github.technical_summaries.return_value = [
        TechnicalSummary(10, "type:epic", SHA, SUMMARY_TIME, "summary")
    ]
    closure_github.comments.return_value = [
        Comment(
            "LauraMardones",
            "yes",
            CONFIRMATION_TIME,
            "confirmation",
        )
    ]
    closure_github.child_features.return_value = [
        Issue(11, "Feature", "CLOSED", frozenset({"type:feature"}), 10)
    ]

    assert continue_closure("10", closure_github).action == "CLOSED"
    assert closure_github.child_features.call_count == 2
    closure_github.child_features.assert_called_with(10)


@pytest.mark.parametrize(
    ("comment", "message"),
    [
        (None, "exactly one fresh"),
        (
            Comment(
                "LauraMardones",
                "yes",
                "2026-08-09T09:59:00Z",
                "old",
            ),
            "exactly one fresh",
        ),
        (
            Comment(
                "someone-else",
                "yes",
                CONFIRMATION_TIME,
                "wrong-author",
            ),
            "exactly one fresh",
        ),
        (
            Comment(
                "LauraMardones",
                "Looks good, yes let's close this.",
                CONFIRMATION_TIME,
                "ambiguous",
            ),
            "exactly one fresh",
        ),
        (
            Comment(
                "LauraMardones",
                "yes",
                CONFIRMATION_TIME,
                "edited",
                edited=True,
            ),
            "exactly one fresh",
        ),
    ],
)
def test_invalid_confirmation_blocks_without_mutation(
    closure_github: Mock, comment: Comment | None, message: str
) -> None:
    closure_github.comments.return_value = [] if comment is None else [comment]

    with pytest.raises(VerificationBlocked, match=message):
        continue_closure("10", closure_github)
    closure_github.close_issue.assert_not_called()
    closure_github.post_closing_evidence.assert_not_called()


@pytest.mark.parametrize("body", ["yes", "Yes", "YES", "  yes  "])
def test_case_insensitive_whole_comment_yes_confirms(
    closure_github: Mock, body: str
) -> None:
    closure_github.comments.return_value = [
        Comment("LauraMardones", body, CONFIRMATION_TIME, "confirmation")
    ]

    result = continue_closure("10", closure_github)

    assert result.action == "CLOSED"


def test_multiple_valid_confirmations_are_ambiguous(closure_github: Mock) -> None:
    closure_github.comments.return_value *= 2
    with pytest.raises(VerificationBlocked, match="exactly one fresh"):
        continue_closure("10", closure_github)


@pytest.mark.parametrize("body", ["no", "No", "NO", "  no  "])
def test_case_insensitive_whole_comment_no_declines_closure(
    closure_github: Mock, body: str
) -> None:
    closure_github.comments.return_value = [
        Comment("LauraMardones", body, CONFIRMATION_TIME, "decline")
    ]

    with pytest.raises(ClosureDeclined) as error:
        continue_closure("10", closure_github)

    assert error.value.confirmation.url == "decline"
    closure_github.close_issue.assert_not_called()
    closure_github.post_closing_evidence.assert_not_called()


def test_no_embedded_in_prose_does_not_decline(closure_github: Mock) -> None:
    closure_github.comments.return_value = [
        Comment(
            "LauraMardones",
            "No, not yet — still reviewing.",
            CONFIRMATION_TIME,
            "not-a-decline",
        )
    ]

    with pytest.raises(VerificationBlocked, match="exactly one fresh"):
        continue_closure("10", closure_github)
    closure_github.close_issue.assert_not_called()
    closure_github.post_closing_evidence.assert_not_called()


def test_mixed_yes_and_no_replies_are_ambiguous(closure_github: Mock) -> None:
    closure_github.comments.return_value = [
        Comment("LauraMardones", "yes", CONFIRMATION_TIME, "confirmation"),
        Comment("LauraMardones", "no", "2026-08-09T10:02:00Z", "decline"),
    ]

    with pytest.raises(VerificationBlocked, match="exactly one fresh"):
        continue_closure("10", closure_github)
    closure_github.close_issue.assert_not_called()
    closure_github.post_closing_evidence.assert_not_called()


def test_stale_summary_sha_blocks(closure_github: Mock) -> None:
    closure_github.main_sha.return_value = "b" * 40
    with pytest.raises(VerificationBlocked, match="rerun technical verification"):
        continue_closure("10", closure_github)
    closure_github.close_issue.assert_not_called()


def test_wrong_initial_target_number_blocks(closure_github: Mock) -> None:
    closure_github.issue.return_value = replace(
        closure_github.issue.return_value, number=11
    )

    with pytest.raises(VerificationBlocked, match="target issue number does not match"):
        continue_closure("10", closure_github)
    closure_github.close_issue.assert_not_called()
    closure_github.post_closing_evidence.assert_not_called()


def test_wrong_target_number_on_final_refresh_blocks(closure_github: Mock) -> None:
    initial = closure_github.issue.return_value
    closure_github.issue.side_effect = [initial, replace(initial, number=11)]

    with pytest.raises(VerificationBlocked, match="number changed before closure"):
        continue_closure("10", closure_github)
    closure_github.close_issue.assert_not_called()
    closure_github.post_closing_evidence.assert_not_called()


def test_state_change_on_final_refresh_blocks(closure_github: Mock) -> None:
    initial = closure_github.issue.return_value
    closure_github.issue.side_effect = [initial, replace(initial, state="CLOSED")]

    with pytest.raises(VerificationBlocked, match="state changed before closure"):
        continue_closure("10", closure_github)
    closure_github.close_issue.assert_not_called()


def test_confirmation_change_on_final_refresh_blocks(closure_github: Mock) -> None:
    closure_github.comments.side_effect = [closure_github.comments.return_value, []]

    with pytest.raises(VerificationBlocked, match="confirmation changed"):
        continue_closure("10", closure_github)
    closure_github.close_issue.assert_not_called()


def test_late_no_beside_original_yes_is_ambiguous_at_final_refresh(
    closure_github: Mock,
) -> None:
    initial_comments = closure_github.comments.return_value
    decline = Comment(
        "LauraMardones", "no", "2026-08-09T10:02:00Z", "late-decline"
    )
    closure_github.comments.side_effect = [
        initial_comments,
        initial_comments + [decline],
    ]

    with pytest.raises(VerificationBlocked, match="confirmation changed"):
        continue_closure("10", closure_github)
    closure_github.close_issue.assert_not_called()
    closure_github.post_closing_evidence.assert_not_called()


def test_no_replacing_yes_at_final_refresh_declines(closure_github: Mock) -> None:
    decline = Comment(
        "LauraMardones", "no", "2026-08-09T10:02:00Z", "late-decline"
    )
    closure_github.comments.side_effect = [
        closure_github.comments.return_value,
        [decline],
    ]

    with pytest.raises(ClosureDeclined) as error:
        continue_closure("10", closure_github)

    assert error.value.confirmation.url == "late-decline"
    closure_github.close_issue.assert_not_called()
    closure_github.post_closing_evidence.assert_not_called()


def test_multiple_no_replies_at_final_refresh_is_ambiguous(
    closure_github: Mock,
) -> None:
    closure_github.comments.side_effect = [
        closure_github.comments.return_value,
        [
            Comment("LauraMardones", "no", "2026-08-09T10:02:00Z", "decline-1"),
            Comment("LauraMardones", "no", "2026-08-09T10:03:00Z", "decline-2"),
        ],
    ]

    with pytest.raises(VerificationBlocked, match="confirmation changed"):
        continue_closure("10", closure_github)
    closure_github.close_issue.assert_not_called()
    closure_github.post_closing_evidence.assert_not_called()


def test_open_epic_child_blocks_before_mutation(closure_github: Mock) -> None:
    closure_github.issue.return_value = Issue(
        10, "Epic", "OPEN", frozenset({"type:epic"})
    )
    closure_github.technical_summaries.return_value = [
        TechnicalSummary(10, "type:epic", SHA, SUMMARY_TIME, "summary")
    ]
    closure_github.comments.return_value = [
        Comment(
            "LauraMardones",
            "yes",
            CONFIRMATION_TIME,
            "confirmation",
        )
    ]
    closure_github.child_features.return_value = [
        Issue(11, "Feature", "OPEN", frozenset({"type:feature"}), 10)
    ]
    with pytest.raises(VerificationBlocked, match="#11"):
        continue_closure("10", closure_github)
    closure_github.close_issue.assert_not_called()


def test_already_closed_with_evidence_is_noop(closure_github: Mock) -> None:
    closure_github.issue.return_value = replace(
        closure_github.issue.return_value, state="CLOSED"
    )
    closure_github.closing_evidence_urls.return_value = ["existing-evidence"]

    result = continue_closure("10", closure_github)

    assert result.action == "NOOP"
    assert result.evidence_url == "existing-evidence"
    closure_github.close_issue.assert_not_called()
    closure_github.post_closing_evidence.assert_not_called()


def test_already_closed_without_evidence_repairs_comment(closure_github: Mock) -> None:
    closure_github.issue.return_value = replace(
        closure_github.issue.return_value, state="CLOSED"
    )

    result = continue_closure("10", closure_github)

    assert result.action == "REPAIRED"
    closure_github.close_issue.assert_not_called()
    closure_github.post_closing_evidence.assert_called_once()


def test_close_failure_does_not_post_success_evidence(closure_github: Mock) -> None:
    closure_github.close_issue.side_effect = RuntimeError("API failed")
    with pytest.raises(RuntimeError, match="API failed"):
        continue_closure("10", closure_github)
    closure_github.post_closing_evidence.assert_not_called()


def test_comment_failure_after_close_reports_repair_action(
    closure_github: Mock,
) -> None:
    closure_github.post_closing_evidence.side_effect = RuntimeError("API failed")
    with pytest.raises(ClosurePartialFailure, match="rerun to repair"):
        continue_closure("10", closure_github)
    closure_github.close_issue.assert_called_once_with(10)


# --- Epic with a merged spec (issue #463) ---

EPIC_SPEC_TEXT = """# Spec

## Goal

Ship the thing.

## Acceptance Criteria

Intro line.

- **E1:** First criterion.
  - **Verified by:** closure evidence showing the thing.
- **E2:** Second criterion.
  - **Verified by:** the PO follows one chain.

## Decisions
"""
E1 = "E1: First criterion."
E2 = "E2: Second criterion."
CRITERIA_CHECK = criteria_check_command(10, SHA)


def _spec(path: str = "specs/10-x/spec.md") -> Spec:
    return Spec(
        path,
        "Ship the thing.",
        (
            SpecCriterion("E1", "First criterion.", "closure evidence showing it."),
            SpecCriterion("E2", "Second criterion.", "The PO follows one chain."),
        ),
    )


@pytest.fixture
def epic(github: Mock, local: Mock) -> tuple[Mock, Mock]:
    github.issue.return_value = Issue(
        10,
        "Epic",
        "OPEN",
        frozenset({"type:epic"}),
        declared_criteria=("Body criterion that must be ignored",),
    )
    github.native_children.return_value = []
    github.metadata_children.return_value = []
    local.epic_spec.return_value = _spec()
    local.evidence_rows.return_value = [
        EvidenceRow(E1, "PASS", ("src/a.py:1",)),
        EvidenceRow(E2, "PASS", ("src/b.py:2",)),
    ]
    local.check_results.return_value = [
        *local.check_results.return_value,
        CheckResult(CRITERIA_CHECK, "PASS", "#10: pass"),
    ]
    return github, local


def test_epic_criteria_come_from_spec_not_issue_body(epic: tuple[Mock, Mock]) -> None:
    result = verify_closure("10", *epic)

    assert result.spec == _spec()
    assert [row.criterion for row in result.evidence] == [E1, E2]
    assert result.spec_line == f"- Spec: specs/10-x/spec.md @ {SHA}"


@pytest.mark.parametrize(
    "rows",
    [
        [EvidenceRow(E1, "PASS", ("x",))],
        [
            EvidenceRow(E1, "PASS", ("x",)),
            EvidenceRow(E2, "PASS", ("x",)),
            EvidenceRow("E3: extra", "PASS", ("x",)),
        ],
        [EvidenceRow(E2, "PASS", ("x",)), EvidenceRow(E1, "PASS", ("x",))],
        [EvidenceRow("Body criterion that must be ignored", "PASS", ("x",))],
    ],
)
def test_epic_rows_must_match_spec_exactly(
    rows: list[EvidenceRow], epic: tuple[Mock, Mock]
) -> None:
    epic[1].evidence_rows.return_value = rows
    with pytest.raises(VerificationBlocked, match="exactly match declared criteria"):
        verify_closure("10", *epic)


def test_spec_problem_from_reader_blocks_without_summary(
    epic: tuple[Mock, Mock],
) -> None:
    epic[1].epic_spec.side_effect = VerificationBlocked("more than one spec folder")
    with pytest.raises(VerificationBlocked, match="more than one spec folder"):
        verify_closure("10", *epic)
    epic[1].evidence_rows.assert_not_called()
    epic[0].summary_urls.assert_not_called()


@pytest.mark.parametrize(
    "spec",
    [
        Spec("specs/10-x/spec.md", "", _spec().criteria),
        Spec("specs/10-x/spec.md", "Goal.", ()),
    ],
)
def test_model_blocks_spec_without_goal_or_criteria(
    spec: Spec, epic: tuple[Mock, Mock]
) -> None:
    epic[1].epic_spec.return_value = spec
    with pytest.raises(VerificationBlocked, match="no Goal or Epic criterion"):
        verify_closure("10", *epic)


def _spec_folder(tmp_path: Path, name: str, text: str | None) -> None:
    folder = tmp_path / "specs" / name
    folder.mkdir(parents=True)
    if text is not None:
        (folder / "spec.md").write_text(text, encoding="utf-8")


def test_read_epic_spec_parses_goal_criteria_and_verified_by(tmp_path: Path) -> None:
    _spec_folder(tmp_path, "10-x", EPIC_SPEC_TEXT)
    _spec_folder(tmp_path, "100-other", "not read")

    spec = read_epic_spec(tmp_path, 10)

    assert spec is not None
    assert spec.path == "specs/10-x/spec.md"
    assert spec.goal == "Ship the thing."
    assert spec.declared_criteria == (E1, E2)
    assert [c.po_may_check for c in spec.criteria] == [False, True]


def test_read_epic_spec_none_when_no_folder(tmp_path: Path) -> None:
    assert read_epic_spec(tmp_path, 10) is None
    _spec_folder(tmp_path, "11-x", EPIC_SPEC_TEXT)
    assert read_epic_spec(tmp_path, 10) is None


@pytest.mark.parametrize(
    ("folders", "text", "message"),
    [
        (("10-a", "10-b"), EPIC_SPEC_TEXT, "more than one spec folder"),
        (("10-a",), None, "spec cannot be read"),
        (("10-a",), EPIC_SPEC_TEXT.replace("## Goal", "## Aim"), "no Goal"),
        (("10-a",), EPIC_SPEC_TEXT.replace("## Goal\n\nShip the thing.", "## Goal\n"), "no Goal"),
        (("10-a",), EPIC_SPEC_TEXT.replace("**E", "**X"), "no Epic criterion"),
    ],
)
def test_read_epic_spec_blocks_bad_specs(
    tmp_path: Path, folders: tuple[str, ...], text: str | None, message: str
) -> None:
    for name in folders:
        _spec_folder(tmp_path, name, text)
    with pytest.raises(VerificationBlocked, match=message):
        read_epic_spec(tmp_path, 10)


def test_missing_coverage_check_blocks(epic: tuple[Mock, Mock]) -> None:
    epic[1].check_results.return_value = epic[1].check_results.return_value[:-1]
    with pytest.raises(VerificationBlocked, match="required check is missing") as error:
        verify_closure("10", *epic)
    assert "scripts/criteria-check --epic 10" in str(error.value)


@pytest.mark.parametrize(("code", "outcome"), [(0, "PASS"), (1, "FAIL"), (2, "BLOCKED")])
def test_coverage_check_exit_codes(
    code: int, outcome: str, epic: tuple[Mock, Mock]
) -> None:
    check = criteria_check_result(10, SHA, code, "#10: text\n")
    assert check == CheckResult(CRITERIA_CHECK, outcome, "#10: text")
    assert CRITERIA_CHECK == (
        f"scripts/criteria-check --epic 10 --repo LauraMardones/headless-pr-workflow --ref {SHA}"
    )
    epic[1].check_results.return_value = [
        *epic[1].check_results.return_value[:-1],
        check,
    ]
    if outcome == "PASS":
        assert verify_closure("10", *epic).checks[-2] == check
    else:
        with pytest.raises(VerificationBlocked, match=f"check is {outcome}"):
            verify_closure("10", *epic)


def test_coverage_check_not_required_for_feature_or_epic_without_spec(
    github: Mock, local: Mock
) -> None:
    assert verify_closure("10", github, local).spec_line is None

    github.issue.return_value = Issue(
        10, "Epic", "OPEN", frozenset({"type:epic"}), declared_criteria=("Criterion one",)
    )
    github.native_children.return_value = []
    github.metadata_children.return_value = []
    result = verify_closure("10", github, local)
    assert all(CRITERIA_CHECK != check.command for check in result.checks)


def test_epic_without_spec_uses_issue_body_and_reports_no_spec(
    github: Mock, local: Mock
) -> None:
    github.issue.return_value = Issue(
        10, "Epic", "OPEN", frozenset({"type:epic"}), declared_criteria=("Criterion one",)
    )
    github.native_children.return_value = []
    github.metadata_children.return_value = []

    result = verify_closure("10", github, local)

    assert result.spec is None
    assert result.spec_line == f"- {NO_SPEC_LINE}"
    assert NO_SPEC_LINE == "Spec: none found — criteria taken from the issue body"


def test_po_check_without_spec_blocks(github: Mock, local: Mock) -> None:
    github.issue.return_value = Issue(
        10, "Epic", "OPEN", frozenset({"type:epic"}), declared_criteria=("Criterion one",)
    )
    github.native_children.return_value = []
    github.metadata_children.return_value = []
    local.evidence_rows.return_value = [
        EvidenceRow("Criterion one", PO_CHECK, ("x",), ("1. do it",))
    ]
    with pytest.raises(VerificationBlocked, match="PO CHECK is not allowed"):
        verify_closure("10", github, local)


def test_po_check_with_steps_passes(epic: tuple[Mock, Mock]) -> None:
    epic[1].evidence_rows.return_value = [
        EvidenceRow(E1, "PASS", ("src/a.py:1",)),
        EvidenceRow(E2, PO_CHECK, ("coverage output",), ("1. Open #5.", "2. Follow it.")),
    ]
    result = verify_closure("10", *epic)
    assert result.po_check_criteria == (E2,)


def test_po_check_without_steps_blocks(epic: tuple[Mock, Mock]) -> None:
    epic[1].evidence_rows.return_value = [
        EvidenceRow(E1, "PASS", ("x",)),
        EvidenceRow(E2, PO_CHECK, ("coverage output",)),
    ]
    with pytest.raises(VerificationBlocked, match="no steps for the PO"):
        verify_closure("10", *epic)


def test_po_check_on_criterion_without_the_po_blocks(epic: tuple[Mock, Mock]) -> None:
    epic[1].evidence_rows.return_value = [
        EvidenceRow(E1, PO_CHECK, ("x",), ("1. do it",)),
        EvidenceRow(E2, "PASS", ("x",)),
    ]
    with pytest.raises(VerificationBlocked, match="PO CHECK is not allowed"):
        verify_closure("10", *epic)


def test_po_check_without_evidence_blocks(epic: tuple[Mock, Mock]) -> None:
    epic[1].evidence_rows.return_value = [
        EvidenceRow(E1, "PASS", ("x",)),
        EvidenceRow(E2, PO_CHECK, (), ("1. do it",)),
    ]
    with pytest.raises(VerificationBlocked, match="no evidence for its provable"):
        verify_closure("10", *epic)


def test_closing_evidence_names_po_checks_and_reply_rules_hold(
    closure_github: Mock,
) -> None:
    summary = closure_github.technical_summaries.return_value[0]
    closure_github.technical_summaries.return_value = [
        replace(summary, po_check_criteria=("E2", "E3"))
    ]

    result = continue_closure("10", closure_github)

    assert result.action == "CLOSED"
    body = closure_github.post_closing_evidence.call_args.args[1]
    assert "- PO hands-on checks: E2, E3 confirmed by the PO's reply" in body


def test_po_check_summary_declines_on_no(closure_github: Mock) -> None:
    summary = closure_github.technical_summaries.return_value[0]
    closure_github.technical_summaries.return_value = [
        replace(summary, po_check_criteria=("E2",))
    ]
    closure_github.comments.return_value = [
        Comment("LauraMardones", "no", CONFIRMATION_TIME, "https://example.test/no")
    ]
    with pytest.raises(ClosureDeclined):
        continue_closure("10", closure_github)
    closure_github.close_issue.assert_not_called()


def test_closing_evidence_has_no_po_line_without_po_checks(
    closure_github: Mock,
) -> None:
    continue_closure("10", closure_github)
    body = closure_github.post_closing_evidence.call_args.args[1]
    assert "PO hands-on checks" not in body


def test_command_file_describes_spec_coverage_and_po_checks() -> None:
    text = (
        Path(__file__).resolve().parent.parent / ".claude/commands/verify-closure.md"
    ).read_text(encoding="utf-8")
    for needle in (
        "scripts/criteria-check",
        "### Coverage check",
        "### PO hands-on checks",
        "PO CHECK",
        "Spec: none found — criteria taken from the issue body",
        "- Spec: <path> @ <FULL_MAIN_SHA>",
        "- PO hands-on checks:",
    ):
        assert needle in text, needle


def test_command_file_accepts_the_coverage_table_trace() -> None:
    """#615 / ADR-018, #759 / ADR-019: step 2 names the skip rule and accepts a table-traced coverage line."""
    text = (
        Path(__file__).resolve().parent.parent / ".claude/commands/verify-closure.md"
    ).read_text(encoding="utf-8")
    step = " ".join(text[text.index("2. For an Epic with a merged spec") : text.index("3. `hpw post-mortem closure")].split())
    assert "2026-10-01" not in step
    for needle in (
        "skips closed child issues created before 2026-11-07 that carry no criterion ids (ADR-019)",
        "`skip: #<n> - created before 2026-11-07 (<createdAt>), no criterion ids` lines are not findings",
        "A coverage line `E<n>: traced by the coverage table of #<epic>: …` is the trace for that Epic criterion (ADR-018)",
        "The criterion's row in `### Criterion evidence matrix` and the `### Coverage check` section report each issue the table names as closed.",
        "`coverage-table-issue-open`",
        "`coverage-table-issue-not-child`",
    ):
        assert needle in step, needle
    summary = " ".join(text[text.index("### Criterion evidence matrix\n| #") : text.index("### Checks\n| Check")].split())
    assert "traced by the coverage table" in summary
    assert "names each issue the table names as closed" in summary


def test_command_file_reads_ci_before_local_criterion_checks() -> None:
    text = (
        Path(__file__).resolve().parent.parent / ".claude/commands/verify-closure.md"
    ).read_text(encoding="utf-8")
    section = text[text.index("## 6. Run and record checks") : text.index("## 7.")]

    # CI is read before any criterion-specific local check is chosen or run.
    assert section.index("CI `pytest` check run") < section.index("Then run only these")
    assert section.index("Record the CI row") < section.index("Then run only these")
    # The open-ended sentence is gone; the local list is closed.
    assert "Add any scope-specific checks" not in text
    assert "Only the criterion checks that CI cannot give" in section
    # A criterion test file that CI executes is cited from that run, not rerun.
    assert "not run locally, not even as a short extra check" in section
    assert (
        'passed in the CI `pytest` run on the verified SHA (Checks)' in section
    )
    assert "valid only when the CI row in `### Checks` is `PASS`" in section
    assert "passed in the CI `pytest` run on the verified SHA (Checks) |" in text


# ─── The standing catch-all Epic and Feature never close (issue #550) ──────────

CATCH_ALL_NUMBERS = [
    pytest.param(CATCH_ALL_EPIC, "Epic", id="epic"),
    pytest.param(CATCH_ALL_FEATURE, "Feature", id="feature"),
]


@pytest.mark.parametrize(("number", "kind"), CATCH_ALL_NUMBERS)
def test_verify_closure_refuses_catch_all_before_any_call(number: int, kind: str, github: Mock, local: Mock) -> None:
    with pytest.raises(VerificationBlocked) as refusal:
        verify_closure(str(number), github, local)

    assert refusal.value.blockers == (
        f"#{number} is the standing catch-all {kind}: it never closes, "
        "so /verify-closure does not verify or close it.",
    )
    assert github.mock_calls == []
    assert local.mock_calls == []


@pytest.mark.parametrize(("number", "kind"), CATCH_ALL_NUMBERS)
def test_continue_closure_refuses_catch_all_before_any_call(number: int, kind: str, closure_github: Mock) -> None:
    with pytest.raises(VerificationBlocked) as refusal:
        continue_closure(str(number), closure_github)

    assert f"#{number} is the standing catch-all {kind}: it never closes" in str(refusal.value)
    assert closure_github.mock_calls == []


def test_ordinary_feature_is_still_verified(github: Mock, local: Mock) -> None:
    assert verify_closure("10", github, local).target.number == 10


# --- catch-all issues found under an Epic (#553) ---------------------------

EPIC_NO = 504
FEATURE_NO = catch_all.CATCH_ALL_FEATURE


def _candidate(
    number: int,
    *,
    found: str | None = f"#{EPIC_NO}",
    feature: int | None = FEATURE_NO,
    state: str = "OPEN",
    origin: str = "https://example.test/origin",
) -> CatchAllCandidate:
    lines = [f"Parent epic: #{catch_all.CATCH_ALL_EPIC}"]
    if feature is not None:
        lines.append(f"Feature group: #{feature}")
    if found is not None:
        lines.append(f"Found under: {found}")
    lines.append(f"Origin: {origin}")
    return CatchAllCandidate(number, f"Title {number}", state, "\n".join(lines))


def _epic_target(github: Mock, local: Mock, number: int = 10) -> None:
    github.issue.return_value = Issue(
        number, "Epic", "OPEN", frozenset({"type:epic"}),
        declared_criteria=("Criterion one",),
    )
    github.native_children.return_value = []
    github.metadata_children.return_value = []


def test_epic_lists_catch_all_issues_in_number_order(github: Mock, local: Mock) -> None:
    _epic_target(github, local)
    github.catch_all_issues.return_value = CatchAllRead(
        (_candidate(30, found="#10"), _candidate(20, found="#10")), True
    )

    result = verify_closure("10", github, local)

    assert [i.number for i in result.catch_all_issues] == [20, 30]
    section = result.catch_all_section
    assert section.startswith(CATCH_ALL_HEADING)
    assert section.index("#20") < section.index("#30")
    assert section.count(CATCH_ALL_CHOICE) == 2
    assert "| #20 | Title 20 | https://example.test/origin |" in section
    github.catch_all_issues.assert_called_once_with(10)


def test_epic_with_no_catch_all_issue_reads_none(github: Mock, local: Mock) -> None:
    _epic_target(github, local)
    result = verify_closure("10", github, local)
    assert result.catch_all_section == f"{CATCH_ALL_HEADING}\nnone"


def test_feature_has_no_catch_all_section_and_no_read(github: Mock, local: Mock) -> None:
    result = verify_closure("10", github, local)
    assert result.catch_all_issues is None
    assert result.catch_all_section is None
    github.catch_all_issues.assert_not_called()


def test_catch_all_filter_excludes_everything_but_exact_open_matches() -> None:
    candidates = [
        _candidate(1),
        _candidate(2, state="CLOSED"),
        _candidate(3, found="#50"),
        _candidate(4, found="#5040"),
        _candidate(5, feature=999),
        _candidate(6, feature=None),
        _candidate(7, found=None),
        _candidate(8, found="#504 and more"),
    ]
    assert [i.number for i in listed_catch_all_issues(EPIC_NO, candidates)] == [1]


def test_catch_all_issue_does_not_change_the_verdict_or_inventory(
    github: Mock, local: Mock
) -> None:
    _epic_target(github, local)
    without = verify_closure("10", github, local)
    github.catch_all_issues.return_value = CatchAllRead((_candidate(20, found="#10"),), True)
    with_issue = verify_closure("10", github, local)
    assert with_issue.inventory == without.inventory == ()
    assert with_issue.checks == without.checks
    assert with_issue.should_post_summary is True


def test_unreadable_catch_all_read_blocks_naming_the_read(
    github: Mock, local: Mock
) -> None:
    _epic_target(github, local)
    github.catch_all_issues.side_effect = RuntimeError("HTTP 502 search")
    with pytest.raises(VerificationBlocked, match="catch-all issues cannot be read: HTTP 502"):
        verify_closure("10", github, local)
    github.summary_urls.assert_not_called()


def test_incomplete_catch_all_search_blocks(github: Mock, local: Mock) -> None:
    _epic_target(github, local)
    github.catch_all_issues.return_value = CatchAllRead((_candidate(20, found="#10"),), False)
    with pytest.raises(VerificationBlocked, match="cannot be read completely"):
        verify_closure("10", github, local)
    github.summary_urls.assert_not_called()


def _epic_closure(closure_github: Mock, numbers: tuple[int, ...]) -> None:
    closure_github.issue.return_value = Issue(10, "Epic", "OPEN", frozenset({"type:epic"}))
    closure_github.technical_summaries.return_value = [
        TechnicalSummary(10, "type:epic", SHA, SUMMARY_TIME, "summary", (), (), numbers)
    ]


def test_epic_closing_evidence_lists_catch_all_issues(closure_github: Mock) -> None:
    _epic_closure(closure_github, (20, 30))
    continue_closure("10", closure_github)
    body = closure_github.post_closing_evidence.call_args.args[1]
    assert "- Catch-all issues listed: #20, #30" in body


def test_epic_closing_evidence_says_none_without_catch_all_issues(
    closure_github: Mock,
) -> None:
    _epic_closure(closure_github, ())
    continue_closure("10", closure_github)
    body = closure_github.post_closing_evidence.call_args.args[1]
    assert "- Catch-all issues listed: none" in body


def test_feature_closing_evidence_has_no_catch_all_line(closure_github: Mock) -> None:
    continue_closure("10", closure_github)
    body = closure_github.post_closing_evidence.call_args.args[1]
    assert "Catch-all issues listed" not in body


def test_catch_all_feature_number_is_not_a_literal_outside_catch_all_py() -> None:
    root = Path(__file__).resolve().parent.parent
    number = str(catch_all.CATCH_ALL_FEATURE)
    for relative in (
        "src/headless_pr_workflow/closure_verification.py",
        ".claude/commands/verify-closure.md",
    ):
        text = (root / relative).read_text(encoding="utf-8")
        assert not re.search(rf"(?<!\d){number}(?!\d)", text), relative
    assert "catch_all" in (
        root / "src/headless_pr_workflow/closure_verification.py"
    ).read_text(encoding="utf-8")


def test_command_file_describes_catch_all_list() -> None:
    text = (
        Path(__file__).resolve().parent.parent / ".claude/commands/verify-closure.md"
    ).read_text(encoding="utf-8")
    for needle in (
        CATCH_ALL_HEADING,
        CATCH_ALL_CHOICE,
        "- Catch-all issues listed:",
        "`src/headless_pr_workflow/catch_all.py`",
    ):
        assert needle in text, needle
    assert text.index("### Child and merged PR inventory") < text.index(CATCH_ALL_HEADING)
    # The heading line itself; step 6 also names the heading in running text (#615).
    assert text.index(CATCH_ALL_HEADING) < text.index("\n### Criterion evidence matrix\n")


# Issue #871: post-mortem facts, lesson proposals and the retro line.

COMMAND_TEXT = (
    Path(__file__).resolve().parent.parent / ".claude/commands/verify-closure.md"
).read_text(encoding="utf-8")
PROPOSAL = LessonProposal(
    "Split a story before its third fix round",
    ("workflow", "implement"),
    617,
    "Fix rounds row of #11",
    "Split the story.",
    "Rounds grew.",
    "Check the fix rounds.",
)


def test_871_post_mortem_check_is_required_and_blocks_when_it_fails(
    github: Mock, local: Mock
) -> None:
    assert post_mortem_check_command(10) == (
        "hpw post-mortem closure --issue 10 --repo LauraMardones/headless-pr-workflow"
    )
    assert post_mortem_check_result(10, 0, "x\n").outcome == "PASS"
    for code in (1, 2, 127):
        assert post_mortem_check_result(10, code, "boom").outcome == "BLOCKED"

    local.check_results.return_value = [
        CheckResult("python -m pytest tests/test_verify_closure_command.py", "PASS"),
        post_mortem_check_result(10, 2, "post-mortem: cannot read issues/11"),
    ]
    with pytest.raises(VerificationBlocked, match="check is BLOCKED: hpw post-mortem"):
        verify_closure("10", github, local)

    local.check_results.return_value = local.check_results.return_value[:1]
    with pytest.raises(VerificationBlocked, match="required check is missing: hpw post-mortem"):
        verify_closure("10", github, local)


def test_871_command_runs_the_post_mortem_check_in_section_6() -> None:
    section_6 = COMMAND_TEXT.split("## 6. Run and record checks")[1].split("## 7.")[0]
    assert (
        "`hpw post-mortem closure --issue $ARGUMENTS --repo LauraMardones/headless-pr-workflow`"
        in section_6
    )
    assert "any other\n   exit is `BLOCKED`" in section_6
    section_7 = COMMAND_TEXT.split("## 7.")[1].split("## 8.")[0]
    assert "`hpw post-mortem closure`\n  check" in section_7


def test_871_facts_section_holds_the_exact_stdout(github: Mock, local: Mock) -> None:
    result = verify_closure("10", github, local)
    assert result.post_mortem_section == f"{POST_MORTEM_HEADING}\n{FACTS}"
    assert [row.result for row in result.evidence] == ["PASS"]


def test_871_lesson_proposals_none_and_block_format() -> None:
    assert lesson_proposals_section(()) == f"{LESSON_PROPOSALS_HEADING}\nnone"
    lines = lesson_proposals_section((PROPOSAL,)).splitlines()
    assert lines[0] == LESSON_PROPOSALS_HEADING
    assert lines[2] == "#### Split a story before its third fix round"
    assert lines[4:7] == [
        "Tags: workflow, implement",
        "Seen in: #617",
        "Source: Fix rounds row of #11",
    ]
    headings = [line for line in lines if line.startswith("##### ")]
    assert headings == ["##### Lesson", "##### Why", "##### How to apply"]


def test_871_summary_template_orders_the_two_sections_after_checks() -> None:
    template = COMMAND_TEXT.split("## 9. Post the single successful summary")[1]
    order = [
        template.index(heading)
        for heading in (
            "### Checks",
            "### Post-mortem facts",
            "### Lesson proposals",
            "### PO hands-on checks",
            "### Blockers",
        )
    ]
    assert order == sorted(order)
    assert "only from a fact in `### Post-mortem facts`" in template
    assert "A proposal is not a lesson until a lessons PR merges." in template
    assert "Phase 1 writes no file" in template


def _summary_body(target_type: str = "type:epic") -> str:
    return "\n".join(
        (
            "## Technical Closure Verification",
            f"<!-- verify-closure:issue=10;main={SHA} -->",
            "",
            "- Repository: `LauraMardones/headless-pr-workflow`",
            "- Target: #10 — Epic",
            f"- Type: `{target_type}`",
            f"- Verified `main`: `{SHA}`",
            f"- Spec: specs/10-x/spec.md @ {SHA}",
            "",
            CATCH_ALL_HEADING,
            "| Issue | Title | Origin | PO choice |",
            "|---|---|---|---|",
            f"| #40 | Gap | link | {CATCH_ALL_CHOICE} |",
            "",
            "### Checks",
            "| Check | Result |",
            "|---|---|",
            "| `python -m pytest tests/test_verify_closure_command.py` | PASS |",
            f"| `{post_mortem_check_command(10)}` | PASS |",
            "",
            POST_MORTEM_HEADING,
            "| Child | Feature | Type |",
            "|---|---|---|",
            "| #11 | #12 | type:story |",
            "Totals: 1 children",
            "",
            lesson_proposals_section((PROPOSAL,)),
            "",
            "### PO hands-on checks",
            "1. `E2`",
            "   1. Open it.",
            "",
            "### Blockers",
            "none",
        )
    )


def test_871_continuation_parses_a_summary_with_both_sections(
    closure_github: Mock,
) -> None:
    summary = parse_technical_summary(_summary_body(), SUMMARY_TIME, "summary")
    assert summary == TechnicalSummary(
        10,
        "type:epic",
        SHA,
        SUMMARY_TIME,
        "summary",
        (
            "`python -m pytest tests/test_verify_closure_command.py`",
            f"`{post_mortem_check_command(10)}`",
        ),
        ("E2",),
        (40,),
        "specs/10-x/spec.md",
    )
    assert summary_section(_summary_body(), POST_MORTEM_HEADING).endswith("Totals: 1 children")
    assert "##### How to apply" in summary_section(_summary_body(), LESSON_PROPOSALS_HEADING)

    closure_github.issue.return_value = Issue(10, "Epic", "OPEN", frozenset({"type:epic"}))
    closure_github.technical_summaries.return_value = [summary]
    assert continue_closure("10", closure_github).action == "CLOSED"


def test_871_unreadable_summary_marker_is_rejected() -> None:
    with pytest.raises(VerificationBlocked, match="unreadable"):
        parse_technical_summary(_summary_body().replace("main=", "main=x"), SUMMARY_TIME, "s")


def test_871_epic_closing_evidence_names_the_retro_and_a_feature_does_not(
    closure_github: Mock,
) -> None:
    line = (
        "- Retro: specs/10-x/retro.md through a later PR"
        " — hpw post-mortem retro --epic 10 (docs/POST-MORTEM.md)"
    )
    continue_closure("10", closure_github)
    assert "- Retro:" not in closure_github.post_closing_evidence.call_args.args[1]

    closure_github.issue.return_value = Issue(10, "Epic", "OPEN", frozenset({"type:epic"}))
    closure_github.technical_summaries.return_value = [
        parse_technical_summary(_summary_body(), SUMMARY_TIME, "summary")
    ]
    continue_closure("10", closure_github)
    body = closure_github.post_closing_evidence.call_args.args[1]
    assert line in body.splitlines()
    assert body.index("- Catch-all issues listed: #40") < body.index(line) < body.index("- Blockers: none")

    closure_github.reset_mock()
    closure_github.issue.return_value = Issue(10, "Epic", "CLOSED", frozenset({"type:epic"}))
    assert continue_closure("10", closure_github).action == "REPAIRED"
    closure_github.close_issue.assert_not_called()
    assert line in closure_github.post_closing_evidence.call_args.args[1].splitlines()


def test_871_epic_without_spec_names_a_slug_placeholder(closure_github: Mock) -> None:
    closure_github.issue.return_value = Issue(10, "Epic", "OPEN", frozenset({"type:epic"}))
    closure_github.technical_summaries.return_value = [
        TechnicalSummary(10, "type:epic", SHA, SUMMARY_TIME, "summary")
    ]
    continue_closure("10", closure_github)
    assert "- Retro: specs/10-<slug>/retro.md through a later PR" in (
        closure_github.post_closing_evidence.call_args.args[1]
    )


def test_871_command_text_names_the_retro_line() -> None:
    assert (
        "- Retro: specs/<n>-<slug>/retro.md through a later PR — hpw post-mortem retro --epic <n> (docs/POST-MORTEM.md) (Epic only)"
        in COMMAND_TEXT
    )
    assert "`parse_technical_summary`" in COMMAND_TEXT


# Issue #891: the closure request names the PO's next step.


def _template_next_steps(text: str) -> dict[str | None, NextStep]:
    template = text.split("## 9. Post the single successful summary")[1]
    block = template[template.index("### Next action") :].split("```")[0]
    return parse_declaration(block.replace("<n>", "891"))


def test_891_template_next_steps_parse_with_reply_number_place_and_outcome() -> None:
    steps = _template_next_steps(COMMAND_TEXT)

    assert set(steps) == {"a", "b"}
    assert [(s.command, s.number, s.where) for s in steps.values()] == [
        ("yes", 891, "a reply on GitHub"),
        ("no", 891, "a reply on GitHub"),
    ]
    assert "/verify-closure 891" in steps["a"].then and "close" in steps["a"].then
    assert steps["b"].then


def test_891_po_check_variant_keeps_the_same_next_steps() -> None:
    assert "The two `Next step` lines stay the same in both variants" in COMMAND_TEXT


@pytest.mark.parametrize("missing", ["reply `yes` on #<n> on GitHub", "on GitHub; then run /verify-closure <n>", "#<n>"])
def test_891_a_template_missing_a_part_fails_the_parse(missing: str) -> None:
    broken = COMMAND_TEXT.replace(missing, "", 1) if missing != "#<n>" else COMMAND_TEXT.replace("reply `yes` on #<n>", "reply `yes`", 1)
    with pytest.raises(Exception):
        steps = _template_next_steps(broken)
        assert set(steps) == {"a", "b"}
