"""Run-only test rule of `scripts/refine-check`: test files that run a changed file must be listed (issue #738).

Stdlib-only, loadable by path. A pure function of the listed paths and a mapping of test source
path to text; it runs no test. A test source reaches a changed file when it imports the module,
loads or runs it by path, or imports a `tests/` module that does (a chain of `tests/` imports is
followed; imports inside `src/` are not).
"""

from __future__ import annotations

import ast
import posixpath
import re

_RUNS = re.compile(
    r"\b(?:subprocess|runpy|SourceFileLoader|spec_from_file_location|exec_module|Popen|check_output|check_call)\b"
    r"|\bos\.system\b|\b(?:\w*_)?(?:run|invoke|execute)\w*\(")
_SHELL_READS = ("grep", "cat", "wc", "sed", "head", "tail", "diff", "echo", "printf", "ls", "stat", "git")
_SHELL_SOURCE = re.compile(r"(?:^|[\s;&|(])(?:source|\.|bash|sh)\s+[\"']?(?:\$\{?\w+\}?/)?(tests/[\w./-]+)")


def _chain(node: ast.AST) -> tuple[list[str], bool]:
    """String parts of a `a / "b" / "c"` chain, and whether its head is a plain string."""
    parts: list[str] = []
    while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        if isinstance(node.right, ast.Constant) and isinstance(node.right.value, str):
            parts.append(node.right.value)
        node = node.left
    head = isinstance(node, ast.Constant) and isinstance(node.value, str)
    if head:
        parts.append(node.value)
    return parts[::-1], head


class _Refs(ast.NodeVisitor):
    """Path-like strings of a test source, each with the text of the function that holds it."""

    def __init__(self, text: str) -> None:
        self.text, self.scope, self.found = text, None, []

    def _add(self, path: str, suffix: bool) -> None:
        self.found.append((path, suffix, self.scope if self.scope is not None else self.text))

    def visit_FunctionDef(self, node) -> None:
        outer, self.scope = self.scope, ast.get_source_segment(self.text, node) or self.text
        self.generic_visit(node)
        self.scope = outer

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_Constant(self, node: ast.Constant) -> None:
        if isinstance(node.value, str) and "/" in node.value:
            self._add(node.value, False)

    def visit_BinOp(self, node: ast.BinOp) -> None:
        if isinstance(node.op, ast.Div):
            parts, head = _chain(node)
            if parts:
                self._add("/".join(parts), not head)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        name = ast.unparse(node.func)
        if name.endswith("join") and node.args and all(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in node.args):
            self._add("/".join(a.value for a in node.args), True)
        self.generic_visit(node)


def _names(path: str, node: ast.AST) -> list[tuple[str, list[str]]]:
    """(dotted module, imported names) of each import statement; a relative import is made absolute from `path`."""
    found = []
    for item in ast.walk(node):
        if isinstance(item, ast.Import):
            found += [(alias.name, []) for alias in item.names]
        elif isinstance(item, ast.ImportFrom):
            module = item.module or ""
            if item.level:
                base = posixpath.dirname(path).split("/")
                base = base[:len(base) - (item.level - 1)]
                module = ".".join(base + ([module] if module else []))
            found.append((module, [alias.name for alias in item.names]))
    return found


def _candidates(root: str, module: str, names: list[str]) -> list[str]:
    base = f"{root}{module.replace('.', '/')}"
    return [f"{base}.py", f"{base}/__init__.py", *(f"{base}/{n}.py" for n in names)]


def _python_facts(path: str, text: str, changed: set[str], known: set[str]) -> tuple[set[str], set[str]]:
    """Changed files this Python test source imports or runs, and the `tests/` sources it imports."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return set(), set()
    reached, helpers = set(), set()
    for module, names in _names(path, tree):
        reached |= {c for c in _candidates("src/", module, names) if c in changed}
        modules = [module] if not module.startswith("tests.") else [module, module[len("tests."):]]
        for mod in modules:
            helpers |= {c for root in ("tests/", "") for c in _candidates(root, mod, names) if c in known and c != path}
    refs = _Refs(text)
    refs.visit(tree)
    for ref, suffix, scope in refs.found:
        if _RUNS.search(scope):
            reached |= {c for c in changed if c == ref or ref.endswith("/" + c) or (c.endswith("/" + ref) and (suffix or "/" in ref))}
    return reached, helpers


def _shell_facts(path: str, text: str, changed: set[str], known: set[str]) -> tuple[set[str], set[str]]:
    reached = set()
    for line in text.splitlines():
        words = line.strip().removeprefix("if ").removeprefix("! ").split()
        if not words or words[0] in _SHELL_READS or words[0].startswith(("#", "[")) or words[0] == "test":
            continue
        reached |= {c for c in changed if re.search(r"(?<![\w.-])" + re.escape(c) + r"(?![\w-]|\.\w)", line)}
    helpers = {m for m in _SHELL_SOURCE.findall(text) if m in known and m != path}
    return reached, helpers


def run_only_tests(paths: list[str], sources: dict[str, str]) -> dict[str, str]:
    """Test source path -> one changed path it runs, for each test source that reaches a changed file."""
    changed = {p for p in paths if not p.startswith("tests/") and (p.startswith("scripts/") or (p.startswith("src/") and p.endswith(".py")))}
    known = set(sources)
    facts = {p: (_shell_facts if p.endswith(".sh") else _python_facts)(p, t, changed, known) for p, t in sources.items()}

    def reach(path: str, seen: frozenset = frozenset()) -> set[str]:
        direct, helpers = facts[path]
        return direct.union(*(reach(h, seen | {path}) for h in helpers if h not in seen))

    out = {}
    for path in sorted(sources):
        reached = reach(path)
        if reached:
            out[path] = sorted(reached)[0]
    return out


def evaluate(paths: list[str], sources: dict[str, str]) -> tuple[str, str]:
    """(status, detail): fail names each unlisted test file and the changed file it runs."""
    required = run_only_tests(paths, sources)
    missing = {t: c for t, c in required.items() if t not in set(paths)}
    if missing:
        return "fail", "; ".join(f"{t} runs {c}" for t, c in missing.items()) + "; list each as `- `tests/<file>` (runs `<changed path>`)`"
    return "pass", f"{len(required)} run-only test files listed"
