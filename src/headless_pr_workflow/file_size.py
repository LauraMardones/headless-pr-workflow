"""File-size rule: a 500-line warning, a 1,000-line stop limit and a ratchet (issue #919).

Stdlib-only, loadable by path. A repository configures it in ``.hpw/file-size.json``.
Run ``python -m headless_pr_workflow.file_size check|report [--root DIR] [--config PATH]``;
``check`` also takes ``--base REF`` (or ``HPW_FILE_SIZE_BASE``) to compare with a base commit.
"""

# Config: {"include": ["*.py"], "exclude": ["tests/data/*"], "over_limit": {"big.py": 1200}}
# ``over_limit`` records every counted file over STOP_LIMIT with its exact line count. The
# record must match the tree: a file may not grow past its record, and when it shrinks the
# same change lowers or removes its entry. Without a base version the check compares the tree
# with the record in the same tree only. With a base version (a git ref, issue #929) it also
# reads the base commit's config and fails when the tree raises a recorded count, adds a
# record entry (a pure rename excepted) or stops selecting a file over STOP_LIMIT that the
# base patterns select. Exit 0 passes, 1 is a violation, 2 is an unreadable config, file
# list or supplied base version.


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
BASE_ENV = "HPW_FILE_SIZE_BASE"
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
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise FileSizeError(f"cannot read config {path}: {exc}") from exc
    return _parse_config(text, path)


def _parse_config(text: str, path) -> dict:
    try:
        data = json.loads(text)
    except ValueError as exc:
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


def _git_text(root: Path, *args: str) -> str:
    try:
        proc = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)
    except OSError as exc:
        raise FileSizeError(f"cannot run git {args[0]} in {root}: {exc}") from exc
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()
        raise FileSizeError(f"git {' '.join(args)} failed in {root}: {detail}")
    return proc.stdout.decode("utf-8", "replace")


def _config_rel(root: Path, config_path: Path | None) -> str:
    if config_path is None:
        return DEFAULT_CONFIG.as_posix()
    path = Path(config_path)
    if path.is_absolute():
        try:
            path = path.resolve().relative_to(root.resolve())
        except ValueError:
            pass
    return path.as_posix()


def load_base(root: Path, config_path: Path | None, ref: str) -> tuple[dict, str]:
    """The base commit's config and its full commit id; FileSizeError when unreadable."""
    sha = _git_text(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}").strip()
    rel = _config_rel(root, config_path)
    return _parse_config(_git_text(root, "show", f"{sha}:{rel}"), f"{rel} at {ref}"), sha


def base_violations(root: Path, base: dict, config: dict, counts: dict[str, int], base_sha: str) -> list[str]:
    """Edits a change makes to the record or the file set that the base commit does not allow."""
    found = []
    in_base = set(_git_text(root, "ls-tree", "-r", "--name-only", "-z", base_sha).split("\0"))
    base_record, record = base["over_limit"], config["over_limit"]
    tracked = set(_tracked_files(root))
    spare = sorted((n, p) for p, n in base_record.items() if p not in tracked)  # rename sources
    for path, rec in sorted(record.items()):
        if path in base_record:
            if rec > base_record[path]:
                found.append(f"{path}: record raised from {base_record[path]} to {rec}; restore the record to {base_record[path]} and reduce the file")
            continue
        n = counts.get(path, rec)
        # a rename's destination is a path the base commit did not have
        match = None if path in in_base else next((i for i, (bn, _) in enumerate(spare) if bn >= n), None)
        if match is None:
            found.append(f"{path}: record entry {rec} is not in the base record; remove the entry and split the file")
        else:
            del spare[match]
    for path, n in sorted(count_lines(root, base).items()):
        if n > STOP_LIMIT and not _selected(path, config):
            found.append(f"{path}: {n} lines is over {STOP_LIMIT} and the base patterns select it, but the include/exclude patterns no longer do; revert the pattern change")
    return found


def _write_base_summary(ref: str, sha: str) -> None:
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        with open(target, "a", encoding="utf-8") as fh:
            fh.write(f"File-size base version: `{ref}` = `{sha}`\n")


def warnings_for(counts: dict[str, int]) -> list[tuple[str, int]]:
    return sorted(((p, n) for p, n in counts.items() if n > WARN_LIMIT), key=lambda item: (-item[1], item[0]))


def _warning_text(path: str, n: int) -> str:
    return f"{path}: {n} lines is over {WARN_LIMIT} (warning at {WARN_LIMIT}, stop limit {STOP_LIMIT})"


def _inputs(root: Path, config_path: Path | None) -> tuple[dict, dict[str, int]]:
    config = load_config(config_path if config_path is not None else root / DEFAULT_CONFIG)
    return config, count_lines(root, config)


def _inputs_with_base(root: Path, config_path: Path | None, base: str | None):
    """Config, counts and the base violations (empty without a base version)."""
    config, counts = _inputs(root, config_path)
    base = base or os.environ.get(BASE_ENV) or None
    if base is None:
        return config, counts, []
    base_config, sha = load_base(root, config_path, base)
    _write_base_summary(base, sha)
    return config, counts, base_violations(root, base_config, config, counts, sha)


def check(root: Path, config_path: Path | None = None, out=None, base: str | None = None) -> int:
    out = out or sys.stdout
    try:
        config, counts, extra = _inputs_with_base(root, config_path, base)
    except FileSizeError as exc:
        print(f"file-size: error: {exc}", file=out)
        return 2
    for path, n in warnings_for(counts):
        print(f"warning: {_warning_text(path, n)}", file=out)
    found = violations(counts, config["over_limit"]) + extra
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


def assert_within_limits(root: Path | str, config_path: Path | str | None = None, base: str | None = None) -> None:
    """Pytest helper: warn per file over 500 lines, fail on any violation or unreadable input.

    ``base`` (or ``HPW_FILE_SIZE_BASE``) adds the comparison with a base commit.
    """
    root = Path(root)
    try:
        config, counts, extra = _inputs_with_base(root, Path(config_path) if config_path is not None else None, base)
    except FileSizeError as exc:
        raise AssertionError(f"file-size: {exc}") from exc
    rows = warnings_for(counts)
    for path, n in rows:
        warnings.warn(_warning_text(path, n), FileSizeWarning, stacklevel=2)
    _write_summary(rows)
    found = violations(counts, config["over_limit"]) + extra
    if found:
        raise AssertionError("file-size violations:\n" + "\n".join(found))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m headless_pr_workflow.file_size")
    parser.add_argument("command", choices=("check", "report"))
    parser.add_argument("--root", default=".")
    parser.add_argument("--config", default=None)
    parser.add_argument("--base", default=None)
    args = parser.parse_args(argv)
    root = Path(args.root)
    config = Path(args.config) if args.config else None
    if args.command == "check":
        return check(root, config, base=args.base)
    return report(root, config)


if __name__ == "__main__":
    sys.exit(main())
