"""The no-feature note (issue #616, AC 7), the missing-placement comment (issue #699, AC 6) and the catch-all sort step (issue #999, AC 5) are described in the docs."""

from __future__ import annotations

from pathlib import Path

DOCS = Path(__file__).resolve().parent.parent / "docs"


def test_skip_reason_table_names_the_note_and_the_marker():
    row = next(line for line in (DOCS / "commands/dispatcher-scheduler.md").read_text().splitlines()
               if line.startswith("| `no-feature` |"))
    assert "note" in row and "action=no-feature-note" in row and "once per issue" in row


def test_config_doc_describes_the_note():
    text = (DOCS / "DISPATCHER-CONFIG.md").read_text()
    section = text[text.index("**The `no-feature` note"):]
    section = section[:section.index("**Retired.**")]
    for needle in ("action=no-feature-note", "Once per issue", "DISPATCHER_ENABLED", "No Slack event",
                   "Feature group: #<n>", "later run tries again"):
        assert needle in section, needle


def test_scheduler_doc_lists_the_sort_step_before_step_2_and_rewrites_the_catch_all_rule():
    """Issue #999, AC 5: the sort step is the first row of the steps table and the catch-all rule names it."""

    text = (DOCS / "commands/dispatcher-scheduler.md").read_text()
    rows = [line for line in text[text.index("## Steps"):].splitlines() if line.startswith("| ")][1:]  # after the header row
    assert rows[0].startswith("| sort (`step` 1)") and "`unsorted`" in rows[0]
    assert rows[1].startswith("| 2 ")
    rule = next(line for line in text.splitlines() if line.startswith("- **Catch-all issues.**"))
    assert "ordinary step-6 refinement candidate" not in rule
    assert "The scheduler's order and sort key do not change" not in rule
    assert "/catch-all-sort <n>" in rule and "sort-held: open blocker" in rule
    assert "**`unsorted`**" in (DOCS / "commands/dispatcher-facts.md").read_text()
    config = (DOCS / "DISPATCHER-CONFIG.md").read_text()
    assert "`sort #N`" in config and "[SORT] #<n>: starting /catch-all-sort on <model>" in config
    assert "[SORT] #<n>: /catch-all-sort finished" in config


def test_config_doc_describes_the_missing_parent_comment():
    """Issue #699, AC 6: the comment is described next to the `no-feature` note."""

    text = (DOCS / "DISPATCHER-CONFIG.md").read_text()
    assert text.index("**The `no-feature` note") < text.index("**The missing-placement comment")
    section = text[text.index("**The missing-placement comment"):]
    section = section[:section.index("**Retired.**")]
    for needle in ("action=missing-parent-note", "`opened` and `labeled`", "no debounce", "Once per issue",
                   "action=no-feature-note", "DISPATCHER_ENABLED", "PROJECT_TOKEN", "missing_placement_lines"):
        assert needle in section, needle
