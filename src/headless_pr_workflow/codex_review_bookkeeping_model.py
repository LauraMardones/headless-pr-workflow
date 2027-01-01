"""The parts of the Codex review bookkeeping job, with no behaviour of their own.

Constants, `BookkeepingError` and its token-scope messages, the dataclasses the job
decides on, and the `GitHubGateway` protocol; `codex_review_bookkeeping.py` uses them.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Mapping, Protocol

from .ci_summary import CiSummary
from .github import PullRequestContext


COMMAND_NAME = "codex-review-bookkeeping"
# The only failure that exits 3: two readings of the PR disagreed (issue #330).
CHANGED_DURING_RUN_STEP = "revalidate decision"
STATUS_IN_REVIEW = "In review"
STATUS_BLOCKED = "Blocked"
# The statuses the job acts on (its entry guard). Issue #478: the board writer shows a story whose PR is in
# review as "Blocked" once a blocker is open on it, for example the job's own resource or external blocker;
# the job must still act on the next Codex result there, as it did when the card stayed "In review". An open
# decision blocker still holds the job (`decision_blocker` below).
ACTED_ON_STATUSES = (STATUS_IN_REVIEW, STATUS_BLOCKED)

ACTION_MOVE_IN_MERGE = "move-in-merge"
ACTION_MOVE_IN_IMPLEMENTATION = "move-in-implementation"
ACTION_REQUEST_REVIEW = "request-review"
UNBLOCK_COMMAND = "/unblock"
ACTION_BLOCKER_RESOURCE = "blocker-resource"
ACTION_BLOCKER_EXTERNAL = "blocker-external"
ACTION_NONE = "none"
# The two hand-off actions. Their names are kept for the markers already on
# GitHub; neither writes a board status (issue #478).
MOVE_ACTIONS = frozenset({ACTION_MOVE_IN_MERGE, ACTION_MOVE_IN_IMPLEMENTATION})

APPLIED = "applied"
ALREADY_PRESENT = "already-present"
DRY_RUN = "dry-run"
NOT_NEEDED = "not-needed"

RETRY_HOURS_ENV = "CODEX_REVIEW_RETRY_HOURS"
MAX_REQUESTS_ENV = "CODEX_REVIEW_MAX_REQUESTS"
DEFAULT_RETRY_HOURS = 5.0
DEFAULT_MAX_REQUESTS = 3

MARKER_PREFIX = f"<!-- hpw:{COMMAND_NAME}"
AUTOMATION_DEVIATION = f"produced by the {COMMAND_NAME} job without a model session"
DECLARED_BY = f"{COMMAND_NAME} (GitHub Actions)"
BLOCKER_OWNER = "PO (@LauraMardones)"
# Who may declare a decision blocker: repository writers and GitHub Apps/Actions.
# Anyone can comment on a public repository, so a forged declaration must not hold a story.
TRUSTED_DECLARER_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})

# The one place that lists the scopes of the token the job runs with.
TOKEN_SCOPES_DOC = 'docs/DISPATCHER-CONFIG.md → "GitHub Token — `PROJECT_TOKEN`"'
# The thread resolution runs with the GitHub App's installation token when this variable
# is set (issue #893), so `resolvedBy` names the App; every other call keeps `GH_TOKEN`.
THREAD_RESOLVE_TOKEN_ENV = "HPW_THREAD_RESOLVE_TOKEN"
APP_PERMISSIONS_DOC = 'docs/DISPATCHER-CONFIG.md → "GitHub App"'
# GitHub's wording for a token without a scope a query needs, one sentence per refused field.
MISSING_SCOPE_SIGNAL = "has not been granted the required scopes"
_REQUIRED_SCOPES = re.compile(r"requires one of the following scopes: \[([^\]]*)\]")
_GRANTED_SCOPES = re.compile(r"has only been granted the: \[([^\]]*)\]")

STORY_BOARD_QUERY = """
query($owner: String!, $name: String!, $number: Int!) {
  repository(owner: $owner, name: $name) {
    issue(number: $number) {
      title
      projectItems(first: 20) {
        pageInfo { hasNextPage }
        nodes {
          isArchived
          fieldValueByName(name: "Status") {
            ... on ProjectV2ItemFieldSingleSelectValue { name }
          }
        }
      }
    }
  }
}
"""

# Why the job did not resolve an unresolved review thread.
THREAD_NOT_CODEX = "not-codex"
THREAD_CURRENT_HEAD = "current-head"
THREAD_UNKNOWN_COMMIT = "unknown-commit"
THREAD_REASON_TEXT = {
    THREAD_NOT_CODEX: "opened by an account other than the Codex bot",
    THREAD_CURRENT_HEAD: "opened by Codex in a review of the current head",
    THREAD_UNKNOWN_COMMIT: "the commit of the Codex review that opened it could not be read",
}


class BookkeepingError(RuntimeError):
    """A read was incomplete or a mutation failed."""

    def __init__(self, step: str, message: str) -> None:
        self.step = step
        self.message = message
        super().__init__(f"{step}: {message}")


def missing_scope_message(detail: str) -> str | None:
    """Name the token scopes GitHub reported as missing, or None when `detail` is another failure.

    Each refused field lists the scopes that would allow it. A scope that would
    allow every refused field is the one to add; without such a scope, all the
    listed scopes are named.
    """

    if MISSING_SCOPE_SIGNAL not in detail:
        return None
    alternatives = [_scope_names(match) for match in _REQUIRED_SCOPES.findall(detail)]
    alternatives = [names for names in alternatives if names]
    if not alternatives:
        return None
    listed = list(dict.fromkeys(name for names in alternatives for name in names))
    missing = [name for name in listed if all(name in names for names in alternatives)] or listed
    granted = _GRANTED_SCOPES.search(detail)
    has = f" (the token has: {_quoted(_scope_names(granted.group(1)))})" if granted else ""
    return (
        f"the GitHub token lacks a required scope: {_quoted(missing)}{has}. "
        f"The scopes the token needs are listed in {TOKEN_SCOPES_DOC}."
    )


def _scope_names(listing: str) -> list[str]:
    return [name for name in (part.strip().strip("'\"") for part in listing.split(",")) if name]


def _quoted(names: list[str]) -> str:
    return ", ".join(f"`{name}`" for name in names) or "none"


def _gh_failure(step: str, detail: str, fallback: str) -> "BookkeepingError":
    """The error for a failed `gh` call: a missing token scope is named, anything else keeps its text."""

    return BookkeepingError(step, missing_scope_message(detail) or fallback)


def app_token_refused_message(detail: str) -> str:
    """The error for a thread resolution that failed under the GitHub App's installation token."""

    return (
        f"the thread resolution under the GitHub App's installation token failed "
        f"({THREAD_RESOLVE_TOKEN_ENV}): {detail}. The App needs `Pull requests: Read and write`, "
        f"listed in {APP_PERMISSIONS_DOC}."
    )


@dataclass(frozen=True)
class BookkeepingConfig:
    retry_hours: float = DEFAULT_RETRY_HOURS
    max_requests: int = DEFAULT_MAX_REQUESTS

    @property
    def back_off(self) -> timedelta:
        return timedelta(hours=self.retry_hours)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "BookkeepingConfig":
        """Read the bounds from the environment; an unset or empty variable keeps its default."""

        env = os.environ if env is None else env
        retry_text = (env.get(RETRY_HOURS_ENV) or "").strip()
        max_text = (env.get(MAX_REQUESTS_ENV) or "").strip()
        try:
            retry_hours = float(retry_text) if retry_text else DEFAULT_RETRY_HOURS
        except ValueError:
            retry_hours = -1.0
        # `not >= 0` also rejects NaN.
        if not retry_hours >= 0 or retry_hours == float("inf"):
            raise BookkeepingError("read configuration", f"{RETRY_HOURS_ENV} must be a number of hours, 0 or more")
        try:
            max_requests = int(max_text) if max_text else DEFAULT_MAX_REQUESTS
        except ValueError:
            max_requests = -1
        if max_requests < 0:
            raise BookkeepingError("read configuration", f"{MAX_REQUESTS_ENV} must be a whole number, 0 or more")
        return cls(retry_hours=retry_hours, max_requests=max_requests)


@dataclass(frozen=True)
class StoryBoard:
    """A story's title and its status on the project board (read only, as the job's entry guard)."""

    number: int
    title: str
    status: str | None


@dataclass(frozen=True)
class ReviewThreadFact:
    """One review thread as the job needs it: who opened it, in a review of which commit, and its state."""

    id: str
    url: str | None
    is_resolved: bool
    is_outdated: bool
    opener: str | None
    opener_is_codex: bool
    review_commit: str | None

    @property
    def blocks_gate(self) -> bool:
        """The review-thread gate blocks on unresolved threads that are not outdated."""

        return not self.is_resolved and not self.is_outdated


@dataclass(frozen=True)
class ResolvedThread:
    id: str
    url: str | None
    review_commit: str
    superseded_by: str | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "url": self.url,
            "review_commit": self.review_commit,
            "superseded_by": self.superseded_by,
        }


@dataclass(frozen=True)
class RemainingThread:
    id: str
    url: str | None
    opener: str | None
    review_commit: str | None
    reason: str
    blocks_gate: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "url": self.url,
            "opener": self.opener,
            "review_commit": self.review_commit,
            "reason": self.reason,
        }


@dataclass(frozen=True)
class Decision:
    pr: int
    head_sha: str
    story: int | None
    story_status: str | None
    codex_result: str
    codex_url: str | None
    action: str
    reason: str
    requests_posted: int
    max_requests: int
    # Hidden marker that makes the action's comment idempotent; None for `none`.
    marker: str | None = None
    summary_checks: str | None = None
    summary_blockers: str | None = None
    blocker_unblocked_when: str | None = None
    blocker_detail: str | None = None
    # Review threads: read only on a clean result that the approval gate and the required checks accept.
    threads_read: bool = False
    threads_resolved: tuple[ResolvedThread, ...] = ()
    threads_remaining: tuple[RemainingThread, ...] = ()
    # Superseded Codex threads that were already resolved before this run (an earlier run or a person).
    threads_already_resolved: tuple[ResolvedThread, ...] = ()

    @property
    def summary_next(self) -> str | None:
        if self.action == ACTION_MOVE_IN_MERGE:
            return "merge"
        if self.action == ACTION_MOVE_IN_IMPLEMENTATION:
            return "implementation"
        return None


@dataclass(frozen=True)
class Outcome:
    decision: Decision
    applied: str
    comment_urls: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        decision = self.decision
        return {
            "pr": decision.pr,
            "head_sha": decision.head_sha,
            "story": decision.story,
            "story_status": decision.story_status,
            "codex_result": {"result": decision.codex_result, "url": decision.codex_url},
            "action": decision.action,
            "reason": decision.reason,
            "requests_posted": decision.requests_posted,
            "max_requests": decision.max_requests,
            "applied": {"state": self.applied, "comment_urls": list(self.comment_urls)},
            "threads_resolved": [thread.to_dict() for thread in decision.threads_resolved],
            "threads_remaining": [thread.to_dict() for thread in decision.threads_remaining],
        }

    def to_line(self) -> str:
        decision = self.decision
        counts = ""
        if decision.threads_read and decision.action == ACTION_MOVE_IN_MERGE:
            counts = f" threads_resolved={len(decision.threads_resolved)}"
        elif decision.threads_read and decision.action == ACTION_BLOCKER_EXTERNAL:
            counts = f" threads_remaining={len(decision.threads_remaining)}"
        return (
            f"PR #{decision.pr}: result={decision.codex_result} action={decision.action} "
            f"applied={self.applied}{counts} - {decision.reason}"
        )


class GitHubGateway(Protocol):
    """Everything the job reads from or writes to GitHub, so tests can replace it."""

    def fetch_context(self, pr: int) -> PullRequestContext: ...

    def fetch_ci(self, context: PullRequestContext) -> CiSummary: ...

    def fetch_story(self, number: int) -> StoryBoard: ...

    def fetch_issue_comments(self, number: int) -> tuple[str, ...]: ...

    def fetch_open_decision_blocker(self, number: int) -> str | None: ...

    def fetch_review_threads(self, context: PullRequestContext) -> tuple[ReviewThreadFact, ...]: ...

    def resolve_review_thread(self, thread_id: str) -> None: ...

    def post_comment(self, number: int, body: str) -> str: ...

    def fetch_blocker_facts(self, number: int) -> tuple[str, str, str]: ...  # Feature, Epic, Found under (#1110)

    def session_summary(self, arguments: tuple[str, ...]) -> str: ...

    def list_open_ready_prs(self) -> tuple[int, ...]: ...
