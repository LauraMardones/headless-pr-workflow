"""Run-only test rule of `scripts/refine-check`: test files that import or run a changed file are counted, not listed (#738, #1097, #1235).
Stdlib-only, loadable by path, runs no test. A test source reaches a changed file when it imports it, or names it (path,
file name, dotted module name) and also starts a program or loads a file; imports of `tests/` modules are followed.
Simple on purpose (Epic #418 E9): a test that starts no program or only reads the file is never required; any other
test that names a changed file may be, an allowed false alarm. No variable or scope is traced.
"""

from __future__ import annotations

import ast
import posixpath
import re


def _imported_modules(path: str, text: str) -> set[str]:
    """Dotted names a Python source imports, parent packages included; a relative import is made absolute from `path`."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return set()
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                base = posixpath.dirname(path).split("/")
                module = ".".join([*base[:len(base) - (node.level - 1)], *([module] if module else [])])
            found |= {module, *(f"{module}.{alias.name}" for alias in node.names)}  # a name may be a submodule
    return {name.rsplit(".", up)[0] for name in found for up in range(name.count(".") + 1)}


def _files(root: str, modules: set[str], known: set[str]) -> set[str]:
    """The files of `known` that hold one of `modules` under `root`."""
    bases = {root + module.replace(".", "/") for module in modules}
    return {path for base in bases for path in (f"{base}.py", f"{base}/__init__.py") if path in known}


# Python: a call that starts a program or loads a file (a harness `.run(...)` included). Reading text is not in it;
# `sh` and `bash` count as words, never as the extension or the stem of a file name (`x.sh`, `bash.py`).
_PY_STARTS = re.compile(
    r"subprocess|Popen|os\.(?:system|exec|spawn)|runpy|SourceFileLoader|spec_from_file_location|importlib|exec_module"
    r"|\.run\(|\.run_script\(|\.call\(|check_output|(?<![\w.])(?:ba)?sh(?![\w.])|\bpython3?\s+-m\b|[\"']-m[\"']"
)
# Shell: a line that only prints or reads a file does not run it.
_SH_READERS = {"grep", "egrep", "cat", "echo", "head", "tail", "wc", "test", "[", "[[", "ls", "diff"}


_SEARCHERS = {"search", "match", "fullmatch", "findall", "finditer", "count", "find", "startswith", "endswith"}


def _searched(node: ast.AST) -> list[ast.expr]:
    """Operands of a comparison, or the arguments of a call that only searches a text."""
    if isinstance(node, ast.Compare):
        return [node.left, *node.comparators]
    func = node.func  # type: ignore[attr-defined]
    return [*node.args] if isinstance(func, ast.Attribute) and func.attr in _SEARCHERS else []  # type: ignore[attr-defined]


def _without_compared_text(text: str) -> str:
    """`text` with each string literal that is only searched or compared blanked: an operand of a comparison
    (`assert "bash x" in script`) or an argument of `re.search(...)` or `.startswith(...)`. It has words to look for, so
    `sh`, `bash` and `python -m` in it start nothing. A string that is any other argument is kept."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return text
    lines = text.encode().split(b"\n")
    spans = sorted({(s.lineno, s.col_offset, s.end_lineno, s.end_col_offset)
                    for n in ast.walk(tree) if isinstance(n, (ast.Compare, ast.Call))
                    for s in (_searched(n))
                    if isinstance(s, ast.Constant) and isinstance(s.value, str) and s.end_lineno is not None},
                   reverse=True)
    for l1, c1, l2, c2 in spans:
        lines[l1 - 1:l2] = [lines[l1 - 1][:c1] + b" " + lines[l2 - 1][c2:]]
    return b"\n".join(lines).decode()


def _runnable(path: str) -> bool:
    return not path.startswith("tests/") and (path.startswith("scripts/") or path.endswith((".py", ".sh")))


def _names(path: str) -> list[str]:
    """Spellings of a changed file in a test: path, file name and, for a module under `src/`, its dotted name."""
    names = [path]
    if posixpath.basename(path) != "__init__.py":
        names.append(posixpath.basename(path))
    if path.startswith("src/") and path.endswith(".py"):
        dotted = path[len("src/"):-len(".py")].removesuffix("/__init__").replace("/", ".")
        names.append(dotted)
    folder = posixpath.basename(posixpath.dirname(path))
    if folder.endswith("-bin"):  # a test puts the folder on `PATH` through its variable, e.g. `$APP_TOKEN_BIN`
        names.append(folder.replace("-", "_").upper())
    return names


def _package_run(path: str) -> str:
    """Pattern of `-m <package>` for the `__main__.py` at `path` under `src/`, else empty; `-m pkg.module` is no match."""
    if not (path.startswith("src/") and path.endswith("/__main__.py")):
        return ""
    package = re.escape(path[len("src/"):-len("/__main__.py")].replace("/", "."))
    return rf"(?<![\w-])-m[\"']?[\s,]+[\"']?{package}(?![\w.])"


def _named(text: str, names: list[str]) -> bool:
    """A name counts as a word; a bare file name (no `.`, `-`, `_` or `/`, like `a` or `hpw`) only as joined parts."""
    for name in names:
        word = re.escape(name)
        if not re.search(r"[./_-]", name):
            parent = re.escape(posixpath.basename(posixpath.dirname(names[0])))
            if not re.search(rf"[\"']{parent}[\"']\s*[,/]\s*[\"']{word}[\"']", text):
                continue
        elif not re.search(rf"(?<![\w-]){word}(?![\w-])", text):
            continue
        return True
    return False


def _runs(path: str, text: str, changed: set[str]) -> set[str]:
    """Changed files that a test source names while it starts a program or loads a file."""
    if path.endswith(".py"):
        body, starts = text, bool(_PY_STARTS.search(_without_compared_text(text)))
    else:
        lines = [ln for ln in text.splitlines() if ln.split(None, 1)[:1] and ln.split(None, 1)[0] not in _SH_READERS
                 and not ln.lstrip().startswith("#")]
        body, starts = "\n".join(lines), True
    return {c for c in changed
            if (starts and _named(body, _names(c))) or (_package_run(c) and re.search(_package_run(c), body))}


def run_only_tests(paths: list[str], sources: dict[str, str]) -> dict[str, str]:
    """Test source path -> one changed file it imports or runs, for each test source that reaches a changed file."""
    changed = {p for p in paths if p.startswith("src/") and p.endswith(".py")}
    runnable = {p for p in paths if _runnable(p)}
    known = set(sources)
    imports = {p: _imported_modules(p, text) for p, text in sources.items() if p.endswith(".py")}
    direct = {p: _files("src/", modules, changed) for p, modules in imports.items()}
    runs = {p: _runs(p, text, runnable) for p, text in sources.items()}
    helpers = {p: _files("tests/", modules, known) | _files("", modules, known) for p, modules in imports.items()}

    out = {}
    for path in sorted(sources):
        seen, todo = {path}, [path]
        while todo:
            new = helpers.get(todo.pop(), set()) - seen
            seen |= new
            todo += new
        reached = set().union(*(direct.get(p, set()) | runs.get(p, set()) for p in seen))
        if reached:
            out[path] = min(reached)
    return out


_DECLARED = re.compile(r"^[ \t]*Run-only test files:[ \t]*(\d+)[ \t]*$", re.M)


def declared_numbers(section: str) -> list[int]:
    """The numbers of the `Run-only test files: <N>` lines of a `## Files affected` section."""
    return [int(n) for n in _DECLARED.findall(section.replace("\r\n", "\n"))]


def evaluate(paths: list[str], sources: dict[str, str], declared: list[int] | None = None) -> tuple[str, str]:
    """(status, detail): pass only when exactly one declared number equals the count of unlisted test files found."""
    required = run_only_tests(paths, sources)
    listed = set(paths)
    found = {t: c for t, c in required.items() if t not in listed}
    files = ", ".join(f"{t} runs {c}" for t, c in found.items()) or "none"
    if not declared:
        return "fail", f"missing 'Run-only test files: <N>' line; found {len(found)}: {files}"
    if len(declared) > 1:
        return "fail", f"'Run-only test files:' line repeated ({len(declared)} times); found {len(found)}: {files}"
    if declared[0] != len(found):
        return "fail", f"declared {declared[0]}, found {len(found)}: {files}"
    return "pass", f"{len(found)} run-only test files, as declared"
