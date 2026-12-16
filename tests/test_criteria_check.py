"""Tests of scripts/criteria-check: an Epic's or Feature's criteria are covered by its children."""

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


LATER = "2026-11-20T10:00:00Z"  # created after the ADR-019 cut-off: checked in full


def issue(mod, number, body, *labels, state="OPEN", reason="", created_at=LATER):
    return mod.Issue(number, f"t{number}", body, tuple(labels), state, reason, created_at)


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
        self.spec = over.get("spec", SPEC)
        self.mod = mod

    def issue_reader(self, repo, number):
        if self.epic_error:
            raise self.mod.ReadError(self.epic_error)
        return self.epic

    def spec_reader(self, repo, epic, ref):
        self.refs.append(ref)
        if self.spec_error:
            raise self.mod.ReadError(self.spec_error)
        return SPEC_PATH, self.spec, ref or "main"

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
                                   "table_trace": None, "po_check": False}
    assert data["coverage"][1] == {"epic_criterion": "E2", "features": [], "table_trace": None, "po_check": False}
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


def test_issue_list_reads_creation_date(mod, monkeypatch):
    calls = []

    def gh(args, what):
        calls.append(args)
        return json.dumps([{"number": 5, "title": "t", "body": "", "labels": [], "state": "CLOSED",
                            "stateReason": "COMPLETED", "createdAt": "2026-10-02T09:00:00Z"}])

    monkeypatch.setattr(mod, "_gh", gh)
    assert mod.read_issue_list(REPO, 50)[0].created_at == "2026-10-02T09:00:00Z"
    fields = calls[0][calls[0].index("--json") + 1].split(",")
    assert "createdAt" in fields and "closedAt" not in fields


# --- ADR-019: closed work created before 2026-11-07 with no criterion ids (#759) ----------

EARLY_FEATURE = "2026-10-15T10:00:00Z"
EARLY_STORY = "2026-10-20T10:00:00Z"
SKIP_FEATURE = "created before 2026-11-07 (2026-10-15T10:00:00Z), no criterion ids"
SKIP_STORY = "created before 2026-11-07 (2026-10-20T10:00:00Z), no criterion ids"


def pre_adr009_feature(mod, number=12, **kw):
    """A closed Feature created before the cut-off, shaped like #160's: no prefix line, no criterion ids."""
    body = f"Parent epic: #{EPIC}\n\n## Success Criteria\n\n- [x] the work is done\n"
    kw.setdefault("state", "CLOSED")
    kw.setdefault("reason", "COMPLETED")
    kw.setdefault("created_at", EARLY_FEATURE)
    return issue(mod, number, body, "type:feature", **kw)


def pre_adr009_story(mod, number=21, **kw):
    kw.setdefault("state", "CLOSED")
    kw.setdefault("reason", "COMPLETED")
    kw.setdefault("created_at", EARLY_STORY)
    kw.setdefault("mapping", "no mapping lines")
    kw.setdefault("group", "Feature group: #12\n")
    return story(mod, number, **kw)


def raw_issue(mod, number, body, label, created_at, closed_at="2026-10-31T12:00:00Z"):
    """An issue parsed from an issue-list payload, as `gh issue list --json` returns it."""
    return mod._parse_issue({"number": number, "title": f"t{number}", "body": body, "labels": [{"name": label}],
                             "state": "CLOSED", "stateReason": "COMPLETED",
                             "createdAt": created_at, "closedAt": closed_at})


def test_ac1_regression_160_closed_after_october_without_ids_is_skipped(mod):
    """#160's case: closed 2026-10-31, created before 2026-11-07, no ids. Before #759: findings."""
    old_feature = raw_issue(mod, 12, f"Parent epic: #{EPIC}\n\n## Success Criteria\n\n- [x] done\n",
                            "type:feature", "2026-10-02T09:00:00Z")
    old_story = raw_issue(mod, 21, story(mod, 21, group="Feature group: #12\n", mapping="see the Feature").body,
                          "type:story", "2026-10-03T09:00:00Z")
    result = check(mod, feature(mod), story(mod), old_feature, old_story)
    assert ("feature-prefix-missing", 12, None) not in ids(result)
    assert result.findings == []
    assert result.skipped == [(12, "created before 2026-11-07 (2026-10-02T09:00:00Z), no criterion ids"),
                              (21, "created before 2026-11-07 (2026-10-03T09:00:00Z), no criterion ids")]


def test_ac1_skipped_issues_in_text_and_json(mod, capsys):
    items = [feature(mod), story(mod), pre_adr009_feature(mod), pre_adr009_story(mod)]
    result = check(mod, *items)
    assert result.findings == []
    assert result.skipped == [(12, SKIP_FEATURE), (21, SKIP_STORY)]
    lines = mod.render_text(EPIC, result)
    assert f"skip: #12 - {SKIP_FEATURE}" in lines
    assert f"skip: #21 - {SKIP_STORY}" in lines

    assert run_main(mod, Fakes(mod, items=items), "--json") == 0
    data = json.loads(capsys.readouterr().out)
    assert {"issue": 12, "reason": SKIP_FEATURE} in data["skipped"]
    assert {"issue": 21, "reason": SKIP_STORY} in data["skipped"]


def test_ac1_skipped_feature_adds_no_prefix_and_no_criterion(mod):
    early = feature(mod, 12, prefix=None, criteria=["- **F1.7** (serves E2) — old"],
                    state="CLOSED", reason="COMPLETED", created_at=EARLY_FEATURE)
    result = check(mod, feature(mod, criteria=["- **F1.1** (serves E1) — a"]), early)
    assert ids(result) == [("epic-criterion-uncovered", None, "E2")]
    assert result.coverage == [("E1", [("F1.1", 11)]), ("E2", [])]
    assert result.skipped == [(12, SKIP_FEATURE)]


@pytest.mark.parametrize("created_at,skipped", [
    ("2026-11-06T23:59:59Z", True),
    ("2026-11-07T00:00:00Z", False),
    ("2026-11-06T23:59:59.5+00:00", True),
    ("2026-11-07T00:00:00.000+00:00", False),
])
def test_ac2_creation_cutoff_boundary(mod, created_at, skipped):
    early = story(mod, 21, mapping="none", state="CLOSED", reason="COMPLETED", created_at=created_at)
    result = check(mod, feature(mod), early)
    assert ((21, f"created before 2026-11-07 ({created_at}), no criterion ids") in result.skipped) is skipped
    assert (("story-criterion-no-parent", 21, "AC 1") in ids(result)) is not skipped


def test_ac2_open_issue_is_never_skipped(mod):
    reopened = story(mod, 21, mapping="none", state="OPEN", created_at="2026-09-01T00:00:00Z")
    stale = feature(mod, 13, prefix=None, criteria=["- **F9.1** (serves E1) — x"], created_at="")
    result = check(mod, feature(mod), reopened, stale)
    assert result.skipped == []
    assert ("story-criterion-no-parent", 21, "AC 1") in ids(result)
    assert ("feature-prefix-missing", 13, None) in ids(result)


def test_ac2_closed_issue_with_ids_is_checked_in_full_whatever_its_closed_date(mod):
    """The closed date no longer decides a skip: ids carried before 2026-10-01 are still checked."""
    old_feature = raw_issue(mod, 13, f"Parent epic: #{EPIC}\nCriterion prefix: F2\n\n## Success Criteria\n\n"
                                     "- **F2.1** — no parent\n", "type:feature", "2026-09-01T09:00:00Z",
                            closed_at="2026-09-15T10:00:00Z")
    old_story = raw_issue(mod, 21, story(mod, 21, mapping="AC 1 serves F1.1.").body, "type:story",
                          "2026-09-02T09:00:00Z", closed_at="2026-09-20T10:00:00Z")
    result = check(mod, feature(mod), old_feature, old_story)
    assert result.skipped == []
    assert ("feature-criterion-no-parent", 13, "F2.1") in ids(result)
    assert ("story-criterion-no-parent", 21, "AC 2") in ids(result)


@pytest.mark.parametrize("mapping,carries", [
    ("Each criterion serves F308.1.", False),        # wording the check does not read (#314, #322)
    ("AC 1 serves E1.", False),                      # an Epic parent is not a Feature criterion id
    ("none\n\nNot in this story:\n\n- AC 1 serves F1.1", False),  # text after `Not in this story:` is dropped
    ("AC 1 serves F1.1.", True),                     # one `AC <n> serves F<k>.<m>` phrase is enough
], ids=["each-criterion", "epic-parent", "not-in-this-story", "one-phrase"])
def test_ac2_story_ids_follow_the_mapping_parser(mod, mapping, carries):
    early = pre_adr009_story(mod, 21, mapping=mapping, group="Feature group: #11\n")
    assert mod.carries_criterion_ids(early) is carries
    result = check(mod, feature(mod), early)
    assert ((21, SKIP_STORY) in result.skipped) is not carries


def test_ac2_feature_ids_follow_the_prefix_line(mod):
    with_prefix = feature(mod, 13, prefix="F2", criteria=["- **F2.1** (serves E1) — x"],
                          state="CLOSED", reason="COMPLETED", created_at=EARLY_FEATURE)
    assert mod.carries_criterion_ids(with_prefix) is True
    assert mod.carries_criterion_ids(pre_adr009_feature(mod)) is False
    result = check(mod, feature(mod), with_prefix)
    assert result.skipped == [] and result.findings == []
    assert ("F2.1", 13) in dict(result.coverage)["E1"]


def test_decision_a_skipped_feature_ids_stay_known_parents(mod):
    """#759 Decision A, #337's shape: an old story with ids names an id its skipped Feature lists."""
    old_feature = raw_issue(mod, 12, f"Parent epic: #{EPIC}\n\n## Success Criteria\n\n"
                                     "- [ ] **F308.8** (E6, E1) — proof run\n- [x] the work is done\n",
                            "type:feature", "2026-10-01T21:19:18Z")
    old_story = raw_issue(mod, 21, story(mod, 21, group="Feature group: #12\n",
                                         mapping="AC 1 serves F308.8. AC 2 serves F308.9.").body,
                          "type:story", "2026-10-14T08:38:56Z")
    assert mod.success_criteria_ids(old_feature.body) == {"F308.8"}
    result = check(mod, feature(mod), old_feature, old_story)
    assert result.skipped == [(12, "created before 2026-11-07 (2026-10-01T21:19:18Z), no criterion ids")]
    # F308.8 is known; F308.9 is not a criterion of #12, so AC 2 is still a finding.
    assert ids(result) == [("story-criterion-unknown-parent", 21, "AC 2")]
    # A skipped Feature's ids serve no Epic criterion.
    assert result.coverage == [("E1", [("F1.1", 11), ("F1.2", 11)]), ("E2", [("F1.2", 11)])]


def test_ac2_not_planned_is_left_out_without_creation_date(mod):
    dropped = pre_adr009_story(mod, 21, reason="NOT_PLANNED", created_at="")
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


@pytest.mark.parametrize("created_at", ["", "   ", "2026-10-15", "yesterday", "2026-10-15T10:00:00+02:00",
                                        "2026-13-01T00:00:00Z", "2026-10-15 10:00:00Z"])
@pytest.mark.parametrize("as_json", [False, True])
def test_ac3_unreadable_creation_date_exits_two(mod, capsys, created_at, as_json):
    items = [feature(mod), story(mod), pre_adr009_story(mod, 21, created_at=created_at)]
    message = f"issue #21: creation date could not be read ({created_at!r})"
    with pytest.raises(mod.ReadError, match=r"^issue #21: creation date could not be read"):
        check(mod, *items)
    assert run_main(mod, Fakes(mod, items=items), *(["--json"] if as_json else [])) == 2
    out = capsys.readouterr().out
    if as_json:
        data = json.loads(out)
        assert (data["verdict"], data["exit_code"]) == ("unreadable", 2)
        assert data["error"] == message
        assert data["skipped"] == []
    else:
        assert out.splitlines() == [f"#10: unreadable - {message}"]


def test_ac3_docstring_names_the_creation_date(mod):
    assert "a closed child issue's creation date\n     cannot be read" in (mod.__doc__ + mod._DOC_REST)
    assert "closed date" not in (mod.__doc__ + mod._DOC_REST)


TABLE = """## Success Criteria

| Epic criterion | Delivered by | Remaining in |
|---|---|---|
| E1 — first | #30 | — |
| E2 — second | {cell} | — |
"""


def traced_check(mod, cell, *extra, body=None):
    """E1 covered by #11's F1.1; E2 left for the table. #12 is a Feature skipped by ADR-019."""
    items = [feature(mod, criteria=["- **F1.1** (serves E1) — a"]), pre_adr009_feature(mod), *extra]
    return mod.check_epic(EPIC, SPEC_PATH, "main", SPEC, items, TABLE.format(cell=cell) if body is None else body)


def test_ac4_row_with_only_skipped_children_is_traced(mod, capsys):
    result = traced_check(mod, "#12")
    assert result.findings == []
    assert result.traces == {"E2": [(12, "closed")]}
    assert "E2: traced by the coverage table of #10: #12 (closed)" in mod.render_text(EPIC, result)


def test_ac4_regression_160_e6_e7_row_of_issues_closed_after_october(mod):
    """#160's E6/E7: the row names only issues closed after 2026-10-01, created before 2026-11-07, no ids."""
    covered = feature(mod, criteria=["- **F1.1** (serves E1) — a"])
    old_feature = raw_issue(mod, 40, f"Parent epic: #{EPIC}\n\n## Success Criteria\n\n- [x] done\n",
                            "type:feature", "2026-10-05T09:00:00Z", closed_at="2026-10-31T12:00:00Z")
    old_story = raw_issue(mod, 41, story(mod, 41, group="Feature group: #40\n", mapping="see #40").body,
                          "type:story", "2026-10-06T09:00:00Z", closed_at="2026-11-03T12:00:00Z")
    body = TABLE.format(cell="#40, #41")
    result = mod.check_epic(EPIC, SPEC_PATH, "main", SPEC, [covered, old_feature, old_story], body)
    assert ("epic-criterion-uncovered", None, "E2") not in ids(result)
    assert result.findings == []
    assert result.traces == {"E2": [(40, "closed"), (41, "closed")]}
    assert "E2: traced by the coverage table of #10: #40 (closed), #41 (closed)" in mod.render_text(EPIC, result)


def test_ac4_row_naming_only_old_issues_with_ids_is_not_a_trace(mod):
    """An old closed issue that carries ids is checked in full, so it is not skipped and does not trace."""
    old_with_ids = feature(mod, 13, prefix="F2", criteria=["- **F2.1** (serves E1) — x"],
                           state="CLOSED", reason="COMPLETED", created_at=EARLY_FEATURE)
    result = traced_check(mod, "#13", old_with_ids)
    assert ids(result) == [("epic-criterion-uncovered", None, "E2")]
    assert result.traces == {}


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
        {"epic_criterion": "E1", "features": [{"criterion": "F1.1", "issue": 11}], "table_trace": None, "po_check": False},
        {"epic_criterion": "E2", "features": [], "table_trace": [{"issue": 12, "state": "closed"}],
         "po_check": False},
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


def test_ac5_working_rule_docs_describe_the_skip_rule_and_the_table_trace(mod):
    pipeline = (ROOT / "docs" / "REFINEMENT-PIPELINE.md").read_text(encoding="utf-8")
    paragraph = next(line for line in pipeline.splitlines() if line.startswith("`scripts/criteria-check --epic <n>"))
    assert "2026-10-01" not in paragraph
    for needle in ("Closed issues created before 2026-11-07 with no criterion ids are skipped (ADR-019)",
                   "`skip: #<n> - created before 2026-11-07 (<createdAt>), no criterion ids`",
                   "Open issues, newer issues and issues that carry criterion ids are checked in full.",
                   "The `**F<k>.<m>**` ids of a skipped Feature's Success Criteria stay known parents for its stories",
                   "`E<n>: traced by the coverage table of #<epic>: …`",
                   "`coverage-table-issue-open`", "`coverage-table-issue-not-child`",
                   "a closed child issue's creation date cannot be read"):
        assert needle in paragraph, needle
    readme = (ROOT / "specs" / "README.md").read_text(encoding="utf-8")
    coverage = next(line for line in readme.splitlines() if "`scripts/criteria-check --epic <n>`" in line)
    assert "2026-10-01" not in coverage
    assert ("Closed issues created before 2026-11-07 that carry no criterion ids are skipped (ADR-019), and the "
            "Epic body's coverage table traces an Epic criterion that only those issues delivered (ADR-018).") in coverage
    assert mod.CREATED_CUTOFF.isoformat() == "2026-11-07T00:00:00+00:00"
    assert not hasattr(mod, "CUTOFF") and not hasattr(mod, "closed_time")


# --- PO check (#954) -----------------------------------------------------------------

PO_LINE = "E2: PO check - no Feature criterion serves it; the PO verifies it at closure"


def po_spec(verified, third=False):
    extra = "- **E3:** Third.\n  - **Verified by:** evidence.\n" if third else ""
    return ("## Acceptance Criteria\n\n- **E1:** First.\n  - **Verified by:** evidence.\n"
            f"- **E2:** Second.\n{verified}{extra}")


def e1_only(mod):
    return [feature(mod, criteria=["- **F1.1** (serves E1) — a"]), story(mod, ac=["- **AC 1** a"], mapping="AC 1 serves F1.1")]


def test_po_verified_uncovered_criterion_is_a_po_check_not_a_finding(mod, capsys):
    spec = po_spec("  - **Verified by:** the PO's own check.\n")
    result = check(mod, *e1_only(mod), spec=spec)
    assert result.findings == []
    assert PO_LINE in mod.render_text(EPIC, result)
    assert run_main(mod, Fakes(mod, items=e1_only(mod), spec=spec), "--json") == 0
    data = json.loads(capsys.readouterr().out)
    assert (data["verdict"], data["exit_code"], data["findings"]) == ("pass", 0, [])
    assert [c["po_check"] for c in data["coverage"]] == [False, True]
    assert run_main(mod, Fakes(mod, items=e1_only(mod), spec=spec)) == 0
    assert PO_LINE in capsys.readouterr().out.splitlines()


@pytest.mark.parametrize("verified", [
    "  - **Verified by:** the Epic owner.\n",
    "  - **Verified by:** the opposite.\n",
    "  - **Verified by:** a test.\n",
    "",
])
def test_uncovered_criterion_not_verified_by_the_po_still_fails(mod, verified):
    result = check(mod, *e1_only(mod), spec=po_spec(verified))
    assert ids(result) == [("epic-criterion-uncovered", None, "E2")]
    assert "E2: not covered" in mod.render_text(EPIC, result)


def test_po_check_mixed_with_another_uncovered_criterion_still_fails(mod):
    spec = po_spec("  - **Verified by:** THE PO checks it.\n", third=True)
    result = check(mod, *e1_only(mod), spec=spec)
    assert ids(result) == [("epic-criterion-uncovered", None, "E3")]
    assert PO_LINE in mod.render_text(EPIC, result)


def test_covered_criterion_naming_the_po_is_reported_as_covered(mod):
    spec = "## Acceptance Criteria\n\n- **E1:** First.\n  - **Verified by:** the PO.\n"
    result = check(mod, *e1_only(mod), spec=spec)
    assert result.findings == []
    assert result.po_checks == set()
    assert "E1: covered by F1.1 (#11)" in mod.render_text(EPIC, result)


def test_traced_criterion_naming_the_po_is_reported_as_traced(mod):
    spec = po_spec("  - **Verified by:** the PO.\n")
    items = [feature(mod, criteria=["- **F1.1** (serves E1) — a"]), pre_adr009_feature(mod)]
    result = mod.check_epic(EPIC, SPEC_PATH, "main", spec, items, TABLE.format(cell="#12"))
    assert result.findings == []
    assert result.po_checks == set()
    assert "E2: traced by the coverage table of #10: #12 (closed)" in mod.render_text(EPIC, result)
