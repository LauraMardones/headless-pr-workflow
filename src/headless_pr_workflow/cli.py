"""CLI entrypoint for headless PR workflow automation."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from dataclasses import asdict
from datetime import datetime, timezone

from .approval_check import summarize_approval_check
from .branch_cleanup import summarize_branch_cleanup
from .catch_all_issue import CatchAllIssueError, create_catch_all_issue, link_catch_all_issue
from .catch_all_thread import resolve_catch_all_thread
from .catalog import COMMANDS, find_command
from .ci_summary import summarize_ci
from .review_rounds import FLOW_FILTER, collect_report, format_report, gh_json
from .codex_review_bookkeeping import CHANGED_DURING_RUN_STEP, BookkeepingConfig, BookkeepingError, GhCliGateway, run_bookkeeping
from .github import (
    GHCommandError,
    fetch_pr_context,
    fetch_repo_default_branch,
    fetch_required_status_check_context,
    fetch_review_thread_summary,
    fetch_review_threads_for_context,
    summarize_review_threads,
)
from .merge_owner import summarize_merge_owner
from .merge_pr import MERGE_METHODS, PostMergeVerification, run_github_merge, summarize_merge_pr
from .next_step import NextStepError, build as build_next_step, parse as parse_next_step
from .post_merge_sync import fetch_post_merge_pr_state, fetch_pr_changed_paths, summarize_post_merge_sync
from .post_mortem import PostMortemError, collect_closure, collect_story, format_closure, format_story, render_retro
from .pre_merge import summarize_pre_merge
from .pr_takeover import summarize_pr_takeover
from .re_review_needed import summarize_re_review_needed
from .review_policy import REVIEWER_PROVIDERS, separate_session_review_text
from .review_delta import comparison_failure_summary, fetch_commit_comparison, select_review_delta_baseline, summarize_review_delta
from .review_sha import summarize_review_sha
from .target_branch import summarize_target_branch
from .workflow_status import summarize_workflow_status
from .worktree_status import summarize_worktree_status


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hpw",
        description="Headless PR Workflow command scaffold.",
    )
    subparsers = parser.add_subparsers(dest="command")

    catalog_parser = subparsers.add_parser("catalog", help="List known workflow commands.")
    catalog_parser.add_argument("--json", action="store_true", help="Emit command catalog as JSON.")

    for command in COMMANDS:
        command_parser = subparsers.add_parser(command.name, help=command.description)
        command_parser.add_argument("target", nargs="?", help="PR, issue, branch, or repo target depending on command.")
        command_parser.add_argument("--repo", help="GitHub repository in OWNER/REPO format.")
        command_parser.add_argument("--json", action="store_true", help="Emit scaffold metadata as JSON.")
        if command.name == "pr-context":
            command_parser.add_argument("--include-raw", action="store_true", help="Include raw GitHub CLI payload in JSON output.")
        if command.name == "review-evidence-text":
            command_parser.add_argument(
                "--reviewer-provider",
                choices=REVIEWER_PROVIDERS,
                help="Provider running the review session. Required; printed on the `Reviewer provider:` line.",
            )
        if command.name == "codex-review-bookkeeping":
            command_parser.add_argument(
                "--all",
                action="store_true",
                help="Run for every open, non-draft PR instead of one PR number.",
            )
            command_parser.add_argument(
                "--dry-run",
                action="store_true",
                help="Report the decision without posting a comment or moving the story.",
            )
            command_parser.add_argument(
                "--errors-file",
                help="Write the failures of the run to this JSON file, for the failure notification (issue #330).",
            )
        if command.name == "target-branch-check":
            command_parser.add_argument("--expected-base", help="Expected PR base branch. Defaults to the repository default branch.")
        if command.name == "merge-owner":
            command_parser.add_argument(
                "--session-id",
                help="Current session identity. Defaults to HPW_SESSION_ID when unset.",
            )
            command_parser.add_argument(
                "--expected-owner",
                help="Explicit expected merge owner identity. Defaults to HPW_EXPECTED_MERGE_OWNER when unset.",
            )
            command_parser.add_argument(
                "--expected-owner-sha",
                help="Head SHA that the expected owner evidence applies to. Defaults to HPW_EXPECTED_MERGE_OWNER_SHA.",
            )
        if command.name == "merge-pr":
            command_parser.add_argument(
                "--method",
                choices=MERGE_METHODS,
                default="merge",
                help="Merge method to use for dry-run or live execution.",
            )
            command_parser.add_argument(
                "--expect-head",
                help="Refuse (exit 1, no merge) unless the freshly read PR head SHA equals this SHA.",
            )
            command_parser.add_argument(
                "--execute",
                action="store_true",
                help=(
                    "Perform the GitHub merge after fresh readiness gates pass. "
                    "No --admin, --auto, or branch deletion behavior is supported."
                ),
            )
        if command.name == "post-merge-sync":
            command_parser.add_argument(
                "--execute",
                action="store_true",
                help=(
                    "Perform the verified local sync sequence: backup, restore, fast-forward, verify, cleanup. "
                    "Without this flag the command is dry-run/report-only."
                ),
            )
            command_parser.add_argument(
                "--worktree",
                help="Inspect and operate on the Git worktree containing this path. Defaults to current directory.",
            )
        if command.name == "branch-cleanup":
            command_parser.add_argument(
                "--execute",
                action="store_true",
                help=(
                    "Perform verified safe deletions of local and remote branches. "
                    "Without this flag the command is dry-run/report-only."
                ),
            )
        if command.name == "catch-all-issue":
            command_parser.add_argument("number", nargs="?", type=int, help="Issue number for the `link` action.")
            command_parser.add_argument("--found-under", type=int, help="Epic number the work was found under (create).")
            command_parser.add_argument("--origin", help="https link to the finding in this repository (create).")
            command_parser.add_argument("--title", help="Issue title (create).")
            command_parser.add_argument("--reason", help="Short reason text for the issue body (create).")
            command_parser.add_argument("--kind", choices=("story", "bug"), default="story", help="`bug` for a defect (create).")
        if command.name == "resolve-catch-all-thread":
            command_parser.add_argument("--thread", help="Review thread node id.")
            command_parser.add_argument("--issue", type=int, help="Catch-all issue number named in the thread reply.")
            command_parser.add_argument("--head", help="PR head SHA the session classified; refused when the PR head differs.")
        if command.name == "next-step":
            command_parser.add_argument("--command", dest="step_command", help="The PO's command, for example `/spec` (render).")
            command_parser.add_argument("--number", help="Issue or PR number the command names; omit it only with `a terminal` (render).")
            command_parser.add_argument("--where", help="`Claude Code`, `Codex`, `a reply on GitHub`, `a terminal`, or `Claude Code or Codex` (render).")
            command_parser.add_argument("--then", help="What happens afterwards, one sentence (render).")
            command_parser.add_argument("--line", help="A rendered `Next step:` line to read back into its parts (check).")
        if command.name == "review-rounds":
            command_parser.add_argument("--last", type=int, help="Report the N most recently merged PRs.")
            command_parser.add_argument("--prs", help="Comma-separated PR numbers or ranges such as 309-355.")
            command_parser.add_argument(
                "--flow",
                choices=(FLOW_FILTER,),
                help="Limit the set to PRs whose closing issue is an executable issue labelled flow:orchestration or cp:critical-path.",
            )
        if command.name == "post-mortem":
            command_parser.add_argument("--issue", type=int, help="Issue number of the story, task, bug, feature or epic.")
            command_parser.add_argument("--epic", type=int, help="Closed Epic whose retro.md to print (retro).")
            command_parser.add_argument("--pr", type=int, help="Merged PR to read instead of the PR that closed the issue (story).")
            command_parser.add_argument("--when-required", action="store_true", help="Print nothing when no post-mortem is required (story).")
        if command.name == "workflow-status":
            command_parser.add_argument(
                "--path",
                help="Local worktree path to inspect. Defaults to current working directory.",
            )

    return parser


def _print_catalog(as_json: bool) -> int:
    if as_json:
        print(json.dumps([asdict(command) for command in COMMANDS], indent=2))
        return 0

    for command in COMMANDS:
        print(f"{command.name}\t{command.priority}\t{command.phase}\t{command.command_type}\t{command.layer}\t{command.status}")
    return 0


def _print_scaffold(command_name: str, target: str | None, as_json: bool) -> int:
    command = find_command(command_name)
    if command is None:
        print(f"unknown command: {command_name}", file=sys.stderr)
        return 2

    payload = asdict(command)
    payload["target"] = target
    payload["implemented"] = False
    payload["message"] = "Command contract is scaffolded; live GitHub behavior is not implemented yet."

    if as_json:
        print(json.dumps(payload, indent=2))
        return 0

    print(f"{command.name}: {command.description}")
    print(f"status: {command.status}")
    print("implementation: pending")
    if target:
        print(f"target: {target}")
    return 0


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


def _print_review_rounds(args: argparse.Namespace) -> int:
    if (args.last is None) == (args.prs is None):
        print("review-rounds: exactly one of --last and --prs is required", file=sys.stderr)
        return 2
    try:
        repo = args.repo
        if not repo:
            repo = gh_json(["repo", "view", "--json", "nameWithOwner"])["nameWithOwner"]
        report = collect_report(repo, last=args.last, prs=args.prs, flow=args.flow)
    except ValueError as error:
        print(f"review-rounds: {error}", file=sys.stderr)
        return 2
    except GHCommandError as error:
        return _print_gh_error(error, as_json=args.json)
    print(json.dumps(report, indent=2) if args.json else format_report(report))
    return 0


def _print_post_mortem(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    action = args.target
    if action not in ("story", "closure", "retro"):
        parser.error("post-mortem: the action must be `story`, `closure` or `retro`")
    if action == "retro" and args.epic is None:
        print("post-mortem: --epic is required", file=sys.stderr)
        return 2
    if action != "retro" and args.issue is None:
        print("post-mortem: --issue is required", file=sys.stderr)
        return 2
    try:
        repo = args.repo or gh_json(["repo", "view", "--json", "nameWithOwner"])["nameWithOwner"]
        if action == "story":
            facts, _ = collect_story(repo, args.issue, pr=args.pr)
            if args.when_required and not facts["required"]:
                return 0
            print(json.dumps(facts, indent=2) if args.json else format_story(facts))
        elif action == "retro":
            print(render_retro(repo, args.epic))
        else:
            report = collect_closure(repo, args.issue)
            print(json.dumps(report, indent=2) if args.json else format_closure(report))
    except (PostMortemError, GHCommandError) as error:
        print(f"post-mortem: {' '.join(str(error).split())}", file=sys.stderr)
        return 2
    return 0


def _print_ci_summary(target: str | None, *, repo: str | None, as_json: bool) -> int:
    try:
        context = fetch_pr_context(target, repo=repo)
        required_checks = fetch_required_status_check_context(repo or context.head_repository or "", context.base_ref_name)
    except GHCommandError as error:
        return _print_gh_error(error, as_json=as_json)

    summary = summarize_ci(context, required_checks=required_checks)

    if as_json:
        print(json.dumps(summary.to_dict(), indent=2))
        return 0

    print(f"PR #{summary.number}: {summary.title}")
    print(f"url: {summary.url}")
    print(f"base: {summary.base_ref_name or 'unknown'}")
    print(f"head: {summary.head_ref_name or 'unknown'} ({summary.head_ref_oid or 'unknown'})")
    print(f"status rollup: {summary.status_rollup}")
    print(f"required checks: {summary.required_check_status}")
    for state in ("passing", "failing", "pending", "skipped", "missing", "unknown"):
        names = summary.check_buckets[state]
        print(f"{state}: {len(names)}" + (f" ({', '.join(names)})" if names else ""))
    if summary.messages:
        print("messages:")
        for message in summary.messages:
            print(f"- {message}")
    return 0


def _print_codex_review_bookkeeping(
    target: str | None,
    *,
    repo: str | None,
    run_all: bool,
    dry_run: bool,
    as_json: bool,
    errors_file: str | None = None,
) -> int:
    """Run the Codex review bookkeeping for one PR, or for every open, non-draft PR.

    Exit codes: 0 when nothing failed, 3 when the only failures were PRs that
    changed during the run (nothing was done; the next run decides again), 1
    for any other failure.
    """

    results: list[dict[str, object]] = []
    errors: list[dict[str, object]] = []

    def fail(pr: int | None, error: BookkeepingError) -> None:
        errors.append({"pr": pr, "step": error.step, "error": error.message})
        if not as_json:
            prefix = f"PR #{pr}: " if pr is not None else ""
            print(f"{prefix}failed at step `{error.step}`: {error.message}", file=sys.stderr)

    prs: tuple[int, ...] = ()
    try:
        if run_all == bool(target):
            raise BookkeepingError("read arguments", "give exactly one of a PR number or --all")
        if target and not target.isdigit():
            raise BookkeepingError("read arguments", "the PR must be given as a number")
        config = BookkeepingConfig.from_env()
        run_url = (os.environ.get("RUN_URL") or "").strip() or None
        github = GhCliGateway(repo or "")
        prs = github.list_open_ready_prs() if run_all else (int(target or 0),)
    except BookkeepingError as error:
        fail(None, error)

    for pr in prs:
        try:
            outcome = run_bookkeeping(pr, github=github, now=datetime.now(timezone.utc), config=config, dry_run=dry_run, run_url=run_url)
        except BookkeepingError as error:
            fail(pr, error)
            continue
        results.append(outcome.to_dict())
        if not as_json:
            print(outcome.to_line())

    if as_json:
        if run_all or not results:
            print(json.dumps({"ok": not errors, "results": results, "errors": errors}, indent=2))
        else:
            print(json.dumps(results[0], indent=2))
    if errors_file:
        try:
            Path(errors_file).write_text(json.dumps({"dry_run": dry_run, "errors": errors}), encoding="utf-8")
        except OSError as error:
            print(f"could not write the errors file: {error}", file=sys.stderr)
    if not errors:
        return 0
    return 3 if all(error["step"] == CHANGED_DURING_RUN_STEP for error in errors) else 1


def _print_unresolved_review_threads(target: str | None, *, repo: str | None, as_json: bool) -> int:
    try:
        summary = fetch_review_thread_summary(target, repo=repo)
    except GHCommandError as error:
        return _print_gh_error(error, as_json=as_json)

    if as_json:
        print(json.dumps(summary.to_dict(), indent=2))
        return 0 if summary.hard_gate_passed else 1

    counts = summary.thread_counts
    print(f"PR #{summary.number}: {summary.title}")
    print(f"url: {summary.url}")
    print(f"head sha: {summary.head_ref_oid or 'unknown'}")
    print(
        "review threads: "
        f"{counts['unresolved_blocking']} active unresolved, "
        f"{counts['resolved']} resolved, "
        f"{counts['outdated_or_superseded']} outdated/superseded"
    )
    if not summary.threads:
        print("unresolved review threads: pass (no review threads found)")
    elif summary.unresolved_blocking_threads:
        print("unresolved review threads: blocked by active unresolved review threads")
        print("blocking threads:")
        for thread in summary.unresolved_blocking_threads:
            print(f"- {_thread_label(thread)}: {thread.reason}")
    else:
        print("unresolved review threads: pass (only resolved/outdated thread history remains)")
    print(f"hard gate passed: {str(summary.hard_gate_passed).lower()}")
    return 0 if summary.hard_gate_passed else 1


def _print_workflow_status(target: str | None, *, repo: str | None, as_json: bool, path: str | None) -> int:
    try:
        context = fetch_pr_context(target, repo=repo)
        expected_base_ref_name = fetch_repo_default_branch(repo=repo)
        required_checks = fetch_required_status_check_context(repo or context.head_repository or "", expected_base_ref_name)
        raw_threads = fetch_review_threads_for_context(context, repo=repo)
    except GHCommandError as error:
        return _print_gh_error(error, as_json=as_json)

    repository = repo or context.head_repository
    approval = summarize_approval_check(context)
    re_review = summarize_re_review_needed(context)
    ci = summarize_ci(context, required_checks=required_checks)
    review_threads = summarize_review_threads(context, raw_threads)
    merge_readiness = summarize_pre_merge(
        context,
        expected_base_ref_name=expected_base_ref_name,
        required_checks=required_checks,
        review_threads=review_threads,
    )
    local_state = summarize_worktree_status(path)

    if not local_state.ok:
        if as_json:
            print(
                json.dumps(
                    {
                        "command": "workflow-status",
                        "ok": False,
                        "errors": local_state.error or {"message": "Unable to inspect local Git state."},
                    },
                    indent=2,
                )
            )
        else:
            message = local_state.error["message"] if local_state.error else "unable to inspect local Git state"
            print(f"workflow-status: local worktree inspection failed: {message}", file=sys.stderr)
        return 1

    summary = summarize_workflow_status(
        context,
        repository=repository,
        approval=approval,
        re_review=re_review,
        ci=ci,
        review_threads=review_threads,
        merge_readiness=merge_readiness,
        local_state=local_state,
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

    print("[local worktree]")
    ls = summary.local_state
    print(f"repository root: {ls.repository_root or 'unknown'}")
    print(f"worktree path: {ls.worktree_path or 'unknown'}")
    if ls.branch.detached:
        print(f"branch: detached HEAD ({ls.head_sha or 'unknown'})")
    else:
        print(f"branch: {ls.branch.name or 'unknown'}")
        print(f"local head sha: {ls.head_sha or 'none'}")
    print(f"upstream: {ls.branch.upstream or 'none'}")
    if ls.branch.ahead is None or ls.branch.behind is None:
        print("ahead/behind: unavailable (stale tracking data)")
    else:
        print(f"ahead/behind: {ls.branch.ahead} ahead, {ls.branch.behind} behind (may be stale until fetch)")
    print(
        "changes: "
        f"{len(ls.status.staged)} staged, "
        f"{len(ls.status.unstaged)} unstaged, "
        f"{len(ls.status.untracked)} untracked, "
        f"{len(ls.status.conflicted)} conflicted"
    )
    print(f"unpushed commits: {len(ls.unpushed_commits)}")
    print()

    print("[github truth]")
    if approval.hard_gate_passed and approval.approval_source == "separate-session-review":
        print("approval status: satisfied (separate-session review)")
        print(f"formal approval status: {approval.approval_status}")
    elif approval.hard_gate_passed and approval.approval_source == "codex-review":
        print("approval status: satisfied (codex review)")
        print(f"formal approval status: {approval.approval_status}")
    else:
        print(f"approval status: {approval.approval_status}")
    print(f"latest review sha: {approval.latest_review_sha or 'none'}")
    print(f"latest approval sha: {approval.latest_approval_sha or 'none'}")
    print(f"codex review: {approval.codex_review.status}")
    print(f"separate-session review: {approval.separate_session_review.status}")
    print(f"approval source: {approval.approval_source or 'none'}")
    print(f"satisfied by: {approval.satisfied_by or 'none'}")
    re_review_needed = re_review.re_review_needed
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

    effective_merge_readiness = summary.merge_readiness
    print(f"merge readiness: {'pass' if effective_merge_readiness.hard_gate_passed else 'blocked'}")
    print(f"mergeable: {ctx.mergeable or 'unknown'}")
    if effective_merge_readiness.blocking_reasons:
        print("merge blocking reasons:")
        for reason in effective_merge_readiness.blocking_reasons:
            print(f"- {reason}")
    print()

    posture = summary.workflow_posture
    print(f"workflow posture: {posture.status}")
    print(f"posture summary: {posture.summary}")
    if posture.reasons:
        print("posture reasons:")
        for reason in posture.reasons:
            print(f"- {reason}")
    print(f"posture sources: {', '.join(posture.source_commands)}")

    if summary.warnings:
        print()
        print("warnings:")
        for warning in summary.warnings:
            print(f"- {warning}")

    return 0


def _print_gh_error(error: GHCommandError, *, as_json: bool) -> int:
    if as_json:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": error.error,
                    "command": error.command,
                    "returncode": error.returncode,
                    "stderr": error.stderr,
                },
                indent=2,
            )
        )
    else:
        print(error, file=sys.stderr)
    return 1


def _print_post_merge_sync(
    target: str | None,
    *,
    repo: str | None,
    worktree: str | None,
    execute: bool,
    as_json: bool,
) -> int:
    try:
        pr_state = fetch_post_merge_pr_state(target, repo=repo)
        pr_changed_paths = fetch_pr_changed_paths(target, repo=repo)
    except GHCommandError as error:
        return _print_gh_error(error, as_json=as_json)

    worktree_status = summarize_worktree_status(worktree)

    mode = "execute" if execute else "dry_run"
    summary = summarize_post_merge_sync(pr_state, worktree_status, pr_changed_paths, mode=mode)

    if as_json:
        print(json.dumps(summary.to_dict(), indent=2))
        return 0 if summary.ok else 1

    print(f"PR #{summary.number}: {summary.title}")
    print(f"url: {summary.url}")
    print(f"state: {summary.state}")
    print(f"merged: {str(summary.merged).lower()}")
    print(f"base branch: {summary.base_branch}")
    print(f"head sha: {summary.head_sha or 'unknown'}")
    print(f"merge sha: {summary.merge_sha or 'unavailable'}")
    print(f"mode: {'execute' if execute else 'dry-run'}")

    local = summary.local
    if "error" in local and local.get("error"):
        err = local["error"]
        print(f"local state error: {err.get('message', 'unknown')}", file=sys.stderr)
    else:
        print(f"repository root: {local.get('repository_root') or 'unknown'}")
        print(f"worktree path: {local.get('worktree_path') or 'unknown'}")
        branch_info = local.get("branch", {})
        if branch_info.get("detached"):
            print(f"branch: detached HEAD ({local.get('head_sha') or 'unknown'})")
        else:
            print(f"branch: {branch_info.get('name') or 'unknown'}")
            print(f"head sha (local): {local.get('head_sha') or 'none'}")
        upstream = branch_info.get("upstream")
        upstream_sha = branch_info.get("upstream_sha")
        print(f"upstream: {upstream or 'none'}")
        print(f"upstream sha: {upstream_sha or 'none'}")
        ahead = branch_info.get("ahead")
        behind = branch_info.get("behind")
        if ahead is None or behind is None:
            print("ahead/behind: unavailable")
        else:
            print(f"ahead/behind: {ahead} ahead, {behind} behind")
        st = summary.status
        print(
            f"changes: {len(st.get('staged', []))} staged, "
            f"{len(st.get('unstaged', []))} unstaged, "
            f"{len(st.get('untracked', []))} untracked, "
            f"{len(st.get('conflicted', []))} conflicted"
        )

    print(f"classification: {summary.classification}")

    if summary.verified_pr_paths:
        print(f"verified stale PR paths ({len(summary.verified_pr_paths)}):")
        for path in summary.verified_pr_paths:
            print(f"  {path}")

    if summary.blocked_paths:
        print("blocked paths:")
        for reason, paths in summary.blocked_paths.items():
            print(f"  [{reason}]: {', '.join(paths)}")

    if summary.plan:
        print("sync plan:")
        for step in summary.plan:
            prefix = "  [blocked]" if step.blocked else " "
            cmd_part = f"\n    command: {step.command}" if step.command else ""
            print(f"{prefix} {step.description}{cmd_part}")

    if summary.execution:
        ex = summary.execution
        print(f"execution backup: {ex.backup_path or 'none'}")
        if ex.steps_executed:
            print("executed:")
            for s in ex.steps_executed:
                print(f"  - {s}")
        if ex.steps_skipped:
            print("skipped:")
            for s in ex.steps_skipped:
                print(f"  - {s}")
        if ex.failed_step:
            print(f"failed step: {ex.failed_step}")
        print(f"verification: {ex.verification_result or 'none'}")
        print(f"cleanup: {ex.cleanup_result or 'none'}")

    if summary.blocking_reasons:
        print("blocking reasons:")
        for reason in summary.blocking_reasons:
            print(f"  - {reason}")

    if summary.manual_commands:
        print("manual commands:")
        for cmd in summary.manual_commands:
            print(f"  {cmd}")

    if summary.warnings:
        print("warnings:")
        for warning in summary.warnings:
            print(f"  - {warning}")

    return 0 if summary.ok else 1


def _print_branch_cleanup(
    target: str | None,
    *,
    repo: str | None,
    execute: bool,
    as_json: bool,
) -> int:
    if not target:
        if as_json:
            print(json.dumps({"ok": False, "error": "missing-target", "message": "target (PR number or branch name) is required"}, indent=2))
        else:
            print("branch-cleanup: target (PR number or branch name) is required", file=sys.stderr)
        return 2

    if not repo:
        if as_json:
            print(json.dumps({"ok": False, "error": "missing-repo", "message": "--repo is required for branch-cleanup"}, indent=2))
        else:
            print("branch-cleanup: --repo is required", file=sys.stderr)
        return 2

    mode = "execute" if execute else "dry_run"
    summary = summarize_branch_cleanup(target, repo=repo, mode=mode)

    if as_json:
        print(json.dumps(summary.to_dict(), indent=2))
        return 0 if summary.ok else 1

    if summary.number is not None:
        print(f"PR #{summary.number}: {summary.title}")
        print(f"url: {summary.url}")
        print(f"state: {summary.state}")
        print(f"merged: {str(summary.merged).lower()}")
    print(f"target: {target} ({summary.target_type})")
    print(f"head branch: {summary.head_branch or 'unknown'}")
    print(f"base branch: {summary.base_branch or 'unknown'}")
    print(f"mode: {'execute' if execute else 'dry-run'}")
    print()

    if summary.worktrees_checked:
        print("worktrees checked:")
        for wt in summary.worktrees_checked:
            dirty_flag = " [dirty]" if wt.dirty else ""
            branch_label = wt.branch or "detached"
            print(f"  {wt.path} ({branch_label}){dirty_flag}")
        print()

    if summary.candidates:
        print("candidates:")
        for candidate in summary.candidates:
            action = candidate.disposition.replace("_", " ")
            wt_note = f" [worktree: {candidate.worktree}]" if candidate.worktree else ""
            content_note = " [content-verified]" if candidate.content_verified else ""
            ahead_note = f" [ahead_by={candidate.ahead_by}]" if candidate.ahead_by is not None else ""
            reason_note = f": {candidate.reason}" if candidate.reason else ""
            print(f"  [{candidate.type}] {candidate.branch} -> {action}{reason_note}{wt_note}{content_note}{ahead_note}")
        print()

    if summary.deleted:
        print(f"deleted ({len(summary.deleted)}):")
        for branch in summary.deleted:
            print(f"  - {branch}")
        print()

    if summary.kept:
        print(f"kept ({len(summary.kept)}):")
        for entry in summary.kept:
            print(f"  - {entry['branch']}: {entry['reason']}")
        print()

    if summary.manual_commands:
        print("manual commands:")
        for cmd in summary.manual_commands:
            print(f"  {cmd}")
        print()

    if summary.blocking_reasons:
        print("blocking reasons:")
        for reason in summary.blocking_reasons:
            print(f"  - {reason}")

    if summary.warnings:
        print("warnings:")
        for warning in summary.warnings:
            print(f"  - {warning}")

    n_safe = sum(1 for c in summary.candidates if c.disposition in ("safe_to_delete", "deleted"))
    n_kept = len(summary.kept)
    n_skipped = sum(1 for c in summary.candidates if c.disposition == "skipped")
    print()
    print(f"summary: {len(summary.deleted)} deleted, {n_safe if mode == 'dry_run' else 0} safe to delete (dry-run), {n_kept} kept, {n_skipped} skipped")

    return 0 if summary.ok else 1


def _print_worktree_status(target: str | None, *, as_json: bool) -> int:
    summary = summarize_worktree_status(target)

    if as_json:
        print(json.dumps(summary.to_dict(), indent=2))
        return 0 if summary.ok else 1

    if not summary.ok:
        message = summary.error["message"] if summary.error else "unable to inspect local Git state"
        print(f"worktree-status: {message}", file=sys.stderr)
        return 1

    print(f"repository root: {summary.repository_root}")
    print(f"worktree path: {summary.worktree_path}")
    if summary.branch.detached:
        print(f"branch: detached HEAD ({summary.head_sha or 'unknown'})")
    else:
        print(f"branch: {summary.branch.name or 'unknown'}")
        print(f"head sha: {summary.head_sha or 'none'}")
    print(f"upstream: {summary.branch.upstream or 'none'}")
    print(f"upstream sha: {summary.branch.upstream_sha or 'none'}")
    if summary.branch.ahead is None or summary.branch.behind is None:
        print("ahead/behind: unavailable")
    else:
        print(f"ahead/behind: {summary.branch.ahead} ahead, {summary.branch.behind} behind")
        print("tracking caveat: ahead/behind counts may be stale until fetch")
    print(
        "changes: "
        f"{len(summary.status.staged)} staged, "
        f"{len(summary.status.unstaged)} unstaged, "
        f"{len(summary.status.untracked)} untracked, "
        f"{len(summary.status.conflicted)} conflicted"
    )
    print(f"unpushed commits: {len(summary.unpushed_commits)}")
    if summary.branch_in_use_by_other_worktree is True:
        print("linked worktree warning: current branch is checked out by another linked worktree")
    elif summary.branch_in_use_by_other_worktree is False:
        print("linked worktree warning: none")
    else:
        print("linked worktree warning: not determinable")
    if summary.warnings:
        print("warnings:")
        for warning in summary.warnings:
            print(f"- {warning}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        return 0

    if args.command == "catalog":
        return _print_catalog(args.json)

    if args.command == "pr-context":
        return _print_pr_context(
            args.target,
            repo=args.repo,
            as_json=args.json,
            include_raw=args.include_raw,
        )

    if args.command == "pr-takeover":
        return _print_pr_takeover(args.target, repo=args.repo, as_json=args.json)

    if args.command == "review-sha":
        return _print_review_sha(args.target, repo=args.repo, as_json=args.json)

    if args.command == "approval-check":
        return _print_approval_check(args.target, repo=args.repo, as_json=args.json)

    if args.command == "review-evidence-text":
        return _print_review_evidence_text(args.target, reviewer_provider=args.reviewer_provider, as_json=args.json)

    if args.command == "re-review-needed":
        return _print_re_review_needed(args.target, repo=args.repo, as_json=args.json)

    if args.command == "review-delta":
        return _print_review_delta(args.target, repo=args.repo, as_json=args.json)

    if args.command == "review-rounds":
        return _print_review_rounds(args)

    if args.command == "post-mortem":
        return _print_post_mortem(args, parser)

    if args.command == "ci-summary":
        return _print_ci_summary(args.target, repo=args.repo, as_json=args.json)

    if args.command == "codex-review-bookkeeping":
        return _print_codex_review_bookkeeping(
            args.target,
            repo=args.repo,
            run_all=args.all,
            dry_run=args.dry_run,
            as_json=args.json,
            errors_file=args.errors_file,
        )

    if args.command == "target-branch-check":
        return _print_target_branch_check(
            args.target,
            repo=args.repo,
            expected_base=args.expected_base,
            as_json=args.json,
        )

    if args.command == "pre-merge":
        return _print_pre_merge(args.target, repo=args.repo, as_json=args.json)

    if args.command == "merge-owner":
        return _print_merge_owner(args.target, repo=args.repo, args=args)

    if args.command == "merge-pr":
        return _print_merge_pr(
            args.target, repo=args.repo, method=args.method, execute=args.execute, as_json=args.json,
            expect_head=args.expect_head,
        )

    if args.command == "unresolved-review-threads":
        return _print_unresolved_review_threads(args.target, repo=args.repo, as_json=args.json)

    if args.command == "worktree-status":
        return _print_worktree_status(args.target, as_json=args.json)

    if args.command == "workflow-status":
        return _print_workflow_status(
            args.target,
            repo=args.repo,
            as_json=args.json,
            path=args.path,
        )

    if args.command == "post-merge-sync":
        return _print_post_merge_sync(
            args.target,
            repo=args.repo,
            worktree=getattr(args, "worktree", None),
            execute=getattr(args, "execute", False),
            as_json=args.json,
        )

    if args.command == "branch-cleanup":
        return _print_branch_cleanup(
            args.target,
            repo=args.repo,
            execute=getattr(args, "execute", False),
            as_json=args.json,
        )

    if args.command == "catch-all-issue":
        return _print_catch_all_issue(args, parser)

    if args.command == "resolve-catch-all-thread":
        return _print_resolve_catch_all_thread(args)

    if args.command == "next-step":
        return _print_next_step(args, parser)

    return _print_scaffold(args.command, args.target, args.json)


def _print_catch_all_issue(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    def fail(message: str, code: int) -> int:
        if args.json:
            print(json.dumps({"ok": False, "error": message}, indent=2))
        else:
            print(f"catch-all-issue: {message}", file=sys.stderr)
        return code

    if not args.repo:
        return fail("--repo is required", 1)
    try:
        if args.target == "create":
            result = create_catch_all_issue(
                repo=args.repo,
                found_under=args.found_under,
                origin=args.origin or "",
                title=args.title or "",
                reason=args.reason or "",
                kind=args.kind,
            )
        elif args.target == "link":
            if args.number is None:
                return fail("link needs an issue number", 1)
            result = link_catch_all_issue(repo=args.repo, issue=args.number)
        else:
            return fail("the action must be `create` or `link`", 1)
    except CatchAllIssueError as exc:
        return fail(str(exc), exc.exit_code)

    print(json.dumps(result.as_dict(), indent=2) if args.json else result.human())
    return 0


def _print_next_step(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    if args.target not in ("render", "check"):
        parser.error("next-step: the action must be `render` or `check`")
    try:
        if args.target == "check":
            step = parse_next_step(args.line or "")
        else:
            step = build_next_step(args.step_command or "", args.number, args.where or "", args.then or "")
    except NextStepError as exc:
        print(f"next-step: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(step.as_dict(), indent=2) if args.json else step.text)
    return 0


def _print_resolve_catch_all_thread(args: argparse.Namespace) -> int:
    def fail(message: str) -> int:
        if args.json:
            print(json.dumps({"action": "resolve-catch-all-thread", "resolved": False, "error": message}, indent=2))
        else:
            print(f"resolve-catch-all-thread: {message}", file=sys.stderr)
        return 1

    if not args.repo:
        return fail("--repo is required")
    try:
        pr = int(args.target or "")
    except ValueError:
        return fail("the PR number is required")
    if not args.thread or args.issue is None or not args.head:
        return fail("--thread, --issue and --head are required")
    result = resolve_catch_all_thread(repo=args.repo, pr=pr, thread=args.thread, issue=args.issue, head=args.head)
    if args.json:
        print(json.dumps(result.as_dict(), indent=2))
    elif result.resolved:
        print(result.human())
    else:
        print(f"resolve-catch-all-thread: {result.error}", file=sys.stderr)
    return result.exit_code


def _thread_label(thread: object) -> str:
    path = getattr(thread, "path", None) or "unknown-path"
    line = getattr(thread, "line", None) or getattr(thread, "start_line", None)
    location = f"{path}:{line}" if line else path
    thread_id = getattr(thread, "id", None)
    return f"{location} ({thread_id})" if thread_id else location


if __name__ == "__main__":
    raise SystemExit(main())
