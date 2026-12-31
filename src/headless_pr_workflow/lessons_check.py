"""Check the `### Lesson proposals` section of a drafted closure summary (issue #1101, Feature #1116).

Read-only: every call is a GitHub GET, and the draft is a local file. The children that need naming come
from `collect_closure`, never from a facts table pasted into the draft. An Epic's draft also opens with a
`Features read:` line that the check recomputes from each Feature's own closure summary and facts (#1143).
"""

from __future__ import annotations

import re
from typing import Any

from .closure_verification import LESSON_PROPOSALS_HEADING, summary_section
from .post_mortem import PostMortemError, _closure_summary, _labels, _read, _search, collect_closure
from .review_rounds import GhJson, gh_json

_FEATURES_READ = re.compile(
    r"^Features read: lessons section of (none|#\d+(?:, #\d+)*); bugs and P1 findings again of (none|#\d+(?:, #\d+)*)$"
)
LINE_SHAPE = "Features read: lessons section of <#f, ... | none>; bugs and P1 findings again of <#f, ... | none>"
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


def epic_features(fetch: GhJson, repo: str, epic: int) -> list[int]:
    """The direct child Features of an Epic, sorted."""

    found = _search(fetch, repo, "Parent epic:", epic)
    return sorted(i["number"] for i in found if "type:feature" in _labels(i))


def read_again(fetch: GhJson, repo: str, feature: int) -> tuple[bool, dict[int, list[str]]]:
    """Whether the Feature's bugs and findings are read again, and its bug and deviation children.

    Read again = its latest closure summary has no `### Lesson proposals` section or the section is exactly
    `none`, and its closure facts include a bug or a deviation (Group rule, #1143).
    """

    body = _closure_summary(fetch, repo, feature)["body"]
    section = summary_section(body, LESSON_PROPOSALS_HEADING)
    required = required_children(collect_closure(repo, feature, fetch=fetch))
    return (section is None or section == "none") and bool(required), required


def features_read_refusals(groups: dict[int, bool], section: str) -> tuple[list[str], str]:
    """The refusal lines of the `Features read:` line, and the rest of the section after it."""

    lines = section.strip().splitlines()
    match = _FEATURES_READ.match(lines[0].strip()) if lines else None
    if not match:
        return [f"lessons: the section must open with `{LINE_SHAPE}`"], section
    rest = "\n".join(lines[1:]).strip()
    listed = [[int(n) for n in re.findall(r"#(\d+)", part)] for part in match.groups()]
    out: list[str] = []
    for number in sorted({n for part in listed for n in part}):
        if number not in groups:
            out.append(f"lessons: #{number} is not a Feature under the Epic")
        elif sum(part.count(number) for part in listed) > 1:
            out.append(f"lessons: #{number} named twice in the Features read line")
    for number in sorted(groups):
        if not any(number in part for part in listed):
            out.append(f"lessons: #{number} not named in the Features read line")
        elif groups[number] and number in listed[0]:
            out.append(f"lessons: #{number} is read again, not lessons section of")
        elif not groups[number] and number in listed[1]:
            out.append(f"lessons: #{number} is lessons section of, not read again")
    return out, rest


def check_epic(repo: str, epic: int, section: str, fetch: GhJson) -> tuple[int, list[str]]:
    """Check an Epic's section: the `Features read:` line, then the reason line for Features with a bug or deviation."""

    again: dict[int, bool] = {}
    required: dict[int, list[str]] = {}
    for feature in epic_features(fetch, repo, epic):
        again[feature], facts = read_again(fetch, repo, feature)
        if facts:
            required[feature] = [f"#{n}: {', '.join(why)}" for n, why in facts.items()]
    lines, rest = features_read_refusals(again, section)
    lines += refusal_lines(required, rest)
    return (1, lines) if lines else (0, ["lessons: ok"])


def check_lessons(repo: str, issue: int, draft: str, *, fetch: GhJson = gh_json) -> tuple[int, list[str]]:
    """Return the exit code and output lines of `hpw post-mortem lessons`."""

    target = _read(fetch, ["api", f"repos/{repo}/issues/{issue}"]) or {}
    labels = _labels(target)
    section = summary_section(draft, LESSON_PROPOSALS_HEADING)
    if section is None:
        raise PostMortemError(f"the draft has no `{LESSON_PROPOSALS_HEADING}` section")
    if "type:epic" in labels and not target.get("pull_request"):
        return check_epic(repo, issue, section, fetch)
    lines = refusal_lines(required_children(collect_closure(repo, issue, fetch=fetch)), section)
    return (1, lines) if lines else (0, ["lessons: ok"])
