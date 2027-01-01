"""Evidence rule of the catch-all sort: a finding a merged spec decides is judged on pinned spec evidence (#1165, Epic #530 E2).
Stdlib-only, loadable by path, runs no program and opens no file or network connection; the readers are injected.
It reads the `Deciding provision:` and `Part:` lines of a sort entry and returns `(status, detail)`, `pass` or `fail`.
It judges presence, currency and structure, never whether the cited text entails the finding.
"""

from __future__ import annotations

import re

_PROVISION = r"(?:E\d+|Decisions \"[^\"\n]+\")"
_SHA = r"[0-9a-f]{40}"
_LINE = re.compile(
    r"^\s*(?:[-*]\s*)?Deciding provision:\s*\[`(?P<path>[^`]+)`\]\(https://github\.com/(?P<repo>[^/\s]+/[^/\s]+)/blob/"
    r"(?P<ref>[^/\s]+)/(?P<url_path>[^)\s]+)\)\s+at\s+`(?P<at>[^`]+)`\s+→\s+(?P<provision>.+?)\s*$",
    re.MULTILINE,
)
_PART_LINE = re.compile(r"^\s*(?:[-*]\s*)?Part:(?P<rest>.*)$", re.MULTILINE)
_SPEC_PATH = re.compile(r"specs/\d+-[^/\s]+/spec\.md")
_PROVISION_FORM = re.compile(rf"{_PROVISION}$")


def _parse(entry: str, repo: str) -> tuple[list[dict[str, str]], list[str]]:
    """The cited provisions and the `missing` reasons found in the entry (no read is made here)."""
    problems: list[str] = []
    cited: list[dict[str, str]] = []
    for m in _LINE.finditer(entry):
        provision = m["provision"]
        label = f"{m['path']} {provision}"
        if m["repo"] != repo:
            problems.append(f"{label}: link names {m['repo']}, not {repo}")
        if not re.fullmatch(_SHA, m["ref"]):
            problems.append(f"{label}: link commit {m['ref']!r} is not 40 lowercase hex characters")
        if not re.fullmatch(_SHA, m["at"]):
            problems.append(f"{label}: `at` commit {m['at']!r} is not 40 lowercase hex characters")
        elif m["at"] != m["ref"]:
            problems.append(f"{label}: `at` commit differs from the link's commit")
        if not _SPEC_PATH.fullmatch(m["path"]) or m["path"] != m["url_path"]:
            problems.append(f"{label}: path is not specs/<n>-<slug>/spec.md matching the link")
        if not _PROVISION_FORM.match(provision):
            problems.append(f"{label}: provision is neither E<n> nor Decisions \"<title>\"")
        cited.append({"path": m["path"], "commit": m["at"], "provision": provision})
    if not cited:
        problems.append("no `Deciding provision:` line")
    elif len(re.findall(r"^\s*(?:[-*]\s*)?Deciding provision:", entry, re.MULTILINE)) != len(cited):
        problems.append("a `Deciding provision:` line is not in the format with the link and `at` commit")
    provisions = {c["provision"] for c in cited}
    parts = list(_PART_LINE.finditer(entry))
    if not parts:
        problems.append("no `Part:` line")
    for m in parts:
        rest = m["rest"].strip()
        name = rest.partition(" — ")[0] or rest
        if any(re.search(rf" — {re.escape(p)}: *\S", rest) for p in provisions):
            continue
        named = any(f" — {p}" in rest for p in provisions)
        problems.append(f"Part {name!r}: " + ("no reason" if named else "names no cited provision"))
    return cited, problems


def _section(text: str, heading: str) -> list[str]:
    """Lines under a `## <heading>` up to the next `## ` heading."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.rstrip() == f"## {heading}":
            out: list[str] = []
            for nxt in lines[i + 1:]:
                if nxt.startswith("## "):
                    break
                out.append(nxt)
            return out
    return []


def _provision_text(spec: str, provision: str) -> str | None:
    """The text of a provision in a spec, trailing whitespace stripped per line, or None when absent."""
    if provision.startswith("E"):
        lines, start = _section(spec, "Acceptance Criteria"), None
        for i, line in enumerate(lines):
            if line.startswith(f"- **{provision}:**"):
                start = i
                break
        if start is None:
            return None
        body = [lines[start]]
        for line in lines[start + 1:]:
            if line.startswith("#") or (line.strip() and not line[0].isspace()):
                break
            body.append(line)
    else:
        title = provision[len('Decisions "'):-1]
        lines, start = _section(spec, "Decisions"), None
        for i, line in enumerate(lines):
            if line.rstrip() == f"### {title}":
                start = i
                break
        if start is None:
            return None
        body = [lines[start]]
        for line in lines[start + 1:]:
            if line.startswith("#"):
                break
            body.append(line)
    return "\n".join(line.rstrip() for line in body).strip()


def _superseding(spec: str, title: str) -> str | None:
    """The heading of a Decisions entry other than `title` that names it and says replaces or supersedes."""
    lines = _section(spec, "Decisions")
    heads = [i for i, line in enumerate(lines) if line.startswith("### ")]
    for n, i in enumerate(heads):
        if lines[i][4:].rstrip() == title:
            continue
        end = heads[n + 1] if n + 1 < len(heads) else len(lines)
        body = "\n".join(lines[i:end])
        if title in body and re.search(r"replaces|supersedes", body, re.IGNORECASE):
            return lines[i][4:].rstrip()
    return None


def _fail(category: str, items: list[str]) -> tuple[str, str]:
    return "fail", f"{category}: " + "; ".join(items)


def evaluate(entry: str, repo: str, readers) -> tuple[str, str]:
    """Judge the evidence of a sort entry: `("pass", detail)` or `("fail", detail)`; never raises."""
    cited, missing = _parse(entry, repo)
    if missing:
        return _fail("missing", missing)
    try:
        main = readers.main_commit(repo)
    except Exception as exc:  # any reader failure is a fail, never an exception
        return _fail("unreadable", [f"main_commit: {exc}"])
    unreadable: list[str] = []
    stale: list[str] = []
    cache: dict[tuple[str, str], str] = {}

    def read(path: str, ref: str) -> str | None:
        key = (path, ref)
        if key not in cache:
            try:
                cache[key] = readers.spec_text(repo, path, ref)
            except Exception as exc:
                unreadable.append(f"spec_text {path} at {ref[:12]}: {exc}")
                return None
        return cache[key]

    for c in cited:
        label = f"{c['path']} {c['provision']}"
        try:
            reachable = readers.reachable(repo, c["commit"], main)
        except Exception as exc:
            unreadable.append(f"reachable {c['commit'][:12]}: {exc}")
            reachable = True
        pinned, current = read(c["path"], c["commit"]), read(c["path"], main)
        if not reachable:
            stale.append(f"{label}: pinned commit {c['commit'][:12]} is not reachable from main {main[:12]}")
        if pinned is None or current is None:
            continue
        then, now = _provision_text(pinned, c["provision"]), _provision_text(current, c["provision"])
        if then is None:
            stale.append(f"{label}: absent at the pinned commit")
        if now is None:
            stale.append(f"{label}: absent at main {main[:12]}")
        if then is not None and now is not None and then != now:
            stale.append(f"{label}: text differs between the pinned commit and main {main[:12]}")
        if now is not None and c["provision"].startswith("Decisions"):
            newer = _superseding(current, c["provision"][len('Decisions "'):-1])
            if newer:
                stale.append(f"{label}: superseded by Decisions entry {newer!r}")
    if unreadable:
        return _fail("unreadable", unreadable)
    if stale:
        return _fail("stale", stale)
    names = ", ".join(f"{c['path']} {c['provision']}" for c in cited)
    return "pass", f"evidence current: {names}; compared against main {main}"
