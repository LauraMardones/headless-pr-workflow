"""E4 check of Epic #566 (issue #605): every comment kind that asks the PO
to act is registered in ``docs/NEXT-STEP-KINDS.md`` and names its next step."""

# The check scans ``scripts/``, ``src/`` and ``.claude/commands/`` for the
# producers named by the inventory's markers. It fails when a producer is not
# registered, when a ``converted`` kind's example lacks one of the three parts
# (read by the shared parser of ``headless_pr_workflow.next_step``), when a kind
# is not marked as concerning an issue or PR or when a kind marked so has a next
# step without a number (issue #890), when a listed producer of a ``converted``
# kind does not show its next step with the command, the number, the place and
# what happens afterwards (issue #1093), and when the pending kinds below and
# the inventory's ``pending`` rows differ. A command-file producer names the
# part of the file that describes its comment, and only that part is read for
# the kind (issue #1095).
#

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import pytest

from headless_pr_workflow.next_step import NextStepError, normalize_where, parse_declaration, render


ROOT = Path(__file__).resolve().parents[1]
INVENTORY = "docs/NEXT-STEP-KINDS.md"
# #560 owns slack-failure-stop (issue #503): a Slack message that waits for the PO, outside Epic #566.
# #912 owns slack-catch-all-wait (issue #1014): a Slack message that waits for the PO, outside Epic #566.
# #1162 owns slack-placement-list (issue #1171): the weekly placement list that waits for the PO's reply.
FEATURES = {"#560", "#589", "#590", "#591", "#912", "#1162", "#1202"}
STATUSES = {"converted", "pending"}
CONCERNS = {"yes", "no"}

# Kinds whose producer is not converted yet. A converting story (#606, #607,
# #608, #607, #612, #613, Feature #591) removes its kinds here and marks them
# `converted` in the inventory.
PENDING_KINDS = frozenset({
    # Feature #591
})

# A string literal that starts a comment with the heading: the heading right
# after a quote, then an escaped "\n" or the end of the line (a shell string
# that goes on on the next line). A reader's `"## Blocked Declaration" in body`
# closes the quote right after the heading and does not match.
_BLOCKER_LITERAL = re.compile(r"""["']## Blocked Declaration(\\n|$)""")
_SESSION_BLOCKER = re.compile(r"Blocked Declaration|Blocked Status Protocol")
_SLACK_EVENT = re.compile(r"^ {8}([a-z_]+)\)\s*$")
_NEXT_ACTION = "Next action:"
_CLOSURE_REQUEST = 'Reply with exactly "yes"'
_SCANNED = ("scripts", "src", ".claude/commands")


@dataclass(frozen=True)
class Kind:
    name: str
    marker: str
    producers: tuple[str, ...]
    feature: str
    concerns: str
    status: str
    example: str
    # The part named after each producer's path (issue #1095), "" when none is named.
    parts: tuple[str, ...] = ()

    def part(self, path: str) -> str:
        return dict(zip(self.producers, self.parts)).get(path, "")


def _files(root: Path, top: str):
    base = root / top
    if not base.is_dir():
        return
    for path in sorted(base.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            yield path


def scan_producers(root: Path) -> set[tuple[str, str]]:
    """Every (marker, producer file) found under root by the inventory's markers."""
    found: set[tuple[str, str]] = set()
    for top in _SCANNED:
        for path in _files(root, top):
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            rel = path.relative_to(root).as_posix()
            lines = text.splitlines()
            if top == ".claude/commands":
                if path.suffix == ".md" and _SESSION_BLOCKER.search(text):
                    found.add(("blocker", rel))
            elif any(_BLOCKER_LITERAL.search(line) for line in lines):
                found.add(("blocker", rel))
            if _NEXT_ACTION in text:
                found.add(("next-action", rel))
            if _CLOSURE_REQUEST in text:
                found.add(("closure-request", rel))
            if rel == "scripts/slack-notify.sh":
                for line in lines:
                    match = _SLACK_EVENT.match(line)
                    if match:
                        found.add((f"slack:{match.group(1)}", rel))
    return found


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _section_rows(text: str, heading: str) -> list[list[str]]:
    start = text.index(f"\n## {heading}\n")
    end = text.find("\n## ", start + 1)
    section = text[start : end if end != -1 else len(text)]
    rows = [line for line in section.splitlines() if line.startswith("|")]
    return [_cells(row) for row in rows[2:]]


def _paths(cell: str) -> tuple[str, ...]:
    return tuple(re.findall(r"`([^`]+)`", cell))


def _named_parts(cell: str) -> tuple[str, ...]:
    """The part after each backticked path: `` `<path>` → <part> ``, read to the next path or the cell's end."""
    parts = []
    for match in re.finditer(r"`[^`]+`([^`]*)", cell):
        rest = match.group(1).strip()
        if rest.endswith(","):
            rest = rest[:-1].rstrip()
        parts.append(rest[1:].strip() if rest.startswith("→") else "")
    return tuple(parts)


def parse_inventory(text: str) -> tuple[list[Kind], set[tuple[str, str]]]:
    kinds = []
    for cells in _section_rows(text, "Kinds"):
        assert len(cells) == 7, f"a Kinds row needs seven cells: {cells}"
        name, marker, producers, feature, concerns, status, example = cells
        kinds.append(Kind(name, marker, _paths(producers), feature, concerns, status, example, _named_parts(producers)))
    excluded = set()
    for cells in _section_rows(text, "Not in scope"):
        assert len(cells) == 3, f"a Not in scope row needs three cells: {cells}"
        for path in _paths(cells[1]):
            excluded.add((cells[0], path))
    return kinds, excluded


def check_inventory(root: Path, text: str, pending: frozenset[str]) -> list[str]:
    """The E4 check; returns every failure, empty when the inventory is complete."""
    kinds, excluded = parse_inventory(text)
    failures = []
    names = [kind.name for kind in kinds]
    for name in sorted({n for n in names if names.count(n) > 1}):
        failures.append(f"kind {name} is listed twice")
    registered = set(excluded)
    for kind in kinds:
        registered.update((kind.marker, path) for path in kind.producers)
        if not kind.producers:
            failures.append(f"kind {kind.name} names no producer")
        if kind.feature not in FEATURES:
            failures.append(f"kind {kind.name} has feature {kind.feature}, not one of {sorted(FEATURES)}")
        if kind.concerns not in CONCERNS:
            failures.append(f"kind {kind.name} has no marking: concerns {kind.concerns!r}, not yes or no")
        if kind.status not in STATUSES:
            failures.append(f"kind {kind.name} has status {kind.status}, not converted or pending")
        if not kind.example:
            failures.append(f"kind {kind.name} has no example")
        if kind.status == "converted":
            try:
                steps = parse_declaration(kind.example.replace("``", "").strip())
            except NextStepError as exc:
                failures.append(f"converted kind {kind.name}: {exc}")
            else:
                if not steps:
                    failures.append(f"converted kind {kind.name}: the example has no next step")
                elif kind.concerns == "yes" and any(step.number is None for step in steps.values()):
                    failures.append(f"converted kind {kind.name} concerns an issue or PR: its next step has no number")
    for marker, path in sorted(registered):
        if not (root / path).is_file():
            failures.append(f"registered producer {path} ({marker}) does not exist")
    for marker, path in sorted(scan_producers(root) - registered):
        failures.append(f"producer {path} ({marker}) is not registered in {INVENTORY}")
    failures.extend(check_producers(root, kinds))
    listed_pending = {kind.name for kind in kinds if kind.status == "pending"}
    for name in sorted(listed_pending - pending):
        failures.append(f"pending kind {name} is not named in the check's pending list")
    for name in sorted(pending - listed_pending):
        failures.append(f"the pending list names {name}, which is not a pending kind of {INVENTORY}")
    return failures


# Issue #1093: how a listed producer file shows its next step.
_PARTS = ("the command", "the number", "the place", "what happens afterwards")
# A call is read to the end of its line: `hpw next-step render` or the flags after `rendered with`.
_CALL = re.compile(r"(?:next-step render|rendered with)(.*)")
_SHARED_SOURCE = re.compile(r"next-step render|next_step\.render|^\s*(?:from|import)\s+\S*next_step\b", re.MULTILINE)
# A producer that only forwards a line its caller rendered shows it by this field.
FORWARDING = {"scripts/slack-notify.sh": "next_step", "scripts/session-summary.sh": "--next-step"}


def _flag_values(call: str, flag: str) -> list[str]:
    pattern = rf"{re.escape(flag)}\s+(?:'([^']*)'|\"([^\"]*)\"|(\S+))"
    return ["".join(group or "" for group in match.groups()).strip("`,;.") for match in re.finditer(pattern, call)]


def _is_place(value: str, places: set[str]) -> bool:
    if value.startswith("<"):
        return True
    try:
        return normalize_where(value) in places
    except NextStepError:
        return False


def missing_parts(path: str, text: str, kind: Kind) -> list[str]:
    """The parts of the next step a producer text of a converted kind does not show.

    For a command file the text is the named part of the file, not the whole file."""
    if path in FORWARDING:
        return [] if FORWARDING[path] in text else list(_PARTS)
    if not path.endswith(".md"):
        return [] if _SHARED_SOURCE.search(text) else list(_PARTS)
    steps = parse_declaration(kind.example.replace("``", "").strip()).values()
    commands = {step.command.split()[0] for step in steps}
    places = {step.where for step in steps}
    shown = dict.fromkeys(_PARTS, kind.concerns != "yes")
    for line in text.splitlines():
        for match in _CALL.finditer(line):
            call = match.group(1)
            shown["the command"] |= any(v.startswith("<") or v.split()[0] in commands for v in _flag_values(call, "--command") if v)
            shown["the number"] |= bool(_flag_values(call, "--number"))
            shown["the place"] |= any(_is_place(v, places) for v in _flag_values(call, "--where"))
            shown["what happens afterwards"] |= bool(_flag_values(call, "--then"))
    return [part for part in _PARTS if not shown[part]]


# Issue #1095: the part of a command file that describes one comment.
_FENCE = re.compile(r"^\s*(```|~~~)")
_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_ITEM = re.compile(r"^(\s*)(?:[-*+]|\d+[.)])\s+(.*)$")


def _label(item: str) -> str:
    """A list item's leading label: its bold opening text without the colon, else the text before ` (` or `:`."""
    bold = re.match(r"\*\*(.+?)\*\*", item)
    if bold:
        return bold.group(1).strip().rstrip(":").strip()
    cuts = [i for i in (item.find(" ("), item.find(":")) if i != -1]
    return item[: min(cuts)].strip() if cuts else item.strip()


def find_parts(text: str, name: str) -> list[str]:
    """Every part of a command file named `name`: a heading by its title, or a list item by its leading label.

    A heading part ends at the next heading of the same or a higher level; a list-item
    part at the next item at the same or a lower indentation, or at the next heading.
    Lines inside a fenced code block are never a part and never end one."""
    lines = text.splitlines()
    marks = []  # (line index, "heading" or "item", level or indentation, name)
    fenced = False
    for index, line in enumerate(lines):
        if _FENCE.match(line):
            fenced = not fenced
            continue
        if fenced:
            continue
        heading = _HEADING.match(line)
        if heading:
            marks.append((index, "heading", len(heading.group(1)), heading.group(2)))
            continue
        item = _ITEM.match(line)
        if item:
            marks.append((index, "item", len(item.group(1).expandtabs(4)), _label(item.group(2))))
    parts = []
    for position, (index, form, depth, title) in enumerate(marks):
        if title != name:
            continue
        end = len(lines)
        for later, later_form, later_depth, _ in marks[position + 1 :]:
            if later_form == "heading" and (form == "item" or later_depth <= depth):
                end = later
                break
            if form == "item" and later_form == "item" and later_depth <= depth:
                end = later
                break
        parts.append("\n".join(lines[index:end]))
    return parts


def producer_failures(path: str, text: str, kind: Kind) -> list[str]:
    """The failures of one producer file of a converted kind; a command file is read by its named part."""
    if not (path.endswith(".md") and path.startswith(".claude/commands/")):
        return [f"producer {path} of kind {kind.name} lacks {part}" for part in missing_parts(path, text, kind)]
    name = kind.part(path)
    if not name:
        return [f"producer {path} of kind {kind.name} names no part"]
    found = find_parts(text, name)
    if not found:
        return [f"producer {path} → {name} of kind {kind.name} matches no part of the file"]
    if len(found) > 1:
        return [f"producer {path} → {name} of kind {kind.name} matches {len(found)} parts of the file"]
    return [f"producer {path} → {name} of kind {kind.name} lacks {part}" for part in missing_parts(path, found[0], kind)]


def check_producers(root: Path, kinds: list[Kind]) -> list[str]:
    """One failure per producer, converted kind and missing part; each file is read once."""
    texts: dict[str, str] = {}
    failures = []
    for kind in kinds:
        if kind.status != "converted":
            continue
        try:
            parse_declaration(kind.example.replace("``", "").strip())
        except NextStepError:
            continue  # the example's own failure is reported by check_inventory
        for path in kind.producers:
            if path not in texts:
                file = root / path
                texts[path] = file.read_text(encoding="utf-8") if file.is_file() else ""
            failures.extend(producer_failures(path, texts[path], kind))
    return failures


def _inventory() -> str:
    return (ROOT / INVENTORY).read_text(encoding="utf-8")


def test_inventory_is_complete_on_this_checkout() -> None:
    assert check_inventory(ROOT, _inventory(), PENDING_KINDS) == []


def test_inventory_covers_every_comment_kind_group_of_the_epic() -> None:
    kinds, _ = parse_inventory(_inventory())
    markers = {kind.marker for kind in kinds}

    assert {"blocker", "next-action", "closure-request"} <= markers
    assert {"slack:po_blocker", "slack:decision_blocker"} <= markers
    assert {kind.feature for kind in kinds} == FEATURES


def test_scan_finds_the_known_producers_and_skips_readers() -> None:
    found = scan_producers(ROOT)

    for path in (
        # Issue #684: the dispatcher's blocker after a failed step is written by
        # session_blocker.py; dispatcher-invoke.sh only posts it.
        "src/headless_pr_workflow/dispatcher/session_blocker.py",
        "src/headless_pr_workflow/codex_review_bookkeeping.py",
        "src/headless_pr_workflow/dispatcher/codex_worker.py",
        ".claude/commands/implement.md",
    ):
        assert ("blocker", path) in found
    for reader in (
        "scripts/dispatcher-notify-retry.sh",
        "scripts/lib/conflict-round.sh",
        "scripts/lib/decision-blocker.sh",
        "src/headless_pr_workflow/dispatcher/facts.py",
        "src/headless_pr_workflow/dispatcher/status.py",
    ):
        assert ("blocker", reader) not in found


# A producer file that shows every part of its next step, whatever its file type.
_COMPLETE_PRODUCER = "hpw next-step render --command <command> --number <n> --where <where> --then <outcome> next_step --next-step\n"


def _synthetic_root(tmp_path: Path) -> Path:
    kinds, excluded = parse_inventory(_inventory())
    named: dict[str, set[str]] = {path: set() for _, path in excluded}
    for kind in kinds:
        for path in kind.producers:
            named.setdefault(path, set()).add(kind.part(path))
    for path, parts in named.items():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        # A command file gets each part its kinds name, as a heading that holds a complete call (issue #1095).
        body = "".join(f"## {part}\n{_COMPLETE_PRODUCER}" for part in sorted(parts) if part)
        target.write_text(body or _COMPLETE_PRODUCER, encoding="utf-8")
    return tmp_path


def test_check_fails_on_a_synthetic_unregistered_producer(tmp_path: Path) -> None:
    root = _synthetic_root(tmp_path)
    producer = root / "scripts" / "new-producer.sh"
    producer.write_text('post_comment "$n" "## Blocked Declaration\nType: external\n"\n', encoding="utf-8")

    failures = check_inventory(root, _inventory(), PENDING_KINDS)

    assert failures == [f"producer scripts/new-producer.sh (blocker) is not registered in {INVENTORY}"]


@pytest.mark.parametrize(
    "line",
    [
        'body = "Next action: run /refine 12\\n"',
        "        new_event)",
        "echo 'Reply with exactly \"yes\" to confirm'",
    ],
)
def test_check_fails_on_each_other_synthetic_marker(tmp_path: Path, line: str) -> None:
    root = _synthetic_root(tmp_path)
    if line.strip().endswith(")"):
        (root / "scripts" / "slack-notify.sh").write_text(f"{_COMPLETE_PRODUCER}case $event in\n{line}\n", encoding="utf-8")
    else:
        (root / "src" / "new_producer.py").parent.mkdir(parents=True, exist_ok=True)
        (root / "src" / "new_producer.py").write_text(line + "\n", encoding="utf-8")

    failures = check_inventory(root, _inventory(), PENDING_KINDS)

    assert len(failures) == 1 and "is not registered" in failures[0]


_GOOD_STEP = render("/implement", 605, "Claude Code or Codex", "the story starts")


def _with_converted_kind(example: str, concerns: str = "yes") -> str:
    row = f"| synthetic-kind | blocker | `scripts/dispatcher-invoke.sh` | #589 | {concerns} | converted | {example} |\n"
    text = _inventory()
    anchor = text.index("\n## Not in scope")
    return text[:anchor].rstrip("\n") + "\n" + row + text[anchor:]


def test_check_passes_on_a_synthetic_converted_kind_with_all_parts() -> None:
    assert check_inventory(ROOT, _with_converted_kind(_GOOD_STEP), PENDING_KINDS) == []


@pytest.mark.parametrize(
    "example",
    [
        _GOOD_STEP.replace("`/implement 605`", "`/implement`"),
        _GOOD_STEP.replace(" in Claude Code or Codex", ""),
        _GOOD_STEP.split("; then")[0] + ".",
        "Unblocked when: the PO decides",
    ],
    ids=["no-number", "no-place", "no-outcome", "no-next-step"],
)
def test_check_fails_on_a_synthetic_converted_kind_missing_a_part(example: str) -> None:
    failures = check_inventory(ROOT, _with_converted_kind(example), PENDING_KINDS)

    assert len(failures) == 1 and failures[0].startswith("converted kind synthetic-kind:")


def test_session_blocker_kinds_and_the_decision_message_are_converted() -> None:
    # Issue #608: the session blockers and the Slack decision_blocker message
    # carry the next step; none of them is pending any more.
    kinds, _ = parse_inventory(_inventory())
    converted_by_608 = {
        "refine-decision-blocker", "implement-decision-blocker", "implement-conflict-blocker",
        "implement-other-blocker", "implement-waiver-blocker", "review-decision-blocker",
        "review-waiver-blocker", "slack-decision-blocker",
    }
    status = {kind.name: kind.status for kind in kinds}
    assert {name: status[name] for name in converted_by_608} == dict.fromkeys(converted_by_608, "converted")
    assert not converted_by_608 & PENDING_KINDS


def _with_pending_kind() -> str:
    # Synthetic fixture: no real kind is pending any more, so the pending row is added here.
    row = "| synthetic-pending | blocker | `scripts/dispatcher-invoke.sh` | #589 | yes | pending | not converted yet |\n"
    text = _inventory()
    anchor = text.index("\n## Not in scope")
    return text[:anchor].rstrip("\n") + "\n" + row + text[anchor:]


def test_check_fails_when_a_pending_kind_is_not_listed_by_name() -> None:
    failures = check_inventory(ROOT, _with_pending_kind(), PENDING_KINDS)

    assert failures == ["pending kind synthetic-pending is not named in the check's pending list"]


def test_check_fails_when_the_pending_list_names_a_converted_kind() -> None:
    failures = check_inventory(ROOT, _with_converted_kind(_GOOD_STEP), PENDING_KINDS | {"synthetic-kind"})

    assert failures == [f"the pending list names synthetic-kind, which is not a pending kind of {INVENTORY}"]


_SESSION_BLOCKER_PRODUCER = "# ── The blocker after a failed step (issue #684)"


@pytest.mark.parametrize(
    "path",
    [
        "src/headless_pr_workflow/dispatcher",
        "scripts/dispatcher-notify-retry.sh",
    ],
)
def test_declaration_readers_do_not_read_the_changed_field(path: str) -> None:
    # The readers use Type:, Declared by:, Unblocked when: and the /unblock
    # line only; neither the former Resume instruction field nor the new
    # Next step field is read (issue #605 → Assumptions), except that the
    # notify-retry scan reads Next step (issue #606).
    base = ROOT / path
    # codex_worker.py is a producer (fix_round_blocker, converted by #607), not a reader.
    files = sorted(f for f in base.rglob("*.py") if f.name != "codex_worker.py") if base.is_dir() else [base]
    assert files
    for file in files:
        text = file.read_text(encoding="utf-8")
        if file.name == "session_blocker.py":
            # Issue #684: the module reads declarations above its producer
            # section and writes the failed-step blocker inside it; only the
            # reader part is held to this rule.
            assert _SESSION_BLOCKER_PRODUCER in text
            text = text.split(_SESSION_BLOCKER_PRODUCER)[0]
        # scripts/dispatcher-notify-retry.sh reads the Next step line of a job
        # declaration into the po_blocker context (issue #606), and the
        # /implement answer rule reads the chosen option's Next step <letter>:
        # line to leave out a /spec option (issue #823, Feature #878 → F4.1), and
        # the placement rule copies every Next step <letter>: line into the weekly
        # list and checks a reply's letter against them (issue #1170, Feature #1162).
        reads_next_step = file.name in ("dispatcher-notify-retry.sh", "implement_answer.py", "placement.py")
        labels = ("Resume instruction",) if reads_next_step else ("Resume instruction", "Next step")
        for label in labels:
            assert label not in text, f"{file.relative_to(ROOT)} reads {label}"


# --- Issue #890: the number guard and the marking ------------------------------

_TERMINAL_STEP = render("gh run list --limit 5", None, "a terminal", "the PO sees the runs")


def test_check_fails_on_a_synthetic_kind_that_concerns_an_issue_or_pr_without_a_number() -> None:
    failures = check_inventory(ROOT, _with_converted_kind(_TERMINAL_STEP, "yes"), PENDING_KINDS)

    assert failures == ["converted kind synthetic-kind concerns an issue or PR: its next step has no number"]


def test_check_passes_on_a_synthetic_kind_that_concerns_none_without_a_number() -> None:
    assert check_inventory(ROOT, _with_converted_kind(_TERMINAL_STEP, "no"), PENDING_KINDS) == []


@pytest.mark.parametrize("concerns", ["", "maybe", "-"])
def test_check_fails_on_a_row_without_the_marking(concerns: str) -> None:
    failures = check_inventory(ROOT, _with_converted_kind(_GOOD_STEP, concerns), PENDING_KINDS)

    assert failures == [f"kind synthetic-kind has no marking: concerns {concerns!r}, not yes or no"]


def test_every_kind_is_marked_and_the_trigger_kind_concerns_none() -> None:
    kinds, _ = parse_inventory(_inventory())
    by_name = {kind.name: kind for kind in kinds}

    assert {kind.concerns for kind in kinds} <= CONCERNS
    assert by_name["slack-dispatch-trigger-stopped"].concerns == "no"
    assert by_name["slack-dispatch-trigger-stopped"].status == "converted"


def test_dispatcher_error_and_red_flow_health_are_not_in_scope_and_not_pending() -> None:
    kinds, excluded = parse_inventory(_inventory())

    assert {"slack:dispatcher_error", "slack:red_flow_health"} <= {marker for marker, _ in excluded}
    assert not {"slack-dispatcher-error", "slack-red-flow-health"} & {kind.name for kind in kinds}
    assert not {"slack-dispatcher-error", "slack-red-flow-health", "slack-dispatch-trigger-stopped"} & PENDING_KINDS


def test_the_refine_decision_blocker_example_shows_the_quoted_working_title() -> None:
    kind = next(k for k in parse_inventory(_inventory())[0] if k.name == "refine-decision-blocker")
    steps = parse_declaration(kind.example.replace("``", "").strip())

    assert ".claude/commands/catch-all-sort.md" in kind.producers
    assert [(s.option, s.command, s.where) for s in steps.values()] == [
        ("b", '/spec "Standing review of flaky tests"', "Claude Code or Codex")
    ]
    assert steps["b"].number is not None
    forms = _inventory().split("## Next-step text", 1)[1].split("\n## ", 1)[0]
    assert "hpw next-step render --command '/spec \"<working title>\"'" in forms



# Issue #1093: the per-producer check.
_SYNTHETIC_PRODUCER = "`.claude/commands/synthetic.md` → Synthetic comment"
_KIND_ROW = "| {name} | next-action | {producer} | #590 | {concerns} | converted | {example} |\n"
_COMPLETE_CALL = "## Synthetic comment\nNext action: made by `hpw next-step render --command /unblock --number <n> --where \"a reply on GitHub\" --then \"it resumes\"`\n"
_UNBLOCK_STEP = render("/unblock", 605, "a reply on GitHub", "the dispatcher resumes")


def _producer_failures(
    tmp_path: Path,
    body: str,
    concerns: str = "yes",
    example: str = _UNBLOCK_STEP,
    kinds: tuple[tuple[str, str], ...] = (("synthetic-kind", _SYNTHETIC_PRODUCER),),
) -> list[str]:
    root = _synthetic_root(tmp_path)
    (root / ".claude/commands").mkdir(parents=True, exist_ok=True)
    (root / ".claude/commands/synthetic.md").write_text(body, encoding="utf-8")
    text = _inventory()
    anchor = text.index("\n## Not in scope")
    rows = "".join(_KIND_ROW.format(name=name, producer=producer, concerns=concerns, example=example) for name, producer in kinds)
    return check_inventory(root, text[:anchor].rstrip("\n") + "\n" + rows + text[anchor:], PENDING_KINDS)


def _lacks(part: str) -> str:
    return f"producer .claude/commands/synthetic.md → Synthetic comment of kind synthetic-kind lacks {part}"


def test_a_command_file_with_a_complete_call_passes(tmp_path: Path) -> None:
    assert _producer_failures(tmp_path, _COMPLETE_CALL) == []


@pytest.mark.parametrize(
    ("flag", "part"),
    [
        ("--command /unblock ", "the command"),
        ("--number <n> ", "the number"),
        ('--where "a reply on GitHub" ', "the place"),
        ('--then "it resumes"', "what happens afterwards"),
    ],
)
def test_a_command_file_lacking_a_flag_fails_with_the_part(tmp_path: Path, flag: str, part: str) -> None:
    body = _COMPLETE_CALL.replace(flag, "")

    assert _producer_failures(tmp_path, body) == [_lacks(part)]


def test_a_command_file_lacking_two_parts_fails_once_per_part(tmp_path: Path) -> None:
    body = _COMPLETE_CALL.replace("--number <n> ", "").replace('--where "a reply on GitHub" ', "")

    assert _producer_failures(tmp_path, body) == [_lacks("the number"), _lacks("the place")]


def test_a_kind_that_concerns_no_issue_passes_without_a_number(tmp_path: Path) -> None:
    body = _COMPLETE_CALL.replace("--number <n> ", "")
    example = "Next step: run `gh run list` in a terminal; then you see the runs."

    assert _producer_failures(tmp_path, body, concerns="no", example=example) == []


def test_a_command_file_with_a_different_place_fails(tmp_path: Path) -> None:
    body = _COMPLETE_CALL.replace("a reply on GitHub", "Codex")

    assert _producer_failures(tmp_path, body) == [_lacks("the place")]


def test_a_command_file_that_points_to_refine_holds_no_call(tmp_path: Path) -> None:
    body = "## Synthetic comment\nNext action: made as in `.claude/commands/refine.md`, with `hpw next-step render`.\n"

    assert _producer_failures(tmp_path, body) == [_lacks(part) for part in _PARTS]


def test_the_catch_all_sort_text_before_the_1063_fix_fails() -> None:
    kinds, _ = parse_inventory(_inventory())
    kind = next(k for k in kinds if k.name == "refine-decision-summary")
    old = (ROOT / "tests/fixtures/catch-all-sort-7f2bd16.md").read_text(encoding="utf-8")
    path = ".claude/commands/catch-all-sort.md"

    # Issue #1095: the fixture is read by its Session Summary part, as the inventory names it.
    assert kind.part(path) == "Session Summary"
    assert producer_failures(path, old, kind) == [f"producer {path} → Session Summary of kind {kind.name} lacks {part}" for part in _PARTS]


def test_a_script_producer_without_the_shared_call_fails(tmp_path: Path) -> None:
    root = _synthetic_root(tmp_path)
    (root / "scripts/dispatcher-invoke.sh").write_text("echo hello\n", encoding="utf-8")

    failures = check_inventory(root, _inventory(), PENDING_KINDS)

    assert failures and all(f.startswith("producer scripts/dispatcher-invoke.sh of kind ") for f in failures)
    assert any(f.endswith(" lacks the command") for f in failures)


def test_a_forwarding_producer_without_its_field_fails(tmp_path: Path) -> None:
    root = _synthetic_root(tmp_path)
    (root / "scripts/session-summary.sh").write_text("echo hello\n", encoding="utf-8")

    failures = check_inventory(root, _inventory(), PENDING_KINDS)

    assert failures == [
        f"producer scripts/session-summary.sh of kind {name} lacks {part}"
        for name in ("implement-session-summary", "review-session-summary")
        for part in _PARTS
    ]


def test_the_document_describes_the_per_producer_check() -> None:
    text = _inventory()

    assert "producer <path> of kind <name> lacks <part>" in text
    for part in _PARTS:
        assert part in text
    for file_type in ("command file", "script or module", "forwarding producer"):
        assert file_type in text


# --- Issue #1095: each comment a command file describes is read by its part ---

_CALL_LINE = _COMPLETE_CALL.split("\n", 1)[1]
_SYNTHETIC = ".claude/commands/synthetic.md"


@pytest.mark.parametrize(
    ("producer", "body", "failure"),
    [
        (f"`{_SYNTHETIC}`", _COMPLETE_CALL, f"producer {_SYNTHETIC} of kind synthetic-kind names no part"),
        (_SYNTHETIC_PRODUCER, "## Another comment\n" + _CALL_LINE,
         f"producer {_SYNTHETIC} → Synthetic comment of kind synthetic-kind matches no part of the file"),
        (_SYNTHETIC_PRODUCER, _COMPLETE_CALL + "- **Synthetic comment:** the same name again\n",
         f"producer {_SYNTHETIC} → Synthetic comment of kind synthetic-kind matches 2 parts of the file"),
    ],
    ids=["no-part-named", "no-match", "more-than-one-match"],
)
def test_a_command_file_producer_that_names_no_single_part_fails(tmp_path: Path, producer: str, body: str, failure: str) -> None:
    assert _producer_failures(tmp_path, body, kinds=(("synthetic-kind", producer),)) == [failure]


def test_a_fenced_line_is_never_a_part_and_never_ends_one(tmp_path: Path) -> None:
    # As in catch-all-sort.md, whose Session Summary template holds a second `## Session Summary` line.
    body = "## Synthetic comment\n```\n## Synthetic comment\n- Synthetic comment: a template line\n```\n" + _CALL_LINE

    assert _producer_failures(tmp_path, body) == []


@pytest.mark.parametrize(
    ("text", "inside"),
    [
        ("## Synthetic comment\n### Sub\nCALL\n", True),
        ("## Synthetic comment\n## Next\nCALL\n", False),
        ("### Synthetic comment\n# Top\nCALL\n", False),
        ("- **Synthetic comment:** text\n  - nested item\n  CALL\n", True),
        ("- Synthetic comment: text\n- next item\nCALL\n", False),
        ("  - Synthetic comment (a note): text\n- outer item\nCALL\n", False),
        ("- Synthetic comment: text\n## Heading\nCALL\n", False),
        ("1. Synthetic comment: text\n   plain continuation\nCALL\n", True),
    ],
    ids=["lower-heading", "same-heading", "higher-heading", "nested-item", "same-item", "lower-indent-item", "item-then-heading", "numbered-item"],
)
def test_a_part_ends_at_the_next_heading_or_item_of_its_level(text: str, inside: bool) -> None:
    parts = find_parts(text, "Synthetic comment")

    assert len(parts) == 1
    assert ("CALL" in parts[0]) is inside


def test_two_comments_in_one_file_fail_only_for_the_part_without_a_call(tmp_path: Path) -> None:
    kinds = (
        ("synthetic-first", f"`{_SYNTHETIC}` → First comment"),
        ("synthetic-second", f"`{_SYNTHETIC}` → Second comment"),
    )
    failing = "## First comment\n" + _CALL_LINE + "## Second comment\nNext action: written by hand.\n"
    passing = "## First comment\n" + _CALL_LINE + "## Second comment\n" + _CALL_LINE

    assert _producer_failures(tmp_path, failing, kinds=kinds) == [
        f"producer {_SYNTHETIC} → Second comment of kind synthetic-second lacks {part}" for part in _PARTS
    ]
    assert _producer_failures(tmp_path, passing, kinds=kinds) == []


@pytest.mark.parametrize(
    ("flag", "failure"),
    [
        ("--command /unblock ", "producer .claude/commands/synthetic.md → Synthetic comment of kind synthetic-kind lacks the command"),
        ("--number <n> ", "producer .claude/commands/synthetic.md → Synthetic comment of kind synthetic-kind lacks the number"),
        ('--where "a reply on GitHub" ', "producer .claude/commands/synthetic.md → Synthetic comment of kind synthetic-kind lacks the place"),
        ('--then "it resumes"', "producer .claude/commands/synthetic.md → Synthetic comment of kind synthetic-kind lacks what happens afterwards"),
    ],
)
def test_each_missing_part_is_one_line_with_the_exact_text(tmp_path: Path, flag: str, failure: str) -> None:
    assert _producer_failures(tmp_path, _COMPLETE_CALL.replace(flag, "")) == [failure]


def test_catch_all_sort_without_its_session_summary_call_fails_for_that_part() -> None:
    path = ".claude/commands/catch-all-sort.md"
    kinds = {kind.name: kind for kind in parse_inventory(_inventory())[0]}
    summary, blocker = kinds["refine-decision-summary"], kinds["refine-decision-blocker"]
    text = (ROOT / path).read_text(encoding="utf-8")
    [part] = find_parts(text, "Session Summary")
    start = part.index("`hpw next-step render")
    end = part.index("` without its leading", start) + 1
    changed = text.replace(part, part[:start] + "the shared renderer" + part[end:])

    assert producer_failures(path, text, summary) == []
    assert producer_failures(path, changed, summary) == [
        f"producer {path} → Session Summary of kind refine-decision-summary lacks {part}" for part in _PARTS
    ]
    # The call for the decision options is still in the text, and its kind still passes.
    [options] = find_parts(changed, "Catch-all sort")
    assert "hpw next-step render" in options
    assert producer_failures(path, changed, blocker) == []


_OWN_CALL_GAPS = [
    *((f".claude/commands/refine-{name}.md", "refine-decision-blocker") for name in ("epic", "feature", "story", "task", "bug")),
    (".claude/commands/implement.md", "implement-waiver-blocker"),
    (".claude/commands/review.md", "review-waiver-blocker"),
]


@pytest.mark.parametrize(("path", "name"), _OWN_CALL_GAPS)
def test_the_fixed_producers_hold_their_own_call_in_the_named_part(path: str, name: str) -> None:
    kind = next(k for k in parse_inventory(_inventory())[0] if k.name == name)
    [part] = find_parts((ROOT / path).read_text(encoding="utf-8"), kind.part(path))

    assert "hpw next-step render --command" in part
    assert missing_parts(path, part, kind) == []


def test_every_command_file_producer_names_a_part() -> None:
    for kind in parse_inventory(_inventory())[0]:
        for path in kind.producers:
            if path.startswith(".claude/commands/"):
                assert kind.part(path), f"{kind.name}: {path} names no part"


def test_the_document_describes_the_per_comment_rule() -> None:
    check = _inventory().split("## Per-producer check", 1)[1].split("\n## ", 1)[0]

    assert "producer <path> → <part> of kind <name> lacks <missing>" in _inventory()
    for phrase in (
        "`` `<path>` → <part> ``",
        "a heading, by its title, or a list item, by its leading label",
        "ends at the next heading of the same or a higher level",
        "at the next item at the same or a lower indentation, or at the next heading",
        "fenced code block",
    ):
        assert phrase in check, phrase
    assert "A part is present when some call in the file carries it" not in _inventory()
