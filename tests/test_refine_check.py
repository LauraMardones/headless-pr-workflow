from __future__ import annotations

import importlib.util
import json
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "refine-check"
REPO = "owner/repo"


@pytest.fixture
def mod():
    loader = SourceFileLoader("refine_check", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec and spec.loader
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = loaded
    spec.loader.exec_module(loaded)
    return loaded


STORY_SECTIONS = [
    "Goal", "User Story / Problem Statement", "Business Value", "Why", "Scope", "Out of Scope",
    "Acceptance Criteria", "Epic and Feature Requirements Mapping", "Test Expectations",
    "Documentation Impact", "Dependencies", "Assumptions", "Risks / Blockers", "Technical Notes",
    "Definition of Done",
]


SPEC_LINE = "Spec: [`specs/10-epic/spec.md`](https://github.com/owner/repo/blob/abc1234/specs/10-epic/spec.md) at `abc1234`"


def classification_lines(orchestration="no", critical="no"):
    return [f"Workflow orchestration: {orchestration} \u2014 scope reason",
            f"Critical path: {critical} \u2014 scope reason"]


def body(*, po_line=None, skip=(), hard="- None.", questions="None.", header=True, spec=SPEC_LINE, files=("scripts/a",), decision=None,
         classification=("no", "no")):
    lines = []
    if header:
        lines += ["Parent epic: #10 Epic", "Feature group: #11 Feature"]
        if classification is not None:
            lines += classification_lines(*classification) if isinstance(classification, tuple) else list(classification)
        if po_line:
            lines.append(po_line)
        if spec:
            lines.append(spec)
        lines.append("")
    for name in STORY_SECTIONS:
        if name in skip:
            continue
        text = f"Hard depends on:\n\n{hard}\n\nSoft depends on:\n\n- #99" if name == "Dependencies" else "text"
        lines += [f"## {name}", "", text, ""]
    if files is not None:
        lines += ["## Files affected", ""] + [f"- {f}" if f.startswith("-") is False else f for f in files] + [""]
    if decision:
        lines += ["## Decisions", "", decision, ""]
    lines += ["## Open Questions", "", questions, ""]
    return "\n".join(lines)


def make_issue(mod, *, labels=("type:story", "prio:P2", "executor:claude-code-sonnet"), title="Story: x", **kw):
    """By default the classification header lines agree with the trigger labels."""
    kw.setdefault("classification", tuple("yes" if label in labels else "no" for label in ("flow:orchestration", "cp:critical-path")))
    return mod.Issue(number=5, title=title, body=body(**kw), labels=tuple(labels), state="OPEN")


class Env:
    def __init__(self, mod, issue, states=None, repo_labels=None, spec=True, test_sources=None):
        self.mod, self.issue, self.spec = mod, issue, spec
        self.test_sources = test_sources or {}
        self.states = states or {}
        self.repo_labels = repo_labels if repo_labels is not None else {"executor:claude-code-sonnet"}

    def issue_reader(self, repo, number):
        if number == 5:
            return self.issue
        return self.mod.Issue(number, "t", "", (), self.states.get(number, "CLOSED"))

    def spec_reader(self, repo, path, ref):
        if isinstance(self.spec, Exception):
            raise self.spec
        return self.spec

    def run(self):
        _, checks = self.mod.run_checks(
            self.issue, REPO, issue_reader=self.issue_reader,
            labels_reader=lambda repo: self.repo_labels,
            spec_reader=self.spec_reader,
            test_reader=lambda: self.test_sources,
            list_reader=lambda repo: [],
        )
        return {c.id: c for c in checks}


def failing(checks):
    return sorted(c.id for c in checks.values() if c.status == "fail")


def test_all_pass(mod):
    checks = Env(mod, make_issue(mod)).run()
    assert failing(checks) == []
    assert set(checks) >= {"type_label", "executor_label", "prio_label",
                           "hard_dependencies", "required_sections", "open_questions", "parent_refs",
                           "spec_record", "feature_criteria", "epic_children_have_feature", "catch_all_sort"}


@pytest.mark.parametrize(
    "case, labels, expected",
    [
        ("no type", ("prio:P2", "executor:claude-code-sonnet"), "type_label"),
        ("two types", ("type:story", "type:bug", "prio:P2", "executor:claude-code-sonnet"), "type_label"),
        ("no executor", ("type:story", "prio:P2"), "executor_label"),
        ("two executors", ("type:story", "prio:P2", "executor:claude-code-sonnet", "executor:codex"), "executor_label"),
        ("no prio", ("type:story", "executor:claude-code-sonnet"), "prio_label"),
    ],
)
def test_label_failures(mod, case, labels, expected):
    assert expected in failing(Env(mod, make_issue(mod, labels=labels)).run()), case


def test_title_prefix_must_match_type_label(mod):
    checks = Env(mod, make_issue(mod, title="Bug: x")).run()
    assert failing(checks) == ["type_label"]


def test_executor_label_must_exist_in_repository(mod):
    assert failing(Env(mod, make_issue(mod), repo_labels=set()).run()) == ["executor_label"]


def test_epic_needs_no_executor(mod):
    issue = mod.Issue(5, "Epic: x", "", ("type:epic", "prio:P2"), "OPEN")
    checks = Env(mod, issue).run()
    assert checks["executor_label"].status == "skip"
    assert checks["parent_refs"].status == "skip"


def test_body_without_po_status_passes(mod):
    issue = make_issue(mod)
    assert "PO status" not in issue.body
    assert failing(Env(mod, issue).run()) == []


@pytest.mark.parametrize("line", ["PO status: Refined; blocked by #7", "PO status: In refinement", "PO status: nonsense"])
def test_po_status_line_is_not_read(mod, line):
    checks = Env(mod, make_issue(mod, po_line=line)).run()
    assert failing(checks) == []
    assert "po_status_board" not in checks


def test_refine_check_has_no_board_reader(mod):
    for name in ("read_board_status", "parse_po_status", "split_po_status", "_BOARD_QUERY"):
        assert not hasattr(mod, name)


def test_open_hard_dependency_passes_and_names_the_number(mod):
    checks = Env(mod, make_issue(mod, hard="- #7 thing"), states={7: "OPEN"}).run()
    assert failing(checks) == []
    assert checks["hard_dependencies"].status == "pass"
    assert "#7" in checks["hard_dependencies"].detail


@pytest.mark.parametrize("kind", ["story", "task", "bug"])
def test_missing_hard_depends_on_entry_fails_for_executable_types(mod, kind):
    issue = typed_issue(mod, kind, with_mapping=True)
    text = issue.body.replace("Hard depends on:", "Depends on:")
    issue = mod.Issue(5, issue.title, text, issue.labels, "OPEN")
    assert "hard_dependencies" in failing(Env(mod, issue).run())


def test_missing_hard_depends_on_entry_is_not_checked_for_feature_or_epic(mod):
    issue = mod.Issue(5, "Epic: x", "## Dependencies\n\n- nothing\n", ("type:epic", "prio:P2"), "OPEN")
    assert Env(mod, issue).run()["hard_dependencies"].status == "pass"


@pytest.mark.parametrize("hard", ["- The standing slask Epic (no issue yet)", "- #7\n- a thing without number"])
def test_hard_dependency_without_issue_number_fails_and_names_the_entry(mod, hard):
    checks = Env(mod, make_issue(mod, hard=hard), states={7: "CLOSED"}).run()
    assert failing(checks) == ["hard_dependencies"]
    assert "without an issue number" in checks["hard_dependencies"].detail
    assert any(text in checks["hard_dependencies"].detail for text in ("slask Epic", "a thing without number"))


@pytest.mark.parametrize("hard", ["- none", "None.", "- None open. All shipped.", "- #7 thing"])
def test_none_and_numbered_hard_dependencies_pass(mod, hard):
    assert failing(Env(mod, make_issue(mod, hard=hard), states={7: "CLOSED"}).run()) == []


def test_closed_hard_dependency_and_open_soft_dependency_pass(mod):
    env = Env(mod, make_issue(mod, hard="- #7 thing"), states={7: "CLOSED", 99: "OPEN"})
    assert failing(env.run()) == []


@pytest.mark.parametrize("skip", [("Acceptance Criteria",), ("Definition of Done", "Scope")])
def test_missing_section_fails(mod, skip):
    checks = Env(mod, make_issue(mod, skip=skip)).run()
    assert failing(checks) == ["required_sections"]
    assert all(name in checks["required_sections"].detail for name in skip)


def test_empty_section_fails(mod):
    issue = make_issue(mod)
    issue = mod.Issue(5, issue.title, issue.body.replace("## Scope\n\ntext", "## Scope\n\n"), issue.labels, "OPEN")
    assert failing(Env(mod, issue).run()) == ["required_sections"]


def test_heading_inside_code_fence_is_not_a_section(mod):
    sections = mod.parse_sections("## A\n```\n## B\n```\ntext\n")
    assert list(sections) == ["A"]


def test_open_question_fails_on_every_run(mod):
    q = "### Which?\n**Context:** x"
    assert failing(Env(mod, make_issue(mod, questions=q)).run()) == ["open_questions"]


@pytest.mark.parametrize("q", [
    "- https://github.com/owner/repo/issues/5#issuecomment-1",
    "Blocked: https://github.com/owner/repo/issues/5#issuecomment-1",
])
def test_decision_blocker_link_fails_on_every_run(mod, q):
    assert failing(Env(mod, make_issue(mod, questions=q)).run()) == ["open_questions"]


@pytest.mark.parametrize("q", ["None.", "none", "- None."])
def test_none_open_questions_pass(mod, q):
    assert failing(Env(mod, make_issue(mod, questions=q)).run()) == []


def test_parent_refs_required_on_every_run(mod):
    issue = make_issue(mod)
    issue = mod.Issue(5, issue.title, issue.body.replace("Parent epic: #10 Epic\n", ""), issue.labels, "OPEN")
    assert failing(Env(mod, issue).run()) == ["parent_refs", "spec_record"]


def test_unresolvable_parent_fails(mod):
    env = Env(mod, make_issue(mod))
    base = env.issue_reader

    def reader(repo, number):
        if number == 10:
            raise mod.ReadError("issue #10: Could not resolve to an issue")
        return base(repo, number)

    env.issue_reader = reader
    assert failing(env.run()) == ["parent_refs"]


def test_issue_264_replay(mod):
    """No executor label fails; the board is no longer read."""
    issue = make_issue(mod, labels=("type:story", "prio:P2"))
    checks = Env(mod, issue).run()
    assert failing(checks) == ["executor_label"]
    assert mod.verdict_line(5, list(checks.values())).startswith(
        "Refine check: #5 fail (1 of 12): executor_label")


def patch_reads(mod, monkeypatch, issue, *, fail=None):
    def boom(*a, **k):
        raise mod.ReadError(f"{fail}: unreadable")

    monkeypatch.setattr(mod, "read_issue", boom if fail == "issue" else lambda repo, n: issue if n == 5 else mod.Issue(n, "t", "", (), "CLOSED"))
    monkeypatch.setattr(mod, "read_repo_labels", boom if fail == "labels" else lambda repo: {"executor:claude-code-sonnet"})
    monkeypatch.setattr(mod, "spec_exists", boom if fail == "spec" else lambda repo, path, ref: True)
    monkeypatch.setattr(mod, "read_issue_list", boom if fail == "list" else lambda repo: [])


def test_main_exit_0_human_first_line_is_verdict(mod, monkeypatch, capsys):
    patch_reads(mod, monkeypatch, make_issue(mod))
    assert mod.main(["--issue", "5", "--repo", REPO]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Refine check: #5 pass"
    assert lines[1].startswith("type_label: pass - ")


def test_main_exit_1_json(mod, monkeypatch, capsys):
    patch_reads(mod, monkeypatch, make_issue(mod, labels=("type:story", "prio:P2")))
    assert mod.main(["--issue", "5", "--repo", REPO, "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert (data["issue"], data["type"], data["verdict"], data["exit_code"]) == (5, "story", "fail", 1)
    assert [c["id"] for c in data["checks"]] == [
        "type_label", "executor_label", "orchestration_executor", "workflow_classification", "prio_label",
        "hard_dependencies", "required_sections", "open_questions", "parent_refs",
        "spec_record", "feature_criteria", "epic_children_have_feature", "catch_all_sort",
        "files_affected", "shell_size_gate", "size_split", "haiku_limit", "decision_document_pr"]
    assert {c["id"]: c["status"] for c in data["checks"]}["executor_label"] == "fail"


@pytest.mark.parametrize("what", ["issue", "labels", "spec"])
@pytest.mark.parametrize("as_json", [False, True])
def test_unreadable_is_exit_2_never_pass(mod, monkeypatch, capsys, what, as_json):
    patch_reads(mod, monkeypatch, make_issue(mod), fail=what)
    args = ["--issue", "5", "--repo", REPO] + (["--json"] if as_json else [])
    assert mod.main(args) == 2
    out = capsys.readouterr().out
    assert "unreadable" in out and "pass" not in out.lower().replace("unreadable", "")


def test_unreadable_dependency_is_exit_2(mod, monkeypatch, capsys):
    issue = make_issue(mod, hard="- #7")

    def reader(repo, n):
        if n == 5:
            return issue
        raise mod.ReadError("issue #7: HTTP 502")

    patch_reads(mod, monkeypatch, issue)
    monkeypatch.setattr(mod, "read_issue", reader)
    assert mod.main(["--issue", "5", "--repo", REPO]) == 2
    assert "issue #7" in capsys.readouterr().out


@pytest.mark.parametrize("argv", [[], ["--issue", "0"], ["--issue", "x"], ["--issue", "5", "--repo", "bad"]])
def test_invalid_arguments_exit_2(mod, monkeypatch, argv):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    with pytest.raises(SystemExit) as exc:
        code = mod.main(argv)
        raise SystemExit(code)
    assert exc.value.code == 2


def test_missing_repo_exit_2(mod, monkeypatch):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    assert mod.main(["--issue", "5"]) == 2


# --- spec_record ---------------------------------------------------------------------

def spec_line(path="specs/10-epic/spec.md", commit="abc1234"):
    return f"Spec: [`{path}`](https://github.com/owner/repo/blob/{commit}/{path}) at `{commit}`"


def with_body(mod, issue, text, labels=None):
    return mod.Issue(issue.number, issue.title, text, labels or issue.labels, issue.state)


def spec_check(mod, issue, spec=True):
    return Env(mod, issue, spec=spec).run()["spec_record"]


def test_spec_record_pass_with_optional_note(mod):
    note = spec_line() + " (unchanged on main)"
    check = spec_check(mod, make_issue(mod, spec=note))
    assert (check.status, check.detail) == ("pass", "specs/10-epic/spec.md at abc1234")


@pytest.mark.parametrize("spec, detail", [
    (None, "no 'Spec:' line"),
    ("Spec: refined against abc1234", "malformed"),
    ("Spec: [`specs/10-epic/spec.md`](https://x) at `abc12`", "malformed"),
    ("Spec: [`specs/10-epic/spec.md`](https://x) at `abc1234" + "0" * 40 + "`", "malformed"),
    ("Spec: [`specs/10-epic/spec.md`](https://x)", "malformed"),
])
def test_spec_record_missing_or_malformed_fails(mod, spec, detail):
    check = spec_check(mod, make_issue(mod, spec=spec))
    assert check.status == "fail" and detail in check.detail


@pytest.mark.parametrize("path", ["specs/11-epic/spec.md", "specs/10/spec.md", "specs/10-epic/other.md", "docs/10-epic/spec.md"])
def test_spec_record_wrong_epic_path_fails(mod, path):
    check = spec_check(mod, make_issue(mod, spec=spec_line(path)))
    assert check.status == "fail" and "specs/10-*/spec.md" in check.detail


def test_spec_record_uses_own_number_for_an_epic(mod):
    labels = ("type:epic", "prio:P2")
    ok = mod.Issue(5, "Epic: x", f"{spec_line('specs/5-e/spec.md')}\n", labels, "OPEN")
    bad = mod.Issue(5, "Epic: x", f"{spec_line('specs/10-e/spec.md')}\n", labels, "OPEN")
    assert spec_check(mod, ok).status == "pass"
    assert spec_check(mod, bad).status == "fail"


def test_spec_record_non_epic_needs_parent_epic(mod):
    issue = make_issue(mod)
    text = issue.body.replace("Parent epic: #10 Epic\n", "")
    check = spec_check(mod, with_body(mod, issue, text))
    assert check.status == "fail" and "Parent epic" in check.detail


def test_spec_record_not_found_at_commit_fails(mod):
    check = spec_check(mod, make_issue(mod), spec=False)
    assert check.status == "fail" and "does not exist at abc1234" in check.detail


def test_spec_exists_tells_not_found_from_other_errors(mod, monkeypatch):
    def fake(answer, ok=False):
        def _gh(args, what):
            if ok:
                return answer
            raise mod.ReadError(f"{what}: {answer}")
        return _gh

    monkeypatch.setattr(mod, "_gh", fake("file", ok=True))
    assert mod.spec_exists(REPO, "specs/1-a/spec.md", "abc1234") is True
    monkeypatch.setattr(mod, "_gh", fake("gh: Not Found (HTTP 404)"))
    assert mod.spec_exists(REPO, "specs/1-a/spec.md", "abc1234") is False
    monkeypatch.setattr(mod, "_gh", fake("HTTP 502"))
    with pytest.raises(mod.ReadError):
        mod.spec_exists(REPO, "specs/1-a/spec.md", "abc1234")


def test_spec_read_error_other_than_not_found_is_exit_2(mod, monkeypatch, capsys):
    patch_reads(mod, monkeypatch, make_issue(mod), fail="spec")
    assert mod.main(["--issue", "5", "--repo", REPO]) == 2
    assert "spec" in capsys.readouterr().out


# --- feature_criteria ----------------------------------------------------------------

FEATURE_SECTIONS = ["Goal", "Why", "Scope", "Out of Scope", "Success Criteria", "Dependencies", "Assumptions"]


def feature_issue(mod, *, prefix="Criterion prefix: F2", criteria=None, labels=("type:feature", "prio:P2")):
    criteria = criteria if criteria is not None else [
        "- [ ] **F2.1** (serves E1, E3) - first", "- [ ] **F2.2** (serves E2) - second\n  continued"]
    lines = ["Parent epic: #10 Epic", spec_line(), prefix, ""]
    for name in FEATURE_SECTIONS:
        lines += [f"## {name}", "", "\n".join(criteria) if name == "Success Criteria" else "text", ""]
    return mod.Issue(5, "Feature: x", "\n".join(lines), labels, "OPEN")


def criteria_check(mod, issue):
    return Env(mod, issue).run()["feature_criteria"]


def test_feature_criteria_pass(mod):
    assert criteria_check(mod, feature_issue(mod)).status == "pass"


def test_feature_criteria_missing_prefix_fails(mod):
    check = criteria_check(mod, feature_issue(mod, prefix=""))
    assert check.status == "fail" and "Criterion prefix" in check.detail


@pytest.mark.parametrize("item, position", [
    ("- [ ] **F3.1** (serves E1) - wrong prefix", 2),
    ("- [ ] **F2.3** - no serves", 2),
    ("- [ ] **F2.3** (serves F1.1) - no epic id", 2),
    ("- [ ] plain text", 2),
])
def test_feature_criteria_bad_item_fails(mod, item, position):
    issue = feature_issue(mod, criteria=["- [ ] **F2.1** (serves E1) - ok", item])
    check = criteria_check(mod, issue)
    assert check.status == "fail" and f"item {position} does not match '**F2.<m>** (serves E<n>)'" in check.detail


def test_feature_criteria_skipped_for_other_types(mod):
    assert Env(mod, make_issue(mod)).run()["feature_criteria"].status == "skip"


MAPPING = "Epic and Feature Requirements Mapping"
BUG_ONLY = ["Defect Description", "Impact"]


def typed_issue(mod, kind, *, with_mapping):
    """A task or bug body with exactly the sections that type requires."""
    sections = [s for s in STORY_SECTIONS if s not in ("User Story / Problem Statement", "Business Value", "Why")]
    if kind == "bug":
        sections = sections[:1] + BUG_ONLY + sections[1:]
    lines = ["Parent epic: #10 Epic", "Feature group: #11 Feature", *classification_lines(), SPEC_LINE, ""]
    for name in sections:
        if name == MAPPING and not with_mapping:
            continue
        text = "Hard depends on:\n\n- None.\n\nSoft depends on:\n\n- #99" if name == "Dependencies" else "text"
        lines += [f"## {name}", "", text, ""]
    lines += ["## Files affected", "", "- scripts/a", "", "## Open Questions", "", "None.", ""]
    return mod.Issue(5, f"{kind.title()}: x", "\n".join(lines),
                     (f"type:{kind}", "prio:P2", "executor:claude-code-sonnet"), "OPEN")


@pytest.mark.parametrize("kind", ["task", "bug"])
def test_task_and_bug_without_the_mapping_fail_required_sections(mod, kind):
    checks = Env(mod, typed_issue(mod, kind, with_mapping=False)).run()
    assert failing(checks) == ["required_sections"]
    assert checks["required_sections"].detail == f"missing or empty: {MAPPING}"


@pytest.mark.parametrize("kind", ["task", "bug"])
def test_task_and_bug_with_the_mapping_pass_required_sections(mod, kind):
    assert failing(Env(mod, typed_issue(mod, kind, with_mapping=True)).run()) == []


@pytest.mark.parametrize("kind", ["task", "bug"])
def test_task_and_bug_with_an_empty_mapping_fail(mod, kind):
    issue = typed_issue(mod, kind, with_mapping=True)
    emptied = mod.Issue(5, issue.title, issue.body.replace(f"## {MAPPING}\n\ntext", f"## {MAPPING}\n\n"), issue.labels, "OPEN")
    assert failing(Env(mod, emptied).run()) == ["required_sections"]


# --- catch_all_sort (#551) ---------------------------------------------------------

def catch_all_issue(mod, decisions, feature=538):
    text = body().replace("Feature group: #11 Feature", f"Feature group: #{feature} Feature")
    text += "\n## Decisions\n\n" + decisions + "\n"
    return mod.Issue(number=5, title="Story: x", body=text, labels=("type:story",), state="OPEN")


def sort_check(mod, issue):
    return mod.catch_all_sort_check(issue)


def test_catch_all_sort_fails_without_an_entry(mod):
    c = sort_check(mod, catch_all_issue(mod, "### Other - 2026-11-14\n**Chosen:** x"))
    assert (c.status, c.detail) == ("fail", "no sort entry")


def test_catch_all_sort_fails_for_a_disallowed_class(mod):
    c = sort_check(mod, catch_all_issue(mod, "### Catch-all sort \u2014 2026-11-14\nClass M5."))
    assert (c.status, c.detail) == ("fail", "class M5 is not allowed maintenance")


def test_catch_all_sort_fails_for_two_classes(mod):
    c = sort_check(mod, catch_all_issue(mod, "### Catch-all sort \u2014 2026-11-14\nM1 and M4."))
    assert (c.status, c.detail) == ("fail", "entry names more than one class")


def test_catch_all_sort_fails_for_no_class(mod):
    assert sort_check(mod, catch_all_issue(mod, "### Catch-all sort \u2014 2026-11-14\nFine.")).status == "fail"


def test_catch_all_sort_passes_for_a_valid_entry(mod):
    c = sort_check(mod, catch_all_issue(mod, "### Catch-all sort \u2014 2026-11-14\nM4 test fix."))
    assert c.status == "pass"


def test_catch_all_sort_latest_entry_wins(mod):
    old_bad = "### Catch-all sort \u2014 2026-11-13\nM5.\n\n### Catch-all sort \u2014 2026-11-14\nM4."
    assert sort_check(mod, catch_all_issue(mod, old_bad)).status == "pass"
    old_good = "### Catch-all sort \u2014 2026-11-13\nM4.\n\n### Catch-all sort \u2014 2026-11-14\nM5."
    assert sort_check(mod, catch_all_issue(mod, old_good)).status == "fail"


def test_catch_all_sort_entry_ends_at_the_next_heading(mod):
    text = "### Catch-all sort \u2014 2026-11-14\nM4.\n\n### Executor \u2014 2026-11-14\nM5 mentioned elsewhere."
    assert sort_check(mod, catch_all_issue(mod, text)).status == "pass"


def test_catch_all_sort_skips_other_features(mod):
    c = sort_check(mod, catch_all_issue(mod, "", feature=11))
    assert (c.status, c.detail) == ("skip", "not under the catch-all Feature")


def test_catch_all_sort_is_in_the_verdict_and_fails_the_exit_code(mod, monkeypatch, capsys):
    issue = catch_all_issue(mod, "### Catch-all sort \u2014 2026-11-14\nM5.")
    issue = mod.Issue(number=5, title=issue.title, body=issue.body, labels=("type:story", "prio:P2", "executor:x"), state="OPEN")
    monkeypatch.setattr(mod, "read_issue", lambda repo, n: issue)
    monkeypatch.setattr(mod, "read_repo_labels", lambda repo: {"executor:x"})
    monkeypatch.setattr(mod, "spec_exists", lambda repo, path, ref: True)
    assert mod.main(["--issue", "5", "--repo", REPO]) == 1
    out = capsys.readouterr().out
    assert "catch_all_sort: fail" in out and "catch_all_sort" in out.splitlines()[0]


# --- size gate and Haiku limit (#545, Epic #418 E7) ---------------------------------

HAIKU = ("type:story", "prio:P2", "executor:claude-code-haiku")
KEEP = "Split decision: keep together because one policy needs one atomic change"


def many(n, prefix="scripts/f"):
    return tuple(f"`{prefix}{i}`" for i in range(n))


def size_run(mod, files, labels=("type:story", "prio:P2", "executor:claude-code-sonnet"), decision=None, sources=None):
    issue = make_issue(mod, labels=labels, files=files, decision=decision)
    env = Env(mod, issue, repo_labels={l for l in labels if l.startswith("executor:")}, test_sources=sources)
    return env.run()


def test_ten_files_pass(mod):
    assert failing(size_run(mod, many(10))) == []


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
    assert "4 files exceed the Haiku limit of 3" in checks["haiku_limit"].detail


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
                                               spec_reader=lambda *a: True, test_reader=dict, list_reader=lambda r: [])[1]}
    assert {checks[i].status for i in ("files_affected", "size_split", "haiku_limit")} == {"skip"}


def test_size_failure_reaches_the_exit_code_and_output(mod, monkeypatch, capsys):
    issue = make_issue(mod, files=many(11))
    monkeypatch.setattr(mod, "read_issue", lambda repo, number: issue)
    monkeypatch.setattr(mod, "read_repo_labels", lambda repo: {"executor:claude-code-sonnet"})
    monkeypatch.setattr(mod, "spec_exists", lambda *a: True)
    assert mod.main(["--issue", "5", "--repo", REPO]) == 1
    out = capsys.readouterr().out
    assert "size_split: fail - 11 files exceed 10" in out


# Orchestration executor rule (issue #367).
OPUS = "executor:claude-code-opus"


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
                               spec_reader=lambda *a: True, test_reader=dict, list_reader=lambda r: issues)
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
                               spec_reader=lambda *a: True, test_reader=dict, list_reader=lambda r: pytest.fail("no list"))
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


# --- PO one-off and M11 (#842) -----------------------------------------------------

ONE_OFF_LINK = f"https://github.com/{REPO}/issues/5#issuecomment-99"


def one_off_entry(link=ONE_OFF_LINK, spec="`specs/530-standing-slask-epic/spec.md` \u2192 Decisions \"x\""):
    text = "### Catch-all sort \u2014 2026-12-09\n"
    if link is not None:
        text += f"PO one-off: {link}\n"
    if spec is not None:
        text += f"Deciding spec: {spec}\n"
    return text


def fake_comment(login="LauraMardones", body="Decision a\n/unblock", issue_url=f"https://api.github.com/repos/{REPO}/issues/5"):
    return lambda repo, comment_id: {"user": {"login": login}, "body": body, "issue_url": issue_url}


def one_off(mod, entry, reader, monkeypatch=None):
    return mod.catch_all_sort_check(catch_all_issue(mod, entry), REPO, reader)


@pytest.fixture(autouse=True)
def _no_po_override(monkeypatch):
    monkeypatch.delenv("DECISION_BLOCKER_PO_LOGIN", raising=False)


def test_one_off_passes_with_the_po_reply(mod):
    c = one_off(mod, one_off_entry(), fake_comment())
    assert (c.status, c.detail) == ("pass", f"PO one-off {ONE_OFF_LINK}")


def test_one_off_does_not_judge_class_tokens(mod):
    c = one_off(mod, one_off_entry() + "Mentions M5.\n", fake_comment())
    assert c.status == "pass"


def test_one_off_fails_without_a_link(mod):
    c = one_off(mod, one_off_entry(link=""), fake_comment())
    assert c.status == "fail" and "exactly one" in c.detail


@pytest.mark.parametrize("link", [
    f"https://github.com/{REPO}/issues/6#issuecomment-99",
    "https://github.com/other/repo/issues/5#issuecomment-99",
    f"{ONE_OFF_LINK} and {ONE_OFF_LINK}",
])
def test_one_off_fails_for_a_wrong_link(mod, link):
    assert one_off(mod, one_off_entry(link=link), fake_comment()).status == "fail"


def test_one_off_link_repository_ignores_case(mod):
    link = ONE_OFF_LINK.replace(REPO, REPO.upper())
    assert one_off(mod, one_off_entry(link=link), fake_comment()).status == "pass"


def test_one_off_fails_without_a_deciding_spec(mod):
    c = one_off(mod, one_off_entry(spec=None), fake_comment())
    assert c.status == "fail" and "Deciding spec" in c.detail
    assert one_off(mod, one_off_entry(spec="nothing"), fake_comment()).status == "fail"


def test_one_off_fails_for_a_comment_on_another_issue(mod):
    c = one_off(mod, one_off_entry(), fake_comment(issue_url=f"https://api.github.com/repos/{REPO}/issues/55"))
    assert c.status == "fail" and "another issue" in c.detail


def test_one_off_fails_for_a_comment_by_the_bot(mod):
    c = one_off(mod, one_off_entry(), fake_comment(login="hpw-automation[bot]"))
    assert c.status == "fail" and "hpw-automation[bot]" in c.detail


def test_one_off_fails_for_a_body_not_starting_with_decision(mod):
    c = one_off(mod, one_off_entry(), fake_comment(body="Looks fine"))
    assert c.status == "fail" and "Decision" in c.detail
    assert one_off(mod, one_off_entry(), fake_comment(body="  \nDecision b")).status == "pass"


def test_one_off_fails_when_the_comment_cannot_be_read(mod):
    def reader(repo, comment_id):
        raise mod.ReadError("comment 99: HTTP 404")
    c = one_off(mod, one_off_entry(), reader)
    assert (c.status, c.detail) == ("fail", "PO reply could not be read: comment 99: HTTP 404")


def test_read_issue_comment_fails_on_unparseable_json(mod, monkeypatch):
    monkeypatch.setattr(mod, "_gh", lambda args, what: "not json")
    with pytest.raises(mod.ReadError):
        mod.read_issue_comment(REPO, 99)


def test_po_login_override_and_default(mod, monkeypatch):
    assert mod.po_login() == write_module().DEFAULT_PO_LOGIN
    monkeypatch.setenv("DECISION_BLOCKER_PO_LOGIN", " other-po ")
    assert mod.po_login() == "other-po"
    assert one_off(mod, one_off_entry(), fake_comment(login="OTHER-PO")).status == "pass"
    monkeypatch.setenv("DECISION_BLOCKER_PO_LOGIN", "   ")
    assert mod.po_login() == write_module().DEFAULT_PO_LOGIN


def write_module():
    from headless_pr_workflow.dispatcher import write
    return write


def test_one_off_fails_when_no_po_account_is_known(mod, monkeypatch):
    monkeypatch.setattr(mod, "WRITE_MODULE", Path("/nonexistent/write.py"))
    c = one_off(mod, one_off_entry(), fake_comment())
    assert c.status == "fail" and "PO account is missing" in c.detail


def test_maintenance_m11_passes_and_m9_fails(mod):
    assert sort_check(mod, catch_all_issue(mod, "### Catch-all sort \u2014 2026-12-09\nM11 fix.")).status == "pass"
    assert sort_check(mod, catch_all_issue(mod, "### Catch-all sort \u2014 2026-12-09\nM9.")).status == "fail"


# --- workflow_classification (#791) --------------------------------------------------

SONNET = "executor:claude-code-sonnet"
FLOW, CP = "flow:orchestration", "cp:critical-path"


def class_run(mod, *, kind="story", triggers=(), executor=SONNET, classification):
    labels = (f"type:{kind}", "prio:P2", *triggers, executor)
    issue = make_issue(mod, labels=labels, title=f"{kind.capitalize()}: x", classification=classification)
    if kind != "story":
        header = issue.body.split("\n\n## ", 1)[0]
        typed = typed_issue(mod, kind, with_mapping=True)
        issue = with_body(mod, issue, header + "\n\n## " + typed.body.split("\n\n## ", 1)[1])
    return Env(mod, issue, repo_labels={executor}).run()


CASES = [
    ("orchestration only", ("yes", "no"), (FLOW,)),
    ("critical path only", ("no", "yes"), (CP,)),
    ("both positive", ("yes", "yes"), (FLOW, CP)),
]


@pytest.mark.parametrize("kind", ["story", "task", "bug"])
@pytest.mark.parametrize("case, classification, triggers", CASES)
def test_positive_classification_passes_on_opus_and_fails_on_sonnet(mod, kind, case, classification, triggers):
    opus = class_run(mod, kind=kind, triggers=triggers, executor=OPUS, classification=classification)
    assert failing(opus) == [], case
    assert opus["workflow_classification"].status == "pass"
    sonnet = class_run(mod, kind=kind, triggers=triggers, classification=classification)
    assert failing(sonnet) == ["orchestration_executor"], case
    assert sonnet["workflow_classification"].status == "pass"


@pytest.mark.parametrize("kind", ["story", "task", "bug"])
def test_both_negative_classification_permits_sonnet(mod, kind):
    checks = class_run(mod, kind=kind, classification=("no", "no"))
    assert failing(checks) == []
    assert checks["workflow_classification"].detail == "workflow orchestration no, critical path no; labels agree"


@pytest.mark.parametrize("kind", ["story", "task", "bug"])
def test_missing_classification_fails_for_executable_types(mod, kind):
    checks = class_run(mod, kind=kind, classification=None)
    assert failing(checks) == ["workflow_classification"]
    detail = checks["workflow_classification"].detail
    assert "no 'Workflow orchestration:" in detail and "no 'Critical path:" in detail


def test_one_missing_key_fails_naming_it(mod):
    checks = class_run(mod, classification=classification_lines()[:1])
    assert failing(checks) == ["workflow_classification"]
    assert "no 'Critical path:" in checks["workflow_classification"].detail
    assert "Workflow orchestration" not in checks["workflow_classification"].detail


@pytest.mark.parametrize("line, detail", [
    ("Critical path: maybe — unclear", "value 'maybe' is not yes or no"),
    ("Critical path: — a reason", "value '<empty>' is not yes or no"),
    ("Critical path:", "value '<empty>' is not yes or no"),
    ("Critical path: no", "'Critical path: no' has no reason"),
    ("Critical path: no —   ", "'Critical path: no' has no reason"),
    ("Critical path: no because it changes no gate", "'Critical path: no' has no reason"),
])
def test_malformed_classification_fails(mod, line, detail):
    checks = class_run(mod, classification=classification_lines()[:1] + [line])
    assert failing(checks) == ["workflow_classification"]
    assert detail in checks["workflow_classification"].detail


@pytest.mark.parametrize("line", [
    "Critical path: NO — changes no gate",
    "critical path: No - changes no gate",
    "Critical path: no—changes no gate",
])
def test_case_and_hyphen_forms_pass(mod, line):
    assert failing(class_run(mod, classification=classification_lines()[:1] + [line])) == []


@pytest.mark.parametrize("second", ["no", "yes"])
def test_duplicate_key_fails_even_with_the_same_value(mod, second):
    lines = classification_lines() + [f"Critical path: {second} — again"]
    checks = class_run(mod, classification=lines)
    assert failing(checks) == ["workflow_classification"]
    assert "'Critical path:' appears 2 times" in checks["workflow_classification"].detail


@pytest.mark.parametrize("classification, triggers, detail", [
    (("yes", "no"), (), "'Workflow orchestration: yes' without the flow:orchestration label"),
    (("no", "yes"), (), "'Critical path: yes' without the cp:critical-path label"),
    (("no", "no"), (FLOW,), "'Workflow orchestration: no' with the flow:orchestration label"),
    (("no", "no"), (CP,), "'Critical path: no' with the cp:critical-path label"),
])
def test_body_label_disagreement_fails_in_each_direction(mod, classification, triggers, detail):
    checks = class_run(mod, triggers=triggers, executor=OPUS, classification=classification)
    assert "workflow_classification" in failing(checks)
    assert detail in checks["workflow_classification"].detail


def test_issue_707_positive_declaration_missing_trigger_on_sonnet_fails(mod):
    """#707: 'Critical path: yes', no trigger label, Sonnet — the executor rule skips, this check fails."""
    checks = class_run(mod, classification=("no", "yes"))
    assert checks["orchestration_executor"].status == "skip"
    assert failing(checks) == ["workflow_classification"]


def test_issue_628_missing_classification_label_with_opus_fails(mod):
    """#628: 'Critical path: yes' without the label is caught even when the executor is Opus."""
    checks = class_run(mod, executor=OPUS, classification=("no", "yes"))
    assert failing(checks) == ["workflow_classification"]


def test_only_header_lines_count(mod):
    """A classification quoted under a heading is neither a declaration nor a duplicate."""
    issue = make_issue(mod, decision="Critical path: yes — quoted in a decision")
    assert failing(Env(mod, issue).run()) == []
    bare = make_issue(mod, classification=None, decision="Workflow orchestration: no — x\nCritical path: no — x")
    assert failing(Env(mod, bare).run()) == ["workflow_classification"]


@pytest.mark.parametrize("kind", ["epic", "feature"])
def test_classification_skips_for_epic_and_feature(mod, kind):
    issue = make_issue(mod, labels=(f"type:{kind}", "prio:P2", FLOW), title=f"{kind.capitalize()}: x", classification=None)
    check = Env(mod, issue).run()["workflow_classification"]
    assert (check.status, check.detail) == ("skip", "not applicable to this issue type")


def test_classification_failure_reaches_exit_code_text_and_json(mod, monkeypatch, capsys):
    issue = make_issue(mod, classification=("no", "yes"))
    patch_reads(mod, monkeypatch, issue)
    assert mod.main(["--issue", "5", "--repo", REPO]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Refine check: #5 fail (1 of 12): workflow_classification"
    assert any(line.startswith("workflow_classification: fail - ") for line in lines)
    patch_reads(mod, monkeypatch, issue)
    assert mod.main(["--issue", "5", "--repo", REPO, "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert {c["id"]: c["status"] for c in data["checks"]}["workflow_classification"] == "fail"


@pytest.mark.parametrize("kind", ["story", "task", "bug"])
@pytest.mark.parametrize(("section", "statement"), [
    ("Scope", "- The COUNTED DISPATCHER SHELL FILES DO NOT GROW."),
    ("Definition of Done", "1. [x] shell lines REMOVED: remove the old branch in Scripts/Dispatcher-Invoke.sh."),
])
def test_shell_size_gate_accepts_a_plan(mod, kind, section, statement):
    text = f"## Files affected\n\n- `scripts/dispatcher-invoke.sh`\n\n## {section}\n\n{statement}"
    issue = mod.Issue(5, f"{kind}: x", text, (f"type:{kind}", "executor:claude-code-sonnet"), "OPEN")
    assert Env(mod, issue).run()["shell_size_gate"].status == "pass"


@pytest.mark.parametrize(("extra", "files", "kind", "status"), [
    ("## Technical Notes\ncounted dispatcher shell files do not grow", ("scripts/dispatcher-invoke.sh",), "story", "fail"),
    ("## Scope\n- Shell lines removed: delete stale rule in scripts/dispatcher-poll.sh", ("scripts/dispatcher-invoke.sh",), "story", "fail"),
    ("## Scope\n- Shell lines removed: delete stale rule in scripts/lib/unsourced.sh", ("scripts/dispatcher-invoke.sh", "scripts/lib/unsourced.sh"), "story", "fail"),
    ("## Scope\nShell lines removed: delete old rule in other/scripts/dispatcher-invoke.sh", ("scripts/dispatcher-invoke.sh",), "story", "fail"),
    ("## Scope\nShell lines removed: delete old rule in scripts/dispatcher-invoke.sh.bak", ("scripts/dispatcher-invoke.sh",), "story", "fail"),
    ("## Scope\nShell lines removed: `scripts/dispatcher-invoke.sh`", ("scripts/dispatcher-invoke.sh",), "story", "fail"),
    ("", ("scripts/dispatcher-invoke.sh", "scripts/*.sh"), "story", "skip"),
    ("", ("scripts/lib/unsourced.sh",), "story", "skip"),
    ("", ("scripts/dispatcher-invoke.sh",), "epic", "skip"),
    ("", ("scripts/dispatcher-invoke.sh",), "feature", "skip"),
])
def test_shell_size_gate_requires_a_plan_for_a_listed_counted_file(mod, extra, files, kind, status):
    text = "## Files affected\n\n" + "\n".join(f"- `{path}`" for path in files) + "\n\n" + extra
    issue = mod.Issue(5, f"{kind}: x", text, (f"type:{kind}", "executor:claude-code-sonnet"), "OPEN")
    checks = Env(mod, issue).run()
    assert checks["shell_size_gate"].status == status


@pytest.mark.parametrize("as_json", [False, True])
def test_shell_size_gate_failure_reaches_cli_output(mod, monkeypatch, capsys, as_json):
    path = "scripts/dispatcher-invoke.sh"
    patch_reads(mod, monkeypatch, make_issue(mod, files=(path,)))
    args = ["--issue", "5", "--repo", REPO] + (["--json"] if as_json else [])
    assert mod.main(args) == 1
    output = capsys.readouterr().out
    if as_json:
        result = json.loads(output)
        assert result["exit_code"] == 1
        check = next(check for check in result["checks"] if check["id"] == "shell_size_gate")
        assert check["status"] == "fail"
        detail = check["detail"]
    else:
        detail = next(line for line in output.splitlines() if line.startswith("shell_size_gate: fail - "))
    assert path in detail
    assert "counted dispatcher shell files do not grow" in detail
    assert "Shell lines removed:" in detail


def test_shell_size_gate_and_ci_discover_a_new_transitive_library(mod, monkeypatch, tmp_path):
    from headless_pr_workflow.dispatcher import shell_size
    from tests import test_dispatcher_shell_size as ci

    assert ci.counted_files is shell_size.counted_files

    scripts = tmp_path / "scripts"
    lib = scripts / "lib"
    lib.mkdir(parents=True)
    (scripts / "dispatcher-poll.sh").write_text('source "$SCRIPT_DIR/lib/direct.sh"\n', encoding="utf-8")
    direct = lib / "direct.sh"
    direct.write_text("", encoding="utf-8")
    (lib / "new.sh").write_text("echo x\n" * 503, encoding="utf-8")
    monkeypatch.setattr(mod, "DISPATCHER_SCRIPTS", scripts)

    def check(path):
        return Env(mod, make_issue(mod, files=(path,))).run()["shell_size_gate"].status

    assert check("scripts/dispatcher-poll.sh") == "fail"
    assert check("scripts/lib/direct.sh") == "fail"
    assert check("scripts/lib/new.sh") == "skip"
    assert ci.size_violations(scripts) == []

    direct.write_text('. "${SCRIPT_DIR}/lib/new.sh"\n', encoding="utf-8")
    assert check("scripts/lib/new.sh") == "fail"
    assert ci.size_violations(scripts) == [
        "scripts/lib/new.sh has 503 lines, above the limit of 502 for a counted shell file other than dispatcher-invoke.sh"
    ]


@pytest.mark.parametrize("path", [
    ".claude/commands/refine-story.md",
    ".claude/commands/refine-task.md",
    ".claude/commands/refine-bug.md",
    "docs/REFINEMENT-PIPELINE.md",
])
def test_refinement_docs_state_both_shell_size_gate_forms(path):
    text = (ROOT / path).read_text(encoding="utf-8")
    for term in ("shell_size_gate", "counted dispatcher shell files do not grow", "Shell lines removed:"):
        assert term in text


def test_shell_size_gate_loads_the_shared_discovery_module(mod, monkeypatch, tmp_path):
    module = tmp_path / "shell_size.py"
    module.write_text(
        'def counted_files(scripts):\n    return [scripts / "lib" / "from-shared-rule.sh"]\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(mod, "SHELL_SIZE_MODULE", module)
    issue = make_issue(mod, files=("scripts/lib/from-shared-rule.sh",))
    assert Env(mod, issue).run()["shell_size_gate"].status == "fail"


def test_shell_size_gate_unreadable_module_exits_2(mod, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(mod, "SHELL_SIZE_MODULE", tmp_path / "missing.py")
    patch_reads(mod, monkeypatch, make_issue(mod, files=("scripts/dispatcher-invoke.sh",)))
    assert mod.main(["--issue", "5", "--repo", REPO]) == 2
    assert "dispatcher shell files:" in capsys.readouterr().out
