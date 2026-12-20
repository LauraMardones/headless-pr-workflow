"""The code atlas instruction in AGENTS.md, /implement, /refine and /review (issue #993).

Each file carries the same sentence word for word, and the root ATLAS.md it points to exists.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SENTENCE = (
    "Start in the code atlas: read the system map ATLAS.md at the repository root first, "
    "then the ATLAS.md of each folder the change touches, and only then the code files it points to."
)


def _has_sentence(relative: str) -> bool:
    return SENTENCE in (ROOT / relative).read_text(encoding="utf-8")


def test_agents_md_has_the_atlas_instruction() -> None:
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    assert "## Code Atlas" in text
    assert _has_sentence("AGENTS.md")


def test_implement_command_has_the_atlas_instruction() -> None:
    assert _has_sentence(".claude/commands/implement.md")


def test_refine_command_has_the_atlas_instruction() -> None:
    assert _has_sentence(".claude/commands/refine.md")


def test_review_command_has_the_atlas_instruction() -> None:
    assert _has_sentence(".claude/commands/review.md")


def test_root_atlas_exists() -> None:
    assert (ROOT / "ATLAS.md").is_file()
