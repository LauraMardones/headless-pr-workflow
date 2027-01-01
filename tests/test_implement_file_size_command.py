"""implement.md step 11 keeps the file size rule of Epic #733 (issue #972)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMAND = (ROOT / ".claude/commands/implement.md").read_text(encoding="utf-8")


def step_11() -> str:
    start = COMMAND.index("11. Implement only the requested changes.")
    return COMMAND[start:COMMAND.index("12. Add or update deterministic tests")]


def test_never_past_the_stop_limit() -> None:
    step = step_11()

    assert "never takes a counted file" in step
    assert "`.hpw/file-size.json`" in step
    assert "past 1,000 lines" in step
    assert "without `.hpw/file-size.json`" in step


def test_split_first_in_the_same_pr_moving_only() -> None:
    step = step_11()

    assert "first split the file in the same PR" in step
    assert "only move code or text and change no behaviour" in step
    assert "before adding the change" in step


def test_created_files_start_with_a_description() -> None:
    step = step_11()

    assert "every file the split creates starts with a description" in step
    assert "what the file is responsible for" in step
    assert "Epic #733 → Decisions → \"A description at the top of each file a split creates\"" in step


def test_split_not_fitting_hands_off_for_implementation() -> None:
    step = step_11()

    assert "hand-off point (step 14)" in step
    assert "keep the PR Draft" in step
    assert "`--next implementation`" in step
    assert "naming the file and its planned split" in step
