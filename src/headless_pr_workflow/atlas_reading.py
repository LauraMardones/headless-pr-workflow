"""Counts the read calls before the first code edit of each /implement session (Epic #735 E4).

Reads saved dispatcher job logs: python -m headless_pr_workflow.atlas_reading <log file>...
Rules: #744 -> Decisions -> How E4 is counted; docs/ATLAS-READING.md has the summary.
Exit 0 it ran, 2 a log file cannot be read.
"""

import argparse
import json
import posixpath
import re
import statistics
import sys
from dataclasses import dataclass
from pathlib import Path

from headless_pr_workflow import atlas

CODE_EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
READ_TOOLS = {"Read", "Grep", "Glob"}
NO_CODE_EDIT = "no code edit"
_CODE_SUFFIXES = (".py", ".sh", ".bash", ".ps1")

_PREFIX_RE = re.compile(
    r"^(?:(?P<job>[^\t]*)\t[^\t]*\t)?﻿?\d{4}-\d\d-\d\dT[\d:.]+Z ?"
)
_START_RE = re.compile(r"^Starting Claude Code \([^)]*\) for /implement #(\d+)\b")
_START_ANY_RE = re.compile(r"^Starting Claude Code \(")
_END_RE = re.compile(r"^\[SESSION(?: ERROR)?\] /implement #(\d+)\b")
_TURN_RE = re.compile(r"^\[turn (\d+)/(\d+)\] (\w+): (.*)$")
_FILE_PATH_RE = re.compile(r'"file_path"\s*:\s*"((?:[^"\\]|\\.)*)("?)')
_BASH_READ_RE = re.compile(r"^\s*(?:cat|head|tail|sed|grep|rg|find|ls|git\s+grep|git\s+show)(?=\s|$)")
_LEADING_CD_RE = re.compile(r"^\s*cd\s+\S+\s*(?:;|&&)\s*")
_SED_RE = re.compile(r"^\s*sed(?=\s|$)")
_SED_IN_PLACE_RE = re.compile(r"\s-[A-Za-z]*i|\s--in-place")
_REDIRECT_RE = re.compile(r"(?<![0-9&<>])>>?\s*(?:\"([^\"]+)\"|'([^']+)'|([^\s;&|<>()]+))")
_TEE_RE = re.compile(r"\btee\s+(?:-[a-zA-Z]+\s+)*(?:\"([^\"]+)\"|'([^']+)'|([^\s;&|<>()]+))")
_OTHER_WRITE_RE = re.compile(
    r"\bsed\b[^;&|]*\s(?:-[A-Za-z]*i|--in-place)"
    r"|\bopen\([^)]*,\s*[\"'][wax]\+?b?[\"']"
    r"|\.write_text\(|\.write_bytes\(|\bgit\s+apply\b|\bpatch\s+-"
)
_PYTHON_RE = re.compile(r"\bpython3?(?:\.\d+)?\s+(?:-\s|-c\b|<<)|\bpython3?\s+-\s*<<")
_CUT_LENGTH = 190  # the dispatcher cuts a tool input at 200 characters; a line this long may be cut
_PATH_TOKEN_RE = re.compile(r"[\w@%+=:,./\\-]+")
_RUNNER_ROOT_RE = re.compile(r"^/.*?/work/([^/]+)/\1/")


@dataclass(frozen=True)
class Session:
    issue: int
    run: str
    count: object  # int, or None when the session is excluded
    reason: str  # why it is excluded, "" when counted


def read_call(tool: str, text: str) -> bool:
    if tool in READ_TOOLS:
        return True
    if tool != "Bash":
        return False
    text = _LEADING_CD_RE.sub("", text)  # sessions often start a command with cd <repository root>;
    if not _BASH_READ_RE.match(text):
        return False
    return not (_SED_RE.match(text) and _SED_IN_PLACE_RE.search(text))


def _relative(path: str, root_prefixes) -> str:
    match = _RUNNER_ROOT_RE.match(path)
    if match:
        return path[match.end():]
    for prefix in root_prefixes:
        prefix = prefix.rstrip("/") + "/"
        if path.startswith(prefix):
            return path[len(prefix):]
    return path


def _code_suffix_ok(name: str, cut: bool) -> bool:
    suffix = posixpath.splitext(name)[1]
    if suffix in _CODE_SUFFIXES:
        return True
    if not cut:
        return False
    # a path cut at the limit may lose its extension: accept a prefix of a code suffix
    tail = name[name.rfind("."):] if "." in name else ""
    return not tail or any(s.startswith(tail) for s in _CODE_SUFFIXES)


def code_edit(tool: str, text: str, config, root_prefixes=()) -> bool:
    """True when the tool line edits a counted file (atlas rules: Python, shell, PowerShell)."""
    if tool not in CODE_EDIT_TOOLS:
        return False
    match = _FILE_PATH_RE.search(text)
    if not match:
        return False
    cut = match.group(2) == ""
    path = _relative(match.group(1).replace("\\\\", "/"), root_prefixes)
    if not atlas._matches(path, config.include) or atlas._matches(path, config.exclude):
        return False
    return _code_suffix_ok(posixpath.basename(path), cut)


def _counted(path: str, config, root_prefixes) -> bool:
    path = _relative(path.replace("\\\\", "/"), root_prefixes)
    if not atlas._matches(path, config.include) or atlas._matches(path, config.exclude):
        return False
    return posixpath.splitext(posixpath.basename(path))[1] in _CODE_SUFFIXES


def bash_code_edit(text: str, config, root_prefixes=()) -> bool:
    """True when a Bash line writes a counted file: a redirect or tee to it, or sed -i, a Python
    write, git apply or patch on a command that names it (Epic #735 E4, Decision B of #992)."""
    for regex in (_REDIRECT_RE, _TEE_RE):
        for match in regex.finditer(text):
            if _counted(next(g for g in match.groups() if g), config, root_prefixes):
                return True
    # a Python script given on the command line whose input was cut before its write call
    cut_python = len(text) >= _CUT_LENGTH and _PYTHON_RE.search(text)
    if cut_python or _OTHER_WRITE_RE.search(text):
        return any(_counted(t, config, root_prefixes) for t in _PATH_TOKEN_RE.findall(text))
    return False


def parse_log(text: str, run: str, config, root_prefixes=()) -> list:
    """The /implement sessions of one job log, in order."""
    sessions = []
    open_sessions = {}  # job -> [issue, reads, edited]

    def close(job):
        issue, reads, edited = open_sessions.pop(job)
        sessions.append(
            Session(issue, run, reads, "") if edited else Session(issue, run, None, NO_CODE_EDIT)
        )

    for raw in text.splitlines():
        match = _PREFIX_RE.match(raw)
        job = match.group("job") or "" if match else ""
        line = raw[match.end():] if match else raw
        if _START_ANY_RE.match(line):
            if job in open_sessions:
                close(job)
            start = _START_RE.match(line)
            if start:
                open_sessions[job] = [int(start.group(1)), 0, False]
            continue
        if job not in open_sessions:
            continue
        if _END_RE.match(line):
            close(job)
            continue
        turn = _TURN_RE.match(line)
        state = open_sessions[job]
        if not turn or state[2]:
            continue
        tool, body = turn.group(3), turn.group(4)
        if code_edit(tool, body, config, root_prefixes) or (
            tool == "Bash" and bash_code_edit(body, config, root_prefixes)
        ):
            state[2] = True
        elif read_call(tool, body):
            state[1] += 1
    for job in list(open_sessions):
        close(job)
    return sessions


def median(counts):
    return statistics.median(counts) if counts else None


def summarize(sessions) -> dict:
    counted = [s.count for s in sessions if s.count is not None]
    return {
        "sessions": [
            {"issue": s.issue, "run": s.run, "count": s.count, "excluded": s.reason or None}
            for s in sessions
        ],
        "counted": len(counted),
        "median": median(counted),
    }


def render_text(summary: dict) -> str:
    lines = []
    for item in summary["sessions"]:
        result = item["count"] if item["excluded"] is None else f"excluded: {item['excluded']}"
        lines.append(f"#{item['issue']} run {item['run']} {result}")
    lines.append(f"counted sessions: {summary['counted']}")
    lines.append(f"median: {summary['median'] if summary['counted'] else 'none'}")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m headless_pr_workflow.atlas_reading")
    parser.add_argument("logs", nargs="+", help="saved dispatcher job logs (gh run view <id> --log)")
    parser.add_argument("--json", action="store_true", help="print a JSON object")
    parser.add_argument("--root", default=".", help="repository root holding .hpw/atlas.json")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    try:
        config = atlas.load_config(root)
    except atlas.AtlasError as exc:
        print(f"atlas_reading: {exc}", file=sys.stderr)
        return 2
    sessions = []
    for name in args.logs:
        path = Path(name)
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            print(f"atlas_reading: cannot read {name}: {exc}", file=sys.stderr)
            return 2
        sessions.extend(parse_log(text, path.name.split(".")[0], config, [root.as_posix()]))
    summary = summarize(sessions)
    print(json.dumps(summary, indent=2) if args.json else render_text(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
