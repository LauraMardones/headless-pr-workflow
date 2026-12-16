"""The "story too large for one session" record of a planned handoff (issue #730, Epic #733 E7)."""

# When an ``/implement`` session stops at its turn budget, the dispatcher's draft blocker (``session_blocker._post_for``)
# carries this record: the story, the number of paths its ``## Files affected`` lists (``facts.files_affected``, the
# count ``refine-check`` uses), the files its PR changed and the number of ``/implement`` sessions so far (trusted
# ``Command: implement`` Session Summaries on the story and on its PR). ``build_record`` makes the record from those
# inputs, ``record_text`` and ``record_marker`` write it as one line each, and ``parse_record`` reads the marker back.
#
# A fact that could not be read is passed as ``None`` and written as ``unreadable``. Pure: no gateway, no model, no write.

from __future__ import annotations

import re
from typing import Any, Callable, Iterable, Mapping

from .facts import files_affected

HEADING = "Story too large for one session"
MARKER_NAME = "hpw:story-too-large"
UNREADABLE = "unreadable"
NONE_LISTED = "none"

_SUMMARY_COMMAND_IMPLEMENT = re.compile(r"^[ \t]*Command:[ \t]*implement[ \t]*$", re.M | re.I)
_MARKER_ANY = re.compile(r"<!-- hpw:story-too-large\b[^>]*-->")
_MARKER = re.compile(r"<!-- hpw:story-too-large story=(\d+) listed=(\d+|none|unreadable) "
                     r"pr_files=(\d+|unreadable) sessions=(\d+|unreadable) -->")


def implement_sessions(trusted: Callable[[Mapping[str, Any]], bool], comments: Iterable[Mapping[str, Any]]) -> int:
    """The trusted ``## Session Summary`` comments with ``Command: implement`` (another command or author does not count)."""

    return sum(1 for comment in comments
               if trusted(comment) and "## Session Summary" in str(comment.get("body") or "")
               and _SUMMARY_COMMAND_IMPLEMENT.search(str(comment.get("body") or "")))  # fmt: skip


def build_record(story: int, body: str | None, pr_files: list[str] | None, comments: list[Mapping[str, Any]] | None,
                 trusted: Callable[[Mapping[str, Any]], bool]) -> dict[str, Any]:
    """The four facts as ``{story, listed, pr_files, paths, sessions}``.

    ``listed`` is the listed file count, ``"none"`` for a missing or empty ``## Files affected`` section;
    ``pr_files`` the count of changed files and ``paths`` their paths; ``sessions`` the ``/implement`` sessions in
    ``comments`` (the story's and the PR's). A ``None`` input gives ``"unreadable"`` (``paths`` stays empty).
    """

    listed: int | str = UNREADABLE
    if body is not None:
        listed = len(files_affected(body) or []) or NONE_LISTED
    return {"story": int(story), "listed": listed,
            "pr_files": UNREADABLE if pr_files is None else len(pr_files),
            "paths": [] if pr_files is None else [" ".join(str(p).split()) for p in pr_files],
            "sessions": UNREADABLE if comments is None else implement_sessions(trusted, comments)}  # fmt: skip


def unreadable_record(story: int) -> dict[str, Any]:
    """The record when none of its facts were read (a turn-budget fact from a caller that read no record)."""

    return {"story": int(story), "listed": UNREADABLE, "pr_files": UNREADABLE, "paths": [], "sessions": UNREADABLE}


def record_text(record: Mapping[str, Any]) -> str:
    """The record as one line of text: heading, story, listed files, changed files with their paths, sessions."""

    listed = record.get("listed")
    changed = f"PR changed files: {record.get('pr_files')}"
    if record.get("paths"):
        changed += f" ({', '.join(record['paths'])})"
    return (f"{HEADING}: story #{record.get('story')}; listed files: {'none listed' if listed == NONE_LISTED else listed}; "
            f"{changed}; /implement sessions: {record.get('sessions')}")


def record_marker(record: Mapping[str, Any]) -> str:
    """The marker line with the record's four facts."""

    return (f"<!-- {MARKER_NAME} story={record.get('story')} listed={record.get('listed')} "
            f"pr_files={record.get('pr_files')} sessions={record.get('sessions')} -->")


def _count(value: str) -> int | str:
    return int(value) if value.isdigit() else value


def parse_record(text: str) -> dict[str, Any] | None:
    """The four facts ``{story, listed, pr_files, sessions}`` of the first marker in ``text``; ``None`` when there is no
    marker or it is malformed, never a partial record."""

    found = _MARKER_ANY.search(text or "")
    match = _MARKER.fullmatch(found.group(0)) if found else None
    if not match:
        return None
    return {"story": int(match.group(1)), "listed": _count(match.group(2)), "pr_files": _count(match.group(3)),
            "sessions": _count(match.group(4))}
