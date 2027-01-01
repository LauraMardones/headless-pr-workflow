"""The hpw pull request context and review commands (review SHA, approval, evidence, delta)."""

from __future__ import annotations

import json
import sys

from .github import GHCommandError, fetch_pr_context
from .review_delta import comparison_failure_summary, fetch_commit_comparison, select_review_delta_baseline, summarize_review_delta
from .review_policy import separate_session_review_text
from .approval_check import summarize_approval_check
from .re_review_needed import summarize_re_review_needed
from .review_sha import summarize_review_sha
from .cli_common import _print_gh_error


def _print_pr_context(target: str | None, *, repo: str | None, as_json: bool, include_raw: bool) -> int:
    try:
        context = fetch_pr_context(target, repo=repo)
    except GHCommandError as error:
        return _print_gh_error(error, as_json=as_json)

    if as_json:
        print(json.dumps(context.to_dict(include_raw=include_raw), indent=2))
        return 0

    counts = context.check_counts
    print(f"PR #{context.number}: {context.title}")
    print(f"state: {context.state}")
    print(f"url: {context.url}")
    print(f"base: {context.base_ref_name} ({context.base_ref_oid or 'unknown'})")
    print(f"head: {context.head_ref_name} ({context.head_ref_oid})")
    print(f"repository: {context.head_repository or 'unknown'}")
    print(f"draft: {str(context.is_draft).lower()}")
    print(f"review decision: {context.review_decision or 'unknown'}")
    print(f"latest approval sha: {context.latest_approval_sha or 'none'}")
    print(
        "checks: "
        f"{counts['success']} success, "
        f"{counts['failure']} failure, "
        f"{counts['pending']} pending, "
        f"{counts['skipped']} skipped, "
        f"{counts['unknown']} unknown"
    )
    if context.labels:
        print(f"labels: {', '.join(context.labels)}")
    if context.review_requests:
        print(f"review requests: {', '.join(context.review_requests)}")
    return 0


def _print_review_sha(target: str | None, *, repo: str | None, as_json: bool) -> int:
    try:
        context = fetch_pr_context(target, repo=repo)
    except GHCommandError as error:
        return _print_gh_error(error, as_json=as_json)

    summary = summarize_review_sha(context)

    if as_json:
        print(json.dumps(summary.to_dict(), indent=2))
        return 0 if summary.hard_gate_passed else 1

    print(f"PR #{summary.number}: {summary.title}")
    print(f"url: {summary.url}")
    print(f"head sha: {summary.head_ref_oid}")
    print(f"latest review sha: {summary.latest_review_sha or 'none'}")
    print(f"latest review state: {summary.latest_review_state or 'none'}")
    print(f"latest review author: {summary.latest_review_author or 'none'}")
    print(f"latest approval sha: {summary.latest_approval_sha or 'none'}")
    print(f"approval status: {summary.approval_status}")
    print(f"hard gate passed: {str(summary.hard_gate_passed).lower()}")
    return 0 if summary.hard_gate_passed else 1


def _print_approval_check(target: str | None, *, repo: str | None, as_json: bool) -> int:
    try:
        context = fetch_pr_context(target, repo=repo)
    except GHCommandError as error:
        return _print_gh_error(error, as_json=as_json)

    summary = summarize_approval_check(context)

    if as_json:
        print(json.dumps(summary.to_dict(), indent=2))
        return 0 if summary.hard_gate_passed else 1

    print(f"PR #{summary.number}: {summary.title}")
    print(f"url: {summary.url}")
    print(f"head sha: {summary.head_ref_oid}")
    print(f"latest review sha: {summary.latest_review_sha or 'none'}")
    print(f"latest review state: {summary.latest_review_state or 'none'}")
    print(f"latest review author: {summary.latest_review_author or 'none'}")
    print(f"latest approval sha: {summary.latest_approval_sha or 'none'}")
    print(f"formal approval status: {summary.approval_status}")
    print(f"codex review: {summary.codex_review.status}")
    print(f"separate-session review: {summary.separate_session_review.status}")
    print(f"separate-session review sha: {summary.separate_session_review.review_commit_oid or 'none'}")
    print(f"approval source: {summary.approval_source or 'none'}")
    print(f"satisfied by: {summary.satisfied_by or 'none'}")
    if summary.blocking_reasons:
        print("blocking reasons:")
        for reason in summary.blocking_reasons:
            print(f"- {reason}")
    print(f"hard gate passed: {str(summary.hard_gate_passed).lower()}")
    return 0 if summary.hard_gate_passed else 1


def _print_review_evidence_text(head_sha: str | None, *, reviewer_provider: str | None, as_json: bool) -> int:
    try:
        text = separate_session_review_text(head_sha, reviewer_provider)
    except ValueError as error:
        print(f"review-evidence-text: {error}", file=sys.stderr)
        return 2

    if as_json:
        print(json.dumps({"head_sha": head_sha.lower(), "reviewer_provider": reviewer_provider, "text": text}, indent=2))
        return 0

    sys.stdout.write(text)
    return 0


def _print_re_review_needed(target: str | None, *, repo: str | None, as_json: bool) -> int:
    try:
        context = fetch_pr_context(target, repo=repo)
    except GHCommandError as error:
        return _print_gh_error(error, as_json=as_json)

    summary = summarize_re_review_needed(context)

    if as_json:
        print(json.dumps(summary.to_dict(), indent=2))
        return 0 if summary.hard_gate_passed else 1

    print(f"PR #{summary.number}: {summary.title}")
    print(f"url: {summary.url}")
    print(f"head sha: {summary.head_ref_oid or 'unknown'}")
    print(f"latest review sha: {summary.latest_review_sha or 'none'}")
    print(f"latest review state: {summary.latest_review_state or 'none'}")
    print(f"latest review author: {summary.latest_review_author or 'none'}")
    print(f"latest approval sha: {summary.latest_approval_sha or 'none'}")
    print(f"approval status: {summary.approval_status}")
    print(f"codex review: {summary.codex_review.status}")
    print(f"separate-session review: {summary.separate_session_review.status}")
    print(f"approval source: {summary.approval_source or 'none'}")
    print(f"satisfied by: {summary.satisfied_by or 'none'}")
    print(f"re-review needed: {str(summary.re_review_needed).lower()}")
    if summary.blocking_reasons:
        print("blocking reasons:")
        for reason in summary.blocking_reasons:
            print(f"- {reason}")
    print(f"hard gate passed: {str(summary.hard_gate_passed).lower()}")
    return 0 if summary.hard_gate_passed else 1


def _print_review_delta(target: str | None, *, repo: str | None, as_json: bool) -> int:
    try:
        context = fetch_pr_context(target, repo=repo)
    except GHCommandError as error:
        return _print_gh_error(error, as_json=as_json)

    baseline = select_review_delta_baseline(context)
    comparison = None
    if baseline is not None and baseline.sha != context.head_ref_oid:
        repo_name = repo or context.head_repository
        if not repo_name:
            summary = comparison_failure_summary(context, "missing-repository")
            _print_review_delta_summary(summary, as_json=as_json)
            return 1
        try:
            comparison = fetch_commit_comparison(repo_name, baseline.sha, context.head_ref_oid)
        except GHCommandError as error:
            summary = comparison_failure_summary(context, error.error)
            if as_json:
                payload = summary.to_dict()
                payload["command"] = error.command
                payload["returncode"] = error.returncode
                payload["stderr"] = error.stderr
                print(json.dumps(payload, indent=2))
            else:
                _print_review_delta_summary(summary, as_json=False)
                print(error, file=sys.stderr)
            return 1

    summary = summarize_review_delta(context, comparison)
    _print_review_delta_summary(summary, as_json=as_json)
    return 0 if summary.report_generated else 1


def _print_review_delta_summary(summary, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(summary.to_dict(), indent=2))
        return

    print(f"PR #{summary.number}: {summary.title}")
    print(f"url: {summary.url}")
    print(f"repository: {summary.repository or 'unknown'}")
    print(f"baseline sha: {summary.baseline.sha if summary.baseline else 'none'}")
    print(f"baseline source: {summary.baseline.source if summary.baseline else 'none'}")
    print(f"baseline review state: {summary.baseline.review_state if summary.baseline else 'none'}")
    print(f"baseline review author: {summary.baseline.review_author if summary.baseline else 'none'}")
    print(f"current head sha: {summary.current_head_sha or 'unknown'}")
    print(f"head ref: {summary.head_ref_name or 'unknown'}")
    print(f"delta exists: {str(summary.delta_exists).lower()}")
    print(f"status: {summary.status}")
    if summary.changed_file_count is not None:
        print(f"changed files: {summary.changed_file_count}")
    if summary.additions is not None:
        print(f"additions: {summary.additions}")
    if summary.deletions is not None:
        print(f"deletions: {summary.deletions}")
    if summary.files:
        print("files:")
        for file in summary.files:
            additions = "unknown" if file.additions is None else str(file.additions)
            deletions = "unknown" if file.deletions is None else str(file.deletions)
            print(f"- {file.path} ({file.status or 'unknown'}, +{additions}/-{deletions})")
    if summary.messages:
        print("messages:")
        for message in summary.messages:
            print(f"- {message}")
