"""Data types, constants and evidence protocols of the verify-closure decision model.

The functions that apply them live in the module that re-exports these names.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol, Sequence


SUPPORTED_TYPES = frozenset({"type:feature", "type:epic"})
REQUIRED_CHECK_COMMANDS = frozenset(
    {"python -m pytest tests/test_verify_closure_command.py"}
)
CI_CHECK_NAME = "pytest"
REPOSITORY = "LauraMardones/headless-pr-workflow"
PO_CHECK = "PO CHECK"
NO_SPEC_LINE = "Spec: none found — criteria taken from the issue body"
_EPIC_CRITERION = re.compile(r"^- \*\*(E\d+):\*\*[ \t]*(.*)$")
_VERIFIED_BY = re.compile(r"^\s+- \*\*Verified by:\*\*[ \t]*(.*)$")
_THE_PO = re.compile(r"\bthe po\b", re.IGNORECASE)
CATCH_ALL_CHOICE = "new spec (/spec) or close the issue"
CATCH_ALL_HEADING = "### Catch-all issues found under this Epic"
CATCH_ALL_EVIDENCE_PREFIX = "- Catch-all issues listed:"
_FOUND_UNDER = re.compile(r"^Found under: #(\d+)[ \t]*$", re.MULTILINE)
_FEATURE_GROUP = re.compile(r"^Feature group: #(\d+)[ \t]*$", re.MULTILINE)
_ORIGIN = re.compile(r"^Origin:[ \t]*(.*?)[ \t]*$", re.MULTILINE)
SUMMARY_HEADING = "## Technical Closure Verification"
POST_MORTEM_HEADING = "### Post-mortem facts"
LESSON_PROPOSALS_HEADING = "### Lesson proposals"
RETRO_DOC = "docs/POST-MORTEM.md"
_SUMMARY_MARKER = re.compile(r"<!-- verify-closure:issue=(\d+);main=([0-9a-f]{40}) -->")
_SECTION_END = re.compile(r"^#{1,3} ")


class VerificationBlocked(ValueError):
    """Raised when technical closure verification must fail closed."""

    def __init__(self, *blockers: str) -> None:
        self.blockers = blockers
        super().__init__("; ".join(blockers))


class ClosurePartialFailure(RuntimeError):
    """Raised after close succeeds but its durable evidence cannot be posted."""


class ClosureDeclined(ValueError):
    """Raised when a fresh, scoped PO reply of exactly "no" declines closure."""

    def __init__(self, confirmation: "Comment") -> None:
        self.confirmation = confirmation
        super().__init__(
            f"closure declined by {confirmation.author} at {confirmation.created_at}"
        )

@dataclass(frozen=True)
class Issue:
    number: int
    title: str
    state: str
    labels: frozenset[str]
    parent_number: int | None = None
    declared_criteria: tuple[str, ...] = ()


@dataclass(frozen=True)
class CatchAllCandidate:
    """One issue a catch-all search returned; the body lines are read by the filter."""

    number: int
    title: str
    state: str
    body: str


@dataclass(frozen=True)
class CatchAllRead:
    """The search result and whether it is complete (not truncated or partial)."""

    issues: tuple[CatchAllCandidate, ...]
    complete: bool


@dataclass(frozen=True)
class CatchAllIssue:
    number: int
    title: str
    origin: str


@dataclass(frozen=True)
class PullRequest:
    number: int
    merged: bool
    merge_commit: str | None


@dataclass(frozen=True)
class EvidenceRow:
    criterion: str
    result: str
    evidence: tuple[str, ...]
    po_steps: tuple[str, ...] = ()


@dataclass(frozen=True)
class SpecCriterion:
    id: str
    text: str
    verified_by: str

    @property
    def label(self) -> str:
        """The criterion as an evidence row names it: id and spec wording."""

        return f"{self.id}: {self.text}"

    @property
    def po_may_check(self) -> bool:
        return bool(_THE_PO.search(self.verified_by))


@dataclass(frozen=True)
class Spec:
    path: str
    goal: str
    criteria: tuple[SpecCriterion, ...]

    @property
    def declared_criteria(self) -> tuple[str, ...]:
        return tuple(criterion.label for criterion in self.criteria)


@dataclass(frozen=True)
class CheckResult:
    command: str
    outcome: str
    detail: str = ""


@dataclass(frozen=True)
class CiRun:
    """One attempt of the CI ``pytest`` check run for a commit."""

    sha: str
    status: str  # queued, in_progress or completed
    conclusion: str | None
    url: str
    attempt: int = 1
    run_id: int = 1  # workflow run id; grows with run creation, attempts count per run


@dataclass(frozen=True)
class Comment:
    author: str
    body: str
    created_at: str
    url: str
    edited: bool = False


@dataclass(frozen=True)
class TechnicalSummary:
    issue_number: int
    target_type: str
    main_sha: str
    created_at: str
    url: str
    checks: tuple[str, ...] = ()
    po_check_criteria: tuple[str, ...] = ()
    catch_all_issues: tuple[int, ...] = ()
    spec_path: str | None = None
    lesson_proposals: int = 0


@dataclass(frozen=True)
class LessonProposal:
    """A lesson proposed at closure, in the lesson file format of docs/lessons/README.md."""

    title: str
    tags: tuple[str, ...]
    epic: int
    source: str  # the fact row and child issue the proposal comes from
    lesson: str
    why: str
    how_to_apply: str

    @property
    def block(self) -> str:
        """The lesson file text, its title one level below the section heading."""

        return "\n".join(
            (
                f"#### {self.title}",
                "",
                f"Tags: {', '.join(self.tags)}",
                f"Seen in: #{self.epic}",
                f"Source: {self.source}",
                "",
                "##### Lesson",
                "",
                self.lesson,
                "",
                "##### Why",
                "",
                self.why,
                "",
                "##### How to apply",
                "",
                self.how_to_apply,
            )
        )


@dataclass(frozen=True)
class ClosureResult:
    action: str
    target: Issue
    main_sha: str
    summary_url: str
    confirmation_url: str
    evidence_url: str | None


@dataclass(frozen=True)
class InventoryItem:
    issue: Issue
    merged_prs: tuple[PullRequest, ...]


@dataclass(frozen=True)
class VerificationResult:
    target: Issue
    target_type: str
    main_sha: str
    inventory: tuple[InventoryItem, ...]
    evidence: tuple[EvidenceRow, ...]
    checks: tuple[CheckResult, ...]
    existing_summary_url: str | None = None
    spec: Spec | None = None
    catch_all_issues: tuple[CatchAllIssue, ...] | None = None  # Epic targets only

    @property
    def catch_all_section(self) -> str | None:
        """The summary section listing catch-all issues (Epic only)."""

        if self.catch_all_issues is None:
            return None
        if not self.catch_all_issues:
            return f"{CATCH_ALL_HEADING}\nnone"
        rows = (
            f"| #{issue.number} | {issue.title} | {issue.origin} | {CATCH_ALL_CHOICE} |"
            for issue in self.catch_all_issues
        )
        return "\n".join(
            (
                CATCH_ALL_HEADING,
                "| Issue | Title | Origin | PO choice |",
                "|---|---|---|---|",
                *rows,
            )
        )

    @property
    def post_mortem_section(self) -> str:
        """The exact stdout of the post-mortem check under its heading."""

        command = post_mortem_check_command(self.target.number)
        facts = next(check.detail for check in self.checks if check.command == command)
        return f"{POST_MORTEM_HEADING}\n{facts}"

    @property
    def should_post_summary(self) -> bool:
        return self.existing_summary_url is None

    @property
    def spec_line(self) -> str | None:
        """The summary header line naming the criteria source (Epics only)."""

        if self.target_type != "type:epic":
            return None
        if self.spec is None:
            return f"- {NO_SPEC_LINE}"
        return f"- Spec: {self.spec.path} @ {self.main_sha}"

    @property
    def po_check_criteria(self) -> tuple[str, ...]:
        return tuple(row.criterion for row in self.evidence if row.result == PO_CHECK)


class GitHubEvidence(Protocol):
    def repository_name(self) -> str: ...

    def issue(self, number: int) -> Issue: ...

    def native_children(self, number: int) -> Sequence[Issue]: ...

    def metadata_children(self, number: int) -> Sequence[Issue]: ...

    def linked_pull_requests(self, issue_number: int) -> Sequence[PullRequest]: ...

    def main_sha(self) -> str: ...

    def catch_all_issues(self, epic: int) -> CatchAllRead:
        """Return the open issues that may be catch-all issues found under ``epic``.

        Raise if the read fails; report ``complete=False`` for a partial search.
        """
        ...

    def summary_urls(self, marker: str) -> Sequence[str]: ...

    def ci_pytest_runs(self, sha: str) -> Sequence[CiRun]:
        """Return every CI ``pytest`` run attempt for ``sha``; raise if unreadable."""
        ...


class LocalEvidence(Protocol):
    def head_sha(self) -> str: ...

    def epic_spec(self, number: int) -> Spec | None:
        """Return the Epic's merged spec from the checkout, or ``None`` if absent.

        Raise ``VerificationBlocked`` for several matches or an unusable spec;
        ``read_epic_spec`` implements the rules.
        """
        ...

    def evidence_rows(self, target: Issue) -> Sequence[EvidenceRow]: ...

    def check_results(self) -> Sequence[CheckResult]: ...


class GitHubClosure(Protocol):
    """Fresh GitHub state and the two permitted continuation mutations."""

    def repository_name(self) -> str: ...

    def issue(self, number: int) -> Issue: ...

    def main_sha(self) -> str: ...

    def technical_summaries(self, number: int) -> Sequence[TechnicalSummary]: ...

    def comments(self, number: int) -> Sequence[Comment]: ...

    def child_features(self, number: int) -> Sequence[Issue]: ...

    def closing_evidence_urls(self, marker: str) -> Sequence[str]: ...

    def close_issue(self, number: int) -> None: ...

    def post_closing_evidence(self, number: int, body: str) -> str: ...


def post_mortem_check_command(number: int) -> str:
    return f"scripts/hpw post-mortem closure --issue {number} --repo {REPOSITORY}"
