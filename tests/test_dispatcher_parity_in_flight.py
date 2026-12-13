"""Parity baseline for the in-flight PR-fact rules (issue #571, Epic #519, Feature #525).

Each rule of this group in the ``docs/DISPATCHER-DECISIONS.md`` inventory has more than one
implementation. For every case below, one set of GitHub facts (open and closed PRs, the story,
its comments, the merge-gate line) goes through each copy of the rule, as its entry point calls
it, and the decision of each copy is recorded in ``BASELINE``. Shell copies run for real in bash
(``scripts/lib/*.sh`` sourced, ``scripts/dispatcher-invoke.sh`` functions extracted) against a
fake ``gh`` that, like the GitHub REST API, returns only the first 100 items of a list read
without ``--paginate``. Python copies get a fake gateway that raises ``GatewayError`` for a read
that fails.

``DIVERGENCES`` lists every case where the copies decide differently, with the resolution class
of the #525 divergence decision (``contract``, ``read defect`` or ``PO decision``). A case whose
copies agree must not be in it, and a divergent case must be. Nothing here changes a decision:
the tests only record today's behaviour, so #556 and #557 can show that consolidation keeps it.

Decisions are normalised per rule, as named in each rule's ``*_decisions`` function.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from headless_pr_workflow.dispatcher import gateway as gateway_mod
from headless_pr_workflow.dispatcher.codex_reserve import waiting_codex_prs
from headless_pr_workflow.dispatcher.codex_worker import work_in_flight
from headless_pr_workflow.dispatcher.facts import _Facts, closes_issue, linked_pr
from headless_pr_workflow.dispatcher.gateway import GatewayError, GhGateway
from headless_pr_workflow.dispatcher.session_blocker import open_session_blocker, read_session_blocker
from headless_pr_workflow.dispatcher.status import derive_status, other_blocker_open
from headless_pr_workflow.dispatcher.write import DEFAULT_PO_LOGIN, _po_unblocked_after
from tests.dispatcher_fakes import BASH, REPO_ROOT, needs_tools
from tests.script_tools import windows_env

pytestmark = needs_tools

REPO = "owner/repo"
STORY = 500
PR = 900
HEAD = "a" * 40
BOT, BK, PO, MEMBER = "hpw-bot", "hpw-bookkeeping", "po-login", "member-login"
T0, T1, T_EARLY = "2026-11-10T10:00:00Z", "2026-11-10T11:00:00Z", "2026-11-10T09:00:00Z"
INVOKE_TEXT = (REPO_ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
POLL_TEXT = (REPO_ROOT / "scripts" / "dispatcher-poll.sh").read_text(encoding="utf-8")
LIB = REPO_ROOT / "scripts" / "lib"
RESOLUTION_CLASSES = ("contract", "read defect", "PO decision")
MERGE_GATE = gateway_mod._merge_gate_module()  # the real scripts/merge-gate-summary, loaded before any stub


# ── Facts ────────────────────────────────────────────────────────────────────


def pr(number: int = PR, body: str = f"Closes #{STORY}", *, draft: bool = False, ref: str = "claude/issue-500-x",
       mergeable: bool | None = True, merged_at: str | None = None) -> dict[str, Any]:  # fmt: skip
    return {"number": number, "state": "open" if merged_at is None else "closed", "body": body, "draft": draft,
            "head": {"sha": HEAD, "ref": ref}, "mergeable": mergeable,
            "mergeable_state": "dirty" if mergeable is False else "clean", "merged_at": merged_at}  # fmt: skip


def fillers(count: int = 100, start: int = 2000) -> list[dict[str, Any]]:
    """PRs linked to another story, listed before the story's own PR (newest first)."""

    return [pr(start + i, "Closes #1") for i in range(count)]


def comment(author: str, body: str, at: str = T0, association: str = "NONE", user_type: str = "User") -> dict[str, Any]:
    return {"user": {"login": author, "type": user_type}, "author_association": association, "body": body,
            "created_at": at, "html_url": f"https://github.com/{REPO}/issues/{STORY}#c-{at}"}  # fmt: skip


def declaration(kind: str, author: str = PO, at: str = T0, declared_by: str = "PO", **extra: Any) -> dict[str, Any]:
    body = f"## Blocked Declaration\n\nType: {kind}\nDeclared by: {declared_by}\nReason: waiting\n"
    return comment(author, body, at, **extra)


def gate_line(mergeable: str = "yes", threads: str = "none", head: str = HEAD[:7]) -> str:
    return (f"Merge gate: policy=pass(required), checks=pass, approval=formal, threads={threads}, "
            f"mergeable={mergeable}, head={head}")  # fmt: skip


def facts(*, open_prs: list | None = None, closed: list | None = None, comments: list | None = None,
          gates: dict[int, str] | None = None, fail: tuple[str, ...] = ()) -> dict[str, Any]:  # fmt: skip
    """``fail`` names the reads that fail: ``open`` (open PRs), ``closed`` (closed PRs), ``comments``, ``gate``."""

    return {"open": open_prs or [], "closed": closed or [], "comments": comments or [], "gates": gates or {},
            "fail": set(fail)}  # fmt: skip


class FakeGateway:
    """The reads of ``Gateway`` the Python copies use; a failing read raises ``GatewayError``."""

    def __init__(self, f: dict[str, Any]) -> None:
        self.f = f

    def list_open_prs(self) -> list[dict[str, Any]]:
        if "open" in self.f["fail"]:
            raise GatewayError("read open pull requests", "HTTP 502")
        return list(self.f["open"])

    def list_comments(self, number: int) -> list[dict[str, Any]]:
        if "comments" in self.f["fail"]:
            raise GatewayError(f"read comments of #{number}", "HTTP 502")
        return list(self.f["comments"]) if number == STORY else []

    def pr_reviews(self, number: int) -> list[dict[str, Any]]:
        return []

    def list_open_issues(self) -> list[dict[str, Any]]:  # the executors and review loop of the stories (#712)
        return [{"number": STORY, "title": "Story", "labels": [{"name": "type:story"},
                                                               {"name": "executor:claude-code-opus"}]}]

    def check_runs(self, sha: str) -> dict[str, Any]:  # the check runs of the head (#745)
        if "check_runs" in self.f["fail"]:
            raise GatewayError(f"read check runs of {sha[:7]}", "HTTP 502")
        return {"check_runs": list(self.f.get("check_runs") or [])}

    def viewer_login(self) -> str:  # the dispatcher login whose markers ``plan_in_flight`` reads (#712)
        return BOT


# ── Running the shell copies ─────────────────────────────────────────────────

FAKE_GH = r'''
gh() {
    local path="" a
    for a in "$@"; do [[ "$a" == repos/* ]] && path="$a"; done
    case "$path" in
        *"pulls?state=open"*) [[ -f "$FACTS/fail-open" ]] && return 1
            if [[ " $* " == *" --paginate "* ]]; then cat "$FACTS/open.json"; else jq -c '.[0:100]' "$FACTS/open.json"; fi ;;
        *"pulls?state=closed"*) [[ -f "$FACTS/fail-closed" ]] && return 1; jq -c '.[0:100]' "$FACTS/closed.json" ;;
        */comments*) [[ -f "$FACTS/fail-comments" ]] && return 1; cat "$FACTS/comments.json" ;;
        *) echo "fake gh: unsupported $path" >&2; return 1 ;;
    esac
}
inflight_get_all() {
    case "$1" in
        *"pulls?state=open"*) [[ -f "$FACTS/fail-open" ]] && return 1; cat "$FACTS/open.json" ;;
        *"issues?state=open"*) cat "$FACTS/issues.json" ;;
        *"issues/'"$STORY"'/comments"*) [[ -f "$FACTS/fail-comments" ]] && return 1; cat "$FACTS/comments.json" ;;
        */comments*) echo '[]' ;;
    esac
}
inflight_get_page() { [[ -f "$FACTS/fail-closed" ]] && return 1; jq -c '.[0:100]' "$FACTS/closed.json"; }
'''.replace("'\"$STORY\"'", str(STORY))

FAKE_GATE = """#!/usr/bin/env bash
[[ -f "$FACTS/fail-gate" ]] && { echo "merge-gate-summary: unreadable" >&2; exit 2; }
[[ -f "$FACTS/gate-$2.txt" ]] || exit 2
cat "$FACTS/gate-$2.txt"
"""


def _invoke_readers() -> str:
    """The invoke shims read through ``gh`` itself: drop the in-flight readers, so the fake ``gh`` answers."""

    return "unset -f inflight_get_all inflight_get_page\n"


def _function(name: str) -> str:
    # A function body spans lines, or sits on one line (``name() { ...; }``, #778).
    match = re.search(rf"^{name}\(\) \{{(?: [^\n]*\}}\n|\n.*?^\}}\n)", INVOKE_TEXT, re.MULTILINE | re.DOTALL)
    assert match, f"{name} not found in scripts/dispatcher-invoke.sh"
    return match.group(0)


def _shim_login(tmp: Path, f: dict[str, Any], text: str, name: str) -> str:
    """The login the script's one-line ``po-login`` shim (#710) reads with no ``DECISION_BLOCKER_PO_LOGIN`` set."""

    match = re.search(rf'^{name}=\$\("\$HPW_BIN" dispatcher marker po-login .*$', text, re.MULTILINE)
    assert match, name
    rc, out = bash(tmp, f, f'unset DECISION_BLOCKER_PO_LOGIN\n{match.group(0)}\necho "${name}"')
    assert rc == 0 and out, (name, rc, out)
    return out


def bash(tmp: Path, f: dict[str, Any], body: str, *, stdin: str | None = None) -> tuple[int, str]:
    """Run ``body`` in bash after writing the facts to files under ``tmp``; ``(exit code, stdout)``."""

    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "open.json").write_text(json.dumps(f["open"]), encoding="utf-8")
    (tmp / "closed.json").write_text(json.dumps(f["closed"]), encoding="utf-8")
    (tmp / "comments.json").write_text(json.dumps(f["comments"]), encoding="utf-8")
    (tmp / "issues.json").write_text(json.dumps([{
        "number": STORY, "title": "Story", "comments": len(f["comments"]),
        "labels": [{"name": "type:story"}, {"name": "executor:claude-code-opus"}]}]), encoding="utf-8")  # fmt: skip
    for name in ("open", "closed", "comments", "gate"):
        marker = tmp / f"fail-{name}"
        marker.unlink(missing_ok=True)
        if name in f["fail"]:
            marker.write_text("", encoding="utf-8")
    for number, line in f["gates"].items():
        (tmp / f"gate-{number}.txt").write_text(line + "\n", encoding="utf-8")
    gate = tmp / "gate.sh"
    gate.write_text(FAKE_GATE, encoding="utf-8", newline="\n")
    gate.chmod(0o755)
    hpw = tmp / "hpw"
    hpw.write_text("#!/usr/bin/env bash\n"
                   f'PYTHONPATH="{(REPO_ROOT / "src").as_posix()}" exec "{Path(sys.executable).as_posix()}" '
                   "-c 'import sys; from headless_pr_workflow.cli import main; sys.exit(main())' \"$@\"\n",
                   encoding="utf-8", newline="\n")  # fmt: skip
    hpw.chmod(0o755)
    script = "\n".join([
        "set -uo pipefail", f'export FACTS="{tmp.as_posix()}"', f'REPO="{REPO}"', f'HPW_BIN="{hpw.as_posix()}"',
        f'MERGE_GATE_SCRIPT="{gate.as_posix()}"', f'INFLIGHT_BOT="{BOT}"', f'INFLIGHT_BK="{BK}"',
        f'INFLIGHT_PO="{PO}"', "declare -A CODEX_REVIEW_LOOP_ROUTING=()", FAKE_GH,
        f'source "{(LIB / "in-flight.sh").as_posix()}"', f'source "{(LIB / "conflict-round.sh").as_posix()}"',
        body])  # fmt: skip
    proc = subprocess.run([BASH, "-c", script], input=stdin, capture_output=True, text=True,
                          env=windows_env(), timeout=120, check=False)  # fmt: skip
    return proc.returncode, proc.stdout.strip()


def numbers(prs: list[dict[str, Any]]) -> str:
    return ",".join(f"#{p['number']}" for p in prs) or "none"


def inflight(tmp: Path, f: dict[str, Any]) -> dict[str, Any] | None:
    """``inflight_compute`` (poll and resume) with ``plan_in_flight`` behind it; ``None`` when it returns 1."""

    rc, out = bash(tmp, f, 'inflight_compute && printf "%s" "$INFLIGHT_JSON"')
    return json.loads(out) if rc == 0 else None


def story_category(plan: dict[str, Any] | None) -> str:
    if plan is None:
        return "unreadable"
    if STORY in plan["in_implementation"]:
        return "implementing"
    return "in flight" if STORY in plan["in_flight"] else "none"


def gate_result(line: str | None) -> Any:
    """``GateResult`` of scripts/merge-gate-summary, built from its own gate line."""

    if line is None:
        return None
    values = dict(part.split("=", 1) for part in line.removeprefix("Merge gate: ").split(", "))
    return MERGE_GATE.GateResult(**values)


def gateway_gates(f: dict[str, Any], number: int, monkeypatch: pytest.MonkeyPatch) -> bool:
    """``GhGateway.merge_gates_pass`` with the evaluation stubbed; a raise counts as not passing, as in status.py."""

    def evaluate(n: int, repo: str) -> Any:
        if "gate" in f["fail"] or number not in f["gates"]:
            raise ValueError("merge-gate-summary: unreadable")
        return gate_result(f["gates"][number])

    with monkeypatch.context() as m:
        m.setattr(gateway_mod, "_merge_gate_module", lambda: SimpleNamespace(evaluate=evaluate))
        try:
            return GhGateway(REPO).merge_gates_pass(number, HEAD)
        except GatewayError:
            return False


def status_decision(f: dict[str, Any], monkeypatch: pytest.MonkeyPatch, po: str = PO) -> str:
    """``derive_status`` with the facts ``read_status`` collects for one refined story in an Epic."""

    gateway = FakeGateway(f)
    try:
        prs = gateway.list_open_prs()
        comments = gateway.list_comments(STORY)
    except GatewayError:
        return "unreadable"
    helper = _Facts(gateway, {"DECISION_BLOCKER_PO_LOGIN": po})
    linked = [{"number": p["number"], "draft": bool(p["draft"]),
               "gates_pass": False if p["draft"] else gateway_gates(f, p["number"], monkeypatch)}
              for p in [linked_pr(prs, STORY)] if p]  # fmt: skip
    blocked = helper.decision_blocker(comments)["state"] == "open" or other_blocker_open(helper, comments)
    status, _ = derive_status({"type": "story", "state": "open", "unreadable": None, "blocked": blocked,
                               "refined": True, "ready": True, "parent_open_epic": True, "spec_merged": True,
                               "spec_pr": False, "prs": linked})  # fmt: skip
    return status


# ── Rule: linked_pr_lookup ───────────────────────────────────────────────────


def linked_pr_lookup_decisions(f: dict[str, Any], tmp: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """The linked PR(s) each entry point finds for the story: ``#n[,#m]``, ``none`` or ``unreadable``.

    Since #556 every entry point calls one rule (``facts.linked_pr``): the poll and the resume pass
    through ``inflight_linked`` in ``inflight_compute``, the invoke steps through the
    ``find_linked_pr_json`` shim, the board status and the Codex worker directly.
    """

    def shell(name: str, body: str) -> str:
        rc, out = bash(tmp / name, f, body)
        return "unreadable" if rc else (",".join(f"#{n}" for n in out.split()) or "none")

    def python(pick: Callable[[list[dict[str, Any]]], list[dict[str, Any]]]) -> str:
        try:
            prs = FakeGateway(f).list_open_prs()
        except GatewayError:
            return "unreadable"
        return numbers(pick(prs))

    plan = inflight(tmp / "plan", f)
    entry = [e for step in ("merge", "review") for e in (plan or {}).get(step, []) if e["number"] == STORY]
    return {
        "in-flight.sh:inflight_compute": "unreadable" if plan is None else (f"#{entry[0]['pr']}" if entry else "none"),
        "dispatcher-invoke.sh:find_linked_pr_json": shell("json", _invoke_readers() + _function("find_linked_pr_json")
                                                          + f"find_linked_pr_json {STORY} | jq -r '.number'"),
        "facts.py:linked_pr (status.py:derive_status)": python(lambda prs: [p for p in [linked_pr(prs, STORY)] if p]),
        "codex_worker.py:work_in_flight": python(lambda prs: [p for p in prs if closes_issue(p["body"], STORY)][:1]),
    }  # fmt: skip


# ── Rule: merged_pr_finish ───────────────────────────────────────────────────


def merged_pr_finish_decisions(f: dict[str, Any], tmp: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Whether the story goes to the finish step: ``finish #n``, ``no finish`` or ``unreadable``."""

    plan = inflight(tmp / "inflight", f)
    finish = [e for e in (plan or {}).get("finish", []) if e["number"] == STORY]
    rc, out = bash(tmp / "invoke", f, _invoke_readers() + _function("find_linked_pr_json") + _function("find_merged_linked_pr")
                   + f'open=$(find_linked_pr_json {STORY}) || exit 3\n[[ -z "$open" ]] || exit 0\n'
                   + f"find_merged_linked_pr {STORY}")  # fmt: skip
    invoke = "unreadable" if rc == 3 else (f"finish #{out}" if out else "no finish")
    merged = [p for p in f["closed"][:100] if p["merged_at"] and closes_issue(p["body"], STORY)]
    return {
        "in_flight.py:plan_in_flight + in-flight.sh:inflight_compute": (
            "unreadable" if plan is None else f"finish #{merged[0]['number']}" if finish else "no finish"),
        "dispatcher-invoke.sh:find_merged_linked_pr": invoke,
    }


# ── Rule: merge_gates_pass ───────────────────────────────────────────────────


def merge_gates_pass_decisions(f: dict[str, Any], tmp: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Whether the merge gates pass on the PR's current head: ``pass`` or ``fail``."""

    line = None if "gate" in f["fail"] else f["gates"].get(PR)
    result = gate_result(line)
    owner = result is not None and result.passed and HEAD.startswith(result.head.lower())
    rc, _ = bash(tmp, f, f"inflight_gates_pass {PR} {HEAD}")
    word = {True: "pass", False: "fail"}
    return {
        "merge-gate-summary:GateResult": word[bool(owner)],
        "gateway.py:merge_gates_pass": word[gateway_gates(f, PR, monkeypatch)],
        "in-flight.sh:inflight_gates_pass": word[rc == 0],
    }


# ── Rule: in_flight_step ─────────────────────────────────────────────────────


def in_flight_step_decisions(f: dict[str, Any], tmp: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """The story's scheduler list: ``implementing``, ``in flight``, ``none`` or ``unreadable``.

    ``derive_status``: In implementation → implementing; In review, Mergeable or Blocked → in flight.
    """

    try:
        flight = work_in_flight(FakeGateway(f), {"issues": [{"number": STORY, "type": "story"}]},  # type: ignore[arg-type]
                                {"DECISION_BLOCKER_PO_LOGIN": PO})  # fmt: skip
        codex = "in flight" if STORY in flight else "none"
    except GatewayError:
        codex = "unreadable"
    status = status_decision(f, monkeypatch)
    status = {"In implementation": "implementing", "In review": "in flight", "Mergeable": "in flight",
              "Blocked": "in flight", "unreadable": "unreadable"}.get(status, "none")  # fmt: skip
    return {
        "in_flight.py:plan_in_flight + in-flight.sh:inflight_compute": story_category(inflight(tmp, f)),
        "codex_worker.py:work_in_flight": codex,
        "status.py:derive_status": status,
    }


# ── Rule: draft_ready_signal ─────────────────────────────────────────────────


def draft_ready_signal_decisions(f: dict[str, Any], tmp: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """What the PR's draft state signals: ``draft`` (implementing) or ``ready`` (review, merge or queue).

    ``conflict_round_rule``: ``not-open`` → draft, any other word → ready. ``waiting_codex_prs`` reads the
    signal from the plan since #711 and is tested in ``test_711_*``.
    """

    plan = story_category(inflight(tmp / "inflight", f))
    draft_pr = bool(f["open"]) and bool(f["open"][-1].get("draft"))
    status = status_decision(f, monkeypatch)
    _, word = bash(tmp / "conflict", f, f'conflict_round_rule "{BOT}" "{BK}" "{PO}"',
                   stdin=json.dumps(f["open"][-1]) + "\n[]\n[]\n")  # fmt: skip
    return {
        # Issue #578: a draft PR with no session at work is in flight, so the draft signal reads the PR too.
        "in_flight.py:plan_in_flight": "draft" if plan == "implementing" or (plan == "in flight" and draft_pr)
                                       else {"in flight": "ready"}.get(plan, plan),
        "status.py:derive_status": "draft" if status == "In implementation" else "ready",
        "conflict-round.sh:not-open": "draft" if word == "not-open" else "ready",
    }


# ── Rule: open_blocker ───────────────────────────────────────────────────────


def open_blocker_decisions(f: dict[str, Any], tmp: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """Whether the story has an open Blocked Declaration: ``open``, ``not open`` or ``unreadable``.

    Since #649 every entry decides through the one rule, ``session_blocker.decide_open_blocker``, with its
    caller's inputs: ``other_blocker_open`` (four types) as the in-flight plan and the board status call it;
    ``conflict-round.sh:open_blocker`` (``session-blocker decide --any-type``) inside ``conflict_round_rule``
    for a conflicting PR with no attempt marker: ``blocked`` → open, ``owed`` → not open; ``open_session_blocker``
    (automation declarers left out); ``dependency_blocker`` (dependency); ``latest_decision_blocker_json``
    (``session-blocker decide --type decision``). A copy whose caller reads the comments itself records what
    that caller does when the read fails.
    """

    word = {True: "open", False: "not open"}
    env = {"DECISION_BLOCKER_PO_LOGIN": PO}
    session = read_session_blocker(FakeGateway(f), STORY, env=env)  # type: ignore[arg-type]
    rc, out = bash(tmp / "decision", f, _function("latest_decision_blocker_json")
                   + f'DECISION_BLOCKER_PO_LOGIN="{PO}"\nlatest_decision_blocker_json {STORY}')  # fmt: skip
    decision = "unreadable" if rc else word[bool(out) and json.loads(out)["unblocked"] is False]
    if "comments" in f["fail"]:
        # inflight_compute logs a warning and the plan keeps the story in flight, out of new work (#708);
        # the board status shows unknown; the conflict round and the facts read their comments in their own callers.
        plan = story_category(inflight(tmp / "inflight", f))
        return {"status.py:other_blocker_open (in-flight plan)": "unreadable" if plan in ("unreadable", "in flight") else "not open",
                "status.py:other_blocker_open (board status)": status_decision(f, monkeypatch),
                "session_blocker.py:open_session_blocker": session.result,
                "dispatcher-invoke.sh:latest_decision_blocker_json": decision}  # fmt: skip
    comments = f["comments"]
    trust = _Facts(FakeGateway(f), env)  # type: ignore[arg-type]
    conflicting = json.dumps(pr(mergeable=False))
    _, rule = bash(tmp / "conflict", f, f'conflict_round_rule "{BOT}" "{BK}" "{PO}"',
                   stdin=f"{conflicting}\n{json.dumps(comments)}\n[]\n")  # fmt: skip
    return {
        "status.py:other_blocker_open (in-flight plan)": word[other_blocker_open(trust, comments, po_unblock=True)],
        "status.py:other_blocker_open (board status)": word[other_blocker_open(trust, comments, po_unblock=True)],
        "conflict-round.sh:open_blocker": {"blocked": "open", "owed": "not open"}.get(rule, rule),
        "session_blocker.py:open_session_blocker": word[open_session_blocker(trust, comments) is not None],
        "facts.py:dependency_blocker": word[trust.dependency_blocker(comments, {})["state"] == "open"],
        "dispatcher-invoke.sh:latest_decision_blocker_json": decision,
    }


# ── Rule: po_unblock ─────────────────────────────────────────────────────────


def po_unblock_decisions(f: dict[str, Any], tmp: Path, monkeypatch: pytest.MonkeyPatch, *,
                         default_logins: bool = False) -> dict[str, str]:  # fmt: skip
    """Whether a PO ``/unblock`` after the declaration at ``T0`` lifts it: ``lifted`` or ``not lifted``.

    ``conflict-round.sh:conflict_round_rule`` (``marker decide`` since #628) runs: a conflicting PR with an attempt
    marker at ``T0`` is ``tried`` while the marker holds and ``owed`` once it is lifted. ``facts.py:_UNBLOCK_LINE``
    runs inside ``_Facts.decision_blocker``. With ``default_logins`` each copy uses its entry point's default PO
    login instead of an explicit one: the poll's ``PO_LOGIN``, the invoke script's ``DECISION_BLOCKER_PO_LOGIN``,
    ``write.py``'s ``DEFAULT_PO_LOGIN``, and an empty environment for ``_Facts`` (the Codex worker's, which falls back to ``DEFAULT_PO_LOGIN``).
    """

    word = {True: "lifted", False: "not lifted"}
    poll_po = _shim_login(tmp / "poll-login", f, POLL_TEXT, "PO_LOGIN") if default_logins else PO
    invoke_po = _shim_login(tmp / "invoke-login", f, INVOKE_TEXT, "DECISION_BLOCKER_PO_LOGIN") if default_logins else PO
    write_po = DEFAULT_PO_LOGIN if default_logins else PO
    env = {} if default_logins else {"DECISION_BLOCKER_PO_LOGIN": PO}
    comments = f["comments"]
    _, rule = bash(tmp / "conflict", f, f'conflict_round_rule "{BOT}" "{BK}" "{poll_po}"',
                   stdin=f"{json.dumps(pr(mergeable=False))}\n{json.dumps(comments)}\n[]\n")  # fmt: skip
    rc, out = bash(tmp / "decision", f, _function("latest_decision_blocker_json")
                   + f'DECISION_BLOCKER_PO_LOGIN="{invoke_po}"\nlatest_decision_blocker_json {STORY}')  # fmt: skip
    return {
        "write.py:_po_unblocked_after": word[_po_unblocked_after(comments, write_po, T0)],
        "conflict-round.sh:conflict_round_rule (marker decide)": {"owed": "lifted", "tried": "not lifted"}.get(rule, rule),
        "facts.py:_UNBLOCK_LINE": word[_Facts(FakeGateway(f), env).decision_blocker(comments)["state"] == "unblocked"],  # type: ignore[arg-type]
        "dispatcher-invoke.sh:latest_decision_blocker_json": "unreadable" if rc else word[json.loads(out)["unblocked"]],
    }


def unblock_facts(body: str, author: str = PO, at: str = T1, association: str = "OWNER") -> dict[str, Any]:
    """A PO decision declaration and the dispatcher's conflict-round attempt marker at ``T0``, then ``body``."""

    return facts(comments=[
        declaration("decision", author=PO if author != "LauraMardones" else author, association="OWNER"),
        comment(BOT, f"<!-- hpw:dispatcher action=conflict-round-attempt pr={PR} head={HEAD} -->", user_type="Bot"),
        comment(author, body, at, association=association)])  # fmt: skip


# ── Cases and the recorded baseline ──────────────────────────────────────────

LINKED = "in-flight.sh:inflight_compute", "dispatcher-invoke.sh:find_linked_pr_json", "facts.py:linked_pr (status.py:derive_status)", "codex_worker.py:work_in_flight"  # fmt: skip


def same(copies: tuple[str, ...], decision: str) -> dict[str, str]:
    return dict.fromkeys(copies, decision)


ON_101 = fillers() + [pr()]
CASES: dict[str, dict[str, tuple[dict[str, Any], dict[str, str]]]] = {
    "linked_pr_lookup": {
        "closes": (facts(open_prs=[pr()]), same(LINKED, "#900")),
        "fixes-lower-case": (facts(open_prs=[pr(body="fixes #500")]), same(LINKED, "#900")),
        "other-number": (facts(open_prs=[pr(body="Closes #5000")]), same(LINKED, "none")),
        "closed-past-tense": (facts(open_prs=[pr(body="Closed #500")]), same(LINKED, "#900")),
        "two-linked-prs": (facts(open_prs=[pr(), pr(901)]), same(LINKED, "#900")),
        "more-than-100-open-prs": (facts(open_prs=ON_101), same(LINKED, "#900")),
        "open-prs-unreadable": (facts(fail=("open",)), same(LINKED, "unreadable")),
    },
    "merged_pr_finish": {
        "merged": (facts(closed=[pr(800, merged_at=T0)]), {"in_flight.py:plan_in_flight + in-flight.sh:inflight_compute": "finish #800",
                                                           "dispatcher-invoke.sh:find_merged_linked_pr": "finish #800"}),
        "closed-unmerged": (facts(closed=[pr(800) | {"state": "closed"}]), {"in_flight.py:plan_in_flight + in-flight.sh:inflight_compute": "no finish",
                                                                          "dispatcher-invoke.sh:find_merged_linked_pr": "no finish"}),
        "open-and-merged": (facts(open_prs=[pr()], closed=[pr(800, merged_at=T0)]),
                            {"in_flight.py:plan_in_flight + in-flight.sh:inflight_compute": "no finish",
                             "dispatcher-invoke.sh:find_merged_linked_pr": "no finish"}),
        "more-than-100-open-prs": (facts(open_prs=ON_101, closed=[pr(800, merged_at=T0)]),
                                   {"in_flight.py:plan_in_flight + in-flight.sh:inflight_compute": "no finish",
                                    "dispatcher-invoke.sh:find_merged_linked_pr": "no finish"}),
        "merged-beyond-100-closed": (facts(closed=fillers() + [pr(800, merged_at=T0)]),
                                     {"in_flight.py:plan_in_flight + in-flight.sh:inflight_compute": "no finish",
                                      "dispatcher-invoke.sh:find_merged_linked_pr": "no finish"}),
        "closed-prs-unreadable": (facts(closed=[pr(800, merged_at=T0)], fail=("closed",)),
                                  {"in_flight.py:plan_in_flight + in-flight.sh:inflight_compute": "no finish",
                                   "dispatcher-invoke.sh:find_merged_linked_pr": "no finish"}),
        "open-prs-unreadable": (facts(closed=[pr(800, merged_at=T0)], fail=("open",)),
                                {"in_flight.py:plan_in_flight + in-flight.sh:inflight_compute": "unreadable",
                                 "dispatcher-invoke.sh:find_merged_linked_pr": "unreadable"}),
    },
    "merge_gates_pass": {
        "all-pass": (facts(gates={PR: gate_line()}), {"merge-gate-summary:GateResult": "pass", "gateway.py:merge_gates_pass": "pass",
                                                     "in-flight.sh:inflight_gates_pass": "pass"}),
        "not-mergeable": (facts(gates={PR: gate_line("no")}), {"merge-gate-summary:GateResult": "fail", "gateway.py:merge_gates_pass": "fail",
                                                              "in-flight.sh:inflight_gates_pass": "pass"}),
        "mergeability-unknown": (facts(gates={PR: gate_line("unknown")}), {"merge-gate-summary:GateResult": "fail",
                                                                          "gateway.py:merge_gates_pass": "fail",
                                                                          "in-flight.sh:inflight_gates_pass": "pass"}),
        "unresolved-thread": (facts(gates={PR: gate_line(threads="1")}), {"merge-gate-summary:GateResult": "fail",
                                                                         "gateway.py:merge_gates_pass": "fail",
                                                                         "in-flight.sh:inflight_gates_pass": "fail"}),
        "other-head": (facts(gates={PR: gate_line(head="bbbbbbb")}), {"merge-gate-summary:GateResult": "fail",
                                                                     "gateway.py:merge_gates_pass": "fail",
                                                                     "in-flight.sh:inflight_gates_pass": "fail"}),
        "gates-unreadable": (facts(gates={PR: gate_line()}, fail=("gate",)), {"merge-gate-summary:GateResult": "fail",
                                                                             "gateway.py:merge_gates_pass": "fail",
                                                                             "in-flight.sh:inflight_gates_pass": "fail"}),
    },
}

STEP = "in_flight.py:plan_in_flight + in-flight.sh:inflight_compute", "codex_worker.py:work_in_flight", "status.py:derive_status"  # fmt: skip
DEPENDENCY = [declaration("dependency", association="OWNER")]
CASES["in_flight_step"] = {
    # Issue #578: no session at work on a draft PR (no blocker, no green check, no fix round): in flight, no WIP place.
    "draft-pr": (facts(open_prs=[pr(draft=True)]), {**same(STEP, "in flight"), STEP[2]: "implementing"}),
    "ready-gates-fail": (facts(open_prs=[pr()], gates={PR: gate_line(threads="1")}), same(STEP, "in flight")),
    "ready-gates-pass": (facts(open_prs=[pr()], gates={PR: gate_line()}), same(STEP, "in flight")),
    "draft-first-then-gated-pr": (facts(open_prs=[pr(draft=True), pr(901)], gates={901: gate_line()}),
                                  {**same(STEP, "in flight"), STEP[2]: "implementing"}),
    "dependency-blocker-no-pr": (facts(comments=DEPENDENCY), same(STEP, "in flight")),
    "no-pr-no-blocker": (facts(), same(STEP, "none")),
    # Issue #708: the plan keeps the story out of new work; only the Codex worker's copy still starts it.
    "comments-unreadable": (facts(comments=DEPENDENCY, fail=("comments",)),
                            {STEP[0]: "in flight", STEP[1]: "none", STEP[2]: "unreadable"}),
    "open-prs-unreadable": (facts(open_prs=[pr()], fail=("open",)), same(STEP, "unreadable")),
}

SIGNAL = "in_flight.py:plan_in_flight", "status.py:derive_status", "conflict-round.sh:not-open"  # fmt: skip
CASES["draft_ready_signal"] = {
    "codex-draft": (facts(open_prs=[pr(draft=True, ref="codex/issue-500-x")]), same(SIGNAL, "draft")),
    "codex-ready": (facts(open_prs=[pr(ref="codex/issue-500-x")], gates={PR: gate_line(threads="1")}), same(SIGNAL, "ready")),
    "codex-ready-mergeability-unknown": (facts(open_prs=[pr(ref="codex/issue-500-x", mergeable=None)]), same(SIGNAL, "ready")),
    "ready-pr-on-claude-branch": (facts(open_prs=[pr()]), same(SIGNAL, "ready")),
}

BLOCKER = ("status.py:other_blocker_open (in-flight plan)", "status.py:other_blocker_open (board status)",
           "conflict-round.sh:open_blocker", "session_blocker.py:open_session_blocker", "facts.py:dependency_blocker",
           "dispatcher-invoke.sh:latest_decision_blocker_json")  # fmt: skip
UNBLOCKED_BY_MEMBER = comment(MEMBER, "Unblocked: the dependency is closed.", T1, association="MEMBER")
CASES["open_blocker"] = {
    "po-dependency": (facts(comments=DEPENDENCY), {**same(BLOCKER, "open"), BLOCKER[5]: "not open"}),
    "po-decision": (facts(comments=[declaration("decision", association="OWNER")]),
                    {**same(BLOCKER, "open"), BLOCKER[0]: "not open", BLOCKER[1]: "not open", BLOCKER[4]: "not open"}),
    "dependency-then-po-unblock": (facts(comments=DEPENDENCY + [comment(PO, "/unblock", T1, association="OWNER")]),
                                   same(BLOCKER, "not open")),
    "dependency-then-member-unblocked": (facts(comments=DEPENDENCY + [UNBLOCKED_BY_MEMBER]), same(BLOCKER, "not open")),
    "automation-dependency": (facts(comments=[declaration("dependency", author=BOT, declared_by="dispatcher", user_type="Bot")]),
                              {**same(BLOCKER, "open"), BLOCKER[3]: "not open", BLOCKER[5]: "not open"}),
    "comments-unreadable": (facts(comments=DEPENDENCY, fail=("comments",)),
                            {BLOCKER[0]: "unreadable", BLOCKER[1]: "unreadable", BLOCKER[3]: "unreadable", BLOCKER[5]: "unreadable"}),
}

UNBLOCK = "write.py:_po_unblocked_after", "conflict-round.sh:conflict_round_rule (marker decide)", "facts.py:_UNBLOCK_LINE", "dispatcher-invoke.sh:latest_decision_blocker_json"  # fmt: skip
CASES["po_unblock"] = {
    "standalone-line": (unblock_facts("Go ahead.\n/unblock"), same(UNBLOCK, "lifted")),
    "padded-line": (unblock_facts("  /unblock  "), same(UNBLOCK, "lifted")),
    "in-a-sentence": (unblock_facts("Please /unblock this."), same(UNBLOCK, "not lifted")),
    "upper-case": (unblock_facts("/UNBLOCK"), same(UNBLOCK, "not lifted")),
    "by-a-member": (unblock_facts("/unblock", author=MEMBER, association="MEMBER"), same(UNBLOCK, "not lifted")),
    "before-the-declaration": (unblock_facts("/unblock", at=T_EARLY), same(UNBLOCK, "not lifted")),
    "default-po-login": (unblock_facts("/unblock", author="LauraMardones"), same(UNBLOCK, "lifted")),
}

DECIDE: dict[str, Callable[..., dict[str, str]]] = {
    "linked_pr_lookup": linked_pr_lookup_decisions, "merged_pr_finish": merged_pr_finish_decisions,
    "merge_gates_pass": merge_gates_pass_decisions, "in_flight_step": in_flight_step_decisions,
    "draft_ready_signal": draft_ready_signal_decisions, "open_blocker": open_blocker_decisions,
    "po_unblock": po_unblock_decisions,
}  # fmt: skip

# Every case whose copies decide differently, with its resolution class under the #525 divergence decision.
DIVERGENCES: dict[tuple[str, str], tuple[str, str]] = {
    ("merge_gates_pass", "not-mergeable"): (
        "PO decision", "Resolved by #650 under the PO decision of 2026-11-16 on #556 (option A), case (3): the one rule "
                       "(decide_merge_gates) returns the gates apart from mergeability and the mergeability; "
                       "inflight_gates_pass takes merge_step, so the PR stays in the merge step for the conflict rule, "
                       "and the board (merge_gates_pass) takes board_mergeable, Mergeable only with mergeable=yes, as "
                       "the /merge gate (GateResult, MERGE-POLICY.md)."),
    ("merge_gates_pass", "mergeability-unknown"): ("PO decision", "Resolved by #650 as not-mergeable, for mergeable=unknown."),
    ("in_flight_step", "draft-pr"): (
        "contract", "Resolved by #711 for work_in_flight: it takes the step from plan_in_flight, so a draft PR with no "
                    "session at work is in flight, no WIP place (issue #578), as in the poll. derive_status shows the board "
                    "In implementation (PROJECT-STATUS.md)."),
    ("in_flight_step", "draft-first-then-gated-pr"): (
        "contract", "Resolved by #711 for work_in_flight, as draft-pr: it reads the plan, which takes the first linked PR "
                    "(PO decision (2) of #556) and holds no WIP place for it. derive_status shows it In implementation."),
    ("in_flight_step", "comments-unreadable"): (
        "read defect", "Resolved by #708 for inflight_compute: the plan keeps a story with no PR whose comments cannot "
                       "be read in flight, out of new work, as derive_status shows it unknown (fail closed); "
                       "work_in_flight keeps its warning and starts the story (#711 changes no read behaviour)."),
    ("open_blocker", "po-dependency"): (
        "contract", "Resolved by #649 as a caller input: PROJECT-STATUS.md gives each Blocked Declaration type its own "
                    "rule, so the one rule takes the types as an input; latest_decision_blocker_json asks for decision "
                    "blockers only."),
    ("open_blocker", "po-decision"): (
        "contract", "Resolved by #649 as po-dependency: other_blocker_open and dependency_blocker ask for no decision "
                    "blocker by contract."),
    ("open_blocker", "automation-dependency"): (
        "PO decision", "Resolved by #649 under the PO decision of 2026-11-16 on #556 (option A), case (7): an automation "
                       "declaration blocks the story; open_session_blocker leaves automation declarers out as its caller "
                       "input, and latest_decision_blocker_json asks for decision blockers only."),
}

# Divergences of #571 that #556 resolved: the copies now agree, and the baseline above records the resolved
# decision. Each case names its #525 class and how it was resolved (AC 3).
PO_DECISION = "PO decision of 2026-11-16 on #556, option A"
RESOLVED: dict[tuple[str, str], tuple[str, str]] = {
    ("linked_pr_lookup", "closed-past-tense"): (
        "PO decision", f"{PO_DECISION} (1): closing keywords follow GitHub's full list, as _CLOSES did."),
    ("linked_pr_lookup", "two-linked-prs"): (
        "PO decision", f"{PO_DECISION} (2): with two open linked PRs every entry point takes the first."),
    ("linked_pr_lookup", "more-than-100-open-prs"): (
        "read defect", "find_linked_pr_json reads every page of the open PRs; find_linked_pr had no caller and is gone."),
    ("merged_pr_finish", "more-than-100-open-prs"): (
        "read defect", "find_linked_pr_json reads every page, so a story with an open PR past the first page is not "
                       "finished."),
    ("po_unblock", "default-po-login"): (
        "contract", "Resolved by #546: _Facts falls back to DEFAULT_PO_LOGIN and logs it, so every entry point gets the "
                    "configured or default PO login."),
    ("draft_ready_signal", "ready-pr-on-claude-branch"): (
        "contract", "Resolved by #711: the draft/ready signal is the plan's alone; the reserve takes it from the plan "
                    "and keeps only its own question, which PRs are Codex PRs (the codex/ branch prefix of "
                    "WORKTREE-MODEL.md), as the registered rule codex_review_queue."),
    ("open_blocker", "comments-unreadable"): (
        "read defect", "Resolved by #708: the one rule reads no comments; inflight_compute now passes the failed read "
                       "to the plan, which keeps the story out of new work, as every other caller fails closed."),
    ("open_blocker", "dependency-then-member-unblocked"): (
        "contract", "Resolved by #649: PROJECT-STATUS.md resolves a non-decision blocker with a trusted Unblocked "
                    "comment, and conflict_round_rule now asks the one rule, which applies it."),
}

REQUIRED_KINDS = {
    "unreadable facts": [("linked_pr_lookup", "open-prs-unreadable"), ("merge_gates_pass", "gates-unreadable"),
                         ("in_flight_step", "open-prs-unreadable"), ("merged_pr_finish", "closed-prs-unreadable")],
    "failed marker read": [("in_flight_step", "comments-unreadable"), ("open_blocker", "comments-unreadable")],
    "unknown mergeability": [("merge_gates_pass", "mergeability-unknown"),
                             ("draft_ready_signal", "codex-ready-mergeability-unknown")],
    "more than 100 open PRs": [("linked_pr_lookup", "more-than-100-open-prs"),
                               ("merged_pr_finish", "more-than-100-open-prs")],
}  # fmt: skip

ALL_CASES = [(rule, case) for rule, cases in CASES.items() for case in cases]


@pytest.mark.parametrize(("rule", "case"), ALL_CASES, ids=[f"{r}-{c}" for r, c in ALL_CASES])
def test_ac1_each_copy_decides_as_recorded(rule, case, tmp_path, monkeypatch):
    f, baseline = CASES[rule][case]
    kwargs = {"default_logins": True} if case == "default-po-login" else {}

    decisions = DECIDE[rule](f, tmp_path, monkeypatch, **kwargs)

    assert decisions == baseline


@pytest.mark.parametrize(("rule", "case"), ALL_CASES, ids=[f"{r}-{c}" for r, c in ALL_CASES])
def test_ac2_a_case_is_listed_as_a_divergence_exactly_when_its_copies_differ(rule, case):
    decisions = set(CASES[rule][case][1].values())
    assert (len(decisions) > 1) == ((rule, case) in DIVERGENCES)


def test_ac2_each_divergence_has_a_resolution_class_and_a_known_case():
    for (rule, case), (kind, resolution) in DIVERGENCES.items():
        assert case in CASES[rule], (rule, case)
        assert kind in RESOLUTION_CLASSES and resolution, (rule, case)


def test_ac3_each_resolved_divergence_names_its_case_and_now_agrees():
    for (rule, case), (kind, resolution) in RESOLVED.items():
        assert (rule, case) not in DIVERGENCES and kind in RESOLUTION_CLASSES and resolution, (rule, case)
        assert len(set(CASES[rule][case][1].values())) == 1, (rule, case)


def test_ac1_the_cases_cover_read_errors_and_paging():
    for kind, cases in REQUIRED_KINDS.items():
        for rule, case in cases:
            assert case in CASES[rule], (kind, rule, case)


def test_ac1_every_implementation_file_of_the_inventory_row_is_a_recorded_copy():
    doc = (REPO_ROOT / "docs" / "DISPATCHER-DECISIONS.md").read_text(encoding="utf-8")
    for rule, cases in CASES.items():
        row = next(line for line in doc.splitlines() if line.startswith(f"| `{rule}` |"))
        files = {Path(p).name for p in re.findall(r"`((?:scripts|src)/[^`]+)`", row.split(" | ")[2])}
        copies = {m for _, baseline in cases.values() for name in baseline
                  for m in re.findall(r"([\w.-]+):", name)}  # fmt: skip
        # These files only supply the PO login default, which po_unblock reads from the script; the two
        # that the duplicate-rule guard (#570) added to the allowlist are not decided by a parity fixture.
        login_only = {"dispatcher-poll.sh", "dispatcher-notify-retry.sh", "codex_review_bookkeeping.py"}
        assert files - copies <= login_only, (rule, files - copies)


def test_doc_links_each_rule_to_its_fixtures_and_lists_each_divergence():
    doc = (REPO_ROOT / "docs" / "DISPATCHER-DECISIONS.md").read_text(encoding="utf-8")
    section = doc.split("## Parity baseline", 1)[1]
    for rule in CASES:
        assert f"`{rule}`" in section and "tests/test_dispatcher_parity_in_flight.py" in section, rule
    for (rule, case), (kind, _) in DIVERGENCES.items():
        assert re.search(rf"`{rule}`[^\n]*`{case}`[^\n]*{kind}", section), (rule, case)


# ── Entry equivalence: open_blocker (issue #649) ─────────────────────────────

from headless_pr_workflow.dispatcher.session_blocker import decide_open_blocker  # noqa: E402
from tests import test_dispatcher_parity_review_loop as loop  # noqa: E402

OLD_HEAD = "b" * 40


def _loop_declaration(kind: str, author: str = PO, at: str = T0, declared_by: str = "PO", association: str = "OWNER",
                      user_type: str = "User", extra: str = "") -> dict[str, Any]:  # fmt: skip
    body = f"## Blocked Declaration\n\nType: {kind}\nDeclared by: {declared_by}\nReason: waiting\n{extra}"
    return loop.comment(author, body, at, association=association, user_type=user_type)


MEMBER_UNBLOCKED = loop.comment(MEMBER, "Unblocked: the dependency is closed.", T1, association="MEMBER")
DISPATCHER_BLOCKER = {"author": loop.BOT, "declared_by": "dispatcher", "association": "NONE", "user_type": "Bot"}
ENTRY_CASES: dict[str, tuple[list[dict[str, Any]], str]] = {
    "no-declaration": ([], "owed"),
    "po-dependency": ([_loop_declaration("dependency")], "blocked"),
    "po-decision": ([_loop_declaration("decision")], "blocked"),
    "dependency-then-po-unblock": ([_loop_declaration("dependency"), loop.unblock(T1)], "owed"),
    "dependency-then-member-unblocked": ([_loop_declaration("dependency"), MEMBER_UNBLOCKED], "owed"),
    "decision-then-member-unblocked": ([_loop_declaration("decision"), MEMBER_UNBLOCKED], "blocked"),
    "automation-dependency": ([_loop_declaration("dependency", **DISPATCHER_BLOCKER)], "blocked"),
    "dispatcher-blocker-for-an-older-head": (
        [_loop_declaration("conflict", **DISPATCHER_BLOCKER,
                           extra=f"<!-- hpw:dispatcher action=conflict-round-blocker pr={PR} head={OLD_HEAD} -->")],
        "owed"),
    "untrusted-declaration": ([_loop_declaration("dependency", author="stranger", association="NONE")], "owed"),
}  # fmt: skip


def _rule_word(story: list[dict[str, Any]]) -> str:
    """The one rule with the conflict round's inputs: ``blocked`` when it finds an open blocker, else ``owed``."""

    trust = _Facts(None, {"DECISION_BLOCKER_PO_LOGIN": loop.PO})  # type: ignore[arg-type]
    found = decide_open_blocker(trust, story, types=None, bot=loop.BOT, head=loop.HEAD)
    return "blocked" if found is not None else "owed"


@pytest.mark.parametrize("case", sorted(ENTRY_CASES))
def test_649_poll_and_resume_decide_the_open_blocker_alike(case, tmp_path):
    """AC 2: the same facts through the poll (``CONFLICT_DUE``) and the resume pass (``conflict_round_state``).

    Both entries reach ``conflict_round_rule``, which asks the one rule; a change to either entry, or to the rule's
    inputs on one side, makes one of the three words differ.
    """

    story, expected = ENTRY_CASES[case]
    f = loop.facts(story=story, mergeable=False)

    poll, resume, rule = loop.poll_rule(tmp_path / "poll", f), loop.resume_rule(tmp_path / "resume", f), _rule_word(story)

    assert (poll, resume, rule) == (expected, expected, expected)


def test_649_automation_dependency_blocks_at_every_entry_but_the_session_check(tmp_path):
    """AC 3, divergence (7) ``automation-dependency``: an automation declaration blocks the story (PO decision of
    2026-11-16 on #556); ``open_session_blocker`` keeps its declarer filter as a caller input."""

    story, _ = ENTRY_CASES["automation-dependency"]
    f = loop.facts(story=story, mergeable=False)
    trust = _Facts(None, {"DECISION_BLOCKER_PO_LOGIN": loop.PO})  # type: ignore[arg-type]

    assert loop.poll_rule(tmp_path / "poll", f) == loop.resume_rule(tmp_path / "resume", f) == "blocked"
    assert decide_open_blocker(trust, story) is not None and other_blocker_open(trust, story)
    assert open_session_blocker(trust, story) is None


def test_649_a_failed_story_comment_read_is_unreadable_at_both_entries(tmp_path):
    """AC 4: the poll and the resume pass skip the story this run, as before the switch."""

    f = loop.facts(story=[_loop_declaration("dependency")], mergeable=False, fail=("story",))

    assert loop.poll_rule(tmp_path / "poll", f) == loop.resume_rule(tmp_path / "resume", f) == "unreadable"


def test_649_a_failing_rule_call_fails_the_conflict_round_rule_closed(tmp_path):
    """AC 4: when ``session-blocker decide`` cannot decide, ``conflict_round_rule`` prints no word and fails."""

    f = facts(comments=[declaration("dependency", association="OWNER")])
    failing = tmp_path / "failing-hpw"
    failing.write_text('#!/usr/bin/env bash\n[[ "$2" == marker ]] && exec "$REAL_HPW" "$@"\nexit 3\n',
                       encoding="utf-8", newline="\n")  # fmt: skip
    failing.chmod(0o755)
    body = (f'REAL_HPW="$HPW_BIN"; export REAL_HPW; HPW_BIN="{failing.as_posix()}"\n'
            f'conflict_round_rule "{BOT}" "{BK}" "{PO}"')  # fmt: skip

    rc, out = bash(tmp_path / "rule", f, body, stdin=f"{json.dumps(pr(mergeable=False))}\n{json.dumps(f['comments'])}\n[]\n")

    assert rc != 0 and out == ""


DECISION_CASES: dict[str, list[dict[str, Any]]] = {
    "decision": [declaration("decision", association="OWNER")],
    "decision-then-po-unblock": [declaration("decision", association="OWNER"),
                                 comment(PO, "/unblock", T1, association="OWNER")],
    "decision-then-member-unblocked": [declaration("decision", association="OWNER"), UNBLOCKED_BY_MEMBER],
    "automation-decision": [declaration("decision", author=BOT, declared_by="dispatcher", user_type="Bot")],
    "dependency-only": [declaration("dependency", association="OWNER")],
    "untrusted-decision": [declaration("decision", author="stranger")],
}  # fmt: skip


@pytest.mark.parametrize("case", sorted(DECISION_CASES))
def test_649_the_resume_decision_blocker_shim_follows_the_one_rule(case, tmp_path):
    """AC 1, AC 2: ``latest_decision_blocker_json`` (resume pass) is open exactly when the one rule finds an open
    decision blocker, and keeps its output shape for its callers."""

    comments = DECISION_CASES[case]
    f = facts(comments=comments)
    rc, out = bash(tmp_path, f, _function("latest_decision_blocker_json")
                   + f'DECISION_BLOCKER_PO_LOGIN="{PO}"\nlatest_decision_blocker_json {STORY}')  # fmt: skip
    trust = _Facts(None, {"DECISION_BLOCKER_PO_LOGIN": PO})  # type: ignore[arg-type]
    found = decide_open_blocker(trust, comments, types=("decision",))

    assert rc == 0
    shim_open = bool(out) and json.loads(out)["unblocked"] is False
    assert shim_open is (found is not None)
    if out:
        assert {"created_at", "html_url", "body", "unblocked", "unblocked_at"} <= set(json.loads(out))


def test_649_the_resume_decision_blocker_shim_fails_closed_when_the_rule_cannot_decide(tmp_path):
    """AC 4: a failed rule call returns 1, as a failed comment read does, so no caller acts on a guess."""

    f = facts(comments=DECISION_CASES["decision"])
    body = (_function("latest_decision_blocker_json") + 'HPW_BIN=false\n'
            f'DECISION_BLOCKER_PO_LOGIN="{PO}"\nlatest_decision_blocker_json {STORY}')  # fmt: skip

    rc, out = bash(tmp_path, f, body)
    rc_read, _ = bash(tmp_path / "read", facts(comments=DECISION_CASES["decision"], fail=("comments",)),
                      _function("latest_decision_blocker_json")
                      + f'DECISION_BLOCKER_PO_LOGIN="{PO}"\nlatest_decision_blocker_json {STORY}')  # fmt: skip

    assert (rc, out) == (1, "") and rc_read == 1


# ── Entry equivalence: merge_gates_pass (issue #650) ─────────────────────────

from headless_pr_workflow.dispatcher.gateway import decide_merge_gates, parse_gate_line  # noqa: E402

GATE_CASES: dict[str, str | None] = {
    "all-pass": gate_line(),
    "not-mergeable": gate_line("no"),
    "mergeability-unknown": gate_line("unknown"),
    "conflicting": gate_line("fail(conflicting)"),
    "unresolved-thread": gate_line(threads="unresolved(1)"),
    "other-head": gate_line(head="bbbbbbb"),
    "short-head": gate_line(head="aaaa"),
    "policy-fail": gate_line().replace("policy=pass(required)", "policy=fail(missing)"),
    "checks-pending": gate_line().replace("checks=pass", "checks=pending"),
    "no-approval": gate_line().replace("approval=formal", "approval=none"),
    "absent-ok-codex-review": gate_line().replace("checks=pass", "checks=absent-ok").replace("formal", "codex-review"),
    "upper-case-head": gate_line(head="AAAAAAA"),
    "gates-unreadable": None,
}  # fmt: skip


def _resume_merge_condition() -> str:
    """The merge decision of ``resume_review_story`` (the resume pass after ``/review``), as it is written."""

    match = re.search(r'^    if \[\[ -n "\$pr_head" \]\] && inflight_gates_pass [^\n]*\n.*?^    fi\n',
                      _function("resume_review_story"), re.MULTILINE | re.DOTALL)  # fmt: skip
    assert match, "resume_review_story no longer decides the merge with inflight_gates_pass"
    return match.group(0)


def _gate_facts(line: str | None) -> dict[str, Any]:
    return facts(open_prs=[pr()], gates={PR: line} if line is not None else {}, fail=() if line is not None else ("gate",))


def poll_merge_step(tmp: Path, f: dict[str, Any]) -> str:
    """The poll (``inflight_compute``): ``merge`` when the story is in the merge step, ``review`` in the review step."""

    plan = inflight(tmp, f)
    assert plan is not None
    steps = [step for step in ("merge", "review") if any(e["number"] == STORY for e in plan.get(step, []))]
    assert len(steps) == 1, plan
    return steps[0]


def resume_merge_step(tmp: Path, f: dict[str, Any], hpw: str = "") -> str:
    """The resume pass after ``/review`` (``resume_review_story``'s own condition): ``merge`` or ``review``."""

    body = (f'{hpw}resume_in_merge_story() {{ echo merge; }}\n'
            f'decide() {{\n    local pr_number={PR} pr_head={HEAD} issue_num={STORY} item_id=x\n'
            f'{_resume_merge_condition()}    echo review\n}}\ndecide')  # fmt: skip
    rc, out = bash(tmp, f, body)
    assert rc == 0, out
    return out


@pytest.mark.parametrize("case", sorted(GATE_CASES))
def test_650_poll_resume_and_board_follow_the_one_merge_gate_rule(case, tmp_path, monkeypatch):
    """AC 2, AC 3: the same gate line through the poll, the resume pass and the board status.

    The poll and the resume pass take the rule's ``merge_step`` (mergeability is left to the merge step, the
    named cases ``not-mergeable`` and ``mergeability-unknown`` of divergence (3)); the board takes its
    ``board_mergeable``. A change to either entry, or to the rule, makes one of the words differ.
    """

    line = GATE_CASES[case]
    f = _gate_facts(line)
    decision = decide_merge_gates(parse_gate_line(line or ""), HEAD)
    expected = "merge" if decision["merge_step"] else "review"

    poll, resume = poll_merge_step(tmp_path / "poll", f), resume_merge_step(tmp_path / "resume", f)

    assert (poll, resume) == (expected, expected)
    assert gateway_gates(f, PR, monkeypatch) is decision["board_mergeable"]


@pytest.mark.parametrize("case", ["not-mergeable", "mergeability-unknown"])
def test_650_a_pr_that_is_not_mergeable_stays_in_the_merge_step_but_is_not_mergeable_on_the_board(case, tmp_path,
                                                                                                 monkeypatch):
    """AC 3: divergence (3) of #556 → Decisions (2026-11-16), named by its case: the baseline of #571 holds."""

    case_facts, baseline = CASES["merge_gates_pass"][case]
    f = _gate_facts(case_facts["gates"][PR])  # the same gate line, with the story's open PR

    assert poll_merge_step(tmp_path / "poll", f) == resume_merge_step(tmp_path / "resume", f) == "merge"
    assert gateway_gates(f, PR, monkeypatch) is False
    assert baseline["in-flight.sh:inflight_gates_pass"] == "pass" and baseline["gateway.py:merge_gates_pass"] == "fail"


@pytest.mark.parametrize("rc", [2, 3])
def test_650_a_gate_script_that_cannot_read_keeps_both_entries_out_of_the_merge_step(rc, tmp_path):
    """AC 4: a gate script exiting above 1 is unreadable, even when it prints a passing gate line."""

    f = _gate_facts(gate_line())
    gate = tmp_path / "gate-fail.sh"
    gate.write_text(f"#!/usr/bin/env bash\necho '{gate_line()}'\nexit {rc}\n", encoding="utf-8", newline="\n")
    gate.chmod(0o755)
    swap = f'MERGE_GATE_SCRIPT="{gate.as_posix()}"\n'

    rc_poll, out = bash(tmp_path / "poll", f, swap + 'inflight_compute && printf "%s" "$INFLIGHT_JSON"')
    plan = json.loads(out) if rc_poll == 0 else None

    assert plan is not None and not any(e["number"] == STORY for e in plan["merge"])
    assert resume_merge_step(tmp_path / "resume", f, swap) == "review"


def test_650_a_failing_rule_call_keeps_both_entries_out_of_the_merge_step(tmp_path):
    """AC 4: when ``merge-gates decide`` cannot run or be read, no entry acts on a guess: no merge step."""

    f = _gate_facts(gate_line())
    failing = tmp_path / "failing-hpw"
    failing.write_text('#!/usr/bin/env bash\n[[ "$2" == merge-gates ]] && exit 3\nexec "$REAL_HPW" "$@"\n',
                       encoding="utf-8", newline="\n")  # fmt: skip
    failing.chmod(0o755)
    swap = f'REAL_HPW="$HPW_BIN"; export REAL_HPW; HPW_BIN="{failing.as_posix()}"\n'

    rc, out = bash(tmp_path / "poll", f, swap + 'inflight_compute && printf "%s" "$INFLIGHT_JSON"')
    plan = json.loads(out) if rc == 0 else None

    assert plan is not None and not any(e["number"] == STORY for e in plan["merge"])
    assert any(e["number"] == STORY for e in plan["review"])
    assert resume_merge_step(tmp_path / "resume", f, swap) == "review"


def test_650_an_unreadable_gate_raises_on_the_board(monkeypatch):
    """AC 4: the board status still reads unreadable gates as a ``GatewayError``, as before the switch."""

    def evaluate(n: int, repo: str) -> Any:
        raise ValueError("merge-gate-summary: unreadable")

    monkeypatch.setattr(gateway_mod, "_merge_gate_module", lambda: SimpleNamespace(evaluate=evaluate))
    with pytest.raises(GatewayError, match=f"evaluate merge gates of PR #{PR}: merge-gate-summary: unreadable"):
        GhGateway(REPO).merge_gates_pass(PR, HEAD)


# ── Entry equivalence: in_flight_step, merged_pr_finish, draft_ready_signal (issue #708) ──

from headless_pr_workflow.dispatcher import in_flight as in_flight_mod  # noqa: E402

MERGED = pr(800, merged_at=T0)
# One answer per case: merge, review, finish, draft, kept out (no PR, never new work) or startable.
STEP_CASES: dict[str, tuple[dict[str, Any], str]] = {
    "merged": (facts(closed=[MERGED]), "finish"),
    "open-and-merged": (facts(open_prs=[pr()], closed=[MERGED], gates={PR: gate_line(threads="1")}), "review"),
    "draft-and-merged": (facts(open_prs=[pr(draft=True)], closed=[MERGED]), "draft"),
    "ready-gates-fail": (facts(open_prs=[pr()], gates={PR: gate_line(threads="1")}), "review"),
    "ready-gates-pass": (facts(open_prs=[pr()], gates={PR: gate_line()}), "merge"),
    "draft-pr": (facts(open_prs=[pr(draft=True)]), "draft"),
    "no-pr-no-blocker": (facts(), "startable"),
    "dependency-blocker-no-pr": (facts(comments=DEPENDENCY), "kept out"),
    "comments-unreadable": (facts(comments=DEPENDENCY, fail=("comments",)), "kept out"),
}  # fmt: skip
# The board names no finish step, and shows a story whose blocker it cannot read as unknown.
BOARD = {"merge": "Mergeable", "review": "In review", "draft": "In implementation", "kept out": "Blocked",
         "startable": "Ready to implement", "finish": "Ready to implement"}  # fmt: skip
RESUMED = {"merge": "merge", "review": "review", "finish": "finish"}


def poll_answer(tmp: Path, f: dict[str, Any]) -> str:
    """The poll (``inflight_compute`` and the plan behind it): the story's step, or its scheduler list."""

    plan = inflight(tmp, f)
    if plan is None:
        return "unreadable"
    steps = [s for s in ("merge", "finish", "review", "fix_round", "hand_off", "continue")
             if any(e["number"] == STORY for e in plan[s])]  # fmt: skip
    if steps:
        return steps[0]
    linked = linked_pr(f["open"], STORY)
    if STORY in plan["in_flight"] + plan["in_implementation"]:
        return "draft" if linked and linked["draft"] else "kept out"
    return "startable"


def resume_answer(tmp: Path, f: dict[str, Any], swap: str = "") -> str:
    """The resume pass: the step ``run_resume_pass`` runs for the story, with the finish step of
    ``resume_finish_story`` (the plan's merged PR, or the ``find_merged_linked_pr`` shim over PR facts read
    again when the plan names none, #774); ``none`` when it runs no step for the story."""

    stubs = "".join(f"{name}() {{ :; }}\n" for name in (
        "retry_pending_cleanup_summaries", "inflight_prepare", "drain_actionable_events", "run_conflict_rounds",
        "settle_merge_confirmation", "load_story_context"))  # fmt: skip
    # The shims read through the fake gh; inflight_compute keeps the in-flight readers.
    body = (_function("find_linked_pr_json") + _function("find_merged_linked_pr") + stubs
            + _function("run_resume_pass") + swap
            + "finish_story() { echo finish; }\n"
            + _function("resume_finish_story")
            + "".join(f"{fn}() {{ echo {word}; }}\n" for fn, word in (
                ("resume_in_merge_story", "merge"), ("resume_fix_round", "fix_round"),
                ("resume_continue_draft", "continue"), ("resume_pending_hand_off", "hand_off"),
                ("resume_review_story", "review")))
            + 'RESUME_SESSIONS=0 LOG_PREFIX=""\nout=$(run_resume_pass | tail -n 1)\necho "${out:-none}"')  # fmt: skip
    rc, out = bash(tmp, f, body)
    assert rc == 0, out
    return out


@pytest.mark.parametrize("case", sorted(STEP_CASES))
def test_708_poll_resume_and_board_take_the_step_finish_and_draft_signal_from_the_plan(case, tmp_path, monkeypatch):
    """AC 3: the same PRs and comments through the poll, the resume pass and the board give one answer.

    A change to any entry (the poll's facts, the resume pass's finish shim, the board's status names) makes
    its word differ from the plan's.
    """

    f, expected = STEP_CASES[case]
    board = status_decision(f, monkeypatch)

    assert poll_answer(tmp_path / "poll", f) == expected
    assert resume_answer(tmp_path / "resume", f) == RESUMED.get(expected, "none")
    if case == "comments-unreadable":
        assert board == "unreadable"  # unknown on the board: no status is guessed, and no work starts
    else:
        assert board == BOARD[expected]


def test_708_unreadable_comments_keep_a_story_without_a_pr_out_of_new_work(tmp_path, monkeypatch):
    """AC 4: the named case ``comments-unreadable``: the poll (and the resume pass, which reads the same plan)
    puts the story in flight, so the scheduler never starts it; the board shows it unknown."""

    f, _ = STEP_CASES["comments-unreadable"]
    plan = inflight(tmp_path, f)

    assert plan is not None and STORY in plan["in_flight"] and STORY not in plan["in_implementation"]
    assert not any(e["number"] == STORY for step in in_flight_mod.STEPS for e in plan[step])
    assert CASES["in_flight_step"]["comments-unreadable"][1]["in_flight.py:plan_in_flight + in-flight.sh:inflight_compute"] == "in flight"
    assert status_decision(f, monkeypatch) == "unreadable"


def test_708_the_plan_rule_reads_unreadable_comments_as_kept_out():
    """AC 4: the rule itself: a row with no PR and a failed comment read is in flight; read comments decide as before."""

    row = {"number": STORY, "pr": None, "merged": False, "story_comments": None}
    plan = in_flight_mod.plan_in_flight([{**row, "comments_unreadable": True}], dispatcher=BOT, bookkeeping=BK, po=PO)
    merged = in_flight_mod.plan_in_flight([{**row, "merged": True, "comments_unreadable": True}], dispatcher=BOT,
                                          bookkeeping=BK, po=PO)  # fmt: skip
    read = in_flight_mod.plan_in_flight([{**row, "story_comments": []}], dispatcher=BOT, bookkeeping=BK, po=PO)

    assert plan["in_flight"] == [STORY]
    assert [e["number"] for e in merged["finish"]] == [STORY]
    assert read["in_flight"] == [] and read["in_implementation"] == []


@pytest.mark.parametrize("step", ["merge", "review", "draft"])
def test_708_the_board_names_the_step_the_plan_gives(step, monkeypatch):
    """AC 1, AC 3: ``derive_status`` decides no step: with the plan answering ``step`` for any PR, the board
    shows that step's status, so a board that decided by itself would fail here."""

    def planted(rows, **_: Any) -> dict[str, Any]:
        entry = {"number": rows[0]["number"], "title": "", "executors": [], "pr": rows[0]["pr"]["number"], "head": None}
        plan = {name: [] for name in in_flight_mod.STEPS} | {"in_implementation": [], "in_flight": []}
        if step != "draft":
            plan[step] = [entry]
        return plan

    monkeypatch.setattr(in_flight_mod, "plan_in_flight", planted)
    for pr_fact in ({"number": PR, "draft": True, "gates_pass": False}, {"number": PR, "draft": False, "gates_pass": True}):
        status, _ = derive_status({"type": "story", "state": "open", "unreadable": None, "blocked": False,
                                   "refined": True, "ready": True, "parent_open_epic": True, "spec_merged": True,
                                   "spec_pr": False, "prs": [pr_fact]})  # fmt: skip
        assert status == BOARD[step]


def _planted_hpw(tmp: Path, finish: bool | None) -> str:
    """An ``hpw`` whose ``in-flight plan`` answers with or without the story in ``finish`` (``None``: it fails)."""

    plan = {name: [] for name in in_flight_mod.STEPS} | {"in_implementation": [], "in_flight": [], "result": "read"}
    if finish:
        plan["finish"] = [{"number": STORY, "title": "", "executors": [], "pr": None, "head": None}]
    plan["resume"] = in_flight_mod.resume_rows(plan)  # the plan's resume list (#774)
    fake = tmp / "planted-hpw"
    answer = "exit 3" if finish is None else f"echo '{json.dumps(plan)}'"
    fake.write_text(f'#!/usr/bin/env bash\n[[ "$2 $3" == "in-flight plan" ]] && {{ cat > /dev/null; {answer}; exit; }}\n'
                    'exec "$REAL_HPW" "$@"\n', encoding="utf-8", newline="\n")  # fmt: skip
    fake.chmod(0o755)
    return f'REAL_HPW="$HPW_BIN"; export REAL_HPW; HPW_BIN="{fake.as_posix()}"\n'


@pytest.mark.parametrize(("case", "finish", "expected"), [("merged", False, "none"), ("draft-and-merged", True, "finish")])
def test_708_the_resume_finish_shim_acts_on_the_plan_answer(case, finish, expected, tmp_path):
    """AC 2, AC 3: ``find_merged_linked_pr`` passes the facts to ``hpw dispatcher in-flight plan`` and acts on its
    answer: a plan that says otherwise than the facts suggest wins."""

    f, _ = STEP_CASES[case]
    swap = _planted_hpw(tmp_path, finish)

    rc, out = bash(tmp_path / "shim", f, _invoke_readers() + _function("find_merged_linked_pr") + swap
                   + f"find_merged_linked_pr {STORY}")  # fmt: skip

    assert rc == 0 and out == ("800" if finish else "")
    resumed = resume_answer(tmp_path / "resume", facts(closed=[MERGED]) if case == "draft-and-merged" else f, swap)
    assert resumed == expected


def test_708_a_failing_plan_call_finishes_nothing(tmp_path):
    """AC 5: when the plan cannot run or be read, the shim returns 1 and the resume pass finishes nothing,
    as on a failed read of the closed PRs."""

    f, _ = STEP_CASES["merged"]
    swap = _planted_hpw(tmp_path, None)

    rc, out = bash(tmp_path / "shim", f, _invoke_readers() + _function("find_merged_linked_pr") + swap
                   + f"find_merged_linked_pr {STORY}")  # fmt: skip
    rc_read, _ = bash(tmp_path / "read", facts(closed=[MERGED], fail=("closed",)), _invoke_readers()
                      + _function("find_merged_linked_pr") + f"find_merged_linked_pr {STORY}")  # fmt: skip

    assert (rc, out) == (1, "") and rc_read == 1
    assert resume_answer(tmp_path / "resume", f, swap) == "none"


def test_708_the_registry_lists_no_copy_of_the_three_plan_rules_in_the_shell_or_the_board():
    """AC 1: ``merged_pr_finish`` has one implementation; ``in_flight_step`` and ``draft_ready_signal`` keep only the
    copies other stories own (the Codex worker, ``conflict-round.sh``), none in the in-flight shell, the invoke
    script or ``status.py``."""

    from headless_pr_workflow.dispatcher import rule_guard
    from headless_pr_workflow.dispatcher.rules import RULES

    rules = {rule.name: rule for rule in RULES}
    moved = {"scripts/lib/in-flight.sh", "scripts/dispatcher-invoke.sh", "src/headless_pr_workflow/dispatcher/status.py"}

    assert rules["merged_pr_finish"].duplicates == ()
    for name in ("merged_pr_finish", "in_flight_step", "draft_ready_signal"):
        assert not {impl.path for impl in rules[name].duplicates} & moved, name
    assert rule_guard.find_violations(REPO_ROOT, list(RULES)) == []


# ── Entry equivalence: the Codex worker takes the in-flight step and the draft/ready signal from the plan (#711) ──

from headless_pr_workflow.dispatcher import codex_reserve as codex_reserve_mod  # noqa: E402


def _codex_flight(f: dict[str, Any]) -> list[int]:
    return work_in_flight(FakeGateway(f), {"issues": [{"number": STORY, "type": "story"}]},  # type: ignore[arg-type]
                          {"DECISION_BLOCKER_PO_LOGIN": PO})  # fmt: skip


@pytest.mark.parametrize("case", ["draft-pr", "ready-gates-fail", "ready-gates-pass", "no-pr-no-blocker",
                                  "dependency-blocker-no-pr"])
def test_711_the_codex_worker_and_the_poll_give_the_same_in_flight_answer(case, tmp_path):
    """AC 3: the same PRs and comments through the poll's in-flight list and the Codex worker's: a draft PR, a
    ready PR and no PR get the same answer (in implementation or in flight, or neither)."""

    f, _ = STEP_CASES[case]
    plan = inflight(tmp_path, f)

    assert plan is not None
    assert (STORY in _codex_flight(f)) == (STORY in plan["in_flight"] + plan["in_implementation"])


@pytest.mark.parametrize(("planted", "expected"), [({"in_flight": [STORY]}, [STORY]), ({"in_implementation": [STORY]}, [STORY]),
                                                   ({}, [])])  # fmt: skip
def test_711_work_in_flight_acts_on_the_plan_answer(planted, expected, monkeypatch):
    """AC 1, AC 3: the Codex worker decides nothing: whatever the plan answers for a draft PR wins."""

    plan = {name: [] for name in in_flight_mod.STEPS} | {"in_implementation": [], "in_flight": []} | planted
    monkeypatch.setattr(in_flight_mod, "plan_in_flight", lambda rows, **_: plan)

    assert _codex_flight(facts(open_prs=[pr(draft=True)])) == expected


@pytest.mark.parametrize(("step", "expected"), [("review", 1), ("merge", 1), (None, 0)])
def test_711_waiting_codex_prs_takes_the_ready_signal_from_the_plan(step, expected, monkeypatch):
    """AC 1, AC 3: a Codex PR counts only when the plan puts it in a ready step, whatever its draft flag says."""

    def planted(rows, **_: Any) -> dict[str, Any]:
        plan = {name: [] for name in in_flight_mod.STEPS} | {"in_implementation": [], "in_flight": []}
        if step:
            plan[step] = [{"number": rows[0]["number"], "pr": rows[0]["pr"]["number"]}]
        return plan

    monkeypatch.setattr(in_flight_mod, "plan_in_flight", planted)

    assert waiting_codex_prs(FakeGateway(facts(open_prs=[pr(draft=True, ref="codex/issue-500-x")]))) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize(("draft", "ref", "expected"), [(False, "codex/issue-500-x", 1), (True, "codex/issue-500-x", 0),
                                                        (False, "claude/issue-500-x", 0)])  # fmt: skip
def test_711_the_review_queue_counts_ready_codex_prs_only(draft, ref, expected):
    """Named case ``ready-pr-on-claude-branch``: a ready PR on a Claude branch is ready for the plan but not a Codex PR."""

    assert codex_reserve_mod.waiting_codex_prs(FakeGateway(facts(open_prs=[pr(draft=draft, ref=ref)]))) == expected  # type: ignore[arg-type]


# ── Issue #745: the continuation check facts, worker and shell ───────────────

CONTINUE_ENV = {"DECISION_BLOCKER_PO_LOGIN": PO}


def _ago(minutes: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _run(started: int, conclusion: str | None, *, completed: int | None = None, name: str = "pytest") -> dict[str, Any]:
    """A check run that started ``started`` minutes ago; ``conclusion`` None is a pending run."""

    return {"name": name, "status": "completed" if conclusion else "in_progress", "conclusion": conclusion,
            "started_at": _ago(started), "completed_at": _ago(completed if completed is not None else started - 5)
            if conclusion else None}  # fmt: skip


def _continuation_categories(runs: list[dict[str, Any]], tmp: Path, env: dict[str, str] | None = None,
                             comments: list | None = None) -> tuple[str, str]:
    """``(worker, shell)``: the story's list for the same draft PR on the Claude story and the same check runs."""

    f = {**facts(open_prs=[pr(draft=True)], comments=comments), "check_runs": runs}
    from headless_pr_workflow.dispatcher.codex_worker import in_flight_lists

    lists = in_flight_lists(FakeGateway(f), {"issues": [{"number": STORY, "type": "story"}]},  # type: ignore[arg-type]
                            {**CONTINUE_ENV, **(env or {})})  # fmt: skip
    in_worker = "implementing" if STORY in lists["in_implementation"] else "in flight" if STORY in lists["in_flight"] else "none"
    doc = json.dumps({"check_runs": runs})
    (tmp / "runs.json").parent.mkdir(parents=True, exist_ok=True)
    (tmp / "runs.json").write_text(doc, encoding="utf-8")
    rc, out = bash(tmp / "shell", f, f'inflight_get_check_runs() {{ cat "{(tmp / "runs.json").as_posix()}"; }}\n'
                   + (f'CONTINUE_DRAFT_AFTER_MINUTES={(env or {})["CONTINUE_DRAFT_AFTER_MINUTES"]}\n'
                      if env and "CONTINUE_DRAFT_AFTER_MINUTES" in env else "")
                   + 'inflight_compute && printf "%s" "$INFLIGHT_JSON"')  # fmt: skip
    assert rc == 0, out
    return in_worker, story_category(json.loads(out))


@pytest.mark.parametrize(("case", "runs", "expected"), [
    ("green-past-the-threshold", [_run(200, "success", completed=120)], "implementing"),
    ("green-within-the-threshold", [_run(30, "success", completed=10)], "in flight"),
    ("red", [_run(200, "failure", completed=120)], "in flight"),
    ("pending", [_run(200, None)], "in flight"),
    ("absent", [], "in flight"),
    ("rerun-green-newest", [_run(300, "failure", completed=290), _run(200, "success", completed=120)], "implementing"),
    ("rerun-red-newest", [_run(300, "success", completed=290), _run(200, "failure", completed=120)], "in flight"),
    ("another-check-green", [_run(200, "success", completed=120, name="lint")], "in flight"),
])  # fmt: skip
def test_745_worker_and_shell_give_the_same_list_for_the_same_check_runs(case, runs, expected, tmp_path):
    """AC 2: (a) green past the threshold, (b) green within it, (c) red, pending or absent, (d) the newest run
    by started_at decides."""

    assert _continuation_categories(runs, tmp_path) == (expected, expected)


def test_745_the_threshold_is_read_from_the_environment_by_both(tmp_path):
    runs = [_run(200, "success", completed=120)]
    assert _continuation_categories(runs, tmp_path, {"CONTINUE_DRAFT_AFTER_MINUTES": "180"}) == ("in flight", "in flight")


PAUSED = (f"## Paused at a provider usage limit\n\n- Step: `/implement {STORY}` for #{STORY}\n- Branch: claude/issue-500-x\n"
          f"- PR: #{PR}, head `{HEAD}`\n- Resets: 2026-12-05T23:00Z\n\nNext: /implement starts again for #{STORY} on a "
          "later poll, once the usage limit and the allowance check allow it, and continues on the existing branch and PR.\n\n"
          "No PO action is needed.\n")


@pytest.mark.parametrize("runs", [[_run(200, "failure", completed=120)], [_run(30, "success", completed=10)], []],
                         ids=["red", "green-within-the-threshold", "absent"])
def test_798_worker_and_shell_both_count_a_paused_draft_as_implementing(runs, tmp_path):
    """AC 5: the Codex worker's ``in_flight_lists`` and the Actions plan give a paused draft the same WIP place."""

    assert _continuation_categories(runs, tmp_path, comments=[comment(BOT, PAUSED)]) == ("implementing", "implementing")


def test_745_check_runs_that_cannot_be_read_hold_a_wip_place_and_log_the_pr(tmp_path, capsys):
    from headless_pr_workflow.dispatcher.codex_worker import in_flight_lists

    f = {**facts(open_prs=[pr(draft=True)]), "fail": {"check_runs"}}
    lists = in_flight_lists(FakeGateway(f), {"issues": [{"number": STORY, "type": "story"}]}, CONTINUE_ENV)  # type: ignore[arg-type]
    assert lists == {"in_implementation": [STORY], "in_flight": []}
    assert f"PR #{PR}" in capsys.readouterr().err


def test_745_the_gateway_reads_the_check_runs_of_a_head():
    seen: list[list[str]] = []
    gateway = GhGateway(REPO)
    gateway._run = lambda step, args, **kw: (seen.append(args), '{"check_runs": [{"name": "pytest"}]}')[1]  # type: ignore[method-assign]
    assert gateway.check_runs(HEAD) == {"check_runs": [{"name": "pytest"}]}
    assert seen == [["api", f"repos/{REPO}/commits/{HEAD}/check-runs?per_page=100"]]
    gateway._run = lambda step, args, **kw: "[]"  # type: ignore[method-assign]
    with pytest.raises(GatewayError):
        gateway.check_runs(HEAD)


# ── Issue #773: the scheduler and the resume pass skip the same stories ──────


def _resume_pass_answer(tmp: Path, facts_text: str, rc: int) -> str:
    """The real ``resume_session_allowed`` of ``dispatcher-invoke.sh`` with ``hpw dispatcher facts read`` faked."""

    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "facts.json").write_text(facts_text, encoding="utf-8")
    hpw = tmp / "hpw"
    hpw.write_text("#!/usr/bin/env bash\n"
                   f'if [[ "$1 $2 $3" == "dispatcher facts read" ]]; then cat "{(tmp / "facts.json").as_posix()}"; exit {rc}; fi\n'
                   f'PYTHONPATH="{(REPO_ROOT / "src").as_posix()}" exec "{Path(sys.executable).as_posix()}" '
                   "-m headless_pr_workflow.cli \"$@\"\n", encoding="utf-8", newline="\n")  # fmt: skip
    hpw.chmod(0o755)
    script = "\n".join(["set -uo pipefail", f'HPW_BIN="{hpw.as_posix()}"', f'REPO="{REPO}"', 'LOG_PREFIX=""',
                        "declare -A EXECUTOR_ROUTING=([claude-code-opus]=x)", 'RESUME_FACTS_JSON="" RESUME_FACTS_LOGGED=""',
                        re.search(r"^inflight_read\(\) \{\n.*?^\}\n", (LIB / "in-flight.sh").read_text(encoding="utf-8"),
                                  re.MULTILINE | re.DOTALL).group(0),
                        _function("ask_resume_gate"), _function("resume_session_allowed"),
                        f"resume_session_allowed {STORY} && echo allow || echo skip"])  # fmt: skip
    proc = subprocess.run([BASH, "-c", script], capture_output=True, text=True, env=windows_env(), timeout=120,
                          check=False)  # fmt: skip
    return proc.stdout.strip().splitlines()[-1]


def _new_work_answer(facts_doc: dict[str, Any]) -> str:
    """The scheduler for new work: ``allow`` when it starts /implement for the story, else ``skip``."""

    from headless_pr_workflow.dispatcher.scheduler import next_action

    result = next_action(None, REPO, in_implementation=[], facts=facts_doc,
                         env={"WIP_LIMIT_IMPLEMENTATION": "2", "READY_BUFFER_MIN": "1", "READY_BUFFER_MAX": "4"})  # fmt: skip
    action = result.fields.get("action") or {}
    return "allow" if (action.get("kind"), action.get("issue")) == ("implement", STORY) else "skip"


def _entry_facts(**story: Any) -> dict[str, Any]:
    """A current Epic and Feature with story #500 ready; ``story`` overrides its entry (``stale``, ``reasons``).

    ``ready`` stays true in every case, so only the stale-spec gate (``spec_record_gate``) tells the cases apart."""

    from tests.test_dispatcher_scheduler import epic, facts as scheduler_facts, feature, issue

    return scheduler_facts([epic(10)], [feature(20), {**issue(STORY, ready=True), **story}])


GATE_ENTRY_CASES = {
    "current record": (lambda: json.dumps(_entry_facts()), 0, "allow"),
    "stale record": (lambda: json.dumps(_entry_facts(stale=True, record={"state": "stale", "commit": "d" * 40})), 0,
                     "skip"),
    "story facts unreadable": (lambda: json.dumps(_entry_facts(reasons=["unreadable: body"])), 0, "skip"),
    "facts unreadable": (lambda: json.dumps({"ok": False, "block": "facts", "operation": "read",
                                             "result": "unreadable", "error": "open issues: HTTP 502"}), 3, "skip"),
}  # fmt: skip


@needs_tools
@pytest.mark.parametrize("case", list(GATE_ENTRY_CASES))
def test_773_new_work_and_the_resume_pass_give_the_same_answer(case, tmp_path):
    """AC 3: the same facts through the scheduler (new work) and the resume pass give the same allow-or-skip."""

    text, rc, expected = GATE_ENTRY_CASES[case]
    facts_text = text()
    assert (_new_work_answer(json.loads(facts_text)), _resume_pass_answer(tmp_path, facts_text, rc)) == (expected, expected)
