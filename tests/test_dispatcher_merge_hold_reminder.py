"""The merge-hold reminder (issue #1226, Feature #1202 → F3.3): its due rule, its registration and its next step."""

# The clock is fixed; the hold was set at ``SINCE``. ``merge_step.read_merge`` runs with a fake gateway that records every
# call, and the real ``scripts/dispatcher-notify-retry.sh register`` on a temporary state directory (the real
# ``scripts/hpw`` serves the state and PO-login reads), so a repeat is checked against the state file itself.

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import pytest

from headless_pr_workflow import next_step
from headless_pr_workflow.dispatcher import merge_hold_reminder, merge_step
from headless_pr_workflow.dispatcher.gateway import GatewayError
from headless_pr_workflow.dispatcher.rules import RULES
from tests.dispatcher_fakes import needs_tools
from tests.test_dispatcher_facts_block import PO

REPO_ROOT = Path(__file__).resolve().parent.parent
SINCE = "2027-01-02T08:00:00Z"
T0 = merge_hold_reminder.parse_since(SINCE)
FOUR_HOURS = T0 + timedelta(hours=4)
HOLD = ("1202", SINCE)


class Gateway:
    """The reads ``read_merge`` may make for a held PR; every call is recorded, and any write attribute is missing."""

    def __init__(self, title: str | None = "Feature: merge hold") -> None:
        self.calls: list[str] = []
        self.title = title

    def pull_request(self, number: int) -> dict:
        self.calls.append(f"pr {number}")
        return {"number": number, "merged_at": None}

    def issue_title(self, number: int) -> str:
        self.calls.append(f"title {number}")
        if self.title is None:
            raise GatewayError(f"read the title of #{number}", "HTTP 502")
        return self.title


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("DISPATCHER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("HPW_BIN", str(REPO_ROOT / "scripts" / "hpw"))
    monkeypatch.setenv("DECISION_BLOCKER_PO_LOGIN", PO)
    return tmp_path / "o" / "r" / "actionable-events"


def records(state: Path) -> list[dict]:
    return [json.loads(line) for line in state.read_text().splitlines()] if state.exists() else []


def held(gw: Gateway, pr: int = 77, hold: tuple[str, str] = HOLD, **kw):
    return merge_step.read_merge(gw, pr, merge_step.HELD_RC, issue=9, head="a" * 40, hold=hold, repo="o/r", **kw)


# ── AC 1: the due rule ────────────────────────────────────────────────────────


@pytest.mark.parametrize("outcome, hold, at, due", [
    ("held", HOLD, FOUR_HOURS, True),                                     # exactly 4 hours
    ("held", HOLD, FOUR_HOURS + timedelta(days=2), True),                 # later
    ("held", HOLD, FOUR_HOURS - timedelta(minutes=1), False),             # 3 hours 59 minutes
    ("merged", HOLD, FOUR_HOURS, False),                                  # no held PR
    ("merge_blocker", HOLD, FOUR_HOURS, False),
    ("held", ("1202", "unknown"), FOUR_HOURS, False),                     # unknown since
    ("held", ("1202", "yesterday"), FOUR_HOURS, False),                   # garbage since
    ("held", ("1202", ""), FOUR_HOURS, False),
    ("held", ("", ""), FOUR_HOURS, False),                                # an unreadable hold
    ("held", ("", SINCE), FOUR_HOURS, False),                             # a hold whose issue is unknown
])
def test_ac1_the_reminder_is_due_only_for_a_held_pr_after_4_hours(outcome, hold, at, due):
    assert merge_hold_reminder.reminder_due(outcome, hold, at) is due


def test_ac1_the_4_hours_are_14400_seconds():
    assert merge_hold_reminder.REMINDER_AFTER.total_seconds() == 14400


# ── AC 2: the registration through read_merge ─────────────────────────────────


@needs_tools
def test_ac2_a_held_pr_past_4_hours_registers_one_event_and_writes_nothing_on_github(state, monkeypatch):
    monkeypatch.setattr(merge_hold_reminder, "now", lambda: FOUR_HOURS + timedelta(minutes=30))
    gw = Gateway()
    result = held(gw)
    assert (result.fields["outcome"], result.fields["post"]["rc"], result.fields["post"]["blocker"]) == ("held", 0, None)
    assert gw.calls == ["pr 77", "title 1202"]  # reads only: no label, comment, marker or blocker write
    [record] = records(state)
    assert (record["key"], record["event"], record["issue"], record["since"], record["delivered"]) == (
        f"merge_hold_reminder:1202:{SINCE}", "merge_hold_reminder", 1202, SINCE, False)
    assert json.loads(record["context"]) == {
        "issue": 1202, "issue_title": "Feature: merge hold", "issue_url": "https://github.com/o/r/issues/1202",
        "since": SINCE, "hours": 4, "prs": [77], "next_step": merge_hold_reminder.next_step("o/r", 1202)}


@needs_tools
def test_ac2_a_repeat_or_a_second_held_pr_adds_no_record_and_a_new_label_adds_one(state, monkeypatch):
    monkeypatch.setattr(merge_hold_reminder, "now", lambda: FOUR_HOURS + timedelta(hours=1))
    held(Gateway()); held(Gateway()); held(Gateway(), pr=78)
    assert [r["key"] for r in records(state)] == [f"merge_hold_reminder:1202:{SINCE}"]
    assert json.loads(records(state)[0]["context"])["prs"] == [77]  # the PRs of the run that registered it
    monkeypatch.setattr(merge_hold_reminder, "now", lambda: FOUR_HOURS + timedelta(hours=9))
    held(Gateway(), hold=("1202", "2027-01-02T13:00:00Z"))  # the label was removed and added again
    assert [r["key"] for r in records(state)] == [f"merge_hold_reminder:1202:{SINCE}",
                                                  "merge_hold_reminder:1202:2027-01-02T13:00:00Z"]


@needs_tools
def test_ac2_a_hold_under_4_hours_registers_nothing(state, monkeypatch):
    monkeypatch.setattr(merge_hold_reminder, "now", lambda: FOUR_HOURS - timedelta(minutes=1))
    gw = Gateway()
    assert held(gw).fields["outcome"] == "held"
    assert (gw.calls, records(state)) == (["pr 77"], [])


def test_ac2_a_failed_registration_warns_and_the_outcome_stays_held(state, monkeypatch, capsys):
    monkeypatch.setattr(merge_hold_reminder, "now", lambda: FOUR_HOURS)
    monkeypatch.setattr(merge_hold_reminder, "RETRY_SCRIPT", Path("/nonexistent/retry.sh"))
    result = held(Gateway())
    assert (result.fields["outcome"], result.fields["post"]["rc"], result.exit_code) == ("held", 0, 0)
    assert capsys.readouterr().err.splitlines() == [
        f"[NOTIFY] Warning: could not register merge_hold_reminder:1202:{SINCE}"]
    assert records(state) == []


@needs_tools
def test_ac2_an_unreadable_title_still_registers_the_event(state, monkeypatch):
    monkeypatch.setattr(merge_hold_reminder, "now", lambda: FOUR_HOURS)
    held(Gateway(title=None))
    assert json.loads(records(state)[0]["context"])["issue_title"] == "(unknown)"


def test_ac2_a_dry_run_registers_nothing(state, monkeypatch):
    monkeypatch.setattr(merge_hold_reminder, "now", lambda: FOUR_HOURS)
    calls: list = []
    monkeypatch.setattr(merge_hold_reminder, "register", lambda *a, **kw: calls.append(a) or True)
    gw = Gateway()
    assert held(gw, dry_run=True).fields["outcome"] == "held"
    assert (calls, gw.calls) == ([], ["pr 77"])
    held(gw)
    assert len(calls) == 1  # the same call without the dry run registers


# ── AC 5: the next step comes from the shared renderer ────────────────────────


def test_ac5_the_next_step_is_the_rendered_terminal_command_that_removes_the_label():
    text = merge_hold_reminder.next_step("o/r", 1202)
    command = "gh issue edit 1202 --repo o/r --remove-label merge-hold"
    assert text == next_step.render(command, None, next_step.TERMINAL,
                                    "the dispatcher's next merge pass merges the held PR").removeprefix("Next step: ")
    assert text == f"run `{command}` in a terminal; then the dispatcher's next merge pass merges the held PR."
    parsed = next_step.parse(f"Next step: {text}")
    assert (parsed.command, parsed.where, parsed.number) == (command, next_step.TERMINAL, None)
    assert "reply" not in text  # a reply cannot end the hold; only removing the label does


# ── AC 6: the rule is registered ──────────────────────────────────────────────


def test_ac6_the_rule_is_registered_with_this_module_as_owner():
    [rule] = [r for r in RULES if r.name == "merge_hold_reminder"]
    assert rule.owner.endswith("merge_hold_reminder.py") and "tests/test_dispatcher_merge_hold_reminder.py" in rule.tests
