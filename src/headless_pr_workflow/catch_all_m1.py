"""The closed-Epic M1 decision of the catch-all sort: one comparison from interpreted facts to proposed effects (#1190, Epic #530 E2).
`compare` is stdlib-only and pure: its readers are injected and it reads no clock; `run` turns its result into the entry, the PO decision request and the next action.
`LocalReaders` is the production reader set: the spec text from the local git object store and the Epic state through `gh`.
The Tech Lead interprets the spec text; a facts file that carries a verdict is refused, and any uncertainty gives a PO decision request, never M1.
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field

from .catch_all import CATCH_ALL_EPIC, CATCH_ALL_FEATURE
from .next_step import GITHUB_REPLY, NextStepError, build as build_next_step

GENERAL_LINE = 'spec #530 → Decisions "Allowed maintenance and where the line goes — 2026-11-13"'

# The comparable facts a facts file may carry; any other key is refused (exit 2).
TOP_KEYS = (
    "issue",
    "epic",
    "spec_url",
    "criterion",
    "covered_conditions",
    "required_behaviours",
    "requested_behaviours",
    "changed_paths",
    "home_epic",
    "working_title",
)
NESTED_KEYS = {
    "criterion": ("id", "wording"),
    "covered_conditions": ("id", "text"),
    "required_behaviours": ("id", "condition", "requires", "observed"),
    "requested_behaviours": ("id", "behaviour", "restores"),
}
# Keys that would hand the comparison its answer; named in the refusal.
VERDICT_KEYS = frozenset(
    {"class", "m_class", "entry", "blocker", "outcome", "result", "verdict", "next_action", "restores_only", "maintenance", "decision"}
)
# M9: a change to these paths is never allowed maintenance, judged from the changed paths.
# The approval gate counts with every file that evaluates, enforces or reports its result, not only its policy modules;
# tests/test_catch_all_m1.py fails when a file that reads the gate result is missing here.
M9_FILES = (
    "docs/MERGE-POLICY.md",
    "docs/required-check-policy.json",
    "src/headless_pr_workflow/approval_check.py",
    "src/headless_pr_workflow/review_sha.py",
    "src/headless_pr_workflow/review_policy.py",
    "src/headless_pr_workflow/re_review_needed.py",
    "src/headless_pr_workflow/required_check_policy.py",
    "src/headless_pr_workflow/pre_merge.py",
    "src/headless_pr_workflow/merge_pr.py",
    "src/headless_pr_workflow/merge_owner.py",
    "src/headless_pr_workflow/cli_pr_merge.py",
    "src/headless_pr_workflow/cli_pr_review.py",
    "src/headless_pr_workflow/github/review_threads.py",
    "src/headless_pr_workflow/cli.py",
    "src/headless_pr_workflow/pr_takeover.py",
    "src/headless_pr_workflow/target_branch.py",
    "src/headless_pr_workflow/workflow_status.py",
    "scripts/merge-gate-summary",
    "scripts/dispatcher-merge.sh",
    ".claude/commands/merge.md",
    ".claude/commands/review.md",
)
M9_PREFIXES = ("docs/decisions/", "specs/", "src/headless_pr_workflow/codex_review_bookkeeping")

_SPEC_URL = re.compile(
    r"^https://github\.com/(?P<repo>[^/\s]+/[^/\s]+)/blob/(?P<commit>[0-9a-f]{40})/(?P<path>specs/(?P<epic>\d+)-[^/\s]+/spec\.md)$"
)


class FactsError(ValueError):
    """The facts file cannot be compared: unreadable, not JSON, a missing, unknown or verdict field, or an unreadable pin (exit 2)."""


@dataclass(frozen=True)
class Comparison:
    result: str  # "m1" or "decision"
    reasons: tuple[str, ...]
    m9: bool = False
    breaches: tuple[dict, ...] = field(default=())


def _norm(value: object) -> str:
    return " ".join(str(value or "").split())


def _missing(value: object) -> bool:
    return value is None or (isinstance(value, (str, list)) and not (value.strip() if isinstance(value, str) else value))


def parse_facts(text: str) -> dict:
    """The facts as a dict; raise FactsError for non-JSON, a missing, unknown or verdict-carrying key, or a wrong shape."""
    try:
        facts = json.loads(text)
    except ValueError as exc:
        raise FactsError(f"the facts file is not valid JSON: {exc}") from None
    _check_keys(facts, TOP_KEYS, "facts")
    for key in ("issue", "epic", "home_epic"):
        if facts[key] is not None and (isinstance(facts[key], bool) or not isinstance(facts[key], int)):
            raise FactsError(f"`{key}` must be an issue number")
    if isinstance(facts["changed_paths"], list) and not all(isinstance(p, str) for p in facts["changed_paths"]):
        raise FactsError("`changed_paths` must be a list of paths")
    for key, allowed in NESTED_KEYS.items():
        value = facts[key]
        items = [value] if key == "criterion" else value
        if key != "criterion" and not isinstance(value, list):
            if value is None:
                continue
            raise FactsError(f"`{key}` must be a list")
        for n, item in enumerate(items or []):
            if item is not None:
                _check_keys(item, allowed, key if key == "criterion" else f"{key}[{n}]")
    if not _missing(facts["spec_url"]) and not _SPEC_URL.match(str(facts["spec_url"])):
        raise FactsError("the pin cannot be read: `spec_url` is not https://github.com/<owner>/<repo>/blob/<40-hex commit>/specs/<n>-<slug>/spec.md")
    return facts


def _check_keys(obj: object, allowed: tuple[str, ...], where: str) -> None:
    if not isinstance(obj, dict):
        raise FactsError(f"`{where}` must be a JSON object")
    for key in obj:
        if key.lower() in VERDICT_KEYS:
            raise FactsError(f"`{where}` carries the verdict-carrying field `{key}`; the comparison decides, the facts do not")
        if key not in allowed:
            raise FactsError(f"`{where}` has the unknown field `{key}`")
    for key in allowed:
        if key not in obj:
            raise FactsError(f"`{where}` lacks the field `{key}`")


def criterion_wording(spec: str, criterion_id: str) -> str | None:
    """The wording of `- **<id>:** …` under `## Acceptance Criteria`, without its sub-items, whitespace collapsed; None when absent."""
    lines, inside = spec.splitlines(), False
    for i, line in enumerate(lines):
        if line.startswith("## "):
            inside = line.rstrip() == "## Acceptance Criteria"
            continue
        prefix = f"- **{criterion_id}:**"
        if inside and line.startswith(prefix):
            body = [line[len(prefix):]]
            for nxt in lines[i + 1:]:
                if not nxt.strip() or not nxt[0].isspace() or nxt.lstrip().startswith("- "):
                    break
                body.append(nxt)
            return _norm(" ".join(body))
    return None


def _missing_facts(facts: dict) -> list[str]:
    reasons = [f"missing fact: `{key}`" for key in TOP_KEYS if _missing(facts[key])]
    if not _missing(facts["criterion"]):
        reasons += [f"missing fact: `criterion.{k}`" for k in ("id", "wording") if _missing(facts["criterion"][k])]
    for key, allowed in NESTED_KEYS.items():
        if key == "criterion" or _missing(facts[key]):
            continue
        for n, item in enumerate(facts[key]):
            if item is None:
                reasons.append(f"missing fact: `{key}[{n}]`")
                continue
            reasons += [f"missing fact: `{key}[{n}].{k}`" for k in allowed if k != "restores" and _missing(item[k])]
    return reasons


def _pin_reasons(facts: dict, readers, repo: str | None) -> list[str]:
    """The Epic is closed, the pin is readable and reachable from main, and the criterion wording equals the spec's at the pin."""
    pin = _SPEC_URL.match(facts["spec_url"])
    epic, reasons = facts["epic"], []
    if repo and pin["repo"] != repo:
        reasons.append(f"the pinned spec URL names {pin['repo']}, not {repo}")
    if int(pin["epic"]) != epic:
        reasons.append(f"the pinned spec {pin['path']} is not the spec of Epic #{epic}")
    try:
        state = readers.epic_state(pin["repo"], epic)
        if state != "closed":
            reasons.append(f"Epic #{epic} is not closed (state: {state})")
    except Exception as exc:
        reasons.append(f"the state of Epic #{epic} is unreadable: {exc}")
    try:
        if not readers.reachable(pin["commit"]):
            reasons.append(f"the pinned commit {pin['commit'][:12]} is not reachable from main")
    except Exception as exc:
        reasons.append(f"reachability of the pinned commit {pin['commit'][:12]} is unreadable: {exc}")
    try:
        spec = readers.spec_text(pin["commit"], pin["path"])
    except Exception as exc:
        return reasons + [f"the spec at the pinned commit {pin['commit'][:12]} is unreadable: {exc}"]
    criterion = facts["criterion"]
    wording = criterion_wording(spec, criterion["id"])
    if wording is None:
        reasons.append(f"criterion {criterion['id']} is absent from {pin['path']} at {pin['commit'][:12]}")
    elif wording != _norm(criterion["wording"]):
        reasons.append(f"the wording of {criterion['id']} differs from {pin['path']} at {pin['commit'][:12]}")
    return reasons


def _breaches(facts: dict) -> tuple[list[dict], list[str]]:
    """Required behaviours observed otherwise under a covered condition, and the reasons when there is none."""
    covered = {c["id"]: c["text"] for c in facts["covered_conditions"]}
    breaches, reasons = [], []
    for req in facts["required_behaviours"]:
        if req["condition"] not in covered:
            reasons.append(f"{req['id']} names the condition {req['condition']}, which the criterion does not cover")
        elif _norm(req["observed"]) != _norm(req["requires"]):
            breaches.append({**req, "condition_text": covered[req["condition"]]})
    if not breaches:
        reasons.append("no breach: no required behaviour was observed otherwise under a covered condition")
    return breaches, reasons


def _request_reasons(facts: dict, breaches: list[dict]) -> list[str]:
    """The general line: every requested behaviour only restores a breached required behaviour, as the criterion requires it."""
    required = {r["id"]: r for r in facts["required_behaviours"]}
    breached = {b["id"] for b in breaches}
    reasons = []
    for q in facts["requested_behaviours"]:
        restores = q["restores"]
        if _missing(restores):
            reasons.append(f"general line: {q['id']} ({_norm(q['behaviour'])}) restores no required behaviour; the criterion does not require it")
        elif restores not in required:
            reasons.append(f"general line: {q['id']} names {restores}, which is not a required behaviour")
        elif restores not in breached:
            reasons.append(f"general line: {q['id']} restores {restores}, which is not breached")
        elif _norm(q["behaviour"]) != _norm(required[restores]["requires"]):
            reasons.append(
                f"general line: {q['id']} asks for {_norm(q['behaviour'])}; {restores} requires {_norm(required[restores]['requires'])}"
            )
    return reasons


def _m9_paths(paths: list[str]) -> list[str]:
    return [p for p in paths if p in M9_FILES or p.startswith(M9_PREFIXES)]


def _admits_m1(reasons: list[str]) -> bool:
    """The closed-Epic M1 rule: M1 only when no check failed."""
    return not reasons


def compare(facts: dict, readers, repo: str | None = None) -> Comparison:
    """Compare parsed facts; M1 only for a breach under the covered conditions with a request confined to restoring it."""
    reasons = _missing_facts(facts)
    if reasons:
        return Comparison("decision", tuple(reasons))
    reasons = _pin_reasons(facts, readers, repo)
    breaches, breach_reasons = _breaches(facts)
    reasons += breach_reasons + _request_reasons(facts, breaches)
    m9 = _m9_paths(facts["changed_paths"])
    if m9:
        reasons.append("M9: the fix changes " + ", ".join(f"`{p}`" for p in m9))
    if _admits_m1(reasons):
        return Comparison("m1", (), breaches=tuple(breaches))
    return Comparison("decision", tuple(reasons), m9=bool(m9), breaches=tuple(breaches))


def _entry(facts: dict, comparison: Comparison, date: str) -> str:
    criterion, epic = facts["criterion"], facts["epic"]
    path = _SPEC_URL.match(facts["spec_url"])["path"]
    lines = [
        f"### Catch-all sort — {date}",
        "",
        f"Maintenance M1 under #{CATCH_ALL_EPIC} and #{CATCH_ALL_FEATURE}: the fix restores criterion {criterion['id']} of closed Epic #{epic}'s merged spec and nothing else.",
        f"Criterion: [`{path}`]({facts['spec_url']}) → {criterion['id']}: \"{_norm(criterion['wording'])}\"",
    ]
    for b in comparison.breaches:
        lines.append(f"Breach: {b['id']} under {b['condition']} ({_norm(b['condition_text'])}) requires {_norm(b['requires'])}; observed {_norm(b['observed'])}.")
    for q in facts["requested_behaviours"]:
        lines.append(f"Restores: {q['id']} restores {q['restores']} ({_norm(q['behaviour'])}).")
    lines.append(
        f"General line ({GENERAL_LINE}): every requested behaviour restores behaviour the criterion already requires, "
        "and no changed path is a merge-policy, approval-gate, ADR or spec file."
    )
    return "\n".join(lines)


def _step(command: str, number: object, where: str, then: str, option: str | None = None) -> str:
    return build_next_step(command, number, where, then, option).text


def _blocker_request(facts: dict, comparison: Comparison) -> dict:
    n = facts["issue"]
    gap = "; ".join(comparison.reasons)
    return {
        "type": "decision",
        "explanation": f"The closed-Epic M1 comparison does not admit this finding as maintenance: {gap}.",
        "next_steps": [
            _step("/spec", facts["home_epic"], "Claude Code or Codex", f"the PO merges the spec PR and the next `/refine {n}` resumes", "a"),
            _step(f'/spec "{_norm(facts["working_title"])}"', n, "Claude Code or Codex", f"the PO replies `Home: #<epic>` with `/unblock` on #{n}", "b"),
            _step("/unblock", n, GITHUB_REPLY, "the issue is closed as not planned with the chosen `Decision c`", "c"),
        ],
    }


def run(text: str, readers, date: str, repo: str | None = None) -> dict:
    """Parse, compare and render the proposed effects; raise FactsError (exit 2) before any effect is proposed."""
    facts = parse_facts(text)
    comparison = compare(facts, readers, repo)
    if comparison.result == "m1":
        return {
            "result": "m1",
            "entry": _entry(facts, comparison, date),
            "session_summary_line": "Catch-all sort: maintenance M1",
            "blocker_request": None,
            "body_change": "entry-only",
            "next_action": "Sorted; refinement next",
            "reasons": [],
        }
    n = facts["issue"] if isinstance(facts["issue"], int) and facts["issue"] > 0 else None
    if n is None or _missing(facts["home_epic"]) or _missing(facts["working_title"]):
        blocker, next_action = None, "Needs PO decision — the facts lack the issue, home Epic or working title for the next steps"
    else:
        try:
            blocker = _blocker_request(facts, comparison)
            step = _step("/unblock", n, GITHUB_REPLY, f"the dispatcher's next run starts `/refine {n}`")
            next_action = "Needs PO decision — " + step.removeprefix("Next step: ")
        except NextStepError as exc:
            raise FactsError(f"a next step cannot be rendered from the facts: {exc}") from None
    return {
        "result": "decision",
        "entry": None,
        "session_summary_line": "Catch-all sort: decision " + ("M9" if comparison.m9 else "general-line"),
        "blocker_request": blocker,
        "body_change": "none",
        "next_action": next_action,
        "reasons": list(comparison.reasons),
    }


def human(output: dict) -> str:
    """The text a session posts: the entry or the request, the Session Summary line and the next action."""
    lines = [f"Result: {output['result']}", f"Body change: {output['body_change']}"]
    lines += ["Reasons:"] + [f"- {r}" for r in output["reasons"]] if output["reasons"] else ["Reasons: none"]
    if output["entry"]:
        lines += ["", output["entry"], ""]
    if output["blocker_request"]:
        request = output["blocker_request"]
        lines += ["", "Type: decision", request["explanation"], *request["next_steps"], ""]
    lines += [output["session_summary_line"], f"Next action: {output['next_action']}"]
    return "\n".join(lines)


class LocalReaders:
    """Production readers: the spec at the pin from the local git object store, reachability from main, and the Epic state through `gh`."""

    def __init__(self, repo_root: str = "."):
        self.root = repo_root

    def _git(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", self.root, *args], capture_output=True, text=True, timeout=60)

    def spec_text(self, commit: str, path: str) -> str:
        proc = self._git("show", f"{commit}:{path}")
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or f"git show exited {proc.returncode}")
        return proc.stdout

    def reachable(self, commit: str) -> bool:
        for ref in ("refs/remotes/origin/main", "refs/heads/main"):
            if self._git("rev-parse", "--verify", "--quiet", ref).returncode == 0:
                proc = self._git("merge-base", "--is-ancestor", commit, ref)
                if proc.returncode in (0, 1):
                    return proc.returncode == 0
                raise RuntimeError(proc.stderr.strip() or f"git merge-base exited {proc.returncode}")
        raise RuntimeError("no main branch in the local repository")

    def epic_state(self, repo: str, number: int) -> str:
        proc = subprocess.run(
            ["gh", "issue", "view", str(number), "--repo", repo, "--json", "state,labels"],
            capture_output=True, text=True, timeout=60,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.strip() or f"gh exited {proc.returncode}")
        data = json.loads(proc.stdout)
        if "type:epic" not in {label.get("name") for label in data.get("labels", [])}:
            return "not an Epic"
        return str(data.get("state", "")).lower()
