"""``implement.md`` declares a decision blocker the *``/implement`` answer* rule can read and records its answer (issue #823, AC 6, AC 7)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
IMPLEMENT = (ROOT / ".claude" / "commands" / "implement.md").read_text(encoding="utf-8")


def _line(anchor: str) -> str:
    lines = [line for line in IMPLEMENT.splitlines() if anchor in line]
    assert len(lines) == 1, anchor
    return lines[0]


def _step(number: int) -> str:
    start = IMPLEMENT.index(f"\n{number}. ")
    return IMPLEMENT[start:IMPLEMENT.index(f"\n{number + 1}. ", start)]


def test_every_decision_blocker_names_its_implement_session():
    line = _line("`Declared by: <executor> (/implement <n>)`")
    assert "every decision blocker" in line
    assert line in _step(8)


def test_a_scope_changing_option_names_spec_in_its_next_step():
    line = _line("`Declared by: <executor> (/implement <n>)`")
    assert "name `/spec <epic>` in the `Next step <letter>:` line of an option that changes scope" in line


def test_a_continued_session_records_the_answer_before_any_other_work():
    line = _line("recording an *`/implement` answer*")
    assert line in _step(1)
    for part in (
        "before any other work",
        "re-read the issue body right before the write",
        "under the story's `## Decisions` (the date, a link to the PO's reply, the chosen option and the rejected options)",
        "change only the criterion the blocker's `Question` concerns, only as the chosen option says",
        "leave all other text as it is",
        "Write nothing when that reply is already recorded under `## Decisions`",
        "The waiver blocker of step 17 is excluded",
    ):
        assert part in line, part
