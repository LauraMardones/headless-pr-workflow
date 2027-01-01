"""The cleanup outcome and the cleanup retry in Python (issue #754, Epic #519, Feature #526).
"""

# ``cleanup_retry.decide_cleanup`` decides what follows a failed ``scripts/dispatcher-cleanup.sh``;
# ``cleanup_retry_issues`` and ``decide_cleanup_retry`` which labelled stories' pending summaries are retried and when the
# label comes off. Each expected value is the decision of today's Bash (``cleanup_evidence_recorded`` and
# ``retry_pending_cleanup_summaries`` before #754), written here as a literal. The shims are driven end to end in
# ``tests/test_dispatcher_invoke_merge_cleanup_scripts.py``.

from __future__ import annotations

import json
from pathlib import Path

import pytest

from headless_pr_workflow.dispatcher import cleanup_retry, cli, rule_guard
from headless_pr_workflow.dispatcher.cleanup_retry import (
    decide_cleanup, decide_cleanup_retry, cleanup_retry_issues,
)
from headless_pr_workflow.dispatcher.gateway import GatewayError
from headless_pr_workflow.dispatcher.rules import RULES
from headless_pr_workflow.dispatcher.write import Settings, dispatcher_marker

from tests.test_dispatcher_write_block import FakeGateway

STORY = 500
SUMMARY = "## Session Summary\nCommand: cleanup\nIssue/PR: #500 / #900"
PENDING = dispatcher_marker(f"action=evidence-pending item=cleanup-summary ref=issue{STORY}")


class Gateway(FakeGateway):
    """``FakeGateway`` with the label listing; ``labelled`` is ``None`` when the listing fails."""

    def __init__(self, labelled: list[dict] | None = None) -> None:
        super().__init__()
        self.labelled = labelled

    def issues_with_label(self, label: str) -> list[dict]:
        self.calls.append(f"label {label}")
        if self.labelled is None:
            raise GatewayError("read the labelled issues", "HTTP 502")
        return list(self.labelled)


@pytest.fixture
def settings() -> Settings:
    return Settings(retry_delay=0, evidence_retry_max=3, po_login="po", sleep=lambda _s: None)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("CODEX_BOOKKEEPING_LOGIN", raising=False)
    monkeypatch.delenv("DISPATCHER_LOGIN", raising=False)


def run(gw, settings, capsys, *argv) -> tuple[int, dict]:
    rc = cli.main(["cleanup-retry", *argv], gateway_factory=lambda repo: gw, settings=settings)
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1, lines
    return rc, json.loads(lines[0])


# ── decide_cleanup: what follows a failed cleanup script ──────────────────────


@pytest.mark.parametrize("facts, outcome", [
    ({"summary": True}, "recorded"),
    ({"summary": True, "pending": True}, "recorded"),
    ({"summary": False, "pending": True}, "label_pending"),
    ({"summary": False, "pending": True, "label_rc": 0}, "recorded"),
    # a failed label write leads no later run back: the failure is counted
    ({"summary": False, "pending": True, "label_rc": 1}, "unrecorded"),
    ({"summary": False, "pending": True, "label_rc": 2}, "unrecorded"),
    ({"summary": False, "pending": True, "label_rc": True}, "label_pending"),
    ({"summary": False, "pending": False}, "unrecorded"),
    # unread or unreadable facts are never a pass
    ({"summary": None, "pending": None}, "unrecorded"),
    ({"summary": "yes", "pending": "yes"}, "unrecorded"),
    ({}, "unrecorded"),
])
def test_decide_cleanup(facts, outcome):
    assert decide_cleanup(facts) == {"outcome": outcome}
    assert outcome in cleanup_retry.CLEANUP_OUTCOMES


def test_the_closing_summary_on_the_story_is_recorded(settings, capsys):
    gw = Gateway()
    gw.add(STORY, SUMMARY)
    rc, out = run(gw, settings, capsys, "outcome", "--repo", "o/r", "--issue", str(STORY))
    assert (rc, out["outcome"]) == (0, "recorded")


def test_only_the_pending_copy_asks_for_the_label_and_a_written_label_records_it(settings, capsys):
    gw = Gateway()
    gw.add(STORY, f"Dispatcher: a required GitHub comment ...\n{PENDING}")
    rc, out = run(gw, settings, capsys, "outcome", "--repo", "o/r", "--issue", str(STORY))
    assert (rc, out["outcome"]) == (0, "label_pending")
    gw.calls.clear()
    _, out = run(gw, settings, capsys, "outcome", "--repo", "o/r", "--issue", str(STORY), "--label-rc", "0")
    assert out["outcome"] == "recorded" and gw.calls == []  # the pending copy is not read again


def test_a_failed_label_write_counts_the_failure(settings, capsys):
    gw = Gateway()
    gw.add(STORY, PENDING)
    _, out = run(gw, settings, capsys, "outcome", "--repo", "o/r", "--issue", str(STORY), "--label-rc", "1")
    assert out["outcome"] == "unrecorded"


def test_a_forged_or_foreign_comment_records_nothing(settings, capsys):
    gw = Gateway()
    gw.add(STORY, SUMMARY, login="someone-else")
    gw.add(STORY, PENDING.replace("cleanup-summary", "merge-confirmation"))
    gw.add(STORY, "Command: cleanup without a line start")
    _, out = run(gw, settings, capsys, "outcome", "--repo", "o/r", "--issue", str(STORY))
    assert out["outcome"] == "unrecorded"


def test_unreadable_story_comments_after_a_failed_cleanup_count_the_failure(settings, capsys):
    gw = Gateway()
    gw.add(STORY, SUMMARY)
    gw.list_failures = 5
    rc, out = run(gw, settings, capsys, "outcome", "--repo", "o/r", "--issue", str(STORY))
    assert out["outcome"] == "unrecorded" and out["facts"]["summary"] is None
    assert rc == 0  # the rule answered; the shim treats "unrecorded" as a counted failure


# ── the cleanup retry ─────────────────────────────────────────────────────────


@pytest.mark.parametrize("issues, expected", [
    ([{"number": 5}, {"number": 9, "pull_request": None}], [5, 9]),
    ([{"number": 5}, {"number": 7, "pull_request": {"url": "x"}}], [5]),
    ([{"number": "5"}, {"number": True}, {"title": "no number"}, "junk"], []),
    ([], []),
    (None, []),
    ({"number": 5}, []),
])
def test_cleanup_retry_issues(issues, expected):
    assert cleanup_retry_issues(issues) == expected


def test_list_reads_the_label_listing(settings, capsys):
    gw = Gateway([{"number": 5}, {"number": 7, "pull_request": {}}, {"number": 9}])
    rc, out = run(gw, settings, capsys, "list", "--repo", "o/r")
    assert (rc, out["issues"]) == (0, [5, 9]) and gw.calls == ["label evidence:pending"]


def test_an_unreadable_label_listing_retries_nothing(settings, capsys):
    rc, out = run(Gateway(None), settings, capsys, "list", "--repo", "o/r")
    assert (rc, out["result"], out["issues"]) == (3, "unreadable", [])


@pytest.mark.parametrize("retry_rc, outcome", [
    (0, "remove_label"),
    (1, "keep_label"),  # still missing: the label stays
    (2, "keep_label"),  # retrying gave up (exit 2 of the evidence retry): the label stays
    (4, "keep_label"),
    (-1, "keep_label"),
])
def test_decide_cleanup_retry(retry_rc, outcome, settings, capsys):
    assert decide_cleanup_retry({"retry_rc": retry_rc}) == {"outcome": outcome}
    assert outcome in cleanup_retry.RETRY_OUTCOMES
    _, out = run(Gateway(), settings, capsys, "retry", "--repo", "o/r", "--retry-rc", str(retry_rc))
    assert out["outcome"] == outcome


@pytest.mark.parametrize("facts", [{}, {"retry_rc": None}, {"retry_rc": "0"}, {"retry_rc": False}])
def test_an_unreadable_retry_result_keeps_the_label(facts):
    assert decide_cleanup_retry(facts) == {"outcome": "keep_label"}


# ── the registry and the #570 guard ───────────────────────────────────────────

ROOT = Path(__file__).resolve().parents[1]


def cleanup_rule():
    return next(r for r in RULES if r.name == "cleanup_outcome")


def test_754_cleanup_outcome_has_one_implementation_and_an_empty_allowlist():
    rule = cleanup_rule()
    assert rule.owner == "src/headless_pr_workflow/dispatcher/cleanup_retry.py" and rule.duplicates == ()
    assert [impl.marker for impl in rule.implementations] == ["decide_cleanup", "cleanup_retry_issues",
                                                              "decide_cleanup_retry"]
    assert rule.entry_points == ("resume",) and "tests/test_dispatcher_cleanup_retry.py" in rule.tests
    assert rule_guard.find_violations(ROOT, [rule]) == []
    inventory = (ROOT / "docs" / "DISPATCHER-DECISIONS.md").read_text(encoding="utf-8")
    row = next(line for line in inventory.splitlines() if line.startswith("| `cleanup_outcome` |"))
    assert "`src/headless_pr_workflow/dispatcher/cleanup_retry.py` (owner)" in row


@pytest.mark.parametrize("path, text", [
    ("scripts/dispatcher-invoke.sh", "decide_cleanup() {\n    return 1\n}\n"),
    ("scripts/dispatcher-invoke.sh", "cleanup_retry_issues()\n{\n    :\n}\n"),
    ("scripts/lib/in-flight.sh", "function decide_cleanup_retry {\n    :\n}\n"),
    ("src/headless_pr_workflow/dispatcher/in_flight.py", "def decide_cleanup(facts):\n    return {}\n"),
])
def test_754_a_bash_or_python_copy_of_the_cleanup_rule_fails_the_guard(tmp_path, path, text):
    rule = cleanup_rule()
    owner = tmp_path / rule.owner
    owner.parent.mkdir(parents=True)
    owner.write_text((ROOT / rule.owner).read_text(encoding="utf-8"), encoding="utf-8")
    assert rule_guard.find_violations(tmp_path, [rule]) == []
    copy = tmp_path / path
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_text(text, encoding="utf-8")
    problems = rule_guard.find_violations(tmp_path, [rule])
    assert len(problems) == 1 and problems[0].startswith(f"cleanup_outcome: new copy: {path} defines ")
