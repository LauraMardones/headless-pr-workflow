"""The ``catch_all_wait`` event queued by ``hpw dispatcher catch-all-age --queue`` (issue #1014, Feature #912, F16.3)."""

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
from headless_pr_workflow.dispatcher import catch_all_age, cli, placement_step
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


def queue_run(gw, cap, *args):
    now = datetime.fromisoformat(NOW.replace("Z", "+00:00"))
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
    got = {r["issue"]: r["key"] for r in records(state)}
    assert got == {950: "catch_all_wait:950:2026-12-14T08:00:00Z", 823: "catch_all_wait:823:2026-12-14T10:00:00Z",
                   738: "catch_all_wait:738:2026-12-05T09:12:00Z", 980: "catch_all_wait:980:2026-12-07T06:00:00Z"}
    kinds = {r["issue"]: json.loads(r["context"])["kind"] for r in records(state)}
    assert kinds == {950: "unsorted", 823: "unanswered", 738: "waits-for-spec", 980: "unanswered"}


def test_queue_skips_an_unsent_item_whatever_its_age(state):
    for kind in ("awaiting-delivery", "missed-delivery"):
        item = {"issue": 970, "kind": kind, "since": "2026-12-01T00:00:00Z", "days": 20, "title": "t", "spec": {}}
        catch_all_age.queue({"result": "listed", "items": [item]}, "o/r", now=datetime.fromisoformat("2026-12-21T12:00:00+00:00"))
    assert records(state) == []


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
