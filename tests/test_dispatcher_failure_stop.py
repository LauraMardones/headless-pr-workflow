"""The failure stop block, `hpw dispatcher failure-stop` (issue #503)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from headless_pr_workflow.dispatcher import failure_stop
from headless_pr_workflow.dispatcher.cli import main as dispatcher_main
from headless_pr_workflow.dispatcher.gateway import GatewayError
from headless_pr_workflow.dispatcher.write import Settings

BOT = "dispatcher-bot"
PO = "LauraMardones"
NOW = datetime(2026, 11, 22, 12, 0, 0, tzinfo=timezone.utc)
RUN = "https://github.com/o/r/actions/runs/{}"
LABEL = "dispatcher:failure-stop"


def at(hours_ago: float) -> str:
    return (NOW - timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeGateway:
    def __init__(self) -> None:
        self.issues: dict[int, dict[str, Any]] = {}
        self.comments: dict[int, list[dict[str, Any]]] = {}
        self.login: str | Exception = BOT
        self.fail_comments: set[int] = set()
        self.fail_issues = False
        self.fail_closed = False
        self.closed: dict[int, str] = {}  # number -> closed_at
        self.closed_since: list[str] = []
        self.reads: list[int] = []
        self.labels: dict[int, set[str]] = {}
        self.repo_labels: set[str] = set()  # the label does not exist in the repository until it is created
        self.label_lists: list[str] = []
        self.label_writes: list[tuple[str, int]] = []
        self.fail_label_list = False
        self.fail_label_writes = False

    def viewer_login(self) -> str:
        if isinstance(self.login, Exception):
            raise self.login
        return self.login

    def list_open_issues(self) -> list[dict[str, Any]]:
        if self.fail_issues:
            raise GatewayError("read open issues", "HTTP 502")
        return [{**issue, "comments": len(self.comments.get(n, []))} for n, issue in self.issues.items()
                if n not in self.closed]

    def list_issues_closed_since(self, since: str) -> list[dict[str, Any]]:
        # Like GitHub's ``since``: closed issues updated at or after it; the last update is the later of
        # the close and the newest comment.
        self.closed_since.append(since)
        if self.fail_closed:
            raise GatewayError("read recently closed issues", "HTTP 502")
        return [{**issue, "state": "closed", "closed_at": closed_at, "comments": len(self.comments.get(n, []))}
                for n, issue in self.issues.items() if (closed_at := self.closed.get(n)) is not None
                and max([closed_at] + [c["created_at"] for c in self.comments.get(n, [])]) >= since]

    def issues_with_label(self, label: str) -> list[dict[str, Any]]:
        self.label_lists.append(label)
        if self.fail_label_list:
            raise GatewayError(f"read the issues labelled {label}", "HTTP 502")
        return [{**issue, "state": "closed" if n in self.closed else "open", "closed_at": self.closed.get(n),
                 "comments": len(self.comments.get(n, []))}
                for n, issue in self.issues.items() if label in self.labels.get(n, set())]

    def issue_labels(self, number: int) -> list[str]:
        return sorted(self.labels.get(number, set()))

    def add_label(self, number: int, name: str) -> None:
        self.label_writes.append(("add", number))
        if self.fail_label_writes:
            raise GatewayError(f"add label to #{number}", "HTTP 502")
        if name not in self.repo_labels:
            raise GatewayError(f"add label to #{number}", "HTTP 404: Not Found", not_found=True)
        self.labels.setdefault(number, set()).add(name)

    def remove_label(self, number: int, name: str) -> None:
        self.label_writes.append(("remove", number))
        if self.fail_label_writes:
            raise GatewayError(f"remove label from #{number}", "HTTP 502")
        self.labels.setdefault(number, set()).discard(name)

    def create_label(self, name: str, color: str, description: str) -> None:
        self.repo_labels.add(name)

    def label(self, number: int) -> None:
        """The issue already carries the label, as an earlier run left it."""
        self.repo_labels.add(LABEL)
        self.labels.setdefault(number, set()).add(LABEL)

    def close(self, number: int, hours_ago: float = 0.5) -> None:
        self.closed[number] = at(hours_ago)

    def list_comments(self, number: int) -> list[dict[str, Any]]:
        self.reads.append(number)
        if number in self.fail_comments:
            raise GatewayError(f"read comments on #{number}", "HTTP 502")
        return list(self.comments.get(number, []))

    def post_comment(self, number: int, body: str) -> dict[str, Any]:  # pragma: no cover - never called
        raise AssertionError("the failure-stop block posts no comment")

    def comment(self, number: int, body: str, hours_ago: float, login: str = BOT) -> None:
        self.issues.setdefault(number, {"number": number, "title": f"Story {number}"})
        self.comments.setdefault(number, []).append(
            {"user": {"login": login}, "created_at": at(hours_ago), "body": body,
             "html_url": f"https://github.com/o/r/issues/{number}#c{len(self.comments.get(number, []))}"})

    def failure(self, number: int, hours_ago: float, step: str = "implement", login: str = BOT, stop: bool = False,
                threshold: int = 3) -> None:
        body = "## Blocked Declaration\nType: external\n\n" + failure_stop.failed_marker(
            number, step, RUN.format(int(hours_ago * 100)))
        if stop:
            body += "\n" + failure_stop.stop_marker(number, threshold)
        self.comment(number, body, hours_ago, login)

    def unblock(self, number: int, hours_ago: float, body: str = "/unblock", login: str = PO) -> None:
        self.comment(number, body, hours_ago, login)


def env(threshold: str | None = "3") -> dict[str, str]:
    values = {"DECISION_BLOCKER_PO_LOGIN": PO}
    if threshold is not None:
        values["FAILED_SESSIONS_STOP_THRESHOLD"] = threshold
    return values


def settings() -> Settings:
    return Settings(po_login=PO, sleep=lambda _s: None)


def check(gw: FakeGateway, threshold: str | None = "3") -> dict[str, Any]:
    return failure_stop.check(gw, settings=settings(), env=env(threshold), now=NOW).to_dict()  # type: ignore[arg-type]


def record(gw: FakeGateway, issue: int = 7, step: str = "implement", threshold: str | None = "3") -> dict[str, Any]:
    result = failure_stop.record(gw, issue, step, RUN.format(999), settings=settings(), env=env(threshold),  # type: ignore[arg-type]
                                 now=NOW)
    return {**result.to_dict(), "exit": result.exit_code}


# ── AC 1: the record ─────────────────────────────────────────────────────────


def test_ac1_a_failure_below_the_threshold_gets_only_the_session_failed_marker():
    gw = FakeGateway()
    gw.failure(5, 2)

    out = record(gw, 7, "review")

    assert out["result"] == "recorded" and out["exit"] == 0 and out["reached"] is False
    assert out["marker"] == ("<!-- hpw:dispatcher action=session-failed issue=7 step=review "
                             "run_url=https://github.com/o/r/actions/runs/999 -->")
    assert out["count"] == 2 and out["window_hours"] == 24
    assert [(s["issue"], s["step"]) for s in out["sessions"]] == [(5, "implement"), (7, "review")]


@pytest.mark.parametrize("body", [
    "## Paused at a provider usage limit\n\nNo PO action is needed.",  # a provider usage-limit stop
    "## Usage limit\n\n/review was not started for #5",                # a refused start
    "Dispatcher: /review completed on PR #9 at head abc1234\n\n<!-- hpw:dispatcher action=review-attempt pr=9 -->",
    "## Blocked Declaration\nType: decision\nDeclared by: Claude Code (implementer)",  # an F1.1 session blocker
])
def test_ac1_comments_without_the_session_failed_marker_count_nothing(body):
    gw = FakeGateway()
    gw.comment(5, body, 1)

    assert check(gw)["count"] == 0


# ── AC 2: the stop and the window ────────────────────────────────────────────


def test_ac2_the_nth_failure_reaches_the_threshold_and_carries_the_stop_marker():
    gw = FakeGateway()
    gw.failure(5, 20)
    gw.failure(6, 10)

    out = record(gw, 7)

    assert out["reached"] is True and out["count"] == 3
    assert out["marker"].splitlines()[1] == ("<!-- hpw:dispatcher action=failure-stop issue=7 threshold=3 "
                                             "window_hours=24 -->")
    assert [s["issue"] for s in out["sessions"]] == [5, 6, 7]
    assert out["sessions"][0]["title"] == "Story 5" and out["sessions"][0]["run_url"] == RUN.format(2000)


def test_ac2_window_boundary_23h59_counts_24h01_does_not():
    inside = FakeGateway()
    inside.failure(5, 23 + 59 / 60)
    inside.failure(6, 1)
    assert record(inside, 7)["reached"] is True

    outside = FakeGateway()
    outside.failure(5, 24 + 1 / 60)
    outside.failure(6, 1)
    out = record(outside, 7)
    assert out["reached"] is False and out["count"] == 2


def test_ac2_a_holding_stop_records_no_second_stop():
    gw = FakeGateway()
    gw.failure(5, 3)
    gw.failure(6, 2)
    gw.failure(7, 1, stop=True)

    out = record(gw, 8)

    assert out["reached"] is False and out["holds"] is True and "failure-stop" not in out["marker"]


def test_ac2_a_count_above_the_threshold_without_a_stop_still_reaches_it():
    # A failure recorded while the comments could not be read carries no stop marker.
    gw = FakeGateway()
    for number in (4, 5, 6):
        gw.failure(number, 5 - number)

    assert record(gw, 7)["reached"] is True


# ── AC 3, AC 4: the hold, read from comments only ────────────────────────────


def test_ac3_ac4_a_stop_marker_holds_from_the_comments_alone():
    gw = FakeGateway()
    gw.failure(5, 3)
    gw.failure(6, 2)
    gw.failure(7, 1, stop=True)

    out = check(gw)
    result = failure_stop.check(gw, settings=settings(), env=env(), now=NOW)  # type: ignore[arg-type]

    assert out["result"] == "holds" and result.exit_code == 1 and out["ok"] is False
    assert out["stop_issue"] == 7 and out["stop_url"].startswith("https://github.com/o/r/issues/7")
    assert out["count"] == 3 and [s["issue"] for s in out["sessions"]] == [5, 6, 7]


def test_ac3_a_stop_older_than_the_window_still_holds():
    gw = FakeGateway()
    gw.failure(7, 72, stop=True)

    assert check(gw)["result"] == "holds"


def test_a_clear_check_reports_the_count_in_the_window():
    gw = FakeGateway()
    gw.failure(5, 1)

    out = check(gw)

    assert out["result"] == "clear" and out["ok"] is True and out["count"] == 1 and out["threshold"] == 3


def test_an_issue_with_no_comment_is_not_read():
    gw = FakeGateway()
    gw.issues[9] = {"number": 9, "title": "quiet"}
    gw.failure(5, 1)

    check(gw)

    assert gw.reads == [5]


# ── AC 5: the PO's /unblock restarts and resets ──────────────────────────────


def test_ac5_a_po_unblock_lifts_the_stop_and_earlier_failures_no_longer_count():
    gw = FakeGateway()
    gw.failure(5, 4)
    gw.failure(6, 3)
    gw.failure(7, 2, stop=True)
    gw.unblock(7, 1)

    assert check(gw)["result"] == "clear"
    assert check(gw)["count"] == 0
    assert record(gw, 8)["reached"] is False


def test_ac5_failures_after_the_unblock_count_toward_the_next_stop():
    gw = FakeGateway()
    gw.failure(7, 5, stop=True)
    gw.unblock(7, 4)
    gw.failure(5, 3)
    gw.failure(6, 2)

    out = record(gw, 8)

    assert out["reached"] is True and [s["issue"] for s in out["sessions"]] == [5, 6, 8]


def test_ac5_a_closed_stop_issue_keeps_its_restart_cutoff():
    # Codex finding on #643: failures on #5 and #6, the stop on #7, the PO's /unblock on #7, then #7 closes.
    gw = FakeGateway()
    gw.failure(5, 6)
    gw.failure(6, 5)
    gw.failure(7, 4, stop=True)
    gw.unblock(7, 3)
    gw.close(7)

    out = record(gw, 8)

    assert out["reached"] is False and out["count"] == 1 and [s["issue"] for s in out["sessions"]] == [8]
    assert check(gw)["result"] == "clear" and check(gw)["count"] == 0


def test_ac5_a_closed_issue_holds_the_stop_but_its_failures_do_not_count():
    # Issue #1107: closing the stop issue no longer ends the stop; its session-failed markers still do not count.
    gw = FakeGateway()
    gw.failure(5, 3)
    gw.failure(6, 2.5)
    gw.failure(7, 2, stop=True)  # no /unblock, then #7 closes
    gw.failure(9, 1)
    gw.close(9)
    gw.close(7)

    out = check(gw)

    assert out["result"] == "holds" and out["stop_issue"] == 7 and [s["issue"] for s in out["sessions"]] == [5, 6]


# ── Issue #1107: a stop on a closed issue holds until the PO's /unblock ──────


def test_1107_a_stop_marker_on_a_closed_issue_holds_and_names_the_closed_issue():
    gw = FakeGateway()
    gw.failure(7, 30, stop=True)  # older than the 24-hour window: the stop still holds
    gw.close(7, hours_ago=29)

    result = failure_stop.check(gw, settings=settings(), env=env(), now=NOW)  # type: ignore[arg-type]

    assert result.result == "holds" and result.exit_code == 1 and result.fields["action"] == "stop"
    assert result.fields["stop_issue"] == 7 and result.fields["stop_url"] == "https://github.com/o/r/issues/7#c0"
    assert gw.closed_since == [at(7 * 24)]  # the closed-issue read looks back STOP_HOLD_DAYS
    assert failure_stop.STOP_HOLD_DAYS == 7


def test_1107_a_stop_on_a_closed_issue_blocks_the_next_stop_record():
    gw = FakeGateway()
    gw.failure(7, 4, stop=True)
    gw.close(7)
    gw.failure(5, 2)
    gw.failure(6, 1)

    out = record(gw, 8)

    assert out["holds"] is True and out["reached"] is False


def test_1107_a_po_unblock_after_the_marker_on_a_closed_issue_clears():
    gw = FakeGateway()
    gw.failure(5, 6)
    gw.failure(7, 4, stop=True)
    gw.close(7, hours_ago=3.5)
    assert check(gw)["result"] == "holds"
    gw.unblock(7, 3)  # the PO's /unblock on the closed issue

    out = check(gw)

    assert out["result"] == "clear" and out["count"] == 0


@pytest.mark.parametrize("login,body,hours_ago", [
    ("someone-else", "/unblock", 1),   # not the PO
    (PO, "please /unblock", 1),         # not a standalone line
    (PO, "/unblock", 3),                # before the marker
])
def test_1107_another_authors_or_an_earlier_unblock_on_a_closed_issue_does_not_clear(login, body, hours_ago):
    gw = FakeGateway()
    gw.unblock(7, hours_ago, body=body, login=login)
    gw.failure(7, 2, stop=True)
    gw.close(7)

    assert check(gw)["result"] == "holds"


def test_1107_a_marker_pasted_by_another_author_on_a_closed_issue_is_ignored():
    gw = FakeGateway()
    gw.failure(7, 2, stop=True, login="someone-else")
    gw.failure(8, 3, stop=True)
    gw.unblock(8, 1)
    gw.close(7)
    gw.close(8)

    assert check(gw)["result"] == "clear"
    gw.failure(9, 2, stop=True)
    gw.close(9)
    assert check(gw)["result"] == "holds" and check(gw)["stop_issue"] == 9


def test_1107_a_failing_closed_read_with_a_closed_stop_is_unreadable():
    gw = FakeGateway()
    gw.failure(7, 30, stop=True)
    gw.close(7, hours_ago=29)
    assert check(gw)["result"] == "holds"
    gw.fail_closed = True

    result = failure_stop.check(gw, settings=settings(), env=env(), now=NOW)  # type: ignore[arg-type]

    assert result.result == "unreadable" and result.exit_code == 3 and result.fields["action"] == "fail"


def test_1107_failing_comments_of_a_closed_stop_issue_are_unreadable():
    gw = FakeGateway()
    gw.failure(7, 30, stop=True)
    gw.close(7, hours_ago=29)
    assert check(gw)["result"] == "holds"
    gw.fail_comments.add(7)

    assert check(gw)["result"] == "unreadable"


@pytest.mark.parametrize("comment_hours_ago", [None, 24])
def test_1107_an_issue_closed_more_than_seven_days_ago_holds_nothing(comment_hours_ago):
    # Since #1145 only without the label (with it: test_1145_ac1).
    # None: the list leaves it out; 24: a later comment brings it into the list, but it closed before the lookback.
    gw = FakeGateway()
    gw.failure(7, 9 * 24, stop=True)
    gw.close(7, hours_ago=8 * 24)
    if comment_hours_ago is not None:
        gw.comment(7, "a late note", comment_hours_ago, login="someone-else")

    assert check(gw)["result"] == "clear"


# ── Issue #1145: a labelled stop holds however long ago its issue closed ─────


def old_stop(days: int = 8) -> FakeGateway:
    """A stop on #7, closed ``days`` days ago, that carries the label and has no ``/unblock``."""
    gw = FakeGateway()
    gw.failure(7, days * 24 + 1, stop=True)
    gw.close(7, hours_ago=days * 24)
    gw.label(7)
    return gw


@pytest.mark.parametrize("days", [8, 60])
def test_1145_ac1_a_labelled_stop_on_an_issue_closed_long_ago_holds(days):
    result = failure_stop.check(old_stop(days), settings=settings(), env=env(), now=NOW)  # type: ignore[arg-type]

    assert result.result == "holds" and result.exit_code == 1 and result.fields["action"] == "stop"
    assert result.fields["stop_issue"] == 7 and result.fields["stop_url"] == "https://github.com/o/r/issues/7#c0"
    assert "on #7 (https://github.com/o/r/issues/7#c0)" in result.fields["message"]


def test_1145_ac2_the_pos_unblock_on_the_old_issue_clears_and_resets_the_count():
    gw = old_stop()
    gw.failure(5, 4)
    gw.failure(6, 3)
    gw.unblock(7, 2)

    out = check(gw)

    assert out["result"] == "clear" and out["count"] == 0
    assert record(gw, 8)["reached"] is False


@pytest.mark.parametrize("login,body,hours_ago", [
    ("someone-else", "/unblock", 1),   # not the PO
    (PO, "please /unblock", 1),         # not a line of its own
    (PO, "/unblock", 9 * 24),           # before the marker
])
def test_1145_ac2_another_unblock_does_not_lift_a_labelled_stop(login, body, hours_ago):
    gw = old_stop()
    gw.unblock(7, hours_ago, body=body, login=login)

    assert check(gw)["result"] == "holds"


def test_1145_ac2_a_marker_pasted_by_another_author_on_a_labelled_issue_holds_nothing():
    gw = FakeGateway()
    gw.failure(7, 9 * 24, stop=True, login="someone-else")
    gw.close(7, hours_ago=8 * 24)
    gw.label(7)

    assert check(gw)["result"] == "clear"


def test_1145_ac3_record_adds_the_label_only_when_the_stop_is_reached():
    gw = FakeGateway()
    gw.failure(5, 2)
    assert record(gw, 7)["reached"] is False and gw.label_writes == []
    gw.failure(6, 1)

    assert record(gw, 7)["reached"] is True

    assert gw.issue_labels(7) == [LABEL]  # created in the repository first, then added


@pytest.mark.parametrize("closed", [False, True])
def test_1145_ac3_check_labels_a_holding_stop_that_has_no_label(closed):
    gw = FakeGateway()
    gw.failure(7, 3, stop=True)
    if closed:
        gw.close(7)

    assert check(gw)["result"] == "holds" and gw.issue_labels(7) == [LABEL]
    gw.label_writes.clear()
    assert check(gw)["result"] == "holds" and gw.label_writes == []  # already there: nothing to write


def test_1145_ac3_a_dry_run_reads_and_writes_no_label():
    gw = FakeGateway()
    gw.failure(7, 3, stop=True)
    options: dict[str, Any] = {"dry_run": True, "settings": settings(), "env": env("1"), "now": NOW}

    failure_stop.check(gw, **options)  # type: ignore[arg-type]
    failure_stop.record(gw, 8, "implement", RUN.format(1), **options)  # type: ignore[arg-type]

    assert gw.label_writes == [] and gw.label_lists == []


def test_1145_ac4_a_failed_label_write_changes_no_decision_and_is_tried_again():
    gw = FakeGateway()
    gw.fail_label_writes = True

    out = record(gw, 7, threshold="1")

    assert out["result"] == "recorded" and out["reached"] is True and "action=failure-stop" in out["marker"]
    assert f"the label {LABEL} could not be added to #7" in out["message"] and "HTTP 502" in out["message"]

    gw.failure(7, 1, stop=True)
    out = check(gw)
    assert out["result"] == "holds" and f"the label {LABEL} could not be added to #7" in out["message"]

    gw.fail_label_writes = False
    out = check(gw)
    assert out["result"] == "holds" and "could not be" not in out["message"] and gw.issue_labels(7) == [LABEL]


@pytest.mark.parametrize("unblock_hours_ago,kept", [(1, True), (24, True), (25, False)])
def test_1145_ac5_the_label_goes_24_hours_after_the_unblock(unblock_hours_ago, kept):
    gw = old_stop()
    gw.unblock(7, unblock_hours_ago)

    assert check(gw)["result"] == "clear"

    assert gw.issue_labels(7) == ([LABEL] if kept else [])


def test_1145_ac5_a_second_stop_after_a_lifted_one_keeps_the_label():
    gw = old_stop(60)
    gw.unblock(7, 50 * 24)
    gw.failure(7, 40 * 24, stop=True)

    assert check(gw)["result"] == "holds" and gw.issue_labels(7) == [LABEL]


@pytest.mark.parametrize("comment", ["none", "a note", "another author's marker"])
def test_1145_ac5_a_label_without_a_marker_of_the_dispatcher_is_removed(comment):
    gw = FakeGateway()
    gw.issues[7] = {"number": 7, "title": "Story 7"}
    if comment == "a note":
        gw.comment(7, "a note", 1)
    elif comment != "none":
        gw.failure(7, 1, stop=True, login="someone-else")
    gw.label(7)

    assert check(gw)["result"] == "clear" and gw.issue_labels(7) == []


def test_1145_ac5_a_failed_removal_is_only_named():
    gw = old_stop()
    gw.unblock(7, 25)
    gw.fail_label_writes = True

    result = failure_stop.check(gw, settings=settings(), env=env(), now=NOW)  # type: ignore[arg-type]

    assert result.result == "clear" and result.exit_code == 0 and result.fields["action"] == "continue"
    assert f"the label {LABEL} could not be removed from #7" in result.fields["message"]


@pytest.mark.parametrize("break_it", ["listing", "comments"])
def test_1145_ac6_an_unreadable_label_listing_or_labelled_issue_fails_closed(break_it):
    gw = old_stop()
    if break_it == "listing":
        gw.fail_label_list = True
    else:
        gw.fail_comments.add(7)

    result = failure_stop.check(gw, settings=settings(), env=env(), now=NOW)  # type: ignore[arg-type]

    assert result.result == "unreadable" and result.exit_code == 3 and result.fields["action"] == "fail"
    assert gw.label_writes == []


def test_1145_ac7_old_closed_issues_without_the_label_are_not_read():
    gw = old_stop()
    for number in range(20, 40):
        gw.failure(number, 30 * 24, stop=True)
        gw.close(number, hours_ago=29 * 24)
    gw.failure(5, 1)

    assert check(gw)["result"] == "holds"

    assert sorted(gw.reads) == [5, 7] and gw.label_lists == [LABEL]


def test_a_recently_closed_issue_that_cannot_be_read_fails_closed():
    gw = FakeGateway()
    gw.failure(5, 1)
    gw.fail_closed = True

    result = failure_stop.check(gw, settings=settings(), env=env(), now=NOW)  # type: ignore[arg-type]

    assert result.result == "unreadable" and result.exit_code == 3 and "recently closed issues" in result.error


@pytest.mark.parametrize("login,body", [
    ("someone-else", "/unblock"),         # not the PO
    (PO, "please /unblock"),               # not a standalone line
    (PO, "/unblock now"),
])
def test_ac5_an_unblock_by_another_author_or_not_standalone_does_not_lift(login, body):
    gw = FakeGateway()
    gw.failure(7, 2, stop=True)
    gw.unblock(7, 1, body=body, login=login)

    assert check(gw)["result"] == "holds"


def test_ac5_an_unblock_on_another_issue_does_not_lift():
    gw = FakeGateway()
    gw.failure(7, 2, stop=True)
    gw.failure(5, 3)
    gw.unblock(5, 1)

    assert check(gw)["result"] == "holds"


def test_ac5_an_unblock_before_the_stop_does_not_lift():
    gw = FakeGateway()
    gw.unblock(7, 3)
    gw.failure(7, 2, stop=True)

    assert check(gw)["result"] == "holds"


def test_a_standalone_unblock_line_inside_a_longer_po_reply_lifts():
    gw = FakeGateway()
    gw.failure(7, 2, stop=True)
    gw.unblock(7, 1, body="Token rotated.\n/unblock")

    assert check(gw)["result"] == "clear"


def test_a_stop_issue_in_neither_list_drops_out_of_the_read():
    gw = FakeGateway()
    gw.failure(7, 2, stop=True)
    del gw.issues[7]

    assert check(gw)["result"] == "clear"


# ── AC 6: the threshold setting ──────────────────────────────────────────────


@pytest.mark.parametrize("value", [None, "", "abc", "0", "-1", "2.5", "3 ", " 3", "+3", "3\n"])
def test_ac6_unset_empty_or_invalid_threshold_is_invalid_exit_2(value):
    gw = FakeGateway()
    result = failure_stop.check(gw, settings=settings(), env=env(value), now=NOW)  # type: ignore[arg-type]

    assert result.result == "invalid" and result.exit_code == 2
    assert "FAILED_SESSIONS_STOP_THRESHOLD" in (result.error or "")
    assert gw.reads == []


def test_ac6_invalid_threshold_on_record_still_returns_the_session_failed_marker():
    out = record(FakeGateway(), threshold="abc")

    assert out["result"] == "invalid" and out["exit"] == 2 and "action=session-failed" in out["marker"]


def test_ac6_a_changed_threshold_takes_effect_on_the_next_read():
    gw = FakeGateway()
    gw.failure(5, 2)
    gw.failure(6, 1)

    assert record(gw, 7, threshold="4")["reached"] is False
    assert record(gw, 7, threshold="3")["reached"] is True
    assert record(gw, 7, threshold="1")["reached"] is True


# ── AC 7: own account only, fail closed ──────────────────────────────────────


def test_ac7_markers_from_another_author_neither_count_nor_stop():
    gw = FakeGateway()
    gw.failure(5, 3, login="intruder")
    gw.failure(6, 2, login="intruder")
    gw.failure(7, 1, login="intruder", stop=True)

    out = check(gw)

    assert out["result"] == "clear" and out["count"] == 0
    assert record(gw, 8)["reached"] is False


@pytest.mark.parametrize("break_it", ["login", "empty-login", "issues", "comments"])
def test_ac7_an_unreadable_list_or_login_fails_closed(break_it):
    gw = FakeGateway()
    gw.failure(5, 1)
    if break_it == "login":
        gw.login = GatewayError("resolve login", "HTTP 401")
    elif break_it == "empty-login":
        gw.login = ""
    elif break_it == "issues":
        gw.fail_issues = True
    else:
        gw.fail_comments.add(5)

    result = failure_stop.check(gw, settings=settings(), env=env(), now=NOW)  # type: ignore[arg-type]

    assert result.result == "unreadable" and result.exit_code == 3 and result.error
    out = record(gw)
    assert out["result"] == "unreadable" and out["exit"] == 3 and "action=session-failed" in out["marker"]


# ── CLI ──────────────────────────────────────────────────────────────────────


def run_cli(gw: FakeGateway, capsys, monkeypatch, *argv: str, threshold: str = "3") -> tuple[int, dict[str, Any]]:
    monkeypatch.setenv("FAILED_SESSIONS_STOP_THRESHOLD", threshold)
    monkeypatch.setenv("DECISION_BLOCKER_PO_LOGIN", PO)
    monkeypatch.setenv("FAILURE_STOP_NOW", NOW.strftime("%Y-%m-%dT%H:%M:%SZ"))  # the CLI reads the real clock otherwise
    rc = dispatcher_main(["failure-stop", *argv, "--repo", "o/r"], gateway_factory=lambda _repo: gw,  # type: ignore[arg-type, return-value]
                         settings=settings())
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1
    return rc, json.loads(lines[0])


def test_cli_check_prints_one_json_line_with_the_contract_fields(capsys, monkeypatch):
    gw = FakeGateway()
    gw.failure(5, 1)

    rc, out = run_cli(gw, capsys, monkeypatch, "check", "--json")

    assert rc == 0 and out["block"] == "failure-stop" and out["result"] == "clear"
    assert {"result", "threshold", "count", "window_hours", "sessions"} <= out.keys()
    assert set(out["sessions"][0]) >= {"issue", "step", "run_url", "at"}


def test_cli_check_holds_exits_1(capsys, monkeypatch):
    gw = FakeGateway()
    gw.failure(7, 1, stop=True)

    assert run_cli(gw, capsys, monkeypatch, "check")[0] == 1


def test_cli_record_prints_the_marker(capsys, monkeypatch):
    rc, out = run_cli(FakeGateway(), capsys, monkeypatch, "record", "--issue", "7", "--step", "refine",
                      "--run-url", RUN.format(1), threshold="1")

    assert rc == 0 and out["reached"] is True and "action=failure-stop issue=7" in out["marker"]


@pytest.mark.parametrize("argv", [
    ["record", "--issue", "7", "--step", "merge", "--run-url", RUN.format(1)],
    ["record", "--issue", "7", "--step", "cleanup", "--run-url", RUN.format(1)],
    ["record", "--issue", "7", "--step", "implement", "--run-url", "not a url"],
    ["record", "--issue", "0", "--step", "implement", "--run-url", RUN.format(1)],
    ["record", "--step", "implement", "--run-url", RUN.format(1)],
])
def test_cli_invalid_record_arguments_exit_2(capsys, monkeypatch, argv):
    rc, out = run_cli(FakeGateway(), capsys, monkeypatch, *argv)

    assert rc == 2 and out["result"] == "invalid"


@pytest.mark.parametrize("operation", [["check"], ["record", "--issue", "7", "--step", "implement",
                                                   "--run-url", RUN.format(1)]])
def test_cli_dry_run_reads_and_records_nothing(capsys, monkeypatch, operation):
    gw = FakeGateway()
    gw.failure(7, 1, stop=True)

    rc, out = run_cli(gw, capsys, monkeypatch, *operation, "--dry-run")

    assert rc == 0 and out["result"] == "dry-run" and gw.reads == []
    assert out.get("marker", "") == ""


# ── #770: the decision the dispatcher script applies ────────────────────────


def test_check_decides_continue_stop_or_fail_with_its_log_line():
    clear = failure_stop._decide_check(failure_stop.StopResult(
        "check", "clear", fields={"count": 1, "threshold": 3, "window_hours": 24}))
    assert clear.fields["action"] == "continue"
    assert clear.fields["message"] == "[FAILURE STOP] clear: 1 of 3 failed sessions in the last 24 hours"

    holds = failure_stop._decide_check(failure_stop.StopResult("check", "holds", fields={
        "count": 3, "threshold": 3, "window_hours": 24, "stop_issue": 7, "stop_url": None}))
    assert holds.fields["action"] == "stop"
    assert holds.fields["message"].endswith("on #7 (the failure-stop comment)")

    bad = failure_stop._decide_check(failure_stop.StopResult("check", "invalid", error="x is not set", fields={}))
    assert bad.fields["action"] == "fail"
    assert bad.fields["message"] == "[FAILURE STOP ERROR] x is not set — starting nothing"

    unread = failure_stop._decide_check(failure_stop.StopResult("check", "unreadable", error="down", fields={}))
    assert unread.fields["action"] == "fail" and "could not be read (down)" in unread.fields["message"]


def test_record_that_reaches_the_stop_carries_the_notice_and_the_slack_event():
    result = failure_stop._decide_record(5, "implement", "o/r", failure_stop.StopResult("record", "recorded", fields={
        "count": 2, "threshold": 2, "window_hours": 24, "reached": True,
        "sessions": [{"issue": 4, "step": "implement"}, {"issue": 5, "step": "implement"}]}))
    f = result.fields
    assert f["message"] == "[FAILURE STOP] recorded the failed /implement for #5: 2 of 2 in the last 24 hours"
    assert "stop recorded on #5" in f["notice"]
    event = f["event"]
    assert event["settings_url"] == "https://github.com/o/r/settings/variables/actions"
    assert [s["issue_url"] for s in event["sessions"]] == ["https://github.com/o/r/issues/4",
                                                           "https://github.com/o/r/issues/5"]
    assert event["restart"].startswith("Fix the cause first. Next step: reply `/unblock` on #5")
    assert event["restart"].endswith("https://github.com/o/r/issues/5")


def test_record_below_the_threshold_or_unreadable_carries_no_event():
    below = failure_stop._decide_record(5, "review", "o/r", failure_stop.StopResult("record", "recorded", fields={
        "count": 1, "threshold": 2, "window_hours": 24, "reached": False, "sessions": []}))
    assert "event" not in below.fields and "notice" not in below.fields
    unread = failure_stop._decide_record(5, "review", "o/r", failure_stop.StopResult(
        "record", "unreadable", error="down", fields={"reached": False}))
    assert unread.fields["message"].startswith("[FAILURE STOP ERROR] could not count the failed /review for #5 (down)")
