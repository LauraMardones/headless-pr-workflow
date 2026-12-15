"""Entry-equivalence tests of the in-flight PR-fact rules for the open blocker (#649), the merge gate (#650)
and the scheduler and resume pass (#773); the cases and helpers they share stay in the parity baseline file."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from headless_pr_workflow.dispatcher import gateway as gateway_mod
from headless_pr_workflow.dispatcher.facts import _Facts
from headless_pr_workflow.dispatcher.gateway import GatewayError, GhGateway
from headless_pr_workflow.dispatcher.session_blocker import open_session_blocker
from headless_pr_workflow.dispatcher.status import other_blocker_open
from tests.dispatcher_fakes import BASH, REPO_ROOT, needs_tools
from tests.script_tools import windows_env
from tests.test_dispatcher_parity_in_flight import (
    BK,
    BOT,
    CASES,
    HEAD,
    LIB,
    MEMBER,
    PO,
    PR,
    REPO,
    STORY,
    T0,
    T1,
    UNBLOCKED_BY_MEMBER,
    _function,
    bash,
    comment,
    declaration,
    facts,
    gate_line,
    gateway_gates,
    inflight,
    pr,
)

pytestmark = needs_tools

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
