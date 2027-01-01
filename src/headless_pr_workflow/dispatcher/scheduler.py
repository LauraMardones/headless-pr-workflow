"""Scheduler rule: ``hpw dispatcher scheduler next`` (issue #473, ADR-010, ADR-014)."""

# Chooses the dispatcher's next new-work action from the facts of ``hpw dispatcher
# facts read``: which Epic, Feature or story to refine, or which ready story to
# start implementing (steps 2 to 6 of #460 → "Order of actions in a run"; step 1,
# work in flight, stays with the dispatcher), and ahead of them which unsorted
# catch-all issue to sort (issue #999). ``choose_next`` is pure: it gets no
# gateway and writes nothing. ``next_action`` reads the facts with ``read_facts``
# unless they are given.
#
# Result words and exit codes: ``sort``, ``refine`` and ``implement`` (0), ``idle`` (1:
# nothing to do), ``unreadable`` (3: the facts or the limits cannot be used).

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from ..catch_all import CATCH_ALL_EPIC, CATCH_ALL_FEATURE
from ..review_policy import CODEX_EXECUTOR_LABEL
from .admission import overlapping_paths, wip_reached
from .facts import STORY_TYPES, read_facts
from .gateway import Gateway
from .write import EXIT_NO, EXIT_OK, EXIT_UNREADABLE, Result, log

BLOCK = "scheduler"
OPERATION = "next"

LIMIT_NAMES = ("WIP_LIMIT_IMPLEMENTATION", "READY_BUFFER_MIN", "READY_BUFFER_MAX")

_EXIT_BY_RESULT = {"sort": EXIT_OK, "refine": EXIT_OK, "implement": EXIT_OK, "idle": EXIT_NO, "unreadable": EXIT_UNREADABLE}
_PRIO = re.compile(r"^prio:P(\d+)$")
_PREFIX = re.compile(r"^F(\d+)$")
_NO_RANK = 1_000_000


class InvalidLimits(Exception):
    """``str(exc)`` names each variable that cannot be used and its value; ``problems`` lists them one by one."""

    def __init__(self, *problems: str) -> None:
        super().__init__("; ".join(problems))
        self.problems = list(problems)


@dataclass(frozen=True)
class Limits:
    wip: int
    buffer_min: int
    buffer_max: int

    def to_dict(self) -> dict[str, int]:
        return {"WIP_LIMIT_IMPLEMENTATION": self.wip, "READY_BUFFER_MIN": self.buffer_min,
                "READY_BUFFER_MAX": self.buffer_max}  # fmt: skip


def load_limits(env: Mapping[str, str]) -> Limits:
    """The three limits, checked by the rules of ``load_limits`` in scripts/lib/limits.sh."""

    problems: list[str] = []
    values: dict[str, int] = {}
    for name in LIMIT_NAMES:
        raw = env.get(name)
        if not raw:
            shown = "unset" if raw is None else '""'
            problems.append(f"{name} is not set or is empty (value: {shown})")
        elif not re.fullmatch(r"[0-9]+", raw):
            problems.append(f'{name} is not a whole number (value: "{raw}")')
        elif name == "WIP_LIMIT_IMPLEMENTATION" and int(raw) < 1:
            problems.append(f'{name} must be 1 or more (value: "{raw}")')
        else:
            values[name] = int(raw)
    if problems:
        raise InvalidLimits(*problems)
    if values["READY_BUFFER_MIN"] > values["READY_BUFFER_MAX"]:
        raise InvalidLimits(f"READY_BUFFER_MIN ({values['READY_BUFFER_MIN']}) is greater than "
                            f"READY_BUFFER_MAX ({values['READY_BUFFER_MAX']})")  # fmt: skip
    return Limits(values["WIP_LIMIT_IMPLEMENTATION"], values["READY_BUFFER_MIN"], values["READY_BUFFER_MAX"])


@dataclass
class Decision:
    action: dict[str, Any] | None
    skipped: list[dict[str, Any]] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def result(self) -> str:
        return self.action["kind"] if self.action else "idle"


@dataclass
class SchedulerResult(Result):
    @property
    def exit_code(self) -> int:
        return _EXIT_BY_RESULT.get(self.result, EXIT_NO)


class _Candidate:
    def __init__(self, entry: dict[str, Any], kind: str, epic: int, step: int, group: int, reason: str,
                 key: tuple) -> None:  # fmt: skip
        self.entry, self.kind, self.epic, self.step, self.group, self.reason, self.key = (
            entry, kind, epic, step, group, reason, key)  # fmt: skip

    def action(self) -> dict[str, Any]:
        return {"kind": self.kind, "issue": self.entry["number"], "type": self.entry["type"], "epic": self.epic,
                "step": self.step, "reason": self.reason}  # fmt: skip


def _prio_rank(label: Any) -> int:
    found = _PRIO.match(str(label or ""))
    return int(found.group(1)) if found else _NO_RANK


def _prefix_rank(prefix: Any) -> int:
    found = _PREFIX.match(str(prefix or "").upper())
    return int(found.group(1)) if found else _NO_RANK


def spec_record_gate(entry: Mapping[str, Any]) -> str | None:
    """Why no session may start for an issue of the facts (``stale_spec_gate``, #473 step 2), or ``None``.

    The first ``unreadable: <step>`` reason when its facts could not be read, else ``stale-record`` when its spec
    record is older than its Epic's current spec commit; such a story is refined, never implemented, until it is
    re-refined. ``choose_next`` applies it to new work, ``in_flight.resume_gate`` to the resume pass (#773).
    """

    unreadable = next((str(r) for r in entry.get("reasons") or [] if str(r).startswith("unreadable:")), None)
    return unreadable or ("stale-record" if entry.get("stale") else None)


def refine_after_unblock_gate(entry: Mapping[str, Any]) -> str | None:
    """Whether an issue of the facts is due a refinement after the PO's ``/unblock`` (``refine_after_unblock``, #824).

    ``unblocked`` when its decision blocker is answered and its latest refinement is older than the ``/unblock``
    (``summary-before-unblock``); ``waiting`` when the refinement after it has not passed (``no-passing-summary``),
    also while it waits for a spec merge; ``None`` otherwise, also for an entry that ``facts read`` counts as refined
    (spec #519's exemption). Reads only ``refined``, ``reasons`` and ``decision_blocker.state`` and compares no times:
    ``choose_next`` refines such a story in flight at step 2, ``in_flight.resume_gate`` stops its fix round, conflict
    round, ``/review`` and ``/merge`` until the refinement passes.
    """

    if entry.get("refined") or (entry.get("decision_blocker") or {}).get("state") != "unblocked":
        return None
    reasons = {str(r) for r in entry.get("reasons") or []}
    if "summary-before-unblock" in reasons:
        return "unblocked"
    return "waiting" if "no-passing-summary" in reasons else None


def _refine_gate(entry: dict[str, Any], spec: dict[str, Any]) -> str | None:
    """``unblocked`` for a resume, a skip reason, or ``None`` when the rule may refine the issue."""

    refinement = entry.get("refinement") or {}
    blocker = entry.get("decision_blocker") or {}
    if blocker.get("state") == "open":
        return "open-decision-blocker"
    summary_at = str(refinement.get("created_at") or "")
    unblocked_at = str(blocker.get("unblocked_at") or "") if blocker.get("state") == "unblocked" else ""
    if unblocked_at and summary_at <= unblocked_at:
        return "unblocked"
    # The spec the summary waits for, whichever Epic owns it, lifts the gate once it merged after the summary (#872).
    waited_merged_at = str((refinement.get("waits_for_spec") or {}).get("merged_at") or "")
    if (summary_at and refinement.get("refine_check") != "pass" and summary_at > str(spec.get("committed_at") or "")
            and summary_at > unblocked_at and summary_at > waited_merged_at):  # fmt: skip
        return "last-refinement-failed"
    return None


def home_epic_hold(entry: Mapping[str, Any], epics: Mapping[int, Mapping[str, Any]]) -> str | None:
    """``home-epic-not-refined #<e>`` for a catch-all issue whose waited-for spec of Epic ``<e>`` has merged while
    ``<e>`` is absent from the facts or its record is not ``current`` (issue #1010), else ``None``.

    The resume of an answered home blocker moves the issue to a Feature of ``<e>``, which exists only once ``<e>``
    is refined; the hold reads facts only and starts no session.
    """

    if entry.get("feature") != CATCH_ALL_FEATURE:
        return None
    waits = (entry.get("refinement") or {}).get("waits_for_spec") or {}
    home = waits.get("spec_epic")
    if waits.get("state") != "merged" or not isinstance(home, int) or home == CATCH_ALL_EPIC:
        return None
    if ((epics.get(home) or {}).get("record") or {}).get("state") == "current":
        return None
    return f"home-epic-not-refined #{home}"


def _stories_left_to_refine(issues: Mapping[int, dict[str, Any]], epics: Mapping[int, dict[str, Any]],
                            stories: Sequence[dict[str, Any]], active: set[int]) -> list[int]:  # fmt: skip
    """Numbers of the stories an earlier Feature breakdown left to refine, lowest first (just-in-time breakdown).

    An unreadable story counts unless its Epic is known to have no merged spec or no ``current`` record.
    """

    left: list[int] = []
    for story in stories:
        number = story["number"]
        epic = epics.get(story.get("epic")) if isinstance(story.get("epic"), int) else None
        excluded = epic is not None and ((epic.get("spec") or {}).get("state") != "merged"
                                         or (epic.get("record") or {}).get("state") != "current")  # fmt: skip
        if excluded:
            continue
        if any(str(r).startswith("unreadable:") for r in story.get("reasons") or []):
            left.append(number)
            continue
        feature = issues.get(story.get("feature") or 0) or {}
        if (epic is None or not feature.get("refined") or feature.get("stale")
                or (story.get("refined") and not story.get("stale")) or number in active):  # fmt: skip
            continue
        if (_refine_gate(story, epic.get("spec") or {}) in ("open-decision-blocker", "last-refinement-failed")
                or home_epic_hold(story, epics)):  # fmt: skip
            continue
        left.append(number)
    return sorted(left)


def choose_next(facts: Mapping[str, Any], *, in_implementation: Sequence[int], limits: Limits,
                exclude: Sequence[int] = (), in_flight: Sequence[int] = (), executor: str = "claude") -> Decision:  # fmt: skip
    """The next action from the facts (the ``read`` output of ``hpw dispatcher facts read``). No GitHub call.

    ``executor="claude"`` (the Actions scheduler) never refines an ``executor:codex`` story, task or bug: the local
    Codex worker refines it (issue #535). ``executor="codex"`` returns only the refinement and the implementation
    start of such stories, in the same order (``codex_queue``, issue #712).
    """

    implementing = set(in_implementation)  # counts for the WIP limit and the file overlap
    active = implementing | set(in_flight)  # work in flight: never started, refined when stale or answered (#824)
    epics = {int(e["number"]): e for e in facts.get("epics") or []}
    issues = {int(i["number"]): i for i in facts.get("issues") or []}
    stories = [i for i in issues.values() if i.get("type") in STORY_TYPES]
    skipped: dict[int, str] = {}
    notes: list[str] = []
    candidates: list[_Candidate] = []

    def skip(number: int, reason: str) -> None:
        skipped.setdefault(number, reason)

    def epic_key(epic: dict[str, Any]) -> tuple:
        spec = epic.get("spec") or {}
        merged = spec.get("state") == "merged"
        return _prio_rank(epic.get("prio")), (0, str(spec.get("committed_at") or "")) if merged else (1, "")

    def key(entry: dict[str, Any], epic: dict[str, Any] | None) -> tuple:
        if entry.get("type") == "feature":
            prefix = entry.get("criterion_prefix")
        else:
            prefix = (issues.get(entry.get("feature") or 0) or {}).get("criterion_prefix")
        outer = epic_key(epic) if epic else (_NO_RANK, (1, ""))
        return (*outer, _prio_rank(entry.get("prio")), _prefix_rank(prefix), int(entry["number"]))

    def add(entry: dict[str, Any], kind: str, epic: int, step: int, group: int, reason: str, sort_key: tuple) -> None:
        candidates.append(_Candidate(entry, kind, epic, step, group, reason, sort_key))

    # ── Catch-all sort: after step 1, before step 2 (issue #999) ─────────────
    # Held only by unreadable facts, --exclude (below) and an open Blocked Declaration of another type; not by the
    # ready buffer, the WIP limit, the Epic or Feature order or the executor: label. Never a step-6 candidate.
    # A waiting weekly row with a newer counting comment (``urgency_recheck``, #1173) is sorted again for urgency, after
    # the unsorted issues and under the same holds; not by ``open-decision-blocker``.
    unsorted = {n for n, i in issues.items() if i.get("type") in STORY_TYPES and i.get("unsorted") is True}
    recheck = {n for n, i in issues.items() if i.get("type") in STORY_TYPES and i.get("urgency_recheck") and n not in unsorted}
    for number in sorted(unsorted | recheck):
        entry = issues[number]
        held = spec_record_gate(entry)
        if held and held.startswith("unreadable:"):
            skip(number, held)
        elif any((entry.get(name) or {}).get("state") == "open" for name in ("dependency_blocker", "other_blocker")):
            skip(number, "sort-held: open blocker")
        elif number in recheck:
            add(entry, "sort", entry.get("epic"), 1, 1, "urgency-recheck", (number,))
        else:
            add(entry, "sort", entry.get("epic"), 1, 0, "unsorted", (number,))

    # ── Epics: steps 2 and 3 ─────────────────────────────────────────────────
    ready_epics: set[int] = set()  # Epics whose Features and stories may be refined
    for number, epic in sorted(epics.items()):
        spec = epic.get("spec") or {}
        if spec.get("state") != "merged":
            skip(number, f"no-merged-spec: {spec.get('reason')}")
            continue
        record = epic.get("record") or {}
        if record.get("state") == "unreadable":
            skip(number, str(record.get("reason") or "unreadable: record"))
            continue
        if record.get("state") == "current":
            ready_epics.add(number)
        if epic.get("refinement") is None or epic.get("decision_blocker") is None:
            skip(number, "unreadable: comments")
            continue
        entry = {**epic, "type": "epic"}
        gate = _refine_gate(entry, spec)
        if gate == "unblocked":
            add(entry, "refine", number, 2, 3, "unblocked", key(entry, epic))
        elif record.get("state") == "current":
            continue
        elif gate:
            skip(number, gate)
        elif record.get("state") in ("stale", "invalid"):
            add(entry, "refine", number, 2, 0, "scope-change", key(entry, epic))
        elif record.get("state") == "missing":
            add(entry, "refine", number, 3, 0, "new-spec", key(entry, epic))

    # ── Features and stories: refinement at steps 2, 4 and 6 ─────────────────
    ready = sum(1 for s in stories if s.get("ready") and s["number"] not in active)
    waiting_stories = sorted(s["number"] for s in stories
                             if s.get("refined") and not s.get("ready") and s["number"] not in active)  # fmt: skip
    waiting = len(waiting_stories)
    buffer_open = ready < limits.buffer_min and ready + waiting < limits.buffer_max

    left_to_refine = _stories_left_to_refine(issues, epics, stories, active)

    # Issue #703 (spec #306, E4): an open hard dependency of a waiting story is refined even when the buffer is
    # full, so a waiting story never waits for good. Each maps to the lowest waiting story that names it; a refined
    # dependency that waits is itself a waiting story, so the rule repeats through it.
    dependency_of: dict[int, int] = {}
    for waiting_number in waiting_stories:
        for item in (issues[waiting_number].get("dependencies") or {}).get("items") or []:
            dep = item.get("number")
            if item.get("state") == "open" and isinstance(dep, int) and (issues.get(dep) or {}).get("type") in STORY_TYPES:
                dependency_of.setdefault(dep, waiting_number)
    feature_dependency_of: dict[int, int] = {}  # an unrefined Feature that holds such a dependency
    for dep, waiting_number in dependency_of.items():
        holder = issues[dep].get("feature")
        if isinstance(holder, int) and not issues[dep].get("refined") and dep not in active:
            feature_dependency_of[holder] = min(feature_dependency_of.get(holder, waiting_number), waiting_number)

    for number, entry in sorted(issues.items()):
        if number in unsorted or number in recheck:
            continue  # the sort step's
        kind = entry.get("type")
        held = spec_record_gate(entry)
        if held and held.startswith("unreadable:"):
            skip(number, held)
            continue
        epic_number = entry.get("epic")
        epic = epics.get(epic_number) if isinstance(epic_number, int) else None
        if epic is None:
            continue  # no-parent or parent-not-open-epic: nothing to schedule
        if entry.get("refined") or (epic.get("spec") or {}).get("state") != "merged":
            continue  # nothing to refine, or listed once under its Epic
        after_unblock = refine_after_unblock_gate(entry) if number in active else None
        if number in active and not entry.get("stale") and not after_unblock:
            continue  # in flight: only a stale record or an answer after it is refined here; the rest is step 1
        if epic_number not in ready_epics:
            skip(number, "epic-not-refined")
            continue
        if kind in STORY_TYPES:
            feature_number = entry.get("feature")
            if not feature_number:
                skip(number, "no-feature")
                continue
            feature = issues.get(feature_number) or {}
            if not feature.get("refined") or feature.get("stale"):
                skip(number, f"feature-not-refined #{feature_number}")
                continue
        sort_key = key(entry, epic)
        gate = _refine_gate(entry, epic.get("spec") or {})
        if gate not in ("open-decision-blocker", "last-refinement-failed"):
            gate = home_epic_hold(entry, epics) or gate
        if number in active:
            if gate in ("open-decision-blocker", "last-refinement-failed") or str(gate).startswith("home-epic-"):
                skip(number, gate)
            elif entry.get("stale"):
                add(entry, "refine", epic_number, 2, 2, "stale-record", sort_key)
            else:  # the refinement after the /unblock, or again once the spec it waited for merged (#824)
                add(entry, "refine", epic_number, 2, 3, "unblocked" if after_unblock == "unblocked" else "spec-merged",
                    sort_key)  # fmt: skip
        elif gate == "unblocked":
            add(entry, "refine", epic_number, 2, 3, "unblocked", sort_key)
        elif gate:
            skip(number, gate)
        elif kind == "feature":
            if entry.get("stale"):
                add(entry, "refine", epic_number, 2, 1, "stale-record", sort_key)
            elif (not buffer_open or left_to_refine) and number in feature_dependency_of:
                add(entry, "refine", epic_number, 4, 0, f"dependency-of-waiting #{feature_dependency_of[number]}",
                    sort_key)  # fmt: skip
            elif not buffer_open:
                skip(number, "buffer-full")
            elif left_to_refine:
                skip(number, f"stories-left-to-refine #{left_to_refine[0]}")
            else:
                add(entry, "refine", epic_number, 4, 0, "not-refined", sort_key)
        elif not buffer_open and number not in dependency_of:
            skip(number, "buffer-full")
        else:
            exception = None if buffer_open else f"dependency-of-waiting #{dependency_of[number]}"
            if entry.get("stale"):
                add(entry, "refine", epic_number, 6, 0, exception or "stale-record", sort_key)
            else:
                add(entry, "refine", epic_number, 6, 1, exception or "not-refined", sort_key)

    # ── Implementation start: step 5 ─────────────────────────────────────────
    starts = [s for s in stories if s.get("ready") and spec_record_gate(s) is None and s["number"] not in active]
    if starts and wip_reached(len(implementing), limits.wip):
        for entry in starts:
            skip(entry["number"], "wip-limit")
    elif starts:
        running = sorted(implementing)

        def note(number: int) -> None:
            if f"files-affected-missing #{number}" not in notes:
                notes.append(f"files-affected-missing #{number}")

        for entry in sorted(starts, key=lambda s: key(s, epics.get(s.get("epic")))):
            mine = entry.get("files_affected")
            if mine is None:
                note(entry["number"])
            overlap = None
            for other in running:
                theirs = (issues.get(other) or {}).get("files_affected")
                if theirs is None:
                    note(other)
                    continue
                if mine is None or overlap:
                    continue
                paths = overlapping_paths(mine, theirs)
                if paths:
                    overlap = f"file-overlap #{other} {paths[0]}"
            if overlap:
                skip(entry["number"], overlap)
            else:
                add(entry, "implement", entry.get("epic"), 5, 0, "ready",
                    key(entry, epics.get(entry.get("epic"))))  # fmt: skip

    # Issues the caller already started or skipped in this run (issue #474): never
    # chosen, and not work in flight, so they do not count for the WIP limit.
    def codex_story(c: _Candidate) -> bool:
        return c.entry.get("type") in STORY_TYPES and c.entry.get("executor") == CODEX_EXECUTOR_LABEL

    # A story with more than one executor: label is picked by neither runner; the skip reason reports it (#712).
    conflicting = {c.entry["number"]: c.entry["executor"] for c in candidates if c.kind != "sort"
                   and c.entry.get("type") in STORY_TYPES and " " in str(c.entry.get("executor") or "")}  # fmt: skip
    for number, labels in conflicting.items():
        skip(number, f"conflicting-executor-labels {labels}")
    candidates = [c for c in candidates if c.entry["number"] not in conflicting]
    if executor == "codex":
        candidates = [c for c in candidates if c.kind in ("refine", "implement") and codex_story(c)]
    else:
        for c in candidates:
            if c.kind == "refine" and codex_story(c):
                skip(c.entry["number"], "codex-assigned")
        candidates = [c for c in candidates if not (c.kind == "refine" and codex_story(c))]
    unavailable = set(exclude)
    for c in candidates:
        if c.entry["number"] in unavailable:
            skip(c.entry["number"], "excluded")
    candidates = [c for c in candidates if c.entry["number"] not in unavailable]
    chosen = min(candidates, key=lambda c: (c.step, c.group, c.key), default=None)
    return Decision(
        action=chosen.action() if chosen else None,
        skipped=[{"issue": n, "reason": r} for n, r in sorted(skipped.items())],
        notes=notes,
        counts={"ready": ready, "waiting": waiting, "in_implementation": len(implementing)},
    )


def codex_refine_due(facts: Mapping[str, Any], *, in_implementation: Sequence[int], limits: Limits,
                     in_flight: Sequence[int] = ()) -> list[int]:  # fmt: skip
    """The ``executor:codex`` stories, tasks and bugs due for story refinement, in the scheduler's order (issue #535)."""

    return [int(a["issue"]) for a in codex_queue(facts, in_implementation=in_implementation, limits=limits,
                                                 in_flight=in_flight) if a["kind"] == "refine"]  # fmt: skip


def codex_queue(facts: Mapping[str, Any], *, in_implementation: Sequence[int], limits: Limits,
                in_flight: Sequence[int] = ()) -> list[dict[str, Any]]:  # fmt: skip
    """The Codex worker's new work: each ``choose_next`` action for an ``executor:codex`` story, task or bug, in the
    scheduler's order (issue #712). The worker claims the first of them it may claim; no other order exists."""

    actions: list[dict[str, Any]] = []
    while True:
        action = choose_next(facts, in_implementation=in_implementation, limits=limits,
                             exclude=[a["issue"] for a in actions], in_flight=in_flight, executor="codex").action
        if not action:
            return actions
        actions.append(action)


def _unreadable(error: str, limits: Limits | None) -> SchedulerResult:
    log(f"[SCHEDULER] unreadable: {error}")
    return SchedulerResult(OPERATION, "unreadable", error=error, block=BLOCK, fields={
        "action": None, "skipped": [], "notes": [], "counts": None,
        "limits": limits.to_dict() if limits else None})  # fmt: skip


def _usable(facts: Any) -> str | None:
    if not isinstance(facts, dict):
        return "the facts are not a JSON object"
    if facts.get("result") != "read":
        return f"the facts result is {facts.get('result')!r}, not 'read'" + (
            f": {facts['error']}" if facts.get("error") else "")  # fmt: skip
    for name in ("epics", "issues"):
        items = facts.get(name)
        if not isinstance(items, list) or not all(isinstance(i, dict) and isinstance(i.get("number"), int)
                                                  for i in items):  # fmt: skip
            return f"the facts have no usable {name} list"
    return None


def next_action(gateway: Gateway | None, repo: str, *, in_implementation: Sequence[int], exclude: Sequence[int] = (),
                env: Mapping[str, str] | None = None, facts: Mapping[str, Any] | None = None,
                in_flight: Sequence[int] = ()) -> Result:  # fmt: skip
    """Load the limits, read the facts (unless given) and print-ready the decision."""

    env = os.environ if env is None else env
    try:
        limits = load_limits(env)
    except InvalidLimits as exc:
        return _unreadable(f"limits: {exc}", None)
    if facts is None:
        if gateway is None:
            return _unreadable("facts: no gateway and no facts", limits)
        facts = read_facts(gateway, repo, env=env).to_dict()
    problem = _usable(facts)
    if problem:
        return _unreadable(f"facts: {problem}", limits)
    decision = choose_next(facts, in_implementation=in_implementation, limits=limits, exclude=exclude,
                           in_flight=in_flight)
    action = decision.action
    if action:
        log(f"[SCHEDULER] {action['kind']} #{action['issue']} step={action['step']} reason={action['reason']}")
    else:
        log("[SCHEDULER] idle")
    for entry in decision.skipped:
        log(f"[SCHEDULER] skip #{entry['issue']} {entry['reason']}")
    for text in decision.notes:
        log(f"[SCHEDULER] note {text}")
    return SchedulerResult(OPERATION, decision.result, block=BLOCK, fields={
        "action": action, "skipped": decision.skipped, "notes": decision.notes, "counts": decision.counts,
        "limits": limits.to_dict()})  # fmt: skip
