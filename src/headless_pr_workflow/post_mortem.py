"""Print the fixed post-mortem facts of a merged Story, Task or Bug, and of a closure.

Read-only: every call is a GitHub GET. The facts and the deviation test are defined in
docs/POST-MORTEM.md. Review counting reuses `review_rounds` and is not redefined here.
"""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any
from urllib.parse import quote

from .closure_verification import LESSON_PROPOSALS_HEADING, POST_MORTEM_HEADING, SUMMARY_HEADING, summary_section
from .github import GHCommandError
from .review_rounds import GhJson, _ts, count_pr, fetch_pr_data, gh_json

EXECUTABLE_TYPES = ("type:story", "type:task", "type:bug")
CLOSURE_TYPES = ("type:feature", "type:epic")
DEVIATION_REASONS = ("review blocker", "CI loop", "rework", "residual risk")
CI_CHECK_NAME = "pytest"
CI_PART_PREFIX = "pytest-part ("
CI_FAILED = ("failure", "timed_out")

_CLOSES = re.compile(r"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s*:?\s+(?:[\w.-]+/[\w.-]+)?#(\d+)", re.IGNORECASE)
_CATCH_ALL = re.compile(r"^Catch-all issue: #(\d+)\s*$", re.MULTILINE)
_RESIDUAL = "residual risk:"


class PostMortemError(Exception):
    """A fact cannot be read or the target is invalid; the message is one line."""


def _read(fetch: GhJson, args: list[str]) -> Any:
    try:
        return fetch(args)
    except GHCommandError as error:
        detail = " ".join(str(error).split())
        raise PostMortemError(f"cannot read {' '.join(args[-1:])}: {detail}") from error


def _paged(fetch: GhJson, repo: str, path: str) -> list[Any]:
    return _read(fetch, ["api", "--paginate", f"repos/{repo}/{path}"]) or []


def _closes(body: str | None, number: int) -> bool:
    return any(int(m) == number for m in _CLOSES.findall(body or ""))


def _labels(issue: dict[str, Any]) -> list[str]:
    return [(l["name"] if isinstance(l, dict) else l) for l in issue.get("labels") or []]


def _is_session_summary(body: str | None, command: str) -> bool:
    text = body or ""
    return "## Session Summary" in text and re.search(rf"^Command: {re.escape(command)}\s*$", text, re.MULTILINE) is not None


def _summary_line(body: str, name: str) -> str:
    match = re.search(rf"^{name}: (.*)$", body, re.MULTILINE)
    return match.group(1).strip() if match else ""


def residual_risks(body: str) -> list[str]:
    """The `residual risk:` items of one Session Summary's `Deviation:` line (items are joined by `; `)."""
    items = [item.strip() for item in _summary_line(body, "Deviation").split(";")]
    return [item for item in items if item.lower().startswith(_RESIDUAL)]


def deviation_reasons(*, p1: int, changes_requested: int, failed_heads: int, reopened: int, other_closed_prs: int, residual: int) -> list[str]:
    reasons = []
    if p1 >= 1 or changes_requested >= 1:
        reasons.append("review blocker")
    if failed_heads >= 2:
        reasons.append("CI loop")
    if reopened >= 1 or other_closed_prs >= 1:
        reasons.append("rework")
    if residual >= 1:
        reasons.append("residual risk")
    return reasons


def _check_runs(fetch: GhJson, repo: str, sha: str) -> list[dict[str, Any]]:
    data = _read(fetch, ["api", "--paginate", f"repos/{repo}/commits/{sha}/check-runs"]) or []
    pages = data if isinstance(data, list) else [data]
    runs: list[dict[str, Any]] = []
    for page in pages:
        runs.extend(page.get("check_runs") or [])
    return runs


def _latest(runs: list[dict[str, Any]]) -> dict[str, Any]:
    return max(runs, key=lambda r: (r.get("started_at") or "", r.get("id") or 0))


def _pytest_failed_heads(fetch: GhJson, repo: str, shas: list[str]) -> tuple[int, int]:
    """(commits with a failed test part, commits that have a `pytest` or `pytest-part` run).

    A commit with `pytest-part (<n>)` runs is failed when the latest run of any part concluded
    `failure` or `timed_out`; the summary `pytest` check is not read then, because it fails when
    the parts were only cancelled. A commit with no part run falls back to its latest `pytest` run.
    """
    failed = checked = 0
    for sha in shas:
        runs = _check_runs(fetch, repo, sha)
        parts: dict[str, list[dict[str, Any]]] = {}
        for r in runs:
            name = r.get("name") or ""
            if name.startswith(CI_PART_PREFIX):
                parts.setdefault(name, []).append(r)
        summary = [r for r in runs if r.get("name") == CI_CHECK_NAME]
        if parts:
            checked += 1
            if any(_latest(rs).get("conclusion") in CI_FAILED for rs in parts.values()):
                failed += 1
        elif summary:
            checked += 1
            if _latest(summary).get("conclusion") == "failure":
                failed += 1
    return failed, checked


def _find_prs(fetch: GhJson, repo: str, issue: int) -> tuple[list[dict[str, Any]], int]:
    """The PRs that close the issue (from its timeline cross-references) and the reopened count."""
    events = _paged(fetch, repo, f"issues/{issue}/timeline")
    reopened = sum(1 for e in events if e.get("event") == "reopened")
    seen: set[int] = set()
    pulls: list[dict[str, Any]] = []
    for event in events:
        if event.get("event") != "cross-referenced":
            continue
        source = (event.get("source") or {}).get("issue") or {}
        number = source.get("number")
        if not source.get("pull_request") or number in seen:
            continue
        full_name = (source.get("repository") or {}).get("full_name")
        if full_name and full_name != repo:
            continue
        seen.add(number)
        pull = _read(fetch, ["api", f"repos/{repo}/pulls/{number}"])
        if pull and _closes(pull.get("body"), issue):
            pulls.append(pull)
    return pulls, reopened


def collect_story(
    repo: str, issue: int, *, pr: int | None = None, fetch: GhJson = gh_json
) -> tuple[dict[str, Any], str | None]:
    """The post-mortem facts of one issue; also the creation time of its merged PR."""
    data = _read(fetch, ["api", f"repos/{repo}/issues/{issue}"])
    if not data or data.get("pull_request"):
        raise PostMortemError(f"#{issue} is not an issue")
    types = [l for l in _labels(data) if l in EXECUTABLE_TYPES]
    if not types:
        raise PostMortemError(f"#{issue} is not type:story, type:task or type:bug")
    pulls, reopened = _find_prs(fetch, repo, issue)
    merged = [p for p in pulls if p.get("merged_at")]
    if pr is not None:
        chosen = _read(fetch, ["api", f"repos/{repo}/pulls/{pr}"])
        if not chosen or not chosen.get("merged_at"):
            raise PostMortemError(f"PR #{pr} is not a merged pull request")
    elif merged:
        chosen = max(merged, key=lambda p: (p["merged_at"], p["number"]))
    else:
        raise PostMortemError(f"no merged PR closes #{issue}")
    number = chosen["number"]
    other_closed = [p for p in pulls if p["number"] != number and not p.get("merged_at") and p.get("state") == "closed"]

    raw = fetch_pr_data(repo, number, fetch=fetch, need_issue=False)
    if raw is None:
        raise PostMortemError(f"PR #{number} is not a merged pull request")
    counts = count_pr(raw)
    changes_requested = sum(1 for r in raw["reviews"] if r.get("state") == "CHANGES_REQUESTED")
    failed, checked = _pytest_failed_heads(fetch, repo, [c["sha"] for c in raw["commits"] if c.get("sha")])

    summaries = [c["body"] for c in raw["issue_comments"] if _is_session_summary(c.get("body"), "implement")]
    stopped = sum(1 for body in summaries if _summary_line(body, "Next") == "implementation")
    risks = residual_risks(summaries[-1]) if summaries else []

    catch_all: list[int] = []
    for comment in _paged(fetch, repo, f"pulls/{number}/comments"):
        if comment.get("in_reply_to_id"):
            for match in _CATCH_ALL.findall(comment.get("body") or ""):
                if int(match) not in catch_all:
                    catch_all.append(int(match))

    hours = None
    created, merged_at = _ts(chosen.get("created_at")), _ts(chosen.get("merged_at"))
    if created and merged_at:
        hours = round((merged_at - created).total_seconds() / 3600, 1)
    reasons = deviation_reasons(
        p1=counts["p1_findings"],
        changes_requested=changes_requested,
        failed_heads=failed,
        reopened=reopened,
        other_closed_prs=len(other_closed),
        residual=len(risks),
    )
    facts = {
        "issue": issue,
        "type": types[0],
        "pr": number,
        "merged_at": chosen.get("merged_at"),
        "hours_to_merge": hours,
        "review": {
            "requests": counts["review_requests"],
            "codex_reviews": counts["codex_reviews"],
            "p1_findings": counts["p1_findings"],
            "fix_rounds": counts["fix_rounds"],
            "changes_requested": changes_requested,
        },
        "ci": {"failed_heads": failed, "commits_checked": checked},
        "sessions": {"implement": len(summaries), "next_implementation": stopped},
        "rework": {"reopened": reopened, "other_prs_closed_without_merge": [p["number"] for p in other_closed]},
        "residual_risks": risks,
        "catch_all_issues": catch_all,
        "deviation": reasons,
        "required": types[0] == "type:bug" or bool(reasons),
    }
    return facts, chosen.get("created_at")


def format_story(facts: dict[str, Any]) -> str:
    r, ci, s, w = facts["review"], facts["ci"], facts["sessions"], facts["rework"]
    closed = ", ".join(f"#{n}" for n in w["other_prs_closed_without_merge"]) or "none"
    lines = [
        "## Post-mortem facts",
        f"<!-- hpw:post-mortem issue={facts['issue']} pr={facts['pr']} -->",
        f"- Issue: #{facts['issue']} ({facts['type']})",
        f"- Merged PR: #{facts['pr']}, merged {facts['merged_at']}, {facts['hours_to_merge']} hours from creation to merge",
        f"- Review: {r['requests']} review requests, {r['codex_reviews']} Codex reviews, {r['p1_findings']} P1 findings, "
        f"{r['fix_rounds']} fix rounds, {r['changes_requested']} CHANGES_REQUESTED reviews",
        f"- CI: {ci['failed_heads']} of {ci['commits_checked']} commits checked failed pytest",
        f"- Sessions: {s['implement']} implement Session Summaries, {s['next_implementation']} with Next: implementation",
        f"- Rework: {w['reopened']} reopened events, other closing PRs closed without merge: {closed}",
        "- Residual risks: " + (" | ".join(facts["residual_risks"]) or "none"),
        "- Catch-all issues: " + (", ".join(f"#{n}" for n in facts["catch_all_issues"]) or "none"),
        "- Deviation: " + (", ".join(facts["deviation"]) or "none"),
    ]
    return "\n".join(lines)


def _search(fetch: GhJson, repo: str, phrase: str, number: int) -> list[dict[str, Any]]:
    query = quote(f'repo:{repo} is:issue "{phrase} #{number}" in:body')
    data = _read(fetch, ["api", "--paginate", f"search/issues?q={query}&per_page=100"]) or []
    pages = data if isinstance(data, list) else [data]
    items = [i for page in pages for i in (page.get("items") or [])]
    pattern = re.compile(rf"{re.escape(phrase)} #{number}(?!\d)")
    return [i for i in items if pattern.search(i.get("body") or "")]


def _decision_blockers(fetch: GhJson, repo: str, number: int) -> int:
    comments = _paged(fetch, repo, f"issues/{number}/comments")
    return sum(
        1
        for c in comments
        if "## Blocked Declaration" in (c.get("body") or "") and re.search(r"^Type: decision\s*$", c["body"], re.MULTILINE)
    )


def collect_closure(repo: str, issue: int, *, fetch: GhJson = gh_json) -> dict[str, Any]:
    target = _read(fetch, ["api", f"repos/{repo}/issues/{issue}"])
    types = [l for l in _labels(target or {}) if l in CLOSURE_TYPES]
    if not target or target.get("pull_request") or not types:
        raise PostMortemError(f"#{issue} is not type:feature or type:epic")
    kind = types[0]
    is_epic = kind == "type:epic"
    children: dict[int, dict[str, Any]] = {}
    features: list[int] = []
    if is_epic:
        for item in _search(fetch, repo, "Parent epic:", issue):
            labels = _labels(item)
            if "type:feature" in labels:
                features.append(item["number"])
            elif any(l in EXECUTABLE_TYPES for l in labels):
                children.setdefault(item["number"], {"item": item, "feature": None})
        for feature in features:
            for item in _search(fetch, repo, "Feature group:", feature):
                if any(l in EXECUTABLE_TYPES for l in _labels(item)):
                    entry = children.setdefault(item["number"], {"item": item, "feature": feature})
                    entry["feature"] = feature
    else:
        for item in _search(fetch, repo, "Feature group:", issue):
            if any(l in EXECUTABLE_TYPES for l in _labels(item)):
                children.setdefault(item["number"], {"item": item, "feature": None})

    rows: list[dict[str, Any]] = []
    created: list[datetime] = []
    merged: list[datetime] = []
    for number in sorted(children):
        entry = children[number]
        if entry["item"].get("state") != "closed":
            continue
        row: dict[str, Any] = {"child": number, "feature": entry["feature"], "type": None, "story": None}
        try:
            facts, pr_created = collect_story(repo, number, fetch=fetch)
        except PostMortemError as error:
            if not str(error).startswith("no merged PR"):
                raise
            row["type"] = next(l for l in _labels(entry["item"]) if l in EXECUTABLE_TYPES)
            rows.append(row)
            continue
        row["type"], row["story"] = facts["type"], facts
        for stamp, bucket in ((pr_created, created), (facts["merged_at"], merged)):
            if _ts(stamp):
                bucket.append(_ts(stamp))
        rows.append(row)

    stories = [r["story"] for r in rows if r["story"]]
    totals = {
        "children": len(rows),
        "with_merged_pr": len(stories),
        "deviations": sum(1 for s in stories if s["deviation"]),
        "p1_findings": sum(s["review"]["p1_findings"] for s in stories),
        "fix_rounds": sum(s["review"]["fix_rounds"] for s in stories),
        "failed_pytest_heads": sum(s["ci"]["failed_heads"] for s in stories),
        "reopened": sum(s["rework"]["reopened"] for s in stories),
        "residual_risks": sum(len(s["residual_risks"]) for s in stories),
    }
    blockers = sum(_decision_blockers(fetch, repo, n) for n in [issue, *features, *sorted(children)])
    elapsed = round((max(merged) - min(created)).total_seconds() / 3600, 1) if created and merged else None
    return {
        "target": issue,
        "type": kind,
        "children": [
            {"child": r["child"], "feature": r["feature"], "type": r["type"], **(r["story"] or {"merged_pr": None})}
            for r in rows
        ],
        "totals": totals,
        "decision_blockers": blockers,
        "elapsed_hours": elapsed,
    }


def format_closure(report: dict[str, Any]) -> str:
    epic = report["type"] == "type:epic"
    head = ["Child", *(["Feature"] if epic else []), "Type", "Deviation", "P1 findings", "Fix rounds", "Failed pytest heads", "Reopened", "Residual risks"]
    lines = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for row in report["children"]:
        prefix = [f"#{row['child']}"] + ([f"#{row['feature']}" if row["feature"] else "-"] if epic else []) + [row["type"]]
        if "pr" not in row:
            cells = prefix + ["no merged PR"] + ["-"] * 5
        else:
            cells = prefix + [
                ", ".join(row["deviation"]) or "none",
                str(row["review"]["p1_findings"]),
                str(row["review"]["fix_rounds"]),
                str(row["ci"]["failed_heads"]),
                str(row["rework"]["reopened"]),
                str(len(row["residual_risks"])),
            ]
        lines.append("| " + " | ".join(cells) + " |")
    t = report["totals"]
    lines.append(
        f"Totals: {t['children']} children, {t['with_merged_pr']} with a merged PR, {t['deviations']} with a deviation, "
        f"{t['p1_findings']} P1 findings, {t['fix_rounds']} fix rounds, {t['failed_pytest_heads']} failed pytest heads, "
        f"{t['reopened']} reopened, {t['residual_risks']} residual risks"
    )
    lines.append(f"Decision blockers declared: {report['decision_blockers']}")
    elapsed = report["elapsed_hours"]
    lines.append("Elapsed: " + ("unknown" if elapsed is None else f"{elapsed} hours from the first child PR's creation to the last child PR's merge"))
    return "\n".join(lines)


def _closure_summary(fetch: GhJson, repo: str, number: int) -> dict[str, Any]:
    marker = f"<!-- verify-closure:issue={number};main="
    found = [
        c
        for c in _paged(fetch, repo, f"issues/{number}/comments")
        if SUMMARY_HEADING in (c.get("body") or "").splitlines() and marker in c["body"]
    ]
    if not found:
        raise PostMortemError(f"#{number} has no Technical Closure Verification summary")
    return max(found, key=lambda c: c.get("created_at") or "")


def _retro_part(fetch: GhJson, repo: str, number: int, heading: str) -> list[str]:
    comment = _closure_summary(fetch, repo, number)
    lines = [heading, "", f"Summary: {comment.get('html_url', '')}"]
    for section in (POST_MORTEM_HEADING, LESSON_PROPOSALS_HEADING):
        text = summary_section(comment["body"], section)
        if not text:
            raise PostMortemError(f"the summary of #{number} has no {section.lstrip('# ')} section")
        lines += ["", section, text]
    return lines


def render_retro(repo: str, epic: int, *, fetch: GhJson = gh_json) -> str:
    """The retro.md text of a closed Epic from its and its Features' closure summaries."""

    target = _read(fetch, ["api", f"repos/{repo}/issues/{epic}"])
    if not target or target.get("pull_request") or "type:epic" not in _labels(target):
        raise PostMortemError(f"#{epic} is not type:epic")
    if target.get("state") != "closed":
        raise PostMortemError(f"Epic #{epic} is open")
    features = sorted(
        (i for i in _search(fetch, repo, "Parent epic:", epic) if "type:feature" in _labels(i)),
        key=lambda i: i["number"],
    )
    still_open = [f"#{i['number']}" for i in features if i.get("state") != "closed"]
    if still_open:
        raise PostMortemError(f"Feature {', '.join(still_open)} is open")
    lines = [f"# Retro: Epic #{epic} — {target.get('title', '')}", "", f"Closed: {(target.get('closed_at') or '')[:10]}", ""]
    lines += _retro_part(fetch, repo, epic, f"## Epic #{epic}")
    for feature in features:
        lines += ["", *_retro_part(fetch, repo, feature["number"], f"## Feature #{feature['number']} — {feature.get('title', '')}")]
    return "\n".join(lines)
