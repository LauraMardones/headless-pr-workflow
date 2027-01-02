"""The PO's merge hold (issue #1225, Feature #1202 → F3.1): ``hpw dispatcher merge-step hold``.

AC 1: ``held`` with the oldest standing hold while any issue, open or closed, carries ``merge-hold``; ``clear`` when
none does (a removed label and a pull request do not count); ``unreadable`` when the list cannot be read; a timeline
that cannot be read keeps ``held`` with ``since`` ``unknown``. The rule reads the live gateway only (no model, no
network).
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from headless_pr_workflow.dispatcher import cli, merge_hold
from headless_pr_workflow.dispatcher.gateway import GatewayError

REPO = "o/r"


def labeled(at: str, label: str = "merge-hold") -> dict[str, Any]:
    return {"event": "labeled", "label": label, "created_at": at}


def unlabeled(at: str, label: str = "merge-hold") -> dict[str, Any]:
    return {"event": "unlabeled", "label": label, "created_at": at}


class FakeGateway:
    """The two reads of the rule; ``issues`` ``None`` makes the list unreadable, a timeline ``None`` unreadable."""

    def __init__(self, issues: list[dict[str, Any]] | None, timelines: dict[int, list[dict[str, Any]] | None]):
        self.issues = issues
        self.timelines = timelines
        self.calls: list[tuple[str, Any]] = []

    def issues_with_label(self, label: str) -> list[dict[str, Any]]:
        self.calls.append(("issues_with_label", label))
        if self.issues is None:
            raise GatewayError("read the issues labelled merge-hold", "HTTP 502")
        return self.issues

    def issue_label_events(self, number: int) -> list[dict[str, Any]]:
        self.calls.append(("issue_label_events", number))
        events = self.timelines.get(number)
        if events is None:
            raise GatewayError(f"read label events of #{number}", "HTTP 500")
        return events


def ask(gateway: FakeGateway, capsys: pytest.CaptureFixture[str]) -> tuple[int, dict[str, Any]]:
    rc = cli.main(["merge-step", "hold", "--repo", REPO, "--json"], gateway_factory=lambda repo: gateway)
    return rc, json.loads(capsys.readouterr().out)


def test_ac1_no_issue_carries_the_label_is_clear(capsys):
    gw = FakeGateway([], {})
    rc, out = ask(gw, capsys)
    assert rc == 0
    assert out == {"ok": True, "block": "merge-step", "operation": "hold", "result": "clear", "issue": None,
                   "since": None, "holds": [], "error": None}
    assert gw.calls == [("issues_with_label", "merge-hold")]


@pytest.mark.parametrize("state", ["open", "closed"])
def test_ac1_an_open_or_closed_issue_with_the_label_holds(capsys, state):
    gw = FakeGateway([{"number": 1202, "state": state}], {1202: [labeled("2027-01-02T08:00:00Z")]})
    rc, out = ask(gw, capsys)
    assert rc == 0
    assert (out["result"], out["issue"], out["since"]) == ("held", 1202, "2027-01-02T08:00:00Z")
    assert out["holds"] == [{"issue": 1202, "since": "2027-01-02T08:00:00Z"}]


def test_ac1_a_removed_label_does_not_count(capsys):
    # The list still names the issue (read just before the removal); its timeline shows the label gone.
    gw = FakeGateway([{"number": 5}], {5: [labeled("2027-01-01T08:00:00Z"), unlabeled("2027-01-01T09:00:00Z")]})
    rc, out = ask(gw, capsys)
    assert (rc, out["result"], out["holds"]) == (0, "clear", [])


def test_ac1_a_re_added_label_takes_the_newest_labeled_event_as_its_time(capsys):
    events = [labeled("2027-01-01T08:00:00Z"), unlabeled("2027-01-01T09:00:00Z"), labeled("2027-01-02T10:00:00Z"),
              labeled("2027-01-02T07:00:00Z", label="prio:P1")]
    rc, out = ask(FakeGateway([{"number": 5}], {5: events}), capsys)
    assert (out["result"], out["issue"], out["since"]) == ("held", 5, "2027-01-02T10:00:00Z")


def test_ac1_two_holding_issues_name_the_oldest_standing_label(capsys):
    gw = FakeGateway([{"number": 3}, {"number": 9}],
                     {3: [labeled("2027-01-02T12:00:00Z")], 9: [labeled("2027-01-02T08:00:00Z")]})
    rc, out = ask(gw, capsys)
    assert (out["result"], out["issue"], out["since"]) == ("held", 9, "2027-01-02T08:00:00Z")
    assert [h["issue"] for h in out["holds"]] == [9, 3]


def test_ac1_a_tie_goes_to_the_lower_issue_number(capsys):
    at = "2027-01-02T08:00:00Z"
    rc, out = ask(FakeGateway([{"number": 9}, {"number": 3}], {3: [labeled(at)], 9: [labeled(at)]}), capsys)
    assert (out["issue"], out["since"]) == (3, at)


def test_ac1_a_pull_request_carrying_the_label_does_not_count(capsys):
    gw = FakeGateway([{"number": 40, "pull_request": {"url": "x"}}], {40: [labeled("2027-01-02T08:00:00Z")]})
    rc, out = ask(gw, capsys)
    assert (rc, out["result"]) == (0, "clear")
    assert ("issue_label_events", 40) not in gw.calls


def test_ac1_an_unreadable_list_is_unreadable_with_exit_0(capsys):
    rc, out = ask(FakeGateway(None, {}), capsys)
    assert rc == 0 and out["ok"] is True
    assert (out["result"], out["issue"], out["since"], out["holds"]) == ("unreadable", None, None, [])
    assert "HTTP 502" in out["error"]


def test_ac1_an_unreadable_timeline_keeps_the_hold_with_since_unknown(capsys):
    rc, out = ask(FakeGateway([{"number": 7}], {7: None}), capsys)
    assert (rc, out["result"], out["issue"], out["since"]) == (0, "held", 7, "unknown")


def test_ac1_an_unknown_time_is_sorted_after_a_known_one(capsys):
    gw = FakeGateway([{"number": 2}, {"number": 8}], {2: None, 8: [labeled("2027-01-02T08:00:00Z")]})
    rc, out = ask(gw, capsys)
    assert (out["issue"], out["since"]) == (8, "2027-01-02T08:00:00Z")
    assert out["holds"] == [{"issue": 8, "since": "2027-01-02T08:00:00Z"}, {"issue": 2, "since": "unknown"}]


def test_a_missing_repo_is_an_invalid_invocation(capsys):
    assert cli.main(["merge-step", "hold"], gateway_factory=lambda repo: FakeGateway([], {})) == 2


def test_the_rule_reads_the_label_named_in_the_module():
    assert merge_hold.HOLD_LABEL == "merge-hold"
    assert merge_hold.standing_since([{"event": "labeled", "label": {"name": "merge-hold"}, "created_at": "t"}]) == "t"
