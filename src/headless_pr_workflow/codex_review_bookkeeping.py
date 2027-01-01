"""Deterministic follow-up to a Codex review of a Claude-implemented PR (ADR-006)."""

# The job reads the current state of one PR and decides what to do next: post the
# Session Summary that hands the story to merge or back to implementation, post a
# bounded review re-request, or post a blocker. It writes no board status (issue
# #478): the board writer (`hpw dispatcher status sync`) shows the story's status
# from the same facts. No model is involved. The decision is a pure
# function of GitHub facts and the current time; every mutation is idempotent
# through a hidden marker in the comment it posts, so all state lives on GitHub.

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping, Protocol

from .blocker_facts import read_facts
from .dispatcher.gateway import GhGateway
from .dispatcher.write import Settings, po_unblocks  # noqa: F401  # the rule reads it through decide_open_blocker
from .ci_summary import CiSummary, summarize_ci
from .github import (
    GHCommandError,
    LinkedIssue,
    PullRequestContext,
    TimelineEvent,
    fetch_pr_context,
    fetch_required_status_check_context,
)
from .github.pr_context import _gh_env
from .github.review_threads import RESOLVE_THREAD_MUTATION, fetch_review_threads_for_context, summarize_review_threads
from .next_step import GITHUB_REPLY, render as render_next_step
from .review_policy import (
    CLAUDE_EXECUTOR_LABEL_PREFIX,
    CODEX_REVIEW_TRIGGER_PHRASE,
    EXECUTOR_LABEL_PREFIX,
    classify_codex_event,
    codex_reviewed_commit,
    evaluate_codex_review,
    is_codex_actor,
    is_codex_review_request,
    summarize_review_policy,
)

# The model and the event helpers live in sibling files (issue #933); every name is imported
# here, used or not, so it still resolves from this module.
from .codex_review_bookkeeping_model import (
    COMMAND_NAME,
    CHANGED_DURING_RUN_STEP,
    STATUS_IN_REVIEW,
    STATUS_BLOCKED,
    ACTED_ON_STATUSES,
    ACTION_MOVE_IN_MERGE,
    ACTION_MOVE_IN_IMPLEMENTATION,
    ACTION_REQUEST_REVIEW,
    UNBLOCK_COMMAND,
    ACTION_BLOCKER_RESOURCE,
    ACTION_BLOCKER_EXTERNAL,
    ACTION_NONE,
    MOVE_ACTIONS,
    APPLIED,
    ALREADY_PRESENT,
    DRY_RUN,
    NOT_NEEDED,
    RETRY_HOURS_ENV,
    MAX_REQUESTS_ENV,
    DEFAULT_RETRY_HOURS,
    DEFAULT_MAX_REQUESTS,
    MARKER_PREFIX,
    AUTOMATION_DEVIATION,
    DECLARED_BY,
    BLOCKER_OWNER,
    TRUSTED_DECLARER_ASSOCIATIONS,
    TOKEN_SCOPES_DOC,
    THREAD_RESOLVE_TOKEN_ENV,
    APP_PERMISSIONS_DOC,
    MISSING_SCOPE_SIGNAL,
    _REQUIRED_SCOPES,
    _GRANTED_SCOPES,
    STORY_BOARD_QUERY,
    THREAD_NOT_CODEX,
    THREAD_CURRENT_HEAD,
    THREAD_UNKNOWN_COMMIT,
    THREAD_REASON_TEXT,
    BookkeepingError,
    missing_scope_message,
    _scope_names,
    _quoted,
    _gh_failure,
    app_token_refused_message,
    BookkeepingConfig,
    StoryBoard,
    ReviewThreadFact,
    ResolvedThread,
    RemainingThread,
    Decision,
    Outcome,
    GitHubGateway,
)
from .codex_review_bookkeeping_events import (
    classify_threads,
    _threads_summary,
    _current_head_events,
    _codex_result,
    _names_older_commit,
    _is_clean,
    _back_off_passed,
    _parse_time,
)


SESSION_SUMMARY_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "session-summary.sh"


def action_marker(action: str, head_sha: str, *, source: str | None = None) -> str:
    """Hidden marker naming the PR head and the kind of action a comment records."""

    suffix = f" source={source}" if source else ""
    return f"{MARKER_PREFIX} action={action} head={head_sha}{suffix} -->"


def run_line(run_url: str | None) -> str:
    """The `Run: <url>` line after a comment's marker (the closure reading in `docs/NORMAL-FLOW-TRIAL.md` uses it); empty without a run URL."""

    return f"Run: {run_url}\n" if run_url else ""


def review_request_body(head_sha: str, *, ordinal: int, run_url: str | None = None) -> str:
    """A review request posted by the job: the trigger phrase first, the marker on a later line."""

    marker = action_marker(ACTION_REQUEST_REVIEW, head_sha, source=f"request-{ordinal}")
    return f"{CODEX_REVIEW_TRIGGER_PHRASE}\n\n{marker}\n{run_line(run_url)}"


def linked_story_or_reason(context: PullRequestContext) -> tuple[LinkedIssue | None, str | None]:
    """Return the one Claude-implemented story the PR closes, or why the job does not act."""

    if context.state != "OPEN":
        return None, f"PR is {context.state.lower() or 'not open'}, not open."
    if context.is_draft:
        return None, "PR is a draft."
    if not context.linked_issues:
        return None, "PR has no linked story."
    if len(context.linked_issues) != 1:
        numbers = ", ".join(f"#{issue.number}" for issue in context.linked_issues)
        return None, f"PR has more than one linked story ({numbers})."
    story = context.linked_issues[0]
    labels = [label for label in story.labels if label.lower().startswith(EXECUTOR_LABEL_PREFIX)]
    if not labels:
        return None, f"Linked story #{story.number} has no `executor:` label."
    if len(labels) != 1:
        return None, f"Linked story #{story.number} has {len(labels)} `executor:` labels."
    if not labels[0].lower().startswith(CLAUDE_EXECUTOR_LABEL_PREFIX):
        return None, f"Linked story #{story.number} carries `{labels[0]}`, so `/review` handles it, not this job."
    return story, None


def _po_login() -> str:
    """The PO account whose standalone `/unblock` line lifts a decision blocker: the one dispatcher source."""

    return Settings.from_env().po_login


def _trusted_declarer(comment: Mapping[str, Any]) -> bool:
    return (
        comment.get("author") == _po_login()
        or comment.get("association") in TRUSTED_DECLARER_ASSOCIATIONS
        or comment.get("author_type") == "Bot"
    )


@dataclass(frozen=True)
class _DeclarerTrust:
    """The facts ``decide_open_blocker`` asks: this job's PO login and its own trust (``_trusted_declarer``)."""

    po_login: str
    items: list[Mapping[str, Any]]

    def trusted(self, comment: Mapping[str, Any]) -> bool:
        return _trusted_declarer(self.items[comment["index"]])


def open_decision_blocker(comments: Iterable[Mapping[str, Any]]) -> Mapping[str, Any] | None:
    """The newest open `Type: decision` Blocked Declaration, or `None`.

    Each comment carries `body`, `author`, `author_type`, `association`, `created_at` (ISO 8601, so strings of one
    format compare in time order) and `url`. Whether a comment is a declaration, of which type and whether it is
    open is the one open-blocker rule, `session_blocker.decide_open_blocker` (#1122), with this job's trust
    (`_trusted_declarer`): no later PO `/unblock` line (`write.po_unblocks`) lifts it.
    """

    from .dispatcher.session_blocker import decide_open_blocker  # the one open-blocker rule (#1122)

    items = list(comments)
    read = [{"user": {"login": c.get("author")}, "created_at": c.get("created_at"), "body": c.get("body"),
             "html_url": c.get("url"), "index": i} for i, c in enumerate(items)]  # fmt: skip
    found = decide_open_blocker(_DeclarerTrust(_po_login(), items), read, types=("decision",))
    if found is None:
        return None
    return next(items[c["index"]] for c in reversed(read)
                if c["created_at"] == found["created_at"] and c["html_url"] == found["url"])


def decide(
    context: PullRequestContext,
    *,
    story_status: str | None,
    ci: CiSummary | None,
    now: datetime,
    config: BookkeepingConfig = BookkeepingConfig(),
    threads: tuple[ReviewThreadFact, ...] | None = None,
    decision_blocker: str | None = None,
) -> Decision:
    """Decide the one action for a PR from GitHub facts and the current time.

    Raises `BookkeepingError` when the facts are incomplete, so the job never
    acts on a partial read.

    `threads` are the PR's review threads. They are read only for a clean result
    that the approval gate and the required checks accept, so `None` there
    yields the preliminary `move-in-merge` that `_read` completes with the
    threads before anything is applied.

    `story_status` must be one of `ACTED_ON_STATUSES` (`In review` or `Blocked`).

    `decision_blocker` names the story's open `Type: decision` blocker (a PO
    waiver decision is pending). While it is set, the story is held:
    the action is `none`, so no review request, thread resolution or move
    happens until the PO's `/unblock`.
    """

    if context.review_evidence_error:
        raise BookkeepingError("read PR", context.review_evidence_error)

    head_sha = context.head_ref_oid
    head_events = _current_head_events(context)
    requests = [event for event in head_events if is_codex_review_request(event)]
    request_marker = f"{MARKER_PREFIX} action={ACTION_REQUEST_REVIEW} head={head_sha} "
    requests_posted = sum(1 for event in requests if request_marker in (event.body or ""))
    story, reason = linked_story_or_reason(context)
    sole_linked = context.linked_issues[0].number if len(context.linked_issues) == 1 else None

    def result(action: str, codex_result: str, codex_url: str | None, why: str, **extra: Any) -> Decision:
        return Decision(
            pr=context.number,
            head_sha=head_sha,
            story=sole_linked,
            story_status=story_status,
            codex_result=codex_result,
            codex_url=codex_url,
            action=action,
            reason=why,
            requests_posted=requests_posted,
            max_requests=config.max_requests,
            **extra,
        )

    codex_result, codex_event = _codex_result(context, head_events)
    codex_url = codex_event.url if codex_event else None

    if story is None:
        return result(ACTION_NONE, codex_result, codex_url, reason or "PR has no linked story.")
    if story_status not in ACTED_ON_STATUSES:
        shown = f"`{story_status}`" if story_status else "not set on the project board"
        return result(
            ACTION_NONE,
            codex_result,
            codex_url,
            f"Story #{story.number} is {shown}, not `{STATUS_IN_REVIEW}` or `{STATUS_BLOCKED}`.",
        )
    if not head_sha:
        raise BookkeepingError("read PR", "current PR head SHA is unknown")
    if decision_blocker:
        return result(
            ACTION_NONE,
            codex_result,
            codex_url,
            f"Story #{story.number} has an open decision blocker ({decision_blocker}); "
            "it waits for the PO's `/unblock` line before a review request, a thread resolution or a move.",
        )

    def request_or_blocker(why: str) -> Decision:
        if requests_posted >= config.max_requests:
            marker = action_marker(ACTION_BLOCKER_RESOURCE, head_sha)
            return result(
                ACTION_BLOCKER_RESOURCE,
                codex_result,
                codex_url,
                f"{why} The job already posted {requests_posted} of {config.max_requests} review requests for this head.",
                marker=marker,
                blocker_unblocked_when=(
                    f"Codex posts a review result for head {head_sha} on PR #{context.number}; "
                    "after the Codex usage limit has reset, a new review request comment on the PR starts one"
                ),
            )
        return result(ACTION_REQUEST_REVIEW, codex_result, codex_url, why)

    if codex_result == "clean":
        # A clean Codex result is not enough: the whole approval gate must pass. A reviewer's
        # "changes requested" overrides it (docs/MERGE-POLICY.md), and that reviewer owns the next step.
        policy = summarize_review_policy(context)
        if not policy.hard_gate_passed:
            return result(
                ACTION_NONE,
                codex_result,
                codex_url,
                f"Codex found no major issues, but the approval gate does not pass: {policy.blocking_reason}",
            )
        return _clean_decision(context, ci, result, codex_url, threads)

    if codex_result == "findings":
        return result(
            ACTION_MOVE_IN_IMPLEMENTATION,
            codex_result,
            codex_url,
            "Codex submitted a review with findings for the current head.",
            marker=action_marker(ACTION_MOVE_IN_IMPLEMENTATION, head_sha, source=codex_url),
            summary_checks=f"Codex review of the current head: findings ({codex_url})",
            summary_blockers=f"Codex review findings: {codex_url}",
        )

    if codex_result == "unknown":
        detail = evaluate_codex_review(context).reason if _is_clean(codex_event) else None
        why = f"The latest Codex reply ({codex_url}) is not a result the recognizer accepts"
        return result(
            ACTION_BLOCKER_EXTERNAL,
            codex_result,
            codex_url,
            f"{why}: {detail}." if detail else f"{why}: its format is unknown.",
            marker=action_marker(ACTION_BLOCKER_EXTERNAL, head_sha, source=codex_url),
            blocker_unblocked_when=(
                f"the Codex reply at {codex_url} is understood (the recognizer in "
                f"`src/headless_pr_workflow/review_policy.py` knows its format) or a newer Codex review result "
                f"for head {head_sha} is posted on PR #{context.number}"
            ),
        )

    if codex_result == "usage-limit":
        if not _back_off_passed(codex_event, now, config):
            return result(
                ACTION_NONE,
                codex_result,
                codex_url,
                f"Codex hit its usage limit; a new request is posted {config.retry_hours:g} hours after that reply.",
            )
        return request_or_blocker(f"Codex hit its usage limit and the {config.retry_hours:g}-hour back-off has passed.")

    if codex_result == "pending":
        if not _back_off_passed(codex_event, now, config):
            return result(
                ACTION_NONE,
                codex_result,
                codex_url,
                "A review request for the current head is pending and the back-off has not passed.",
            )
        return request_or_blocker(
            f"The latest review request got no answer within the {config.retry_hours:g}-hour back-off."
        )

    return request_or_blocker("No review request exists for the current head.")


@dataclass(frozen=True)
class _Reading:
    """One complete read of a PR and the decision it leads to."""

    decision: Decision
    context: PullRequestContext
    story: StoryBoard | None
    story_comments: tuple[str, ...]


def run_bookkeeping(
    pr: int,
    *,
    github: GitHubGateway,
    now: datetime,
    config: BookkeepingConfig = BookkeepingConfig(),
    dry_run: bool = False,
    run_url: str | None = None,
) -> Outcome:
    """Read one PR fresh, decide and apply the decision.

    Nothing is posted or moved on the strength of one read. Immediately before
    the first mutation the job reads everything again and decides again; it
    acts only when both readings lead to the same decision, so a push, a new
    Codex result, a changed check or a board move during the run stops it.
    """

    first = _read(pr, github=github, now=now, config=config)

    def confirm() -> None:
        second = _read(pr, github=github, now=now, config=config).decision
        if second != first.decision:
            raise BookkeepingError(
                CHANGED_DURING_RUN_STEP,
                f"PR #{pr} changed during the run: the decision was `{first.decision.action}` for head "
                f"{first.decision.head_sha} and is now `{second.action}` for head {second.head_sha or 'unknown'} "
                f"({second.reason}); nothing was posted or moved",
            )

    return _apply(first, confirm=confirm, github=github, dry_run=dry_run, run_url=run_url)


def _read(pr: int, *, github: GitHubGateway, now: datetime, config: BookkeepingConfig) -> _Reading:
    context = github.fetch_context(pr)
    if context.review_evidence_error:
        raise BookkeepingError("read PR", context.review_evidence_error)
    linked, _ = linked_story_or_reason(context)

    story: StoryBoard | None = None
    ci: CiSummary | None = None
    story_comments: tuple[str, ...] = ()
    blocker: str | None = None
    if linked is not None:
        story = github.fetch_story(linked.number)
        if story.status in ACTED_ON_STATUSES:
            # The hold comes first: while a decision blocker is open the
            # decision is `none` whatever CI says, so a failing CI read must
            # not turn the hold into a failed run (issue #357).
            blocker = github.fetch_open_decision_blocker(linked.number)
            if blocker is None:
                ci = github.fetch_ci(context)
                story_comments = github.fetch_issue_comments(linked.number)

    status = story.status if story else None
    decision = decide(context, story_status=status, ci=ci, now=now, config=config, decision_blocker=blocker)
    if decision.action == ACTION_MOVE_IN_MERGE and decision.codex_result == "clean":
        threads = github.fetch_review_threads(context)
        decision = decide(
            context, story_status=status, ci=ci, now=now, config=config, threads=threads, decision_blocker=blocker
        )
    return _Reading(decision, context, story, story_comments)


def _apply(
    reading: _Reading, *, confirm: Any, github: GitHubGateway, dry_run: bool, run_url: str | None = None
) -> Outcome:
    """Apply a decision. `confirm` re-reads and re-decides; it is called right before the first mutation."""

    decision, context, story, story_comments = reading.decision, reading.context, reading.story, reading.story_comments
    if decision.action == ACTION_NONE:
        return Outcome(decision, NOT_NEEDED)
    if story is None or (decision.marker is None and decision.action != ACTION_REQUEST_REVIEW):
        raise BookkeepingError("apply decision", f"decision `{decision.action}` is incomplete")

    if decision.action in MOVE_ACTIONS:
        summary_present = any(decision.marker in (event.body or "") for event in context.conversation_comments)
        # The summary's marker is the record of the hand-off: with it on the PR and no thread
        # left to resolve, a later run (the story is still `In review` until the board writer
        # runs) has nothing to do.
        if summary_present and not decision.threads_resolved:
            return Outcome(decision, ALREADY_PRESENT)
        if dry_run:
            return Outcome(decision, DRY_RUN)
        confirm()
        # Order of mutations: resolve the threads, then post the summary that lists them. No board
        # status is written (issue #478); the board writer shows it from the same facts.
        for thread in decision.threads_resolved:
            github.resolve_review_thread(thread.id)
            # After GitHub confirmed the resolution: the closure reading in `docs/NORMAL-FLOW-TRIAL.md` reads this line from the run log.
            print(
                f"[THREAD RESOLVED] thread={thread.id} pr={decision.pr} head={decision.head_sha} run={run_url or '-'}",
                file=sys.stderr,
                flush=True,
            )
        urls: tuple[str, ...] = ()
        if not summary_present:
            summary = github.session_summary(_session_summary_arguments(decision))
            urls = (github.post_comment(decision.pr, f"{summary}\n{decision.marker}\n{run_line(run_url)}"),)
        return Outcome(decision, APPLIED, urls)

    if decision.action == ACTION_REQUEST_REVIEW:
        if dry_run:
            return Outcome(decision, DRY_RUN)
        confirm()
        body = review_request_body(decision.head_sha, ordinal=decision.requests_posted + 1, run_url=run_url)
        return Outcome(decision, APPLIED, (github.post_comment(decision.pr, body),))

    if any(decision.marker in body for body in story_comments):
        return Outcome(decision, ALREADY_PRESENT)
    if dry_run:
        return Outcome(decision, DRY_RUN)
    confirm()
    facts = github.fetch_blocker_facts(story.number)
    return Outcome(decision, APPLIED, (github.post_comment(story.number, blocker_body(decision, story, run_url=run_url, facts=facts)),))


def blocker_body(decision: Decision, story: StoryBoard, *, run_url: str | None = None,
                 facts: tuple[str, str, str] = ("unknown",) * 3) -> str:
    """A Blocked Declaration in the format of `docs/PROJECT-STATUS.md`, posted on the story."""

    blocker_type = "resource" if decision.action == ACTION_BLOCKER_RESOURCE else "external"
    next_step = render_next_step(
        UNBLOCK_COMMAND,
        story.number,
        GITHUB_REPLY,
        "the job acts on the next Codex result for the story once the cause named under Unblocked when is gone",
    )
    return (
        "## Blocked Declaration\n"
        f"Type: {blocker_type}\n"
        f"Declared by: {DECLARED_BY}\n"
        f"Blocks: #{story.number} — {story.title}\n"
        f"Feature: {facts[0]}\nEpic: {facts[1]}\nFound under: {facts[2]}\n"
        f"Unblocked when: {decision.blocker_unblocked_when}\n"
        f"Owner: {BLOCKER_OWNER}\n"
        f"State of in-progress work: PR #{decision.pr} at head {decision.head_sha}; "
        f"the job acts on the next Codex result for the story. {decision.blocker_detail or decision.reason}\n"
        f"{next_step}\n"
        f"{decision.marker}\n"
        f"{run_line(run_url)}"
    )


def _session_summary_arguments(decision: Decision) -> tuple[str, ...]:
    return (
        "--command", "review",
        "--issue", str(decision.story),
        "--pr", str(decision.pr),
        "--head", decision.head_sha,
        "--checks", decision.summary_checks or "none",
        "--blockers", decision.summary_blockers or "none",
        "--next", decision.summary_next or "implementation",
        "--deviation", AUTOMATION_DEVIATION,
    )  # fmt: skip


def _clean_decision(
    context: PullRequestContext,
    ci: CiSummary | None,
    result: Any,
    codex_url: str | None,
    threads: tuple[ReviewThreadFact, ...] | None = None,
) -> Decision:
    if ci is None:
        raise BookkeepingError("read required checks", "required check state was not read")
    status = ci.required_check_status
    names = ", ".join(ci.required_checks.names) or "none configured"
    if ci.required_checks_satisfied or status == "not_configured":
        head_sha = context.head_ref_oid
        checks = f"Codex review of the current head: clean ({codex_url}); required checks: {status} ({names})"
        merge_reason = "Codex found no major issues on the current head and the required checks are green."
        merge_marker = action_marker(ACTION_MOVE_IN_MERGE, head_sha, source=codex_url)
        if threads is None:
            return result(
                ACTION_MOVE_IN_MERGE,
                "clean",
                codex_url,
                merge_reason,
                marker=merge_marker,
                summary_checks=checks,
                summary_blockers="none",
            )
        resolvable, remaining, already = classify_threads(threads, head_sha=head_sha, clean_url=codex_url)
        blocking = [thread for thread in remaining if thread.blocks_gate]
        if blocking:
            count = len(blocking)
            listing = "; ".join(f"{thread.url} ({thread.reason})" for thread in blocking)
            detail = "; ".join(f"{thread.url} - {THREAD_REASON_TEXT[thread.reason]}" for thread in blocking)
            return result(
                ACTION_BLOCKER_EXTERNAL,
                "clean",
                codex_url,
                f"Codex found no major issues, but {count} review thread(s) may not be resolved by the job: {listing}.",
                marker=action_marker(ACTION_BLOCKER_EXTERNAL, head_sha, source="review-threads"),
                blocker_unblocked_when=(
                    f"the listed threads are resolved on GitHub, or a new head is pushed to PR #{context.number}"
                ),
                blocker_detail=(
                    f"Codex found no major issues on this head, but {count} unresolved review thread(s) that the "
                    f"job may not resolve would fail the review-thread gate of the merge. Nothing was resolved. "
                    f"Threads: {detail}."
                ),
                threads_read=True,
                threads_remaining=remaining,
                threads_already_resolved=already,
            )
        resolved_note = f" {len(resolvable)} superseded Codex review thread(s) are resolved first." if resolvable else ""
        return result(
            ACTION_MOVE_IN_MERGE,
            "clean",
            codex_url,
            merge_reason + resolved_note,
            marker=merge_marker,
            summary_checks=f"{checks}; {_threads_summary(resolvable, already)}",
            summary_blockers="none",
            threads_read=True,
            threads_resolved=resolvable,
            threads_remaining=remaining,
            threads_already_resolved=already,
        )
    if status in {"pending", "missing"}:
        return result(
            ACTION_NONE,
            "clean",
            codex_url,
            f"Codex found no major issues, but a required check is still running ({status}: {names}).",
        )
    if status == "failing":
        failing = set(ci.check_buckets.get("failing", ()))
        failed = ", ".join(name for name in ci.required_checks.names if name in failing) or names
        return result(
            ACTION_MOVE_IN_IMPLEMENTATION,
            "clean",
            codex_url,
            f"Codex found no major issues, but a required check failed: {failed}.",
            marker=action_marker(ACTION_MOVE_IN_IMPLEMENTATION, context.head_ref_oid, source="required-checks"),
            summary_checks=f"Codex review of the current head: clean ({codex_url}); required checks: failing ({failed})",
            summary_blockers=f"required check failed: {failed}",
        )
    detail = "; ".join(ci.messages) or status
    raise BookkeepingError("read required checks", f"required check state is `{status}`: {detail}")


class GhCliGateway:
    """`GitHubGateway` backed by the authenticated `gh` CLI."""

    def __init__(self, repo: str) -> None:
        owner, _, name = repo.partition("/")
        if not owner or not name or "/" in name:
            raise BookkeepingError("read arguments", "--repo must be in OWNER/REPO format")
        self.repo = repo
        self.owner = owner
        self.name = name

    def fetch_context(self, pr: int) -> PullRequestContext:
        try:
            return fetch_pr_context(str(pr), repo=self.repo)
        except GHCommandError as error:
            raise _gh_failure("read PR", str(error), str(error)) from error

    def fetch_ci(self, context: PullRequestContext) -> CiSummary:
        try:
            required_checks = fetch_required_status_check_context(self.repo, context.base_ref_name)
        except GHCommandError as error:
            raise _gh_failure("read required checks", str(error), str(error)) from error
        return summarize_ci(context, required_checks=required_checks)

    def fetch_story(self, number: int) -> StoryBoard:
        step = "read story board state"
        payload = self._json(
            step,
            ["api", "graphql", "-f", f"query={STORY_BOARD_QUERY}", "-f", f"owner={self.owner}",
             "-f", f"name={self.name}", "-F", f"number={number}"],
        )  # fmt: skip
        return parse_story_board(payload, number=number, step=step)

    def fetch_issue_comments(self, number: int) -> tuple[str, ...]:
        step = "read story comments"
        output = self._run(
            step,
            ["api", f"repos/{self.repo}/issues/{number}/comments", "--paginate", "--jq", ".[] | {body}"],
        )
        bodies: list[str] = []
        for line in output.splitlines():
            if not line.strip():
                continue
            try:
                bodies.append(str(json.loads(line).get("body") or ""))
            except (json.JSONDecodeError, AttributeError):
                raise BookkeepingError(step, "GitHub returned a comment that could not be parsed") from None
        return tuple(bodies)

    def fetch_open_decision_blocker(self, number: int) -> str | None:
        step = "read story decision blocker"
        output = self._run(
            step,
            [
                "api", f"repos/{self.repo}/issues/{number}/comments", "--paginate",
                "--jq", ".[] | {body, author: .user.login, author_type: .user.type, association: .author_association, created_at, url: .html_url}",
            ],
        )  # fmt: skip
        comments: list[Mapping[str, Any]] = []
        for line in output.splitlines():
            if not line.strip():
                continue
            try:
                comments.append(json.loads(line))
            except (json.JSONDecodeError, AttributeError):
                raise BookkeepingError(step, "GitHub returned a comment that could not be parsed") from None
        blocker = open_decision_blocker(comments)
        if blocker is None:
            return None
        return str(blocker.get("url") or f"comment of {blocker.get('created_at')}")

    def fetch_review_threads(self, context: PullRequestContext) -> tuple[ReviewThreadFact, ...]:
        step = "read review threads"
        try:
            raw = fetch_review_threads_for_context(context, repo=self.repo)
        except GHCommandError as error:
            raise _gh_failure(step, str(error), str(error)) from error
        facts: list[ReviewThreadFact] = []
        for summary in summarize_review_threads(context, raw).threads:
            if not summary.id:
                raise BookkeepingError(step, "GitHub returned a review thread without an id")
            opening = summary.comments[0] if summary.comments else None
            facts.append(
                ReviewThreadFact(
                    id=summary.id,
                    url=opening.url if opening else None,
                    is_resolved=summary.is_resolved,
                    is_outdated=summary.is_outdated,
                    opener=opening.author if opening else None,
                    opener_is_codex=opening is not None and is_codex_actor(opening.author, opening.author_type),
                    review_commit=opening.review_commit_oid if opening else None,
                )
            )
        return tuple(facts)

    def resolve_review_thread(self, thread_id: str) -> None:
        step = "resolve review thread"
        # Unset or empty (a local or PO run): the caller's GH_TOKEN, as for every other call.
        app_token = os.environ.get(THREAD_RESOLVE_TOKEN_ENV) or None
        payload = self._json(
            step,
            ["api", "graphql", "-f", f"query={RESOLVE_THREAD_MUTATION}", "-f", f"threadId={thread_id}"],
            token=app_token,
        )
        errors = payload.get("errors")
        if app_token and errors:
            first = errors[0] if isinstance(errors, list) and errors and isinstance(errors[0], dict) else {}
            raise BookkeepingError(step, app_token_refused_message(str(first.get("message") or "GraphQL error")))
        thread = ((payload.get("data") or {}).get("resolveReviewThread") or {}).get("thread") or {}
        if payload.get("errors") or thread.get("id") != thread_id or thread.get("isResolved") is not True:
            raise BookkeepingError(step, f"GitHub did not confirm that review thread {thread_id} is resolved")

    def fetch_blocker_facts(self, number: int) -> tuple[str, str, str]:
        """The Feature, Epic and Found under of the story, read now; the reader gives ``unknown`` for what it cannot read."""

        facts = read_facts(GhGateway(self.repo), number)
        return facts.feature, facts.epic, facts.found_under

    def post_comment(self, number: int, body: str) -> str:
        step = f"post comment on #{number}"
        payload = self._json(
            step,
            ["api", f"repos/{self.repo}/issues/{number}/comments", "--method", "POST", "--input", "-"],
            stdin=json.dumps({"body": body}),
        )
        url = payload.get("html_url")
        if not isinstance(url, str) or not url:
            raise BookkeepingError(step, "GitHub did not confirm the comment")
        return url

    def session_summary(self, arguments: tuple[str, ...]) -> str:
        return run_session_summary(arguments)

    def list_open_ready_prs(self) -> tuple[int, ...]:
        step = "list open pull requests"
        output = self._run(
            step,
            ["pr", "list", "--repo", self.repo, "--state", "open", "--limit", "1000", "--json", "number,isDraft"],
        )
        try:
            return tuple(sorted(int(pr["number"]) for pr in json.loads(output) if not pr.get("isDraft")))
        except (json.JSONDecodeError, KeyError, TypeError, ValueError):
            raise BookkeepingError(step, "GitHub returned a pull request list that could not be parsed") from None

    def _json(
        self, step: str, arguments: list[str], *, stdin: str | None = None, token: str | None = None
    ) -> dict[str, Any]:
        output = self._run(step, arguments, stdin=stdin, token=token)
        try:
            payload = json.loads(output)
        except json.JSONDecodeError:
            payload = None
        if not isinstance(payload, dict):
            raise BookkeepingError(step, "GitHub returned a response that could not be parsed")
        return payload

    def _run(self, step: str, arguments: list[str], *, stdin: str | None = None, token: str | None = None) -> str:
        """Run `gh`; `token` replaces `GH_TOKEN` for this call alone and names the App in a refusal."""

        env = _gh_env()
        if token:
            env["GH_TOKEN"] = token
        try:
            result = subprocess.run(
                ["gh", *arguments], input=stdin, capture_output=True, encoding="utf-8", check=False, env=env
            )
        except FileNotFoundError:
            raise BookkeepingError(step, "GitHub CLI executable not found: gh") from None
        if result.returncode != 0:
            stderr = (result.stderr or "").strip()
            detail = stderr.splitlines()
            last = detail[-1] if detail else f"gh exited with code {result.returncode}"
            if token:
                raise BookkeepingError(step, app_token_refused_message(last))
            raise _gh_failure(step, stderr, last)
        return result.stdout or ""


def parse_story_board(payload: dict[str, Any], *, number: int, step: str = "read story board state") -> StoryBoard:
    """Normalize the `STORY_BOARD_QUERY` response; fail when it is partial or ambiguous."""

    issue = (((payload.get("data") or {}).get("repository") or {}).get("issue")) if not payload.get("errors") else None
    items = issue.get("projectItems") if isinstance(issue, dict) else None
    nodes = items.get("nodes") if isinstance(items, dict) else None
    if not isinstance(nodes, list) or (items.get("pageInfo") or {}).get("hasNextPage") is not False:
        raise BookkeepingError(step, f"project items of story #{number} could not be read completely")
    title = str(issue.get("title") or "")
    active = [node for node in nodes if isinstance(node, dict) and not node.get("isArchived")]
    if not active:
        return StoryBoard(number=number, title=title, status=None)
    if len(active) != 1:
        raise BookkeepingError(step, f"story #{number} is on {len(active)} project boards; expected one")

    value = active[0].get("fieldValueByName") or {}
    return StoryBoard(number=number, title=title, status=value.get("name"))


def run_session_summary(arguments: tuple[str, ...]) -> str:
    """Return the exact stdout of `scripts/session-summary.sh` for the arguments."""

    step = "generate Session Summary"
    try:
        # Fed on stdin with LF endings so a CRLF checkout on Windows runs it too.
        script = SESSION_SUMMARY_SCRIPT.read_bytes().replace(b"\r\n", b"\n")
        result = subprocess.run(["bash", "-s", "--", *arguments], input=script, capture_output=True, check=False)
    except OSError as error:
        raise BookkeepingError(step, f"scripts/session-summary.sh could not be run: {error}") from error
    stdout = result.stdout.decode("utf-8")
    if result.returncode != 0 or not stdout.strip():
        detail = result.stderr.decode("utf-8", errors="replace").strip().splitlines()
        raise BookkeepingError(step, detail[0] if detail else f"session-summary.sh exited with code {result.returncode}")
    return stdout
