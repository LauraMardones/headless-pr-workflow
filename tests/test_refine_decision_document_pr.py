"""AC 1, AC 3 and AC 4 of #484: the refine commands, the path rule and the pipeline doc."""
from __future__ import annotations

import importlib.util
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


def _shell_matches(path: str) -> bool:
    text = (ROOT / "scripts" / "dispatcher-merge.sh").read_text(encoding="utf-8")
    pattern = re.search(r"grep -E '([^']+)'", text).group(1)
    result = subprocess.run(["grep", "-E", pattern], input=path + "\n", capture_output=True, text=True)
    return result.returncode == 0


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
