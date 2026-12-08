"""The duplicate-rule guard (issue #570): fixtures for AC 1, AC 2 and AC 3."""

from __future__ import annotations

import re
from pathlib import Path

from headless_pr_workflow.dispatcher import rule_guard
from headless_pr_workflow.dispatcher.rules import RULES, Implementation, Rule

ROOT = Path(__file__).resolve().parents[1]
CONFLICT_ROUND_PY = (ROOT / "src" / "headless_pr_workflow" / "dispatcher" / "conflict_round.py").read_text(encoding="utf-8")
OWNER = "scripts/lib/owner.sh"
COPY = "scripts/old-copy.sh"


def fixture_rule(*, with_copy: bool = True) -> Rule:
    owner = Implementation(OWNER, "linked_pr_match")
    impls = (owner, Implementation(COPY, "linked_pr_match")) if with_copy else (owner,)
    return Rule(name="fixture_rule", decides="x", owner=OWNER, implementations=impls,
                duplicates=impls[1:])


def write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def tree(tmp_path: Path) -> Path:
    write(tmp_path, OWNER, "linked_pr_match() { jq . ; }\n")
    write(tmp_path, COPY, "linked_pr_match() { jq . ; }\n")
    (tmp_path / "src").mkdir()
    return tmp_path


def test_guard_passes_when_every_copy_is_allowlisted(tmp_path: Path) -> None:
    assert rule_guard.find_violations(tree(tmp_path), [fixture_rule()]) == []


def test_guard_fails_on_a_new_copy_outside_the_owner(tmp_path: Path) -> None:
    root = tree(tmp_path)
    write(root, "scripts/new-script.sh", "linked_pr_match() { jq '.[]' ; }\n")
    problems = rule_guard.find_violations(root, [fixture_rule()])
    assert len(problems) == 1 and "new copy: scripts/new-script.sh" in problems[0]


def test_guard_recognises_python_and_assignment_definitions(tmp_path: Path) -> None:
    root = tree(tmp_path)
    write(root, "src/a.py", "def linked_pr_match(x):\n    return x\n")
    write(root, "scripts/b.sh", "linked_pr_match='x'\n")
    write(root, "scripts/c.sh", "# a call only\nlinked_pr_match \"$1\"\n")
    problems = rule_guard.find_violations(root, [fixture_rule()])
    assert sorted(p.split(": new copy: ")[1].split(" ")[0] for p in problems) == ["scripts/b.sh", "src/a.py"]


def test_guard_ignores_zero_argument_calls_and_finds_brace_next_line(tmp_path: Path) -> None:
    root = tree(tmp_path)
    write(root, "src/caller.py", "from owner import linked_pr_match\nlinked_pr_match()\nx = linked_pr_match()\n")
    write(root, "scripts/caller.sh", "if linked_pr_match(); then :; fi\n")
    write(root, "scripts/brace.sh", "linked_pr_match()\n{\n  :\n}\n")
    write(root, "scripts/fn.sh", "function linked_pr_match {\n  :\n}\n")
    problems = rule_guard.find_violations(root, [fixture_rule()])
    assert sorted(p.split(": new copy: ")[1].split(" ")[0] for p in problems) == ["scripts/brace.sh", "scripts/fn.sh"]


def test_guard_fails_when_an_allowlisted_location_lost_its_rule(tmp_path: Path) -> None:
    root = tree(tmp_path)
    write(root, COPY, "echo nothing\n")
    problems = rule_guard.find_violations(root, [fixture_rule()])
    assert len(problems) == 1 and "stale allowlist entry" in problems[0] and COPY in problems[0]


def test_guard_passes_on_the_repository_with_the_registry_allowlist() -> None:
    assert rule_guard.find_violations(ROOT) == []


def test_628_marker_holds_has_one_implementation_and_an_empty_allowlist() -> None:
    rule = next(r for r in RULES if r.name == "marker_holds")
    assert rule.owner == "src/headless_pr_workflow/dispatcher/marker.py" and rule.duplicates == ()
    conflict_round = (ROOT / "scripts" / "lib" / "conflict-round.sh").read_text(encoding="utf-8")
    assert "def holds(" not in conflict_round and "dispatcher conflict-round decide" in conflict_round
    # Since #683 the conflict-round rule asks the one marker-holds rule in Python.
    assert "decide_holds(" in CONFLICT_ROUND_PY and "def decide_holds" not in CONFLICT_ROUND_PY


def test_628_a_second_marker_holds_copy_fails_the_guard(tmp_path: Path) -> None:
    rule = next(r for r in RULES if r.name == "marker_holds")
    write(tmp_path, rule.owner, "def decide_holds(comments):\n    return 'holds'\n")
    write(tmp_path, "scripts/lib/conflict-round.sh", "jq 'def decide_holds($m): . ;'\n")
    problems = rule_guard.find_violations(tmp_path, [rule])
    assert problems == [f"marker_holds: new copy: scripts/lib/conflict-round.sh defines 'decide_holds' (owner {rule.owner})"]


def test_649_open_blocker_has_one_implementation_and_an_empty_allowlist() -> None:
    rule = next(r for r in RULES if r.name == "open_blocker")
    assert rule.owner == "src/headless_pr_workflow/dispatcher/session_blocker.py" and rule.duplicates == ()
    assert [impl.marker for impl in rule.implementations] == ["decide_open_blocker"]
    conflict_round = (ROOT / "scripts" / "lib" / "conflict-round.sh").read_text(encoding="utf-8")
    assert "def open_blocker" not in conflict_round and "dispatcher conflict-round decide" in conflict_round
    assert "decide_open_blocker(" in CONFLICT_ROUND_PY  # the conflict-round rule asks the one rule (#683)
    invoke = (ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
    # The decision-blocker read asks the one rule through notify.py since #771 (types=("decision",)).
    assert '"$HPW_BIN" dispatcher notify latest-blocker' in invoke
    notify_py = (ROOT / "src" / "headless_pr_workflow" / "dispatcher" / "notify.py").read_text(encoding="utf-8")
    assert 'decide_open_blocker(facts, comments, types=("decision",))' in notify_py
    assert rule_guard.find_violations(ROOT, [rule]) == []


def test_649_a_second_open_blocker_copy_fails_the_guard(tmp_path: Path) -> None:
    rule = next(r for r in RULES if r.name == "open_blocker")
    write(tmp_path, rule.owner, "def decide_open_blocker(facts, comments):\n    return None\n")
    write(tmp_path, "src/headless_pr_workflow/dispatcher/status.py", "def decide_open_blocker(comments):\n    return None\n")
    problems = rule_guard.find_violations(tmp_path, [rule])
    assert problems == [f"open_blocker: new copy: src/headless_pr_workflow/dispatcher/status.py defines "
                        f"'decide_open_blocker' (owner {rule.owner})"]


def test_650_merge_gates_pass_has_one_implementation_and_an_empty_allowlist() -> None:
    rule = next(r for r in RULES if r.name == "merge_gates_pass")
    assert rule.owner == "src/headless_pr_workflow/dispatcher/gateway.py" and rule.duplicates == ()
    assert [impl.marker for impl in rule.implementations] == ["decide_merge_gates"]
    in_flight = (ROOT / "scripts" / "lib" / "in-flight.sh").read_text(encoding="utf-8")
    assert "mergeable=[^,]+" not in in_flight and '"$HPW_BIN" dispatcher merge-gates decide' in in_flight
    gateway = (ROOT / rule.owner).read_text(encoding="utf-8")
    shim = gateway.split("class GhGateway", 1)[1].split("    def merge_gates_pass(self", 1)[1].split("\n    def ", 1)[0]
    assert "decide_merge_gates(" in shim and "result.passed" not in shim
    assert rule_guard.find_violations(ROOT, [rule]) == []


def test_650_a_second_merge_gates_copy_fails_the_guard(tmp_path: Path) -> None:
    rule = next(r for r in RULES if r.name == "merge_gates_pass")
    write(tmp_path, rule.owner, "def decide_merge_gates(gate, head):\n    return {}\n")
    write(tmp_path, "scripts/lib/in-flight.sh", "decide_merge_gates() {\n    return 0\n}\n")
    problems = rule_guard.find_violations(tmp_path, [rule])
    assert problems == [f"merge_gates_pass: new copy: scripts/lib/in-flight.sh defines 'decide_merge_gates' "
                        f"(owner {rule.owner})"]


def test_652_fix_round_rules_have_one_implementation_and_an_empty_allowlist() -> None:
    for name in ("fix_round_due", "fix_round_attempt_once_per_head"):
        rule = next(r for r in RULES if r.name == name)
        assert rule.owner == "src/headless_pr_workflow/dispatcher/in_flight.py" and rule.duplicates == (), name
        assert [impl.marker for impl in rule.implementations] == ["decide_fix_round"], name
        assert rule_guard.find_violations(ROOT, [rule]) == [], name
    conflict_round = (ROOT / "scripts" / "lib" / "conflict-round.sh").read_text(encoding="utf-8")
    assert "dispatcher conflict-round decide" in conflict_round and "$moves" not in conflict_round
    assert "decide_fix_round(" in CONFLICT_ROUND_PY  # the conflict-round rule asks the one rule (#683)
    invoke = (ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
    assert '"$HPW_BIN" dispatcher in-flight fix-round' in invoke
    for gone in ("fix_round_due() {", "fix_round_heads() {", "head_in_list() {", "fix_round_attempt_superseded() {"):
        assert gone not in invoke, gone


def test_652_a_second_fix_round_copy_fails_the_guard(tmp_path: Path) -> None:
    rule = next(r for r in RULES if r.name == "fix_round_due")
    write(tmp_path, rule.owner, "def decide_fix_round(story, prc):\n    return {}\n")
    write(tmp_path, "scripts/dispatcher-invoke.sh", "decide_fix_round() {\n    return 0\n}\n")
    problems = rule_guard.find_violations(tmp_path, [rule])
    assert problems == [f"fix_round_due: new copy: scripts/dispatcher-invoke.sh defines 'decide_fix_round' "
                        f"(owner {rule.owner})"]


MOVED_683 = {"conflict_round_owed": ["decide_conflict_round", "decide_outcome"],
             "fix_round_max": ["decide_fix_round_limit"], "pytest_check_green": ["checks_value", "pytest_green"]}


def test_683_moved_rules_have_one_python_implementation_and_an_empty_allowlist() -> None:
    for name, markers in MOVED_683.items():
        rule = next(r for r in RULES if r.name == name)
        assert rule.owner == "src/headless_pr_workflow/dispatcher/conflict_round.py" and rule.duplicates == (), name
        assert [impl.marker for impl in rule.implementations] == markers and rule.divergence == "", name
        assert rule_guard.find_violations(ROOT, [rule]) == [], name
    invoke = (ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
    for gone in ("pytest_green_on_head", 'CODEX_FIX_ROUND_MAX="${CODEX_FIX_ROUND_MAX:-3}"', ".heads | length"):
        assert gone not in invoke, gone
    assert '"$HPW_BIN" dispatcher conflict-round fix-round-max' in invoke
    assert '"$HPW_BIN" dispatcher conflict-round outcome' in invoke
    gate = (ROOT / "scripts" / "merge-gate-summary").read_text(encoding="utf-8")
    assert "import checks_value" in gate and 'if "failure" in buckets' not in gate


def test_683_a_bash_copy_of_a_moved_rule_fails_the_guard(tmp_path: Path) -> None:
    for name, markers in MOVED_683.items():
        rule = next(r for r in RULES if r.name == name)
        write(tmp_path, rule.owner, "".join(f"def {m}(x):\n    return x\n" for m in markers))
        write(tmp_path, "scripts/lib/conflict-round.sh", f"{markers[0]}() {{\n    return 0\n}}\n")
        problems = rule_guard.find_violations(tmp_path, [rule])
        assert problems == [f"{name}: new copy: scripts/lib/conflict-round.sh defines '{markers[0]}' "
                            f"(owner {rule.owner})"], name


def test_648_hand_off_pending_has_one_implementation_and_an_empty_allowlist() -> None:
    rule = next(r for r in RULES if r.name == "hand_off_pending")
    assert rule.owner == "src/headless_pr_workflow/dispatcher/in_flight.py" and rule.duplicates == ()
    assert [impl.marker for impl in rule.implementations] == ["hand_off_pending"]
    assert rule.divergence == ""
    assert rule_guard.find_violations(ROOT, [rule]) == []
    invoke = (ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
    assert '"$HPW_BIN" dispatcher in-flight hand-off' in invoke
    assert "hand_off_pending_prefix() {" not in invoke


def test_648_a_second_hand_off_pending_copy_fails_the_guard(tmp_path: Path) -> None:
    rule = next(r for r in RULES if r.name == "hand_off_pending")
    write(tmp_path, rule.owner, "def hand_off_pending(story, pr, dispatcher, po):\n    return False\n")
    write(tmp_path, "scripts/dispatcher-invoke.sh", "hand_off_pending() {\n    return 1\n}\n")
    problems = rule_guard.find_violations(tmp_path, [rule])
    assert problems == [f"hand_off_pending: new copy: scripts/dispatcher-invoke.sh defines 'hand_off_pending' "
                        f"(owner {rule.owner})"]


def test_682_usage_gate_has_one_implementation_and_an_empty_allowlist() -> None:
    rule = next(r for r in RULES if r.name == "claude_allowance_usage_gate")
    assert rule.owner == "src/headless_pr_workflow/dispatcher/usage_gate.py"
    assert [impl.marker for impl in rule.implementations if impl.path == rule.owner] == [
        "decide_allowance", "decide_usage_limit", "decide_pause", "limit_stop"]
    assert rule.duplicates == ()
    assert rule_guard.find_violations(ROOT, [rule]) == []
    invoke = (ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
    assert '"$HPW_BIN" dispatcher usage-gate' in invoke
    for name in ("decide_allowance", "decide_usage_limit", "decide_pause"):
        assert f"{name}()" not in invoke, name
    session = (ROOT / "scripts" / "lib" / "claude-session.sh").read_text(encoding="utf-8")
    assert "usage-gate limit-stop" in session and "jq" not in session.split("claude_limit_stop() {")[1]


def test_682_a_second_usage_gate_copy_fails_the_guard(tmp_path: Path) -> None:
    rule = next(r for r in RULES if r.name == "claude_allowance_usage_gate")
    write(tmp_path, rule.owner, "def decide_allowance(facts):\n    return {}\n\n"
                                "def decide_usage_limit(facts):\n    return {}\n\n"
                                "def decide_pause(facts):\n    return {}\n\n"
                                "def limit_stop(text):\n    return None\n")
    write(tmp_path, "scripts/dispatcher-invoke.sh", "decide_usage_limit() {\n    return 0\n}\n")
    problems = rule_guard.find_violations(tmp_path, [rule])
    assert problems == [f"claude_allowance_usage_gate: new copy: scripts/dispatcher-invoke.sh defines "
                        f"'decide_usage_limit' (owner {rule.owner})"]


def test_713_no_rule_has_a_duplicate() -> None:
    """The allowlist is empty: every rule names one implementation file, and the guard passes on the repository."""
    assert [(rule.name, rule.duplicates) for rule in RULES if rule.duplicates] == []
    assert [rule.name for rule in RULES if {impl.path for impl in rule.implementations} != {rule.owner}] == []
    assert rule_guard.find_violations(ROOT, RULES) == []


def test_713_a_copy_added_to_any_rule_fails_the_guard(tmp_path: Path) -> None:
    for rule in RULES:
        root = tmp_path / rule.name
        write(root, rule.owner, "".join(f"def {impl.marker}():\n    pass\n" for impl in rule.implementations))
        assert rule_guard.find_violations(root, [rule]) == [], rule.name
        write(root, "scripts/extra-copy.sh", f"{rule.implementations[0].marker}() {{ :; }}\n")
        problems = rule_guard.find_violations(root, [rule])
        assert any("scripts/extra-copy.sh" in problem for problem in problems), (rule.name, problems)


def test_684_failed_step_blocker_has_one_implementation_and_an_empty_allowlist() -> None:
    rule = next(r for r in RULES if r.name == "failed_step_blocker")
    assert rule.owner == "src/headless_pr_workflow/dispatcher/session_blocker.py" and rule.duplicates == ()
    invoke = (ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
    assert "blocker_declaration() {" not in invoke and "session-blocker declare" in invoke


def test_685_evidence_retry_max_has_one_implementation_and_a_bash_copy_fails_the_guard(tmp_path: Path) -> None:
    rule = next(r for r in RULES if r.name == "evidence_retry_max")
    assert rule.owner == "src/headless_pr_workflow/dispatcher/write.py" and rule.duplicates == ()
    invoke = (ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
    assert "EVIDENCE_RETRY_MAX" not in invoke and "evidence_failure_count" not in invoke
    write(tmp_path, rule.owner, "EVIDENCE_RETRY_MAX = 'x'\ndef retry_pending(): ...\ndef record_failure(): ...\n"
          "def unwritable_alert(): ...\nDEFAULT_EVIDENCE_RETRY_MAX = 3\n")
    write(tmp_path, "scripts/dispatcher-invoke.sh", 'EVIDENCE_RETRY_MAX="${EVIDENCE_RETRY_MAX:-3}"\n')
    assert rule_guard.find_violations(tmp_path, [rule]) == [
        f"evidence_retry_max: new copy: scripts/dispatcher-invoke.sh defines 'EVIDENCE_RETRY_MAX' (owner {rule.owner})"]


def test_773_the_stale_spec_gate_has_the_scheduler_as_its_one_owner() -> None:
    rule = next(r for r in RULES if r.name == "stale_spec_gate")
    assert rule.owner == "src/headless_pr_workflow/dispatcher/scheduler.py" and rule.duplicates == ()
    assert [impl.marker for impl in rule.implementations] == ["choose_next", "spec_record_gate"]
    gate = next(r for r in RULES if r.name == "resume_gate")
    assert gate.owner == "src/headless_pr_workflow/dispatcher/in_flight.py" and gate.duplicates == ()
    assert [impl.marker for impl in gate.implementations] == ["resume_gate"]
    assert rule_guard.find_violations(ROOT, [rule, gate]) == []
    invoke = (ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
    assert "read_resume_facts" not in invoke and "RESUME_FACTS_STATE" not in invoke and ".stale // false" not in invoke
    assert '"$HPW_BIN" dispatcher in-flight gate' in invoke


def test_773_a_bash_copy_of_the_stale_spec_gate_or_the_resume_gate_fails_the_guard(tmp_path: Path) -> None:
    for name, marker in (("stale_spec_gate", "spec_record_gate"), ("resume_gate", "resume_gate")):
        rule = next(r for r in RULES if r.name == name)
        write(tmp_path, rule.owner, "".join(f"def {impl.marker}(x):\n    return x\n" for impl in rule.implementations))
        write(tmp_path, "scripts/dispatcher-invoke.sh", f"{marker}() {{\n    return 0\n}}\n")
        assert rule_guard.find_violations(tmp_path, [rule]) == [
            f"{name}: new copy: scripts/dispatcher-invoke.sh defines '{marker}' (owner {rule.owner})"], name


def test_774_the_resume_step_has_one_python_owner_and_a_bash_copy_fails_the_guard(tmp_path: Path) -> None:
    rule = next(r for r in RULES if r.name == "resume_step")
    assert rule.owner == "src/headless_pr_workflow/dispatcher/in_flight.py" and rule.duplicates == ()
    assert [impl.marker for impl in rule.implementations] == ["resume_rows", "RESUME_STEPS"]
    assert rule_guard.find_violations(ROOT, [rule]) == []
    invoke = (ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
    assert "jq -c '.resume[]'" in invoke and "jq -c '.merge + .finish'" not in invoke
    write(tmp_path, rule.owner, "def resume_rows(x):\n    return x\nRESUME_STEPS = ()\n")
    for copy in ("resume_rows() {\n    return 0\n}\n", 'RESUME_STEPS="merge finish"\n'):
        write(tmp_path, "scripts/dispatcher-invoke.sh", copy)
        marker = copy.split("(")[0].split("=")[0]
        assert rule_guard.find_violations(tmp_path, [rule]) == [
            f"resume_step: new copy: scripts/dispatcher-invoke.sh defines '{marker}' (owner {rule.owner})"], copy


def test_775_the_resume_branch_has_one_python_owner_and_a_bash_copy_fails_the_guard(tmp_path: Path) -> None:
    rule = next(r for r in RULES if r.name == "resume_branch")
    assert rule.owner == "src/headless_pr_workflow/dispatcher/in_flight.py" and rule.duplicates == ()
    assert [impl.marker for impl in rule.implementations] == ["fix_round_branch", "continue_branch"]
    assert rule_guard.find_violations(ROOT, [rule]) == []
    invoke = (ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
    # The shims no longer read the facts they chose from: the fix-round rule, the maximum, the attempt marker.
    for name in ("resume_fix_round", "resume_continue_draft"):
        shim = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", invoke, re.MULTILINE | re.DOTALL).group(0)
        for gone in ("fix_round_facts", "fix-round-max --max", "marker_holds", "INFLIGHT_JSON", "STORY_EXECUTOR_LABEL_COUNT"):
            assert gone not in shim, (name, gone)
    write(tmp_path, rule.owner, "def fix_round_branch(x):\n    return x\ndef continue_branch(x):\n    return x\n")
    for copy in ("fix_round_branch() {\n    return 0\n}\n", "continue_branch() {\n    return 0\n}\n"):
        write(tmp_path, "scripts/dispatcher-invoke.sh", copy)
        marker = copy.split("(")[0]
        assert rule_guard.find_violations(tmp_path, [rule]) == [
            f"resume_branch: new copy: scripts/dispatcher-invoke.sh defines '{marker}' (owner {rule.owner})"], copy


def test_776_the_review_branch_has_one_python_owner_and_a_bash_copy_fails_the_guard(tmp_path: Path) -> None:
    rule = next(r for r in RULES if r.name == "review_branch")
    assert rule.owner == "src/headless_pr_workflow/dispatcher/in_flight.py" and rule.duplicates == ()
    assert [impl.marker for impl in rule.implementations] == ["review_branch"]
    assert rule_guard.find_violations(ROOT, [rule]) == []
    invoke = (ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
    assert "check_review_loop_story_in_review" not in invoke
    # The shim no longer reads the facts it chose from: the review path and the executor labels.
    shim = re.search(r"^resume_review_story\(\) \{\n.*?^\}\n", invoke, re.MULTILINE | re.DOTALL).group(0)
    for gone in ("is_review_loop_story", "STORY_REVIEW_PATH", "STORY_REVIEW_EXECUTOR", "STORY_EXECUTOR_LABEL_COUNT",
                 "EXECUTOR_LABEL", "review_path"):
        assert gone not in shim, gone
    write(tmp_path, rule.owner, "def review_branch(x):\n    return x\n")
    write(tmp_path, "scripts/dispatcher-invoke.sh", "review_branch() {\n    return 0\n}\n")
    assert rule_guard.find_violations(tmp_path, [rule]) == [
        f"review_branch: new copy: scripts/dispatcher-invoke.sh defines 'review_branch' (owner {rule.owner})"]
