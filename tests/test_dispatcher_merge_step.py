"""The merge-step outcome in Python (issue #681, Epic #519, Feature #526).
"""

# ``merge_step.decide_merge`` decides what follows ``scripts/dispatcher-merge.sh``; ``decide_confirmation`` whether a
# completed merge carries its confirmation, so cleanup may follow. Each expected value is the decision of today's Bash
# (``run_merge_or_block`` and ``settle_merge_confirmation`` before #681), written here as a literal. The shims are
# driven end to end in ``tests/test_dispatcher_invoke_merge_cleanup_scripts.py``.

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from headless_pr_workflow.dispatcher import cli, merge_hold_reminder, merge_step, rule_guard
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


@pytest.mark.parametrize("body, outcome", [("Fix #500", "po_merged"), ("Closed #500", "po_merged"),
                                           ("discloses #500", "missing")])
def test_1118_the_po_merge_check_uses_the_one_closing_keyword_rule(settings, capsys, body, outcome):
    gw = Gateway(pr=merged_pr(body=body), files=["docs/decisions/ADR-020-x.md"])
    _, out = run(gw, settings, capsys, "confirmation", "--repo", "o/r", "--pr", str(PR), "--issue", str(STORY),
                 "--retry-rc", "0")
    assert out["outcome"] == outcome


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
    # #862: a lessons PR the PO merged is recognised too; a lookalike path is not
    (merged_pr(), ["AGENTS.md", "docs/lessons/x.md"], (True, "")),
    (merged_pr(), ["docs/lessons/README.md"], (True, "")),
    (merged_pr(), ["docs/lessonsX.md", "docs/other/lessons/x.md"], (False, "")),
    (merged_pr(merger="someone-else"), ["docs/lessons/x.md"], (False, "")),
    (merged_pr(merger="someone-else"), ["docs/decisions/ADR-020-x.md"], (False, "")),
    (merged_pr(body="Closes #5000"), ["docs/decisions/ADR-020-x.md"], (False, "")),
    # #1118: the one closing-keyword rule (facts.closes_issue), in any letter case; a mention does not close
    (merged_pr(body="Fix #500"), ["docs/decisions/ADR-020-x.md"], (True, "")),
    (merged_pr(body="Closed #500"), ["docs/decisions/ADR-020-x.md"], (True, "")),
    (merged_pr(body="RESOLVE #500"), ["docs/decisions/ADR-020-x.md"], (True, "")),
    (merged_pr(body="This discloses #500"), ["docs/decisions/ADR-020-x.md"], (False, "")),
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


# ── Issue #778: what the dispatcher posts for each outcome ────────────────────

HEAD = "abcdef1234567890"
ATTEMPT = f"<!-- hpw:dispatcher action=merge-attempt pr={PR} head={HEAD} -->"


def merge_facts(**extra) -> dict:
    return {"pr": PR, "issue": STORY, "head": HEAD, "files": "", "log_prefix": "", **extra}


def test_778_merged_and_confirmation_retry_log_a_line_and_return_0():
    assert merge_step.merge_post("merged", merge_facts()) == {
        "log": [f"✓ /merge completed for PR #{PR}"], "error": [], "rc": 0, "blocker": None, "count_failure": None}
    post = merge_step.merge_post("confirmation_retry", merge_facts(log_prefix="[DRY RUN] "))
    assert post["log"] == [f"[DRY RUN] [RESUME] #{STORY}: PR #{PR} is merged but its confirmation comment was not "
                           "posted; retried on a later run"] and post["rc"] == 0 and post["blocker"] is None


def test_778_decision_documents_post_the_planned_po_merge_blocker():
    post = merge_step.merge_post("decision_documents", merge_facts(files="docs/decisions/ADR-020.md specs/9-x/spec.md"))
    assert post["rc"] == 1 and post["log"] == [] and post["count_failure"] is None
    assert post["blocker"] == {
        "type": "", "marker": ATTEMPT,
        "reason": f"PR #{PR} changes decision documents (ADR-011; lessons: spec #617): docs/decisions/ADR-020.md, "
                  "specs/9-x/spec.md. The PO reviews and merges it personally in GitHub. This is a planned step, not a "
                  "failure.",
        "unblocked_when": f"The PO has reviewed and merged PR #{PR} in GitHub, then replies with a line that is exactly "
                          "/unblock.",
        "state": f"waiting for the PO to review and merge PR #{PR}; the story stays in the merge step",
        "next": ["/unblock", str(STORY), "a reply on GitHub",
                 f"the dispatcher continues after the PO has reviewed and merged PR #{PR} in GitHub"]}
    unreported = merge_step.merge_post("decision_documents", merge_facts())
    assert "(ADR-011; lessons: spec #617): (files not reported). The PO" in unreported["blocker"]["reason"]


@pytest.mark.parametrize("head, marker", [(HEAD, ATTEMPT), ("", "")])
def test_778_any_other_merge_outcome_posts_the_merge_blocker(head, marker):
    for outcome in ("merge_blocker", "anything-else"):
        post = merge_step.merge_post(outcome, merge_facts(head=head))
        assert post["rc"] == 1 and post["blocker"] == {
            "type": "", "marker": marker, "reason": "", "unblocked_when": "", "state": "",
            "next": ["/merge", str(PR), "", ""]}


@pytest.mark.parametrize("files, text", [
    ("", ""),
    ("a.md", "a.md"),
    ("a b c d e", "a, b, c, d, e"),
    ("a b c d e f g", "a, b, c, d, e, and 2 more"),
])
def test_778_decision_files_text_shows_five_files_then_the_rest_as_a_count(files, text):
    assert merge_step.decision_files_text(files) == text


def test_778_files_line_reads_the_first_files_line_of_the_merge_scripts_stderr(tmp_path):
    err = tmp_path / "err"
    err.write_text("noise\nBlocked: decision documents. Files: specs/1-a/spec.md docs/decisions/ADR-1.md\n"
                   "Files: later.md\n", encoding="utf-8")
    assert merge_step.files_line(str(err)) == "specs/1-a/spec.md docs/decisions/ADR-1.md"
    assert merge_step.files_line(str(tmp_path / "missing")) == "" and merge_step.files_line("") == ""


def confirmation(outcome, **facts):
    base = {"pr": PR, "issue": STORY, "retry_rc": 0, "notes": [], "merged_at": "2026-10-13T09:30:00Z",
            "log_prefix": ""}
    return merge_step.confirmation_post(outcome, {**base, **facts}, {"outcome": outcome, **facts.pop("fields", {})})


@pytest.mark.parametrize("outcome, rc, log, error", [
    ("confirmed", 0, [], []),
    ("po_merged", 0, [f"[RESUME] #{STORY}: PR #{PR} changes decision documents and the PO merged it; no merge "
                      "confirmation from the dispatcher is expected"], []),
    ("waived", 0, [f"[RESUME] #{STORY}: the missing merge confirmation on PR #{PR} was waived with /unblock"], []),
    ("gave_up", 2, [f"[RESUME SKIP] #{STORY}: PR #{PR} is merged but carries no merge confirmation from the "
                    "dispatcher; retrying stopped, waiting for a PO /unblock line"], []),
    (None, 1, [], [f"[RESUME SKIP] #{STORY}: the merge confirmation on PR #{PR} could not be decided; cleanup waits "
                   "for the next run"]),
])
def test_778_each_confirmation_outcome_posts_its_line_and_return_code(outcome, rc, log, error):
    post = confirmation(outcome)
    assert (post["rc"], post["log"], post["error"], post["blocker"], post["count_failure"]) == (rc, log, error, None, None)


def test_778_a_failed_retry_keeps_its_code_and_an_undecided_one_keeps_it_too():
    assert merge_step.confirmation_post("retry", {"pr": PR, "issue": STORY}, {"outcome": "retry", "rc": 2})["rc"] == 2
    assert confirmation("unreadable", retry_rc=2)["rc"] == 2


def test_778_a_missing_confirmation_is_counted_with_the_merge_time():
    post = confirmation("missing", notes=["merged_by of PR #900 is not readable; handled as an unconfirmed merge"])
    assert post["rc"] == 1 and post["log"] == [] and post["blocker"] is None
    assert post["error"] == [
        f"[RESUME] #{STORY}: merged_by of PR #900 is not readable; handled as an unconfirmed merge",
        f"[RESUME SKIP] #{STORY}: PR #{PR} is merged but carries no merge confirmation from the dispatcher; cleanup waits"]
    assert post["count_failure"] == {
        "item": "merge-confirmation-missing", "ref": f"pr{PR}",
        "what": f"the merge confirmation on PR #{PR} (no confirmation and no pending text exist)",
        "target": str(PR), "since": "2026-10-13T09:30:00Z", "kind": "merge-gate"}


def test_778_the_confirmation_answer_carries_the_post_and_the_merge_time(settings, capsys):
    gw = Gateway(pr=merged_pr(merger="someone-else"), files=[])
    rc, out = run(gw, settings, capsys, "confirmation", "--repo", "o/r", "--pr", str(PR), "--issue", str(STORY),
                  "--retry-rc", "0", "--log-prefix", "[DRY RUN] ")
    assert rc == 0 and out["outcome"] == "missing"
    assert out["post"]["count_failure"]["since"] == "2026-10-13T09:30:00Z"
    assert out["post"]["error"][-1].startswith(f"[DRY RUN] [RESUME SKIP] #{STORY}: PR #{PR} is merged")


def test_778_the_merge_answer_reads_the_files_line_and_names_the_head(settings, capsys, tmp_path):
    err = tmp_path / "err"
    err.write_text("Files: docs/decisions/ADR-9.md\n", encoding="utf-8")
    rc, out = run(Gateway(pr={"number": PR, "merged_at": None}), settings, capsys, "merge", "--repo", "o/r",
                  "--pr", str(PR), "--merge-rc", "3", "--issue", str(STORY), "--head", HEAD, "--files-from", str(err))
    assert rc == 0 and out["outcome"] == "decision_documents"
    assert out["post"]["blocker"]["marker"] == ATTEMPT
    assert "(ADR-011; lessons: spec #617): docs/decisions/ADR-9.md." in out["post"]["blocker"]["reason"]


def test_862_a_lessons_pr_gets_the_decision_documents_blocker_naming_its_files(settings, capsys, tmp_path):
    err = tmp_path / "err"
    err.write_text(f"/merge blocked for PR #{PR}: the PR changes decision documents (ADR-011; lessons: spec #617); the PO "
                   "merges such PRs personally in GitHub. Files: docs/lessons/README.md docs/lessons/x.md\n",
                   encoding="utf-8")
    rc, out = run(Gateway(pr={"number": PR, "merged_at": None}), settings, capsys, "merge", "--repo", "o/r",
                  "--pr", str(PR), "--merge-rc", "3", "--issue", str(STORY), "--head", HEAD, "--files-from", str(err))
    assert rc == 0 and out["outcome"] == "decision_documents"
    assert out["post"]["blocker"]["reason"].startswith(
        f"PR #{PR} changes decision documents (ADR-011; lessons: spec #617): docs/lessons/README.md, docs/lessons/x.md. "
        "The PO reviews and merges it personally in GitHub.")


@pytest.mark.parametrize("path, expected", [
    ("docs/lessons/README.md", True), ("docs/lessons/x.md", True), ("docs/lessons/a/b.md", True),
    ("docs/lessonsX.md", False), ("docs/other/lessons/x.md", False), ("docs/lessons", False),
    ("specs/9-x/spec.md", True), ("docs/decisions/ADR-1.md", True), ("AGENTS.md", False),
])
def test_862_the_decision_documents_operation_answers_the_one_rule(path, expected, settings, capsys, tmp_path):
    (tmp_path / "paths").write_text(f"AGENTS.md\n{path}\n\n", encoding="utf-8")  # the merge script's input (#1125)
    rc, out = run(Gateway(), settings, capsys, "decision-documents", "--input", str(tmp_path / "paths"))
    assert rc == 0 and out["ok"] is True and out["files"] == ([path] if expected else [])
    assert bool(merge_step.DECISION_DOCUMENT.search(path)) == expected


def test_778_a_merge_owner_record_that_cannot_be_written_posts_the_resource_blocker(settings, capsys):
    rc, out = run(Gateway(), settings, capsys, "owner", "--repo", "o/r", "--issue", str(STORY), "--pr", str(PR),
                  "--head", HEAD, "--cause", "hpw exit code 7 and no output on stdout")
    assert rc == 0 and out["ok"] is True and out["outcome"] == "unwritten"
    assert out["post"] == merge_step.owner_unwritten_post(STORY, PR, HEAD, "hpw exit code 7 and no output on stdout")
    post = out["post"]
    assert post["rc"] == 1 and post["log"] == [] and post["error"] == [
        f"Error: could not record merge ownership or its pending copy on PR #{PR}; stopping before the hand-off so the "
        "story does not advance without it."]
    assert post["blocker"] == {
        "type": "resource", "marker": f"<!-- hpw:dispatcher action=merge-owner-missing pr={PR} head={HEAD} -->",
        "reason": "",
        "unblocked_when": f"the PO merges PR #{PR} by hand with /merge {PR} and then runs /cleanup {PR} "
                          "(docs/TAKEOVER-RULES.md → Merge Takeover)",
        "state": f"the merge-owner record could not be written for head {HEAD[:7]} on PR #{PR} (the dispatcher's own "
                 "session pushed it, but the comment write failed after 6 attempts); cause: hpw exit code 7 and no "
                 "output on stdout; the dispatcher does not merge it",
        "next": ["/merge", str(PR), "Claude Code or Codex", f"the PO runs /cleanup {PR} (Merge Takeover)"]}
    assert gw_calls_free(Gateway(), settings, capsys)


def gw_calls_free(gw, settings, capsys) -> bool:
    """``merge-step owner`` reads nothing from GitHub."""
    run(gw, settings, capsys, "owner", "--repo", "o/r", "--issue", str(STORY), "--pr", str(PR), "--head", HEAD)
    return gw.calls == []


def test_778_the_blocker_rule_has_one_python_owner_and_a_bash_copy_fails_the_guard(tmp_path):
    rule = next(r for r in RULES if r.name == "merge_step_blocker")
    assert rule.owner == "src/headless_pr_workflow/dispatcher/merge_step.py" and rule.duplicates == ()
    assert [impl.marker for impl in rule.implementations] == [
        "merge_post", "decision_files_text", "confirmation_post", "owner_unwritten_post"]
    assert rule_guard.find_violations(ROOT, [rule]) == []
    invoke = (ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
    assert "decision_files_text" not in invoke and "the merge-owner record could not be written" not in invoke
    assert "changes decision documents (ADR-011)" not in invoke and "merge_step owner --repo" in invoke
    owner = tmp_path / rule.owner
    owner.parent.mkdir(parents=True)
    owner.write_text((ROOT / rule.owner).read_text(encoding="utf-8"), encoding="utf-8")
    for marker in ("decision_files_text", "merge_post", "owner_unwritten_post"):
        copy = tmp_path / "scripts" / "dispatcher-invoke.sh"
        copy.parent.mkdir(parents=True, exist_ok=True)
        copy.write_text(f"{marker}() {{\n    printf '%s' \"$1\"\n}}\n", encoding="utf-8")
        assert rule_guard.find_violations(tmp_path, [rule]) == [
            f"merge_step_blocker: new copy: scripts/dispatcher-invoke.sh defines '{marker}' (owner {rule.owner})"]
    inventory = (ROOT / "docs" / "DISPATCHER-DECISIONS.md").read_text(encoding="utf-8")
    row = next(line for line in inventory.splitlines() if line.startswith("| `merge_step_blocker` |"))
    assert "`src/headless_pr_workflow/dispatcher/merge_step.py` (owner)" in row


# ── the PO's merge hold (#1225, AC 3 and AC 4) ────────────────────────────────


@pytest.mark.parametrize("facts, outcome", [
    ({"merge_rc": 4, "merged": False}, "held"),
    ({"merge_rc": 4, "merged": None}, "held"),
    ({"merge_rc": 4, "merged": True, "confirmation_pending": True}, "confirmation_retry"),  # a recorded merge wins
    ({"merge_rc": 0}, "merged"),
    ({"merge_rc": 1, "merged": False}, "merge_blocker"),
    ({"merge_rc": 3, "merged": False}, "decision_documents"),
])
def test_1225_ac3_exit_4_is_held_and_other_codes_keep_their_outcomes(facts, outcome):
    assert "held" in merge_step.MERGE_OUTCOMES
    assert decide_merge(facts) == {"outcome": outcome}


def hold_stderr(tmp_path, text):
    path = tmp_path / "merge.err"
    path.write_text(text, encoding="utf-8")
    return str(path)


@pytest.mark.parametrize("stderr, line", [
    ("Merge hold: #1202 since 2027-01-02T08:00:00Z; PR #77 was not merged.\n",
     "[MERGE HOLD] PR #77 held by #1202 since 2027-01-02T08:00:00Z"),
    ("Merge hold: #1202 since unknown; PR #77 was not merged.\n", "[MERGE HOLD] PR #77 held by #1202 since unknown"),
    ("Merge hold: unreadable; PR #77 was not merged.\n", "[MERGE HOLD] PR #77 held: the hold could not be read"),
    ("", "[MERGE HOLD] PR #77 held: the hold could not be read"),
])
def test_1225_ac3_held_posts_one_line_and_no_blocker_count_or_marker(settings, capsys, tmp_path, monkeypatch, stderr, line):
    gw = Gateway(pr={"merged_at": None}); monkeypatch.setattr(merge_hold_reminder, "now", lambda: merge_hold_reminder.parse_since("2027-01-02T11:59:00Z"))  # not due (#1226)
    rc, out = run(gw, settings, capsys, "merge", "--repo", "o/r", "--pr", "77", "--merge-rc", "4", "--issue", "9",
                  "--head", "a" * 40, "--files-from", hold_stderr(tmp_path, stderr), "--log-prefix", "[p] ")
    assert (rc, out["outcome"]) == (0, "held")
    assert out["post"] == {"log": [f"[p] {line}"], "error": [], "rc": 0, "blocker": None, "count_failure": None}
    assert gw.calls == ["pr 77"]  # one read of the PR; nothing written


def test_1225_ac3_the_hold_line_reads_only_the_merge_script_s_own_line(tmp_path):
    assert merge_step.hold_line(hold_stderr(tmp_path, "x\nMerge hold: #3 since t; PR #1 was not merged.\n")) == ("3", "t")
    assert merge_step.hold_line(hold_stderr(tmp_path, "Merge hold: unreadable; PR #1 was not merged.\n")) == ("", "")
    assert merge_step.hold_line(str(tmp_path / "missing")) == ("", "")


MERGE_EXECUTE = re.compile(r"merge-pr\b[^\n]*--execute|--execute[^\n]*merge-pr\b")
MERGE_CALL = re.compile(r'"\$HPW_BIN" merge-pr\b[^\n]*--execute')


def merge_execute_callers(scripts: Path) -> list[str]:
    """The counted dispatcher shell files other than the merge script that call ``hpw merge-pr`` with --execute."""
    from headless_pr_workflow.dispatcher.shell_size import counted_files

    found = []
    for path in counted_files(scripts):
        name = path.relative_to(scripts).as_posix()
        code = "\n".join(line for line in path.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#"))
        if name != "dispatcher-merge.sh" and MERGE_EXECUTE.search(code):
            found.append(f"scripts/{name}")
    return found


def test_1225_ac4_only_the_merge_script_calls_merge_pr_execute_and_it_asks_the_hold_first():
    scripts = ROOT / "scripts"
    assert merge_execute_callers(scripts) == []
    text = (scripts / "dispatcher-merge.sh").read_text(encoding="utf-8")
    hold = text.find('"$HPW_BIN" dispatcher merge-step hold --repo "$REPO"')
    merge = MERGE_CALL.search(text)
    assert merge is not None and len(MERGE_CALL.findall(text)) == 1
    assert 0 <= hold < merge.start(), "scripts/dispatcher-merge.sh must ask the merge hold before hpw merge-pr --execute"
    assert text.find("python3 \"$MERGE_GATE_SCRIPT\"") < hold  # after the merge gate


def test_1225_ac4_the_guard_names_another_file_that_merges(tmp_path):
    scripts = tmp_path / "scripts"
    (scripts / "lib").mkdir(parents=True)
    (scripts / "dispatcher-merge.sh").write_text('"$HPW_BIN" merge-pr 1 --execute\n', encoding="utf-8")
    (scripts / "dispatcher-fast.sh").write_text('# a comment: hpw merge-pr --execute\nsource "$SCRIPT_DIR/lib/m.sh"\n',
                                                encoding="utf-8")  # fmt: skip
    (scripts / "lib" / "m.sh").write_text('hpw merge-pr "$pr" --repo "$R" --execute\n', encoding="utf-8")
    assert merge_execute_callers(scripts) == ["scripts/lib/m.sh"]
