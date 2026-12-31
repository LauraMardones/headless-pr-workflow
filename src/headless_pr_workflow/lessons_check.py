"""Check the `### Lesson proposals` section of a drafted closure summary (issue #1101, Feature #1116).

Read-only: every call is a GitHub GET, and the draft is a local file. The children that need naming come
from `collect_closure`, never from a facts table pasted into the draft. The Epic branch is #1143.
"""

from __future__ import annotations

import re
from typing import Any

from .closure_verification import LESSON_PROPOSALS_HEADING, summary_section
from .post_mortem import PostMortemError, _labels, _read, collect_closure
from .review_rounds import GhJson, gh_json

NOT_CHECKED_EPIC = "lessons: not checked, Epic closures are checked by #1143"
_REASON_LINE = re.compile(r"^none — read (#\d+(?:, #\d+)*): (\S.*)$")
_REASON_START = re.compile(r"^none — read\b")


def required_children(report: dict[str, Any]) -> dict[int, list[str]]:
    """The closure rows a section must name: type `type:bug`, or a Deviation other than `none`."""

    required: dict[int, list[str]] = {}
    for row in report["children"]:
        reasons = (["type:bug"] if row["type"] == "type:bug" else []) + list(row.get("deviation") or [])
        if reasons:
            required[row["child"]] = reasons
    return required


def named_children(section: str) -> set[int] | None:
    """The issues a complete reason line names, or `None` when the section has no such line."""

    lines = [line.strip() for line in section.splitlines() if line.strip()]
    if len(lines) != 1:
        return None
    match = _REASON_LINE.match(lines[0])
    return {int(n) for n in re.findall(r"#(\d+)", match.group(1))} if match else None


def refusal_lines(required: dict[int, list[str]], section: str) -> list[str]:
    """The refusal lines for a section; empty when the section is acceptable."""

    if not required or re.search(r"^#### ", section, re.MULTILINE):
        return []
    named = named_children(section) or set()
    missing = {n: why for n, why in required.items() if n not in named}
    if not missing:
        return []
    lines = [f"lessons: #{n} not named — {', '.join(why)}" for n, why in missing.items()]
    issues = ", ".join(f"#{n}" for n in required)
    return [*lines, f"lessons: write a proposal, or none — read {issues}: <reason>"]


def check_lessons(repo: str, issue: int, draft: str, *, fetch: GhJson = gh_json) -> tuple[int, list[str]]:
    """Return the exit code and output lines of `hpw post-mortem lessons`."""

    target = _read(fetch, ["api", f"repos/{repo}/issues/{issue}"]) or {}
    labels = _labels(target)
    if "type:epic" in labels and not target.get("pull_request"):
        return 0, [NOT_CHECKED_EPIC]
    section = summary_section(draft, LESSON_PROPOSALS_HEADING)
    if section is None:
        raise PostMortemError(f"the draft has no `{LESSON_PROPOSALS_HEADING}` section")
    lines = refusal_lines(required_children(collect_closure(repo, issue, fetch=fetch)), section)
    return (1, lines) if lines else (0, ["lessons: ok"])
