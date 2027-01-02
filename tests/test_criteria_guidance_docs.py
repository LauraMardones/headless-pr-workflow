"""The criteria-writing guidance on the authoring and judging surfaces (issue #1193, F8.7).
Pins the guide path, the split rule, the evidence plan, the line form and the missed-event statement; the line form
is run through the real `verification_line` check of scripts/spec-check and scripts/refine-check (#1192)."""

from __future__ import annotations

import importlib.util
import re
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GUIDE = "docs/CRITERIA-WRITING.md"
SPLIT = "write a separate criterion for each outcome that can pass or fail on its own"
PLAN = "write an evidence plan for each new or changed criterion before work starts"
LINE_FORM = "Setup: …; Pass: …; Evidence: …"
SCOPE = "follows the normal path (`/spec` for an Epic criterion, ADR-009 item 5)"

EPIC_FILES = ["specs/_template/spec.md", "specs/README.md", ".claude/commands/spec.md", ".claude/commands/refine-epic.md"]
FEATURE_FILES = [".claude/commands/refine-feature.md"]
LOWER_FILES = [".claude/commands/refine-story.md", ".claude/commands/refine-task.md", ".claude/commands/refine-bug.md"]
FORM_START = {"E": "- [ ] **E<n>**", "F": "- [ ] **F<k>.<m>** (serves E<n>, …)", "AC": "- [ ] **AC <n>** (serves F<k>.<m>)"}


def text(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


def spans(content: str) -> list[str]:
    return re.findall(r"`([^`\n]+)`", content)


def form_example(path: str, prefix: str) -> tuple[str, str]:
    """The criterion line and the nested line shown in a file, both inside code spans."""
    found = spans(text(path))
    criterion = next((s for s in found if s.startswith(FORM_START[prefix])), None)
    nested = next((s for s in found if s.startswith("  - **Verified by:**")), None)
    assert criterion, f"{path}: no criterion form starting {FORM_START[prefix]}"
    assert nested, f"{path}: no nested **Verified by:** line"
    for word in ("Setup:", "Pass:", "Evidence:"):
        assert word in nested, f"{path}: nested line lacks {word}"
    return criterion, nested


def check_surface(path: str, prefix: str) -> None:
    content = text(path)
    assert GUIDE in content, f"{path}: guide path"
    assert SPLIT in content, f"{path}: split rule"
    assert PLAN in content, f"{path}: evidence plan"
    assert "`verification_line`" in content, f"{path}: verification_line"
    assert SCOPE in content, f"{path}: scope-change line"
    form_example(path, prefix)


@pytest.mark.parametrize("path", EPIC_FILES)
def test_epic_surface(path):
    check_surface(path, "E")


@pytest.mark.parametrize("path", FEATURE_FILES)
def test_feature_surface(path):
    check_surface(path, "F")


@pytest.mark.parametrize("path", LOWER_FILES)
def test_story_task_bug_surface(path):
    check_surface(path, "AC")


@pytest.mark.parametrize("missing", [GUIDE, SPLIT, PLAN, LINE_FORM])
def test_a_surface_without_a_statement_fails(tmp_path, monkeypatch, missing):
    """Removing one statement from a surface makes the structure check fail for that file."""
    source = text(".claude/commands/refine-story.md").replace(missing, "")
    monkeypatch.setattr(sys.modules[__name__], "text", lambda path: source)
    with pytest.raises(AssertionError):
        check_surface(".claude/commands/refine-story.md", "AC")


def test_pipeline_document_names_the_guide_and_the_check():
    content = text("docs/REFINEMENT-PIPELINE.md")
    assert GUIDE in content
    assert "`verification_line`" in content
    assert "#1192" in content
    assert "new or changed criterion" in content
    assert "leaves an unchanged criterion alone" in content
    assert "separate criterion for each outcome" in content
    assert "evidence plan" in content


def test_review_states_the_missed_event_rule():
    content = text(".claude/commands/review.md")
    assert "required event did not occur" in content
    assert "named no equivalent evidence in advance" in content
    assert "a substitute named only after the miss never makes it `PASS`" in content
    assert "a missing event is never proof of success" in content
    assert "is not `PASS`" in content


def test_verify_closure_states_the_missed_event_rule():
    content = text(".claude/commands/verify-closure.md")
    assert "required event did not occur is not `PASS` in its row" in " ".join(content.split())
    assert "plan named equivalent evidence in advance" in " ".join(content.split())
    assert "A substitute named only after the miss" in " ".join(content.split())
    assert "a missing event is never proof of success" in content
    # the row results and the closure gates stay as they were
    for marker in ("`PO CHECK`", "`FAIL` or `BLOCKED`", "every declared criterion row is `PASS`, or `PO CHECK`"):
        assert marker in content


def load(name: str, relative: str):
    loader = SourceFileLoader(name, str(ROOT / relative))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec and spec.loader
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = loaded
    spec.loader.exec_module(loaded)
    return loaded


def section(criterion: str, nested: str | None) -> str:
    lines = [criterion.replace("<n>", "1")]
    if nested is not None:
        lines.append(nested)
    return "\n".join(lines) + "\n"


EPIC_EXAMPLES = [(p, "E") for p in EPIC_FILES]
FEATURE_EXAMPLES = [(p, "F") for p in FEATURE_FILES]
LOWER_EXAMPLES = [(p, "AC") for p in LOWER_FILES]


@pytest.mark.parametrize("path,prefix", EPIC_EXAMPLES)
def test_epic_example_passes_spec_check(monkeypatch, path, prefix):
    mod = load("spec_check_1193", "scripts/spec-check")
    monkeypatch.setattr(mod, "_baseline_section", lambda _path: None)
    criterion, nested = form_example(path, prefix)
    good = f"## Acceptance Criteria\n\n{section(criterion, nested)}\n## Decisions\n"
    assert mod.verification_line_check(good, "specs/1/spec.md").status == "pass"
    bad = f"## Acceptance Criteria\n\n{section(criterion, None)}\n## Decisions\n"
    result = mod.verification_line_check(bad, "specs/1/spec.md")
    assert result.status == "fail"
    assert "Verified by" in result.detail


def refine_check(kind: str, heading: str, path: str, prefix: str):
    mod = load("refine_check_1193", "scripts/refine-check")
    criterion, nested = form_example(path, prefix)

    def run(with_line: bool):
        body = f"## {heading}\n\n{section(criterion, nested if with_line else None)}\n## Next\n"
        issue = mod.Issue(number=5, title="x", body=body, labels=(f"type:{kind}",), state="OPEN")
        return mod.verification_line_check(issue, "owner/repo", kind, lambda repo, i: None)
    return run


@pytest.mark.parametrize("path,prefix", FEATURE_EXAMPLES)
def test_feature_example_passes_refine_check(path, prefix):
    run = refine_check("feature", "Success Criteria", path, prefix)
    assert run(True).status == "pass"
    failed = run(False)
    assert failed.status == "fail" and "Verified by" in failed.detail


@pytest.mark.parametrize("path,prefix", LOWER_EXAMPLES)
def test_story_task_bug_example_passes_refine_check(path, prefix):
    kind = path.rsplit("refine-", 1)[1].removesuffix(".md")
    run = refine_check(kind, "Acceptance Criteria", path, prefix)
    assert run(True).status == "pass"
    failed = run(False)
    assert failed.status == "fail" and "Verified by" in failed.detail
