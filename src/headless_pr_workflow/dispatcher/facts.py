"""Facts reader: ``hpw dispatcher facts read`` (issue #283, ADR-010, ADR-014)."""

# Reads, from GitHub alone, each open Epic's merged spec and each open Epic,
# Feature and story's spec record, refinement, decision blocker, hard
# dependencies and declared files (issue #473), and derives *refined*, *ready*
# and *stale* from them. It writes
# nothing: the gateway it is given is only asked to read.
#
# Result words and exit codes: ``read`` (0), ``unreadable`` (3: the open-issue
# list, the ``specs/`` folder or a spec file's history could not be read). A
# failure on one issue is reported on that issue and is not an exit code.

from __future__ import annotations

import os
import re
from typing import Any, Mapping

from ..catch_all import CATCH_ALL_FEATURE
from . import implement_answer
from .gateway import Gateway, GatewayError
from .write import DEFAULT_PO_LOGIN, Result, log, po_unblocks

BLOCK = "facts"
OPERATION = "read"

STORY_TYPES = ("story", "task", "bug")
KNOWN_TYPES = ("epic", "feature", *STORY_TYPES)

# Own copies of the rules of scripts/refine-check (SPEC_LINE, parse_sections, hard_dependencies);
#
SPEC_LINE = re.compile(r"^[ \t]*Spec:\s*\[`([^`]+)`\]\((\S+)\)\s+at\s+`([0-9a-fA-F]{7,40})`(?:\s.*)?$", re.M)
_PARENT_EPIC = re.compile(r"^[ \t]*Parent epic:\s*#(\d+)\b", re.I | re.M)
_FEATURE_GROUP = re.compile(r"^[ \t]*Feature group:\s*#(\d+)\b", re.I | re.M)
# The sort entry heading of `catch_all_sort` in scripts/refine-check (SORT_HEADING), for the `unsorted` fact (#999).
_SORT_HEADING = re.compile(r"^###\s+Catch-all sort\b.*$", re.M)
_CRITERION_PREFIX = re.compile(r"^[ \t]*Criterion prefix:\s*(F\d+)\b", re.I | re.M)
_REFINE_COMMAND = re.compile(r"^[ \t]*Command:\s*refine(?:-[A-Za-z]+)?[ \t]*$", re.M)
# The sort's Session Summary (.claude/commands/catch-all-sort.md), for the `sorted-after-refinement` reason (#1023).
_SORT_COMMAND = re.compile(r"^[ \t]*Command:\s*catch-all-sort[ \t]*$", re.M)
# The refine-check item may follow other checks on the line, e.g. "spec-check — pass; refine-check — pass" (#492).
_CHECK_RESULT = re.compile(
    r"^[ \t]*Checks run:[^\n]*?(?<![\w-])refine-check\s*[—–-]+\s*(pass|fail|unreadable)\b", re.I | re.M
)
# The spec a failed refinement waits for (issue #872): the PO's next step in the summary's `Next action:` line, as
# `hpw next-step render` writes it (docs/NEXT-STEP-KINDS.md): run `/spec <epic>`, or reply `review and merge the
# spec PR` on #<pr>.
_NEXT_ACTION = re.compile(r"^[ \t]*Next action:([^\n]*)$", re.M)
_WAITS_FOR_PR = re.compile(r"\breview and merge the spec PR\b[^#\n]*#(\d+)\b", re.I)
_WAITS_FOR_EPIC = re.compile(r"(?<![\w/])/spec\s+#?(\d+)\b")
_WAITS_FOR_TITLE = re.compile(r'(?<![\w/])/spec\s+"[^"\n]+"')  # a spec with no Epic number yet (#1013)
# The Epic of a waited-for spec PR: the `specs/<epic>-<slug>/` folder the PR changes (issue #1010).
_SPEC_FOLDER = re.compile(r"^specs/(\d+)-[^/]+/")

# The linked-PR rule (issue #556, PO decision of 2026-11-16, option A): a PR is linked to issue <n> when its
# body names it after one of GitHub's closing keywords, and of several open linked PRs the first in the list
# counts. Every entry point calls these: the poll and resume pass through `hpw dispatcher in-flight linked`,
# the board status and the Codex worker directly.
CLOSING_KEYWORDS = r"(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)"


def closes_issue(body: str, number: int) -> bool:
    """``body`` names ``#number`` after a closing keyword (any case)."""

    return re.search(rf"\b{CLOSING_KEYWORDS}\s+#{int(number)}\b", str(body or ""), re.IGNORECASE) is not None


def linked_pr(prs: list[Mapping[str, Any]], number: int, *, merged: bool = False) -> Mapping[str, Any] | None:
    """The first PR of ``prs`` linked to ``number``; with ``merged``, the first merged one. ``None`` for none."""

    for pr in prs:
        if (not merged or pr.get("merged_at") is not None) and closes_issue(str(pr.get("body") or ""), number):
            return pr
    return None


def parse_sections(body: str) -> dict[str, str]:
    """Map each ``## `` heading to its text; headings inside code fences are ignored."""

    sections: dict[str, list[str]] = {}
    current: str | None = None
    fenced = False
    for line in body.replace("\r\n", "\n").split("\n"):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        match = None if fenced else re.match(r"^##\s+(.+?)\s*$", line)
        if match:
            current = match.group(1)
            sections.setdefault(current, [])
        elif current is not None:
            sections[current].append(line)
    return {name: "\n".join(lines).strip() for name, lines in sections.items()}


def has_sort_entry(body: str) -> bool:
    """Whether ``## Decisions`` has a ``### Catch-all sort`` entry: the opposite of refine-check's "no sort entry"."""

    return bool(_SORT_HEADING.search(parse_sections(body).get("Decisions", "")))


def files_affected(body: str) -> list[str] | None:
    """The paths under ``## Files affected``; ``None`` when the section is missing.

    The one parser (issue #557; the pre-flight of scripts/dispatcher-invoke.sh reads it through
    ``hpw dispatcher admission start``): the section runs from the first line that starts
    with ``## Files affected`` to the next line that starts with ``##``; each ``- `` item loses its backticks and a
    ``(note)``.
    """

    lines = body.replace("\r\n", "\n").split("\n")
    start = next((i for i, line in enumerate(lines) if line.startswith("## Files affected")), None)
    if start is None:
        return None
    paths: list[str] = []
    for line in lines[start + 1:]:
        if line.startswith("##"):
            break
        item = re.match(r"^\s*-\s\s*(.*)$", line)
        if not item:
            continue
        path = re.sub(r"\s*\(.*\)", "", item.group(1).replace("`", ""), count=1).strip()
        if path:
            paths.append(path)
    return paths


_KIND_WORD = r"(?:(?:issue|story|task|bug|feature|epic|pr)\s+)?"
_LEADING_REF = re.compile(r"^[\s*_`(]*" + _KIND_WORD + r"#(\d+)", re.I)
_REF_SEPARATOR = re.compile(r"^[\s*_`)]*(?:,|/|&|\+|\band\b)[\s*_`]*" + _KIND_WORD + r"#(\d+)", re.I)


def _leading_references(entry: str) -> list[int]:
    """The ``#<n>`` references that lead a ``Hard depends on:`` entry; later ones are context (#704).

    The leading run is one reference, optionally after a kind word (Issue, Story, Task, Bug, Feature, Epic, PR),
    followed by more joined by ``,``, ``/``, ``&``, ``+`` or ``and``. Own copy of the rule in scripts/refine-check; tests check that they agree.
    """

    match = _LEADING_REF.match(entry)
    if not match:
        return []
    numbers = [int(match.group(1))]
    rest = entry[match.end():]
    while True:
        match = _REF_SEPARATOR.match(rest)
        if not match:
            return numbers
        numbers.append(int(match.group(1)))
        rest = rest[match.end():]


def _hard_entries(sections: dict[str, str]) -> list[str] | None:
    """The ``Hard depends on:`` entries: the label-line text and each list item with its continuation lines.

    ``None`` when there is no ``## Dependencies`` section or no label line.
    """

    text = sections.get("Dependencies")
    if text is None:
        return None
    entries: list[list[str]] = []
    active = False
    found = False
    for line in text.split("\n"):
        bare = line.strip().strip("*_ ").lower()
        if bare.startswith("hard depends on"):
            active = True
            found = True
            rest = re.sub(r"^[\s*_]*hard depends on[\s*_]*:?[\s*_]*", "", line.strip(), flags=re.I).strip()
            entries = entries + ([[rest]] if rest else [])
            continue
        if bare.startswith(("soft depends on", "revalidate after")):
            active = False
        if not active or not line.strip():
            continue
        item = re.match(r"^ {0,3}(?:[-*+]|\d{1,9}[.)])\s+(?:\[[ xX]\]\s*)?(.*)$", line)
        if item:
            entries.append([item.group(1)])
        elif entries:
            entries[-1].append(line.strip())
        else:
            entries.append([line.strip()])
    if not found:
        return None
    return [t for t in (" ".join(part for part in entry if part).strip() for entry in entries) if t]


def hard_dependencies(sections: dict[str, str], own: int) -> list[int] | None:
    """The issues that lead an entry under ``Hard depends on:``; ``None`` when the section or the line is missing."""

    entries = _hard_entries(sections)
    if entries is None:
        return None
    return sorted({n for entry in entries for n in _leading_references(entry) if n != own})


_NONE_ENTRY = re.compile(r"^[\s*_]*none\b", re.I)


def unnumbered_dependencies(sections: dict[str, str]) -> list[str]:
    """The ``Hard depends on:`` entries with no leading issue number that are not a ``none`` entry (#529, #704).

    Entries are the text on the label line and each list item (or loose paragraph) after it, up to the next
    ``Soft depends on`` / ``Revalidate after`` line. Own copy of the rule in scripts/refine-check;
    tests check that they agree.
    """

    return [t for t in _hard_entries(sections) or [] if not _leading_references(t) and not _NONE_ENTRY.match(t)]


class _Unreadable(Exception):
    """One issue could not be read; ``str(exc)`` is the step."""


class _Facts:
    def __init__(self, gateway: Gateway, env: Mapping[str, str]) -> None:
        self.gw = gateway
        configured = (env.get("DECISION_BLOCKER_PO_LOGIN") or "").strip()
        if not configured:
            log(f"[FACTS] DECISION_BLOCKER_PO_LOGIN is unset or blank; using the default PO login {DEFAULT_PO_LOGIN}")
        self.po_login = configured or DEFAULT_PO_LOGIN
        self._specs: dict[int, dict[str, Any]] = {}
        self._spec_dirs: list[str] | None = None
        self._compare: dict[tuple[str, str], str | GatewayError] = {}
        self._dependency: dict[int, str] = {}

    # ── Epic spec ────────────────────────────────────────────────────────────

    def spec_dirs(self) -> list[str]:
        if self._spec_dirs is None:
            try:
                entries = self.gw.list_dir("specs")
            except GatewayError as exc:
                if not exc.not_found:
                    raise
                entries = []
            self._spec_dirs = [str(e.get("name")) for e in entries if e.get("type") == "dir" and e.get("name")]
        return self._spec_dirs

    def spec(self, epic: int) -> dict[str, Any]:
        """The Epic's spec on ``main``. Raises ``GatewayError`` when the folder or a history cannot be read."""

        if epic in self._specs:
            return self._specs[epic]
        expected = f"specs/{epic}-*/spec.md"
        found = []
        for name in self.spec_dirs():
            if not name.startswith(f"{epic}-"):
                continue
            path = f"specs/{name}/spec.md"
            commit = self.gw.newest_commit(path)
            if commit is not None:
                found.append((path, commit))
        if not found:
            spec = {"state": "missing", "path": None, "commit": None, "committed_at": None,
                    "reason": f"no {expected} on main"}  # fmt: skip
        elif len(found) > 1:
            spec = {"state": "ambiguous", "path": None, "commit": None, "committed_at": None,
                    "reason": f"more than one {expected} on main: {', '.join(p for p, _ in found)}"}  # fmt: skip
        else:
            path, commit = found[0]
            spec = {"state": "merged", "path": path, "commit": commit["sha"], "committed_at": commit["date"],
                    "reason": None}  # fmt: skip
        self._specs[epic] = spec
        return spec

    # ── spec record ──────────────────────────────────────────────────────────

    def compare(self, base: str, head: str) -> str:
        key = (base, head)
        if key not in self._compare:
            try:
                self._compare[key] = self.gw.compare_commits(base, head)
            except GatewayError as exc:
                self._compare[key] = exc
        outcome = self._compare[key]
        if isinstance(outcome, GatewayError):
            if outcome.not_found:
                return "not-found"
            raise _Unreadable(outcome.step)
        return outcome

    def record(self, body: str, epic: int, spec: dict[str, Any]) -> dict[str, Any]:
        match = SPEC_LINE.search(body)
        if not match:
            has_line = re.search(r"^[ \t]*Spec:", body, re.M)
            return {"state": "invalid" if has_line else "missing", "path": None, "commit": None}
        path, _, commit = match.groups()
        out = {"path": path, "commit": commit}
        if spec["state"] == "merged":
            if path != spec["path"]:
                return {"state": "invalid", **out}
            status = self.compare(spec["commit"], commit)
            state = {"identical": "current", "ahead": "current", "behind": "stale", "diverged": "stale"}.get(status, "invalid")
            return {"state": state, **out}
        if not re.fullmatch(rf"specs/{epic}-[^/]+/spec\.md", path):
            return {"state": "invalid", **out}
        return {"state": "unchecked", **out}  # no merged spec to compare with

    # ── comments ─────────────────────────────────────────────────────────────

    def trusted(self, comment: dict[str, Any]) -> bool:
        user = comment.get("user") or {}
        login = str(user.get("login") or "")
        return (
            bool(self.po_login) and login == self.po_login
            or str(comment.get("author_association") or "") in ("OWNER", "MEMBER", "COLLABORATOR")
            or str(user.get("type") or "") == "Bot"
        )

    def refinement(self, comments: list[dict[str, Any]]) -> dict[str, Any]:
        latest = None
        for comment in comments:
            body = str(comment.get("body") or "")
            if self.trusted(comment) and "## Session Summary" in body and _REFINE_COMMAND.search(body):
                if latest is None or str(comment.get("created_at") or "") >= str(latest.get("created_at") or ""):
                    latest = comment
        if latest is None:
            return {"created_at": None, "refine_check": "none", "url": None, "waits_for_spec": None}
        body = str(latest.get("body") or "")
        result = _CHECK_RESULT.search(body)
        check = result.group(1).lower() if result else "unreadable"
        return {"created_at": latest.get("created_at"), "refine_check": check, "url": latest.get("html_url"),
                "waits_for_spec": None if check == "pass" else self.waits_for_spec(body)}  # fmt: skip

    def sorted_at(self, comments: list[dict[str, Any]]) -> str:
        """The ``created_at`` of the latest trusted ``Command: catch-all-sort`` Session Summary, or ``""`` (#1023)."""
        return max((str(c.get("created_at") or "") for c in comments if self.trusted(c)
                    and "## Session Summary" in str(c.get("body") or "") and _SORT_COMMAND.search(str(c.get("body") or ""))),
                   default="")  # fmt: skip

    def waits_for_spec(self, body: str) -> dict[str, Any] | None:
        """The spec named in the summary's ``Next action:`` line and when it merged (issue #872), or ``None``.

        ``state`` is ``merged`` (``merged_at`` set), ``not-merged`` or ``unreadable``; only ``merged_at`` lifts
        the ``last-refinement-failed`` gate, so a read failure leaves the gate as it is. ``spec_epic`` is the Epic
        whose spec is waited for (issue #1010): the ``/spec <epic>`` number, or the one Epic whose
        ``specs/<epic>-*/`` folder the spec PR changes (``None`` for none or several, or a working title).
        """

        line = _NEXT_ACTION.search(body)
        text = line.group(1) if line else ""
        pr, epic = _WAITS_FOR_PR.search(text), _WAITS_FOR_EPIC.search(text)
        if pr is not None:
            found: dict[str, Any] = {"epic": None, "pr": int(pr.group(1))}
        elif epic is not None:
            found = {"epic": int(epic.group(1)), "pr": None}
        elif _WAITS_FOR_TITLE.search(text):
            return {"epic": None, "pr": None, "state": "not-merged", "merged_at": None, "spec_epic": None}
        else:
            return None
        found["spec_epic"] = found["epic"]
        try:
            if found["pr"] is not None:
                merged_at = self.gw.pull_request(found["pr"]).get("merged_at")
                epics = {int(m.group(1)) for f in self.gw.pr_files(found["pr"]) if (m := _SPEC_FOLDER.match(f))}
                found["spec_epic"] = next(iter(epics)) if len(epics) == 1 else None
            else:
                spec = self.spec(found["epic"])
                merged_at = spec["committed_at"] if spec["state"] == "merged" else None
        except GatewayError as exc:
            log(f"[FACTS] waited-for spec unreadable: {exc}")
            return {**found, "state": "unreadable", "merged_at": None}
        merged_at = str(merged_at) if merged_at else None
        return {**found, "state": "merged" if merged_at else "not-merged", "merged_at": merged_at}

    def decision_blocker(self, comments: list[dict[str, Any]]) -> dict[str, Any]:
        """The decision blocker; ``unblocked_at`` is the ``/unblock`` that answers it (#746).

        That is the newest PO ``/unblock`` before the first later trusted declaration of another type,
        or the first one after the blocker when none lies in that window. ``state`` is unchanged.
        """

        from .session_blocker import read_declaration

        found = self._decided(comments, self._blocker(comments, "decision"), "decision")
        if found["state"] != "unblocked":
            return found
        since = str(found["created_at"] or "")
        blocker = self._newest(comments, "decision")
        later = [
            str(c.get("created_at") or "") for c in comments
            if self.trusted(c) and str(c.get("created_at") or "") > since
            and read_declaration(str(c.get("body") or "")) is not None
        ]  # fmt: skip
        if not later:
            return found
        end = min(later)
        times = self._unblock_times(comments, since, blocker)
        window = [t for t in times if t < end]
        return {**found, "unblocked_at": max(window) if window else min(times)}

    def dependency_blocker(self, comments: list[dict[str, Any]], refinement: dict[str, Any]) -> dict[str, Any]:
        """Like ``decision_blocker``; a passing refine summary or a trusted ``Unblocked`` comment after it lifts it too (#529).

        Whether it is open is decided by the one open-blocker rule, ``session_blocker.decide_open_blocker``
        (issue #649), with the type ``dependency``; the newest declaration and the time it was lifted are
        reported as before.
        """

        summary_at = str(refinement.get("created_at") or "") if refinement.get("refine_check") == "pass" else ""
        found = self._unblocked_comment(comments, self._blocker(comments, "dependency"))
        if found["state"] == "open" and summary_at > str(found["created_at"] or ""):
            found = {**found, "state": "unblocked", "unblocked_at": summary_at}
        return self._decided(comments, found, "dependency", refine_pass_at=summary_at)

    def other_blocker(self, comments: list[dict[str, Any]]) -> dict[str, Any]:
        """An open ``Type: external``, ``resource`` or ``conflict`` declaration (#561), the rule of ``status.other_blocker_open``.

        The PO's ``/unblock`` line or a trusted ``Unblocked`` comment lifts it; a passing refine summary does not.
        """

        kinds = ("external", "resource", "conflict")
        return self._decided(comments, self._unblocked_comment(comments, self._blocker(comments, *kinds)), *kinds)

    def _decided(self, comments: list[dict[str, Any]], found: dict[str, Any], *kinds: str,
                 refine_pass_at: str = "") -> dict[str, Any]:
        """``found`` with its ``state`` from the one open-blocker rule, ``session_blocker.decide_open_blocker`` (#649, #1122)."""

        from .session_blocker import decide_open_blocker

        if found["state"] == "none":
            return found
        if decide_open_blocker(self, comments, types=kinds, refine_pass_at=refine_pass_at) is not None:
            return {**found, "state": "open", "unblocked_at": None}
        return found if found["state"] == "unblocked" else {**found, "state": "unblocked"}

    def _unblocked_comment(self, comments: list[dict[str, Any]], found: dict[str, Any]) -> dict[str, Any]:
        from .session_blocker import _lifts

        if found["state"] == "open":
            lifted = [
                str(c.get("created_at") or "") for c in comments
                if self.trusted(c) and str(c.get("created_at") or "") > str(found["created_at"] or "")
                and _lifts(str(c.get("body") or ""))
            ]  # fmt: skip
            if lifted:
                found = {**found, "state": "unblocked", "unblocked_at": max(lifted)}
        return found

    def _unblock_times(self, comments: list[dict[str, Any]], since: str,
                       blocker: dict[str, Any] | None = None) -> list[str]:
        """Every time the PO's ``/unblock`` (``write.po_unblocks``) or, for a catch-all sort blocker, the automation's
        placement answer (``session_blocker.placement_answers``, #1177) came after ``since``, in time order."""

        from .session_blocker import placement_answers

        lifts = [*po_unblocks(comments, self.po_login, since), *placement_answers(comments, blocker or {})]
        return sorted(str(c.get("created_at") or "") for c in lifts)

    def _newest(self, comments: list[dict[str, Any]], *kinds: str) -> dict[str, Any] | None:
        """The newest trusted declaration of one of ``kinds``, read by ``session_blocker.read_declaration`` (#1122)."""

        from .session_blocker import read_declaration

        blocker = None
        for comment in comments:
            declared = read_declaration(str(comment.get("body") or ""))
            if self.trusted(comment) and declared is not None and declared["type"] in kinds:
                if blocker is None or str(comment.get("created_at") or "") >= str(blocker.get("created_at") or ""):
                    blocker = comment
        return blocker

    def _blocker(self, comments: list[dict[str, Any]], *kinds: str) -> dict[str, Any]:
        """The newest trusted declaration of one of ``kinds`` (``_newest``) with its state from the lift times."""

        blocker = self._newest(comments, *kinds)
        if blocker is None:
            return {"state": "none", "created_at": None, "unblocked_at": None, "url": None}
        since = str(blocker.get("created_at") or "")
        times = self._unblock_times(comments, since, blocker)
        unblocked_at = max(times) if times else None
        return {"state": "unblocked" if unblocked_at else "open", "created_at": since or None,
                "unblocked_at": unblocked_at, "url": blocker.get("html_url")}  # fmt: skip

    # ── dependencies ─────────────────────────────────────────────────────────

    def dependencies(self, body: str, own: int) -> dict[str, Any]:
        numbers = hard_dependencies(parse_sections(body), own)
        if numbers is None:
            return {"state": "unreadable", "items": []}
        items = []
        for number in numbers:
            if number not in self._dependency:
                try:
                    self._dependency[number] = self.gw.issue_state(number)
                except GatewayError:
                    self._dependency[number] = "unresolvable"
            items.append({"number": number, "state": self._dependency[number]})
        return {"state": "read", "items": items}


def _label(labels: list[str], prefix: str) -> str | None:
    return next((label for label in labels if label.startswith(prefix)), None)


def _executor(labels: list[str]) -> str | None:
    """Every ``executor:`` label, space-separated (issue #712): one label is the executor; two or more are a conflict
    that neither runner picks (``scheduler.choose_next`` skips it as ``conflicting-executor-labels``)."""

    return " ".join(label for label in labels if label.startswith("executor:")) or None


def _labels(issue: dict[str, Any]) -> list[str]:
    return [str(label.get("name")) for label in issue.get("labels") or [] if isinstance(label, dict) and label.get("name")]


def _match(pattern: re.Pattern[str], body: str) -> str | None:
    found = pattern.search(body)
    return found.group(1) if found else None


def missing_placement_lines(body: str) -> list[str]:
    """The placement lines the scheduler needs and the body lacks, ``Parent epic:`` first (issue #699)."""

    missing = []
    if _match(_PARENT_EPIC, body) is None:
        missing.append("Parent epic:")
    if _match(_FEATURE_GROUP, body) is None:
        missing.append("Feature group:")
    return missing


class _OpenPrs:
    """The open PRs, read only when the rule asks for them: a story with no candidate answer reads none (#1051)."""

    def __init__(self, gateway: Gateway) -> None:
        self.gw = gateway

    def __iter__(self) -> Any:
        return iter(self.gw.list_open_prs())


def _answered_implement_decision(facts: _Facts, number: int, comments: list[dict[str, Any]]) -> bool:
    """The PO's ``/unblock`` is an *``/implement`` answer* (``implement_answer.read_implement_answer``, #823, #1051):
    the story keeps its refinement. Open PRs that cannot be read give no answer (fail closed)."""

    try:
        found = implement_answer.read_implement_answer(facts.gw, facts, number, comments, _OpenPrs(facts.gw))  # type: ignore[arg-type]
    except GatewayError:
        return False
    return found is not None


def _evaluate(facts: _Facts, issue: dict[str, Any], kind: str, epics: dict[int, dict[str, Any]],
              parent: int | None) -> dict[str, Any]:  # fmt: skip
    number = int(issue["number"])
    entry: dict[str, Any] = {
        "number": number, "title": issue.get("title"), "type": kind, "prio": _label(_labels(issue), "prio:"),
        "executor": _executor(_labels(issue)), "epic": parent, "feature": None, "criterion_prefix": None, "record": None, "refinement": None,
        "decision_blocker": None, "dependency_blocker": None, "other_blocker": None, "dependencies": None, "files_affected": None, "refined": False, "ready": False,
        "stale": False, "unsorted": None, "urgency_recheck": None, "reasons": [],
    }  # fmt: skip
    if "body" not in issue:
        entry["reasons"] = ["unreadable: body"]
        return entry
    body = str(issue.get("body") or "").replace("\r\n", "\n")
    entry["files_affected"] = files_affected(body)  # read for every story: a running one needs no open Epic (#707)
    if parent is None:
        entry["reasons"] = ["no-parent"]
        return entry
    if parent not in epics:
        entry["reasons"] = ["parent-not-open-epic"]
        return entry
    group = _match(_FEATURE_GROUP, body)
    entry["feature"] = int(group) if group and kind in STORY_TYPES else None
    if kind == "feature":
        entry["criterion_prefix"] = (_match(_CRITERION_PREFIX, body) or "").upper() or None
    spec = epics[parent]["spec"]
    try:
        entry["record"] = facts.record(body, parent, spec)
        comments = facts.gw.list_comments(number)
    except _Unreadable as exc:
        entry["reasons"] = [f"unreadable: {exc}"]
        return entry
    except GatewayError as exc:
        entry["reasons"] = [f"unreadable: {exc.step}"]
        return entry
    entry["refinement"] = facts.refinement(comments)
    entry["decision_blocker"] = facts.decision_blocker(comments)
    if kind in STORY_TYPES and entry["feature"] == CATCH_ALL_FEATURE:  # the scheduler's sort step (#999)
        entry["unsorted"] = not has_sort_entry(body) and entry["decision_blocker"]["state"] == "none"
        from .placement import urgency_recheck  # placement.py imports this module

        # A waiting weekly row with a newer counting comment: the scheduler's urgency re-check (#1173)
        entry["urgency_recheck"] = urgency_recheck({**issue, "body": body, "comments": comments}, po_login=facts.po_login)
    reasons: list[str] = []
    merged = spec["state"] == "merged"
    record = entry["record"]
    refined = True
    if merged and record["state"] != "current":
        refined = False
        reasons.append(f"record-{record['state']}")
    if entry["refinement"]["refine_check"] != "pass":
        refined = False
        reasons.append("no-passing-summary")
    elif kind in STORY_TYPES and facts.sorted_at(comments) > str(entry["refinement"]["created_at"] or ""):
        refined = False  # moved by a sort after its refinement: it waits under its new Feature (#1023)
        reasons.append("sorted-after-refinement")
    blocker = entry["decision_blocker"]
    if blocker["state"] == "open":
        refined = False
        reasons.append("open-decision-blocker")
    elif (blocker["state"] == "unblocked" and str(entry["refinement"]["created_at"] or "") <= blocker["unblocked_at"]
          and not _answered_implement_decision(facts, number, comments)):
        refined = False
        reasons.append("summary-before-unblock")
    entry["refined"] = refined
    entry["stale"] = merged and record["state"] in ("stale", "invalid")
    if kind in STORY_TYPES:
        entry["dependencies"] = facts.dependencies(body, number)
        deps = entry["dependencies"]
        if deps["state"] == "unreadable":
            reasons.append("dependencies-unreadable")
        for item in deps["items"]:
            if item["state"] == "open":
                reasons.append(f"blocked-by #{item['number']}")
            elif item["state"] != "closed":
                reasons.append(f"unresolvable #{item['number']}")
        unnumbered = unnumbered_dependencies(parse_sections(body)) if deps["state"] == "read" else []
        if unnumbered:
            reasons.append("dependency-without-issue")
        entry["dependency_blocker"] = facts.dependency_blocker(comments, entry["refinement"])
        dependency_blocked = entry["dependency_blocker"]["state"] == "open"
        if dependency_blocked:
            reasons.append("open-dependency-blocker")
        entry["other_blocker"] = facts.other_blocker(comments)
        other_blocked = entry["other_blocker"]["state"] == "open"
        if other_blocked:
            reasons.append("open-other-blocker")
        entry["ready"] = (
            refined and deps["state"] == "read" and all(i["state"] == "closed" for i in deps["items"])
            and not unnumbered and not dependency_blocked and not other_blocked
        )
    entry["reasons"] = reasons
    return entry


def read_facts(gateway: Gateway, repo: str, *, epic: int | None = None, env: Mapping[str, str] | None = None) -> Result:
    """Read the facts of every open Epic, Feature and story (or of one Epic and the issues under it)."""

    facts = _Facts(gateway, os.environ if env is None else env)
    try:
        return _read(facts, epic)
    except GatewayError as exc:
        log(f"[FACTS] unreadable: {exc}")
        return Result(OPERATION, "unreadable", error=str(exc), fields={"epics": [], "issues": []}, block=BLOCK)


def _read(facts: _Facts, only_epic: int | None) -> Result:
    open_issues = [i for i in facts.gw.list_open_issues() if isinstance(i.get("number"), int)]
    from .admission import issue_type, native_type  # admission imports this module

    typed: list[tuple[dict[str, Any], str]] = []
    for issue in open_issues:
        type_labels = [label for label in _labels(issue) if label.startswith("type:")]
        if len(type_labels) > 1:  # left out by the rule below unless it is an Epic or Feature: named, not silent (#1086)
            log(f"[FACTS] #{issue['number']} has more than one type: label: {' '.join(type_labels)}")
        kind = issue_type(_labels(issue), native_type(issue))
        if kind:
            typed.append((issue, kind))

    epics: dict[int, dict[str, Any]] = {}
    for issue, kind in typed:
        if kind != "epic" or (only_epic is not None and issue["number"] != only_epic):
            continue
        number = int(issue["number"])
        spec = facts.spec(number)
        epics[number] = {"number": number, "title": issue.get("title"), "prio": _label(_labels(issue), "prio:"),
                         "spec": spec, "record": None, "stale": False}  # fmt: skip
        body = str(issue.get("body") or "").replace("\r\n", "\n")
        try:
            record = facts.record(body, number, spec)
        except _Unreadable as exc:
            record = {"state": "unreadable", "path": None, "commit": None, "reason": f"unreadable: {exc}"}
        epics[number]["record"] = record
        epics[number]["stale"] = spec["state"] == "merged" and record["state"] in ("stale", "invalid")
        try:
            comments = facts.gw.list_comments(number)
        except GatewayError as exc:
            log(f"[FACTS] epic #{number} unreadable: {exc.step}")
            epics[number].update(refinement=None, decision_blocker=None)
        else:
            epics[number].update(refinement=facts.refinement(comments), decision_blocker=facts.decision_blocker(comments))

    issues: list[dict[str, Any]] = []
    for issue, kind in typed:
        if kind == "epic":
            continue
        body = str(issue.get("body") or "")
        parent = _match(_PARENT_EPIC, body)
        parent_number = int(parent) if parent else None
        if only_epic is not None and parent_number != only_epic:
            continue
        issues.append(_evaluate(facts, issue, kind, epics, parent_number))

    for number, entry in epics.items():
        if entry["spec"]["state"] != "merged":
            log(f"[FACTS] epic #{number} spec={entry['spec']['state']} expected specs/{number}-*/spec.md: {entry['spec']['reason']}")
    for entry in issues:
        flag = lambda value: "yes" if value else "no"  # noqa: E731
        log(f"[FACTS] #{entry['number']} {entry['type']} refined={flag(entry['refined'])} ready={flag(entry['ready'])} "
            f"stale={flag(entry['stale'])} {', '.join(entry['reasons'])}".rstrip())  # fmt: skip
    return Result(OPERATION, "read", fields={"epics": list(epics.values()), "issues": issues}, block=BLOCK)
