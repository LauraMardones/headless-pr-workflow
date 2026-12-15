"""File-size rule: a 500-line warning, a 1,000-line stop limit and a ratchet.

Stdlib-only and free of package imports, so a script can load it by path. A
repository configures it with its own ``.hpw/file-size.json``::

    {"include": ["*.py"], "exclude": ["tests/data/*"], "over_limit": {"big.py": 1200}}

``over_limit`` records every counted file over ``STOP_LIMIT`` with its exact
line count. The record must match the tree: a file may not grow past its
record, and when it shrinks the same change lowers or removes its entry. The
check compares the tree with the record only, not with the base commit, so a
change that raises a record together with its file passes; review sees the
raised record in the diff.

Run ``python -m headless_pr_workflow.file_size check|report [--root DIR] [--config PATH]``;
exit 0 passes, 1 is a violation, 2 is an unreadable config or file list.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import subprocess
import sys
import warnings
from pathlib import Path

WARN_LIMIT = 500
STOP_LIMIT = 1000
DEFAULT_CONFIG = Path(".hpw") / "file-size.json"
LOCKFILES = (
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "poetry.lock", "uv.lock",
    "Cargo.lock", "Gemfile.lock", "composer.lock", "go.sum",
)
_BINARY_PROBE = 8000


class FileSizeError(Exception):
    """The config or the git file list cannot be read."""


class FileSizeWarning(UserWarning):
    """A counted file is over ``WARN_LIMIT`` lines."""


def load_config(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise FileSizeError(f"cannot read config {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise FileSizeError(f"config {path}: expected a JSON object")
    for key in ("include", "exclude"):
        value = data.get(key, [])
        if not isinstance(value, list) or not all(isinstance(p, str) for p in value):
            raise FileSizeError(f"config {path}: '{key}' must be a list of patterns")
    if not data.get("include"):
        raise FileSizeError(f"config {path}: 'include' must list at least one pattern")
    record = data.get("over_limit", {})
    if not isinstance(record, dict) or not all(
        isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool) for k, v in record.items()
    ):
        raise FileSizeError(f"config {path}: 'over_limit' must map paths to line counts")
    return {"include": data["include"], "exclude": data.get("exclude", []), "over_limit": record}


def _tracked_files(root: Path) -> list[str]:
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z"], capture_output=True, check=False,
        )
    except OSError as exc:
        raise FileSizeError(f"cannot run git ls-files in {root}: {exc}") from exc
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()
        raise FileSizeError(f"git ls-files failed in {root}: {detail}")
    return [p for p in proc.stdout.decode("utf-8", "surrogateescape").split("\0") if p]


def _selected(path: str, config: dict) -> bool:
    if os.path.basename(path) in LOCKFILES:
        return False
    if not any(fnmatch.fnmatchcase(path, pat) for pat in config["include"]):
        return False
    return not any(fnmatch.fnmatchcase(path, pat) for pat in config["exclude"])


def count_lines(root: Path, config: dict) -> dict[str, int]:
    """Counted path -> line count, as ``wc -l`` counts (newline bytes)."""
    counts: dict[str, int] = {}
    for path in _tracked_files(root):
        if not _selected(path, config):
            continue
        try:
            data = (root / path).read_bytes()
        except FileNotFoundError:
            continue  # tracked but deleted in the work tree
        except OSError as exc:
            raise FileSizeError(f"cannot read {path}: {exc}") from exc
        if b"\0" in data[:_BINARY_PROBE]:
            continue
        counts[path] = data.count(b"\n")
    return counts


def violations(counts: dict[str, int], record: dict[str, int]) -> list[str]:
    found = []
    for path, n in sorted(counts.items()):
        if n > STOP_LIMIT and path not in record:
            found.append(f"{path}: {n} lines is over the {STOP_LIMIT}-line limit and has no record; split the file")
    for path, rec in sorted(record.items()):
        n = counts.get(path)
        if n is None:
            found.append(f"{path}: record {rec} names a file that is not counted; remove the entry")
        elif n > rec:
            found.append(f"{path}: {n} lines grew past its record {rec}; reduce the file to {rec} lines or fewer")
        elif n <= STOP_LIMIT:
            found.append(f"{path}: {n} lines is at or under {STOP_LIMIT} (record {rec}); remove the entry")
        elif n < rec:
            found.append(f"{path}: {n} lines is under its record {rec}; lower the record to {n}")
    return found


def warnings_for(counts: dict[str, int]) -> list[tuple[str, int]]:
    return sorted(((p, n) for p, n in counts.items() if n > WARN_LIMIT), key=lambda item: (-item[1], item[0]))


def _warning_text(path: str, n: int) -> str:
    return f"{path}: {n} lines is over {WARN_LIMIT} (warning at {WARN_LIMIT}, stop limit {STOP_LIMIT})"


def _inputs(root: Path, config_path: Path | None) -> tuple[dict, dict[str, int]]:
    config = load_config(config_path if config_path is not None else root / DEFAULT_CONFIG)
    return config, count_lines(root, config)


def check(root: Path, config_path: Path | None = None, out=None) -> int:
    out = out or sys.stdout
    try:
        config, counts = _inputs(root, config_path)
    except FileSizeError as exc:
        print(f"file-size: error: {exc}", file=out)
        return 2
    for path, n in warnings_for(counts):
        print(f"warning: {_warning_text(path, n)}", file=out)
    found = violations(counts, config["over_limit"])
    for line in found:
        print(f"violation: {line}", file=out)
    print(f"file-size: {'FAIL' if found else 'PASS'} ({len(found)} violations)", file=out)
    return 1 if found else 0


def report(root: Path, config_path: Path | None = None, out=None) -> int:
    out = out or sys.stdout
    try:
        _, counts = _inputs(root, config_path)
    except FileSizeError as exc:
        print(f"file-size: error: {exc}", file=out)
        return 2
    over = warnings_for(counts)
    for title, rows in (
        (f"Files over {STOP_LIMIT} lines", [r for r in over if r[1] > STOP_LIMIT]),
        (f"Files over {WARN_LIMIT} lines", over),
    ):
        print(f"{title}: {len(rows)}", file=out)
        for path, n in rows:
            print(f"  {n} {path}", file=out)
    return 0


def _write_summary(rows: list[tuple[str, int]]) -> None:
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if not target or not rows:
        return
    lines = [f"### Files over {WARN_LIMIT} lines (stop limit {STOP_LIMIT})", "", "| File | Lines |", "| --- | ---: |"]
    lines += [f"| `{path}` | {n} |" for path, n in rows]
    with open(target, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


def assert_within_limits(root: Path | str, config_path: Path | str | None = None) -> None:
    """Pytest helper: warn per file over 500 lines, fail on any violation or unreadable input."""
    root = Path(root)
    try:
        config, counts = _inputs(root, Path(config_path) if config_path is not None else None)
    except FileSizeError as exc:
        raise AssertionError(f"file-size: {exc}") from exc
    rows = warnings_for(counts)
    for path, n in rows:
        warnings.warn(_warning_text(path, n), FileSizeWarning, stacklevel=2)
    _write_summary(rows)
    found = violations(counts, config["over_limit"])
    if found:
        raise AssertionError("file-size violations:\n" + "\n".join(found))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m headless_pr_workflow.file_size")
    parser.add_argument("command", choices=("check", "report"))
    parser.add_argument("--root", default=".")
    parser.add_argument("--config", default=None)
    args = parser.parse_args(argv)
    root = Path(args.root)
    config = Path(args.config) if args.config else None
    return (check if args.command == "check" else report)(root, config)


if __name__ == "__main__":
    sys.exit(main())
