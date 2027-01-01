"""The standing catch-all Epic and Feature numbers (issue #550)."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

from headless_pr_workflow import catch_all
from headless_pr_workflow.dispatcher import cli
from tests.dispatcher_fakes import REPO_ROOT


def test_numbers_prints_the_constants_as_one_json_line(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["catch-all", "numbers"]) == 0

    out = capsys.readouterr().out
    assert out.count("\n") == 1
    assert json.loads(out) == {"epic": catch_all.CATCH_ALL_EPIC, "feature": catch_all.CATCH_ALL_FEATURE}


@pytest.mark.parametrize("broken", ["missing", "not-a-number"])
def test_numbers_exits_2_when_a_constant_cannot_be_read(
    broken: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    if broken == "missing":
        monkeypatch.delattr(catch_all, "CATCH_ALL_FEATURE")
    else:
        monkeypatch.setattr(catch_all, "CATCH_ALL_EPIC", "530")

    assert cli.main(["catch-all", "numbers"]) == 2

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.startswith("Error: cannot read the catch-all numbers")


def test_numbers_exits_2_when_the_module_cannot_be_imported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(sys.modules, "headless_pr_workflow.catch_all", None)

    assert cli.main(["catch-all", "numbers"]) == 2
    assert "Error: cannot read the catch-all numbers" in capsys.readouterr().err


CONSUMERS = (
    "scripts/dispatcher-invoke.sh",
    "src/headless_pr_workflow/closure_verification.py",
    ".claude/commands/verify-closure.md",
)


def _consumer_files() -> list[Path]:
    files = [REPO_ROOT / name for name in CONSUMERS]
    files += sorted(p for p in (REPO_ROOT / "src/headless_pr_workflow/dispatcher").rglob("*") if p.suffix in {".py", ".sh"})
    return files


@pytest.mark.parametrize("number", [catch_all.CATCH_ALL_EPIC, catch_all.CATCH_ALL_FEATURE])
def test_the_numbers_are_literals_only_in_catch_all_py(number: int) -> None:
    import re

    pattern = re.compile(rf"(?<![0-9]){number}(?![0-9])")
    offenders = [str(p.relative_to(REPO_ROOT)) for p in _consumer_files() if pattern.search(p.read_text(encoding="utf-8"))]
    assert offenders == []


def _criteria_check_module():
    loader = SourceFileLoader("criteria_check_for_catch_all", str(REPO_ROOT / "scripts" / "criteria-check"))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec and spec.loader
    loaded = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = loaded
    spec.loader.exec_module(loaded)
    return loaded


def unlisted_epic_criteria(spec_text: str) -> list[str]:
    """The Epic criterion ids of a spec text that are not on ALLOWED_EPIC_CRITERIA."""
    ids = _criteria_check_module().epic_criteria(spec_text)
    return [i for i in ids if i not in catch_all.ALLOWED_EPIC_CRITERIA]


def _catch_all_spec_text() -> str:
    matches = sorted((REPO_ROOT / "specs").glob(f"{catch_all.CATCH_ALL_EPIC}-*/spec.md"))
    assert len(matches) == 1, f"expected one specs/{catch_all.CATCH_ALL_EPIC}-*/spec.md, found {matches}"
    return matches[0].read_text(encoding="utf-8")


def test_allowed_epic_criteria_are_e1_to_e10_and_e12_to_e16() -> None:
    ids = catch_all.ALLOWED_EPIC_CRITERIA
    assert len(set(ids)) == len(ids)
    assert all(re.fullmatch(r"E\d+", i) for i in ids)
    assert set(ids) == {f"E{n}" for n in [*range(1, 11), *range(12, 17)]}


def test_the_catch_all_spec_names_only_allowed_epic_criteria() -> None:
    text = _catch_all_spec_text()
    assert _criteria_check_module().epic_criteria(text), "no Epic criterion read from the spec"
    assert unlisted_epic_criteria(text) == []


def test_a_spec_copy_with_an_unlisted_criterion_is_reported() -> None:
    text = _catch_all_spec_text()
    assert unlisted_epic_criteria(text) == []
    section = "## Acceptance Criteria\n"
    assert section in text
    extra = text.replace(section, section + "\n- **E17:** An extra criterion.\n", 1)
    assert unlisted_epic_criteria(extra) == ["E17"]
    readded = text.replace(section, section + "\n- **E11:** A re-added criterion.\n", 1)
    assert unlisted_epic_criteria(readded) == ["E11"]
