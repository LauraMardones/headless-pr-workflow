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
_SHELL_READS = ("grep", "cat", "wc", "sed", "head", "tail", "diff", "echo", "printf", "ls", "stat", "git", "cmp", "awk", "rg", "file", "shellcheck")
_MODULE_RUN = re.compile(r"(?<!\S)-m\s+([A-Za-z_]\w*(?:\.\w+)*)")
_FORWARDING_SHIM = re.compile(_MODULE_RUN.pattern + r"""\s+\\?["']?\\?\$@""")  # program text a test writes to a file and runs
_ENV_PREFIX = re.compile(r"""^(?:\w+=(?:"[^"`]*"|'[^']*'|[^\s"'`(]*)\s+)+(?=[^\s#;&|])(?!\w+=)""")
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


_LAUNCHER = "scripts/<name>"


def _module_paths(module: str) -> list[str]:
    """Files that `python -m <module>` runs: the module, or the entry point of a package."""
    base = "src/" + module.replace(".", "/")
    return [f"{base}.py", f"{base}/__main__.py", f"{base}/__init__.py"]


def _reads_operands(items: list[ast.AST]) -> bool:
    """True for the words of a command that only reads its operands (`["cat", path]`, `["bash", "-n", path]`)."""
    words = [i.value if isinstance(i, ast.Constant) and isinstance(i.value, str) else None for i in items[:2]]
    first = (words[0] or "").rsplit("/", 1)[-1] if words else ""
    return first in _SHELL_READS or (first in ("bash", "sh") and words[1:] == ["-n"])


def _reads_only(command: str) -> bool:
    """The same for a command written as one string; a compound command is not judged."""
    words = command.split()
    return len(words) > 1 and words[0].rsplit("/", 1)[-1] in _SHELL_READS and not re.search(r"[;&|`\n]|\$\(", command)


def _dynamic_script(node: ast.BinOp) -> bool:
    """True for `<dir> / "scripts" / <name>` where the script name is a variable: a harness that runs any script."""
    left = node.left
    return (not (isinstance(node.right, ast.Constant) and isinstance(node.right.value, str))
            and isinstance(left, ast.BinOp) and isinstance(left.op, ast.Div)
            and isinstance(left.right, ast.Constant) and left.right.value == "scripts")


def _scan(node: ast.AST) -> tuple[list[tuple[str, bool]], set[str]]:
    """Path-like strings (with whether the path is a suffix) and variable names in `node`; reads of a file are skipped."""
    refs: list[tuple[str, bool]] = []
    names: set[str] = set()

    def walk(item: ast.AST) -> None:
        words = item.args if isinstance(item, ast.Call) else item.elts if isinstance(item, (ast.List, ast.Tuple)) else []
        if _reads_operands(words):
            return
        for flag, module in zip(words, words[1:]):
            if isinstance(flag, ast.Constant) and flag.value == "-m" and isinstance(module, ast.Constant):
                refs.extend((path, False) for path in _module_paths(str(module.value)))
        if isinstance(item, ast.Call):
            func = ast.unparse(item.func)
            if func.rsplit(".", 1)[-1] in _READS:
                return
            if func.endswith("join") and item.args and all(isinstance(a, ast.Constant) and isinstance(a.value, str) for a in item.args):
                refs.append(("/".join(a.value for a in item.args), True))
                return
        elif isinstance(item, ast.Constant):
            if isinstance(item.value, str) and not _reads_only(item.value):
                refs.extend((path, False) for module in _MODULE_RUN.findall(item.value) for path in _module_paths(module))
                if "/" in item.value:
                    refs.append((item.value, False))
            return
        elif isinstance(item, ast.Name):
            names.add(item.id)
        elif isinstance(item, ast.BinOp) and isinstance(item.op, ast.Div):
            if _dynamic_script(item):
                refs.append((_LAUNCHER, False))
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


def _own_nodes(scope: ast.AST):
    """Descendants of `scope` without entering a nested function; the nested function itself is yielded."""
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        item = stack.pop()
        yield item
        if not isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            stack.extend(ast.iter_child_nodes(item))


def _unpacked(target: ast.AST, value: ast.AST) -> list[tuple[ast.AST, ast.AST]]:
    """(target, value) pairs of an assignment; `a, b = x, y` is paired by position."""
    seq = (ast.Tuple, ast.List)
    if (isinstance(target, seq) and isinstance(value, seq) and len(target.elts) == len(value.elts)
            and not any(isinstance(e, ast.Starred) for e in [*target.elts, *value.elts])):
        return [pair for t, v in zip(target.elts, value.elts) for pair in _unpacked(t, v)]
    return [(target, value)]


def _decorator_values(node: ast.AST) -> list[tuple[str, ast.AST]]:
    """(argument name, value) pairs a pytest decorator supplies: each `parametrize` column goes to its own argument,
    and `fixture(params=...)` to `request`. Rows that are not written out in the decorator are not resolved."""
    if not isinstance(node, ast.Call):
        return []
    kind, keywords = ast.unparse(node.func).rsplit(".", 1)[-1], {k.arg: k.value for k in node.keywords}
    if kind == "fixture":
        return [("request", keywords["params"])] if "params" in keywords else []
    given = dict(zip(("argnames", "argvalues"), node.args)) | keywords
    if kind != "parametrize" or not {"argnames", "argvalues"} <= set(given):
        return []
    spec, values = given["argnames"], given["argvalues"]
    parts = spec.elts if isinstance(spec, (ast.Tuple, ast.List)) else [spec]
    names = [n.strip() for p in parts if isinstance(p, ast.Constant) for n in str(p.value).split(",") if n.strip()]
    if not isinstance(values, (ast.Tuple, ast.List)):
        return [(names[0], values)] if len(names) == 1 else []
    pairs: list[tuple[str, ast.AST]] = []
    for row in values.elts:
        if isinstance(row, ast.Call) and ast.unparse(row.func).rsplit(".", 1)[-1] == "param":
            cells = row.args
        elif len(names) > 1:
            cells = row.elts if isinstance(row, (ast.Tuple, ast.List)) else []
        else:
            cells = [row]
        pairs += zip(names, cells)
    return pairs


def _executed_refs(tree: ast.AST) -> list[tuple[str, bool]]:
    """Path references that feed an executing or loading call, directly or through a variable assigned from them
    in the same function (or the enclosing scopes); a variable of another function is a different binding."""
    found: list[tuple[str, bool]] = []

    def visit(scope: ast.AST, outer: list[dict]) -> None:
        bound: dict[str, tuple[list, set]] = {}
        calls, inner = [], []

        def bind(name: str, value: ast.AST) -> None:
            refs, names = _scan(value)
            entry = bound.setdefault(name, ([], set()))
            entry[0].extend(refs)
            entry[1].update(names)

        if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for name, value in (pair for d in scope.decorator_list for pair in _decorator_values(d)):
                bind(name, value)
        for item in _own_nodes(scope):
            if isinstance(item, (ast.Assign, ast.AnnAssign, ast.NamedExpr)) and item.value is not None:
                targets = item.targets if isinstance(item, ast.Assign) else [item.target]
                for target, value in (pair for t in targets for pair in _unpacked(t, item.value)):
                    for name in (n.id for n in ast.walk(target) if isinstance(n, ast.Name)):
                        bind(name, value)
            elif isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                inner.append(item)
            elif isinstance(item, ast.Call) and _RUNS.search(ast.unparse(item.func)):
                calls.append(item)
        chain = [bound, *outer]
        for call in calls:
            refs, names = _scan(call)
            found.extend(refs)
            seen: set[str] = set()
            while names:
                name = names.pop()
                if name in seen:
                    continue
                seen.add(name)
                entry = next((b[name] for b in chain if name in b), None)
                if entry:
                    found.extend(entry[0])
                    names |= entry[1]
        for fn in inner:
            visit(fn, chain)

    visit(tree, [])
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


def _script_names(tree: ast.AST, changed: set[str]) -> set[str]:
    """Changed scripts whose file name is passed as a string argument of a call (for a harness that runs it by name)."""
    return {f"scripts/{a.value}" for call in ast.walk(tree) if isinstance(call, ast.Call)
            for a in [*call.args, *(k.value for k in call.keywords)]
            if isinstance(a, ast.Constant) and isinstance(a.value, str) and re.search(r"[-.]", a.value)
            and f"scripts/{a.value}" in changed}


def _python_facts(path: str, text: str, changed: set[str], known: set[str]) -> tuple[set[str], set[str], bool, set[str]]:
    """Changed files this Python test source imports or runs, the `tests/` sources it imports,
    whether it runs a script it is given by name, and the changed scripts it names in calls."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return set(), set(), False, set()
    reached, helpers = set(), set()
    for module, names in _names(path, tree):
        reached |= {c for c in _candidates("src/", module, names) if c in changed}
        modules = [module] if not module.startswith("tests.") else [module, module[len("tests."):]]
        for mod in modules:
            helpers |= {c for root in ("tests/", "") for c in _candidates(root, mod, names) if c in known and c != path}
    launcher = False
    for item in ast.walk(tree):
        if isinstance(item, ast.Constant) and isinstance(item.value, str):
            reached |= {p for m in _FORWARDING_SHIM.findall(item.value) for p in _module_paths(m) if p in changed}
    for ref, suffix in _executed_refs(tree):
        if ref == _LAUNCHER:
            launcher = True
            continue
        if re.search(r"\s", ref):  # shell text given to `bash -c` or a shell call
            reached |= _shell_facts(path, ref, changed, known)[0]
        reached |= {c for c in changed if c == ref or ref.endswith("/" + c) or (c.endswith("/" + ref) and (suffix or "/" in ref))}
    return reached, helpers, launcher, _script_names(tree, changed)


def _mentions(changed: set[str], text: str) -> set[str]:
    return {c for c in changed if re.search(r"(?<![\w.-])" + re.escape(c) + r"(?![\w-]|\.\w)", text)}


def _shell_facts(path: str, text: str, changed: set[str], known: set[str]) -> tuple[set[str], set[str], bool, set[str]]:
    """A path counts when an executing line names it, or uses a variable that an earlier line assigned from it."""
    reached: set[str] = set()
    bound: dict[str, set[str]] = {}
    for line in text.splitlines():
        line = line.strip()
        for prefix in ("if ", "! ", "local ", "export ", "readonly ", "declare "):
            line = line.removeprefix(prefix)
        line = _ENV_PREFIX.sub("", line)
        assign = re.match(r"(\w+)=(.*)", line)
        if assign and not assign.group(2).startswith(("$(", "`")):
            bound[assign.group(1)] = _mentions(changed, assign.group(2)) | set().union(
                *(bound.get(v, set()) for v in re.findall(r"\$\{?(\w+)", assign.group(2))))
            continue
        if assign:
            line = assign.group(2).lstrip("$(`").strip()
        line = line.rsplit("<(", 1)[-1]
        line = re.sub(r"^(?:(?:done|then|do|else)\s+)?(?:<\s*)?(?:<\(|\$\(|`)?\s*", "", line)
        words = line.split()
        if not words or words[0] in _SHELL_READS or words[0].startswith(("#", "[", "-")) or words[0] == "test" or (words[0] in ("bash", "sh") and words[1:2] == ["-n"]):
            continue
        reached |= _mentions(changed, line) | {p for m in _MODULE_RUN.findall(line) for p in _module_paths(m) if p in changed}
        for var in re.findall(r"\$\{?(\w+)", line):
            reached |= bound.get(var, set())
    helpers = {m for m in _SHELL_SOURCE.findall(text) if m in known and m != path}
    return reached, helpers, False, set()


def run_only_tests(paths: list[str], sources: dict[str, str]) -> dict[str, str]:
    """Test source path -> one changed path it runs, for each test source that reaches a changed file."""
    changed = {p for p in paths if not p.startswith("tests/") and (p.startswith("scripts/") or (p.startswith("src/") and p.endswith(".py")))}
    known = set(sources)
    facts = {p: (_shell_facts if p.endswith(".sh") else _python_facts)(p, t, changed, known) for p, t in sources.items()}

    def launches(path: str, seen: frozenset = frozenset()) -> bool:
        return facts[path][2] or any(launches(h, seen | {path}) for h in facts[path][1] if h not in seen)

    def reach(path: str, seen: frozenset = frozenset()) -> set[str]:
        direct, helpers, _, named = facts[path]
        return (direct | (named if launches(path) else set())).union(*(reach(h, seen | {path}) for h in helpers if h not in seen))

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
