"""refine-check tests for the size gate and Haiku limit, the orchestration executor rule, the epic-children
Feature rule and the decision-document PR rule (#545, #367, #614). Split from test_refine_check.py (#942).
"""

from __future__ import annotations

import json
import pytest

from tests.test_refine_check import (
    OPUS, REPO, Env, failing, make_issue, patch_reads,
    _no_po_override,  # noqa: F401  (autouse fixture, registered here as in the original)
    mod,  # noqa: F401
)


# --- size gate and Haiku limit (#545, Epic #418 E7) ---------------------------------

HAIKU = ("type:story", "prio:P2", "executor:claude-code-haiku")
KEEP = "Split decision: keep together because one policy needs one atomic change"


def many(n, prefix="scripts/f"):
    return tuple(f"`{prefix}{i}`" for i in range(n))


def size_run(mod, files, labels=("type:story", "prio:P2", "executor:claude-code-sonnet"), decision=None, sources=None, run_only=0):
    issue = make_issue(mod, labels=labels, files=files, decision=decision, run_only=run_only)
    env = Env(mod, issue, repo_labels={l for l in labels if l.startswith("executor:")}, test_sources=sources)
    return env.run()


def test_ten_files_pass(mod):
    assert failing(size_run(mod, many(10))) == []


CHANGED = "src/headless_pr_workflow/zz.py"


def importers(n):
    return {f"tests/test_run_{i}.py": "from headless_pr_workflow import zz\n" for i in range(n)}


def test_ten_edited_files_pass_size_split_with_sixteen_run_only_test_files(mod):
    checks = size_run(mod, (f"`{CHANGED}`", *many(9)), sources=importers(16), run_only=16)
    assert failing(checks) == []
    assert checks["size_split"].detail == "within the size limits" and checks["run_only_tests"].detail.startswith("16 run-only")


def test_eleven_files_fail_size_split_naming_the_count(mod):
    checks = size_run(mod, many(11))
    assert failing(checks) == ["size_split"]
    assert "11 files exceed 10" in checks["size_split"].detail


def test_six_test_files_fail_size_split(mod):
    checks = size_run(mod, many(6, "tests/test_"))
    assert failing(checks) == ["size_split"]
    assert "6 test files exceed 5" in checks["size_split"].detail


def test_duplicate_paths_count_once(mod):
    assert failing(size_run(mod, many(10) + ("`scripts/f0`",))) == []


def test_keep_together_with_reason_and_sonnet_passes(mod):
    checks = size_run(mod, many(11), decision=KEEP)
    assert failing(checks) == []
    assert "kept together" in checks["size_split"].detail


def test_keep_together_without_a_reason_fails(mod):
    assert failing(size_run(mod, many(11), decision="Split decision: keep together because")) == ["size_split"]
    assert failing(size_run(mod, many(11), decision="Split decision: keep together")) == ["size_split"]


def test_keep_together_on_haiku_fails(mod):
    checks = size_run(mod, many(11), labels=HAIKU, decision=KEEP)
    assert "size_split" in failing(checks)
    assert "at least executor:claude-code-sonnet" in checks["size_split"].detail


def test_haiku_with_three_files_passes(mod):
    assert failing(size_run(mod, many(3), labels=HAIKU)) == []


def test_haiku_over_three_files_fails_with_the_count(mod):
    checks = size_run(mod, many(4), labels=HAIKU)
    assert failing(checks) == ["haiku_limit"]
    assert "4 files plus 0 run-only test files exceed the Haiku limit of 3" in checks["haiku_limit"].detail


def test_haiku_counts_the_run_only_number_with_the_listed_paths(mod):
    files = (f"`{CHANGED}`", *many(2))
    assert failing(size_run(mod, files, labels=HAIKU, sources=importers(0), run_only=0)) == []
    checks = size_run(mod, files, labels=HAIKU, sources=importers(1), run_only=1)
    assert failing(checks) == ["haiku_limit"]
    assert "3 files plus 1 run-only test files exceed the Haiku limit of 3" in checks["haiku_limit"].detail


def test_haiku_on_a_file_a_test_reads_exactly_fails(mod):
    sources = {"tests/test_doc.py": 'text = Path("docs/GUIDE.md").read_text()\nassert "required literal" in text'}
    checks = size_run(mod, ("`docs/GUIDE.md`",), labels=HAIKU, sources=sources)
    assert failing(checks) == ["haiku_limit"]
    assert "docs/GUIDE.md is referenced by a test" in checks["haiku_limit"].detail


def test_haiku_matches_a_basename_reference_conservatively(mod):
    sources = {"tests/test_doc.py": "GUIDE.md"}
    assert failing(size_run(mod, ("`docs/GUIDE.md`",), labels=HAIKU, sources=sources)) == ["haiku_limit"]


def test_haiku_declared_verbatim_read_fails_without_a_test_match(mod):
    checks = size_run(mod, ("`docs/GUIDE.md` (read verbatim by a shell test)",), labels=HAIKU)
    assert failing(checks) == ["haiku_limit"]
    assert "declared as read verbatim" in checks["haiku_limit"].detail


def test_haiku_on_an_unreferenced_file_passes(mod):
    sources = {"tests/test_other.py": "nothing here"}
    assert failing(size_run(mod, ("`docs/GUIDE.md`",), labels=HAIKU, sources=sources)) == []


def test_files_affected_missing_or_not_individual_paths_fails(mod):
    assert failing(size_run(mod, None)) == ["files_affected"]
    checks = size_run(mod, ("`scripts/`", "`docs/*.md`"))
    assert failing(checks) == ["files_affected"]
    assert "'scripts/'" in checks["files_affected"].detail


def test_dot_slash_test_paths_count_as_test_files(mod):
    checks = size_run(mod, tuple(f"`./tests/test_a{i}.py`" for i in range(6)))
    assert failing(checks) == ["size_split"]
    assert "6 test files exceed 5" in checks["size_split"].detail


def test_dot_slash_and_plain_path_count_once(mod):
    assert failing(size_run(mod, ("`./scripts/f0`", "`scripts/f0`"))) == []


def test_existing_directory_without_trailing_slash_fails(mod):
    checks = size_run(mod, ("`tests`", "`scripts`"))
    assert failing(checks) == ["files_affected"]
    assert "'tests'" in checks["files_affected"].detail


def test_parent_relative_path_fails(mod):
    assert failing(size_run(mod, ("`../outside.py`",))) == ["files_affected"]


def test_size_checks_skip_for_an_epic(mod):
    issue = make_issue(mod, labels=("type:epic",), title="Epic: x", files=None)
    checks = {c.id: c for c in mod.run_checks(issue, REPO, issue_reader=lambda r, n: issue, labels_reader=lambda r: set(),
                                               spec_reader=lambda *a: True, spec_current_reader=lambda *a: ("0" * 40, True), test_reader=dict, list_reader=lambda r: [])[1]}
    assert {checks[i].status for i in ("files_affected", "size_split", "haiku_limit")} == {"skip"}


def test_size_failure_reaches_the_exit_code_and_output(mod, monkeypatch, capsys):
    issue = make_issue(mod, files=many(11))
    monkeypatch.setattr(mod, "read_issue", lambda repo, number: issue)
    monkeypatch.setattr(mod, "read_repo_labels", lambda repo: {"executor:claude-code-sonnet"})
    monkeypatch.setattr(mod, "spec_exists", lambda *a: True)
    monkeypatch.setattr(mod, "read_spec_current", lambda repo, path, commit: ("0" * 40, True))
    assert mod.main(["--issue", "5", "--repo", REPO]) == 1
    out = capsys.readouterr().out
    assert "size_split: fail - 11 files exceed 10" in out




def orch_run(mod, trigger, executors, kind="story", **kw):
    labels = (f"type:{kind}", "prio:P2", *trigger, *executors)
    issue = make_issue(mod, labels=labels, title=f"{kind.capitalize()}: x", **kw)
    return Env(mod, issue, repo_labels={l for l in labels if l.startswith("executor:")}).run()


@pytest.mark.parametrize("trigger", ["flow:orchestration", "cp:critical-path"])
@pytest.mark.parametrize("kind", ["story", "task", "bug"])
def test_each_trigger_label_alone_requires_opus(mod, trigger, kind):
    sonnet = orch_run(mod, (trigger,), ("executor:claude-code-sonnet",), kind)
    assert sonnet["orchestration_executor"].status == "fail"
    assert "executor:claude-code-sonnet" in sonnet["orchestration_executor"].detail
    opus = orch_run(mod, (trigger,), (OPUS,), kind)
    assert opus["orchestration_executor"].status == "pass"


def test_both_trigger_labels_together(mod):
    both = ("flow:orchestration", "cp:critical-path")
    assert failing(orch_run(mod, both, (OPUS,))) == []
    assert failing(orch_run(mod, both, ("executor:claude-code-sonnet",))) == ["orchestration_executor"]


@pytest.mark.parametrize("executors", [("executor:claude-code-haiku",), ("executor:codex",)])
def test_other_executors_fail_naming_the_label(mod, executors):
    checks = orch_run(mod, ("flow:orchestration",), executors)
    assert "orchestration_executor" in failing(checks)
    assert executors[0] in checks["orchestration_executor"].detail


def test_no_executor_label_fails_saying_none(mod):
    checks = orch_run(mod, ("cp:critical-path",), ())
    assert checks["orchestration_executor"].status == "fail"
    assert "no executor: label" in checks["orchestration_executor"].detail


def test_two_executor_labels_fail_even_with_opus(mod):
    checks = orch_run(mod, ("cp:critical-path",), (OPUS, "executor:claude-code-sonnet"))
    assert checks["orchestration_executor"].status == "fail"


def test_without_trigger_label_skips_even_with_sonnet(mod):
    checks = orch_run(mod, (), ("executor:claude-code-sonnet",))
    assert checks["orchestration_executor"].status == "skip"
    assert failing(checks) == []


@pytest.mark.parametrize("kind", ["epic", "feature"])
def test_epic_and_feature_skip(mod, kind):
    labels = (f"type:{kind}", "prio:P2", "flow:orchestration")
    issue = make_issue(mod, labels=labels, title=f"{kind.capitalize()}: x")
    checks = Env(mod, issue).run()
    assert checks["orchestration_executor"].status == "skip"


def test_labelled_keep_together_combines_with_the_size_gate(mod):
    trigger = ("flow:orchestration",)
    kw = dict(files=many(11), decision=KEEP)
    opus = orch_run(mod, trigger, (OPUS,), **kw)
    assert opus["size_split"].status == "pass" and opus["orchestration_executor"].status == "pass"
    sonnet = orch_run(mod, trigger, ("executor:claude-code-sonnet",), **kw)
    assert sonnet["size_split"].status == "pass" and sonnet["orchestration_executor"].status == "fail"
    haiku = orch_run(mod, trigger, ("executor:claude-code-haiku",), **kw)
    assert {"size_split", "orchestration_executor"} <= set(failing(haiku))


def test_main_exit_1_and_output_line_for_wrong_executor(mod, monkeypatch, capsys):
    issue = make_issue(mod, labels=("type:story", "prio:P2", "flow:orchestration", "executor:claude-code-sonnet"))
    patch_reads(mod, monkeypatch, issue)
    assert mod.main(["--issue", "5", "--repo", REPO]) == 1
    out = capsys.readouterr().out
    assert "orchestration_executor: fail - " in out
    patch_reads(mod, monkeypatch, issue)
    assert mod.main(["--issue", "5", "--repo", REPO, "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert {c["id"]: c["status"] for c in data["checks"]}["orchestration_executor"] == "fail"


# --- epic_children_have_feature (#614) ---------------------------------------------

def child(mod, number, *, kind="story", group=None, parent=10, state="OPEN", reason=""):
    lines = [f"Parent epic: #{parent}"] + ([f"Feature group: #{group}"] if group else [])
    return mod.Issue(number, f"{kind}: x", "\n".join(lines), (f"type:{kind}",), state, reason)


def epic_children(mod, issues, *, number=10):
    epic = mod.Issue(number, "Epic: x", "", ("type:epic", "prio:P2"), "OPEN")
    _, checks = mod.run_checks(epic, REPO, issue_reader=lambda r, n: epic, labels_reader=lambda r: set(),
                               spec_reader=lambda *a: True, spec_current_reader=lambda *a: ("0" * 40, True), test_reader=dict, list_reader=lambda r: issues)
    return {c.id: c for c in checks}["epic_children_have_feature"]


def test_epic_with_an_orphan_story_fails_and_names_it(mod):
    check = epic_children(mod, [child(mod, 11, kind="feature"), child(mod, 20), child(mod, 21, group=11)])
    assert check.status == "fail"
    assert "#20 no Feature group" in check.detail and "#21" not in check.detail


def test_epic_passes_when_story_task_and_bug_name_a_feature_of_the_epic(mod):
    issues = [child(mod, 11, kind="feature", state="CLOSED", reason="COMPLETED"),
              child(mod, 20, group=11), child(mod, 21, kind="task", group=11), child(mod, 22, kind="bug", group=11)]
    assert epic_children(mod, issues).status == "pass"


def test_epic_story_naming_a_feature_of_another_epic_fails(mod):
    issues = [child(mod, 11, kind="feature"), child(mod, 30, kind="feature", parent=99), child(mod, 20, group=30)]
    check = epic_children(mod, issues)
    assert check.status == "fail" and "#20 Feature group #30 is not a Feature of Epic #10" in check.detail


def test_epic_ignores_not_planned_other_types_and_other_epics(mod):
    issues = [child(mod, 20, state="CLOSED", reason="NOT_PLANNED"), child(mod, 21, parent=99),
              child(mod, 11, kind="feature"), mod.Issue(22, "x", "Parent epic: #10", ("type:epic",), "OPEN")]
    assert epic_children(mod, issues).status == "pass"


def feature_seed(mod, seed):
    body_text = "Criterion prefix: F2\n\n## Seed Stories\n\n" + seed + "\n"
    issue = mod.Issue(11, "Feature: x", body_text, ("type:feature", "prio:P2"), "OPEN")
    stories = {20: child(mod, 20, group=11), 21: child(mod, 21, group=12), 22: child(mod, 22)}
    _, checks = mod.run_checks(issue, REPO, issue_reader=lambda r, n: stories[n], labels_reader=lambda r: set(),
                               spec_reader=lambda *a: True, spec_current_reader=lambda *a: ("0" * 40, True), test_reader=dict, list_reader=lambda r: pytest.fail("no list"))
    return {c.id: c for c in checks}["epic_children_have_feature"]


def test_feature_seed_story_naming_another_feature_fails(mod):
    check = feature_seed(mod, "- #20\n- #21\n- #22")
    assert check.status == "fail"
    assert "#21 Feature group #12 is not this Feature (#11)" in check.detail and "#22 no Feature group" in check.detail
    assert "#20" not in check.detail


def test_feature_seed_stories_passes_when_listed_or_empty(mod):
    assert feature_seed(mod, "- #20").status == "pass"
    assert feature_seed(mod, "None.").status == "pass"


@pytest.mark.parametrize("kind", ["story", "task", "bug"])
def test_epic_children_check_skips_for_executable_types(mod, kind):
    issue = make_issue(mod, labels=(f"type:{kind}", "prio:P2", "executor:claude-code-sonnet"), title=f"{kind.title()}: x")
    assert Env(mod, issue).run()["epic_children_have_feature"].status == "skip"


def test_failed_child_read_is_exit_2_with_reason(mod, monkeypatch, capsys):
    epic = mod.Issue(5, "Epic: x", "", ("type:epic", "prio:P2"), "OPEN")
    patch_reads(mod, monkeypatch, epic, fail="list")
    assert mod.main(["--issue", "5", "--repo", REPO]) == 2
    assert "list: unreadable" in capsys.readouterr().out


def test_orphan_epic_child_gives_exit_1_in_main(mod, monkeypatch, capsys):
    epic = mod.Issue(5, "Epic: x", "", ("type:epic", "prio:P2"), "OPEN")
    patch_reads(mod, monkeypatch, epic)
    monkeypatch.setattr(mod, "read_issue_list", lambda repo: [child(mod, 20, parent=5)])
    assert mod.main(["--issue", "5", "--repo", REPO, "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert {c["id"]: c["status"] for c in data["checks"]}["epic_children_have_feature"] == "fail"


def test_hard_dependencies_read_only_the_leading_run(mod):
    def deps(text):
        return mod.hard_dependencies(mod.parse_sections("## Dependencies\n\n" + text + "\n"), 1)

    assert deps("Hard depends on:\n\n- #648 (closed), the last story; it belongs to Feature #525") == [648]
    assert deps("Hard depends on:\n- #10, #11\n- #12 and #13\n- Story #14 / #15\n- #16 (see #17)") == [10, 11, 12, 13, 14, 15, 16]
    assert deps("Hard depends on: #10 (context #12)") == [10]
    assert deps("Hard depends on:\n- #40\n - #41") == [40, 41]
    assert deps("Hard depends on:\n- #40 (closed)\n+ #41") == [40, 41]
    assert deps("Hard depends on: #40 (closed)\n\n1. #41\n2) #42") == [40, 41, 42]


def test_reference_only_after_prose_fails_hard_dependencies(mod):
    sections = mod.parse_sections("## Dependencies\n\nHard depends on:\n- a thing, continued with #12\n- none\n")
    assert mod.unnumbered_dependencies(sections) == ["a thing, continued with #12"]


PO_MERGE = "Decision-document PR: PO merge (ADR-011 item 5)"
SEPARATE = "Decision-document PR: separate PR \u2014 #12"


def test_decision_document_without_record_fails_naming_the_gap(mod):
    checks = size_run(mod, ("`specs/530-x/spec.md`",))
    assert failing(checks) == ["decision_document_pr"]
    assert "specs/530-x/spec.md" in checks["decision_document_pr"].detail
    assert "Decision-document PR: PO merge" in checks["decision_document_pr"].detail


def test_decision_document_with_only_a_separate_pr_line_fails(mod):
    checks = size_run(mod, ("`docs/decisions/ADR-011-x.md`",), decision=SEPARATE)
    assert failing(checks) == ["decision_document_pr"]


def test_decision_document_with_the_po_merge_line_passes(mod):
    checks = size_run(mod, ("`specs/530-x/spec.md`",), decision=PO_MERGE)
    assert checks["decision_document_pr"].status == "pass"


@pytest.mark.parametrize("path", ["docs/decisions/README.md", "specs/README.md", "docs/MERGE-POLICY.md"])
def test_non_decision_documents_need_no_record(mod, path):
    assert size_run(mod, (f"`{path}`",))["decision_document_pr"].status == "pass"


def test_decision_document_check_skips_without_a_usable_inventory(mod):
    assert size_run(mod, None)["decision_document_pr"].status == "skip"
    assert size_run(mod, ("`specs/`",))["decision_document_pr"].status == "skip"


@pytest.mark.parametrize("kind", ["epic", "feature"])
def test_decision_document_check_skips_for_epic_and_feature(mod, kind):
    issue = make_issue(mod, labels=(f"type:{kind}", "prio:P2"), title=f"{kind.title()}: x", files=("`specs/530-x/spec.md`",))
    assert Env(mod, issue).run()["decision_document_pr"].status == "skip"
