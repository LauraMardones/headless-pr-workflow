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
PATHS = {NEW_WORK: "new work", "run_refine": "--refine", "resume_fix_round": "resume pass",
         "resume_continue_draft": "resume pass", "run_conflict_round": "resume pass",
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
    modes = [CALL.match(line).group(2) for line in notify_calls(changed)["run_refine"]]  # type: ignore[union-attr]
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
