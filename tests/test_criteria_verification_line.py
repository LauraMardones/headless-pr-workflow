"""Tests of the `verification_line` check (#1192): the module and its use in scripts/spec-check and scripts/refine-check."""

from __future__ import annotations

import importlib.util
import json
import os
import runpy
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "src" / "headless_pr_workflow" / "criteria_verification_line.py"
REPO = "owner/repo"
START_TIME = "2027-01-02T10:00:00Z"
UNREADABLE = "BaselineUnreadable"


def load(name: str):
    loader = SourceFileLoader(name.replace("-", "_"), str(ROOT / "scripts" / name))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = loaded
    spec.loader.exec_module(loaded)
    return loaded


@pytest.fixture(scope="module")
def line():
    return runpy.run_path(str(MODULE))


def crit(idx: str, text: str = "outcome", verified: str | None = "an evidence plan") -> str:
    out = f"- **{idx}:** {text}"
    return out if verified is None else f"{out}\n  - **Verified by:**{(' ' + verified) if verified else ''}"


def never():
    raise AssertionError("the baseline must not be read")


# --- module ---------------------------------------------------------------------------

def test_criteria_keys_texts_and_lines(line):
    items = line["criteria"](
        "- **E15:** first\n  - **Verified by:** plan\n- **F8.8** (serves E15) second\n- [ ] **AC 1** (serves F8.8) third\n"
        "  - **Verified by:**   \n- plain item\n  continued\n")
    assert [(key, verified) for key, _, verified in items] == [
        ("E15", "plan"), ("F8.8", None), ("AC 1", ""), ("plain item continued", None)]
    assert items[0][1] == "**E15:** first"  # the verification line is not part of the text


def test_a_continued_verification_line_counts_and_a_fenced_one_does_not(line):
    items = line["criteria"]("- **E1:** a\n  - **Verified by:**\n    the plan on the next line\n- **E2:** b\n  ```\n  **Verified by:** x\n  ```")
    assert items[0][2] == "the plan on the next line"
    assert items[1][2] is None


def test_section_text_ignores_headings_in_fences(line):
    text = "## Goal\n\nx\n\n## Acceptance Criteria\n\n- a\n```\n## Not a heading\n```\n\n## Next\n\n- b"
    section = line["section_text"](text, ("Acceptance Criteria",))
    assert "- a" in section and "Not a heading" in section and "- b" not in section
    assert line["section_text"](text, ("Success Criteria",)) is None


@pytest.mark.parametrize("verified", [None, "", "   "])
def test_evaluate_fails_a_new_criterion_without_text(line, verified):
    status, detail = line["evaluate"](crit("E3", verified=verified), lambda: None)
    assert status == "fail" and detail.startswith("E3 has ") and "**Verified by:** line" in detail


def test_evaluate_passes_without_reading_the_baseline_when_every_criterion_has_a_line(line):
    assert line["evaluate"](crit("E1") + "\n" + crit("E2"), never) == ("pass", "2 criteria checked")


def test_evaluate_leaves_an_unchanged_criterion_alone_and_names_only_the_changed_one(line):
    before = crit("E1", verified=None) + "\n" + crit("E2", "old", None)
    after = crit("E1", verified=None) + "\n" + crit("E2", "new", None)
    status, detail = line["evaluate"](after, lambda: before)
    assert status == "fail" and detail.startswith("E2 has no") and "E1" not in detail
    assert line["evaluate"](after + "\n" + crit("E3"), lambda: after)[0] == "pass"


def test_an_unchanged_criterion_may_gain_a_line_and_whitespace_does_not_change_it(line):
    before = "- **E1:** some   text\n- plain\n  item"
    after = "- **E1:**  some text\n  - **Verified by:** x\n- plain item"
    assert line["evaluate"](after, lambda: before)[0] == "pass"


def test_an_edited_item_without_an_id_is_changed(line):
    status, detail = line["evaluate"]("- plain text edited", lambda: "- plain text")
    assert status == "fail" and "plain text edited" in detail


def test_evaluate_with_no_baseline_fails_every_criterion_and_unreadable_propagates(line):
    assert line["evaluate"](crit("E1", verified=None), lambda: None)[0] == "fail"

    def unreadable():
        raise line[UNREADABLE]("gone")
    with pytest.raises(line[UNREADABLE]):
        line["evaluate"](crit("E1", verified=None), unreadable)


def history(created, *edits):
    nodes = [{"editedAt": at, "diff": diff} for at, diff in edits]
    return json.dumps({"data": {"repository": {"issue": {"createdAt": created, "userContentEdits": {"nodes": nodes}}}}})


def test_body_at_picks_the_body_in_effect_at_the_start_time(line):
    past = history("2027-01-01T00:00:00Z", ("2027-01-03T00:00:00Z", "late"), ("2027-01-02T09:00:00Z", "mid"),
                   ("2027-01-01T00:00:00Z", "first"))
    assert line["body_at"](past, START_TIME, "current") == "mid"


def test_body_at_unedited_issue_is_its_current_body_and_a_newer_issue_has_none(line):
    assert line["body_at"](history("2027-01-01T00:00:00Z"), START_TIME, "current") == "current"
    assert line["body_at"](history("2027-01-03T00:00:00Z"), START_TIME, "current") is None


@pytest.mark.parametrize("raw", ["not json", "{}", history("bad")])
def test_body_at_unreadable_histories(line, raw):
    with pytest.raises(line[UNREADABLE]):
        line["body_at"](raw, START_TIME, "current")


def test_body_at_history_that_starts_after_the_start_time_is_unreadable(line):
    with pytest.raises(line[UNREADABLE], match="does not reach"):
        line["body_at"](history("2027-01-01T00:00:00Z", ("2027-01-03T00:00:00Z", "late")), START_TIME, "current")


def test_the_start_point_is_a_full_commit_id(line):
    assert len(line["CRITERIA_LINE_START"]) == 40 and int(line["CRITERIA_LINE_START"], 16) >= 0


# --- scripts/spec-check ----------------------------------------------------------------

SPEC = "specs/1-epic/spec.md"


def spec_text(*criteria: str) -> str:
    return "# Epic\n\n## Goal\n\nx\n\n## Acceptance Criteria\n\n" + "\n".join(criteria) + "\n\n## Open Questions\n\nNone.\n"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "template.md").write_text("## Goal\n\n## Acceptance Criteria\n\n## Open Questions\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def commit(repo, message="c") -> str:
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-q", "-m", message], cwd=repo, check=True)
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


def write_spec(repo, *criteria):
    (repo / SPEC).parent.mkdir(parents=True, exist_ok=True)
    (repo / SPEC).write_text(spec_text(*criteria), encoding="utf-8")


def spec_check(monkeypatch, capsys, start, *extra):
    mod = load("spec-check")
    monkeypatch.setattr(mod, "CRITERIA_LINE_START", start)
    code = mod.main([SPEC, "--template", "template.md", *extra])
    out = capsys.readouterr().out
    return code, {line.split(":", 1)[0]: line for line in out.splitlines()[1:]}, out


@pytest.mark.parametrize("verified, ok", [(None, False), ("", False), ("   ", False), ("a plan", True)])
def test_spec_check_a_new_criterion_needs_a_line_with_text(repo, monkeypatch, capsys, verified, ok):
    write_spec(repo, crit("E1"), crit("E2"))
    start = commit(repo)
    write_spec(repo, crit("E1"), crit("E2"), crit("E3", verified=verified))
    code, checks, out = spec_check(monkeypatch, capsys, start)
    if ok:
        assert code == 0 and checks["verification_line"] == "verification_line: pass - 3 criteria checked"
    else:
        assert code == 1 and checks["verification_line"].startswith("verification_line: fail - E3 has ")


def test_spec_check_unchanged_criterion_is_left_alone_and_a_changed_one_fails(repo, monkeypatch, capsys):
    write_spec(repo, crit("E1", verified=None), crit("E2", "old", None))
    start = commit(repo)
    write_spec(repo, crit("E1", verified=None), crit("E2", "changed", None))
    code, checks, _ = spec_check(monkeypatch, capsys, start)
    assert code == 1 and checks["verification_line"] == "verification_line: fail - E2 has no **Verified by:** line"
    write_spec(repo, crit("E1", verified=None), crit("E2", "old", None), crit("E3"))
    code, checks, _ = spec_check(monkeypatch, capsys, start)
    assert code == 0 and checks["verification_line"].startswith("verification_line: pass")


def test_spec_check_json_carries_the_check(repo, monkeypatch, capsys):
    write_spec(repo, crit("E1", verified=None))
    start = commit(repo)
    write_spec(repo, crit("E1", verified=None), crit("E2", verified=""))
    code, _, out = spec_check(monkeypatch, capsys, start, "--json")
    found = [c for c in json.loads(out)["checks"] if c["id"] == "verification_line"]
    assert code == 1 and found[0]["status"] == "fail" and "E2" in found[0]["detail"]


def test_spec_check_a_spec_absent_at_the_start_point_has_no_baseline(repo, monkeypatch, capsys):
    (repo / "other.txt").write_text("x", encoding="utf-8")
    start = commit(repo)
    write_spec(repo, crit("E1", verified=None))
    code, checks, _ = spec_check(monkeypatch, capsys, start)
    assert code == 1 and checks["verification_line"].startswith("verification_line: fail - E1 has no")


def test_spec_check_unknown_start_commit_exits_2_when_a_criterion_has_no_line(repo, monkeypatch, capsys):
    write_spec(repo, crit("E1", verified=None))
    commit(repo)
    code, _, out = spec_check(monkeypatch, capsys, "0" * 40)
    assert code == 2 and "not available locally" in out and "verification_line: pass" not in out


def test_spec_check_reads_no_baseline_when_every_criterion_has_a_line(repo, monkeypatch, capsys):
    write_spec(repo, crit("E1"))
    commit(repo)
    code, checks, _ = spec_check(monkeypatch, capsys, "0" * 40)
    assert code == 0 and checks["verification_line"].startswith("verification_line: pass")


def test_spec_check_outside_a_git_repository_is_unreadable_not_a_pass(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    (tmp_path / "template.md").write_text("## Acceptance Criteria\n", encoding="utf-8")
    write_spec(tmp_path, crit("E1", verified=None))
    code, _, out = spec_check(monkeypatch, capsys, "0" * 40)
    assert code == 2 and "verification_line: pass" not in out


# --- scripts/refine-check ---------------------------------------------------------------

LEVELS = {"feature": ("Feature: x", "Success Criteria"), "story": ("Story: x", "Acceptance Criteria"),
          "task": ("Task: x", "Acceptance Criteria"), "bug": ("Bug: x", "Acceptance Criteria")}


@pytest.fixture(scope="module")
def refine():
    return load("refine-check")


def issue_body(section: str, *criteria: str) -> str:
    return f"Parent epic: #10\n\n## Goal\n\nx\n\n## {section}\n\n" + "\n".join(criteria) + "\n\n## Open Questions\n\nNone.\n"


class FakeGh:
    """Answers the three reads of the check: the start commit time, and the edit history of the issue."""

    def __init__(self, edits=(), created="2027-01-01T00:00:00Z", fail=None):
        self.edits, self.created, self.fail, self.calls = edits, created, fail, []

    def __call__(self, args, what):
        self.calls.append(what)
        if self.fail:
            raise RuntimeError(self.fail)
        if what == "start commit time":
            return START_TIME + "\n"
        nodes = [{"editedAt": at, "diff": diff} for at, diff in self.edits]
        return json.dumps({"data": {"repository": {"issue": {"createdAt": self.created, "userContentEdits": {"nodes": nodes}}}}})


def run_line(mod, monkeypatch, kind, body, gh):
    def gh_or_read_error(args, what):
        try:
            return gh(args, what)
        except RuntimeError as error:
            raise mod.ReadError(f"{what}: {error}") from error
    monkeypatch.setattr(mod, "_gh", gh_or_read_error)
    issue = mod.Issue(5, LEVELS[kind][0], body, (f"type:{kind}",), "OPEN")
    return mod.verification_line_check(issue, REPO, kind, mod.read_body_at_start)


@pytest.mark.parametrize("kind", list(LEVELS))
@pytest.mark.parametrize("verified, ok", [(None, False), ("", False), ("  ", False), ("a plan", True)])
def test_refine_check_every_level_needs_a_line_with_text(refine, monkeypatch, kind, verified, ok):
    section = LEVELS[kind][1]
    before = issue_body(section, crit("AC 1", verified=None))
    gh = FakeGh(edits=[("2027-01-01T00:00:00Z", before)])
    check = run_line(refine, monkeypatch, kind, issue_body(section, crit("AC 1", verified=None), crit("AC 2", verified=verified)), gh)
    if ok:
        assert check.status == "pass"
    else:
        assert check.status == "fail" and check.detail.startswith("AC 2 has ")


def test_refine_check_skips_an_epic_and_an_issue_without_a_criteria_section(refine, monkeypatch):
    epic = refine.Issue(5, "Epic: x", issue_body("Acceptance Criteria", crit("E1", verified=None)), ("type:epic",), "OPEN")
    assert refine.verification_line_check(epic, REPO, "epic", never).status == "skip"
    story = refine.Issue(5, "Story: x", "## Goal\n\nx\n", ("type:story",), "OPEN")
    assert refine.verification_line_check(story, REPO, "story", never).status == "skip"


def test_refine_check_unchanged_neighbour_passes_and_the_edited_criterion_fails(refine, monkeypatch):
    before = issue_body("Acceptance Criteria", crit("AC 1", "old", None), crit("AC 2", "neighbour", None))
    later = issue_body("Acceptance Criteria", crit("AC 1", "edited", None), crit("AC 2", "neighbour", None))
    edited_before_start = issue_body("Acceptance Criteria", crit("AC 1", "old", None), crit("AC 2", "neighbour", None), crit("AC 3", "x", None))
    gh = FakeGh(edits=[("2027-01-03T00:00:00Z", later), ("2027-01-02T09:00:00Z", before), ("2027-01-01T00:00:00Z", "## Goal\n\nx\n")])
    check = run_line(refine, monkeypatch, "story", later, gh)
    assert check.status == "fail" and check.detail == "AC 1 has no **Verified by:** line"
    # an edit made before the start time is the baseline, not the body before it
    gh = FakeGh(edits=[("2027-01-03T00:00:00Z", later), ("2027-01-02T09:30:00Z", edited_before_start), ("2027-01-01T00:00:00Z", before)])
    check = run_line(refine, monkeypatch, "story", issue_body("Acceptance Criteria", crit("AC 3", "x", None)), gh)
    assert check.status == "pass"


def test_refine_check_an_edited_item_without_an_id_is_changed(refine, monkeypatch):
    gh = FakeGh(edits=[("2027-01-01T00:00:00Z", issue_body("Acceptance Criteria", "- the old wording"))])
    check = run_line(refine, monkeypatch, "story", issue_body("Acceptance Criteria", "- the new wording"), gh)
    assert check.status == "fail" and "the new wording" in check.detail


def test_refine_check_an_issue_created_after_the_start_has_no_baseline(refine, monkeypatch):
    gh = FakeGh(created="2027-01-05T00:00:00Z")
    check = run_line(refine, monkeypatch, "story", issue_body("Acceptance Criteria", crit("AC 1", verified=None)), gh)
    assert check.status == "fail" and check.detail.startswith("AC 1 has no")


@pytest.mark.parametrize("gh", [
    FakeGh(fail="gh: HTTP 500"),
    FakeGh(edits=[("2027-01-04T00:00:00Z", "late")]),
])
def test_refine_check_an_unreadable_baseline_raises_read_error_never_a_pass(refine, monkeypatch, gh):
    with pytest.raises(refine.ReadError):
        run_line(refine, monkeypatch, "story", issue_body("Acceptance Criteria", crit("AC 1", verified=None)), gh)


def test_refine_check_reads_no_baseline_when_every_criterion_has_a_line(refine, monkeypatch):
    gh = FakeGh(fail="must not be called")
    check = run_line(refine, monkeypatch, "feature", issue_body("Success Criteria", crit("F8.1")), gh)
    assert check.status == "pass" and gh.calls == []


def test_refine_check_main_exits_2_for_an_unreadable_baseline(refine, monkeypatch, capsys):
    body = issue_body("Acceptance Criteria", crit("AC 1", verified=None))
    issue = refine.Issue(5, "Story: x", body, ("type:story",), "OPEN")
    monkeypatch.setattr(refine, "read_issue", lambda repo, n: issue)
    monkeypatch.setattr(refine, "read_repo_labels", lambda repo: set())
    monkeypatch.setattr(refine, "read_issue_list", lambda repo: [])
    monkeypatch.setattr(refine, "spec_exists", lambda *a: True)
    monkeypatch.setattr(refine, "read_spec_current", lambda *a: ("0" * 40, True))
    monkeypatch.setattr(refine, "read_test_sources", lambda: {})

    def failing_gh(args, what):
        raise refine.ReadError(f"{what}: gh: boom")
    monkeypatch.setattr(refine, "_gh", failing_gh)
    assert refine.main(["--issue", "5", "--repo", REPO]) == 2
    assert "unreadable" in capsys.readouterr().out
