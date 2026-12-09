"""Shell-size ceiling for the dispatcher (issue #680, Epic #519, Feature #526).

Lines are counted as ``wc -l`` counts them: every newline, comments and blank lines included
(#680 → Decisions → Measurement method). The counted set is every ``scripts/dispatcher-*.sh``
plus every ``scripts/lib/*.sh`` file that one of them sources, read from their ``source`` lines,
so a new sourced library is counted without a change here.

The two ceilings are the final counts at the head of #686 (first set at #680, lowered by #682, #683, #684, #770, #685, #771, #772, #773, #774, #775, #776, #777, #778 and #779). A later story under Feature #526 may lower
a ceiling and never raise it. At the head of #686 ``dispatcher-invoke.sh`` is at its target and the
combined count is below its target; the ceilings are those final counts. Any other
counted file stays at or below 502 lines, so code cannot move from ``dispatcher-invoke.sh`` into
another shell file. ``docs/DISPATCHER-DECISIONS.md`` → Orchestration matrix and shell size
describes the measurement and the baselines.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = REPO_ROOT / "scripts"

INVOKE = "dispatcher-invoke.sh"
INVOKE_CEILING = 2881     # lines of dispatcher-invoke.sh at the head of #686 (final)
COMBINED_CEILING = 6081   # lines of the counted set at the head of #686 (final)
FILE_LIMIT = 502          # any other counted file
INVOKE_TARGET = 2895      # F2.5, met at #686
COMBINED_TARGET = 6976    # the combined count at 41217dc; the Epic ends below it

# `source "$SCRIPT_DIR/lib/x.sh"` or `. "$SCRIPT_DIR/lib/x.sh"`, quoted or not.
SOURCE_LINE = re.compile(r"""^\s*(?:source|\.)\s+["']?\$\{?SCRIPT_DIR\}?/lib/([\w.-]+\.sh)["']?\s*(?:#.*)?$""")


def line_count(path: Path) -> int:
    """Lines as ``wc -l`` counts them: the number of newline bytes."""
    return path.read_bytes().count(b"\n")


def sourced_libs(path: Path) -> list[str]:
    return [m.group(1) for line in path.read_text(encoding="utf-8").splitlines()
            if (m := SOURCE_LINE.match(line))]


def counted_files(scripts: Path) -> list[Path]:
    """``scripts/dispatcher-*.sh`` and every ``scripts/lib/*.sh`` they source, directly or through a library."""
    files = sorted(scripts.glob("dispatcher-*.sh"))
    seen = {path.name for path in files}
    queue = list(files)
    while queue:
        for name in sourced_libs(queue.pop(0)):
            lib = scripts / "lib" / name
            if f"lib/{name}" not in seen and lib.is_file():
                seen.add(f"lib/{name}")
                files.append(lib)
                queue.append(lib)
    return files


def size_violations(scripts: Path, invoke_ceiling: int = INVOKE_CEILING,
                    combined_ceiling: int = COMBINED_CEILING) -> list[str]:
    files = counted_files(scripts)
    counts = {path.relative_to(scripts).as_posix(): line_count(path) for path in files}
    problems = []
    invoke = counts.get(INVOKE, 0)
    if invoke > invoke_ceiling:
        problems.append(f"scripts/{INVOKE} has {invoke} lines, above its ceiling of {invoke_ceiling}; "
                        f"the target is at most {INVOKE_TARGET:,} lines")
    combined = sum(counts.values())
    if combined > combined_ceiling:
        problems.append(f"the counted dispatcher shell files have {combined} lines, above the ceiling of "
                        f"{combined_ceiling}; the target is a combined count below {COMBINED_TARGET:,}")
    for name, count in counts.items():
        if name != INVOKE and count > FILE_LIMIT:
            problems.append(f"scripts/{name} has {count} lines, above the limit of {FILE_LIMIT} for a "
                            f"counted shell file other than {INVOKE}")
    return problems


def test_dispatcher_shell_files_stay_within_their_ceilings():
    assert size_violations(SCRIPTS) == []


def test_the_counted_set_holds_the_dispatcher_scripts_and_the_libraries_they_source():
    names = [path.relative_to(SCRIPTS).as_posix() for path in counted_files(SCRIPTS)]
    assert INVOKE in names
    assert "dispatcher-poll.sh" in names
    assert "lib/in-flight.sh" in names
    assert all(name.startswith(("dispatcher-", "lib/")) for name in names)


def test_line_count_matches_wc_l(tmp_path):
    path = tmp_path / "x.sh"
    path.write_bytes(b"# comment\n\necho a\necho b")  # no final newline: wc -l counts 3
    assert line_count(path) == 3


def _tree(tmp_path: Path) -> Path:
    scripts = tmp_path / "scripts"
    (scripts / "lib").mkdir(parents=True)
    (scripts / INVOKE).write_text('source "$SCRIPT_DIR/lib/a.sh"\n' + "x\n" * 8, encoding="utf-8")
    (scripts / "dispatcher-poll.sh").write_text("x\n" * 5, encoding="utf-8")
    (scripts / "lib" / "a.sh").write_text("x\n" * 4, encoding="utf-8")
    (scripts / "lib" / "unsourced.sh").write_text("x\n" * 1000, encoding="utf-8")
    return scripts


def test_a_new_sourced_library_is_counted_without_a_test_change(tmp_path):
    scripts = _tree(tmp_path)
    assert [p.relative_to(scripts).as_posix() for p in counted_files(scripts)] == [
        INVOKE, "dispatcher-poll.sh", "lib/a.sh"]
    assert size_violations(scripts, invoke_ceiling=9, combined_ceiling=18) == []

    (scripts / "lib" / "new.sh").write_text("x\n" * 3, encoding="utf-8")
    with (scripts / "dispatcher-poll.sh").open("a", encoding="utf-8") as poll:
        poll.write('. "${SCRIPT_DIR}/lib/new.sh"  # the moved rule\n')
    assert "lib/new.sh" in [p.relative_to(scripts).as_posix() for p in counted_files(scripts)]
    assert size_violations(scripts, invoke_ceiling=9, combined_ceiling=18) == [
        "the counted dispatcher shell files have 22 lines, above the ceiling of 18; "
        "the target is a combined count below 6,976"]


def test_a_library_sourced_by_a_library_is_counted(tmp_path):
    scripts = _tree(tmp_path)
    (scripts / "lib" / "a.sh").write_text('source "$SCRIPT_DIR/lib/b.sh"\n', encoding="utf-8")
    (scripts / "lib" / "b.sh").write_text("x\n", encoding="utf-8")
    assert "lib/b.sh" in [p.relative_to(scripts).as_posix() for p in counted_files(scripts)]


def test_dispatcher_invoke_above_its_ceiling_fails_and_names_the_target(tmp_path):
    scripts = _tree(tmp_path)
    assert size_violations(scripts, invoke_ceiling=8, combined_ceiling=100) == [
        "scripts/dispatcher-invoke.sh has 9 lines, above its ceiling of 8; "
        "the target is at most 2,895 lines"]


def test_another_counted_file_above_502_lines_fails(tmp_path):
    scripts = _tree(tmp_path)
    (scripts / "lib" / "a.sh").write_text("x\n" * 503, encoding="utf-8")
    assert size_violations(scripts, invoke_ceiling=9, combined_ceiling=10_000) == [
        "scripts/lib/a.sh has 503 lines, above the limit of 502 for a counted shell file "
        "other than dispatcher-invoke.sh"]
    (scripts / "lib" / "a.sh").write_text("x\n" * 502, encoding="utf-8")
    assert size_violations(scripts, invoke_ceiling=9, combined_ceiling=10_000) == []
