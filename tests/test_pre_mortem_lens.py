"""Tests for the Feature pre-mortem refinement lens (issue #867)."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LENS = REPO / ".claude" / "commands" / "refinement-lenses" / "pre-mortem.md"
README = REPO / "docs" / "lessons" / "README.md"
COMMAND = "python3 scripts/lessons match --tag lens-pre-mortem"


def lens() -> str:
    return LENS.read_text(encoding="utf-8")


def section(text: str, heading: str) -> str:
    match = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    assert match, f"missing section {heading}"
    return match.group(1)


def test_lens_has_template_sections_and_feature_trigger():
    text = lens()
    assert text.startswith("# Pre-mortem\n")
    assert section(text, "Perspective").strip()
    assert "- `type:feature`" in section(text, "Trigger Labels")
    assert section(text, "Lens Questions").strip()


def test_first_question_reads_only_the_matching_lessons():
    questions = section(lens(), "Lens Questions")
    first = re.search(r"^1\. (.*?)(?=^2\. )", questions, re.S | re.M).group(1)
    assert COMMAND in first
    assert "read each listed file and no other lesson file" in first
    assert "unreadable: <reason>" in first


def test_questions_follow_the_required_order_and_causes():
    questions = section(lens(), "Lens Questions")
    positions = [
        questions.index(COMMAND),
        questions.index("shipped and failed its criteria"),
        questions.index("which story, acceptance criterion, test or dependency"),
        questions.index("Which risks are accepted"),
    ]
    assert positions == sorted(positions)
    for cause in (
        "wrong dependency contract",
        "file shared with another story or Epic",
        "weakened gate or safety rule",
        "criterion no test can check",
        "story too large for one session",
    ):
        assert cause in questions
    assert "`Type: decision` Blocked Declaration" in questions


def test_answers_are_recorded_under_feature_decisions():
    text = lens()
    assert "### Pre-mortem lens — YYYY-MM-DD" in text
    assert "`## Decisions`" in text
    assert "Lessons read: <comma-separated paths | none matched | unreadable: <reason>>" in text


def test_readme_declares_the_lens_tag():
    line = next(l for l in README.read_text(encoding="utf-8").splitlines() if l.startswith("Topic tags:"))
    assert "lens-pre-mortem" in [t.strip() for t in line.removeprefix("Topic tags:").split(",")]


def test_match_and_check_succeed_on_the_real_folder():
    script = str(REPO / "scripts" / "lessons")
    for args in (["match", "--tag", "lens-pre-mortem"], ["check"]):
        result = subprocess.run([sys.executable, script, *args], capture_output=True, text=True, cwd=REPO)
        assert result.returncode == 0, result.stderr
