"""The ``catch_all_wait``, ``catch_all_overdue`` and ``placement_list_missed`` events queued by ``hpw dispatcher catch-all-age --queue`` (issues #1014, #1180)."""

# The fake gateway of test_dispatcher_catch_all_age.py and the real ``scripts/dispatcher-notify-retry.sh register`` on a
# temporary state directory; "now" is 2026-12-21T12:00:00Z. The real ``scripts/hpw`` serves the state and PO-login reads.

from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from headless_pr_workflow import next_step
from headless_pr_workflow.dispatcher import catch_all_age, cli, notify, placement_step
from tests.dispatcher_fakes import needs_tools
from tests.test_dispatcher_catch_all_age import BLOCKER, NOW, SORT, add, gw, listed, say, unanswered, waiting, weekly  # noqa: F401
from tests.test_dispatcher_facts_block import PO

pytestmark = needs_tools

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG = REPO_ROOT / "docs" / "DISPATCHER-CONFIG.md"
FIELDS = {"issue", "issue_title", "issue_url", "kind", "since", "days", "next_step"}


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setenv("DISPATCHER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("HPW_BIN", str(REPO_ROOT / "scripts" / "hpw"))
    monkeypatch.setenv("DECISION_BLOCKER_PO_LOGIN", PO)
    return tmp_path / "o" / "r" / "actionable-events"


def records(state: Path) -> list[dict]:
    return [json.loads(line) for line in state.read_text().splitlines()] if state.exists() else []


def queue_run(gw, cap, *args, at=NOW):
    now = datetime.fromisoformat(at.replace("Z", "+00:00"))
    real_run, real_queue = catch_all_age.run, catch_all_age.queue
    catch_all_age.run = lambda g, r: real_run(g, r, now=now)
    catch_all_age.queue = lambda o, r, **kw: real_queue(o, r, now=now, **kw)
    try:
        rc = cli.main(["catch-all-age", "--repo", "o/r", *args], gateway_factory=lambda repo: gw)
    finally:
        catch_all_age.run, catch_all_age.queue = real_run, real_queue
    return rc, cap.readouterr()


def three_kinds(gw):
    add(gw, 950, "2026-12-14T08:00:00Z")  # unsorted, 7d
    add(gw, 951, "2026-12-18T08:00:00Z")  # unsorted, 3d: listed, under the 5-day bound
    unanswered(gw, 823, "2026-12-14T10:00:00Z")  # 7d
    waiting(gw, 738, "2026-12-04T00:00:00Z", "2026-12-05T09:12:00Z", "2026-12-05T10:00:00Z")  # 16d
    waiting(gw, 739, "2026-12-04T00:00:00Z", "2026-12-06T09:12:00Z", "2026-12-06T10:00:00Z",
            step="reply `review and merge the spec PR` on #640 on GitHub; then it resumes.")  # fmt: skip
    gw.spec_prs[640] = None


def test_each_kind_over_the_bound_registers_one_event_and_the_younger_item_none(gw, state, capsys):
    three_kinds(gw)
    rc, out = queue_run(gw, capsys, "--queue")
    got = {r["issue"]: r for r in records(state)}
    assert rc == 0 and set(got) == {738, 739, 823, 950}  # 951 is listed at 3d and not queued
    assert out.out.count(" too long") == 1 and "#951 unsorted 3d" in out.out
    for number, record in got.items():
        context = json.loads(record["context"])
        assert record["key"] == f"catch_all_wait:{number}:{record['since']}" and record["event"] == "catch_all_wait"
        assert set(context) == FIELDS and context["issue"] == number and context["issue_title"] == f"Title {number}"
        assert context["issue_url"] == f"https://github.com/o/r/issues/{number}" and context["since"] == record["since"]
    assert (json.loads(got[823]["context"])["days"], json.loads(got[738]["context"])["days"]) == (7, 16)


def test_the_next_step_of_each_kind_is_rendered_and_parses(gw, state, capsys):
    three_kinds(gw)
    queue_run(gw, capsys, "--queue")
    steps = {r["issue"]: next_step.parse("Next step: " + json.loads(r["context"])["next_step"]) for r in records(state)}
    assert (steps[823].command, steps[823].number, steps[823].where) == ("/unblock", 823, "a reply on GitHub")
    assert (steps[950].command, steps[950].number, steps[950].where) == ("/catch-all-sort", 950, "Claude Code")
    assert (steps[738].command, steps[738].number) == ("/spec", 418)
    assert (steps[739].command, steps[739].number, steps[739].where) == ("review and merge the spec PR", 640, "a reply on GitHub")


def test_a_later_run_queues_nothing_new_and_a_new_since_is_a_new_event(gw, state, capsys):
    unanswered(gw, 823, "2026-12-14T10:00:00Z")
    queue_run(gw, capsys, "--queue")
    queue_run(gw, capsys, "--queue")
    assert [r["key"] for r in records(state)] == ["catch_all_wait:823:2026-12-14T10:00:00Z"]
    gw.comments[823][-1]["created_at"] = "2026-12-15T10:00:00Z"  # a later blocker on the same issue
    queue_run(gw, capsys, "--queue")
    assert [r["key"] for r in records(state)] == ["catch_all_wait:823:2026-12-14T10:00:00Z", "catch_all_wait:823:2026-12-15T10:00:00Z"]


def test_without_queue_or_with_dry_run_nothing_is_registered(gw, state, capfd):
    unanswered(gw, 823, "2026-12-14T10:00:00Z")
    queue_run(gw, capfd)
    _, out = queue_run(gw, capfd, "--queue", "--dry-run")
    assert records(state) == [] and "[DRY RUN] Would register actionable event: catch_all_wait:823:2026-12-14T10:00:00Z" in out.err


def test_an_unreadable_read_queues_nothing(state, capsys):
    catch_all_age.queue({"result": "unreadable", "items": [], "error": "x"}, "o/r")
    assert records(state) == []


def test_a_failed_registration_warns_and_the_rule_still_exits_zero(gw, state, capfd, monkeypatch):
    unanswered(gw, 823, "2026-12-14T10:00:00Z")
    monkeypatch.setattr(catch_all_age, "RETRY_SCRIPT", Path("/nonexistent/retry.sh"))
    rc, out = queue_run(gw, capfd, "--queue")
    assert rc == 0 and "[CATCH-ALL AGE] Warning: could not register catch_all_wait:823:2026-12-14T10:00:00Z" in out.err


def test_exactly_120_hours_is_not_over_the_bound(gw, state, capsys):
    unanswered(gw, 823, "2026-12-16T12:00:00Z")  # 120h: not listed, not queued
    unanswered(gw, 824, "2026-12-16T11:59:00Z")  # 120h 1m: listed (0 whole days over 4) and queued
    queue_run(gw, capsys, "--queue")
    assert [r["issue"] for r in records(state)] == [824]


def test_the_doc_has_the_catch_all_wait_row_and_keeps_the_other_rows():
    text = CONFIG.read_text()
    assert "| `catch_all_wait` |" in text and "catch_all_wait:<issue>:<since>" in text
    base = subprocess.run(["git", "show", "origin/main:docs/DISPATCHER-CONFIG.md"], cwd=REPO_ROOT, capture_output=True, text=True)
    if base.returncode != 0:
        pytest.skip("origin/main is not available")
    rows = [line for line in base.stdout.splitlines() if line.startswith("| `") and "` |" in line[:40]]
    assert rows and all(row in text.splitlines() for row in rows)


# ── unsent and delivered placement questions (#1179, Feature #1163 → F19.2) ─────────────────────────────────────────


def test_an_unsent_row_queues_none_and_the_other_kinds_one_each_a_list_row_keyed_by_its_first_list(gw, state, capsys,
                                                                                                    monkeypatch):
    monkeypatch.setattr(placement_step, "run", lambda *a, **kw: None)  # the fixture's lists only, whatever the clock
    weekly(gw, 970, "2026-12-15T12:00:00Z")  # awaiting-delivery, 6 days
    weekly(gw, 971, "2026-12-14T11:00:00Z")  # missed-delivery, 7 days and one hour
    add(gw, 950, "2026-12-14T08:00:00Z")  # unsorted, 7d
    weekly(gw, 823, "2026-12-14T10:00:00Z", BLOCKER + "\nDelivery: immediate — outage: the build is down")
    waiting(gw, 738, "2026-12-04T00:00:00Z", "2026-12-05T09:12:00Z", "2026-12-05T10:00:00Z")  # waits-for-spec
    weekly(gw, 980, "2026-12-01T00:00:00Z")
    listed(gw, "2026-W50", "980", "2026-12-07T06:00:00Z")
    listed(gw, "2026-W51", "980", "2026-12-14T06:00:00Z")
    rc, out = queue_run(gw, capsys, "--queue")
    assert rc == 0 and "#970 awaiting-delivery 6d" in out.out and "#971 missed-delivery 7d" in out.out
    waits = [r for r in records(state) if r["event"] == "catch_all_wait"]
    got = {r["issue"]: r["key"] for r in waits}
    assert got == {950: "catch_all_wait:950:2026-12-14T08:00:00Z", 823: "catch_all_wait:823:2026-12-14T10:00:00Z",
                   738: "catch_all_wait:738:2026-12-05T09:12:00Z"}  # 980, first delivered by a list: #1180's reminder
    kinds = {r["issue"]: json.loads(r["context"])["kind"] for r in waits}
    assert kinds == {950: "unsorted", 823: "unanswered", 738: "waits-for-spec"}
    overdue = [json.loads(r["context"]) for r in records(state) if r["event"] == "catch_all_overdue"]
    assert [(c["week"], [row["issue"] for row in c["rows"]]) for c in overdue] == [("2026-W50", [980])]


def test_queue_skips_an_unsent_item_whatever_its_age(state):
    for kind in ("awaiting-delivery", "missed-delivery"):
        item = {"issue": 970, "kind": kind, "since": "2026-12-01T00:00:00Z", "days": 20, "title": "t", "spec": {}}
        catch_all_age.queue({"result": "listed", "items": [item]}, "o/r", now=datetime.fromisoformat("2026-12-21T12:00:00+00:00"))
    assert [r for r in records(state) if r["event"] == "catch_all_wait"] == []  # the missed row: #1180's weekly warning


def test_the_docs_name_the_five_kinds_their_details_and_which_queue_the_event():
    row = next(line for line in CONFIG.read_text().splitlines() if line.startswith("| `catch_all_wait` |"))
    assert all(f"`{kind}`" in row for kind in ("unsorted", "unanswered", "waits-for-spec", "awaiting-delivery", "missed-delivery"))
    assert "first delivery" in row and "queues none" in row
    command = (REPO_ROOT / "docs" / "commands" / "dispatcher-catch-all-age.md").read_text()
    kinds = {line.split("|")[1].strip(): line for line in command.splitlines() if line.startswith("| `")}
    assert set(kinds) >= {"`unsorted`", "`awaiting-delivery`", "`missed-delivery`", "`unanswered`", "`waits-for-spec`"}
    assert kinds["`awaiting-delivery`"].rstrip().endswith("| no |") and kinds["`missed-delivery`"].rstrip().endswith("| no |")
    assert all(kinds[k].rstrip().split("|")[-2].strip().startswith("yes") for k in ("`unsorted`", "`unanswered`", "`waits-for-spec`"))
    for detail in ("`no list yet`", "`no list within 168 hours`", "`list <YYYY-Www> <list comment URL>`",
                   "`escalated <escalation comment URL>`", "first delivery"):
        assert detail in command, detail


# ── the combined reminder and the missed-list warning (#1180, Feature #1163 → F19.2–F19.4) ───────────────────────────


ROW = {"issue", "title", "url", "days", "since"}


@pytest.fixture
def lists_only(monkeypatch):
    monkeypatch.setattr(placement_step, "run", lambda *a, **kw: None)  # the fixture's lists only, whatever the clock


def two_rows(gw, at="2026-12-16T11:59:00Z"):
    weekly(gw, 980, "2026-12-14T00:00:00Z")
    weekly(gw, 981, "2026-12-15T00:00:00Z")
    return listed(gw, "2026-W51", "980,981", at)


def events(state, event):
    return [r for r in records(state) if r["event"] == event]


def test_two_rows_of_one_list_over_120_hours_get_one_reminder_and_no_wait_event(gw, state, capsys, lists_only):
    url = two_rows(gw)  # 120 hours and one minute before now
    rc, _ = queue_run(gw, capsys, "--queue")
    [record] = events(state, "catch_all_overdue")
    context = json.loads(record["context"])
    assert rc == 0 and events(state, "catch_all_wait") == [] and record["key"] == "catch_all_overdue:538:2026-W51"
    assert (record["issue"], record["since"]) == (538, "2026-W51") and set(context) == {"week", "list_url", "count", "rows", "next_step"}
    assert (context["week"], context["list_url"], context["count"]) == ("2026-W51", url, 2)
    assert [set(r) for r in context["rows"]] == [ROW, ROW] and [(r["issue"], r["days"], r["since"]) for r in context["rows"]] == [
        (980, 5, "2026-12-16T11:59:00Z"), (981, 5, "2026-12-16T11:59:00Z")]  # fmt: skip
    assert context["rows"][0]["url"] == "https://github.com/o/r/issues/980" and context["rows"][0]["title"] == "Title 980"
    step = next_step.parse("Next step: " + context["next_step"])
    assert (step.command, step.number, step.where) == ("#<n>: Decision <letter>", 538, "a reply on GitHub")
    assert context["next_step"] == placement_step.next_step()


@pytest.mark.parametrize("at", ["2026-12-16T12:00:00Z", "2026-12-16T13:00:00Z"])  # exactly 120 hours, 119 hours
def test_a_list_at_or_under_120_hours_registers_nothing(gw, state, capsys, lists_only, at):
    two_rows(gw, at)
    queue_run(gw, capsys, "--queue")
    assert records(state) == []


def test_a_second_run_a_later_list_and_an_answer_register_no_second_reminder(gw, state, capsys, lists_only):
    two_rows(gw)
    queue_run(gw, capsys, "--queue")
    queue_run(gw, capsys, "--queue")
    listed(gw, "2026-W52", "980,981", "2026-12-21T06:00:00Z")  # a later list never moves the first delivery
    queue_run(gw, capsys, "--queue")
    say(gw, 980, "2026-12-21T09:00:00Z", "/unblock")
    queue_run(gw, capsys, "--queue")
    assert [r["key"] for r in records(state)] == ["catch_all_overdue:538:2026-W51"]


def test_a_row_first_delivered_by_the_blocker_or_an_escalation_keeps_its_wait_event(gw, state, capsys, lists_only):
    weekly(gw, 823, "2026-12-14T10:00:00Z", BLOCKER + "\nDelivery: immediate — outage: the build is down")
    weekly(gw, 985, "2026-12-10T00:00:00Z")
    say(gw, 985, "2026-12-15T00:00:00Z", "## Placement escalation\nDelivery: immediate — outage: the build is down\n")
    listed(gw, "2026-W52", "985", "2026-12-21T06:00:00Z")
    queue_run(gw, capsys, "--queue")
    assert [r["key"] for r in records(state)] == ["catch_all_wait:823:2026-12-14T10:00:00Z", "catch_all_wait:985:2026-12-15T00:00:00Z"]


@pytest.mark.parametrize("sorted_at, count", [("2026-12-14T13:00:00Z", 0), ("2026-12-14T12:00:00Z", 0),
                                              ("2026-12-14T11:59:00Z", 1)])  # 167 h, exactly 168 h, 168 h and one minute
def test_a_row_unsent_over_168_hours_registers_one_warning_for_the_run_week(gw, state, capsys, lists_only, sorted_at, count):
    weekly(gw, 971, sorted_at)
    queue_run(gw, capsys, "--queue")
    assert [r["key"] for r in records(state)] == ["placement_list_missed:538:2026-W52"] * count


def test_the_warning_names_each_missed_row_and_the_oldest_rows_next_step(gw, state, capsys, lists_only):
    weekly(gw, 972, "2026-12-12T00:00:00Z")  # 9 days
    weekly(gw, 971, "2026-12-10T00:00:00Z")  # 11 days: the oldest
    weekly(gw, 970, "2026-12-20T00:00:00Z")  # awaiting-delivery: not named
    queue_run(gw, capsys, "--queue")
    [record] = records(state)
    context = json.loads(record["context"])
    assert (record["event"], record["issue"], record["since"]) == ("placement_list_missed", 538, "2026-W52")
    assert set(context) == {"week", "count", "rows", "next_step"} and (context["week"], context["count"]) == ("2026-W52", 2)
    assert [(r["issue"], r["days"], r["since"]) for r in context["rows"]] == [
        (971, 11, "2026-12-10T00:00:00Z"), (972, 9, "2026-12-12T00:00:00Z")]  # fmt: skip
    assert all(set(r) == ROW for r in context["rows"])
    step = next_step.parse("Next step: " + context["next_step"])
    assert (step.command, step.number, step.where) == ("/unblock", 971, "a reply on GitHub")


def test_a_second_run_in_the_week_registers_no_warning_and_the_next_week_one(gw, state, capsys, lists_only):
    weekly(gw, 971, "2026-12-10T00:00:00Z")
    queue_run(gw, capsys, "--queue")
    queue_run(gw, capsys, "--queue", at="2026-12-27T23:00:00Z")  # Sunday of the same ISO week
    queue_run(gw, capsys, "--queue", at="2026-12-28T06:00:00Z")
    assert [r["key"] for r in records(state)] == ["placement_list_missed:538:2026-W52", "placement_list_missed:538:2026-W53"]


def test_dry_run_registers_neither_event(gw, state, capfd, lists_only):
    two_rows(gw)
    weekly(gw, 971, "2026-12-10T00:00:00Z")
    _, out = queue_run(gw, capfd, "--queue", "--dry-run")
    assert records(state) == []
    assert "Would register actionable event: catch_all_overdue:538:2026-W51" in out.err
    assert "Would register actionable event: placement_list_missed:538:2026-W52" in out.err


def test_a_failed_registration_of_either_event_only_warns(gw, state, capfd, monkeypatch, lists_only):
    two_rows(gw)
    weekly(gw, 971, "2026-12-10T00:00:00Z")
    monkeypatch.setattr(catch_all_age, "RETRY_SCRIPT", Path("/nonexistent/retry.sh"))
    rc, out = queue_run(gw, capfd, "--queue")
    assert rc == 0 and "[CATCH-ALL AGE] Warning: could not register catch_all_overdue:538:2026-W51" in out.err
    assert "[CATCH-ALL AGE] Warning: could not register placement_list_missed:538:2026-W52" in out.err


def test_the_builders_strip_the_label_and_carry_the_resolution_key_of_each_row():
    item = {"issue": 980, "title": "T", "days": 5, "since": "2026-12-16T11:59:00Z", "kind": "unanswered", "url": "u"}
    overdue = notify.catch_all_overdue_event("o/r", "2026-W51", "https://x/538#c", [item], "Next step: reply x").fields
    missed = notify.placement_list_missed_event("o/r", "2026-W52", [item], "Next step: reply y").fields
    row = {"issue": 980, "title": "T", "url": "https://github.com/o/r/issues/980", "days": 5, "since": "2026-12-16T11:59:00Z"}
    assert overdue == {"event": "catch_all_overdue", "context": {"week": "2026-W51", "list_url": "https://x/538#c", "count": 1,
                                                                 "rows": [row], "next_step": "reply x"}}  # fmt: skip
    assert missed == {"event": "placement_list_missed", "context": {"week": "2026-W52", "count": 1, "rows": [row],
                                                                    "next_step": "reply y"}}  # fmt: skip
