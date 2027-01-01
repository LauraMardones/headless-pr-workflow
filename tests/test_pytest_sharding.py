"""Tests of the pytest sharding in conftest.py (parts are disjoint and cover everything) and of the CI workflow that runs the parts."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

pytest_plugins = ["pytester"]

WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/tests.yml"
CONFTEST = Path(__file__).resolve().parents[1] / "conftest.py"


@pytest.fixture
def suite(pytester: pytest.Pytester) -> pytest.Pytester:
    pytester.makeconftest(CONFTEST.read_text(encoding="utf-8").split("def pytest_configure")[0]
                          .replace("from __future__ import annotations", "from __future__ import annotations"))
    pytester.makepyfile(
        test_a="\n".join(f"def test_a{i}(): pass" for i in range(20)),
        test_b="import pytest\n@pytest.mark.parametrize('n', range(20))\ndef test_b(n): pass",
    )
    return pytester


def selected(pytester: pytest.Pytester, *args: str) -> set[str]:
    out = pytester.runpytest("--collect-only", "-q", *args).outlines
    return {line for line in out if "::" in line}


def test_parts_are_disjoint_and_cover_everything(suite: pytest.Pytester) -> None:
    everything = selected(suite)
    assert len(everything) == 40
    parts = [selected(suite, "--shard-index", str(i), "--shard-count", "3") for i in range(3)]
    assert all(parts)
    assert set().union(*parts) == everything
    assert sum(len(p) for p in parts) == len(everything)


@pytest.mark.parametrize("args", [
    ("--shard-index", "3", "--shard-count", "3"),
    ("--shard-index", "-1", "--shard-count", "3"),
    ("--shard-index", "0", "--shard-count", "0"),
    ("--shard-index", "0"),
    ("--shard-count", "3"),
])
def test_invalid_shard_options_are_a_usage_error(suite: pytest.Pytester, args: tuple[str, ...]) -> None:
    result = suite.runpytest(*args)
    assert result.ret != 0


def test_workflow_summary_job_never_skipped_and_needs_every_part() -> None:
    workflow = WORKFLOW.read_text(encoding="utf-8")
    summary = workflow[workflow.index("\n  pytest:\n"):]
    assert "name: pytest\n" in summary
    assert "needs: [pytest-part]" in summary
    assert "if: always()" in summary
    assert '[ "${PART_RESULT}" = "success" ]' in summary
    matrix = re.search(r"part: \[([\d, ]+)\]", workflow)
    count = re.search(r"--shard-count (\d+)", workflow)
    assert matrix and count
    assert int(count[1]) == 6
    # A matrix that does not match the part count would skip tests and still report green.
    assert [int(part) for part in matrix[1].split(",")] == list(range(int(count[1])))
    assert "continue-on-error" not in workflow
    assert "deselect" not in workflow and "--ignore" not in workflow
