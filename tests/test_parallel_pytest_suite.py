"""Content assertions that the dev extra, the pytest defaults and CI run the suite in parallel under the ``pytest`` check name."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


def test_dev_extra_installs_xdist() -> None:
    # Plain-text match: tomllib is unavailable on the supported Python 3.10.
    dev = re.search(r"^dev\s*=\s*\[(.*?)\]", read("pyproject.toml"), re.MULTILINE | re.DOTALL)
    assert dev is not None
    assert "pytest-xdist" in dev.group(1)


def test_pytest_defaults_stay_serial() -> None:
    pyproject = read("pyproject.toml")
    assert not re.search(r"^addopts\s*=.*-n\b", pyproject, re.MULTILINE)


def test_ci_runs_full_suite_in_parallel_under_pytest_check_name() -> None:
    workflow = read(".github/workflows/tests.yml")
    assert workflow.count("name: pytest\n") == 1
    assert "needs: [pytest-part]" in workflow
    assert "if: always()" in workflow
    assert "run: python -m pytest -n auto --shard-index ${{ matrix.part }} --shard-count 3 --durations=30" in workflow
    assert len(re.findall(r"-n auto", workflow)) == 1


def test_agents_documents_serial_targeted_and_parallel_full_commands() -> None:
    agents = read("AGENTS.md")
    assert "python -m pytest tests/path.py::test_name" in agents
    assert "\npython -m pytest -n 4\n" in agents
    assert "py -3.12 -m pytest -n 4" in agents
    # Locally, -n auto (16 workers) added failures on Windows; the bounded count did not.
    assert "\npython -m pytest -n auto\n" not in agents


def test_policy_temp_repo_teardown_leaves_sibling_directories() -> None:
    from tests.test_required_check_policy import temp_repo_root

    with temp_repo_root() as first:
        with temp_repo_root() as second:
            assert first.parent == second.parent
        assert not second.exists()
        assert first.exists()


def _concurrency() -> tuple[str, str]:
    block = re.search(r"^concurrency:\n((?:[ ]+.*\n)+)", read(".github/workflows/tests.yml"), re.MULTILINE)
    assert block is not None
    group = re.search(r"^\s+group: (.*)$", block.group(1), re.MULTILINE)
    cancel = re.search(r"^\s+cancel-in-progress: (.*)$", block.group(1), re.MULTILINE)
    assert group is not None and cancel is not None
    return group.group(1), cancel.group(1)


def test_ci_cancels_superseded_pr_runs_per_workflow_and_pr_number() -> None:
    group, cancel = _concurrency()
    assert "github.workflow" in group
    assert "github.event.pull_request.number" in group
    assert "github.head_ref" not in group and "github.ref" not in group
    assert cancel == "${{ github.event_name == 'pull_request' }}"


def test_ci_push_runs_get_independent_sha_groups_that_are_never_cancelled() -> None:
    group, cancel = _concurrency()
    pushes = group.split("||", 1)[1]
    assert "github.sha" in pushes
    # A shared push group would let GitHub replace a pending main run.
    assert "github.event.pull_request.number" not in pushes
    assert "github.ref" not in pushes
    # cancel-in-progress is true only for pull_request events.
    assert "pull_request'" in cancel and "true" not in cancel


def test_ci_triggers_and_check_name_are_unchanged_by_concurrency() -> None:
    workflow = read(".github/workflows/tests.yml")
    assert "types: [opened, synchronize, reopened]" in workflow
    assert workflow.count("branches: [main]") == 2
    assert "  pytest:\n    name: pytest\n" in workflow
    assert "run: python -m pytest -n auto" in workflow
