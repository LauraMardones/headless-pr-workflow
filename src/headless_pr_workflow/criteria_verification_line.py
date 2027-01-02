"""The `verification_line` check shared by `scripts/spec-check` and `scripts/refine-check` (#1192, Epic #418 E15).
A new or changed criterion needs a nested `**Verified by:**` line with text; an unchanged one is left alone. Only the
presence of a non-blank line is judged. Stdlib-only, loadable by path, reads no file and calls no program except
`read_spec_at_start`, which asks git for one file.
"""

from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

# The `main` commit the implementation of #1192 is based on: a criterion is unchanged when it is the same here.
CRITERIA_LINE_START = "49e6efedbf821cdb816c97c73a9dbc79ff8711c1"

VERIFIED = "**Verified by:**"
ID_PATTERN = re.compile(r"^\*\*\s*([A-Za-z]+ ?\d+(?:\.\d+)*)\s*[:.]?\s*\*\*")
ITEM = re.compile(r"^[-*]\s+(?:\[[ xX]\]\s*)?(.*)$")
H2 = re.compile(r"^##[ \t]+(.*\S)[ \t]*$")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
SHOWN_KEY = 100
EDIT_HISTORY_QUERY = (
    "query($owner:String!,$name:String!,$number:Int!){repository(owner:$owner,name:$name){issue(number:$number)"
    "{createdAt userContentEdits(first:100){nodes{editedAt diff}}}}}"
)


class BaselineUnreadable(Exception):
    """The version of a spec or issue body at the start point cannot be read; the check never passes."""


def section_text(text: str, names: tuple[str, ...]) -> str | None:
    """The lines under the first level-2 heading named in `names`, or None; headings in fenced code are ignored."""
    found = False
    fence: str | None = None
    lines: list[str] = []
    for line in text.replace("\r\n", "\n").split("\n"):
        marker = FENCE.match(line)
        if marker:
            fence = None if fence == marker.group(1)[0] else (fence or marker.group(1)[0])
        heading = None if fence or marker else H2.match(line)
        if heading:
            if found:
                break
            found = heading.group(1) in names
        elif found:
            lines.append(line)
    return "\n".join(lines) if found else None


def criteria(section: str) -> list[tuple[str, str, str]]:
    """(key, text, verification) for each top-level list item of a section.
    The text leaves the verification line out and has its whitespace collapsed; the key is the item's ID when it
    starts with one, else its text. The verification is the text of the nested `**Verified by:**` line and the lines
    that continue it, or None when there is no such line."""
    items: list[list[str]] = []
    fence: str | None = None
    for line in section.split("\n"):
        marker = FENCE.match(line)
        if marker:
            fence = None if fence == marker.group(1)[0] else (fence or marker.group(1)[0])
        match = None if fence or marker else ITEM.match(line)
        if match:
            items.append([match.group(1)])
        elif items and (fence or marker or line.startswith((" ", "\t"))):
            items[-1].append(line)
    found = []
    for lines in items:
        text: list[str] = [lines[0]]
        verified: list[str] | None = None
        collecting = False
        fenced: str | None = None
        for line in lines[1:]:
            marker = FENCE.match(line)
            if marker:
                fenced = None if fenced == marker.group(1)[0] else (fenced or marker.group(1)[0])
            stripped = line.strip()
            bullet = None if fenced or marker else ITEM.match(stripped)
            own = bullet.group(1) if bullet else stripped
            if not (fenced or marker) and own.startswith(VERIFIED):
                verified, collecting = [own[len(VERIFIED):]], True
            elif collecting and not bullet and not fenced and not marker:
                verified.append(stripped)
            else:
                collecting = False
                text.append(stripped)
        collapsed = " ".join(" ".join(text).split())
        identifier = ID_PATTERN.match(collapsed)
        key = " ".join(identifier.group(1).split()) if identifier else collapsed
        found.append((key, collapsed, None if verified is None else " ".join(" ".join(verified).split())))
    return found


def evaluate(section: str, baseline_reader) -> tuple[str, str]:
    """(status, detail) of the check for one criteria section.
    `baseline_reader()` returns the same section at the start point, None when there is none (every criterion is
    new), and raises BaselineUnreadable; it is called only when a criterion lacks a non-blank line."""
    current = criteria(section)
    lacking = [(key, text, line) for key, text, line in current if not line]
    if not lacking:
        return "pass", f"{len(current)} criteria checked"
    baseline = baseline_reader()
    before = {key: text for key, text, _ in criteria(baseline)} if baseline is not None else {}
    failing = [(key, line) for key, text, line in lacking if before.get(key) != text]
    if not failing:
        return "pass", f"{len(current)} criteria checked"
    return "fail", "; ".join(
        f"{key[:SHOWN_KEY]} has {'an empty' if line is not None else 'no'} {VERIFIED} line" for key, line in failing)


def read_spec_at_start(path: str, start: str = CRITERIA_LINE_START) -> str | None:
    """The spec at the start point, None when the path is absent there; BaselineUnreadable when git cannot tell."""
    def git(*args: str) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(["git", *args], capture_output=True, check=False)
        except FileNotFoundError as error:
            raise BaselineUnreadable("git is not installed") from error
    if git("cat-file", "-e", f"{start}^{{commit}}").returncode != 0:
        raise BaselineUnreadable(f"start commit {start[:12]} is not available locally")
    top = git("rev-parse", "--show-toplevel")
    if top.returncode != 0:
        raise BaselineUnreadable("not inside a git repository")
    try:
        relative = Path(path).resolve().relative_to(Path(top.stdout.decode("utf-8").strip()).resolve()).as_posix()
    except ValueError as error:
        raise BaselineUnreadable(f"{path} is outside the repository") from error
    listing = git("ls-tree", "--name-only", start, "--", relative)
    if listing.returncode != 0:
        raise BaselineUnreadable(f"cannot list {relative} at {start[:12]}")
    if not listing.stdout.strip():
        return None
    shown = git("show", f"{start}:{relative}")
    if shown.returncode != 0:
        raise BaselineUnreadable(f"cannot read {relative} at {start[:12]}")
    try:
        return shown.stdout.decode("utf-8").lstrip("﻿")
    except UnicodeDecodeError as error:
        raise BaselineUnreadable(f"{relative} at {start[:12]} is not UTF-8") from error


def _moment(value: object, what: str) -> datetime:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError as error:
        raise BaselineUnreadable(f"{what} is not a time: {value!r}") from error


def body_at(history: str, start_time: str, current_body: str) -> str | None:
    """The issue body in effect at `start_time`, read from the JSON of `EDIT_HISTORY_QUERY`; None when the issue was
    created after that time. Each edit node's `diff` holds the body as it stood from its `editedAt`."""
    try:
        issue = json.loads(history)["data"]["repository"]["issue"]
        created = _moment(issue["createdAt"], "createdAt")
        nodes = issue["userContentEdits"]["nodes"]
        edits = sorted(((_moment(node["editedAt"], "editedAt"), node["diff"]) for node in nodes), key=lambda e: e[0])
    except (ValueError, KeyError, TypeError) as error:
        raise BaselineUnreadable(f"edit history could not be parsed ({error})") from error
    start = _moment(start_time, "start time")
    if created > start:
        return None
    if not edits:
        return current_body
    earlier = [diff for moment, diff in edits if moment <= start]
    if not earlier:
        raise BaselineUnreadable("the edit history does not reach the start time")
    if not isinstance(earlier[-1], str):
        raise BaselineUnreadable("the body at the start time is not readable")
    return earlier[-1]
