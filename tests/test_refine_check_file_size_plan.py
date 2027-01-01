"""refine-check `file_size_plan` tests: line counts of the listed files, the size plan and its three forms (#731)."""

from __future__ import annotations

import dataclasses
import json
import re
import subprocess
from pathlib import Path

import pytest

from tests.test_refine_check import (
    REPO, ROOT, Env, make_issue, patch_reads,
    _no_po_override,  # noqa: F401  (autouse fixture, registered here as in the original)
    mod,  # noqa: F401
)

LINES = {"mid.py": 950, "big.py": 600, "huge.py": 1100, "edge.py": 500, "small.py": 100, "skip/other.py": 700}


def write_tree(root: Path, config=None):
    for name, count in LINES.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x\n" * count)
    hpw = root / ".hpw"
    hpw.mkdir()
    (hpw / "file-size.json").write_text(json.dumps(config or {"include": ["*.py"], "exclude": ["skip/*"]}))
    subprocess.run(["git", "-C", str(root), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)


@pytest.fixture
def tree(mod, monkeypatch, tmp_path):
    write_tree(tmp_path)
    monkeypatch.setattr(mod, "FILE_SIZE_ROOT", tmp_path)
    return tmp_path


def check(mod, files, plans=(), hard="- None."):
    issue = make_issue(mod, files=tuple(files), hard=hard)
    issue = dataclasses.replace(issue, body=issue.body.replace("## Scope\n\ntext", "## Scope\n\n" + "\n".join(plans)))
    return Env(mod, issue).run()["file_size_plan"]


def test_reports_listed_counted_files_over_the_warning_limit(mod, tree):
    c = check(mod, ["big.py", "huge.py", "huge_a.py"],
              ["- Size plan: big.py adds 10 lines", "Size plan: huge.py split by this story into huge_a.py"])
    assert (c.status, c.detail) == ("pass", "big.py 600, huge.py 1100")


def test_file_at_or_under_the_warning_limit_new_and_uncounted_files_are_not_reported(mod, tree):
    c = check(mod, ["small.py", "edge.py", "new_file.py", "skip/other.py"])
    assert (c.status, c.detail) == ("skip", "no listed counted file is over 500 lines")


def test_plan_is_required_for_a_file_over_the_warning_limit(mod, tree):
    c = check(mod, ["big.py"])
    assert c.status == "fail" and "big.py has 600 lines" in c.detail
    assert check(mod, ["big.py"], ["- Size plan: big.py adds 5 lines"]).status == "pass"


def test_adds_passes_boundary_and_fails_past_the_stop_limit(mod, tree):
    assert check(mod, ["mid.py"], ["- Size plan: mid.py adds 49 lines"]).status == "pass"
    assert check(mod, ["mid.py"], ["- Size plan: mid.py adds 50 lines"]).status == "pass"
    c = check(mod, ["mid.py"], ["- Size plan: mid.py adds 51 lines"])
    assert c.status == "fail" and "mid.py has 950 lines and the plan adds 51" in c.detail


def test_split_by_this_story_passes_with_a_listed_created_path(mod, tree):
    c = check(mod, ["big.py", "big_part.py"], ["- Size plan: big.py split by this story into big_part.py"])
    assert c.status == "pass"


def test_split_by_this_story_passes_for_a_file_over_the_stop_limit(mod, tree):
    c = check(mod, ["huge.py", "a.py", "b.py"], ["Size plan: `huge.py` split by this story into `a.py`, `b.py`."])
    assert c.status == "pass"


def test_split_by_this_story_fails_without_a_created_path_or_a_listed_one(mod, tree):
    c = check(mod, ["big.py"], ["- Size plan: big.py split by this story into big.py"])
    assert c.status == "fail" and "no created path" in c.detail
    c = check(mod, ["big.py"], ["- Size plan: big.py split by this story into other.py"])
    assert c.status == "fail" and "not listed under '## Files affected': other.py" in c.detail


def test_split_first_passes_for_a_hard_dependency(mod, tree):
    c = check(mod, ["huge.py"], ["- Size plan: huge.py split first in #7"], hard="- #7")
    assert c.status == "pass"


def test_split_first_fails_for_a_soft_dependency_or_an_unlisted_one(mod, tree):
    assert check(mod, ["big.py"], ["- Size plan: big.py split first in #99"]).status == "fail"
    c = check(mod, ["big.py"], ["- Size plan: big.py split first in #8"], hard="- #7")
    assert c.status == "fail" and "#8 is not under 'Hard depends on:'" in c.detail


def test_file_over_the_stop_limit_fails_with_an_adds_plan_or_none(mod, tree):
    c = check(mod, ["huge.py"], ["- Size plan: huge.py adds 1 lines"])
    assert c.status == "fail" and "huge.py has 1100 lines" in c.detail
    assert check(mod, ["huge.py"]).status == "fail"


def test_adds_zero_lines_with_a_reason_passes_for_a_file_over_the_stop_limit(mod, tree):
    c = check(mod, ["huge.py"], ["- Size plan: huge.py adds 0 lines because one comment line changes"])
    assert (c.status, c.detail) == ("pass", "huge.py 1100")


def test_file_over_the_stop_limit_still_fails_without_a_valid_reason_plan(mod, tree):
    for plans in ([], ["- Size plan: huge.py adds 0 lines"], ["- Size plan: huge.py adds 0 lines because "],
                  ["- Size plan: huge.py adds 0 lines because   ."], ["- Size plan: huge.py adds 1 lines"],
                  ["- Size plan: huge.py adds 1 lines because tiny"]):
        assert check(mod, ["huge.py"], plans).status == "fail", plans
    c = check(mod, ["huge.py"], ["- Size plan: huge.py adds 1 lines"])
    assert "split" in c.detail and "adds 0 lines because <reason>" in c.detail


def test_adds_zero_lines_with_a_reason_passes_for_a_file_under_the_stop_limit(mod, tree):
    assert check(mod, ["mid.py"], ["- Size plan: mid.py adds 0 lines because a comment changes"]).status == "pass"


def test_plan_naming_no_listed_counted_file_fails(mod, tree):
    for plan in ("- Size plan: big.py adds 1 lines", "- Size plan: new_file.py adds 1 lines", "- Size plan: skip/other.py adds 1 lines"):
        files = ["small.py"]
        c = check(mod, files, [plan])
        assert c.status == "fail" and "not a listed counted file" in c.detail


def test_unreadable_plan_form_fails(mod, tree):
    c = check(mod, ["big.py"], ["- Size plan: big.py somehow"])
    assert c.status == "fail" and "'somehow'" in c.detail


def test_limits_and_counted_files_come_from_the_file_size_module(mod, monkeypatch, tree, tmp_path_factory):
    fake = tmp_path_factory.mktemp("fake") / "file_size.py"
    fake.write_text(
        "from pathlib import Path\nWARN_LIMIT = 50\nSTOP_LIMIT = 120\nDEFAULT_CONFIG = Path('.hpw') / 'file-size.json'\n"
        "def load_config(path):\n    return {}\n"
        "def count_lines(root, config):\n    return {'small.py': 100, 'big.py': 600}\n")
    monkeypatch.setattr(mod, "FILE_SIZE_MODULE", fake)
    c = check(mod, ["small.py"])
    assert c.status == "fail" and "small.py has 100 lines, over 50" in c.detail
    assert check(mod, ["small.py"], ["- Size plan: small.py adds 20 lines"]).status == "pass"
    assert check(mod, ["small.py"], ["- Size plan: small.py adds 21 lines"]).status == "fail"
    assert check(mod, ["mid.py"]).status == "skip"  # not a counted file of the fake


def test_no_limit_literal_in_the_script_or_the_module():
    for path in (ROOT / "scripts" / "refine-check", ROOT / "src" / "headless_pr_workflow" / "refine_file_size_plan.py"):
        # the `gh label list --limit` page size is not a file-size limit
        text = "\n".join(line for line in path.read_text().splitlines() if "--limit" not in line)
        assert not re.search(r"(?<![\w.])(?:500|1000|1,000|1_000)(?![\w.])", text), path


@pytest.mark.parametrize("effective", ["epic", "feature", None])
def test_skip_for_an_epic_a_feature_and_an_unknown_type(mod, tree, effective):
    checks = {c.id: c for c in mod.size_checks(make_issue(mod, files=("big.py",)), effective, lambda: {})}
    assert checks["file_size_plan"].status == "skip"


def test_skip_for_an_unusable_inventory(mod, tree):
    c = Env(mod, make_issue(mod, files=("scripts/",))).run()["file_size_plan"]
    assert c.status == "skip"


def test_skip_names_the_missing_config(mod, tree):
    (tree / ".hpw" / "file-size.json").unlink()
    c = check(mod, ["big.py"])
    assert c.status == "skip" and ".hpw/file-size.json" in c.detail


def test_unreadable_inputs_are_exit_2(mod, monkeypatch, capsys, tree):
    patch_reads(mod, monkeypatch, make_issue(mod, files=("big.py",)))
    monkeypatch.setattr(mod, "FILE_SIZE_MODULE", tree / "missing.py")
    assert mod.main(["--issue", "5", "--repo", REPO]) == 2


def test_unreadable_config_and_file_list_are_exit_2(mod, monkeypatch, tree, tmp_path_factory):
    (tree / ".hpw" / "file-size.json").write_text("{")
    with pytest.raises(mod.ReadError):
        check(mod, ["big.py"])
    not_a_repo = tmp_path_factory.mktemp("not-a-repo")
    (not_a_repo / ".hpw").mkdir()
    (not_a_repo / ".hpw" / "file-size.json").write_text('{"include": ["*"]}')
    monkeypatch.setattr(mod, "FILE_SIZE_ROOT", not_a_repo)
    with pytest.raises(mod.ReadError):
        check(mod, ["big.py"])


@pytest.mark.parametrize("name", [
    ".claude/commands/refine-story.md", ".claude/commands/refine-task.md", ".claude/commands/refine-bug.md",
    ".claude/commands/refinement-lenses/token-economics.md", "docs/REFINEMENT-PIPELINE.md",
])
def test_docs_describe_the_size_plan(name):
    text = (ROOT / name).read_text()
    for term in ("file_size_plan", "adds <N> lines", "split by this story into", "split first in #<n>"):
        assert term in text, (name, term)


@pytest.mark.parametrize("name", [
    ".claude/commands/refine-story.md", ".claude/commands/refine-task.md", ".claude/commands/refine-bug.md",
    ".claude/commands/refinement-lenses/token-economics.md", "docs/REFINEMENT-PIPELINE.md",
])
def test_docs_describe_the_adds_zero_lines_form(name):
    text = (ROOT / name).read_text()
    assert "adds 0 lines because <reason>" in text, name
    assert "judged at refinement and in review" in text, name
    assert "larger rewrite" in text and "needs a split" in text, name


def _export_without_git(tmp_path_factory) -> Path:
    """The dispatcher's pinned export: the config is there, `.git` is not (#1084)."""
    export = tmp_path_factory.mktemp("export")
    (export / ".hpw").mkdir()
    (export / ".hpw" / "file-size.json").write_text(json.dumps({"include": ["*.py"], "exclude": ["skip/*"]}))
    return export


def test_the_size_root_variable_reads_the_counts_from_a_git_checkout(mod, monkeypatch, tree, tmp_path_factory):
    monkeypatch.setattr(mod, "FILE_SIZE_ROOT", _export_without_git(tmp_path_factory))
    monkeypatch.setenv("REFINE_CHECK_FILE_SIZE_ROOT", str(tree))
    c = check(mod, ["huge.py"])  # without the variable this is "not a git repository"
    assert c.status != "skip" and "huge.py" in c.detail


def test_without_the_size_root_variable_the_counts_come_from_the_own_checkout(mod, monkeypatch, tree, tmp_path_factory):
    monkeypatch.delenv("REFINE_CHECK_FILE_SIZE_ROOT", raising=False)
    assert "huge.py" in check(mod, ["huge.py"]).detail
    monkeypatch.setattr(mod, "FILE_SIZE_ROOT", _export_without_git(tmp_path_factory))
    with pytest.raises(mod.ReadError, match="git"):
        check(mod, ["huge.py"])
