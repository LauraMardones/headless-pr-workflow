"""The decision-blocker and PO-blocker notification rule (issue #771, Epic #519, Feature #526).

AC 1: one Python implementation in ``notify.py``, reached through ``hpw dispatcher notify`` with the ADR-014 call
contract. AC 2: the rule is registered and a Bash copy fails the #570 guard. AC 3: the same comments sent through
every path that sends the notification (new work, the resume pass, ``--refine``) give the same decision.
"""

from __future__ import annotations

import io
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from headless_pr_workflow.dispatcher import notify, rule_guard
from headless_pr_workflow.dispatcher.cli import main as dispatcher_main
from headless_pr_workflow.dispatcher.rules import RULES
from tests.dispatcher_fakes import BASH, REPO_ROOT, needs_tools
from tests.script_tools import windows_env

INVOKE = REPO_ROOT / "scripts" / "dispatcher-invoke.sh"
PO = "po-user"
STORY = 42
NOTIFY_PY = "src/headless_pr_workflow/dispatcher/notify.py"
MARKERS = ["decision_blocker_due", "latest_decision_blocker", "po_blocker_event", "drain_due"]


def comment(body: str, at: str, *, login: str = "dispatcher-bot", association: str = "NONE",
            user_type: str = "Bot") -> dict[str, Any]:
    return {"body": body, "created_at": at, "html_url": f"https://github.com/o/r/issues/{STORY}#c-{at}",
            "user": {"login": login, "type": user_type}, "author_association": association}


def declaration(kind: str, at: str, **who: Any) -> dict[str, Any]:
    return comment(f"## Blocked Declaration\n\nType: {kind}\nQuestion: Q?\nUnblocked when: answered", at, **who)


def po_says(body: str, at: str) -> dict[str, Any]:
    return comment(body, at, login=PO, association="OWNER", user_type="User")


OPEN = [comment("hello", "2026-12-01T09:00:00Z"), declaration("decision", "2026-12-01T10:00:00Z")]
LIFTED = OPEN + [po_says("Decision A.\n/unblock", "2026-12-01T11:00:00Z")]
DEPENDENCY = [declaration("dependency", "2026-12-01T10:00:00Z")]
UNTRUSTED = [declaration("decision", "2026-12-01T10:00:00Z", login="stranger", user_type="User")]
SCENARIOS = {"open": OPEN, "lifted": LIFTED, "dependency": DEPENDENCY, "untrusted": UNTRUSTED}


# ── AC 1: the rule ────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("name", "scan", "open_"), [
    ("open", True, True), ("lifted", True, False), ("dependency", False, False), ("untrusted", True, False)])
def test_scan_and_open_decide_from_the_same_comments(name, scan, open_):
    comments = SCENARIOS[name]
    assert (notify.decision_blocker_due(comments, "scan", PO) is not None) == scan, name
    assert (notify.decision_blocker_due(comments, "open", PO) is not None) == open_, name


def test_scan_picks_the_newest_decision_declaration():
    older, newer = declaration("decision", "2026-12-01T10:00:00Z"), declaration("decision", "2026-12-02T10:00:00Z")
    assert notify.decision_blocker_due([older, DEPENDENCY[0], newer], "scan", PO) is newer


def test_unblock_by_someone_else_does_not_lift_the_blocker():
    comments = OPEN + [comment("/unblock", "2026-12-01T11:00:00Z", login="other", association="OWNER")]
    assert notify.decision_blocker_due(comments, "open", PO) is not None


def test_latest_blocker_carries_unblocked_and_the_po_unblock_time():
    assert notify.latest_decision_blocker(OPEN, PO) == {**OPEN[1], "unblocked": False, "unblocked_at": ""}
    lifted = notify.latest_decision_blocker(LIFTED, PO)
    assert lifted is not None and lifted["unblocked"] is True and lifted["unblocked_at"] == "2026-12-01T11:00:00Z"
    assert notify.latest_decision_blocker(DEPENDENCY, PO) is None


def test_po_blocker_event_drops_the_next_step_label():
    result = notify.po_blocker_event("o/r", 7, "Story", "decision", "the PO answers", "Blocked", "a cause",
                                     "Next step: /unblock — a reply on GitHub").to_dict()
    assert result["event"] == "po_blocker" and result["ok"] is True
    assert result["context"] == {"story_title": "Story", "issue_url": "https://github.com/o/r/issues/7",
                                 "blocker_type": "decision", "unblocked_when": "the PO answers", "state": "Blocked",
                                 "cause": "a cause", "next_step": "/unblock — a reply on GitHub"}


def test_queued_events_are_drained_except_under_dry_run():
    assert notify.drain_due(False).to_dict()["due"] is True
    assert notify.drain_due(True).to_dict()["due"] is False


def run_cli(monkeypatch, capsys, argv: list[str], stdin: str = "") -> tuple[int, dict[str, Any]]:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin.encode("utf-8")), encoding="utf-8"))
    rc = dispatcher_main(["notify", *argv])
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1, lines
    return rc, json.loads(lines[0])


def test_cli_decision_blocker_prints_one_json_line(monkeypatch, capsys):
    rc, out = run_cli(monkeypatch, capsys, ["decision-blocker", "--mode", "open", "--po-login", PO], json.dumps(OPEN))
    assert rc == 0 and out["block"] == "notify" and out["operation"] == "decision-blocker" and out["result"] == "read"
    assert out["event"] == "decision_blocker" and out["since"] == "2026-12-01T10:00:00Z"
    assert out["body"] == OPEN[1]["body"]
    rc, out = run_cli(monkeypatch, capsys, ["decision-blocker", "--mode", "open", "--po-login", PO], json.dumps(LIFTED))
    assert rc == 0 and out["event"] is None


@pytest.mark.parametrize("operation", [["decision-blocker", "--mode", "scan"], ["latest-blocker"]])
@pytest.mark.parametrize("stdin", ["not json", '{"a": 1}', "[1]"])
def test_cli_unreadable_comments_exit_3(monkeypatch, capsys, operation, stdin):
    rc, out = run_cli(monkeypatch, capsys, operation, stdin)
    assert rc == 3 and out["result"] == "unreadable" and out["ok"] is False and out["error"]


def test_cli_invalid_mode_exits_2(monkeypatch, capsys):
    rc, out = run_cli(monkeypatch, capsys, ["decision-blocker", "--mode", "later"], "[]")
    assert rc == 2 and out["ok"] is False


def test_cli_po_blocker_and_drain_due_read_no_input(monkeypatch, capsys):
    rc, out = run_cli(monkeypatch, capsys, ["po-blocker", "--repo", "o/r", "--issue", "7", "--title", "T", "--type",
                                            "conflict", "--unblocked-when", "w", "--state", "Blocked"])
    assert rc == 0 and out["context"]["next_step"] == "" and out["context"]["cause"] == ""
    rc, out = run_cli(monkeypatch, capsys, ["drain-due", "--dry-run"])
    assert rc == 0 and out["due"] is False


# ── AC 2: one registered implementation; a Bash copy fails the guard ──────────


def rule():
    return next(r for r in RULES if r.name == "decision_blocker_notify")


def test_the_rule_has_one_python_implementation_and_an_empty_allowlist():
    assert rule().owner == NOTIFY_PY and rule().duplicates == ()
    assert [impl.marker for impl in rule().implementations] == MARKERS
    assert rule_guard.find_violations(REPO_ROOT, [rule()]) == []
    invoke = INVOKE.read_text(encoding="utf-8")
    for gone in ("check_and_notify_decision_blocker", "notify_open_decision_blocker",
                 "register_decision_blocker_event", 'test("Type: decision")'):
        assert gone not in invoke, gone
    for shim in ("notify decision-blocker", "notify latest-blocker", "notify po-blocker", "notify drain-due"):
        assert f'"$HPW_BIN" dispatcher {shim}' in invoke, shim


def test_a_bash_copy_of_the_rule_fails_the_guard(tmp_path):
    owner = tmp_path / NOTIFY_PY
    owner.parent.mkdir(parents=True)
    owner.write_text("".join(f"def {m}(x):\n    return x\n" for m in MARKERS), encoding="utf-8")
    copy = tmp_path / "scripts" / "dispatcher-invoke.sh"
    copy.parent.mkdir(parents=True)
    copy.write_text("decision_blocker_due() {\n    return 0\n}\n", encoding="utf-8")
    assert rule_guard.find_violations(tmp_path, [rule()]) == [
        f"decision_blocker_notify: new copy: scripts/dispatcher-invoke.sh defines 'decision_blocker_due' "
        f"(owner {NOTIFY_PY})"]


# ── AC 3: every path that sends the notification decides the same ─────────────

NEW_WORK = "<new work>"
# resume_implement is the /implement of the fix-round and continue-draft steps (#775).
# run_session_then_end is the session of --refine and of the catch-all sort (#999).
PATHS = {NEW_WORK: "new work", "run_session_then_end": "--refine and sort", "resume_implement": "resume pass",
         "run_conflict_round": "resume pass",
         "resume_review_story": "resume pass"}
CALL = re.compile(r"^\s*(notify_decision_blocker (scan|open) .*)$")


def notify_calls(text: str) -> dict[str, list[str]]:
    """Each function's (or the new-work body's) ``notify_decision_blocker`` call lines, in order."""

    calls: dict[str, list[str]] = {}
    owner = NEW_WORK
    for line in text.splitlines():
        if match := re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\(\) \{", line):
            owner = match.group(1)
        elif line == "}":
            owner = NEW_WORK
        elif match := CALL.match(line):
            calls.setdefault(owner, []).append(match.group(1))
    return calls


def function(name: str) -> str:
    match = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", INVOKE.read_text(encoding="utf-8"), re.MULTILINE | re.DOTALL)
    assert match, name
    return match.group(0)


def test_every_path_asks_both_modes_through_the_one_shim():
    calls = notify_calls(INVOKE.read_text(encoding="utf-8"))
    assert set(calls) == set(PATHS)
    for path, lines in calls.items():
        assert [CALL.match(line).group(2) for line in lines] == ["scan", "open"], path  # type: ignore[union-attr]


def test_a_path_changed_to_another_mode_is_detected():
    text = INVOKE.read_text(encoding="utf-8")
    changed = text.replace('    notify_decision_blocker open "$n" "$title"', '    notify_decision_blocker scan "$n" "$title"')
    assert changed != text
    modes = [CALL.match(line).group(2) for line in notify_calls(changed)["run_session_then_end"]]  # type: ignore[union-attr]
    assert modes == ["scan", "scan"]


def fake_hpw(tmp: Path) -> Path:
    hpw = tmp / "hpw"
    hpw.write_text("#!/usr/bin/env bash\n"
                   f'PYTHONPATH="{(REPO_ROOT / "src").as_posix()}" exec "{Path(sys.executable).as_posix()}" '
                   "-c 'import sys; from headless_pr_workflow.cli import main; sys.exit(main())' \"$@\"\n",
                   encoding="utf-8", newline="\n")  # fmt: skip
    hpw.chmod(0o755)
    return hpw


def run_shim(tmp: Path, comments: list[dict[str, Any]], body: str, *, hpw: Path | None = None) -> subprocess.CompletedProcess:
    tmp.mkdir(parents=True, exist_ok=True)
    data = tmp / "comments.json"
    data.write_text(json.dumps(comments), encoding="utf-8")
    script = "\n".join([
        "set -euo pipefail", 'REPO="o/r"', f'HPW_BIN="{(hpw or fake_hpw(tmp)).as_posix()}"',
        f'DECISION_BLOCKER_PO_LOGIN="{PO}"', f'n={STORY}; issue_num={STORY}; ISSUE_NUMBER={STORY}',
        "title='Story'; TARGET_TITLE='Story'; LAST_POSTED_AT='2026-12-03T10:00:00Z'",
        f'DISPATCH_REGISTER_FAILURES_FILE="{(tmp / "lost.txt").as_posix()}"',
        f'gh() {{ cat "{data.as_posix()}"; }}',
        "decision_blocker_context() { jq -nc --arg b \"$1\" --arg t \"$2\" --arg u \"$3\" '{body: $b, title: $t, url: $u}'; }",
        "register_actionable_event() { printf '%s|%s|%s|%s\\n' \"$1\" \"$2\" \"$3\" \"$4\"; }",
        body])  # fmt: skip
    return subprocess.run([BASH, "-c", script], capture_output=True, text=True, env=windows_env(), timeout=120,
                          check=False)  # fmt: skip


def expected(comments: list[dict[str, Any]], mode: str) -> str:
    due = notify.decision_blocker_due(comments, mode, PO)
    if due is None:
        return ""
    context = json.dumps({"body": due["body"], "title": "Story", "url": f"https://github.com/o/r/issues/{STORY}"},
                         separators=(",", ":"))
    return f"decision_blocker|{STORY}|{due['created_at']}|{context}"


@needs_tools
@pytest.mark.parametrize("scenario", ["open", "lifted", "dependency"])
def test_entry_equivalence_new_work_resume_and_refine_send_the_same_decision(tmp_path, scenario):
    comments = SCENARIOS[scenario]
    shim = function("notify_decision_blocker")
    hpw = fake_hpw(tmp_path)
    seen: dict[str, dict[str, str]] = {}
    for path, lines in notify_calls(INVOKE.read_text(encoding="utf-8")).items():
        for line in lines:
            mode = CALL.match(line).group(2)  # type: ignore[union-attr]
            proc = run_shim(tmp_path / path, comments, shim + line, hpw=hpw)
            assert proc.returncode == 0, (path, proc.stderr)
            seen.setdefault(mode, {})[path] = proc.stdout.strip()
    for mode, by_path in seen.items():
        assert set(by_path) == set(PATHS), mode
        assert set(by_path.values()) == {expected(comments, mode)}, (mode, by_path)


@needs_tools
def test_the_shim_registers_nothing_when_the_rule_cannot_be_asked(tmp_path):
    proc = run_shim(tmp_path, OPEN, function("notify_decision_blocker") + "notify_decision_blocker scan 42 Story",
                    hpw=Path("/nonexistent/hpw"))
    assert proc.returncode == 0 and proc.stdout == ""
    assert "could not decide the decision blocker notification for #42" in proc.stderr


@needs_tools
def test_the_po_blocker_shim_registers_the_rule_context(tmp_path):
    proc = run_shim(tmp_path, [], function("register_po_blocker")
                    + "register_po_blocker 7 'Story' decision 'the PO answers' Blocked 'a cause' 'Next step: /unblock'")
    assert proc.returncode == 0, proc.stderr
    event, issue, since, context = proc.stdout.strip().split("|", 3)
    assert (event, issue, since) == ("po_blocker", "7", "2026-12-03T10:00:00Z")
    assert json.loads(context) == notify.po_blocker_event("o/r", 7, "Story", "decision", "the PO answers", "Blocked",
                                                          "a cause", "Next step: /unblock").fields["context"]


@needs_tools
def test_the_po_blocker_shim_records_a_lost_event_when_the_rule_cannot_be_asked(tmp_path):
    proc = run_shim(tmp_path, [], function("register_po_blocker") + "register_po_blocker 7 'Story' decision w Blocked",
                    hpw=Path("/nonexistent/hpw"))
    assert proc.returncode == 0 and proc.stdout == ""
    assert (tmp_path / "lost.txt").read_text(encoding="utf-8") == "po_blocker #7\n"


# ── closure notification (issue #772) ─────────────────────────────────────────
# AC 1: the rule is Python. AC 2: registered, a Bash copy fails the guard. AC 3: every path that finishes a story
# decides the same, including the last two stories of a Feature in one pass.

from headless_pr_workflow.catch_all import CATCH_ALL_EPIC, CATCH_ALL_FEATURE  # noqa: E402
from headless_pr_workflow.dispatcher.gateway import BoardCard, BoardSnapshot, GatewayError  # noqa: E402

FEATURE, EPIC = 10, 30
CLOSURE_MARKERS = ["closure_decision"]


def card(number: int, body: str, status: str = "In implementation") -> BoardCard:
    return BoardCard(item_id=f"I{number}", number=number, state="open", status=status, body=body)


class FakeBoard:
    """The part of the gateway the closure rule reads: the board, issue bodies and titles."""

    def __init__(self, cards: list[BoardCard], bodies: dict[int, str] | None = None, *, broken: bool = False) -> None:
        self.cards, self.bodies, self.broken, self.board_reads = cards, bodies or {}, broken, 0

    def list_board_items(self) -> BoardSnapshot:
        self.board_reads += 1
        if self.broken:
            raise GatewayError("read board items", "boom")
        return BoardSnapshot(cards=self.cards)

    def issue_body(self, number: int) -> str:
        if number not in self.bodies:
            raise GatewayError(f"read body of #{number}", "not found", not_found=True)
        return self.bodies[number]

    def issue_title(self, number: int) -> str:
        return {FEATURE: "Feature: Notifications", EPIC: "Epic: Dispatcher"}.get(number, "")


GROUP = f"Feature group: #{FEATURE}\n"
BODIES = {FEATURE: f"Parent epic: #{EPIC}\n"}
A, B = 4, 5


def closure(board: FakeBoard, story: int = B, finished: list[int] | None = None, body: str = GROUP, *, dry_run: bool = False):
    return notify.closure_result(board, "o/r", story, body, finished or [], dry_run).to_dict()


def events(result: dict[str, Any]) -> list[tuple[str, int]]:
    return [(e["event"], e["issue"]) for e in result["events"]]


def stories(*statuses: str) -> list[BoardCard]:
    return [card(A + i, GROUP, status) for i, status in enumerate(statuses)]


def test_feature_closure_is_due_when_every_story_is_done_or_just_finished():
    result = closure(FakeBoard(stories("Done", "In implementation"), BODIES))
    assert result["ok"] is True and events(result) == [("feature_closure_confirmation", FEATURE)]
    assert result["events"][0]["context"] == {"feature_title": "Feature: Notifications",
                                              "summary_url": f"https://github.com/o/r/issues/{FEATURE}",
                                              "issue": FEATURE, "next_step": f"Next step: run `/verify-closure {FEATURE}` in Claude Code or Codex; then the PO replies yes on GitHub once the technical summary appears and runs /verify-closure {FEATURE} again to close the issue; no sends it back for rework and leaves it open."}
    assert "Feature #10: all 2 stories Done. Queuing Slack notification (feature_closure_confirmation)." in result["log"]


def test_feature_closure_is_not_due_while_a_sibling_is_open():
    board = FakeBoard(stories("Done", "In implementation", "In implementation"), BODIES)
    assert events(closure(board, A, [])) == [] and closure(board, A, [])["ok"] is True


def test_the_last_two_stories_of_a_feature_finishing_in_one_pass_notify_once():
    board = FakeBoard(stories("In implementation", "In implementation"), BODIES)  # a snapshot that never shows Done
    assert events(closure(board, A, [])) == []
    assert events(closure(board, B, [A])) == [("feature_closure_confirmation", FEATURE)]


def test_epic_closure_is_due_when_every_feature_of_the_epic_is_complete():
    board = FakeBoard([*stories("Done", "In implementation"), card(FEATURE, f"Parent epic: #{EPIC}\n")], BODIES)
    result = closure(board)
    assert events(result) == [("feature_closure_confirmation", FEATURE), ("epic_closure_approval", EPIC)]
    assert result["events"][1]["context"] == {"epic_title": "Epic: Dispatcher", "summary_url": f"https://github.com/o/r/issues/{EPIC}",
        "issue": EPIC, "next_step": f"Next step: run `/verify-closure {EPIC}` in Claude Code or Codex; then the PO replies yes on GitHub once the technical summary appears and runs /verify-closure {EPIC} again to close the issue; no sends it back for rework and leaves it open."}


def test_epic_closure_waits_for_a_sibling_feature_with_an_open_story():
    other = [card(20, f"Parent epic: #{EPIC}\n"), card(21, "Feature group: #20\n", "In implementation")]
    board = FakeBoard([*stories("Done", "In implementation"), card(FEATURE, f"Parent epic: #{EPIC}\n"), *other], BODIES)
    assert events(closure(board)) == [("feature_closure_confirmation", FEATURE)]
    board.cards[-1] = card(21, "Feature group: #20\n", "Done")
    assert events(closure(board)) == [("feature_closure_confirmation", FEATURE), ("epic_closure_approval", EPIC)]


def test_the_feature_number_is_read_like_the_bash_copy_did():
    board = FakeBoard(stories("Done", "In implementation"), BODIES)
    assert events(closure(board, body="Feature group: #10 Feature: X\n")) == [("feature_closure_confirmation", FEATURE)]
    assert events(closure(board, body="Feature group: #10\nFeature group: #99\n")) == [("feature_closure_confirmation", FEATURE)]
    assert events(closure(board, body="No group line here\n")) == [] and board.board_reads == 2
    assert events(closure(FakeBoard([card(A, "Feature group: #100\n", "Done"), card(B, GROUP)], BODIES))) == [
        ("feature_closure_confirmation", FEATURE)]  # #100 is not Feature 10: its story is not counted
    assert events(closure(FakeBoard([card(A, "Feature group: #100\n", "In implementation"), card(B, GROUP)], BODIES))) == [
        ("feature_closure_confirmation", FEATURE)]


def quoted(number: int) -> str:
    return f"Refinement notes: no issue named the line Feature group: #{number} before.\n- see Feature group: #{number}\n"


def test_a_quoted_group_line_is_not_a_story_of_the_feature():
    own = card(FEATURE, f"Parent epic: #{EPIC}\n" + quoted(FEATURE), "In implementation")
    other = card(99, "Intro\n" + quoted(FEATURE))
    board = FakeBoard([own, other, card(A, GROUP, "Done"), card(B, GROUP)], BODIES)
    assert ("feature_closure_confirmation", FEATURE) in events(closure(board))


def test_the_catch_all_feature_logs_its_skip_when_cards_quote_its_line():
    group = f"Feature group: #{CATCH_ALL_FEATURE}\n"
    cards = [card(CATCH_ALL_FEATURE, quoted(CATCH_ALL_FEATURE)), card(99, quoted(CATCH_ALL_FEATURE)), card(A, group, "Done"), card(B, group)]
    result = closure(FakeBoard(cards, {CATCH_ALL_FEATURE: f"Parent epic: #{EPIC}\n"}), body=group)
    assert events(result) == [] and any(f"Feature #{CATCH_ALL_FEATURE} is the standing catch-all" in line for line in result["log"])


def test_a_quoted_line_before_the_real_metadata_line_is_not_read():
    body = f"Quoted: Feature group: #99\n{GROUP}"
    bodies = {FEATURE: f"See Parent epic: #99 in the notes\nParent epic: #{EPIC}\n"}
    board = FakeBoard([card(FEATURE, bodies[FEATURE], "Done"), card(A, GROUP, "Done"), card(B, GROUP)], bodies)
    assert events(closure(board, body=body)) == [("feature_closure_confirmation", FEATURE), ("epic_closure_approval", EPIC)]
    assert events(closure(board, body="Quoted: Feature group: #10\n")) == []


def test_a_card_that_only_quotes_the_parent_epic_line_does_not_hold_back_the_epic():
    quoting = card(77, f"Notes: Parent epic: #{EPIC}\n", "In implementation")
    quoted_story = card(78, "Feature group: #77\n", "In implementation")
    board = FakeBoard([quoting, quoted_story, card(FEATURE, BODIES[FEATURE], "Done"), card(A, GROUP, "Done"), card(B, GROUP)], BODIES)
    assert events(closure(board)) == [("feature_closure_confirmation", FEATURE), ("epic_closure_approval", EPIC)]


def test_a_real_unfinished_story_still_holds_back_the_notification_next_to_a_quote():
    board = FakeBoard([card(99, quoted(FEATURE)), card(A, GROUP, "In implementation"), card(B, GROUP)], BODIES)
    assert events(closure(board)) == []
    assert events(closure(FakeBoard([card(A, "  Feature group: #100\n", "In implementation"), card(B, GROUP)], BODIES))) == [
        ("feature_closure_confirmation", FEATURE)]
    assert events(closure(FakeBoard([card(A, "\tFeature group: #10 Title\n", "In implementation"), card(B, GROUP)], BODIES))) == []


def test_the_standing_catch_all_feature_and_epic_never_get_an_event():
    group = f"Feature group: #{CATCH_ALL_FEATURE}\n"
    board = FakeBoard([card(A, group, "Done"), card(B, group)], {CATCH_ALL_FEATURE: f"Parent epic: #{EPIC}\n"})
    result = closure(board, body=group)
    assert events(result) == [] and any("standing catch-all Feature" in line for line in result["log"])
    board = FakeBoard([*stories("Done", "In implementation"), card(FEATURE, f"Parent epic: #{CATCH_ALL_EPIC}\n")],
                      {FEATURE: f"Parent epic: #{CATCH_ALL_EPIC}\n"})
    result = closure(board)
    assert events(result) == [("feature_closure_confirmation", FEATURE)]
    assert any("standing catch-all Epic" in line for line in result["log"])


def test_an_unreadable_board_or_missing_title_fails_soft():
    result = closure(FakeBoard([], broken=True))
    assert result["ok"] is False and result["result"] == "unreadable" and result["events"] == []
    board = FakeBoard(stories("Done", "In implementation"), {})  # the Feature body cannot be read: no Epic
    assert events(closure(board)) == [("feature_closure_confirmation", FEATURE)]


def test_dry_run_reads_nothing_and_names_the_check():
    board = FakeBoard([], broken=True)
    result = closure(board, dry_run=True)
    assert result["ok"] is True and result["events"] == [] and board.board_reads == 0
    assert result["log"] == ["[DRY RUN] Would check feature #10 closure after #5 Done"]
    assert closure(board, body="none", dry_run=True)["log"] == []


def test_cli_closure_prints_one_json_line(monkeypatch, capsys):
    from headless_pr_workflow.dispatcher import cli

    board = FakeBoard(stories("Done", "In implementation"), BODIES)
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(GROUP.encode("utf-8")), encoding="utf-8"))
    rc = cli.main(["notify", "closure", "--repo", "o/r", "--story", str(B), "--finished", f"{A} {B}"],
                  gateway_factory=lambda repo: board)
    lines = capsys.readouterr().out.strip().splitlines()
    assert rc == 0 and len(lines) == 1
    out = json.loads(lines[0])
    assert out["operation"] == "closure" and events(out) == [("feature_closure_confirmation", FEATURE)]
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b""), encoding="utf-8"))
    assert cli.main(["notify", "closure", "--repo", "o/r", "--story", "5", "--finished", "x"],
                    gateway_factory=lambda repo: board) == 3
    assert cli.main(["notify", "closure", "--story", "5"], gateway_factory=lambda repo: board) == 2


def closure_rule():
    return next(r for r in RULES if r.name == "closure_notify")


def test_the_closure_rule_has_one_python_implementation_and_a_bash_copy_fails_the_guard(tmp_path):
    assert closure_rule().owner == NOTIFY_PY and closure_rule().duplicates == ()
    assert [impl.marker for impl in closure_rule().implementations] == CLOSURE_MARKERS
    assert rule_guard.find_violations(REPO_ROOT, [closure_rule()]) == []
    owner = tmp_path / NOTIFY_PY
    owner.parent.mkdir(parents=True)
    owner.write_text("def closure_decision(x):\n    return x\n", encoding="utf-8")
    copy = tmp_path / "scripts" / "dispatcher-invoke.sh"
    copy.parent.mkdir(parents=True)
    copy.write_text("closure_decision() {\n    return 0\n}\n", encoding="utf-8")
    assert rule_guard.find_violations(tmp_path, [closure_rule()]) == [
        f"closure_notify: new copy: scripts/dispatcher-invoke.sh defines 'closure_decision' (owner {NOTIFY_PY})"]


def test_the_bash_shim_holds_no_closure_counting():
    shim = function("notify_closure_if_complete")
    assert '"$HPW_BIN" dispatcher notify closure' in shim
    assert "BOARD_DATA" not in INVOKE.read_text(encoding="utf-8").split("notify_closure_if_complete() {")[1].split("\n}\n")[0]
    assert "projectsV2" not in shim and "Feature group" not in shim


# AC 3: finish_story is the one place a story finishes; new work and the resume pass both reach it.

def callers(text: str, name: str) -> set[str]:
    found: set[str] = set()
    owner = NEW_WORK
    for line in text.splitlines():
        if match := re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\(\) \{", line):
            owner = match.group(1)
        elif line == "}":
            owner = NEW_WORK
        elif re.match(rf"^\s*{name}(\s|$)", line):
            found.add(owner)
    return found


def test_every_path_that_finishes_a_story_asks_the_closure_rule_through_finish_story():
    text = INVOKE.read_text(encoding="utf-8")
    assert callers(text, "notify_closure_if_complete") == {"finish_story"}
    finishers = callers(text, "finish_story")
    assert finishers and all(f.startswith("resume_") or f == NEW_WORK for f in finishers), finishers


def test_a_path_that_stopped_asking_the_closure_rule_is_detected():
    text = INVOKE.read_text(encoding="utf-8")
    changed = text.replace('    notify_closure_if_complete "$ISSUE_NUMBER" || true\n', "")
    assert changed != text and callers(changed, "notify_closure_if_complete") == set()


GH_FAKE = """#!/usr/bin/env bash
if [[ "$1 $2" == "api graphql" ]]; then cat "$FAKE_DIR/board.json"
elif [[ "$2" =~ issues/([0-9]+)$ ]]; then cat "$FAKE_DIR/issue-${BASH_REMATCH[1]}.json"
else exit 1; fi
"""


def graphql_board(cards: list[BoardCard]) -> dict[str, Any]:
    nodes = [{"id": c.item_id, "content": {"__typename": "Issue", "number": c.number, "state": "OPEN", "body": c.body,
                                          "repository": {"nameWithOwner": "o/r"}, "labels": {"nodes": []}},
              "fieldValueByName": {"name": c.status}} for c in cards]
    return {"data": {"repository": {"projectsV2": {"nodes": [{"id": "P", "fields": {"nodes": [
        {"id": "F", "name": "Status", "options": [{"id": "1", "name": "Done"}]}]},
        "items": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": nodes}}]}}}}


@needs_tools
def test_the_shim_through_real_hpw_notifies_once_for_the_last_two_stories_of_a_feature(tmp_path):
    (tmp_path / "gh").write_text(GH_FAKE, encoding="utf-8", newline="\n")
    (tmp_path / "gh").chmod(0o755)
    (tmp_path / "board.json").write_text(json.dumps(graphql_board(stories("In implementation", "In implementation"))), encoding="utf-8")
    (tmp_path / f"issue-{FEATURE}.json").write_text(json.dumps({"title": "Feature: Notifications", "body": f"Parent epic: #{EPIC}"}), encoding="utf-8")
    hpw = fake_hpw(tmp_path)
    script = "\n".join([
        "set -euo pipefail", 'REPO="o/r"', "DRY_RUN=false", f'HPW_BIN="{hpw.as_posix()}"', f"TARGET_BODY='{GROUP}'",
        f'export PATH="{tmp_path.as_posix()}:$PATH"', f'export FAKE_DIR="{tmp_path.as_posix()}"',
        "register_actionable_event() { printf '%s|%s|%s\\n' \"$1\" \"$2\" \"$4\"; }",
        function("notify_closure_if_complete"), f"notify_closure_if_complete {A}", "echo ---", f"notify_closure_if_complete {B}"])
    proc = subprocess.run([BASH, "-c", script], capture_output=True, text=True, env=windows_env(), timeout=120, check=False)
    assert proc.returncode == 0, proc.stderr
    first, second = proc.stdout.split("---\n")
    assert "feature_closure_confirmation" not in first
    assert second.count("feature_closure_confirmation|10|") == 1
    assert json.loads(second.split("|", 2)[2].splitlines()[0]) == {
        "feature_title": "Feature: Notifications", "summary_url": f"https://github.com/o/r/issues/{FEATURE}",
                                              "issue": FEATURE, "next_step": f"Next step: run `/verify-closure {FEATURE}` in Claude Code or Codex; then the PO replies yes on GitHub once the technical summary appears and runs /verify-closure {FEATURE} again to close the issue; no sends it back for rework and leaves it open."}


def test_closure_events_carry_the_issue_number_and_a_next_step_that_parses():
    """Issue #891: both closure events name ``/verify-closure <n>`` in Claude Code or Codex."""

    from headless_pr_workflow.next_step import parse

    board = FakeBoard(stories("Done", "In implementation"), BODIES)
    result = closure(board)
    for event in result["events"]:
        step = parse(event["context"]["next_step"])
        assert event["context"]["issue"] == event["issue"] == step.number
        assert step.command == "/verify-closure" and step.where == "Claude Code or Codex" and step.then


def test_closure_next_step_says_the_reply_alone_does_not_close_and_repeats_the_numbered_command():
    """Issue #922: after ``yes`` the PO runs the same ``/verify-closure <n>`` again; ``no`` leaves the issue open."""

    board = FakeBoard([*stories("Done", "In implementation"), card(FEATURE, f"Parent epic: #{EPIC}\n")], BODIES)
    events = closure(board)["events"]
    assert {e["event"] for e in events} == {"feature_closure_confirmation", "epic_closure_approval"}
    for event in events:
        text = event["context"]["next_step"]
        n = event["issue"]
        then = text.split("; then ", 1)[1]
        assert "closes the issue" not in then.split("again to close")[0]
        assert "reply yes closes" not in text
        assert "on GitHub once the technical summary appears" in then
        assert then.count(f"/verify-closure {n}") == 1 and f"runs /verify-closure {n} again to close the issue" in then
        assert "no sends it back for rework and leaves it open" in then
