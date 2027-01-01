"""The split rule and the fixed examples of docs/CRITERIA-WRITING.md (issue #1146, F8.1-F8.4).

The examples are read from the guide itself: JSON in fences with the info string ``criteria-example``.
"""

import json
import re
from pathlib import Path

GUIDE = Path(__file__).resolve().parent.parent / "docs" / "CRITERIA-WRITING.md"
TEXT = GUIDE.read_text(encoding="utf-8")
LEVELS = "In every new or changed Epic, Feature, Story, Task or Bug criterion, including a scope change, "
RULES = (
    "split outcomes that can pass or fail on their own into separate criteria, each with its own verdict.",
    "keep a rule's preconditions and genuine exceptions in the rule's criterion.",
    "let several inputs that test one rule share one criterion.",
)


def _examples() -> dict:
    blocks = re.findall(r"^```criteria-example\n(.*?)^```$", TEXT, re.MULTILINE | re.DOTALL)
    parsed = [json.loads(block) for block in blocks]
    return {example["name"]: example for example in parsed}


def _verdict(passed: bool) -> str:
    return "pass" if passed else "fail"


def _outcome_results(replay: dict) -> dict:
    admission = all(s["refined"] and s["hard_dependencies_closed"] for s in replay["admitted"])
    refill = replay["unrefined_stories_left"] == 0 or 3 <= replay["ready_after"] <= 5
    breakdown = replay["unrefined_stories_left"] == 0 or replay["features_broken_down"] == 0
    return {"admission": admission, "refill": refill, "breakdown": breakdown}


def _verdicts(criteria: list, replay: dict) -> dict:
    results = _outcome_results(replay)
    return {c["id"]: _verdict(all(results[o] for o in c["outcomes"])) for c in criteria}


def test_guide_states_the_three_rules_for_all_five_levels() -> None:
    for rule in RULES:
        assert f"- {LEVELS}{rule}\n" in TEXT
    assert "Two outcomes may share one test run but get separate verdicts." in TEXT


def test_replay_separates_refill_from_admission() -> None:
    example = _examples()["306-e4"]
    replay = example["replay"]
    after = {c["outcomes"][0]: c["id"] for c in example["after"]}
    split = _verdicts(example["after"], replay)
    assert split[after["refill"]] == "pass"
    assert split[after["admission"]] == "fail"
    joined = _verdicts(example["before"], replay)
    assert list(joined.values()) == ["fail"]
    assert replay["verdicts"] == {"joined": joined, "split": split}


def test_counterexample_holds_exactly_one_criterion_id() -> None:
    example = _examples()["one-buffer-rule"]
    ids = {c["id"] for c in example["criteria"]} | {case["criterion"] for case in example["cases"]}
    assert len(example["criteria"]) == 1
    assert len(ids) == 1
    assert len({case["input"] for case in example["cases"]}) > 1


def _assert_split_keeps_ids_and_parents(before: list, after: list) -> None:
    old = {c["id"]: c for c in before}
    new = {c["id"]: c for c in after}
    assert len(old) == len(before)
    assert len(new) == len(after)
    assert old.keys() <= new.keys()  # no ID lost
    for criterion_id, criterion in new.items():
        if criterion_id in old:  # a kept ID keeps an outcome it had, never a different one
            assert set(criterion["outcomes"]) <= set(old[criterion_id]["outcomes"])
    added = new.keys() - old.keys()
    assert added
    for version in (old, new):
        for criterion in version.values():
            parent = criterion.get("parent")
            if parent is not None:
                assert parent in version
                assert set(criterion["outcomes"]) <= set(version[parent]["outcomes"])
    outcomes = {o for c in before for o in c["outcomes"]}
    assert {o for c in after for o in c["outcomes"]} == outcomes


def test_split_keeps_ids_and_parents_across_levels() -> None:
    example = _examples()["epic-feature-story-split"]
    assert {c["level"] for c in example["after"]} == {"Epic", "Feature", "Story"}
    _assert_split_keeps_ids_and_parents(example["before"], example["after"])


def test_306_split_keeps_its_id_and_adds_unused_ones() -> None:
    example = _examples()["306-e4"]
    _assert_split_keeps_ids_and_parents(example["before"], example["after"])
    # The #306 spec at d6c65ad used E1 to E8.
    used = {f"E{n}" for n in range(1, 9)}
    assert not ({c["id"] for c in example["after"]} - {"E4"}) & used
