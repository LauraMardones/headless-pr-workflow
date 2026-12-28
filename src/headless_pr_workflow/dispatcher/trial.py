"""The normal-flow trial record (issue #811, spec #160 → Normal-flow trial, ``docs/NORMAL-FLOW-TRIAL.md``)."""

# Before each dispatcher ``/implement`` start, ``record_start`` posts one record on
# the trial Epic (#160): the trial id, the sequence number, the story, its Epic, the
# round, ``eligible`` or ``excluded``, each check's result and evidence, the bounds in
# force and the run URL. The first record of a trial id is preceded by one rules
# record. The recorder only records the dispatcher's choice; it never changes which
# story starts. A record that cannot be written gives ``failed`` (exit 1), and the
# dispatcher starts no session.
#
# Result words: ``written`` (0), ``already`` (0, a replayed run found its own record),
# ``dry-run`` (0), ``failed`` (1).

from __future__ import annotations

import hashlib
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Callable, Mapping

from .facts import _Facts
from .gateway import Gateway, GatewayError
from .marker import Unreadable, dispatcher_marker, resolve_logins
from .session_blocker import decide_open_blocker
from .write import DEFAULT_ATTEMPTS, Result, Settings, _by, write_comment

BLOCK = "trial"
TRIAL_EPIC = 160
RULES_VERSION = "1"
ROUNDS = ("first", "resume", "conflict")

# The eligibility checks of spec #160 → Normal-flow trial, in record order (docs/NORMAL-FLOW-TRIAL.md → Checks).
CHECKS: tuple[tuple[str, str], ...] = (
    ("ready-to-implement", "a first start of a story the scheduler took as ready to implement, "
                           "or a later round of a story this trial recorded as eligible"),
    ("no-open-hard-dependency", "every issue under 'Hard depends on:' is closed"),
    ("size-gate", "scripts/refine-check passes for the story"),
    ("session-fit", "a 'Session fit:' reason in the story body or its latest refine Session Summary"),
    ("allowance", "the GitHub and subscription allowance and reserve check let the start go ahead"),
    ("dispatcher-enabled", "DISPATCHER_ENABLED is true"),
    ("no-po-action-pending", "no open Blocked Declaration and no planned PO decision-document merge on the story"),
)
CHECK_IDS = tuple(check_id for check_id, _ in CHECKS)

_PARENT_EPIC = re.compile(r"^\s*Parent epic:\s*#(\d+)", re.IGNORECASE | re.MULTILINE)
_SESSION_FIT = re.compile(r"^\s*(?:[-*]\s*)?Session fit:[ \t]*(\S.*?)\s*$", re.MULTILINE)
_DECISION_DOC = re.compile(r"Decision-document PR:\s*PO merge", re.IGNORECASE)
_START = re.compile(r"<!-- hpw:dispatcher action=trial-start trial=(\S+) seq=(\d+) story=(\d+) round=(\S+) run=(\S+) -->")

SizeGate = Callable[[str, int], tuple[str, str]]


def trial_id(turns: int, wallclock: int) -> str:
    """The id of the trial under the current rules and bounds; a changed rule or bound gives a new id."""

    rules = "\n".join([RULES_VERSION, *(f"{check_id}: {text}" for check_id, text in CHECKS)])
    digest = hashlib.sha256(f"{rules}\nturns={turns}\nwallclock={wallclock}".encode()).hexdigest()[:10]
    return f"nft-{digest}"


def rules_marker(trial: str, turns: int, wallclock: int) -> str:
    return dispatcher_marker(f"action=trial-rules trial={trial} turns={turns} wallclock={wallclock}")


def start_marker(trial: str, seq: int, story: int, round_: str, run: str) -> str:
    return dispatcher_marker(f"action=trial-start trial={trial} seq={seq} story={story} round={round_} run={run}")


def rules_body(trial: str, turns: int, wallclock: int) -> str:
    lines = [
        "## Normal-flow trial rules",
        rules_marker(trial, turns, wallclock),
        "",
        f"Trial: {trial} (rules version {RULES_VERSION})",
        f"Bounds: AGENT_MAX_TURNS={turns}, AGENT_MAX_WALLCLOCK_SECONDS={wallclock}",
        "Rules: docs/NORMAL-FLOW-TRIAL.md",
        "",
        "A start is eligible when every check passes; otherwise it is recorded as excluded with the failing checks named.",
        "",
        "| Check | Passes when |",
        "|---|---|",
        *(f"| `{check_id}` | {text} |" for check_id, text in CHECKS),
    ]
    return "\n".join(lines) + "\n"


def _cell(text: str) -> str:
    return " ".join(str(text).replace("|", "\\|").split())[:300] or "-"


def start_body(trial: str, seq: int, story: int, epic: str, round_: str, run: str, run_url: str,
               turns: int, wallclock: int, checks: list[dict[str, str]]) -> str:
    failing = [c["id"] for c in checks if c["result"] != "pass"]
    outcome = "eligible" if not failing else f"excluded ({', '.join(failing)})"
    lines = [
        "## Normal-flow trial record",
        start_marker(trial, seq, story, round_, run),
        "",
        f"Trial: {trial}",
        f"Sequence: {seq}",
        f"Story: #{story} (Epic {epic})",
        f"Round: {round_}",
        f"Result: {outcome}",
        f"Bounds: AGENT_MAX_TURNS={turns}, AGENT_MAX_WALLCLOCK_SECONDS={wallclock}",
        f"Run: {run_url}",
        "",
        "| Check | Result | Evidence |",
        "|---|---|---|",
        *(f"| `{c['id']}` | {c['result']} | {_cell(c['evidence'])} |" for c in checks),
    ]
    return "\n".join(lines) + "\n"


# ── checks ────────────────────────────────────────────────────────────────────


def _section(body: str, title: str) -> str:
    match = re.search(rf"^##\s+{re.escape(title)}\s*$(.*?)(?=^##\s|\Z)", body, re.MULTILINE | re.DOTALL)
    return match.group(1) if match else ""


def hard_dependencies(body: str) -> list[int]:
    """The issue numbers listed under 'Hard depends on:' in '## Dependencies' (up to 'Soft depends on:')."""

    deps = _section(body, "Dependencies")
    match = re.search(r"Hard depends on:(.*?)(?=Soft depends on:|\Z)", deps, re.DOTALL | re.IGNORECASE)
    return sorted({int(n) for n in re.findall(r"#(\d+)", match.group(1))}) if match else []


def session_fit(body: str, comments: list[dict[str, Any]], logins: str) -> str | None:
    """The 'Session fit:' reason of the body, else of the latest trusted refine Session Summary; ``None`` when absent."""

    match = _SESSION_FIT.search(body)
    if match:
        return match.group(1)
    for comment in reversed(comments):
        text = str(comment.get("body") or "")
        if _by(comment, logins) and "## Session Summary" in text and re.search(r"^Command:\s*refine", text, re.MULTILINE):
            found = _SESSION_FIT.search(text)
            return found.group(1) if found else None
    return None


def _check(check_id: str, passed: bool, evidence: str) -> dict[str, str]:
    return {"id": check_id, "result": "pass" if passed else "fail", "evidence": evidence}


def run_size_gate(repo: str, story: int) -> tuple[str, str]:
    """``scripts/refine-check`` for the story: ``(pass|fail|unreadable, evidence)``."""

    script = Path(__file__).resolve().parents[3] / "scripts" / "refine-check"
    # The pinned copy has no .git, so the file sizes are read from the checkout (issue #1084).
    root = os.environ.get("DISPATCH_CHECKOUT_ROOT", "").strip()
    if not root or not (Path(root) / ".git").exists():
        return "unreadable", f"DISPATCH_CHECKOUT_ROOT is unset or not a git checkout: {root or '-'}"
    try:
        done = subprocess.run(["python3", str(script), "--issue", str(story), "--repo", repo],
                              capture_output=True, text=True, timeout=300, check=False,
                              env={**os.environ, "REFINE_CHECK_FILE_SIZE_ROOT": root})  # fmt: skip
    except (OSError, subprocess.SubprocessError) as exc:
        return "unreadable", f"refine-check could not run: {exc}"
    lines = done.stdout.strip().splitlines()
    if done.returncode == 0:
        return "pass", "refine-check exit 0"
    if done.returncode == 1:
        failed = [line.split(":", 1)[0] for line in lines[1:] if ": fail" in line]
        return "fail", f"refine-check exit 1: {', '.join(failed) or 'failing checks'}"
    return "unreadable", f"refine-check exit {done.returncode}: {(done.stderr or done.stdout).strip()[:200]}"


def evaluate(gateway: Gateway, repo: str, story: int, round_: str, body: str, comments: list[dict[str, Any]],
             logins: str, trial_starts: list[dict[str, str]], trial: str, allowance: str, env: Mapping[str, str],
             size_gate: SizeGate) -> list[dict[str, str]]:
    """The seven checks with their evidence; a check whose facts cannot be read fails with the cause."""

    checks: list[dict[str, str]] = []
    if round_ == "first":
        checks.append(_check("ready-to-implement", True, "first start: the scheduler took the story as ready to implement"))
    else:
        earlier = [s for s in trial_starts if s["trial"] == trial and s["story"] == str(story) and s["eligible"]]
        checks.append(_check("ready-to-implement", bool(earlier),
                             f"{round_} round of a story recorded eligible at sequence {earlier[0]['seq']}" if earlier
                             else f"{round_} round of a story this trial did not record as eligible"))  # fmt: skip

    deps = hard_dependencies(body)
    open_deps: list[str] = []
    try:
        open_deps = [f"#{n}" for n in deps if gateway.issue_state(n).upper() != "CLOSED"]
        checks.append(_check("no-open-hard-dependency", not open_deps,
                             "no hard dependency" if not deps else
                             (f"open: {', '.join(open_deps)}" if open_deps else f"closed: {', '.join(f'#{n}' for n in deps)}")))
    except GatewayError as exc:
        checks.append(_check("no-open-hard-dependency", False, f"unreadable: {exc}"))

    gate, evidence = size_gate(repo, story)
    checks.append(_check("size-gate", gate == "pass", evidence))

    fit = session_fit(body, comments, logins)
    checks.append(_check("session-fit", fit is not None, f"Session fit: {fit}" if fit else "no session-fit reason"))

    checks.append(_check("allowance", allowance == "start", f"usage gate action: {allowance or '-'}"))

    # The dispatch step runs only behind the guard step's DISPATCHER_ENABLED == true, so unset there means true.
    enabled = (env.get("DISPATCHER_ENABLED") or "true").strip()
    checks.append(_check("dispatcher-enabled", enabled == "true", f"DISPATCHER_ENABLED={enabled}"))

    blocker = decide_open_blocker(_Facts(gateway, env), comments)
    planned = bool(_DECISION_DOC.search(_section(body, "Decisions")))
    reasons = ([f"open {blocker.get('type') or 'Blocked Declaration'} blocker {blocker.get('url') or ''}".strip()] if blocker else []) + \
              (["planned PO decision-document merge"] if planned else [])
    checks.append(_check("no-po-action-pending", not reasons, "; ".join(reasons) or "no open blocker, no planned decision-document merge"))
    return checks


# ── record ────────────────────────────────────────────────────────────────────


def _starts(comments: list[dict[str, Any]], logins: str) -> list[dict[str, Any]]:
    starts = []
    for comment in comments:
        if not _by(comment, logins):
            continue
        text = str(comment.get("body") or "")
        match = _START.search(text)
        if match:
            trial, seq, story, round_, run = match.groups()
            starts.append({"trial": trial, "seq": seq, "story": story, "round": round_, "run": run,
                           "eligible": "\nResult: eligible" in text, "url": comment.get("html_url") or comment.get("url")})  # fmt: skip
    return starts


def _failed(error: str, **fields: Any) -> Result:
    return Result("record", "failed", error=error, fields=fields, block=BLOCK)


def record_start(gateway: Gateway, repo: str, story: int, round_: str, run: str, run_url: str, *, turns: int,
                 wallclock: int, allowance: str, epic: int = TRIAL_EPIC, env: Mapping[str, str] | None = None,
                 size_gate: SizeGate | None = None, dry_run: bool = False, attempts: int = DEFAULT_ATTEMPTS,
                 settings: Settings | None = None) -> Result:
    """Post the rules record (first of a trial) and the start record on ``epic``; fail closed."""

    env = os.environ if env is None else env
    settings = settings or Settings.from_env()
    trial = trial_id(turns, wallclock)
    fields: dict[str, Any] = {"trial": trial, "story": story, "round": round_, "run": run}
    try:
        logins = resolve_logins(gateway, "dispatcher", env)
        epic_comments = gateway.list_comments(epic)
        body = gateway.issue_body(story)
        comments = gateway.list_comments(story)
    except (GatewayError, Unreadable) as exc:
        return _failed(f"read: {exc}", **fields)

    starts = _starts(epic_comments, logins)
    for start in starts:
        if (start["trial"], start["story"], start["round"], start["run"]) == (trial, str(story), round_, run):
            return Result("record", "already", fields={**fields, "seq": int(start["seq"]), "url": start["url"]}, block=BLOCK)

    checks = evaluate(gateway, repo, story, round_, body, comments, logins, starts, trial, allowance, env,
                      size_gate or run_size_gate)  # fmt: skip
    seq = 1 + max((int(s["seq"]) for s in starts if s["trial"] == trial), default=0)
    parent = _PARENT_EPIC.search(body)
    text = start_body(trial, seq, story, f"#{parent.group(1)}" if parent else "-", round_, run, run_url, turns,
                      wallclock, checks)  # fmt: skip
    eligible = all(c["result"] == "pass" for c in checks)
    fields.update({"seq": seq, "eligible": eligible, "failing": [c["id"] for c in checks if c["result"] != "pass"]})
    if dry_run:
        return Result("record", "dry-run", fields={**fields, "body": text}, block=BLOCK)

    marker = rules_marker(trial, turns, wallclock)
    if not any(_by(c, logins) and marker in str(c.get("body") or "") for c in epic_comments):
        rules = write_comment(gateway, epic, rules_body(trial, turns, wallclock), attempts=attempts, settings=settings)
        if rules.result not in ("written", "already"):
            return _failed(f"rules record on #{epic}: {rules.error}", **fields)
    written = write_comment(gateway, epic, text, attempts=attempts, settings=settings)
    if written.result not in ("written", "already"):
        return _failed(f"start record on #{epic}: {written.error}", **fields)
    return Result("record", "written", fields={**fields, "url": written.fields.get("url")}, block=BLOCK)
