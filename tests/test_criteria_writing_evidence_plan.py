"""The evidence plan and its fixed examples in docs/CRITERIA-WRITING.md (issue #1147, F8.5-F8.6).

The examples are read from the guide itself: JSON in fences with the info string ``criteria-example``.
"""

import json
import re
from pathlib import Path

GUIDE = Path(__file__).resolve().parent.parent / "docs" / "CRITERIA-WRITING.md"
TEXT = GUIDE.read_text(encoding="utf-8")
SECTION = TEXT.split("\n## Evidence plan for each criterion\n", 1)[1].split("\n## ", 1)[0]
PARTS = {"setup": "Setup:", "pass condition": "Pass:", "evidence source": "Evidence:"}
RULE = (
    "Each new or changed criterion at every level (Epic, Feature, Story, Task, Bug) names, before work starts, "
    "its setup, its observable pass condition and its evidence source."
)
MISSING_EVENT_SENTENCES = (
    "A criterion whose required event never occurs stays unverified unless its plan named equivalent evidence "
    "in advance and that evidence proves the outcome.",
    "A substitute proposed after the event was missed never establishes a pass.",
    "A missing event is never proof of success.",
)


def _examples() -> dict:
    blocks = re.findall(r"^```criteria-example\n(.*?)^```$", SECTION, re.MULTILINE | re.DOTALL)
    parsed = [json.loads(block) for block in blocks]
    return {example["name"]: example for example in parsed}


def _line_text(line: str) -> str:
    marker = "**Verified by:**"
    assert line.startswith(marker)
    return line[len(marker) :].strip()


def _parts(line: str) -> dict:
    """The text of each part the verification line names; a part it does not name is absent."""
    labels = "|".join(re.escape(label) for label in PARTS.values())
    pieces = re.split(f"({labels})", _line_text(line))
    named = dict(zip(pieces[1::2], (piece.strip() for piece in pieces[2::2])))
    return {part: named[label] for part, label in PARTS.items() if named.get(label)}


def _verdict(case: dict) -> str:
    substitute = case["substitute"]
    stands_in = bool(
        substitute
        and substitute["named"] == "in advance"
        and substitute["present"]
        and substitute["proves_outcome"]
    )
    return "pass" if case["event_occurred"] or stands_in else "unverified"


def test_guide_states_the_rule_and_three_examples_name_all_three_parts() -> None:
    assert RULE in SECTION
    examples = _examples()
    for name in ("evidence-scheduler-test", "evidence-board-update", "evidence-po-judgment"):
        assert set(_parts(examples[name]["verified_by"])) == set(PARTS), name


def test_each_example_shows_its_kind_of_evidence() -> None:
    examples = _examples()
    scheduler = examples["evidence-scheduler-test"]
    assert scheduler["expected_ready_set"] == ["S1"]
    assert "the ready set is exactly S1" in _parts(scheduler["verified_by"])["pass condition"]
    board = examples["evidence-board-update"]
    assert board["limit_seconds"] == 120
    condition = _parts(board["verified_by"])["pass condition"]
    for phrase in ("two minutes", "source event", "visible change"):
        assert phrase in condition
    assert "dated event history" in _parts(board["verified_by"])["evidence source"]
    judgment = _parts(examples["evidence-po-judgment"]["verified_by"])
    assert "the PO judges" in judgment["pass condition"]
    assert "records the judgment" in judgment["evidence source"]


def test_counterexample_line_has_text_and_names_none_of_the_parts() -> None:
    example = _examples()["evidence-tested-only"]
    assert example["verified_by"] == "**Verified by:** tested"
    assert _line_text(example["verified_by"])  # not blank, so the text check passes it
    assert _parts(example["verified_by"]) == {}
    assert set(example["missing"]) == set(PARTS)
    assert all(text.strip() for text in example["missing"].values())


def test_guide_states_the_three_missing_event_sentences() -> None:
    for sentence in MISSING_EVENT_SENTENCES:
        assert sentence in SECTION


def test_replay_passes_only_the_equivalent_evidence_named_in_advance() -> None:
    cases = _examples()["evidence-missing-event"]["cases"]
    assert [case["event_occurred"] for case in cases] == [False, False, False]
    in_advance, without, after_miss = cases
    assert in_advance["substitute"]["named"] == "in advance"
    assert without["substitute"] is None
    assert after_miss["substitute"]["named"] == "after the miss"
    # The third substitute differs from a passing one only in when it was named.
    assert _verdict({**after_miss, "substitute": {**after_miss["substitute"], "named": "in advance"}}) == "pass"
    expected = ["pass", "unverified", "unverified"]
    assert [_verdict(case) for case in cases] == expected
    assert [case["verdict"] for case in cases] == expected
