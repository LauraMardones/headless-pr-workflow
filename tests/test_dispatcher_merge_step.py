"""The merge-step outcome in Python (issue #681, Epic #519, Feature #526).

``merge_step.decide_merge`` decides what follows ``scripts/dispatcher-merge.sh``; ``decide_confirmation`` whether a
completed merge carries its confirmation, so cleanup may follow. Each expected value is the decision of today's Bash
(``run_merge_or_block`` and ``settle_merge_confirmation`` before #681), written here as a literal. The shims are
driven end to end in ``tests/test_dispatcher_invoke_merge_cleanup_scripts.py``.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from headless_pr_workflow.dispatcher import cli, merge_step, rule_guard
from headless_pr_workflow.dispatcher.gateway import GatewayError
from headless_pr_workflow.dispatcher.merge_step import decide_confirmation, decide_merge, po_merged_decision
from headless_pr_workflow.dispatcher.rules import RULES
from headless_pr_workflow.dispatcher.write import Settings, dispatcher_marker, evidence_gave_up_marker

from tests.test_dispatcher_write_block import BOT, PO, FakeGateway

PR = 900
STORY = 500
PENDING = dispatcher_marker(f"action=evidence-pending item=merge-confirmation ref=pr{PR}")
GAVE_UP = evidence_gave_up_marker("merge-confirmation-missing", f"pr{PR}")
CONFIRMATION = "## Session Summary\nCommand: merge\nMerge gate: policy=pass, checks=pass"


class Gateway(FakeGateway):
    """``FakeGateway`` with the pull request and its files; ``None`` makes the read fail."""

    def __init__(self, pr: dict | None = None, files: list[str] | None = None) -> None:
        super().__init__()
        self.pr = pr
        self.files = files

    def pull_request(self, number: int) -> dict:
        self.calls.append(f"pr {number}")
        if self.pr is None:
            raise GatewayError(f"read PR #{number}", "HTTP 502")
        return dict(self.pr)

    def pr_files(self, number: int) -> list[str]:
        self.calls.append(f"files {number}")
        if self.files is None:
            raise GatewayError(f"read the files of PR #{number}", "HTTP 502")
        return list(self.files)


def merged_pr(merger: str | None = PO, body: str = f"Closes #{STORY}") -> dict:
    return {"number": PR, "merged_at": "2026-10-13T09:30:00Z", "body": body,
            "merged_by": None if merger is None else {"login": merger}}


@pytest.fixture
def settings() -> Settings:
    return Settings(retry_delay=0, evidence_retry_max=3, po_login=PO, sleep=lambda _s: None)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.delenv("CODEX_BOOKKEEPING_LOGIN", raising=False)
    monkeypatch.delenv("DISPATCHER_LOGIN", raising=False)


def run(gw, settings, capsys, *argv) -> tuple[int, dict]:
    rc = cli.main(["merge-step", *argv], gateway_factory=lambda repo: gw, settings=settings)
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1, lines
    return rc, json.loads(lines[0])


# ── decide_merge: what follows the merge script ───────────────────────────────


@pytest.mark.parametrize("facts, outcome", [
    # exit 0 is a completed merge, whatever else is known (AC 4: never a merge blocker after exit 0)
    ({"merge_rc": 0}, "merged"),
    ({"merge_rc": 0, "merged": None, "confirmation_pending": None}, "merged"),
    ({"merge_rc": 0, "merged": False}, "merged"),
    # #348: the merge is on GitHub and the script left its pending confirmation: retried, not blocked
    ({"merge_rc": 1, "merged": True, "confirmation_pending": True}, "confirmation_retry"),
    ({"merge_rc": 3, "merged": True, "confirmation_pending": True}, "confirmation_retry"),
    # the #583 recovery comment of 2026-11-16: the merge command failed after GitHub recorded the merge, and
    # no pending confirmation exists; today's code blocks (test_348_merged_pr_without_any_confirmation...)
    ({"merge_rc": 1, "merged": True, "confirmation_pending": False}, "merge_blocker"),
    ({"merge_rc": 1, "merged": True, "confirmation_pending": None}, "merge_blocker"),
    # ADR-011, #502: decision documents, the PO merges the PR personally
    ({"merge_rc": 3, "merged": False}, "decision_documents"),
    ({"merge_rc": 3, "merged": None}, "decision_documents"),
    ({"merge_rc": 1, "merged": False}, "merge_blocker"),
    ({"merge_rc": 2, "merged": None}, "merge_blocker"),
    # an unreadable merge result is a failure, never a pass
    ({"merge_rc": None}, "merge_blocker"),
    ({"merge_rc": "0"}, "merge_blocker"),
    ({"merge_rc": True}, "merge_blocker"),
    ({}, "merge_blocker"),
])
def test_decide_merge(facts, outcome):
    assert decide_merge(facts) == {"outcome": outcome}
    assert outcome in merge_step.MERGE_OUTCOMES


def test_merge_exit_0_reads_nothing(settings, capsys):
    gw = Gateway(pr=None)
    rc, out = run(gw, settings, capsys, "merge", "--repo", "o/r", "--pr", str(PR), "--merge-rc", "0")
    assert (rc, out["ok"], out["outcome"]) == (0, True, "merged")
    assert gw.calls == []


def test_merge_failure_after_the_merge_with_its_pending_copy_is_retried(settings, capsys):
    gw = Gateway(pr=merged_pr())
    gw.add(PR, f"Dispatcher: a required GitHub comment ...\n{PENDING}")
    rc, out = run(gw, settings, capsys, "merge", "--repo", "o/r", "--pr", str(PR), "--merge-rc", "1")
    assert (rc, out["outcome"]) == (0, "confirmation_retry")
    assert out["facts"] == {"merge_rc": 1, "merged": True, "confirmation_pending": True}


def test_merge_failure_after_the_merge_without_a_pending_copy_blocks(settings, capsys):
    gw = Gateway(pr=merged_pr())
    gw.add(PR, "an unrelated comment")
    gw.add(PR, PENDING.replace("merge-confirmation", "merge-owner"))  # another item's pending copy
    _, out = run(gw, settings, capsys, "merge", "--repo", "o/r", "--pr", str(PR), "--merge-rc", "1")
    assert out["outcome"] == "merge_blocker"


def test_a_forged_pending_copy_does_not_count(settings, capsys):
    gw = Gateway(pr=merged_pr())
    gw.add(PR, PENDING, login="someone-else")
    _, out = run(gw, settings, capsys, "merge", "--repo", "o/r", "--pr", str(PR), "--merge-rc", "1")
    assert out["outcome"] == "merge_blocker"


@pytest.mark.parametrize("merge_rc, outcome", [(1, "merge_blocker"), (3, "decision_documents")])
def test_an_unreadable_pr_after_a_failure_is_not_a_merge(settings, capsys, merge_rc, outcome):
    gw = Gateway(pr=None)
    _, out = run(gw, settings, capsys, "merge", "--repo", "o/r", "--pr", str(PR), "--merge-rc", str(merge_rc))
    assert out["outcome"] == outcome and out["facts"]["merged"] is None


def test_unreadable_comments_after_the_merge_block(settings, capsys):
    gw = Gateway(pr=merged_pr())
    gw.add(PR, PENDING)
    gw.list_failures = 1
    _, out = run(gw, settings, capsys, "merge", "--repo", "o/r", "--pr", str(PR), "--merge-rc", "1")
    assert out["outcome"] == "merge_blocker" and out["facts"]["confirmation_pending"] is None


@pytest.mark.parametrize("argv", [
    ["merge", "--repo", "o/r", "--pr", str(PR)],
    ["merge", "--repo", "o/r", "--pr", str(PR), "--merge-rc", "x"],
    ["merge", "--repo", "o/r", "--pr", "0", "--merge-rc", "0"],
    ["confirmation", "--repo", "o/r", "--pr", str(PR), "--retry-rc", "0"],
])
def test_invalid_arguments_exit_2(settings, capsys, argv):
    rc, out = run(Gateway(), settings, capsys, *argv)
    assert rc == 2 and out["ok"] is False and "outcome" not in out


# ── decide_confirmation: whether cleanup may follow ───────────────────────────


@pytest.mark.parametrize("facts, expected", [
    # a failed confirmation write: the story stays in the merge step with evidence_retry's exit code
    ({"retry_rc": 1}, {"outcome": "retry", "rc": 1}),
    ({"retry_rc": 2}, {"outcome": "retry", "rc": 2}),
    ({"retry_rc": None}, {"outcome": "retry", "rc": 1}),
    ({"retry_rc": 0, "confirmed": True}, {"outcome": "confirmed"}),
    ({"retry_rc": 0, "confirmed": None, "po_merged": True}, {"outcome": "po_merged"}),
    ({"retry_rc": 0, "gave_up_posted": True, "gave_up_holds": False}, {"outcome": "waived"}),
    ({"retry_rc": 0, "gave_up_posted": True, "gave_up_holds": True}, {"outcome": "gave_up"}),
    # an unreadable give-up marker is held (marker_holds ... 0 in today's Bash)
    ({"retry_rc": 0, "gave_up_posted": True, "gave_up_holds": None}, {"outcome": "gave_up"}),
    ({"retry_rc": 0, "gave_up_posted": None, "gave_up_holds": None}, {"outcome": "gave_up"}),
    ({"retry_rc": 0, "gave_up_posted": False, "gave_up_holds": False}, {"outcome": "missing"}),
    ({"retry_rc": 0, "confirmed": False, "po_merged": False, "gave_up_posted": False, "gave_up_holds": False},
     {"outcome": "missing"}),
])
def test_decide_confirmation(facts, expected):
    assert decide_confirmation(facts) == expected
    assert expected["outcome"] in merge_step.CONFIRMATION_OUTCOMES


def test_confirmation_after_a_failed_retry_reads_nothing(settings, capsys):
    gw = Gateway()
    rc, out = run(gw, settings, capsys, "confirmation", "--repo", "o/r", "--pr", str(PR), "--issue", str(STORY),
                  "--retry-rc", "1")
    assert (rc, out["outcome"], out["rc"]) == (0, "retry", 1) and gw.calls == []


def test_the_dispatchers_merge_gate_line_confirms(settings, capsys):
    gw = Gateway()
    gw.add(PR, CONFIRMATION)
    _, out = run(gw, settings, capsys, "confirmation", "--repo", "o/r", "--pr", str(PR), "--issue", str(STORY),
                 "--retry-rc", "0")
    assert out["outcome"] == "confirmed" and "pr 900" not in gw.calls


@pytest.mark.parametrize("body, login", [
    (CONFIRMATION, "someone-else"),                       # not the dispatcher's own
    (f"{CONFIRMATION}\n{PENDING}", BOT),                   # the pending copy is not the confirmation
    ("Merge gate (in prose): not a line start", BOT),
])
def test_other_comments_do_not_confirm(settings, capsys, body, login):
    gw = Gateway(pr={"merged_at": "2026-10-13T09:30:00Z", "body": "", "merged_by": {"login": BOT}})
    gw.add(PR, body, login=login)
    _, out = run(gw, settings, capsys, "confirmation", "--repo", "o/r", "--pr", str(PR), "--issue", str(STORY),
                 "--retry-rc", "0")
    assert out["outcome"] == "missing"


def test_a_decision_document_pr_the_po_merged_needs_no_confirmation(settings, capsys):
    gw = Gateway(pr=merged_pr(), files=["src/a.py", "docs/decisions/ADR-020-x.md"])
    _, out = run(gw, settings, capsys, "confirmation", "--repo", "o/r", "--pr", str(PR), "--issue", str(STORY),
                 "--retry-rc", "0")
    assert out["outcome"] == "po_merged" and out["notes"] == []


def test_the_waived_gap_and_the_standing_give_up_blocker(settings, capsys):
    gw = Gateway(pr=merged_pr(merger="someone-else"))
    gw.add(STORY, f"## Blocked Declaration\n{GAVE_UP}")
    argv = ("confirmation", "--repo", "o/r", "--pr", str(PR), "--issue", str(STORY), "--retry-rc", "0")
    assert run(gw, settings, capsys, *argv)[1]["outcome"] == "gave_up"
    gw.add(STORY, "/unblock", login=PO)
    assert run(gw, settings, capsys, *argv)[1]["outcome"] == "waived"


def test_unreadable_facts_are_never_a_confirmation(settings, capsys):
    gw = Gateway(pr=None)
    gw.list_failures = 3
    _, out = run(gw, settings, capsys, "confirmation", "--repo", "o/r", "--pr", str(PR), "--issue", str(STORY),
                 "--retry-rc", "0")
    assert out["outcome"] == "gave_up"  # an unreadable give-up marker is held: no failure is counted
    assert out["notes"] == [f"PR #{PR} could not be read for the PO-merge check; handled as an unconfirmed merge"]


# ── po_merged_decision (#505) ─────────────────────────────────────────────────


@pytest.mark.parametrize("pr, files, expected", [
    (merged_pr(), ["docs/decisions/ADR-020-x.md"], (True, "")),
    (merged_pr(), ["specs/160-autonomous-story-execution/spec.md"], (True, "")),
    (merged_pr(body="Fixes #500 and more"), ["docs/decisions/ADR-1.md"], (True, "")),
    (merged_pr(), ["src/a.py", "docs/decisions/x.md", "docs/decisions/ADR-1/x.md"], (False, "")),
    (merged_pr(merger="someone-else"), ["docs/decisions/ADR-020-x.md"], (False, "")),
    (merged_pr(body="Closes #5000"), ["docs/decisions/ADR-020-x.md"], (False, "")),
    ({**merged_pr(), "merged_at": None}, ["docs/decisions/ADR-020-x.md"], (False, "")),
    (merged_pr(merger=None), ["docs/decisions/ADR-020-x.md"],
     (False, "merged_by of PR #{pr} is not readable; handled as an unconfirmed merge")),
    (merged_pr(), None, (False, "the changed files of PR #{pr} could not be read; handled as an unconfirmed merge")),
    (None, [], (False, "PR #{pr} could not be read for the PO-merge check; handled as an unconfirmed merge")),
])
def test_po_merged_decision(pr, files, expected):
    assert po_merged_decision(pr, files, STORY, PO) == expected


def test_po_merged_decision_needs_a_po_login():
    assert po_merged_decision(merged_pr(), ["docs/decisions/ADR-1.md"], STORY, "") == (False, "")


# ── AC 2: the registry and the #570 guard ─────────────────────────────────────

ROOT = Path(__file__).resolve().parents[1]


def merge_step_rule():
    return next(r for r in RULES if r.name == "merge_step_outcome")


def test_681_merge_step_outcome_has_one_implementation_and_an_empty_allowlist():
    rule = merge_step_rule()
    assert rule.owner == "src/headless_pr_workflow/dispatcher/merge_step.py" and rule.duplicates == ()
    assert [impl.marker for impl in rule.implementations] == ["decide_merge", "decide_confirmation",
                                                              "po_merged_decision"]
    assert rule.entry_points == ("resume",) and "tests/test_dispatcher_merge_step.py" in rule.tests
    assert rule_guard.find_violations(ROOT, [rule]) == []
    inventory = (ROOT / "docs" / "DISPATCHER-DECISIONS.md").read_text(encoding="utf-8")
    row = next(line for line in inventory.splitlines() if line.startswith("| `merge_step_outcome` |"))
    assert "`src/headless_pr_workflow/dispatcher/merge_step.py` (owner)" in row


@pytest.mark.parametrize("path, text", [
    ("scripts/dispatcher-invoke.sh", "po_merged_decision() {\n    return 1\n}\n"),
    ("scripts/dispatcher-invoke.sh", "decide_merge()\n{\n    :\n}\n"),
    ("scripts/lib/in-flight.sh", "function decide_confirmation {\n    :\n}\n"),
    ("src/headless_pr_workflow/dispatcher/in_flight.py", "def decide_merge(facts):\n    return {}\n"),
])
def test_681_a_bash_or_python_copy_of_the_merge_step_rule_fails_the_guard(tmp_path, path, text):
    rule = merge_step_rule()
    owner = tmp_path / rule.owner
    owner.parent.mkdir(parents=True)
    owner.write_text((ROOT / rule.owner).read_text(encoding="utf-8"), encoding="utf-8")
    assert rule_guard.find_violations(tmp_path, [rule]) == []
    copy = tmp_path / path
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_text(text, encoding="utf-8")
    problems = rule_guard.find_violations(tmp_path, [rule])
    assert len(problems) == 1 and problems[0].startswith(f"merge_step_outcome: new copy: {path} defines ")
