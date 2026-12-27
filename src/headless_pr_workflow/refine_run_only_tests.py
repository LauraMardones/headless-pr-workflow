"""Run-only test rule of `scripts/refine-check`: test files that run a changed file must be listed (#738).

Stdlib-only, loadable by path; a pure function of the listed paths and a map of test source to text.
A test source reaches a changed file when it imports the module, loads or runs it by path, or imports
a `tests/` module that does (a chain is followed; imports inside `src/` are not). It runs no test.
"""

from __future__ import annotations

import ast
import posixpath
import re

_RUNS = re.compile(
    r"subprocess\.|runpy\.|SourceFileLoader|spec_from_file_location|exec_module|Popen|check_output|check_call"
    r"|os\.system|(?:^|[._])(?:run|invoke|execute)\w*$")
_READS = {"read_text", "read_bytes", "open", "exists", "is_file", "stat", "read"}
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


def _scan(node: ast.AST) -> tuple[list[tuple[str, bool]], set[str]]:
    """Path-like strings (with whether the path is a suffix) and variable names in `node`; reads of a file are skipped."""
    refs: list[tuple[str, bool]] = []
    names: set[str] = set()

    def walk(item: ast.AST) -> None:
        if isinstance(item, ast.Call):
            func = ast.unparse(item.func)
            if func.rsplit(".", 1)[-1] in _READS:
                return
            if func.endswith("join") and item.args and all(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in item.args):
                refs.append(("/".join(a.value for a in item.args), True))
                return
        elif isinstance(item, ast.Constant):
            if isinstance(item.value, str) and "/" in item.value:
                refs.append((item.value, False))
            return
        elif isinstance(item, ast.Name):
            names.add(item.id)
        elif isinstance(item, ast.BinOp) and isinstance(item.op, ast.Div):
            parts, head = _chain(item)
            if parts:
                refs.append(("/".join(parts), not head))
                while isinstance(item, ast.BinOp) and isinstance(item.op, ast.Div):
                    item = item.left
                if not isinstance(item, ast.Constant):
                    walk(item)
                return
        for child in ast.iter_child_nodes(item):
            walk(child)

    walk(node)
    return refs, names


def _executed_refs(tree: ast.AST) -> list[tuple[str, bool]]:
    """Path references that feed an executing or loading call, directly or through a variable assigned from them."""
    bound: dict[str, tuple[list, set]] = {}
    calls = []
    for item in ast.walk(tree):
        if isinstance(item, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and item.value is not None:
            targets = item.targets if isinstance(item, ast.Assign) else [item.target]
            refs, names = _scan(item.value)
            for target in targets:
                for name in (n.id for n in ast.walk(target) if isinstance(n, ast.Name)):
                    old = bound.setdefault(name, ([], set()))
                    old[0].extend(refs)
                    old[1].update(names)
        elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            refs = [r for d in item.decorator_list for r in _scan(d)[0]]
            args = item.args
            for arg in args.posonlyargs + args.args + args.kwonlyargs:
                bound.setdefault(arg.arg, ([], set()))[0].extend(refs)
        elif isinstance(item, ast.Call) and _RUNS.search(ast.unparse(item.func)):
            calls.append(item)
    found: list[tuple[str, bool]] = []
    for call in calls:
        refs, names = _scan(call)
        found += refs
        seen: set[str] = set()
        while names:
            name = names.pop()
            if name in seen or name not in bound:
                continue
            seen.add(name)
            found += bound[name][0]
            names |= bound[name][1]
    return found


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
    for ref, suffix in _executed_refs(tree):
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
