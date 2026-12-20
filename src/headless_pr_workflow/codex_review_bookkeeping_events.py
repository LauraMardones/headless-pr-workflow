"""Pure helpers of the Codex review bookkeeping job: Codex events and review threads.

They read the Codex result for the current head from the PR timeline and sort the review
threads into resolvable and remaining; they make no GitHub call and no mutation.
"""

from __future__ import annotations

from datetime import datetime, timezone

from .github import PullRequestContext, TimelineEvent
from .review_policy import (
    classify_codex_event,
    codex_reviewed_commit,
    evaluate_codex_review,
    is_codex_review_request,
)

from .codex_review_bookkeeping_model import (
    BookkeepingConfig,
    BookkeepingError,
    RemainingThread,
    ResolvedThread,
    ReviewThreadFact,
    THREAD_CURRENT_HEAD,
    THREAD_NOT_CODEX,
    THREAD_UNKNOWN_COMMIT,
)


def classify_threads(
    threads: tuple[ReviewThreadFact, ...], *, head_sha: str, clean_url: str | None
) -> tuple[tuple[ResolvedThread, ...], tuple[RemainingThread, ...], tuple[ResolvedThread, ...]]:
    """Split the review threads into those to resolve, those that remain and those already resolved.

    Only an unresolved thread opened by the Codex bot in a review of a known
    commit other than the current head is resolvable. A reply never changes who
    opened a thread, and a thread whose opener or review commit is unknown stays.
    """

    head = head_sha.lower()
    resolvable: list[ResolvedThread] = []
    remaining: list[RemainingThread] = []
    already: list[ResolvedThread] = []
    for thread in threads:
        commit = (thread.review_commit or "").lower() or None
        superseded = thread.opener_is_codex and commit is not None and commit != head
        if thread.is_resolved:
            if superseded:
                already.append(ResolvedThread(thread.id, thread.url, commit, clean_url))
            continue
        if superseded:
            resolvable.append(ResolvedThread(thread.id, thread.url, commit, clean_url))
            continue
        if not thread.opener_is_codex:
            reason = THREAD_NOT_CODEX
        elif commit is None:
            reason = THREAD_UNKNOWN_COMMIT
        else:
            reason = THREAD_CURRENT_HEAD
        remaining.append(RemainingThread(thread.id, thread.url, thread.opener, commit, reason, thread.blocks_gate))
    return tuple(resolvable), tuple(remaining), tuple(already)


def _threads_summary(resolved: tuple[ResolvedThread, ...], already: tuple[ResolvedThread, ...]) -> str:
    if resolved:
        items = ", ".join(
            f"{thread.url} (opened in the Codex review of {thread.review_commit}, "
            f"superseded by the clean Codex result {thread.superseded_by})"
            for thread in resolved
        )
        text = f"Codex threads resolved by the job: {items}"
    else:
        text = "no Codex threads resolved"
    if already:
        items = ", ".join(f"{thread.url} (review of {thread.review_commit})" for thread in already)
        text += f"; superseded Codex threads already resolved before this run: {items}"
    return text


def _current_head_events(context: PullRequestContext) -> tuple[TimelineEvent, ...]:
    """Events after the last commit or force-push: the ordering rule the recognizer uses."""

    last_push = -1
    for index, event in enumerate(context.timeline):
        if event.kind in {"commit", "force-push"}:
            last_push = index
    return context.timeline[last_push + 1 :]


def _codex_result(
    context: PullRequestContext,
    head_events: tuple[TimelineEvent, ...],
) -> tuple[str, TimelineEvent | None]:
    """The Codex result for the current head and the event it was read from.

    `clean` exactly when the approval gate's recognizer accepts it, so the job
    and the gate cannot disagree. A clean comment it rejects for another reason
    than naming an older commit is `unknown`.
    """

    accepted = evaluate_codex_review(context)
    if accepted.status == "accepted":
        clean = [event for event in head_events if _is_clean(event) and event.url == accepted.comment_url]
        return "clean", clean[-1] if clean else TimelineEvent(kind="comment", url=accepted.comment_url)

    head_sha = context.head_ref_oid.lower()
    latest_index = -1
    latest: TimelineEvent | None = None
    latest_request_index = -1
    latest_request: TimelineEvent | None = None
    for index, event in enumerate(head_events):
        if is_codex_review_request(event):
            latest_request_index, latest_request = index, event
            continue
        kind = classify_codex_event(event)
        # Codex's progress comment is not a reply: a request stays pending while it says "Running".
        # The not-served reply means no review runs for that request: it is no answer either.
        if kind is None or kind in {"status", "not-served"} or _names_older_commit(event, kind, head_sha):
            continue
        latest_index, latest = index, event

    if latest is None or latest_request_index > latest_index:
        return ("pending", latest_request) if latest_request else ("none", None)

    kind = classify_codex_event(latest) or "unknown"
    # A clean comment reaching this point was rejected by the recognizer.
    return ("unknown" if kind == "clean" else kind), latest


def _names_older_commit(event: TimelineEvent, kind: str, head_sha: str) -> bool:
    if kind not in {"clean", "findings"}:
        return False
    if event.kind == "review" and event.oid:
        return event.oid.lower() != head_sha
    prefix = codex_reviewed_commit(event)
    return prefix is not None and not head_sha.startswith(prefix)


def _is_clean(event: TimelineEvent | None) -> bool:
    return event is not None and classify_codex_event(event) == "clean"


def _back_off_passed(event: TimelineEvent | None, now: datetime, config: BookkeepingConfig) -> bool:
    created_at = _parse_time(event.created_at if event else None)
    return now - created_at >= config.back_off


def _parse_time(value: str | None) -> datetime:
    try:
        parsed = datetime.fromisoformat((value or "").replace("Z", "+00:00"))
    except ValueError:
        raise BookkeepingError("read PR", f"a comment timestamp could not be read: {value!r}") from None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
