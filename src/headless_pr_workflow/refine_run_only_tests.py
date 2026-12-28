"""Run-only test rule of `scripts/refine-check`: test files that import a changed module must be listed (#738).

Stdlib-only, loadable by path, runs no test. A test source reaches a changed `src/` module when it imports it or a
`tests/` module that does (imports inside `src/` are not followed). Tests that only run a file are not found here.
"""

from __future__ import annotations

import ast
import posixpath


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


def run_only_tests(paths: list[str], sources: dict[str, str]) -> dict[str, str]:
    """Test source path -> one changed module it imports, for each test source that reaches a changed module."""
    changed = {p for p in paths if p.startswith("src/") and p.endswith(".py")}
    known = set(sources)
    imports = {p: _imported_modules(p, text) for p, text in sources.items() if p.endswith(".py")}
    direct = {p: _files("src/", modules, changed) for p, modules in imports.items()}
    helpers = {p: _files("tests/", modules, known) | _files("", modules, known) for p, modules in imports.items()}

    out = {}
    for path in sorted(imports):
        seen, todo = {path}, [path]
        while todo:
            new = helpers.get(todo.pop(), set()) - seen
            seen |= new
            todo += new
        reached = set().union(*(direct.get(p, set()) for p in seen))
        if reached:
            out[path] = min(reached)
    return out


def evaluate(paths: list[str], sources: dict[str, str]) -> tuple[str, str]:
    """(status, detail): fail names each unlisted test file and the changed module it imports."""
    required = run_only_tests(paths, sources)
    missing = {t: c for t, c in required.items() if t not in set(paths)}
    if missing:
        return "fail", "; ".join(f"{t} runs {c}" for t, c in missing.items()) + "; list each as `- `tests/<file>` (runs `<changed path>`)`"
    return "pass", f"{len(required)} run-only test files listed"
