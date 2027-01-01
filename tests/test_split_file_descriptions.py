"""Check the top-of-file description of every file the #740 splits created.

Epic #733 E8: a file a split creates starts with a description of what it is
responsible for. A Python file's first statement is a module docstring of 1 to 5
lines; a Markdown file has a non-empty paragraph right under its `#` title.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
MAX_DOCSTRING_LINES = 5

# Files added by the merged #740 split PRs, read from each PR's file list.
SPLIT_CREATED_FILES = (
    # #951 (#932)
    "src/headless_pr_workflow/cli_common.py",
    "src/headless_pr_workflow/cli_parser.py",
    "src/headless_pr_workflow/cli_pr_merge.py",
    "src/headless_pr_workflow/cli_pr_review.py",
    # #956 (#935)
    "src/headless_pr_workflow/dispatcher/cli_common.py",
    "src/headless_pr_workflow/dispatcher/cli_parser.py",
    "src/headless_pr_workflow/dispatcher/cli_run.py",
    "src/headless_pr_workflow/dispatcher/cli_validate.py",
    # #957 (#936)
    "src/headless_pr_workflow/closure_model.py",
    # #952 (#933)
    "src/headless_pr_workflow/codex_review_bookkeeping_events.py",
    "src/headless_pr_workflow/codex_review_bookkeeping_model.py",
    # #953 (#934)
    "src/headless_pr_workflow/dispatcher/codex_worker_queue.py",
    "src/headless_pr_workflow/dispatcher/codex_worker_state.py",
    # #958 (#937)
    "tests/test_codex_review_bookkeeping_blockers.py",
    "tests/test_codex_review_bookkeeping_gateway.py",
    "tests/test_codex_review_bookkeeping_receipts.py",
    "tests/test_codex_review_bookkeeping_threads.py",
    # #959 (#938)
    "tests/test_dispatcher_review_loop_blocker.py",
    "tests/test_dispatcher_review_loop_evidence.py",
    "tests/test_dispatcher_review_loop_fix_round.py",
    "tests/test_dispatcher_review_loop_poll.py",
    # #960 (#939)
    "tests/test_codex_worker_cli.py",
    "tests/test_codex_worker_fix_round.py",
    "tests/test_codex_worker_merge_owner.py",
    "tests/test_codex_worker_resume.py",
    # #961 (#940)
    "tests/test_verify_closure_command_catch_all.py",
    "tests/test_verify_closure_command_epic_spec.py",
    "tests/test_verify_closure_command_post_mortem.py",
    # #962 (#941)
    "tests/test_dispatcher_parity_in_flight_entries_blocker_gate.py",
    "tests/test_dispatcher_parity_in_flight_entries_plan.py",
    # #963 (#942)
    "tests/test_refine_check_catch_all_and_classification.py",
    "tests/test_refine_check_size_and_dependencies.py",
    # #964 (#943)
    "tests/test_dispatcher_conflict_round_poll.py",
    "tests/test_dispatcher_conflict_round_rule.py",
    # #965 (#944)
    "tests/test_dispatcher_parity_review_loop_entries_fix_round.py",
    "tests/test_dispatcher_parity_review_loop_entries_hand_off_routing.py",
    # #966 (#945)
    "tests/test_dispatcher_facts_block_files_parity.py",
    "tests/test_dispatcher_facts_block_real_gateway.py",
    # #967 (#946)
    "tests/test_dispatcher_parity_new_work_entries.py",
    # #968 (#947)
    "tests/test_workflow_status_cli.py",
    # #969 (#948)
    "tests/test_dispatcher_in_flight_resume.py",
    # #970 (#949)
    "docs/DISPATCHER-CODEX-WORKER.md",
    "docs/DISPATCHER-REVIEW-LOOP.md",
)


def description_problem(path: Path) -> str | None:
    """Return why the file's top-of-file description is missing or wrong, or None."""
    if not path.is_file():
        return f"{path} does not exist"
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".py":
        return _python_problem(path, text)
    if path.suffix == ".md":
        return _markdown_problem(path, text)
    return f"{path} is neither a Python nor a Markdown file"


def _python_problem(path: Path, text: str) -> str | None:
    tree = ast.parse(text)
    first = tree.body[0] if tree.body else None
    if not (
        isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    ):
        return f"{path} does not start with a module docstring"
    lines = first.value.value.strip().splitlines()
    if not lines:
        return f"{path} has an empty module docstring"
    if not 1 <= len(lines) <= MAX_DOCSTRING_LINES:
        return f"{path} has a module docstring of {len(lines)} lines, not 1 to {MAX_DOCSTRING_LINES}"
    return None


def _markdown_problem(path: Path, text: str) -> str | None:
    lines = text.splitlines()
    if not lines or not lines[0].startswith("# "):
        return f"{path} does not start with a `#` title"
    following = lines[1:]
    while following and not following[0].strip():
        following = following[1:]
    if not following:
        return f"{path} has no paragraph under its title"
    first = following[0].lstrip()
    if first.startswith(("#", "-", "*", "|", "```", ">")) or first[:1].isdigit():
        return f"{path} has no paragraph right under its title"
    return None


@pytest.mark.parametrize("relative", SPLIT_CREATED_FILES)
def test_split_created_file_starts_with_a_description(relative: str) -> None:
    assert description_problem(REPO_ROOT / relative) is None


def test_split_created_files_are_unique() -> None:
    assert len(set(SPLIT_CREATED_FILES)) == len(SPLIT_CREATED_FILES)


def test_missing_file_fails(tmp_path: Path) -> None:
    assert "does not exist" in description_problem(tmp_path / "gone.py")


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("import os\n", "does not start with a module docstring"),
        ('x = 1\n"""late."""\n', "does not start with a module docstring"),
        ('"""\n"""\n', "empty module docstring"),
        ('"""a\nb\nc\nd\ne\nf\n"""\n', "6 lines"),
        ('"""One line."""\n', None),
        ('# note\n"""One line."""\n', None),
        ('"""a\nb\nc\nd\ne\n"""\n', None),
    ],
)
def test_python_description_rule(tmp_path: Path, body: str, expected: str | None) -> None:
    path = tmp_path / "mod.py"
    path.write_text(body, encoding="utf-8")
    problem = description_problem(path)
    if expected is None:
        assert problem is None
    else:
        assert problem is not None and expected in problem and str(path) in problem


@pytest.mark.parametrize(
    ("body", "ok"),
    [
        ("# Title\n", False),
        ("# Title\n\n## Heading\n", False),
        ("# Title\n\nThis file says what it is for.\n\n## Heading\n", True),
        ("# Title\nSays it right away.\n", True),
        ("Title\n\nText\n", False),
    ],
)
def test_markdown_description_rule(tmp_path: Path, body: str, ok: bool) -> None:
    path = tmp_path / "doc.md"
    path.write_text(body, encoding="utf-8")
    problem = description_problem(path)
    assert (problem is None) is ok
    if not ok:
        assert str(path) in problem
