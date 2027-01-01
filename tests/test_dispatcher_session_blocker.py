"""A session that ends without a PR because of an open blocker (issue #533).

Unit tests for the rule in ``dispatcher/session_blocker.py`` and the real
``scripts/dispatcher-invoke.sh`` driven with the fakes in ``tests/dispatcher_fakes.py``.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from headless_pr_workflow.dispatcher.cli import main as dispatcher_main
from headless_pr_workflow.dispatcher.gateway import GatewayError
from headless_pr_workflow.dispatcher.session_blocker import (blocker_declaration, blocker_declaration_result, open_session_blocker,
                                                              read_declaration,
                                                              read_session_blocker)
from tests.dispatcher_fakes import HAVE_TOOLS, Dispatcher

needs_tools = pytest.mark.skipif(not HAVE_TOOLS, reason="requires bash, jq and timeout")

STORY = 500
PO = "LauraMardones"


def blocked(kind: str = "dependency", by: str = "Claude Code (implementer, Sonnet)", at: str = "2026-11-09T05:33:22Z",
            login: str = "member", association: str = "MEMBER", url: str = "https://x/1") -> dict[str, Any]:
    return {"user": {"login": login}, "author_association": association, "created_at": at, "html_url": url,
            "body": f"## Blocked Declaration\n\nType: {kind}\nDeclared by: {by}\nUnblocked when: a thing\n"}


def reply(body: str, at: str, login: str = "member", association: str = "MEMBER") -> dict[str, Any]:
    return {"user": {"login": login}, "author_association": association, "created_at": at, "body": body}


class Comments:
    def __init__(self, comments: list[dict[str, Any]] | Exception) -> None:
        self.comments = comments

    def list_comments(self, number: int) -> list[dict[str, Any]]:
        if isinstance(self.comments, Exception):
            raise self.comments
        return self.comments


def read(comments: list[dict[str, Any]] | Exception) -> dict[str, Any]:
    return read_session_blocker(Comments(comments), STORY, env={"DECISION_BLOCKER_PO_LOGIN": PO}).to_dict()  # type: ignore[arg-type]


@pytest.mark.parametrize("kind", ["dependency", "decision", "external", "conflict", "resource"])
def test_ac5_an_open_session_blocker_is_reported_with_type_declarer_and_url(kind):
    out = read([blocked(kind)])

    assert out["result"] == "read" and out["ok"] is True and out["outcome"] == "open_blocker"
    assert (out["type"], out["declared_by"], out["url"], out["created_at"]) == (
        kind, "Claude Code (implementer, Sonnet)", "https://x/1", "2026-11-09T05:33:22Z")


@pytest.mark.parametrize("by", ["dispatcher", "codex-review-bookkeeping (GitHub Actions)"])
def test_ac4_automation_declarations_are_not_session_blockers(by):
    assert read([blocked("external", by)])["outcome"] == "none"


def test_ac4_a_person_whose_name_starts_like_automation_still_counts():
    assert read([blocked("dependency", "dispatcher-fan")])["outcome"] == "open_blocker"


def test_ac4_a_po_unblock_line_after_the_blocker_lifts_it():
    comments = [blocked(), reply("/unblock", "2026-11-09T06:00:00Z", login=PO, association="OWNER")]

    assert read(comments)["outcome"] == "none"


def test_ac4_an_unblock_line_before_the_blocker_does_not_lift_it():
    comments = [reply("/unblock", "2026-11-09T05:00:00Z", login=PO, association="OWNER"), blocked()]

    assert read(comments)["outcome"] == "open_blocker"


def test_ac4_an_unblock_line_from_someone_else_does_not_lift_it():
    assert read([blocked(), reply("/unblock", "2026-11-09T06:00:00Z", login="other")])["outcome"] == "open_blocker"


def test_ac4_a_trusted_unblocked_comment_after_the_blocker_lifts_it():
    comments = [blocked(), reply("Unblocked: the dependency closed.", "2026-11-09T06:00:00Z")]

    assert read(comments)["outcome"] == "none"


def test_ac4_an_untrusted_unblocked_comment_does_not_lift_it():
    comments = [blocked(), reply("Unblocked: done", "2026-11-09T06:00:00Z", login="stranger", association="NONE")]

    assert read(comments)["outcome"] == "open_blocker"


def test_ac4_a_blocker_from_an_untrusted_account_is_ignored():
    assert read([blocked(login="stranger", association="NONE")])["outcome"] == "none"


def test_ac3_an_older_open_blocker_survives_a_later_session_summary():
    comments = [blocked(at="2026-11-13T05:00:00Z"), reply("## Session Summary\nCommand: implement\n", "2026-11-13T06:00:00Z")]

    assert read(comments)["outcome"] == "open_blocker"


def test_the_dispatchers_later_blocker_does_not_hide_an_open_session_blocker():
    comments = [blocked(at="2026-11-09T05:33:22Z"), blocked("external", "dispatcher", at="2026-11-09T05:33:28Z")]

    assert read(comments)["created_at"] == "2026-11-09T05:33:22Z"


def test_the_newest_open_declaration_is_reported():
    comments = [blocked("dependency", at="2026-11-09T05:00:00Z"), blocked("decision", "Codex", at="2026-11-09T07:00:00Z")]

    out = read(comments)
    assert (out["type"], out["declared_by"]) == ("decision", "Codex")


def test_ac5_a_read_failure_is_unreadable_and_names_no_blocker():
    out = read(GatewayError("list comments", "HTTP 502"))

    assert out["result"] == "unreadable" and out["ok"] is False and out["outcome"] == "none"


def test_a_comment_without_a_declared_by_line_is_not_a_session_blocker():
    comment = blocked()
    comment["body"] = "## Blocked Declaration\n\nType: dependency\n"

    assert open_session_blocker(_facts(), [comment]) is None


def _facts():
    from headless_pr_workflow.dispatcher.facts import _Facts

    return _Facts(Comments([]), {"DECISION_BLOCKER_PO_LOGIN": PO})  # type: ignore[arg-type]


def test_the_cli_prints_one_json_line_and_exits_zero(capsys):
    code = dispatcher_main(["session-blocker", "read", "--repo", "o/r", "--issue", str(STORY)],
                           gateway_factory=lambda repo: Comments([blocked()]))  # type: ignore[arg-type,return-value]

    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["block"] == "session-blocker" and out["outcome"] == "open_blocker"


# ── the dispatcher run (AC 1, 2, 3, 4, 6) ────────────────────────────────────

def po_events(d: Dispatcher) -> list[dict]:
    return [e for e in d.queued_events if e["event"] == "po_blocker"]


def session_blocks(d: Dispatcher, kind: str, by: str = "Claude Code (implementer, Sonnet)") -> None:
    body = f"## Blocked Declaration\\n\\nType: {kind}\\nDeclared by: {by}\\nUnblocked when: a thing\\n"
    d.on_session("implement", f"""f="$MOCK_DIR/comments_{STORY}.json"; [[ -f "$f" ]] || echo '[]' > "$f"
jq '. + [{{"user":{{"login":"hpw-bot"}},"author_association":"COLLABORATOR","body":"{body}","created_at":"2026-10-13T11:00:00Z"}}]' "$f" > "$f.tmp" && mv "$f.tmp" "$f"
""")


@needs_tools
@pytest.mark.parametrize("kind", ["dependency", "decision"])
def test_ac1_ac2_ac6_a_session_blocker_without_a_pr_ends_quietly(tmp_path, kind):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Ready to implement")
    session_blocks(d, kind)

    proc = d.run_issue(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [f"implement {STORY}"]
    assert d.posted(STORY) == []
    assert f"[HANDOFF] #{STORY}: /implement ended without a PR; open Blocked Declaration (Type: {kind}) from " \
           "Claude Code (implementer, Sonnet): " in proc.stdout
    assert "no dispatcher blocker" in proc.stdout and "No linked open PR" not in proc.stderr + proc.stdout
    assert po_events(d) == []
    expected = ["decision_blocker"] if kind == "decision" else []
    assert [e["event"] for e in d.queued_events] == expected


@needs_tools
def test_ac3_an_open_blocker_from_before_the_session_is_enough(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Ready to implement")
    d.add_comment(STORY, "## Blocked Declaration\n\nType: dependency\nDeclared by: Claude Code (implementer, Sonnet)\n"
                         "Unblocked when: a thing\n", at="2026-11-13T05:00:00Z")
    d.add_comment(STORY, "## Session Summary\nCommand: implement\n", at="2026-11-13T06:00:00Z")

    proc = d.run_issue(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.posted(STORY) == [] and po_events(d) == []
    assert "no dispatcher blocker" in proc.stdout


@needs_tools
@pytest.mark.parametrize("setup", ["none", "dispatcher", "bookkeeping", "lifted", "untrusted"])
def test_ac4_without_an_open_session_blocker_the_dispatcher_blocks_as_before(tmp_path, setup):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Ready to implement")
    declaration = "## Blocked Declaration\n\nType: dependency\nDeclared by: {}\nUnblocked when: a thing\n"
    if setup == "dispatcher":
        d.add_comment(STORY, declaration.format("dispatcher"))
    if setup == "bookkeeping":
        d.add_comment(STORY, declaration.format("codex-review-bookkeeping (GitHub Actions)"))
    if setup == "lifted":
        d.add_comment(STORY, declaration.format("Claude Code"))
        d.add_comment(STORY, "/unblock", login=PO)
    if setup == "untrusted":
        d.add_comment(STORY, declaration.format("Claude Code"), login="stranger")
        comments = d._read(f"comments_{STORY}.json")
        comments[-1]["author_association"] = "NONE"
        d._write(f"comments_{STORY}.json", comments)

    proc = d.run_issue(STORY)

    assert proc.returncode != 0
    assert "Error: No linked open PR found" in proc.stderr + proc.stdout
    blockers = [b for b in d.posted(STORY) if "/implement completes successfully" in b]
    assert len(blockers) == 1 and len(po_events(d)) == 1


# ── the one open-blocker rule (issue #646) ───────────────────────────────────
# ``decide_open_blocker`` decides every case the copies listed under ``open_blocker`` in
# ``rules.py`` decide (the parity cases of ``tests/test_dispatcher_parity_in_flight.py``), with
# the divergences resolved: the declaration types are a caller input (po-dependency, po-decision),
# the PO's /unblock and a member's Unblocked comment lift a non-decision declaration
# (dependency-then-po-unblock, dependency-then-member-unblocked), an automation declaration blocks
# unless the caller leaves its declarer out (automation-dependency, #556 → Decisions, case (7)),
# and an unreadable read fails closed (comments-unreadable).

from headless_pr_workflow.dispatcher.facts import _Facts  # noqa: E402
from headless_pr_workflow.dispatcher.session_blocker import (  # noqa: E402
    AUTOMATION_DECLARERS,
    decide_open_blocker,
    read_open_blocker,
)
from headless_pr_workflow.dispatcher.status import other_blocker_open  # noqa: E402

BOT = "hpw-bot"
HEAD = "abc1234"
FOUR = ("dependency", "external", "conflict", "resource")
T0, T1, T2 = "2026-11-09T05:00:00Z", "2026-11-09T06:00:00Z", "2026-11-09T07:00:00Z"


def po(body: str, at: str = T1) -> dict[str, Any]:
    return reply(body, at, login=PO, association="OWNER")


def automation(kind: str = "dependency", at: str = T0, marker: str = "") -> dict[str, Any]:
    comment = blocked(kind, "dispatcher", at, login=BOT, association="NONE")
    comment["user"]["type"] = "Bot"
    comment["body"] += marker
    return comment


def rule(comments: list[dict[str, Any]], **inputs: Any) -> dict[str, Any] | None:
    return decide_open_blocker(_facts(), comments, **inputs)


@pytest.mark.parametrize("kind", ["decision", "dependency", "external", "conflict", "resource"])
def test_646_each_declaration_type_is_open_with_the_default_types(kind):
    found = rule([blocked(kind, at=T0)])

    assert found == {"type": kind, "declared_by": "Claude Code (implementer, Sonnet)", "url": "https://x/1",
                     "created_at": T0}


def test_646_po_dependency_the_types_are_a_caller_input():
    # Divergence po-dependency: latest_decision_blocker_json reads only decision declarations.
    comments = [blocked("dependency", login=PO, association="OWNER")]

    assert rule(comments) is not None and rule(comments, types=FOUR) is not None
    assert rule(comments, types=("decision",)) is None


def test_646_po_decision_the_four_other_types_leave_a_decision_out():
    # Divergence po-decision: other_blocker_open and dependency_blocker read no decision declaration.
    comments = [blocked("decision", login=PO, association="OWNER")]

    assert rule(comments) is not None and rule(comments, types=("decision",)) is not None
    assert rule(comments, types=FOUR) is None and rule(comments, types=("dependency",)) is None


@pytest.mark.parametrize("kind", ["decision", "dependency", "external", "conflict", "resource"])
def test_646_dependency_then_po_unblock_a_later_po_unblock_line_lifts_every_type(kind):
    assert rule([blocked(kind, at=T0), po("Go ahead.\n  /unblock  ")]) is None


@pytest.mark.parametrize("body,at,login", [
    ("Please /unblock this.", T1, PO),   # the word in prose
    ("/UNBLOCK", T1, PO),                # not the exact line
    ("/unblock", T1, "member"),          # not the PO
    ("/unblock", "2026-11-09T04:00:00Z", PO),  # before the declaration
])  # fmt: skip
def test_646_an_unblock_that_is_not_the_pos_later_line_does_not_lift(body, at, login):
    assert rule([blocked(at=T0), reply(body, at, login=login, association="OWNER")]) is not None


@pytest.mark.parametrize("kind", ["dependency", "external", "conflict", "resource"])
def test_646_dependency_then_member_unblocked_lifts_a_non_decision_declaration(kind):
    assert rule([blocked(kind, at=T0), reply("Unblocked: the dependency is closed.", T1)]) is None


def test_646_an_unblocked_comment_does_not_lift_a_decision_declaration():
    # PROJECT-STATUS.md → Resolution 1: only the PO's /unblock line resolves a decision blocker.
    # open_session_blocker lifts it today; the one rule follows the contract (#649 switches the caller).
    assert rule([blocked("decision", at=T0), reply("Unblocked: done.", T1)]) is not None


@pytest.mark.parametrize("body,login,association", [
    ("Unblocked: done.", "stranger", "NONE"),             # untrusted
    ("## Blocked Declaration\n\nUnblocked when: x", "member", "MEMBER"),  # a declaration's own field
])  # fmt: skip
def test_646_an_untrusted_or_declaration_unblocked_line_does_not_lift(body, login, association):
    assert rule([blocked(at=T0), reply(body, T1, login=login, association=association)]) is not None


def test_646_automation_dependency_blocks_unless_the_caller_leaves_its_declarer_out():
    # Divergence automation-dependency, resolved by the PO on 2026-11-16 (#556 → Decisions, case (7)).
    comments = [automation()]

    assert rule(comments) is not None and rule(comments)["declared_by"] == "dispatcher"
    assert rule(comments, exclude_declarers=AUTOMATION_DECLARERS) is None
    assert rule([blocked(by="codex-review-bookkeeping (GitHub Actions)")], exclude_declarers=AUTOMATION_DECLARERS) is None
    assert rule([blocked(by="dispatcher-fan")], exclude_declarers=AUTOMATION_DECLARERS) is not None


def test_646_an_untrusted_declaration_does_not_count():
    assert rule([blocked(login="stranger", association="NONE")]) is None


def test_646_the_newest_open_declaration_is_reported_and_a_lifted_one_is_skipped():
    comments = [blocked("decision", at=T0, url="https://x/0"), blocked("dependency", at=T1, url="https://x/1"),
                reply("Unblocked: the dependency is closed.", T2)]

    assert rule(comments)["url"] == "https://x/0"  # the decision declaration stays open
    assert rule(comments + [blocked("external", at="2026-11-09T08:00:00Z", url="https://x/2")])["url"] == "https://x/2"


def test_646_the_conflict_round_head_filter_drops_a_bot_declaration_for_another_head():
    stale = automation(marker="\n<!-- hpw:dispatcher action=conflict-round pr=900 head=def5678 -->")
    current = automation(marker=f"\n<!-- hpw:dispatcher action=conflict-round pr=900 head={HEAD.upper()} -->")

    assert rule([stale], bot=BOT, head=HEAD) is None
    assert rule([current], bot=BOT, head=HEAD) is not None
    assert rule([automation()], bot=BOT, head=HEAD) is not None  # no marker: not stale
    assert rule([stale]) is not None  # no head given: no filter


def test_646_the_bot_login_is_trusted_as_in_the_conflict_round():
    comment = blocked(login=BOT, association="NONE")

    assert rule([comment]) is None and rule([comment], bot=BOT, head=HEAD) is not None


def test_646_a_passing_refine_summary_after_a_dependency_declaration_lifts_it():
    # facts.dependency_blocker (#529): a later passing refine Session Summary lifts a dependency declaration only.
    assert rule([blocked("dependency", at=T0)], refine_pass_at=T1) is None
    assert rule([blocked("dependency", at=T1)], refine_pass_at=T0) is not None
    assert rule([blocked("external", at=T0)], refine_pass_at=T1) is not None


def test_646_a_declaration_without_a_type_line_counts_only_for_any_type():
    comment = blocked()
    comment["body"] = "## Blocked Declaration\n\nUnblocked when: a thing\n"

    assert rule([comment]) is None
    assert rule([comment], types=None) == {"type": None, "declared_by": None, "url": "https://x/1",
                                          "created_at": "2026-11-09T05:33:22Z"}


def test_646_the_heading_must_start_a_line():
    comment = blocked()
    comment["body"] = "Quoted: ## Blocked Declaration\nType: dependency\nDeclared by: member\n"

    assert rule([comment]) is None


CROSS = {
    "po-dependency": [blocked("dependency", login=PO, association="OWNER")],
    "po-decision": [blocked("decision", login=PO, association="OWNER")],
    "dependency-then-po-unblock": [blocked(at=T0), po("/unblock")],
    "dependency-then-member-unblocked": [blocked(at=T0), reply("Unblocked: the dependency is closed.", T1)],
    "automation-dependency": [automation()],
    "external-then-dependency-unblocked": [blocked("external", at=T0), blocked("dependency", at=T1),
                                           reply("Unblocked: done.", T2)],
    "unblock-before": [po("/unblock", T0), blocked(at=T1)],
    "untrusted": [blocked(login="stranger", association="NONE")],
    "none": [reply("A comment.", T0)],
}


@pytest.mark.parametrize("case", sorted(CROSS))
def test_646_the_rule_decides_as_each_python_copy_with_that_copys_inputs(case):
    comments, facts = CROSS[case], _facts()

    assert (rule(comments, types=FOUR, po_unblock=False) is not None) is other_blocker_open(facts, comments)
    assert (rule(comments, types=FOUR) is not None) is other_blocker_open(facts, comments, po_unblock=True)
    assert (rule(comments, types=("dependency",)) is not None) is (facts.dependency_blocker(comments, {})["state"] == "open")
    assert rule(comments, exclude_declarers=AUTOMATION_DECLARERS) == open_session_blocker(facts, comments)


# ── the CLI: session-blocker decide | open (ADR-014 call contract) ───────────


def run(argv: list[str], capsys, gateway: Any = None) -> tuple[int, dict[str, Any]]:
    code = dispatcher_main(argv, gateway_factory=lambda repo: gateway)  # type: ignore[arg-type,return-value]
    return code, json.loads(capsys.readouterr().out)


def test_646_decide_reports_the_open_declaration(tmp_path, capsys):
    path = tmp_path / "comments.json"
    path.write_text(json.dumps([automation()]))

    code, out = run(["session-blocker", "decide", "--input", str(path), "--po-login", PO], capsys)
    assert code == 0 and out["ok"] is True and out["block"] == "session-blocker" and out["operation"] == "decide"
    assert out["result"] == "read" and out["outcome"] == "open" and out["declared_by"] == "dispatcher"

    code, out = run(["session-blocker", "decide", "--input", str(path), "--exclude-declarer", "dispatcher"], capsys)
    assert code == 0 and out["outcome"] == "none"


def test_646_decide_passes_each_caller_input(tmp_path, capsys):
    path = tmp_path / "comments.json"
    path.write_text(json.dumps([blocked("decision", at=T0), po("/unblock", T1)]))
    base = ["session-blocker", "decide", "--input", str(path)]

    assert run(base + ["--po-login", PO], capsys)[1]["outcome"] == "none"
    assert run(base + ["--po-login", "someone-else"], capsys)[1]["outcome"] == "open"
    assert run(base + ["--po-login", "someone-else", "--type", "dependency"], capsys)[1]["outcome"] == "none"


@pytest.mark.parametrize("content", ["not json", '{"a": 1}', "[1, 2]"])
def test_646_decide_fails_closed_on_unreadable_input(tmp_path, capsys, content):
    path = tmp_path / "comments.json"
    path.write_text(content)

    code, out = run(["session-blocker", "decide", "--input", str(path)], capsys)
    assert code == 3 and out["ok"] is False and out["result"] == "unreadable" and out["outcome"] == "unreadable"


def test_646_decide_fails_closed_on_a_missing_input_file(tmp_path, capsys):
    code, out = run(["session-blocker", "decide", "--input", str(tmp_path / "absent.json")], capsys)
    assert code == 3 and out["outcome"] == "unreadable"


def test_646_open_reads_the_story_and_fails_closed_when_the_comments_are_unreadable(capsys):
    argv = ["session-blocker", "open", "--repo", "o/r", "--issue", str(STORY), "--po-login", PO]

    code, out = run(argv, capsys, Comments([blocked()]))
    assert code == 0 and out["operation"] == "open" and out["outcome"] == "open" and out["type"] == "dependency"

    code, out = run(argv, capsys, Comments(GatewayError("list comments", "HTTP 502")))
    assert code == 3 and out["result"] == "unreadable" and out["outcome"] == "unreadable"


def test_646_read_open_blocker_uses_the_po_login_of_its_environment():
    comments = Comments([blocked(at=T0), po("/unblock")])

    assert read_open_blocker(comments, STORY, env={"DECISION_BLOCKER_PO_LOGIN": PO}).fields["outcome"] == "none"  # type: ignore[arg-type]
    assert read_open_blocker(comments, STORY, env={"DECISION_BLOCKER_PO_LOGIN": "someone-else"}).fields["outcome"] == "open"  # type: ignore[arg-type]


@pytest.mark.parametrize("extra", [["--type", "blocked"], ["--bot", BOT], ["--head", HEAD], ["--any-type", "--type", "decision"]])
def test_646_invalid_inputs_exit_two(tmp_path, capsys, extra):
    code, out = run(["session-blocker", "decide", "--input", str(tmp_path / "x.json")] + extra, capsys)
    assert code == 2 and out["result"] == "invalid"


def test_646_open_needs_a_repository(capsys):
    code, out = run(["session-blocker", "open", "--issue", str(STORY)], capsys)
    assert code == 2 and out["result"] == "invalid"


# ── the finding outcome (issue #507) ─────────────────────────────────────────

def summary(next_: str = "finding", at: str = "2026-11-09T06:00:00Z", login: str = "member", association: str = "MEMBER",
            command: str = "implement") -> dict[str, Any]:
    body = f"## Session Summary\nCommand: {command}\nIssue/PR: #{STORY}\nHead: abc\nChecks: pass\nBlockers: none\nNext: {next_}"
    return {**reply(body, at, login, association), "html_url": "https://x/finding"}


def test_ac3_a_trusted_finding_summary_is_reported_with_url_and_time():
    out = read([summary()])
    assert out["outcome"] == "finding" and out["url"] == "https://x/finding" and out["created_at"] == "2026-11-09T06:00:00Z"


@pytest.mark.parametrize("next_", ["review", "implementation"])
def test_ac3_other_next_actions_are_no_finding(next_):
    assert read([summary(next_)])["outcome"] == "none"


def test_ac3_a_review_summary_is_no_finding():
    assert read([summary(command="review")])["outcome"] == "none"


def test_ac3_an_untrusted_finding_is_ignored():
    assert read([summary(login="stranger", association="NONE")])["outcome"] == "none"


def test_ac3_a_po_unblock_after_the_finding_lifts_it():
    assert read([summary(), reply("/unblock", "2026-11-09T07:00:00Z", login=PO, association="OWNER")])["outcome"] == "none"


def test_ac3_a_po_unblock_before_the_finding_does_not_lift_it():
    unblock = reply("/unblock", "2026-11-09T05:00:00Z", login=PO, association="OWNER")
    assert read([unblock, summary()])["outcome"] == "finding"


def test_ac3_a_later_implement_summary_supersedes_the_finding():
    assert read([summary(), summary("review", at="2026-11-09T08:00:00Z")])["outcome"] == "none"


def test_ac3_an_open_blocker_wins_over_a_finding():
    out = read([summary(), blocked("dependency", at="2026-11-09T05:00:00Z")])
    assert out["outcome"] == "open_blocker"


@needs_tools
def test_ac1_ac6_a_finding_without_a_pr_ends_cleanly(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Ready to implement")
    d.on_session("implement", f"""f="$MOCK_DIR/comments_{STORY}.json"; [[ -f "$f" ]] || echo '[]' > "$f"
jq '. + [{{"user":{{"login":"hpw-bot"}},"author_association":"COLLABORATOR","html_url":"https://x/finding","body":"## Session Summary\\nCommand: implement\\nNext: finding\\n","created_at":"2026-10-13T11:00:00Z"}}]' "$f" > "$f.tmp" && mv "$f.tmp" "$f"
""")

    proc = d.run_issue(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [f"implement {STORY}"]
    assert d.posted(STORY) == [] and d.queued_events == []
    assert f"[HANDOFF] #{STORY}: /implement ended without a PR; finding recorded in https://x/finding" in proc.stdout
    assert "No linked open PR" not in proc.stderr + proc.stdout


@needs_tools
def test_ac4_a_lifted_finding_keeps_the_dispatchers_blocker(tmp_path):
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Ready to implement")
    d.add_comment(STORY, "## Session Summary\nCommand: implement\nNext: finding\n")
    d.add_comment(STORY, "/unblock", login=PO)

    proc = d.run_issue(STORY)

    assert proc.returncode != 0 and "Error: No linked open PR found" in proc.stderr + proc.stdout
    assert len(po_events(d)) == 1


# ── The blocker after a failed step (issue #684) ─────────────────────────────

def test_684_mid_cycle_declaration_takes_its_defaults_from_the_failed_step():
    out = blocker_declaration("mid-cycle", 7, "T", "dispatcher", step="review", marker="<!-- m -->", reason="why")

    assert out["type"] == "external" and out["register"] is True
    assert out["unblocked_when"] == "/review completes successfully for #7 with exit code 0"
    assert out["state"] == "execution loop halted after /review failed; board reflects last successful state"
    assert out["next_step"].startswith("Next step: ") and "`/review 7`" in out["next_step"]
    assert out["body"].endswith("Cause: why\n\n<!-- m -->")
    assert out["body"].startswith("## Blocked Declaration\nType: external\nDeclared by: dispatcher\nBlocks: #7 — T\n")


def test_684_conflict_declaration_has_type_conflict_and_queues_no_po_event():
    out = blocker_declaration("conflict", 7, "T", "dispatcher", unblocked_when="a slot is free")

    assert out["type"] == "conflict" and out["register"] is False
    assert "Type: conflict" in out["body"] and "Unblocked when: a slot is free" in out["body"]
    assert out["body"].endswith("State of in-progress work: none\n" + out["next_step"])
    assert "`/implement 7`" in out["next_step"]


def test_684_once_declaration_keeps_the_callers_type_state_and_marker():
    out = blocker_declaration("once", 7, "T", "dispatcher", type_="resource", marker="<!-- m -->",
                              unblocked_when="the PO acts", state="stuck",
                              next_step=("/unblock", "7", "a reply on GitHub", "the story resumes"))

    assert out["type"] == "resource" and out["register"] is True and out["reason"] == ""
    assert "Type: resource" in out["body"] and out["body"].endswith(out["next_step"] + "\n\n<!-- m -->")


def test_684_a_rejected_next_step_part_posts_the_blocker_without_the_field():
    out = blocker_declaration("once", 7, "T", "dispatcher", type_="resource", unblocked_when="x", state="y",
                              next_step=("", "", "", ""))

    assert out["next_step"] == "" and "Next step" not in out["body"]


@pytest.mark.parametrize("kind,parts", [("nope", {}), ("mid-cycle", {}), ("conflict", {}), ("once", {"type_": "resource"})])
def test_684_a_missing_part_or_unknown_kind_is_unreadable(kind, parts):
    result = blocker_declaration_result(kind, 7, "T", "dispatcher", **parts)

    assert result.result == "unreadable" and result.exit_code == 3


def test_684_declare_runs_through_the_cli(capsys):
    code = dispatcher_main(["session-blocker", "declare", "--kind=mid-cycle", "--issue=7", "--title=-T", "--declared-by=dispatcher",
                            "--step=implement", "--marker=", "--ns-then="])

    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["ok"] is True and out["block"] == "session-blocker" and out["operation"] == "declare"
    assert "Blocks: #7 — -T" in out["body"]


# ── what is posted after /implement (issue #777) ─────────────────────────────

HEAD = "abcdef1234567890"
PR = {"number": 9, "draft": False, "head": HEAD}
MARKER = f"<!-- hpw:dispatcher action=fix-round-attempt pr=9 head={HEAD} -->"
SESSION = {"outcome": "open_blocker", "type": "decision", "declared_by": "claude", "url": "https://x/c"}


def posted(monkeypatch: pytest.MonkeyPatch | None = None, rule: dict[str, Any] | None = None, **facts: Any) -> dict[str, Any]:
    from headless_pr_workflow.dispatcher import session_blocker as sb

    if rule is not None:
        assert monkeypatch is not None
        monkeypatch.setattr(sb, "no_push_round_expected", lambda *a: rule)
    out = sb.post_implement_outcome({"issue": 7, "reviewer": "codex", "pr": None, "head_before": "", "session": None,
                                     "conflicts": False, "due": False, "no_push": None, **facts})
    return {"outcome": out["outcome"], **out["post"]}


def test_777_open_blocker_and_finding_post_only_a_log_line() -> None:
    out = posted(session=SESSION)
    assert out["outcome"] == "open_blocker" and out["blocker"] is None and out["note"] is None and out["error"] is None
    assert out["log"] == ["[HANDOFF] #7: /implement ended without a PR; open Blocked Declaration (Type: decision) from claude: "
                          "https://x/c; no dispatcher blocker"]
    out = posted(session={"outcome": "finding", "url": "https://x/f"})
    assert out["outcome"] == "finding" and out["blocker"] is None and "finding recorded in https://x/f" in out["log"][0]


@pytest.mark.parametrize("session", [None, {"outcome": "none"}, "garbage"])
def test_777_no_pr_and_an_unreadable_session_post_the_failed_session_blocker(session: Any) -> None:
    out = posted(session=session)
    assert out["outcome"] == "no_pr" and out["error"] == "Error: No linked open PR found for #7 after /implement."
    assert out["blocker"]["failed"] is True and out["blocker"]["marker"] == "" and out["blocker"]["next"] == ["", "", "", ""]


def test_777_draft_pr_posts_the_generic_blocker_and_a_conflict_the_conflict_blocker() -> None:
    out = posted(pr={**PR, "draft": True})
    assert out["outcome"] == "draft" and out["error"] == "Error: PR #9 for #7 is still a draft after /implement."
    assert out["blocker"]["failed"] is False and out["blocker"]["reason"] == "" and out["blocker"]["next"] == ["", "", "", ""]
    out = posted(pr={**PR, "draft": True}, conflicts=True)
    blocker = out["blocker"]
    assert out["outcome"] == "draft_conflict" and "conflicts with main" in out["error"]
    assert "merge conflict with main" in blocker["reason"] and blocker["failed"] is False
    assert blocker["unblocked_when"] == "the PR branch is merged with main and the conflict resolved"
    assert blocker["next"][:3] == ["/implement", "7", "Claude Code or Codex"] and "/unblock on #7" in blocker["next"][3]


def test_777_a_new_head_hands_off_without_a_note_or_blocker() -> None:
    out = posted(pr=PR, head_before="0123456", due=True)
    assert out["outcome"] == "hand_off" and out["note"] is None and out["blocker"] is None
    assert out["log"] == ["#7: findings are already recorded for the new head abcdef1; the next run starts the fix round.",
                          "[HANDOFF] #7: handed to the Codex review loop (codex) on PR #9; no /review session started"]
    assert posted(pr=PR)["log"] == [out["log"][1]]


def test_777_a_round_that_waits_for_the_po_records_the_attempt_and_hands_off_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    rule = {"expected": True, "missing_request": False, "reason": "waiting for the PO's decision"}
    out = posted(monkeypatch, rule, pr=PR, head_before=HEAD, due=True)
    assert out["outcome"] == "waits_for_po" and out["blocker"] is None
    assert out["note"].startswith("Dispatcher: /implement completed on PR #9 at head abcdef1 without a new commit "
                                  "(waiting for the PO's decision); no further fix round starts on this head")
    assert out["note"].endswith("\n\n" + MARKER)
    assert out["log"][1] == "[HANDOFF] #7: waiting for the PO on PR #9; no review request, no status change"


def test_777_the_post_waiver_round_records_the_attempt_then_hands_off(monkeypatch: pytest.MonkeyPatch) -> None:
    rule = {"expected": True, "missing_request": False, "reason": "post-waiver round: the PO's /unblock follows the decision blocker"}
    out = posted(monkeypatch, rule, pr=PR, head_before=HEAD, due=True)
    assert out["outcome"] == "hand_off" and out["blocker"] is None and out["note"].endswith(MARKER)
    assert out["log"] == ["[HANDOFF] #7: handed to the Codex review loop (codex) on PR #9; no /review session started"]


def test_777_a_post_waiver_round_without_a_request_posts_the_missing_request_blocker(monkeypatch: pytest.MonkeyPatch) -> None:
    out = posted(monkeypatch, {"expected": False, "missing_request": True, "reason": ""}, pr=PR, head_before=HEAD, due=True)
    blocker = out["blocker"]
    assert out["outcome"] == "missing_request" and out["note"] is None and "posted no review request on PR #9" in out["error"]
    assert blocker["marker"] == MARKER and blocker["failed"] is False
    assert blocker["unblocked_when"] == "a review request for head abcdef1 is posted on PR #9 and the PO posts /unblock"
    assert blocker["next"][:3] == ["/implement", "7", "Claude Code or Codex"]
    assert blocker["next"][3].startswith("the review request for head abcdef1 is posted on PR #9; the PO then replies /unblock on #7")


def test_777_a_round_that_pushed_nothing_posts_the_marker_blocker(monkeypatch: pytest.MonkeyPatch) -> None:
    out = posted(monkeypatch, {"expected": False, "missing_request": False, "reason": ""}, pr=PR, head_before=HEAD, due=True)
    assert out["outcome"] == "pushed_nothing" and out["note"] is None
    assert out["error"] == "Error: /implement for #7 pushed no new commit to PR #9; the findings recorded for head abcdef1 are still open."
    assert out["blocker"] == {"failed": False, "marker": MARKER, "reason": "", "unblocked_when": "", "state": "",
                              "next": ["", "", "", ""]}


def test_777_the_cli_returns_the_post_object_and_fails_closed_on_a_non_object(capsys: pytest.CaptureFixture[str],
                                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    import io

    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"issue": 7, "pr": None, "session": None})))
    code = dispatcher_main(["session-blocker", "outcome"])
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["outcome"] == "no_pr" and out["post"]["blocker"]["failed"] is True
    monkeypatch.setattr("sys.stdin", io.StringIO("[]"))
    code = dispatcher_main(["session-blocker", "outcome"])
    assert code == 3 and json.loads(capsys.readouterr().out)["ok"] is False


def test_813_turn_budget_handoff_names_the_cause_and_the_unblock_step_else_the_generic_blocker() -> None:
    pr = {"number": 9, "draft": True, "head": HEAD}
    budget = {"outcome": "none", "turn_budget": {"limit": 110, "handoff": 73}}
    out = posted(pr=pr, session=budget, push_state="2 commit(s) pushed; branch b")
    blocker = out["blocker"]
    assert out["outcome"] == "draft" and blocker["failed"] is False
    assert "turn limit 110, hand-off at 73" in blocker["reason"] and blocker["state"] == "2 commit(s) pushed; branch b"
    assert blocker["next"][0] == "/unblock" and blocker["next"][1] == "7"
    generic = posted(pr=pr, session={"outcome": "none"})["blocker"]
    assert generic["failed"] is False and generic["reason"] == "" and generic["next"] == ["", "", "", ""]


# ── a draft PR whose pytest check is pending (issue #841) ────────────────────

DRAFT = {**PR, "draft": True}


def _runs(*runs: tuple[str, str | None, str]) -> dict[str, Any]:
    return {"check_runs": [{"name": "pytest", "status": status, "conclusion": conclusion, "started_at": at}
                           for status, conclusion, at in runs]}


@pytest.mark.parametrize("status", ["queued", "in_progress"])
def test_841_a_draft_with_a_pending_pytest_check_posts_nothing(status: str) -> None:
    out = posted(pr=DRAFT, check_runs=_runs((status, None, "2026-12-06T10:00:00Z")), session={"outcome": "none"})
    assert out["outcome"] == "draft_pending" and out["blocker"] is None and out["error"] is None and out["note"] is None
    assert out["log"] == ["[HANDOFF] #7: /implement completed; draft PR #9 waits for pytest on head abcdef1; "
                          "no dispatcher blocker, the silent-stop rule continues it"]


def test_841_the_newest_pytest_run_decides() -> None:
    older_red = _runs(("completed", "failure", "2026-12-06T09:00:00Z"), ("queued", None, "2026-12-06T10:00:00Z"))
    assert posted(pr=DRAFT, check_runs=older_red)["outcome"] == "draft_pending"
    newer_red = _runs(("queued", None, "2026-12-06T09:00:00Z"), ("completed", "failure", "2026-12-06T10:00:00Z"))
    assert posted(pr=DRAFT, check_runs=newer_red)["outcome"] == "draft"


@pytest.mark.parametrize("check_runs", [
    _runs(("completed", "failure", "2026-12-06T10:00:00Z")), _runs(("completed", "success", "2026-12-06T10:00:00Z")),
    {"check_runs": []}, {"check_runs": [{"name": "lint", "status": "in_progress"}]}, None, "garbage",
])
def test_841_a_red_green_absent_or_unreadable_check_keeps_the_draft_blocker(check_runs: Any) -> None:
    out = posted(pr=DRAFT, check_runs=check_runs)
    assert out["outcome"] == "draft" and out["blocker"] is not None and out["error"]


def test_841_a_conflict_or_a_turn_budget_hand_off_keeps_its_blocker_over_a_pending_check() -> None:
    pending = _runs(("in_progress", None, "2026-12-06T10:00:00Z"))
    assert posted(pr=DRAFT, check_runs=pending, conflicts=True)["outcome"] == "draft_conflict"
    budget = {"outcome": "none", "turn_budget": {"limit": 110, "handoff": 73}}
    out = posted(pr=DRAFT, check_runs=pending, session=budget)
    assert out["outcome"] == "draft" and "turn limit 110" in out["blocker"]["reason"]


# ── a stopped dispatcher draft names the PO's /unblock (issue #880) ──────────

UNBLOCK_NEXT = ["/unblock", "7", "a reply on GitHub", "the dispatcher continues /implement 7 on draft PR #9 on its next run"]
UNBLOCK_WHEN = "the PO replies /unblock on #7; the dispatcher then continues /implement 7 on the same branch and PR #9"


def _declared(blocker: dict[str, Any]) -> dict[str, Any]:
    """The declaration ``post_mid_cycle_blocker`` posts for a ``_post_for`` blocker (``post_blocker mid-cycle``)."""

    return blocker_declaration("mid-cycle", 7, "T", "dispatcher", step="implement", marker=blocker["marker"],
                               reason=blocker["reason"], unblocked_when=blocker["unblocked_when"],
                               state=blocker["state"], next_step=tuple(blocker["next"]))


def assert_unblock_blocker(declaration: dict[str, Any]) -> None:
    """AC 1, AC 3: the /unblock next step, and /implement named only as what the dispatcher continues."""

    body = declaration["body"]
    assert declaration["type"] == "external" and declaration["register"] is True
    assert "Declared by: dispatcher" in body and f"Unblocked when: {UNBLOCK_WHEN}" in body
    assert declaration["next_step"] == ("Next step: reply `/unblock` on #7 on GitHub; then the dispatcher continues "
                                        "/implement 7 on draft PR #9 on its next run.")
    assert "`/implement" not in body and "run `/" not in body and "Claude Code or Codex" not in body
    assert "/implement 7" not in body.replace("the dispatcher continues /implement 7", "").replace(
        "the dispatcher then continues /implement 7", "")


@pytest.mark.parametrize("executor", ["claude-code-opus", "claude-code-sonnet"])
def test_880_ac1_a_stopped_draft_names_the_unblock_reply(executor: str) -> None:
    out = posted(pr=DRAFT, session={"outcome": "none"}, executor=executor, push_state="1 commit(s) pushed; branch b")
    blocker = out["blocker"]
    assert out["outcome"] == "draft" and out["error"] == "Error: PR #9 for #7 is still a draft after /implement."
    assert blocker["next"] == UNBLOCK_NEXT and blocker["unblocked_when"] == UNBLOCK_WHEN
    assert blocker["failed"] is False and blocker["reason"] == "" and blocker["state"] == "1 commit(s) pushed; branch b"
    assert_unblock_blocker(_declared(blocker))


def test_880_ac1_a_conflicting_draft_keeps_its_cause_and_names_the_unblock_reply() -> None:
    out = posted(pr=DRAFT, conflicts=True, executor="claude-code-opus")
    blocker = out["blocker"]
    assert out["outcome"] == "draft_conflict" and "conflicts with main" in out["error"]
    assert blocker["reason"].startswith("PR #9 conflicts with main (merge conflict with main); GitHub starts no CI run")
    assert blocker["next"] == UNBLOCK_NEXT and blocker["unblocked_when"] == UNBLOCK_WHEN and blocker["failed"] is False
    assert_unblock_blocker(_declared(blocker))


@pytest.mark.parametrize("executor", [None, "", "codex", "claude-code", "x-claude-code-opus", 7])
def test_880_ac4_a_draft_of_another_executor_keeps_the_implement_step(executor: Any) -> None:
    draft = _declared(posted(pr=DRAFT, executor=executor)["blocker"])
    assert "run `/implement 7` in Claude Code or Codex" in draft["next_step"] and "reply `/unblock`" not in draft["next_step"]
    conflict = posted(pr=DRAFT, conflicts=True, executor=executor)["blocker"]
    assert conflict["next"][:3] == ["/implement", "7", "Claude Code or Codex"]
    assert conflict["unblocked_when"] == "the PR branch is merged with main and the conflict resolved"


def test_880_ac4_the_other_outcomes_keep_their_text_for_a_claude_code_executor(monkeypatch: pytest.MonkeyPatch) -> None:
    claude = {"executor": "claude-code-opus"}
    no_pr = _declared(posted(session={"outcome": "none"}, **claude)["blocker"])
    assert "run `/implement 7` in Claude Code or Codex" in no_pr["next_step"]
    budget = posted(pr=DRAFT, session={"outcome": "none", "turn_budget": {"limit": 110, "handoff": 73}}, **claude)["blocker"]
    assert budget["next"] == ["/unblock", "7", "a reply on GitHub", "/implement 7 continues on the same branch and PR #9"]
    assert "turn limit 110, hand-off at 73" in budget["reason"]
    pending = posted(pr=DRAFT, check_runs=_runs(("queued", None, "2026-12-06T10:00:00Z")), **claude)
    assert pending["outcome"] == "draft_pending" and pending["blocker"] is None
    nothing = posted(monkeypatch, {"expected": False, "missing_request": False, "reason": ""}, pr=PR, head_before=HEAD,
                     due=True, **claude)
    assert nothing["outcome"] == "pushed_nothing"
    assert "run `/implement 7` in Claude Code or Codex" in _declared(nothing["blocker"])["next_step"]
    missing = posted(monkeypatch, {"expected": False, "missing_request": True, "reason": ""}, pr=PR, head_before=HEAD,
                     due=True, **claude)
    assert missing["outcome"] == "missing_request" and missing["blocker"]["next"][:3] == ["/implement", "7", "Claude Code or Codex"]


def test_880_ac2_a_failed_session_on_a_draft_declares_the_unblock_reply() -> None:
    out = blocker_declaration("mid-cycle", 7, "T", "dispatcher", step="implement", marker="<!-- m -->", state="s",
                              draft_pr="9", executor="claude-code-opus")
    assert_unblock_blocker(out)
    assert out["state"] == "s" and out["body"].endswith("\n\n<!-- m -->")


@pytest.mark.parametrize("draft_pr,executor", [("", "claude-code-opus"), ("9", ""), ("9", "codex")])
def test_880_ac4_a_failed_session_without_a_draft_or_claude_executor_keeps_the_implement_step(draft_pr: str,
                                                                                               executor: str) -> None:
    out = blocker_declaration("mid-cycle", 7, "T", "dispatcher", step="implement", draft_pr=draft_pr, executor=executor)
    assert out["next_step"] == ("Next step: run `/implement 7` in Claude Code or Codex; then the PO replies /unblock "
                                "on #7 and the dispatcher resumes the story.")
    assert out["unblocked_when"] == "/implement completes successfully for #7 with exit code 0"


def test_880_declare_passes_the_draft_pr_and_executor_through_the_cli(capsys: pytest.CaptureFixture[str]) -> None:
    code = dispatcher_main(["session-blocker", "declare", "--kind", "mid-cycle", "--issue", "7", "--title", "T",
                            "--declared-by", "dispatcher", "--step", "implement", "--draft-pr", "9",
                            "--executor", "claude-code-opus"])
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["unblocked_when"] == UNBLOCK_WHEN
    assert out["next_step"].startswith("Next step: reply `/unblock` on #7 on GitHub")


def test_880_a_caller_named_next_step_or_another_step_keeps_its_text() -> None:
    """The conflict round names its own /implement step; a failed /review is no draft continuation."""
    own = blocker_declaration("mid-cycle", 7, "T", "dispatcher", step="implement", draft_pr="9", executor="claude-code-opus",
                              next_step=("/implement", "7", "Claude Code or Codex", "the conflict is resolved"))
    assert own["next_step"].startswith("Next step: run `/implement 7` in Claude Code or Codex; then the conflict is resolved")
    review = blocker_declaration("mid-cycle", 7, "T", "dispatcher", step="review", draft_pr="9", executor="claude-code-opus")
    assert "`/review 7`" in review["next_step"]


# ── Feature, Epic and Found under on the declaration (issue #1110) ──────────────────────

FACTS = ("#20 Feature twenty", "#10 Epic ten", "#11 Other epic")
FACT_LINES = ["Feature: #20 Feature twenty", "Epic: #10 Epic ten", "Found under: #11 Other epic"]
DECLARE_CASES = [("conflict", {"unblocked_when": "a slot is free"}), ("mid-cycle", {"step": "review"}),
                 ("once", {"type_": "resource", "unblocked_when": "x", "state": "y"})]  # fmt: skip


def _fact_lines(body: str) -> list[str]:
    lines = body.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("Blocks:"))
    return lines[start + 1:start + 4]


@pytest.mark.parametrize(("kind", "parts"), DECLARE_CASES)
def test_1110_each_kind_writes_the_three_fact_lines_right_after_blocks(kind, parts):
    body = blocker_declaration(kind, 7, "T", "dispatcher", facts=FACTS, **parts)["body"]

    assert _fact_lines(body) == FACT_LINES
    assert body.splitlines()[4:7] == FACT_LINES and body.splitlines()[7].startswith("Unblocked when:")
    assert read_declaration(body)["declared_by"] == "dispatcher"


@pytest.mark.parametrize(("kind", "parts"), DECLARE_CASES)
def test_1110_a_part_not_read_is_unknown_and_none_is_kept(kind, parts):
    unknown = blocker_declaration(kind, 7, "T", "dispatcher", **parts)["body"]
    none = blocker_declaration(kind, 7, "T", "dispatcher", facts=("none", "#10 E", "none"), **parts)["body"]

    assert _fact_lines(unknown) == ["Feature: unknown", "Epic: unknown", "Found under: unknown"]
    assert _fact_lines(none) == ["Feature: none", "Epic: #10 E", "Found under: none"]


class _Issues:
    """A fake gateway for the facts reader: issue 7 is a story under Feature 20 and Epic 10, found under Epic 11."""

    ISSUES = {7: ("Parent epic: #10\nFeature group: #20\nFound under: #11\n", ["type:story"], "S"),
              10: ("", ["type:epic"], "Epic ten"), 11: ("", ["type:epic"], "Other epic"),
              20: ("Parent epic: #10\n", ["type:feature"], "Feature twenty")}  # fmt: skip

    def __init__(self, unreadable: bool = False) -> None:
        self.unreadable = unreadable

    def _issue(self, number: int) -> tuple[str, list[str], str]:
        if self.unreadable or number not in self.ISSUES:
            raise GatewayError("read", "unreadable")
        return self.ISSUES[number]

    def issue_body(self, number: int) -> str:
        return self._issue(number)[0]

    def issue_labels(self, number: int) -> list[str]:
        return self._issue(number)[1]

    def issue_native_type(self, number: int) -> str:
        return ""

    def issue_title(self, number: int) -> str:
        return self._issue(number)[2]


def _declare(capsys, *extra: str, gateway: Any = None) -> str:
    code = dispatcher_main(["session-blocker", "declare", "--kind", "mid-cycle", "--issue", "7", "--title", "T",
                            "--declared-by", "dispatcher", "--step", "review", *extra],
                           gateway_factory=lambda repo: gateway)  # type: ignore[arg-type,return-value]
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["ok"] is True
    return out["body"]


def test_1110_declare_with_repo_reads_the_facts_through_the_reader(capsys):
    body = _declare(capsys, "--repo", "o/r", gateway=_Issues())

    assert _fact_lines(body) == ["Feature: #20 Feature twenty", "Epic: #10 Epic ten", "Found under: #11 Other epic"]


def test_1110_declare_without_repo_or_with_a_failed_read_still_posts_with_unknown(capsys):
    unknown = ["Feature: unknown", "Epic: unknown", "Found under: unknown"]

    assert _fact_lines(_declare(capsys, gateway=_Issues())) == unknown
    assert _fact_lines(_declare(capsys, "--repo", "o/r", gateway=_Issues(unreadable=True))) == unknown

    def broken(repo: str) -> Any:
        raise RuntimeError("no gh")

    code = dispatcher_main(["session-blocker", "declare", "--kind", "mid-cycle", "--issue", "7", "--title", "T",
                            "--declared-by", "dispatcher", "--step", "review", "--repo", "o/r"], gateway_factory=broken)
    assert code == 0 and _fact_lines(json.loads(capsys.readouterr().out)["body"]) == unknown
