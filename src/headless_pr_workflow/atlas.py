"""Atlas check and map generator: file descriptions and folder maps (stdlib-only).

Reads <root>/.hpw/atlas.json; check, generate and report: python -m headless_pr_workflow.atlas
Exit 0 pass, 1 a gap (check), 2 the config, the git file list or a map is unreadable.
A folder map that is also the system map is hand-written: generate skips it.
"""

import argparse
import ast
import fnmatch
import json
import posixpath
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

START_MARKER = "<!-- atlas:generated:start -->"
END_MARKER = "<!-- atlas:generated:end -->"
DEFAULT_MAP_NAME = "ATLAS.md"
MAX_DESCRIPTION_LINES = 5
GENERATE_FIX = "run python -m headless_pr_workflow.atlas generate"

_SHELL_EXTENSIONS = {".sh", ".bash", ".ps1"}
_SHELL_INTERPRETERS = {"sh", "bash", "pwsh"}
_ENTRY_RE = re.compile(r"^- \[`([^`]+)`\]\(([^)]*)\) — (.*) \((\d+) lines?\)$")
_LINK_RE = re.compile(r"\]\(([^)\s]+)\)")
_URL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


class AtlasError(Exception):
    """The config, the git file list or a map cannot be read."""


@dataclass(frozen=True, order=True)
class Gap:
    map: str
    file: str
    kind: str
    fix: str

    def render(self) -> str:
        return f"{self.kind}: {self.file} (map {self.map}): {self.fix}"


@dataclass(frozen=True)
class Config:
    include: tuple
    exclude: tuple
    map_name: str
    system_map: object
    comment_styles: dict


@dataclass(frozen=True)
class CountedFile:
    path: str
    prefix: str  # comment prefix for a shell-like file, "" for Python
    description: object  # tuple of lines, or None when absent
    problem: str  # why the description is missing, "" when it is there
    lines: int

    @property
    def folder(self) -> str:
        return posixpath.dirname(self.path)

    @property
    def name(self) -> str:
        return posixpath.basename(self.path)

    @property
    def line(self) -> str:
        return self.description[0] if self.description else ""


def load_config(root: Path, config_path=None) -> Config:
    path = Path(config_path) if config_path else root / ".hpw" / "atlas.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise AtlasError(f"cannot read atlas config {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise AtlasError(f"atlas config {path} must be a JSON object")

    def patterns(key, required):
        value = data.get(key, None if required else [])
        if not isinstance(value, list) or not all(isinstance(p, str) for p in value):
            raise AtlasError(f"atlas config {path}: '{key}' must be a list of patterns")
        return tuple(value)

    map_name = data.get("map_name", DEFAULT_MAP_NAME)
    if not isinstance(map_name, str) or not map_name or "/" in map_name:
        raise AtlasError(f"atlas config {path}: 'map_name' must be a file name")
    system_map = data.get("system_map", DEFAULT_MAP_NAME)
    if system_map is not None and (not isinstance(system_map, str) or not system_map):
        raise AtlasError(f"atlas config {path}: 'system_map' must be a path or null")
    styles = data.get("comment_styles", {})
    if not isinstance(styles, dict) or not all(
        isinstance(k, str) and isinstance(v, str) and v for k, v in styles.items()
    ):
        raise AtlasError(f"atlas config {path}: 'comment_styles' must map patterns to prefixes")
    return Config(
        patterns("include", True),
        patterns("exclude", False),
        map_name,
        posixpath.normpath(system_map) if system_map else None,
        styles,
    )


def tracked_files(root: Path) -> list:
    try:
        result = subprocess.run(
            ["git", "ls-files", "-z"], cwd=root, capture_output=True, check=False
        )
    except OSError as exc:
        raise AtlasError(f"cannot run git ls-files in {root}: {exc}") from exc
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise AtlasError(f"git ls-files failed in {root}: {detail}")
    return sorted(p for p in result.stdout.decode("utf-8", "replace").split("\0") if p)


def _matches(path: str, patterns) -> bool:
    return any(fnmatch.fnmatchcase(path, p) for p in patterns)


def _shebang_kind(data: bytes) -> str:
    first = data.split(b"\n", 1)[0].decode("utf-8", "replace")
    if not first.startswith("#!"):
        return ""
    tokens = first[2:].split()
    if not tokens:
        return ""
    name = posixpath.basename(tokens[0])
    if name == "env":
        rest = [t for t in tokens[1:] if not t.startswith("-")]
        name = posixpath.basename(rest[0]) if rest else ""
    if re.fullmatch(r"python[\d.]*", name):
        return "python"
    return "shell" if name in _SHELL_INTERPRETERS else ""


def _kind(path: str, data: bytes, config: Config):
    """Return (kind, comment prefix) of a counted file, or None when it is not counted."""
    suffix = posixpath.splitext(path)[1]
    if suffix == ".py":
        return "python", ""
    if suffix in _SHELL_EXTENSIONS:
        return "shell", "#"
    kind = _shebang_kind(data) if not suffix else ""
    if kind == "python":
        return "python", ""
    if kind == "shell":
        return "shell", "#"
    for pattern, prefix in config.comment_styles.items():
        if fnmatch.fnmatchcase(path, pattern):
            return "comment", prefix
    return None


def _python_description(data: bytes):
    try:
        tree = ast.parse(data)
    except (SyntaxError, ValueError) as exc:
        return None, f"Python file does not parse ({exc.__class__.__name__})"
    first = tree.body[0] if tree.body else None
    if not (
        isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    ):
        return None, "no module docstring as the first statement"
    doc = ast.get_docstring(tree, clean=True) or ""
    lines = doc.splitlines()
    if not lines:
        return None, "the module docstring is empty"
    if len(lines) > MAX_DESCRIPTION_LINES:
        return None, f"the module docstring has {len(lines)} lines, at most {MAX_DESCRIPTION_LINES}"
    return tuple(line.strip() for line in lines), ""


def _comment_description(data: bytes, prefix: str):
    lines = data.decode("utf-8", "replace").splitlines()
    if lines and lines[0].startswith("#!"):
        lines = lines[1:]
    block = []
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith(prefix):
            break
        text = stripped[len(prefix):].strip()
        if not text:
            break
        block.append(text)
    if not block:
        return None, f"no '{prefix}' comment block right after the shebang or at the top"
    if len(block) > MAX_DESCRIPTION_LINES:
        return None, (
            f"the comment block has more than {MAX_DESCRIPTION_LINES} lines; "
            f"end the description with a blank line or a bare '{prefix}' line"
        )
    return tuple(block), ""


def counted_files(root: Path, config: Config) -> list:
    found = []
    for path in tracked_files(root):
        if not _matches(path, config.include) or _matches(path, config.exclude):
            continue
        try:
            data = (root / path).read_bytes()
        except OSError:
            continue  # tracked but absent from the work tree: not a counted file
        kind = _kind(path, data, config)
        if kind is None:
            continue
        if kind[0] == "python":
            description, problem = _python_description(data)
        else:
            description, problem = _comment_description(data, kind[1])
        found.append(CountedFile(path, kind[1], description, problem, data.count(b"\n")))
    return found


def _map_path(folder: str, config: Config) -> str:
    return posixpath.join(folder, config.map_name)


def _group(files) -> dict:
    folders = {}
    for item in files:
        folders.setdefault(item.folder, []).append(item)
    for items in folders.values():
        items.sort(key=lambda i: i.name)
    return folders


def _read_map(root: Path, rel: str):
    try:
        return (root / rel).read_bytes().decode("utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise AtlasError(f"cannot read map {rel}: {exc}") from exc


def _split_generated(text: str, rel: str):
    """Return (before, generated, after) around the markers, or None when absent."""
    start = text.find(START_MARKER)
    end = text.find(END_MARKER)
    if start == -1 and end == -1:
        return None
    if start == -1 or end == -1 or end < start:
        raise AtlasError(f"map {rel} has unpaired or misordered atlas markers")
    after = end + len(END_MARKER)
    return text[:start], text[start + len(START_MARKER):end], text[after:]


def _entry_line(item: CountedFile) -> str:
    return f"- [`{item.name}`]({item.name}) — {item.line} ({item.lines} lines)"


def _links(text: str):
    for match in _LINK_RE.finditer(text):
        target = match.group(1).split("#", 1)[0]
        if target and not _URL_RE.match(target):
            yield target


def _resolve(map_rel: str, target: str) -> str:
    return posixpath.normpath(posixpath.join(posixpath.dirname(map_rel), target))


def _is_tracked(path: str, tracked: set, tracked_dirs: set) -> bool:
    return path in tracked or path.rstrip("/") in tracked_dirs


def check(root: Path, config: Config):
    """Return (gaps, counted files, folder map count)."""
    files = counted_files(root, config)
    tracked = set(tracked_files(root))
    tracked_dirs = {posixpath.dirname(p) for p in tracked}
    tracked_dirs |= {posixpath.dirname(d) for d in list(tracked_dirs) if d}
    gaps = []
    folders = _group(files)

    for item in files:
        if item.description is None:
            gaps.append(Gap(
                _map_path(item.folder, config), item.path, "no-description",
                f"{item.problem}; add a description of 1-{MAX_DESCRIPTION_LINES} lines",
            ))

    maps_to_check = {_map_path(folder, config): folder for folder in folders}
    for path in tracked:
        if posixpath.basename(path) == config.map_name:
            maps_to_check.setdefault(path, posixpath.dirname(path))
    folder_maps = []
    for map_rel in sorted(maps_to_check):
        folder = maps_to_check[map_rel]
        items = folders.get(folder, [])
        if map_rel == config.system_map:
            continue  # the system map is hand-written; its links are checked below
        text = _read_map(root, map_rel)
        if text is None:
            if items:
                gaps.append(Gap(map_rel, folder or ".", "missing-map",
                                f"create {map_rel}; {GENERATE_FIX}"))
            continue
        parts = _split_generated(text, map_rel)
        if parts is None and not items:
            continue  # a hand-written map of a folder with no counted file
        folder_maps.append(map_rel)
        entries = {}
        generated = ""
        hand_written = text
        if parts is not None:
            hand_written = parts[0] + parts[2]
            generated = parts[1]
            for raw in generated.splitlines():
                match = _ENTRY_RE.match(raw.strip())
                if match:
                    entries[match.group(1)] = match.group(3)
        by_name = {i.name: i for i in items}
        stale = set()
        for name in sorted(entries):
            if name not in by_name:
                stale.add(name)
                gaps.append(Gap(map_rel, posixpath.join(folder, name), "stale-entry",
                                f"remove the entry; {GENERATE_FIX}"))
            elif by_name[name].description is not None and entries[name] != by_name[name].line:
                gaps.append(Gap(map_rel, by_name[name].path, "stale-line",
                                f"the entry text differs from the file's description; {GENERATE_FIX}"))
        for name, item in sorted(by_name.items()):
            if name not in entries and item.description is not None:
                gaps.append(Gap(map_rel, item.path, "missing-entry",
                                f"add the file to the map; {GENERATE_FIX}"))
        for target in _links(hand_written + generated):
            if posixpath.basename(target) in stale and target in entries_targets(generated):
                continue
            if not _is_tracked(_resolve(map_rel, target), tracked, tracked_dirs):
                gaps.append(Gap(map_rel, target, "broken-link",
                                "the linked path is not tracked; fix or remove the link"))

    system = config.system_map
    if system is not None:
        text = _read_map(root, system)
        if text is None:
            gaps.append(Gap(system, system, "no-system-map",
                            f"create {system} with a link to each folder map"))
        else:
            linked = {_resolve(system, t) for t in _links(text)}
            for map_rel in sorted(folder_maps):
                if map_rel not in linked:
                    gaps.append(Gap(system, map_rel, "unlinked-map",
                                    f"link {map_rel} from {system}"))
            for target in _links(text):
                if not _is_tracked(_resolve(system, target), tracked, tracked_dirs):
                    gaps.append(Gap(system, target, "broken-link",
                                    "the linked path is not tracked; fix or remove the link"))
    return sorted(set(gaps)), files, len(folder_maps)


def entries_targets(generated: str) -> set:
    return {m.group(2) for m in map(_ENTRY_RE.match, generated.splitlines()) if m}


def _block(items) -> str:
    body = "".join(_entry_line(i) + "\n" for i in items if i.description is not None)
    return f"{START_MARKER}\n{body}{END_MARKER}"


def generate(root: Path, config: Config):
    """Write each folder map's generated part; return (changed map paths, skipped files)."""
    files = counted_files(root, config)
    changed = []
    for folder, items in sorted(_group(files).items()):
        map_rel = _map_path(folder, config)
        if map_rel == config.system_map:
            continue  # never written by generate
        old = _read_map(root, map_rel)
        block = _block(items)
        if old is None:
            title = folder or root.resolve().name
            new = f"# {title}\n\n{block}\n"
        else:
            parts = _split_generated(old, map_rel)
            if parts is None:
                sep = "" if old.endswith("\n") or not old else "\n"
                new = f"{old}{sep}\n{block}\n"
            else:
                new = parts[0] + block + parts[2]
        if new != old:
            target = root / map_rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(new.encode("utf-8"))
            changed.append(map_rel)
    skipped = [i.path for i in files if i.description is None]
    return changed, skipped, len(files)


def _summary(files, maps, gaps) -> str:
    return f"{len(files)} counted files, {maps} folder maps, {len(gaps)} gaps"


def assert_atlas_complete(root, config=None) -> None:
    """Raise AssertionError listing every gap; never skips on an unreadable input."""
    root = Path(root)
    try:
        gaps, files, maps = check(root, load_config(root, config))
    except AtlasError as exc:
        raise AssertionError(f"atlas check could not run: {exc}") from exc
    if gaps:
        listing = "\n".join(g.render() for g in gaps)
        raise AssertionError(f"atlas has {len(gaps)} gaps:\n{listing}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m headless_pr_workflow.atlas")
    parser.add_argument("command", choices=["check", "generate", "report"])
    parser.add_argument("--root", default=".")
    parser.add_argument("--config", default=None)
    args = parser.parse_args(argv)
    root = Path(args.root)
    try:
        config = load_config(root, args.config)
        if args.command == "generate":
            changed, skipped, count = generate(root, config)
            for path in changed:
                print(f"wrote {path}")
            for path in skipped:
                print(f"skipped {path}: no description (see check)")
            print(f"{count} counted files, {len(changed)} maps written")
            return 0
        gaps, files, maps = check(root, config)
    except AtlasError as exc:
        print(f"atlas: {exc}", file=sys.stderr)
        return 2
    for gap in gaps:
        print(gap.render())
    print(_summary(files, maps, gaps))
    return 1 if gaps and args.command == "check" else 0


if __name__ == "__main__":
    sys.exit(main())
