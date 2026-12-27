"""Claim state of the local Codex worker (#528): constants, config, result types, markers and ``derive_state``.

Parses the ``codex-*`` marker records and turns one issue's markers into its attempt and lease state.
Imports no other ``codex_worker*`` module; ``codex_worker`` re-exports every name.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping

from .write import EXIT_NO, EXIT_OK, EXIT_UNREADABLE, Result

BLOCK = "codex-worker"

# Work in flight the worker continues: a card that shows In implementation and has this account's claims or an open
# linked PR (#712). The card may hold an item back; it never starts new work (ADR-010).
CONTINUE_STATUS = "In implementation"
REVIEW_STATUS = "In review"  # a fix round on the handed-off head (#894)
COMMANDS = ("refine", "implement")
COMMAND_FILES = {"refine": ".claude/commands/refine.md", "implement": ".claude/commands/implement.md"}
API_KEY_NAMES = ("OPENAI_API_KEY", "CODEX_API_KEY")

DEFAULT_LEASE_MINUTES = 240
DEFAULT_RETRY_MINUTES = 60
DEFAULT_FIX_ROUND_MAX = 3  # the default of CODEX_FIX_ROUND_MAX in scripts/dispatcher-invoke.sh
TRUSTED_ASSOCIATIONS = ("OWNER", "MEMBER", "COLLABORATOR")
ELIGIBILITY_TIMEOUT = 60

_EXIT_BY_RESULT = {
    "claimed": EXIT_OK, "continued": EXIT_OK, "written": EXIT_OK, "already": EXIT_OK, "read": EXIT_OK,
    "dry-run": EXIT_OK, "unreadable": EXIT_UNREADABLE,
}  # fmt: skip
_MARK = re.compile(r"<!-- hpw:dispatcher action=codex-(claim|progress|renew|end|wait) ([^<>]*?) -->")
_WORD = re.compile(r"^[A-Za-z0-9_.-]+$")
_FULL_SHA = re.compile(r"^[0-9a-f]{40}$")
_SUMMARY_COMMAND = re.compile(r"^Command:\s*review\s*$", re.MULTILINE)
_SUMMARY_BLOCKERS = re.compile(r"^Blockers:\s*(.*?)\s*$", re.MULTILINE)
_SUMMARY_NEXT = re.compile(r"^Next:\s*implementation\s*$", re.MULTILINE)


class Reason(str):
    """A refusal's reason word, with the hook's optional one-line ``detail`` for the ``codex-wait`` text."""

    detail: str = ""


Eligibility = Callable[[str, int, str], "tuple[bool, str]"]
# The scheduler's new work for executor:codex stories, in its order (#712): ``scheduler.codex_queue`` actions, after
# a ``hold`` entry for each story ``in_flight.resume_gate`` stops (#1071); raises GatewayError.
NewWork = Callable[[], "list[dict[str, Any]]"]


@dataclass
class WorkerResult(Result):
    block: str = BLOCK

    @property
    def exit_code(self) -> int:
        return _EXIT_BY_RESULT.get(self.result, EXIT_NO)


class InvalidConfig(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    lease: timedelta = timedelta(minutes=DEFAULT_LEASE_MINUTES)
    retry: timedelta = timedelta(minutes=DEFAULT_RETRY_MINUTES)
    fix_round_max: int = DEFAULT_FIX_ROUND_MAX

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Config":
        env = os.environ if env is None else env
        values = {}
        for name, default, unit in (("CODEX_WORKER_LEASE_MINUTES", DEFAULT_LEASE_MINUTES, "a whole number of minutes"),
                                    ("CODEX_WORKER_RETRY_MINUTES", DEFAULT_RETRY_MINUTES, "a whole number of minutes"),
                                    ("CODEX_FIX_ROUND_MAX", DEFAULT_FIX_ROUND_MAX, "a whole number")):  # fmt: skip
            raw = (env.get(name) or "").strip()
            if raw and not re.fullmatch(r"[1-9][0-9]*", raw):
                raise InvalidConfig(f"{name} must be {unit}, 1 or more (value: {raw!r})")
            values[name] = int(raw) if raw else default
        return cls(lease=timedelta(minutes=values["CODEX_WORKER_LEASE_MINUTES"]),
                   retry=timedelta(minutes=values["CODEX_WORKER_RETRY_MINUTES"]),
                   fix_round_max=values["CODEX_FIX_ROUND_MAX"])  # fmt: skip


# ── markers ───────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Mark:
    action: str
    fields: dict[str, str]
    order: tuple[int, str]
    created_at: str
    body: str

    def get(self, key: str) -> str | None:
        value = self.fields.get(key)
        return None if value in (None, "-") else value


def parse_marks(own: list[dict[str, Any]]) -> list[Mark]:
    """The worker's markers in the own comments ``own``, oldest first; a token that is not ``key=value`` is kept as ``_malformed``."""

    marks = []
    for comment in own:
        body = str(comment.get("body") or "")
        for found in _MARK.finditer(body):
            fields: dict[str, str] = {}
            for token in found.group(2).split():
                key, sep, value = token.partition("=")
                fields[key if sep else "_malformed"] = value if sep else token
            try:
                cid = int(comment.get("id") or 0)
            except (TypeError, ValueError):
                cid = 0
            created = str(comment.get("created_at") or "")
            marks.append(Mark(found.group(1), fields, (cid, created), created, body))
    return sorted(marks, key=lambda m: m.order)


def branch_prefix(issue: int) -> str:
    """The branch name prefix of a Codex story (docs/WORKTREE-MODEL.md → Naming)."""

    return f"codex/issue-{issue}-"


def _time(text: str) -> datetime | None:
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ── state of one issue ────────────────────────────────────────────────────────


@dataclass
class Attempt:
    number: int
    claim: Mark
    progress: list[Mark] = field(default_factory=list)
    renewals: list[Mark] = field(default_factory=list)
    end: Mark | None = None

    def records(self) -> tuple[Mark, ...]:
        """The records that hold the lease: the claim, each progress record and each renewal."""

        return (self.claim, *self.progress, *self.renewals)

    @property
    def run(self) -> str:
        return self.claim.fields["run"]

    @property
    def owner(self) -> str:
        return self.claim.fields["owner"]

    @property
    def command(self) -> str:
        return self.claim.fields["command"]


@dataclass
class IssueState:
    """``state``: ``free`` (a new attempt may be claimed), ``held``, ``expired`` (the lease ran out) or ``conflict``."""

    issue: int
    state: str
    attempt: Attempt | None = None
    reason: str = ""
    recorded: dict[str, str] | None = None
    not_before: datetime | None = None
    done_head: str | None = None
    done_command: str | None = None
    done_fix: str | None = None
    marks: list[Mark] = field(default_factory=list)

    @property
    def next_attempt(self) -> int:
        return (self.attempt.number if self.attempt else 0) + 1

    def to_dict(self) -> dict[str, Any]:
        attempt = self.attempt
        return {"issue": self.issue, "state": self.state, "reason": self.reason or None,
                "attempt": attempt.number if attempt else None, "owner": attempt.owner if attempt else None,
                "run": attempt.run if attempt else None,
                "ended": (attempt.end.fields.get("result") if attempt and attempt.end else None),
                "recorded": self.recorded, "not_before": _iso(self.not_before) if self.not_before else None}  # fmt: skip


def _valid(mark: Mark, issue: int) -> bool:
    if "_malformed" in mark.fields or mark.fields.get("issue") != str(issue):
        return False
    if mark.action == "wait":
        return bool(re.fullmatch(r"[1-9][0-9]*", mark.fields.get("attempt", "")))
    if not re.fullmatch(r"[1-9][0-9]*", mark.fields.get("attempt", "")) or not mark.fields.get("run"):
        return False
    if mark.action == "claim":
        return bool(mark.fields.get("owner")) and mark.fields.get("command") in COMMANDS
    if mark.action == "end":
        return mark.fields.get("result") in ("done", "wait")
    return True


def _end_counts(end: Mark, attempt: Attempt, config: Config) -> bool:
    """Whether ``end`` ends ``attempt``; ``attempt.progress`` holds only the records older than ``end``.

    The owner's own ``finish`` always counts. An interruption (``by=`` the recovering run) counts only when, by
    GitHub's own timestamps, the attempt's newest earlier claim, progress or renewal record is older than the lease: an owner
    record that landed between the recovering run's read and its write renews the lease and voids the interruption.
    """

    if not end.get("by"):
        return True
    ended = _time(end.created_at)
    times = [_time(m.created_at) for m in attempt.records()]
    if ended is None or any(t is None for t in times):
        return False  # a lease that cannot be read is never expired
    return ended - max(t for t in times if t) > config.lease


def derive_state(issue: int, marks: list[Mark], *, now: datetime, config: Config) -> IssueState:
    """The pure claim rule over the own markers of ``issue``."""

    if any(not _valid(m, issue) for m in marks):
        return IssueState(issue, "conflict", reason="malformed-marker", marks=marks)
    winners: dict[int, Attempt] = {}
    for mark in marks:
        if mark.action == "claim":
            number = int(mark.fields["attempt"])
            winners.setdefault(number, Attempt(number, mark))
    for mark in marks:
        if mark.action not in ("progress", "renew", "end"):
            continue
        attempt = winners.get(int(mark.fields["attempt"]))
        if attempt is None or mark.fields["run"] != attempt.run:
            # A run that does not own the attempt recorded work or an end: two writers, so fail closed.
            return IssueState(issue, "conflict", reason="foreign-run", marks=marks)
        if mark.action == "progress":
            attempt.progress.append(mark)
        elif mark.action == "renew":
            attempt.renewals.append(mark)
        elif attempt.end is None and _end_counts(mark, attempt, config):
            attempt.end = mark

    recorded: dict[str, str] | None = None
    for attempt in sorted(winners.values(), key=lambda a: a.number):
        source = attempt.progress[-1] if attempt.progress else attempt.claim
        if source.get("branch") or (recorded is None and source.get("pr")):
            recorded = {k: source.fields.get(k, "-") for k in ("pr", "branch", "head")}
    if not winners:
        return IssueState(issue, "free", recorded=recorded, marks=marks)
    current = winners[max(winners)]
    state = IssueState(issue, "free", attempt=current, recorded=recorded, marks=marks)
    if current.end is not None:
        if current.end.fields["result"] == "done":
            state.done_head = current.end.get("head")
            state.done_command = current.claim.fields.get("command")
            state.done_fix = current.claim.get("fix")
        else:
            until = _time(current.end.get("until") or "")
            ended = _time(current.end.created_at)
            state.not_before = until or ((ended + config.retry) if ended else None)
            if state.not_before is None:
                state.state, state.reason = "held", "unreadable-time"
        return state
    times = [_time(m.created_at) for m in current.records()]
    if any(t is None for t in times):
        state.state, state.reason = "held", "unreadable-time"  # a lease that cannot be read is never expired
    elif now - max(t for t in times if t) > config.lease:
        state.state, state.reason = "expired", "lease-expired"
    else:
        state.state, state.reason = "held", "claimed"
    return state
