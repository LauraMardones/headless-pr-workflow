"""Size-plan rule of `scripts/refine-check` for the files a story lists (issue #731).

Stdlib-only, loadable by path. A pure function of the issue sections, the listed paths, a mapping
of counted path to line count, the issue's hard dependencies and the two limits; the caller reads
the files and the config and takes the limits from `file_size.py`, so no limit is written here.
"""

from __future__ import annotations

import re

PLAN_LINE = re.compile(r"^[ \t]*(?:(?:[-*+]|\d+[.)])[ \t]+)?Size plan:[ \t]*(.*?)[ \t]*$", re.I | re.M)
_ADDS = re.compile(r"adds (\d+) lines?", re.I)
_ADDS_NONE_BECAUSE = re.compile(r"adds 0 lines? because (.*)", re.I)
_SPLIT_BY = re.compile(r"split by this story into (.+)", re.I)
_SPLIT_FIRST = re.compile(r"split first in #(\d+)", re.I)


def _plans(scope: str) -> list[tuple[str, str]]:
    """(path, form text) of each `Size plan:` line of `## Scope`; a line with no form has an empty form."""
    plans = []
    for rest in PLAN_LINE.findall(scope):
        match = re.match(r"`?([^`\s]+)`?[ \t]*(.*)$", rest)
        plans.append((match.group(1), match.group(2).strip().rstrip(".").strip()) if match else ("", ""))
    return plans


def _verdict(path: str, count: int, form: str, paths: list[str], hard: list[int], warn: int, stop: int) -> str | None:
    """None when the plan passes, else what it lacks or exceeds."""
    adds, split, first = _ADDS.fullmatch(form), _SPLIT_BY.fullmatch(form), _SPLIT_FIRST.fullmatch(form)
    none_because = _ADDS_NONE_BECAUSE.fullmatch(form)
    if none_because and none_because.group(1).strip():
        return None
    if adds or none_because:
        adds = adds or _ADDS.match(form)
        grown = count + int(adds.group(1))
        if count > stop:
            return (f"{path} has {count} lines, over the {stop}-line limit; this 'adds' plan is not enough: split it, "
                    "or plan 'adds 0 lines because <reason>' with a reason")
        if grown > stop:
            return f"{path} has {count} lines and the plan adds {adds.group(1)}, past the {stop}-line limit"
        return None
    if split:
        named = [p.strip(" `.") for p in split.group(1).split(",")]
        created = [p for p in named if p and p != path]
        unlisted = [p for p in created if p not in paths]
        if not created:
            return f"{path} has {count} lines; the split plan names no created path other than the file"
        if unlisted:
            return f"{path} has {count} lines; created paths not listed under '## Files affected': {', '.join(unlisted)}"
        return None
    if first:
        if int(first.group(1)) not in hard:
            return f"{path} has {count} lines; #{first.group(1)} is not under 'Hard depends on:'"
        return None
    return (f"{path} has {count} lines; its plan reads '{form}', not 'adds <N> lines', "
            "'split by this story into <path>[, <path>...]' or 'split first in #<n>'")


def evaluate(sections: dict[str, str], paths: list[str], counts: dict[str, int], hard: list[int],
             warn: int, stop: int) -> tuple[str, str]:
    """(status, detail) of the `file_size_plan` check; `skip` when nothing needs a plan."""
    reported = [p for p in paths if p in counts and counts[p] > warn]
    plans = _plans(sections.get("Scope", ""))
    problems = [f"Size plan names {p or 'no path'}, which is not a listed counted file"
                for p, _ in plans if p not in paths or p not in counts]
    for path in reported:
        mine = [form for p, form in plans if p == path]
        if not mine:
            problems.append(f"{path} has {counts[path]} lines, over {warn}, and the Scope has no 'Size plan: {path} ...' line")
            continue
        verdicts = [_verdict(path, counts[path], form, paths, hard, warn, stop) for form in mine]
        if None not in verdicts:
            problems.extend(verdicts)
    if problems:
        return "fail", "; ".join(problems)
    if not reported:
        return "skip", f"no listed counted file is over {warn} lines"
    return "pass", ", ".join(f"{p} {counts[p]}" for p in reported)
