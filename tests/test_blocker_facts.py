"""``hpw blocker facts`` and the Blocked Declaration check (issue #1109, Feature #1104)."""

import json

import pytest

from headless_pr_workflow import blocker_facts
from headless_pr_workflow.dispatcher.gateway import GatewayError


class FakeGateway:
    def __init__(self, issues, unreadable=()):
        self.issues = issues
        self.unreadable = set(unreadable)

    def _get(self, number, step):
        if number in self.unreadable or number not in self.issues:
            raise GatewayError(step, "unreadable")
        return self.issues[number]

    def issue_body(self, number):
        return self._get(number, "body").get("body", "")

    def issue_labels(self, number):
        return self._get(number, "labels").get("labels", [])

    def issue_native_type(self, number):
        return ""

    def issue_title(self, number):
        return self._get(number, "title")["title"]


ISSUES = {
    10: {"title": "Epic ten", "labels": ["type:epic"]},
    20: {"title": "Feature twenty", "labels": ["type:feature"], "body": "Parent epic: #10\n"},
    30: {"title": "Story", "labels": ["type:story"], "body": "Parent epic: #10\nFeature group: #20\n"},
    40: {"title": "Catch-all", "labels": ["type:story"], "body": "Parent epic: #10\nFeature group: #20\nFound under: #11\n"},
    11: {"title": "Other epic", "labels": ["type:epic"]},
    50: {"title": "Bare", "labels": ["type:story"], "body": "no references\n"},
}


def facts(issue, unreadable=()):
    return blocker_facts.read_facts(FakeGateway(ISSUES, unreadable), issue)


def test_story_reads_feature_and_epic_and_effect_epic_is_its_epic():
    assert facts(30).to_dict() == {
        "feature": "#20 Feature twenty", "epic": "#10 Epic ten", "found_under": "none", "effect_epic": "#10 Epic ten"}


def test_catch_all_issue_effect_epic_is_found_under():
    result = facts(40)
    assert result.found_under == "#11 Other epic"
    assert result.effect_epic == "#11 Other epic"
    assert result.epic == "#10 Epic ten"


def test_feature_is_its_own_feature_and_reads_its_epic():
    result = facts(20)
    assert (result.feature, result.epic) == ("#20 Feature twenty", "#10 Epic ten")


def test_epic_is_its_own_epic_and_has_no_feature():
    result = facts(10)
    assert (result.feature, result.epic, result.effect_epic) == ("none", "#10 Epic ten", "#10 Epic ten")


def test_missing_reference_is_none():
    assert facts(50).to_dict() == {"feature": "none", "epic": "none", "found_under": "none", "effect_epic": "none"}


def test_unreadable_issue_is_unknown_everywhere():
    assert set(facts(30, unreadable={30}).to_dict().values()) == {"unknown"}


def test_unreadable_referenced_issue_is_unknown_for_that_fact_only():
    result = facts(30, unreadable={20})
    assert (result.feature, result.epic) == ("unknown", "#10 Epic ten")


def test_unreadable_found_under_makes_effect_epic_unknown():
    result = facts(40, unreadable={11})
    assert result.found_under == result.effect_epic == "unknown"


def run(argv, capsys, issues=ISSUES, unreadable=()):
    code = blocker_facts.main(argv, gateway_factory=lambda repo: FakeGateway(issues, unreadable))
    return code, capsys.readouterr().out


def test_command_prints_four_lines(capsys):
    code, out = run(["facts", "--repo", "o/r", "--issue", "30"], capsys)
    assert code == 0
    assert out.splitlines() == [
        "Feature: #20 Feature twenty", "Epic: #10 Epic ten", "Found under: none", "Effect on Epic: #10 Epic ten"]


def test_command_json_and_exit_zero_when_unknown(capsys):
    code, out = run(["facts", "--repo", "o/r", "--issue", "30", "--json"], capsys, unreadable={30})
    assert code == 0
    assert json.loads(out) == {"feature": "unknown", "epic": "unknown", "found_under": "unknown", "effect_epic": "unknown"}


@pytest.mark.parametrize("argv", [["facts", "--repo", "norepo", "--issue", "3"], ["facts", "--repo", "o/r", "--issue", "0"]])
def test_invalid_arguments_exit_non_zero(argv, capsys):
    assert run(argv, capsys)[0] == 2


def test_missing_argument_exits_non_zero():
    with pytest.raises(SystemExit) as exc:
        blocker_facts.main(["facts", "--repo", "o/r"])
    assert exc.value.code != 0


def test_hpw_routes_blocker_to_the_module(monkeypatch):
    from headless_pr_workflow import cli

    monkeypatch.setattr(blocker_facts, "main", lambda argv: 7 if argv == ["facts", "--issue", "1"] else 1)
    assert cli.main(["blocker", "facts", "--issue", "1"]) == 7


COMPLETE = """Type: decision
Question: q
Options:
A) one — x
B) two — y
Recommendation: A, because
Effect on Epic: #10 Epic ten
A) helps; earlier
B) hurts; later
Declared by: x
Blocks: #1 — s
Feature: none
Epic: none
Found under: none
Unblocked when: z
"""


def test_complete_decision_body_passes():
    assert blocker_facts.missing_lines(COMPLETE) == []


@pytest.mark.parametrize("name", ["Feature", "Epic", "Found under"])
def test_each_missing_placement_line_is_named(name):
    body = "\n".join(line for line in COMPLETE.splitlines() if not line.startswith(f"{name}:"))
    assert blocker_facts.missing_lines(body) == [f"{name}:"]


def test_feature_group_line_is_not_a_feature_line():
    body = COMPLETE.replace("Feature: none", "Feature group: #3")
    assert blocker_facts.missing_lines(body) == ["Feature:"]


def test_missing_effect_field_is_named():
    body = COMPLETE.replace("Effect on Epic: #10 Epic ten\nA) helps; earlier\nB) hurts; later\n", "")
    assert blocker_facts.missing_lines(body) == ["Effect on Epic:"]


def test_left_out_option_is_named():
    assert blocker_facts.missing_lines(COMPLETE.replace("B) hurts; later\n", "")) == ["Effect on Epic: option B"]


def test_non_decision_body_needs_only_placement_lines():
    body = "Type: dependency\nBlocks: #1 — s\nFeature: none\nEpic: none\nFound under: none\n"
    assert blocker_facts.missing_lines(body) == []
    assert blocker_facts.missing_lines("Type: dependency\n") == ["Feature:", "Epic:", "Found under:"]
