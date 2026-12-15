"""The hpw takeover, pre-merge, merge owner, merge and target branch commands."""

from __future__ import annotations

import argparse
import json
import os

from .github import GHCommandError, fetch_pr_context, fetch_repo_default_branch, fetch_required_status_check_context, fetch_review_threads_for_context, summarize_review_threads
from .merge_pr import PostMergeVerification, run_github_merge, summarize_merge_pr
from .approval_check import summarize_approval_check
from .ci_summary import summarize_ci
from .merge_owner import summarize_merge_owner
from .pr_takeover import summarize_pr_takeover
from .pre_merge import summarize_pre_merge
from .target_branch import summarize_target_branch
from .cli_common import _print_gh_error


def _print_pr_takeover(target: str | None, *, repo: str | None, as_json: bool) -> int:
    try:
        context = fetch_pr_context(target, repo=repo)
        expected_base_ref_name = fetch_repo_default_branch(repo=repo)
        required_checks = fetch_required_status_check_context(repo or context.head_repository or "", expected_base_ref_name)
        raw_threads = fetch_review_threads_for_context(context, repo=repo)
    except GHCommandError as error:
        return _print_gh_error(error, as_json=as_json)

    repository = repo or context.head_repository
    approval = summarize_approval_check(context)
    ci = summarize_ci(context, required_checks=required_checks)
    review_threads = summarize_review_threads(context, raw_threads)
    merge_readiness = summarize_pre_merge(
        context,
        expected_base_ref_name=expected_base_ref_name,
        required_checks=required_checks,
        review_threads=review_threads,
    )
    summary = summarize_pr_takeover(
        context,
        repository=repository,
        approval=approval,
        ci=ci,
        review_threads=review_threads,
        merge_readiness=merge_readiness,
    )

    if as_json:
        print(json.dumps(summary.to_dict(), indent=2))
        return 0

    ctx = summary.context
    counts = ctx.check_counts
    print(f"PR #{ctx.number}: {ctx.title}")
    print(f"url: {ctx.url}")
    print(f"state: {ctx.state}")
    print(f"draft: {str(ctx.is_draft).lower()}")
    print(f"base: {ctx.base_ref_name}")
    print(f"head: {ctx.head_ref_name} ({ctx.head_ref_oid})")
    if repository:
        print(f"repository: {repository}")
    if ctx.labels:
        print(f"labels: {', '.join(ctx.labels)}")
    if ctx.review_requests:
        print(f"review requests: {', '.join(ctx.review_requests)}")
    print()

    print(f"approval status: {approval.approval_status}")
    print(f"latest review sha: {approval.latest_review_sha or 'none'}")
    print(f"latest approval sha: {approval.latest_approval_sha or 'none'}")
    print(f"codex review: {approval.codex_review.status}")
    print(f"separate-session review: {approval.separate_session_review.status}")
    print(f"approval source: {approval.approval_source or 'none'}")
    print(f"satisfied by: {approval.satisfied_by or 'none'}")
    re_review_needed = not approval.hard_gate_passed
    print(f"re-review needed: {str(re_review_needed).lower()}")
    if approval.blocking_reasons:
        print("approval blocking reasons:")
        for reason in approval.blocking_reasons:
            print(f"- {reason}")
    print()

    print(f"status rollup: {ci.status_rollup}")
    print(f"required checks: {ci.required_check_status}")
    print(
        "checks: "
        f"{counts['success']} success, "
        f"{counts['failure']} failure, "
        f"{counts['pending']} pending, "
        f"{counts['skipped']} skipped, "
        f"{counts['unknown']} unknown"
    )
    if ci.messages:
        for message in ci.messages:
            print(f"- {message}")
    print()

    thread_counts = review_threads.thread_counts
    print(
        "review threads: "
        f"{thread_counts['unresolved_blocking']} active unresolved, "
        f"{thread_counts['resolved']} resolved, "
        f"{thread_counts['outdated_or_superseded']} outdated/superseded"
    )
    print()

    print(f"merge readiness: {'pass' if merge_readiness.hard_gate_passed else 'blocked'}")
    if merge_readiness.blocking_reasons:
        print("merge blocking reasons:")
        for reason in merge_readiness.blocking_reasons:
            print(f"- {reason}")
    print()

    na = summary.next_action
    print(f"next action: {na.action_class}")
    print(f"summary: {na.summary}")
    if na.reasons:
        print("reasons:")
        for reason in na.reasons:
            print(f"- {reason}")
    if na.follow_up_commands:
        print("suggested follow-up commands:")
        for cmd in na.follow_up_commands:
            print(f"- {cmd}")

    if summary.warnings:
        print()
        print("warnings:")
        for warning in summary.warnings:
            print(f"- {warning}")

    return 0


def _print_pre_merge(target: str | None, *, repo: str | None, as_json: bool) -> int:
    try:
        summary = _fetch_pre_merge_summary(target, repo=repo)
    except GHCommandError as error:
        return _print_gh_error(error, as_json=as_json)

    if as_json:
        print(json.dumps(summary.to_dict(), indent=2))
        return 0 if summary.hard_gate_passed else 1

    print(f"PR #{summary.number}: {summary.title}")
    print(f"url: {summary.url}")
    print(f"state: {summary.state}")
    print(f"draft: {str(summary.is_draft).lower()}")
    print(f"expected base: {summary.expected_base_ref_name or 'unknown'}")
    print(f"base: {summary.base_ref_name or 'unknown'} ({summary.base_ref_oid or 'unknown'})")
    print(f"head: {summary.head_ref_name or 'unknown'} ({summary.head_ref_oid or 'unknown'})")
    print(f"mergeable: {summary.mergeable or 'unknown'}")
    print(f"merge state status: {summary.merge_state_status or 'unknown'}")
    print(f"approval status: {summary.approval.approval_status}")
    print(f"approval source: {summary.approval.approval_source or 'none'}")
    print(f"status rollup: {summary.ci.status_rollup}")
    print(f"required checks: {summary.ci.required_check_status}")
    thread_counts = summary.review_threads.thread_counts
    print(
        "review threads: "
        f"{thread_counts['unresolved_blocking']} active unresolved, "
        f"{thread_counts['resolved']} resolved, "
        f"{thread_counts['outdated_or_superseded']} outdated/superseded"
    )
    if summary.blocking_reasons:
        print("blocking reasons:")
        for reason in summary.blocking_reasons:
            print(f"- {reason}")
    print("checks:")
    for check in summary.checks:
        status = "pass" if check.ok else "fail"
        print(f"- [{status}] {check.code}: {check.message}")
        for detail in check.details:
            print(f"  {detail}")
    print(f"hard gate passed: {str(summary.hard_gate_passed).lower()}")
    return 0 if summary.hard_gate_passed else 1


def _print_merge_owner(target: str | None, *, repo: str | None, args: argparse.Namespace) -> int:
    try:
        context = fetch_pr_context(target, repo=repo)
    except GHCommandError as error:
        return _print_gh_error(error, as_json=args.json)

    session_id = args.session_id if args.session_id is not None else os.environ.get("HPW_SESSION_ID")
    expected_owner = args.expected_owner if args.expected_owner is not None else os.environ.get("HPW_EXPECTED_MERGE_OWNER")
    expected_owner_sha = (
        args.expected_owner_sha if args.expected_owner_sha is not None else os.environ.get("HPW_EXPECTED_MERGE_OWNER_SHA")
    )

    summary = summarize_merge_owner(
        context,
        current_session_id=session_id,
        current_session_source="--session-id" if args.session_id is not None else "HPW_SESSION_ID",
        expected_owner_id=expected_owner,
        expected_owner_source="--expected-owner" if args.expected_owner is not None else "HPW_EXPECTED_MERGE_OWNER",
        expected_owner_head_sha=expected_owner_sha,
        expected_owner_head_sha_source=(
            "--expected-owner-sha" if args.expected_owner_sha is not None else "HPW_EXPECTED_MERGE_OWNER_SHA"
        ),
    )

    if args.json:
        print(json.dumps(summary.to_dict(), indent=2))
        return 0 if summary.hard_gate_passed else 1

    print(f"PR #{summary.number}: {summary.title}")
    print(f"url: {summary.url}")
    print(f"state: {summary.state}")
    print(f"head sha: {summary.current_head_sha or 'unknown'}")
    print(f"current session: {summary.current_session.identity or 'missing'} ({summary.current_session.source})")
    print(f"expected owner: {summary.expected_owner.identity or 'missing'} ({summary.expected_owner.source})")
    print(f"expected owner head sha: {summary.expected_owner.head_sha or 'not supplied'}")
    print(f"ownership status: {summary.ownership_status.replace('_', ' ')}")
    if summary.blocking_reasons:
        print("blocking reasons:")
        for reason in summary.blocking_reasons:
            print(f"- {reason}")
    print(f"next safe action: {summary.next_safe_action}")
    print(f"hard gate passed: {str(summary.hard_gate_passed).lower()}")
    return 0 if summary.hard_gate_passed else 1


def _print_merge_pr(
    target: str | None, *, repo: str | None, method: str, execute: bool, as_json: bool, expect_head: str | None = None
) -> int:
    try:
        pre_merge = _fetch_pre_merge_summary(target, repo=repo)
    except GHCommandError as error:
        return _print_gh_error(error, as_json=as_json)

    if expect_head and pre_merge.head_ref_oid != expect_head:
        reason = f"PR head {pre_merge.head_ref_oid} is not the expected head {expect_head}; nothing was merged."
        if as_json:
            print(json.dumps({"command": "merge-pr", "ok": False, "merged": False, "head_sha": pre_merge.head_ref_oid, "blocking_reasons": [reason]}, indent=2))
        else:
            print(reason)
        return 1

    mode = "execute" if execute else "dry_run"
    summary = summarize_merge_pr(pre_merge, method=method, mode=mode)

    if execute and pre_merge.hard_gate_passed:
        try:
            merge_result = run_github_merge(
                number=pre_merge.number,
                repo=repo,
                method=method,
                head_sha=pre_merge.head_ref_oid,
            )
        except GHCommandError as error:
            return _print_gh_error(error, as_json=as_json)
        post_merge = None
        if merge_result.ok:
            try:
                post_context = fetch_pr_context(str(pre_merge.number), repo=repo)
            except GHCommandError as error:
                return _print_gh_error(error, as_json=as_json)
            post_merge = PostMergeVerification.from_context(post_context)
        summary = summarize_merge_pr(
            pre_merge,
            method=method,
            mode=mode,
            merge_result=merge_result,
            post_merge=post_merge,
        )

    if as_json:
        print(json.dumps(summary.to_dict(), indent=2))
        return 0 if summary.execution_succeeded else 1

    print(f"PR #{summary.pre_merge.number}: {summary.pre_merge.title}")
    print(f"url: {summary.pre_merge.url}")
    if summary.dry_run:
        print("mode: dry-run (no GitHub merge mutation will be performed)")
    else:
        print("mode: execute (GitHub merge mutation requires all fresh gates to pass)")
    print(f"selected method: {summary.method}")
    print(f"base branch: {summary.pre_merge.base_ref_name or 'unknown'}")
    print(f"head sha: {summary.pre_merge.head_ref_oid or 'unknown'}")
    print(f"approval source: {summary.pre_merge.approval.approval_source or 'none'}")
    print(f"satisfied by: {summary.pre_merge.approval.satisfied_by or 'none'}")
    print(f"would merge: {str(summary.would_merge).lower()}")
    if summary.merge_result is not None:
        print(f"merge command: {' '.join(summary.merge_result.command)}")
        print(f"merge command return code: {summary.merge_result.returncode}")
        if summary.merge_result.stdout:
            print(f"merge stdout: {summary.merge_result.stdout}")
        if summary.merge_result.stderr:
            print(f"merge stderr: {summary.merge_result.stderr}")
    if summary.post_merge is not None:
        print(f"post-merge state: {summary.post_merge.state}")
        print(f"post-merge verified merged: {str(summary.post_merge.merged).lower()}")
    if summary.blocking_reasons:
        print("blocking reasons:")
        for reason in summary.blocking_reasons:
            print(f"- {reason}")
    return 0 if summary.execution_succeeded else 1


def _fetch_pre_merge_summary(target: str | None, *, repo: str | None):
    context = fetch_pr_context(target, repo=repo)
    expected_base_ref_name = fetch_repo_default_branch(repo=repo)
    required_checks = fetch_required_status_check_context(repo or context.head_repository or "", expected_base_ref_name)
    review_threads = summarize_review_threads(context, fetch_review_threads_for_context(context, repo=repo))
    return summarize_pre_merge(
        context,
        expected_base_ref_name=expected_base_ref_name,
        required_checks=required_checks,
        review_threads=review_threads,
    )


def _print_target_branch_check(
    target: str | None,
    *,
    repo: str | None,
    expected_base: str | None,
    as_json: bool,
) -> int:
    try:
        context = fetch_pr_context(target, repo=repo)
        expected_base_ref_name = expected_base if expected_base is not None else fetch_repo_default_branch(repo=repo)
    except GHCommandError as error:
        return _print_gh_error(error, as_json=as_json)

    summary = summarize_target_branch(context, expected_base_ref_name=expected_base_ref_name)

    if as_json:
        print(json.dumps(summary.to_dict(), indent=2))
        return 0 if summary.hard_gate_passed else 1

    print(f"PR #{summary.number}: {summary.title}")
    print(f"url: {summary.url}")
    print(f"actual base: {summary.base_ref_name or 'unknown'}")
    print(f"expected base: {summary.expected_base_ref_name or 'unknown'}")
    print(f"target branch check: {summary.result}")
    if summary.blocking_reasons:
        print("blocking reasons:")
        for reason in summary.blocking_reasons:
            print(f"- {reason}")
    print(f"hard gate passed: {str(summary.hard_gate_passed).lower()}")
    return 0 if summary.hard_gate_passed else 1
