"""CLI entrypoint for headless PR workflow automation."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from dataclasses import asdict
from datetime import datetime, timezone

from .approval_check import summarize_approval_check
from .branch_cleanup import summarize_branch_cleanup
from . import catch_all_m1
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
from .lessons_check import check_lessons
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
from .cli_common import _print_gh_error
from .cli_parser import _print_catalog, _print_scaffold, build_parser
from .cli_pr_merge import (
    _fetch_pre_merge_summary,
    _print_merge_owner,
    _print_merge_pr,
    _print_pr_takeover,
    _print_pre_merge,
    _print_target_branch_check,
)
from .cli_pr_review import (
    _print_approval_check,
    _print_pr_context,
    _print_re_review_needed,
    _print_review_delta,
    _print_review_delta_summary,
    _print_review_evidence_text,
    _print_review_sha,
)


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
    if action not in ("story", "closure", "retro", "lessons"):
        parser.error("post-mortem: the action must be `story`, `closure`, `retro` or `lessons`")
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
        elif action == "lessons":
            if not args.summary:
                raise PostMortemError("lessons: --summary is required")
            code, lines = check_lessons(repo, args.issue, Path(args.summary).read_text(encoding="utf-8"))
            print("\n".join(lines))
            return code
        else:
            report = collect_closure(repo, args.issue)
            print(json.dumps(report, indent=2) if args.json else format_closure(report))
    except (PostMortemError, GHCommandError, OSError) as error:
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

    if args.command == "catch-all-m1":
        return _print_catch_all_m1(args)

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


def _print_catch_all_m1(args: argparse.Namespace) -> int:
    date = args.date or datetime.now().date().isoformat()
    try:
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise catch_all_m1.FactsError("--date must be YYYY-MM-DD")
        if not args.target:
            raise catch_all_m1.FactsError("the facts file is required")
        try:
            with open(args.target, encoding="utf-8") as handle:
                text = handle.read()
        except OSError as exc:
            raise catch_all_m1.FactsError(f"the facts file is unreadable: {exc}") from None
        output = catch_all_m1.run(text, catch_all_m1.LocalReaders(args.repo_root), date, repo=args.repo)
    except catch_all_m1.FactsError as exc:
        print(f"catch-all-m1: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(output, indent=2) if args.json else catch_all_m1.human(output))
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
