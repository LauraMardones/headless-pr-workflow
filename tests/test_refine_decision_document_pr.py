"""The refine commands, the decision-document path rule (`docs/lessons/` is its only difference from `/merge`) and the pipeline doc."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

from headless_pr_workflow.dispatcher import merge_step

ROOT = Path(__file__).resolve().parents[1]
PATHS = [
    "specs/530-x/spec.md", "specs/530-x/notes.md", "specs/README.md", "specs/x/spec.md",
    "docs/decisions/ADR-011-x.md", "docs/decisions/ADR-011/x.md", "docs/decisions/README.md",
    "docs/decisions/ADR-011-x.txt", "docs/MERGE-POLICY.md", "scripts/refine-check", "tests/specs/530-x/a.md",
]


def _refine_check():
    loader = SourceFileLoader("refine_check_dd", str(ROOT / "scripts" / "refine-check"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    loader.exec_module(module)
    return module


def _shell_has_no_pattern() -> bool:
    return "grep -E" not in (ROOT / "scripts" / "dispatcher-merge.sh").read_text(encoding="utf-8")


def _alternatives(pattern: str) -> set[str]:
    match = re.fullmatch(r"\^\((.+)\)", pattern)
    assert match, f"pattern {pattern!r} does not have the ^(...|...) form"
    parts = match.group(1).split("|")
    assert all(parts), f"pattern {pattern!r} has an empty alternative"
    return set(parts)


def _shell_matches(path: str) -> bool:
    """The merge script's answer: it asks `hpw dispatcher merge-step decision-documents` (#1125)."""
    result = subprocess.run([sys.executable, "-m", "headless_pr_workflow.dispatcher", "merge-step", "decision-documents",
                             "--input", "-"], input=path + "\n", capture_output=True, text=True,
                            env={**os.environ, "PYTHONPATH": str(ROOT / "src")})
    return result.returncode == 0 and json.loads(result.stdout)["files"] == [path]


@pytest.mark.parametrize("kind", ["story", "task", "bug"])
def test_refine_command_carries_the_rule(kind):
    text = (ROOT / ".claude" / "commands" / f"refine-{kind}.md").read_text(encoding="utf-8")
    for needle in (
        "Decision-document PR: PO merge (ADR-011 item 5)",
        "Decision-document PR: separate PR — <issue or PR #n>",
        "`specs/<number>-<slug>/`", "`docs/decisions/ADR-*.md`",
        "leave its path out of `## Files affected`", "under `## Dependencies`", "`decision_document_pr`",
    ):
        assert needle in text, f"refine-{kind}.md lacks {needle}"


@pytest.mark.parametrize("path", PATHS)
def test_path_rule_agrees_across_refine_check_merge_step_and_shell(path):
    expected = bool(merge_step.DECISION_DOCUMENT.search(path))
    assert bool(_refine_check().DECISION_DOCUMENT.search(path)) == expected
    assert _shell_matches(path) == expected


def test_pipeline_doc_names_the_check_and_leaves_the_dispatcher_unchanged():
    text = (ROOT / "docs" / "REFINEMENT-PIPELINE.md").read_text(encoding="utf-8")
    assert "`decision_document_pr`" in text
    assert "The dispatcher and `/merge` are unchanged" in text


LESSONS = "docs/lessons/"


def test_lessons_is_the_only_difference_between_the_refine_check_and_merge_rules():
    refine = _alternatives(_refine_check().DECISION_DOCUMENT.pattern)
    assert len(refine) >= 2
    assert _alternatives(merge_step.DECISION_DOCUMENT.pattern) == refine | {LESSONS}
    assert _shell_has_no_pattern()
    assert LESSONS not in refine


@pytest.mark.parametrize("path", ["docs/lessons/README.md", "docs/lessons/x.md"])
def test_lessons_paths_match_both_merge_rules_and_not_refine_check(path):
    assert merge_step.DECISION_DOCUMENT.search(path)
    assert _shell_matches(path)
    assert not _refine_check().DECISION_DOCUMENT.search(path)


def test_pipeline_doc_names_the_lessons_exception():
    text = (ROOT / "docs" / "REFINEMENT-PIPELINE.md").read_text(encoding="utf-8")
    paragraph = next(p for p in text.split("\n") if "`decision_document_pr`" in p and "`/merge`" in p)
    assert "`docs/lessons/`" in paragraph
    assert "#862" in paragraph
    assert "Epic specs and ADRs only" in paragraph
