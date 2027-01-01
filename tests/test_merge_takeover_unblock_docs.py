"""Issue #724 (F8.1): the Merge Takeover text points a stopped dispatcher draft to /unblock.

Both `docs/TAKEOVER-RULES.md` → Merge Takeover and `docs/MERGE-POLICY.md` → Merge Ownership name the
`/unblock` path, say what a manual `/implement` on such a draft leaves behind, and keep the Merge Takeover
for a head the dispatcher does not own. MERGE-POLICY keeps the "gets no marker" sentence.
"""

from __future__ import annotations

from pathlib import Path

import pytest

DOCS = Path(__file__).resolve().parents[1] / "docs"

# The asserted phrases, kept short so a rewording elsewhere in the section does not break the test.
UNBLOCK_PATH = (
    "is continued by the dispatcher, not by a manual `/implement`",
    "the PO replies `/unblock` on the story",
    "green for `CONTINUE_DRAFT_AFTER_MINUTES`",
)
NO_OWNER = "A manual `/implement` on such a draft leaves a head with no dispatcher merge owner"
TAKEOVER_SCOPE = "The Merge Takeover is the path only for a head the dispatcher does not own"
NO_MARKER = "A head pushed by a human or a manual session gets no marker."


def section(path: Path, heading: str) -> str:
    """The text under ``heading`` up to the next heading of the same or a higher level."""
    lines = path.read_text(encoding="utf-8").splitlines()
    level = heading.split(" ", 1)[0]
    start = lines.index(heading)
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].startswith("#") and len(lines[i].split(" ", 1)[0]) <= len(level)), len(lines))
    return "\n".join(lines[start + 1:end])


SECTIONS = {
    "TAKEOVER-RULES Merge Takeover": ("TAKEOVER-RULES.md", "## Merge Takeover"),
    "MERGE-POLICY Merge Ownership": ("MERGE-POLICY.md", "## Merge Ownership"),
}


@pytest.mark.parametrize("name", SECTIONS)
def test_section_names_the_unblock_path_for_a_stopped_dispatcher_draft(name):
    file, heading = SECTIONS[name]
    text = section(DOCS / file, heading)
    for phrase in UNBLOCK_PATH:
        assert phrase in text, f"{name} lacks: {phrase}"


@pytest.mark.parametrize("name", SECTIONS)
def test_section_says_a_manual_implement_leaves_no_owner_and_limits_the_takeover(name):
    file, heading = SECTIONS[name]
    text = section(DOCS / file, heading)
    assert NO_OWNER in text, f"{name} lacks: {NO_OWNER}"
    assert TAKEOVER_SCOPE in text, f"{name} lacks: {TAKEOVER_SCOPE}"


def test_merge_policy_keeps_the_gets_no_marker_sentence():
    assert NO_MARKER in section(DOCS / "MERGE-POLICY.md", "## Merge Ownership")


def test_section_reader_stops_at_the_next_heading(tmp_path):
    doc = tmp_path / "doc.md"
    doc.write_text("## A\nin a\n### A1\nin a1\n## B\nin b\n", encoding="utf-8")
    assert section(doc, "## A") == "in a\n### A1\nin a1"
