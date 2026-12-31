"""Guard against a second implementation of a registered dispatcher rule (issue #570)."""

# For each rule in ``rules.RULES`` the guard looks for a *definition* of one of the
# rule's markers (``def marker``, shell ``marker() {``, or an assignment
# ``marker=`` / ``marker =``) in the code under ``scripts/`` and ``src/``. A
# definition in a file the registry does not list for that rule is a new copy. A
# registered location whose file no longer contains its marker is stale: the copy
# was removed, so the registry must drop it and the allowlist only shrinks.
#
# Limits (see docs/DISPATCHER-DECISIONS.md): the match is on names, so a renamed
# copy, an inline copy with no named definition and a call to a marker are not
# found; a marker that is a generic word can match an unrelated definition, so
# register distinctive markers only.
#
# The pattern check (issue #1123) finds a copy by what the code does: each line of a
# file other than the rule's owner is matched against the rule's ``copy_patterns``.
# Comment lines, Python docstrings and lines that only write text (``echo``,
# ``printf``, ``print(``, a message to ``fail`` or ``die``) are skipped. A match in a
# listed ``copy_exceptions`` place (file and enclosing function) is allowed, and a
# listed place that matches nothing is stale. Text written very differently still
# passes; the guard is no parser.

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

from headless_pr_workflow.dispatcher.rules import RULES, Rule

SCAN_DIRS = ("scripts", "src")
REGISTRY = "src/headless_pr_workflow/dispatcher/rules.py"
GUARD = "src/headless_pr_workflow/dispatcher/rule_guard.py"
_WRITE_ONLY = re.compile(r"^\s*(?:echo|printf|die|fail|warn|log|print\(|sys\.std(?:out|err)\.write\(|raise\s)")
_PY_SCOPE = re.compile(r"\s*(?:async\s+)?(?:def|class)\s+(\w+)")
_PY_ASSIGN = re.compile(r"(\w+)\s*(?::[^=\n]+)?=(?!=)")
_SH_FUNCTION = re.compile(r"^\s*(?:function\s+)?([A-Za-z_][\w-]*)\s*\(\)|^\s*function\s+([A-Za-z_][\w-]*)")


def definition_pattern(marker: str) -> re.Pattern[str]:
    name = re.escape(marker)
    return re.compile(
        rf"\bdef\s+{name}\b"
        rf"|^[ \t]*(?:function\s+)?{name}[ \t]*\(\)\s*\{{"
        rf"|^[ \t]*function\s+{name}\b"
        rf"|^\s*(?:export\s+|readonly\s+|declare\s+-\w+\s+)?{name}\+?="
        rf"|^{name}\s*(?::[^=\n]+)?=(?!=)",
        re.MULTILINE,
    )


def code_files(root: Path) -> list[Path]:
    files: list[Path] = []
    for directory in SCAN_DIRS:
        for path in sorted((root / directory).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
                files.append(path)
    return files


def find_violations(root: Path, rules: Iterable[Rule] = RULES) -> list[str]:
    """Return one message per new copy and per stale allowlist entry."""
    files = {path.relative_to(root).as_posix(): path.read_text(encoding="utf-8", errors="replace")
             for path in code_files(root)}
    problems: list[str] = []
    for rule in rules:
        registered = {impl.path for impl in rule.implementations}
        for marker in sorted({impl.marker for impl in rule.implementations}):
            pattern = definition_pattern(marker)
            for rel, text in files.items():
                if rel in registered or rel == REGISTRY:
                    continue
                if pattern.search(text):
                    problems.append(f"{rule.name}: new copy: {rel} defines {marker!r} (owner {rule.owner})")
        for impl in rule.duplicates:
            path = root / impl.path
            if not path.is_file() or impl.marker not in path.read_text(encoding="utf-8", errors="replace"):
                problems.append(f"{rule.name}: stale allowlist entry: {impl.path} no longer contains {impl.marker!r}")
    return problems


def _is_python(rel: str, text: str) -> bool:
    return rel.endswith(".py") or text.startswith("#!") and "python" in text.split("\n", 1)[0]


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _python_scope(lines: list[str], i: int) -> str:
    """The innermost ``def`` or ``class`` around line ``i``, else the module-level name it assigns, else ``<module>``."""

    indent = _indent(lines[i])
    for j in range(i, -1, -1):
        line = lines[j]
        if not line.strip() or (j < i and _indent(line) >= indent):
            continue
        scope = _PY_SCOPE.match(line)
        if scope and j < i:
            return scope.group(1)
        if _indent(line) == 0:
            name = _PY_ASSIGN.match(line)
            return name.group(1) if name else "<module>"
        indent = _indent(line)
    return "<module>"


def _scanned_lines(rel: str, text: str) -> Iterable[tuple[int, str, str]]:
    """``(line number, enclosing function, line)`` for each line that can read text: no comment, docstring or write."""

    lines = text.split("\n")
    python = _is_python(rel, text)
    function, docstring = "<top>", False
    for i, line in enumerate(lines):
        stripped = line.strip()
        if python:
            inside = docstring
            if line.count('"""') % 2:
                docstring = not docstring
            if inside or stripped.startswith('"""'):
                continue
        else:
            found = _SH_FUNCTION.match(line)
            if found:
                function = found.group(1) or found.group(2)
            elif line.startswith("}"):
                function = "<top>"
        if not stripped or stripped.startswith("#") or _WRITE_ONLY.match(line):
            continue
        yield i + 1, (_python_scope(lines, i) if python else function), line


def find_pattern_copies(root: Path, rules: Iterable[Rule] = RULES) -> list[str]:
    """One message per line outside a rule's owner that matches its copy patterns, and per stale exception."""

    files = {path.relative_to(root).as_posix(): path.read_text(encoding="utf-8", errors="replace")
             for path in code_files(root)}
    problems: list[str] = []
    for rule in rules:
        if not rule.copy_patterns:
            continue
        patterns = [re.compile(p) for p in rule.copy_patterns]
        allowed = {(e.path, e.function): e for e in rule.copy_exceptions}
        used: set[tuple[str, str]] = set()
        for rel, text in files.items():
            if rel in (rule.owner, REGISTRY, GUARD):
                continue
            for number, function, line in _scanned_lines(rel, text):
                if not any(p.search(line) for p in patterns):
                    continue
                if (rel, function) in allowed:
                    used.add((rel, function))
                    continue
                problems.append(f"{rule.name}: copy by pattern: {rel}:{number} in {function} matches the rule "
                                f"(owner {rule.owner}): {line.strip()[:120]}")
        for key, exception in allowed.items():
            if key not in used:
                problems.append(f"{rule.name}: stale exception: {exception.path} {exception.function} no longer "
                                f"matches a copy pattern")
    return problems
