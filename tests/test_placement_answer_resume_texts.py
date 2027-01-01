"""The resumed refinement re-reads the PO's reply behind a ``## Placement answer`` (issue #1177 → AC 6).

Reads ``.claude/commands/catch-all-sort.md`` → Resume of an answered home blocker and ``.claude/commands/refine.md`` →
Resume after ``/unblock`` for the sentences of AC 6, as ``tests/test_refine_tech_lead_rules.py`` reads ``refine.md``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _section(path: str, start: str, end: str) -> str:
    text = (ROOT / path).read_text(encoding="utf-8")
    begin = text.index(start)
    return " ".join(text[begin:text.index(end, begin)].split())


RESUME = {
    "catch-all-sort": _section(".claude/commands/catch-all-sort.md", "## Resume of an answered home blocker", "## Applies to"),
    "refine": _section(".claude/commands/refine.md", "**Resume after `/unblock`:**", "\n- **"),
}
SENTENCES = (
    "## Placement answer",
    "by the automation account",
    "linked by",
    "`Reply:` line",
    "its author is the PO",
    "one of its lines is exactly `#<n>: Decision <letter>` for this issue with the answer's letter",
    "`### Home decision` with the link to that",
    "when the reply cannot be read, its author is not the PO, or no such line exists",
    "records nothing, writes no other part of the issue",
    "reports it in the Session Summary",
    "`/unblock` on the issue keeps working",
)


@pytest.mark.parametrize("command", list(RESUME))
@pytest.mark.parametrize("sentence", SENTENCES)
def test_the_resume_text_re_reads_the_pos_reply_before_it_records(command, sentence):
    assert sentence.lower() in RESUME[command].lower(), (command, sentence)


@pytest.mark.parametrize("command", list(RESUME))
def test_a_scope_change_still_waits_for_the_pos_merge_of_the_spec_pr(command):
    assert "ADR-009 item 5" in RESUME[command]


def test_the_catch_all_resume_follows_the_existing_paths_after_the_check():
    text = RESUME["catch-all-sort"]
    assert "Only then does it record `### Home decision`" in text and "follow the a), b) or c) path below" in text


def test_the_facts_page_names_the_answer_as_a_second_lift_with_its_conditions():
    # AC 7: docs/commands/dispatcher-facts.md → decision_blocker.
    text = _section("docs/commands/dispatcher-facts.md", "**`decision_blocker`**", "\n\n")
    for part in ("second lift (#1177)", "`## Placement answer`", "`hpw-automation[bot]`", "lifts nothing",
                 "<!-- hpw:placement-answer reply=<id> issue=<n> -->", "`Reply: <url>`", "`CATCH_ALL_FEATURE`",
                 "the marker's `reply=`", "`Decision <letter>`", "`unblocked_at` the answer's `created_at`",
                 "An answer older than the blocker lifts nothing"):  # fmt: skip
        assert part in text, part
