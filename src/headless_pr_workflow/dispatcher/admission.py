"""The rules that decide whether and how a story may start (issue #557, Epic #519, ADR-014)."""

# One implementation of each rule, called by the scheduler (``scheduler.choose_next``), the new-work pre-flight of
# ``scripts/dispatcher-invoke.sh`` and the resume pass through ``hpw dispatcher admission``, and by the poll through
# ``scripts/lib/in-flight.sh``. Pure functions: no GitHub call, no clock.
#
# * executable type: ``classify_executable_type`` (the ``type:`` label wins; the native issue type is the fallback);
#   ``issue_type`` gives the type it decides to the facts, the board status and the board writer (issue #1086)
# * executor routing: ``executor_labels`` (every ``executor:`` label, in order; the first one routes, a review-loop
#   story has exactly one)
# * WIP limit and file overlap: ``wip_reached`` and ``overlapping_paths``
# * limits loading: ``scheduler.load_limits`` (the rule lives in the scheduler; ``hpw dispatcher admission limits``
#   is its entry for Bash)
# * review routing: ``review_path`` over ``REVIEW_EXECUTOR_ROUTING`` and ``CODEX_REVIEW_LOOP_ROUTING`` (issue #709);
#   ``hpw dispatcher admission executor`` gives it to the poll, the new-work path and the resume pass

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from .facts import KNOWN_TYPES, STORY_TYPES, files_affected

__all__ = ["CODEX_REVIEW_LOOP_ROUTING", "REVIEW_EXECUTOR_ROUTING", "check_start", "classify_executable_type", "executable_stories",
           "executor_labels", "issue_type", "known_type", "native_type", "overlapping_paths", "review_path", "wip_reached"]


def known_type(labels: Iterable[str]) -> str | None:
    """The first ``type:`` label that names an Epic, Feature, Story, Task or Bug."""

    kinds = [label.split(":", 1)[1] for label in labels if label.startswith("type:")]
    return next((k for k in kinds if k in KNOWN_TYPES), None)


def classify_executable_type(labels: Iterable[str], native: str | None = "") -> tuple[bool, str]:
    """Whether an issue is an executable Story, Task or Bug, and the text that says why.

    The ``type:`` label wins; the native GitHub issue type is only a fallback when there is no ``type:`` label.
    More than one ``type:`` label is a conflict and not executable. The title and the ``executor:`` label are never
    read.
    """

    type_labels = [label for label in labels if label.startswith("type:")]
    if len(type_labels) > 1:
        return False, f"unsupported type: conflicting type labels {' '.join(type_labels)}"
    if type_labels:
        kind = type_labels[0][len("type:"):]
        if kind in STORY_TYPES:
            return True, type_labels[0]
        if kind in ("epic", "feature"):
            return False, f"detected type: {type_labels[0]}"
        return False, f"unsupported type: {type_labels[0]}"
    if native:
        if native.lower() in STORY_TYPES:
            return True, f"native issue type '{native}'"
        return False, f"unsupported type: native issue type '{native}'"
    return False, "type missing: no type: label or native issue type"


def native_type(issue: Mapping[str, Any]) -> str:
    """The name of the native GitHub issue type (``type.name`` of ``GET /issues``), or ``""``."""

    native = issue.get("type")
    return str(native.get("name") or "") if isinstance(native, Mapping) else ""


def issue_type(labels: Iterable[str], native: str | None = "") -> str | None:
    """The type of an issue: ``story``, ``task`` or ``bug`` when ``classify_executable_type`` makes it executable
    (exactly one ``type:`` label, else the native type, in lower case), otherwise ``epic`` or ``feature`` when the
    first known ``type:`` label says so, otherwise ``None`` (issue #1086)."""

    labels = list(labels)
    if classify_executable_type(labels, native)[0]:
        type_labels = [label for label in labels if label.startswith("type:")]
        return type_labels[0][len("type:"):] if type_labels else str(native).lower()
    kind = known_type(labels)
    return kind if kind in ("epic", "feature") else None


def executor_labels(labels: Iterable[str]) -> list[str]:
    """The suffix of every ``executor:`` label, in label order."""

    return [label[len("executor:"):] for label in labels if label.startswith("executor:")]


# The review-path tables (issues #263, #293, #315; ADR-006, ADR-012), looked up by the /implement executor label
# suffix. An executor has a row in exactly one of them (OSS invariant: lookup tables, not branches on a name):
#   REVIEW_EXECUTOR_ROUTING   — a /review session started by the dispatcher on the story's PR, under the executor
#                               named by the value (resume entry for a story in the review step).
#   CODEX_REVIEW_LOOP_ROUTING — no dispatcher session: the story is handed to the Codex review loop (ADR-006), and
#                               the value names the reviewer for the log.
REVIEW_EXECUTOR_ROUTING: dict[str, str] = {
    "codex": "claude-code-opus",
}
CODEX_REVIEW_LOOP_ROUTING: dict[str, str] = {
    "claude-code-haiku": "Codex Cloud",
    "claude-code-sonnet": "Codex Cloud",
    "claude-code-opus": "Codex Cloud",
}


def review_path(executors: Sequence[str]) -> dict[str, str]:
    """The review path of a story with these ``executor:`` label suffixes (issue #709).

    ``path`` is ``session`` (exactly one label, with a ``REVIEW_EXECUTOR_ROUTING`` row: a dispatcher /review
    session under ``review_executor``), ``loop`` (exactly one label, with a ``CODEX_REVIEW_LOOP_ROUTING`` row: the
    Codex review loop, with fix rounds) or ``none``. ``hand_off`` names the reviewer of the first label's loop row
    whatever the count: after /implement a story with two labels is handed to the loop but gets no fix round.
    """

    first = executors[0] if executors else ""
    one = len(executors) == 1
    path = ("session" if one and first in REVIEW_EXECUTOR_ROUTING
            else "loop" if one and first in CODEX_REVIEW_LOOP_ROUTING else "none")  # fmt: skip
    return {"path": path, "review_executor": REVIEW_EXECUTOR_ROUTING.get(first, "") if one else "",
            "hand_off": CODEX_REVIEW_LOOP_ROUTING.get(first, "")}  # fmt: skip


def executable_stories(issues: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The open issues that are executable Stories, Tasks or Bugs, by number, for the in-flight list.

    Each item carries ``number``, ``title``, ``comments``, the ``executors`` (``executor_labels``) and
    ``review_loop`` (``review_path`` is ``loop``). A pull request
    is no story. The type comes from ``classify_executable_type`` (the ``type:`` label, else the native type).
    """

    out: list[dict[str, Any]] = []
    for issue in issues:
        if "pull_request" in issue:
            continue
        labels = [str(label.get("name") or "") for label in issue.get("labels") or [] if isinstance(label, Mapping)]
        executable, _ = classify_executable_type(labels, native_type(issue))
        if executable:
            executors = executor_labels(labels)
            out.append({"number": issue["number"], "title": issue.get("title") or "",
                        "comments": issue.get("comments") or 0, "executors": executors,
                        "review_loop": review_path(executors)["path"] == "loop"})  # fmt: skip
    return sorted(out, key=lambda item: item["number"])


def wip_reached(in_implementation: int, limit: int) -> bool:
    """No new /implement once the stories in implementation, the target not among them, reach the limit."""

    return in_implementation >= limit


def overlapping_paths(mine: Sequence[str], theirs: Sequence[str]) -> list[str]:
    """The paths in ``mine`` that ``theirs`` also lists, in the order of ``mine``."""

    return [path for path in mine if path in theirs]


def check_start(target_body: str, active: Sequence[Mapping[str, Any]], limit: int) -> dict[str, Any]:
    """The pre-flight of one story against the stories with work in implementation (``active``, target left out).

    ``active`` items carry ``number``, ``title`` and ``body``. ``result`` is ``pass``, ``wip-limit`` or
    ``file-overlap``; a missing ``## Files affected`` section on the target skips the overlap check.
    """

    out: dict[str, Any] = {"count": len(active), "limit": limit, "target_files": None, "overlaps": []}
    if wip_reached(len(active), limit):
        return {**out, "result": "wip-limit"}
    mine = files_affected(target_body)
    out["target_files"] = mine
    for item in active:
        theirs = files_affected(str(item.get("body") or ""))
        if mine and theirs:
            out["overlaps"] += [{"path": path, "number": item.get("number"), "title": item.get("title") or ""}
                                for path in overlapping_paths(mine, theirs)]  # fmt: skip
    return {**out, "result": "file-overlap" if out["overlaps"] else "pass"}
