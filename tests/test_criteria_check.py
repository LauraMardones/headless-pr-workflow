from __future__ import annotations

import importlib.util
import json
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "criteria-check"
REPO = "owner/repo"
EPIC = 10
SPEC_PATH = "specs/10-epic/spec.md"

SPEC = """# Spec

## Acceptance Criteria

Intro text.

- **E1:** First.
  - **Verified by:** evidence.
- **E2:** Second.
"""


@pytest.fixture
def mod():
    loader = SourceFileLoader("criteria_check", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec and spec.loader
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = loaded
    spec.loader.exec_module(loaded)
    return loaded


LATER = "2026-11-02T10:00:00Z"  # after the ADR-018 cut-off


def issue(mod, number, body, *labels, state="OPEN", reason="", closed_at=None):
    if closed_at is None:
        closed_at = LATER if state == "CLOSED" else ""
    return mod.Issue(number, f"t{number}", body, tuple(labels), state, reason, closed_at)


def feature(mod, number=11, prefix="F1", criteria=None, **kw):
    criteria = criteria if criteria is not None else [
        "- [ ] **F1.1** (serves E1) — a", "- [x] **F1.2** (serves E2, E1) — b"]
    head = f"Parent epic: #{EPIC}\n" + (f"Criterion prefix: {prefix}\n" if prefix else "")
    return issue(mod, number, head + "\n## Success Criteria\n\n" + "\n".join(criteria) + "\n", "type:feature", **kw)


def story(mod, number=20, ac=None, mapping=None, group="Feature group: #11\n", label="type:story", **kw):
    ac = ac if ac is not None else ["- [ ] **AC 1 — a.** text", "- [ ] **AC 2 — b.** text"]
    mapping = mapping if mapping is not None else "- AC 1 serves F1.1. AC 2 serves F1.2.\n\nNot in this story:\n\n- AC 3 serves F9.9"
    body = (f"Parent epic: #{EPIC}\n{group}\n## Acceptance Criteria\n\n" + "\n".join(ac)
            + f"\n\n## Epic and Feature Requirements Mapping\n\n{mapping}\n")
    return issue(mod, number, body, label, **kw)


def check(mod, *issues, spec=SPEC):
    return mod.check_epic(EPIC, SPEC_PATH, "main", spec, list(issues))


def ids(result):
    return [(f.id, f.issue, f.criterion) for f in result.findings]


def test_clean_epic_passes(mod):
    result = check(mod, feature(mod), story(mod))
    assert result.findings == []
    assert result.coverage == [("E1", [("F1.1", 11), ("F1.2", 11)]), ("E2", [("F1.2", 11)])]
    lines = mod.render_text(EPIC, result)
    assert lines[0] == "#10: pass - 0 findings"
    assert lines[1] == f"spec: {SPEC_PATH} @ main"
    assert "E1: covered by F1.1 (#11), F1.2 (#11)" in lines


def test_uncovered_epic_criterion_and_empty_spec(mod):
    result = check(mod, feature(mod, criteria=["- **F1.1** (serves E1) — a"]), story(mod, ac=["- **AC 1** a"], mapping="AC 1 serves F1.1"))
    assert ids(result) == [("epic-criterion-uncovered", None, "E2")]
    assert "E2: not covered" in mod.render_text(EPIC, result)
    assert ids(check(mod, spec="## Acceptance Criteria\n\n- nothing\n")) == [("spec-no-epic-criteria", None, None)]


@pytest.mark.parametrize("feat,expected", [
    (dict(prefix=None), ("feature-prefix-missing", 11, None)),
    (dict(criteria=["- **F1.1** (serves E1, E2) — a", "- not an id"]), ("feature-criterion-unparsed", 11, None)),
    (dict(criteria=["- **F2.1** (serves E1, E2) — a"]), ("feature-criterion-wrong-prefix", 11, "F2.1")),
    (dict(criteria=["- **F1.1** — a", "- **F1.2** (serves E1, E2)"]), ("feature-criterion-no-parent", 11, "F1.1")),
    (dict(criteria=["- **F1.1** (serves Q1) — a", "- **F1.2** (serves E1, E2)"]), ("feature-criterion-no-parent", 11, "F1.1")),
    (dict(criteria=["- **F1.1** (serves E1, E9) — a", "- **F1.2** (serves E2)"]), ("feature-criterion-unknown-parent", 11, "F1.1")),
    (dict(criteria=["- **F1.1** (serves E1) — a", "- **F1.1** (serves E2) — b"]), ("criterion-duplicate", 11, "F1.1")),
])
def test_feature_findings(mod, feat, expected):
    result = check(mod, feature(mod, **feat))
    assert expected in ids(result)
    assert all(f.issue in (11, None) for f in result.findings)


def test_duplicate_prefix_names_the_later_feature(mod):
    result = check(mod, feature(mod, 11), feature(mod, 12, criteria=["- **F1.9** (serves E2) — a"]))
    assert ("feature-prefix-duplicate", 12, "F1") in ids(result)


def test_story_without_mapping(mod):
    result = check(mod, feature(mod), story(mod, mapping="nothing here"))
    assert ids(result) == [("story-criterion-no-parent", 20, "AC 1"), ("story-criterion-no-parent", 20, "AC 2")]


def test_story_mapped_only_to_epic_criterion(mod):
    result = check(mod, feature(mod), story(mod, mapping="AC 1 serves E2. AC 2 serves F1.2."))
    assert ids(result) == [("story-criterion-no-parent", 20, "AC 1")]


def test_story_unknown_and_foreign_parent(mod):
    other = feature(mod, 12, prefix="F2", criteria=["- **F2.1** (serves E2) — a"])
    result = check(mod, feature(mod), other, story(mod, mapping="AC 1 serves F1.9. AC 2 serves F2.1."))
    assert ids(result) == [("story-criterion-unknown-parent", 20, "AC 1"), ("story-criterion-unknown-parent", 20, "AC 2")]


@pytest.mark.parametrize("group", ["", "Feature group: #99\n", "Feature group: #5\n"])
def test_story_feature_missing_or_wrong(mod, group):
    other = issue(mod, 5, "no parent line", "type:feature")
    result = check(mod, feature(mod), other, story(mod, group=group))
    assert ids(result) == [("issue-feature-missing", 20, None)]


def test_duplicate_story_criterion(mod):
    result = check(mod, feature(mod), story(mod, ac=["- **AC 1** a", "- **AC 1** b"], mapping="AC 1 serves F1.1"))
    assert ids(result) == [("criterion-duplicate", 20, "AC 1")]


def test_ac_id_forms_and_mapping_forms(mod):
    feat = feature(mod, criteria=[f"- **F1.{n}** (serves E1, E2) — x" for n in range(1, 6)])
    ac = ["- [ ] **AC 3 — named.** text", "- positional second", "- **AC 7**: seventh", "- fourth"]
    mapping = ("- AC 3 serves F1.1, F1.2 and F1.3 (partly) [see x].\n- AC 2 serves F1.4. AC 7 serves F1.5\n"
               "- AC 4 serves F1.1 and F1.2\n\nNot in this story:\n\n- AC 9 serves F1.4")
    result = check(mod, feat, story(mod, ac=ac, mapping=mapping))
    assert result.findings == []
    assert mod.story_mapping(story(mod, mapping=mapping).body)["AC 3"] == ["F1.1", "F1.2", "F1.3"]
    assert "AC 9" not in mod.story_mapping(story(mod, mapping=mapping).body)
    assert [c.id for c in mod.story_criteria(story(mod, ac=ac).body)] == ["AC 3", "AC 2", "AC 7", "AC 4"]


def test_which_issues_count(mod):
    foreign = issue(mod, 30, "Parent epic: #99\n## Acceptance Criteria\n\n- x\n", "type:story")
    dropped = story(mod, 31, mapping="none", state="CLOSED", reason="NOT_PLANNED")
    done = story(mod, 32, mapping="none", state="CLOSED", reason="COMPLETED")
    draft = issue(mod, 33, f"Parent epic: #{EPIC}\n## Goal\n\ntext\n", "type:task")
    result = check(mod, feature(mod), foreign, dropped, done, draft)
    assert {f.issue for f in result.findings} == {32}
    assert result.skipped == [(33, "no acceptance criteria")]
    assert "skip: #33 - no acceptance criteria" in mod.render_text(EPIC, result)


class Fakes:
    def __init__(self, mod, **over):
        self.refs = []
        self.items = over.get("items", [feature(mod), story(mod)])
        self.epic = over.get("epic", issue(mod, EPIC, "", "type:epic"))
        self.spec_error = over.get("spec_error")
        self.list_error = over.get("list_error")
        self.epic_error = over.get("epic_error")
        self.mod = mod

    def issue_reader(self, repo, number):
        if self.epic_error:
            raise self.mod.ReadError(self.epic_error)
        return self.epic

    def spec_reader(self, repo, epic, ref):
        self.refs.append(ref)
        if self.spec_error:
            raise self.mod.ReadError(self.spec_error)
        return SPEC_PATH, SPEC, ref or "main"

    def list_reader(self, repo, limit):
        if self.list_error:
            raise self.mod.ReadError(self.list_error)
        return self.items

    def kw(self):
        return dict(issue_reader=self.issue_reader, spec_reader=self.spec_reader, list_reader=self.list_reader)


def run_main(mod, fakes, *argv):
    return mod.main(["--epic", str(EPIC), "--repo", REPO, *argv], **fakes.kw())


def test_main_text_and_json_pass(mod, capsys):
    fakes = Fakes(mod)
    assert run_main(mod, fakes) == 0
    assert capsys.readouterr().out.startswith("#10: pass - 0 findings\n")
    assert fakes.refs == [None]
    assert run_main(mod, fakes, "--ref", "abc123") == 0
    assert fakes.refs == [None, "abc123"]


def test_main_json_for_failing_epic(mod, capsys):
    fakes = Fakes(mod, items=[feature(mod, criteria=["- **F1.1** (serves E1) — a"]), story(mod, ac=["- x"], mapping="")])
    assert run_main(mod, fakes, "--json", "--ref", "abc") == 1
    data = json.loads(capsys.readouterr().out)
    assert set(data) == {"epic", "repo", "spec", "verdict", "exit_code", "coverage", "findings", "skipped", "error"}
    assert (data["epic"], data["repo"], data["verdict"], data["exit_code"], data["error"]) == (EPIC, REPO, "fail", 1, None)
    assert data["spec"] == {"path": SPEC_PATH, "ref": "abc"}
    assert data["coverage"][0] == {"epic_criterion": "E1", "features": [{"criterion": "F1.1", "issue": 11}],
                                   "table_trace": None}
    assert data["coverage"][1] == {"epic_criterion": "E2", "features": [], "table_trace": None}
    assert {"id": "epic-criterion-uncovered", "issue": None, "criterion": "E2",
            "detail": "no Feature criterion serves it"} in data["findings"]
    assert data["skipped"] == []


def test_main_text_failure_lines(mod, capsys):
    fakes = Fakes(mod, items=[feature(mod, criteria=["- **F1.1** (serves E1) — a"])])
    assert run_main(mod, fakes) == 1
    out = capsys.readouterr().out.splitlines()
    assert out[0] == "#10: fail - 1 findings"
    assert "epic-criterion-uncovered: - E2 - no Feature criterion serves it" in out


@pytest.mark.parametrize("over", [
    dict(epic_error="issue #10: not found"),
    dict(epic=None),
    dict(spec_error="spec for #10: expected exactly one specs/10-* folder, found none"),
    dict(spec_error="specs/10-epic/spec.md at main: HTTP 404"),
    dict(list_error="issue list: HTTP 500"),
    dict(list_error="issue list: payload could not be parsed (x)"),
    dict(items="many"),
])
@pytest.mark.parametrize("as_json", [False, True])
def test_read_failures_exit_two(mod, capsys, over, as_json):
    if "epic" in over:
        over["epic"] = None
    fakes = Fakes(mod, **{k: v for k, v in over.items() if k not in ("epic", "items")})
    if "epic" in over:
        fakes.epic = issue(mod, EPIC, "", "type:story")
    if "items" in over:
        fakes.items = [feature(mod, n + 100) for n in range(mod.ISSUE_LIMIT)]
    assert run_main(mod, fakes, *(["--json"] if as_json else [])) == 2
    captured = capsys.readouterr()
    assert "pass" not in captured.out
    assert len(captured.err.strip().splitlines()) == 1
    if as_json:
        data = json.loads(captured.out)
        assert (data["verdict"], data["exit_code"]) == ("unreadable", 2)
        assert data["error"] and data["spec"] is None
    else:
        assert captured.out.startswith("#10: unreadable - ")


@pytest.mark.parametrize("argv", [[], ["--epic", "0"], ["--epic", "x"], ["--epic", "1", "--repo", "bad"],
                                  ["--epic", "1", "--ref", "-x"]])
def test_invalid_arguments_exit_two(mod, capsys, argv):
    with pytest.raises(SystemExit) as stop:
        mod.main(argv)
    assert stop.value.code == 2
    assert "pass" not in capsys.readouterr().out


def test_missing_repo_exits_two(mod, monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    assert mod.main(["--epic", "10"]) == 2
    assert "pass" not in capsys.readouterr().out


def test_read_spec_requires_exactly_one_folder(mod, monkeypatch):
    def fake(listing):
        def gh(args, what):
            return json.dumps(listing) if "contents/specs?ref=main" in args[-1] else "spec text"
        return gh

    for listing in ([], [{"name": "10-a", "type": "dir"}, {"name": "10-b", "type": "dir"}], [{"name": "100-a", "type": "dir"}]):
        monkeypatch.setattr(mod, "_gh", fake(listing))
        with pytest.raises(mod.ReadError):
            mod.read_spec(REPO, 10, "main")
    monkeypatch.setattr(mod, "_gh", fake([{"name": "10-a", "type": "dir"}, {"name": "11-b", "type": "dir"}]))
    assert mod.read_spec(REPO, 10, "main") == ("specs/10-a/spec.md", "spec text", "main")


def test_issue_list_reads_closed_date(mod, monkeypatch):
    calls = []

    def gh(args, what):
        calls.append(args)
        return json.dumps([{"number": 5, "title": "t", "body": "", "labels": [], "state": "CLOSED",
                            "stateReason": "COMPLETED", "closedAt": "2026-09-15T10:00:00Z"}])

    monkeypatch.setattr(mod, "_gh", gh)
    assert mod.read_issue_list(REPO, 50)[0].closed_at == "2026-09-15T10:00:00Z"
    assert "closedAt" in calls[0][calls[0].index("--json") + 1].split(",")


# --- ADR-018: closed work before 2026-10-01 (#615) ------------------------------------

EARLY_FEATURE = "2026-09-15T10:00:00Z"
EARLY_STORY = "2026-09-20T10:00:00Z"


def pre_adr009_feature(mod, number=12, **kw):
    """A Feature closed before the cut-off, shaped like #160's: no prefix line, no criterion ids."""
    body = f"Parent epic: #{EPIC}\n\n## Success Criteria\n\n- [x] the work is done\n"
    kw.setdefault("state", "CLOSED")
    kw.setdefault("reason", "COMPLETED")
    kw.setdefault("closed_at", EARLY_FEATURE)
    return issue(mod, number, body, "type:feature", **kw)


def pre_adr009_story(mod, number=21, **kw):
    kw.setdefault("state", "CLOSED")
    kw.setdefault("reason", "COMPLETED")
    kw.setdefault("closed_at", EARLY_STORY)
    return story(mod, number, group="Feature group: #12\n", mapping="no mapping lines", **kw)


def test_ac1_closed_before_cutoff_gives_no_finding(mod, capsys):
    items = [feature(mod), story(mod), pre_adr009_feature(mod), pre_adr009_story(mod)]
    result = check(mod, *items)
    assert result.findings == []
    assert result.skipped == [(12, "closed before 2026-10-01 (2026-09-15T10:00:00Z)"),
                              (21, "closed before 2026-10-01 (2026-09-20T10:00:00Z)")]
    lines = mod.render_text(EPIC, result)
    assert "skip: #12 - closed before 2026-10-01 (2026-09-15T10:00:00Z)" in lines
    assert "skip: #21 - closed before 2026-10-01 (2026-09-20T10:00:00Z)" in lines

    assert run_main(mod, Fakes(mod, items=items), "--json") == 0
    data = json.loads(capsys.readouterr().out)
    assert {"issue": 12, "reason": "closed before 2026-10-01 (2026-09-15T10:00:00Z)"} in data["skipped"]
    assert {"issue": 21, "reason": "closed before 2026-10-01 (2026-09-20T10:00:00Z)"} in data["skipped"]


def test_ac1_skipped_feature_adds_no_prefix_and_no_criterion(mod):
    early = feature(mod, 12, prefix="F1", criteria=["- **F1.7** (serves E2) — old"],
                    state="CLOSED", reason="COMPLETED", closed_at=EARLY_FEATURE)
    result = check(mod, feature(mod, criteria=["- **F1.1** (serves E1) — a"]), early)
    assert ids(result) == [("epic-criterion-uncovered", None, "E2")]
    assert result.coverage == [("E1", [("F1.1", 11)]), ("E2", [])]


@pytest.mark.parametrize("closed_at,skipped", [
    ("2026-09-30T23:59:59Z", True),
    ("2026-10-01T00:00:00Z", False),
    ("2026-09-30T23:59:59.5+00:00", True),
])
def test_ac2_cutoff_boundary(mod, closed_at, skipped):
    early = story(mod, 21, mapping="none", state="CLOSED", reason="COMPLETED", closed_at=closed_at)
    result = check(mod, feature(mod), early)
    assert ((21, f"closed before 2026-10-01 ({closed_at})") in result.skipped) is skipped
    assert (("story-criterion-no-parent", 21, "AC 1") in ids(result)) is not skipped


def test_ac2_open_issue_is_never_skipped(mod):
    reopened = story(mod, 21, mapping="none", state="OPEN", closed_at="2026-09-01T00:00:00Z")
    stale = feature(mod, 13, prefix=None, criteria=["- **F9.1** (serves E1) — x"], closed_at="2026-09-01T00:00:00Z")
    result = check(mod, feature(mod), reopened, stale)
    assert result.skipped == []
    assert ("story-criterion-no-parent", 21, "AC 1") in ids(result)
    assert ("feature-prefix-missing", 13, None) in ids(result)


def test_ac2_not_planned_is_left_out_without_closed_date(mod):
    dropped = pre_adr009_story(mod, 21, reason="NOT_PLANNED", closed_at="")
    result = check(mod, feature(mod), story(mod), dropped)
    assert result.findings == [] and result.skipped == []


@pytest.mark.parametrize("mapping,expected", [
    ("nothing here", ("story-criterion-no-parent", 22, "AC 1")),
    ("AC 1 serves F1.1. AC 2 serves F1.2.", ("story-criterion-unknown-parent", 22, "AC 1")),
])
def test_ac2_story_under_skipped_feature(mod, mapping, expected):
    later = story(mod, 22, group="Feature group: #12\n", mapping=mapping, state="CLOSED", reason="COMPLETED")
    result = check(mod, feature(mod), pre_adr009_feature(mod), later)
    assert expected in ids(result)
    assert all(f.id != "issue-feature-missing" for f in result.findings)


@pytest.mark.parametrize("closed_at", ["", "   ", "2026-09-15", "yesterday", "2026-09-15T10:00:00+02:00",
                                       "2026-13-01T00:00:00Z", "2026-09-15 10:00:00Z"])
@pytest.mark.parametrize("as_json", [False, True])
def test_ac3_unreadable_closed_date_exits_two(mod, capsys, closed_at, as_json):
    items = [feature(mod), story(mod), pre_adr009_story(mod, 21, closed_at=closed_at)]
    with pytest.raises(mod.ReadError):
        check(mod, *items)
    assert run_main(mod, Fakes(mod, items=items), *(["--json"] if as_json else [])) == 2
    out = capsys.readouterr().out
    if as_json:
        data = json.loads(out)
        assert (data["verdict"], data["exit_code"]) == ("unreadable", 2)
        assert data["error"] == "issue #21: closed date could not be read"
        assert data["skipped"] == []
    else:
        assert out.splitlines() == ["#10: unreadable - issue #21: closed date could not be read"]


TABLE = """## Success Criteria

| Epic criterion | Delivered by | Remaining in |
|---|---|---|
| E1 — first | #30 | — |
| E2 — second | {cell} | — |
"""


def traced_check(mod, cell, *extra, body=None):
    """E1 covered by #11's F1.1; E2 left for the table. #12 is a Feature skipped by the cut-off."""
    items = [feature(mod, criteria=["- **F1.1** (serves E1) — a"]), pre_adr009_feature(mod), *extra]
    return mod.check_epic(EPIC, SPEC_PATH, "main", SPEC, items, TABLE.format(cell=cell) if body is None else body)


def test_ac4_row_with_only_skipped_children_is_traced(mod, capsys):
    result = traced_check(mod, "#12")
    assert result.findings == []
    assert result.traces == {"E2": [(12, "closed")]}
    assert "E2: traced by the coverage table of #10: #12 (closed)" in mod.render_text(EPIC, result)


def test_ac4_row_mixing_skipped_and_later_closed(mod):
    later = feature(mod, 13, prefix="F2", criteria=["- **F2.1** (serves E1) — x"], state="CLOSED", reason="COMPLETED")
    result = traced_check(mod, "#13, #12 (#13), PR #50 (quick fix for #12), pr #51", later)
    assert result.findings == []
    assert result.traces == {"E2": [(13, "closed"), (12, "closed")]}
    assert "E2: traced by the coverage table of #10: #13 (closed), #12 (closed)" in mod.render_text(EPIC, result)


def test_ac4_json_table_trace(mod, capsys):
    items = [feature(mod, criteria=["- **F1.1** (serves E1) — a"]), pre_adr009_feature(mod)]
    fakes = Fakes(mod, items=items, epic=issue(mod, EPIC, TABLE.format(cell="#12"), "type:epic"))
    assert run_main(mod, fakes, "--json") == 0
    data = json.loads(capsys.readouterr().out)
    assert data["coverage"] == [
        {"epic_criterion": "E1", "features": [{"criterion": "F1.1", "issue": 11}], "table_trace": None},
        {"epic_criterion": "E2", "features": [], "table_trace": [{"issue": 12, "state": "closed"}]},
    ]
    assert run_main(mod, fakes) == 0
    assert "E2: traced by the coverage table of #10: #12 (closed)" in capsys.readouterr().out.splitlines()


def test_ac5_open_child_and_non_child_in_traced_row(mod, capsys):
    open_child = story(mod, 31)
    foreign = issue(mod, 32, "Parent epic: #99\n", "type:feature", state="CLOSED", reason="COMPLETED")
    dropped = feature(mod, 33, prefix="F3", criteria=[], state="CLOSED", reason="NOT_PLANNED")
    result = traced_check(mod, "#12, #31, #32, #33, #77, #10", open_child, foreign, dropped)
    assert [f for f in ids(result) if f[0].startswith("coverage-table")] == [
        ("coverage-table-issue-open", 31, "E2"),
        ("coverage-table-issue-not-child", 32, "E2"),
        ("coverage-table-issue-not-child", 33, "E2"),
        ("coverage-table-issue-not-child", 77, "E2"),
        ("coverage-table-issue-not-child", 10, "E2"),
    ]
    assert result.traces["E2"] == [(12, "closed"), (31, "open"), (32, "not a child"), (33, "not a child"),
                                   (77, "not a child"), (10, "not a child")]
    lines = mod.render_text(EPIC, result)
    assert ("E2: traced by the coverage table of #10: #12 (closed), #31 (open), #32 (not a child), "
            "#33 (not a child), #77 (not a child), #10 (not a child)") in lines
    assert any(line.startswith("coverage-table-issue-open: #31 E2 - ") for line in lines)
    assert any(line.startswith("coverage-table-issue-not-child: #77 E2 - ") for line in lines)

    items = [feature(mod, criteria=["- **F1.1** (serves E1) — a"]), pre_adr009_feature(mod), open_child]
    fakes = Fakes(mod, items=items, epic=issue(mod, EPIC, TABLE.format(cell="#12, #31"), "type:epic"))
    assert run_main(mod, fakes) == 1


@pytest.mark.parametrize("body", [
    TABLE.format(cell="#13, PR #12"),                                   # row names no skipped issue
    TABLE.replace("| E2 — second | {cell} | — |\n", ""),                # no row for E2
    "## Success Criteria\n\nno table\n",                                # no table
    "",                                                                 # empty body
    "```\n" + TABLE.format(cell="#12") + "```\n",                       # table in a code fence
    TABLE.format(cell="#12").replace("Delivered by", "Shipped in"),     # no Delivered by column
    TABLE.format(cell="#12").replace("Epic criterion", "Criterion"),    # header's first cell differs
    TABLE.format(cell="#12").replace("| E2 — second", "| E20 — other"),  # E2 must not match E20
], ids=["no-skipped-issue", "no-row", "no-table", "empty-body", "fenced", "no-delivered-by", "other-header", "e20"])
def test_ac5_untraced_epic_criterion_stays_uncovered(mod, body):
    later = feature(mod, 13, prefix="F2", criteria=["- **F2.1** (serves E1) — x"], state="CLOSED", reason="COMPLETED")
    result = traced_check(mod, None, later, body=body)
    assert ids(result) == [("epic-criterion-uncovered", None, "E2")]
    assert result.traces == {}
    assert "E2: not covered" in mod.render_text(EPIC, result)


def test_ac5_feature_covered_criterion_row_is_not_read(mod):
    open_child = story(mod, 31, mapping="AC 1 serves F1.1. AC 2 serves F1.1.")
    # E1's row names an open child and a non-child; E1 is covered by F1.1, so neither gives a finding.
    body = TABLE.format(cell="#12").replace("| E1 — first | #30 |", "| E1 — first | #12, #31, #77 |")
    result = traced_check(mod, None, open_child, body=body)
    assert result.findings == []
    assert "E1" not in result.traces
    assert "E1: covered by F1.1 (#11)" in mod.render_text(EPIC, result)


def test_ac4_first_matching_table_and_row(mod):
    other = "| Epic criterion | Notes |\n|---|---|\n| E2 — x | #31 |\n\n"
    body = other + TABLE.format(cell="#12") + "\n| Epic criterion | Delivered by |\n|---|---|\n| E2 | #77 |\n"
    body = body.replace("| E2 — second | #12 | — |", "| E2 — second | #12 | — |\n| E2 — again | #77 | — |")
    assert mod.coverage_table_issues(body, "E2") == [12]
    assert mod.coverage_table_issues(body, "E1") == [30]
    assert mod.coverage_table_issues(body, "E3") is None
    assert mod.coverage_table_issues("| Epic criterion | Delivered by |\n|---|---|\n| E10 | #5 |\n| E1 | #6 |", "E1") == [6]
    assert mod.coverage_table_issues("| Epic criterion | Delivered by |\n|---|---|\n| E1 | #6, #6 (#7) |", "E1") == [6, 7]


def test_ac7_working_rule_docs_describe_the_cutoff_and_the_table_trace(mod):
    pipeline = (ROOT / "docs" / "REFINEMENT-PIPELINE.md").read_text(encoding="utf-8")
    paragraph = next(line for line in pipeline.splitlines() if line.startswith("`scripts/criteria-check --epic <n>"))
    for needle in ("Issues closed before 2026-10-01 are skipped (ADR-018)",
                   "`skip: #<n> - closed before 2026-10-01 (<closedAt>)`",
                   "`E<n>: traced by the coverage table of #<epic>: …`",
                   "`coverage-table-issue-open`", "`coverage-table-issue-not-child`",
                   "a closed child issue's closed date cannot be read"):
        assert needle in paragraph, needle
    readme = (ROOT / "specs" / "README.md").read_text(encoding="utf-8")
    assert ("Issues closed before 2026-10-01 are skipped, and the Epic body's coverage table traces an Epic "
            "criterion that only those issues delivered (ADR-018).") in readme
    assert mod.CUTOFF.isoformat() == "2026-10-01T00:00:00+00:00"
