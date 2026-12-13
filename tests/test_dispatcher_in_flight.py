"""The in-flight rule: ``hpw dispatcher in-flight plan`` (issue #475).

``plan_in_flight`` decides each story's resume step and the two scheduler lists from the
facts ``scripts/lib/in-flight.sh`` read. The rule is pure, so these tests give it rows
directly; the scripts that read the facts are covered by the dispatcher tests.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

import pytest

from headless_pr_workflow.dispatcher import cli
from headless_pr_workflow.dispatcher.admission import review_path
from headless_pr_workflow.dispatcher.conflict_round import DEFAULT_FIX_ROUND_MAX
from headless_pr_workflow.dispatcher.in_flight import (
    RESUME_STEPS,
    continue_attempt_marker,
    continue_branch,
    fix_round_attempt_text,
    fix_round_branch,
    hand_off_done_marker,
    hand_off_pending_prefix,
    plan_in_flight,
    resume_rows,
    review_branch,
)
from tests.dispatcher_fakes import BASH, REPO_ROOT, bookkeeping_marker, needs_tools
from tests.script_tools import windows_env

BOT, BK, PO = "hpw-bot", "hpw-bk", "LauraMardones"
HEAD = "a" * 40


def comment(body: str, login: str = BOT, at: str = "2026-10-13T10:00:00Z", **extra) -> dict:
    return {"user": {"login": login}, "body": body, "created_at": at, **extra}


def row(number: int, *, pr: int | None = None, draft: bool = False, head: str = HEAD, review_loop: bool = True,
        merged: bool = False, gates: bool = False, story: list | None = None, pr_comments: list | None = None) -> dict:
    return {"number": number, "title": f"Story {number}", "executors": ["claude-code-sonnet"],
            "review_loop": review_loop,
            "pr": None if pr is None else {"number": pr, "draft": draft, "head": head},
            "merged": merged, "gates_pass": gates,
            "story_comments": [] if story is None else story,
            "pr_comments": [] if pr_comments is None else pr_comments}  # fmt: skip


def plan(*rows: dict, dispatcher: str = BOT, bookkeeping: str = BK) -> dict:
    return plan_in_flight(list(rows), dispatcher=dispatcher, bookkeeping=bookkeeping, po=PO)


def steps(result: dict) -> dict[str, list[int]]:
    return {name: [e["number"] for e in result[name]] for name in ("merge", "finish", "fix_round", "hand_off", "review")}


FINDINGS = comment(bookkeeping_marker("move-in-implementation", HEAD), login=BK)
PENDING = comment(f"{hand_off_pending_prefix(90)}head={HEAD} -->")


def test_each_step_comes_from_its_fact():
    result = plan(row(1, pr=91, gates=True), row(2, merged=True), row(3, pr=93, pr_comments=[FINDINGS]),
                  row(4, pr=90, story=[PENDING]), row(5, pr=95), row(6, pr=96, draft=True), row(7))
    assert steps(result) == {"merge": [1], "finish": [2], "fix_round": [3], "hand_off": [4], "review": [5]}
    # A fix round due or a continued draft PR counts for the WIP limit; every other open linked PR, a draft
    # PR with no session at work too, is in flight (AC 8, issue #578).
    assert result["in_implementation"] == [3]
    assert result["in_flight"] == [1, 4, 5, 6]


@pytest.mark.parametrize("story,pr_comments", [
    ([PENDING], []),
    ([], [FINDINGS]),
    ([PENDING], [FINDINGS]),
])
def test_passing_merge_gates_take_precedence_over_pending_markers(story, pr_comments):
    result = plan(row(4, pr=90, gates=True, story=story, pr_comments=pr_comments))
    assert steps(result) == {"merge": [4], "finish": [], "fix_round": [], "hand_off": [], "review": []}
    assert result["in_implementation"] == [] and result["in_flight"] == [4]


def test_entries_carry_the_pr_and_head():
    result = plan(row(5, pr=95))
    assert result["review"] == [{"number": 5, "title": "Story 5", "executors": ["claude-code-sonnet"], "pr": 95,
                                 "head": HEAD}]  # fmt: skip


@pytest.mark.parametrize("case,listed", [
    ("findings on the head", True),
    ("findings on an older head", False),
    ("findings by another account", False),
    ("not a review-loop story", False),
    ("comments not read", False),
    ("no dispatcher account", False),
])
def test_fix_round_needs_the_findings_marker_on_the_head(case, listed):
    kwargs: dict = {"pr_comments": [FINDINGS]}
    if case == "findings on an older head":
        kwargs["pr_comments"] = [comment(bookkeeping_marker("move-in-implementation", "c" * 40), login=BK)]
    elif case == "findings by another account":
        kwargs["pr_comments"] = [comment(FINDINGS["body"], login="someone")]
    elif case == "not a review-loop story":
        kwargs["review_loop"] = False
    r = row(3, pr=93, **kwargs)
    if case == "comments not read":
        r["pr_comments"] = None
    result = plan(r, dispatcher="" if case == "no dispatcher account" else BOT)
    assert steps(result)["fix_round"] == ([3] if listed else [])
    # Either way the story is in flight: a ready PR is never new work.
    assert 3 in result["in_implementation"] + result["in_flight"]


def test_fix_round_on_a_draft_counts_once_for_the_wip_limit():
    result = plan(row(3, pr=93, draft=True, pr_comments=[FINDINGS]))
    assert steps(result)["fix_round"] == [3] and result["in_implementation"] == [3] and result["in_flight"] == []


@pytest.mark.parametrize("case,listed", [
    ("pending", True),
    ("done after it", False),
    ("PO unblock after it", False),
    ("other account", False),
    ("draft PR", False),
    ("other PR", False),
])
def test_hand_off_needs_a_pending_marker_without_done(case, listed):
    story = [PENDING]
    if case == "done after it":
        story.append(comment(hand_off_done_marker(90), at="2026-10-13T11:00:00Z"))
    elif case == "PO unblock after it":
        story.append(comment("/unblock", login=PO, at="2026-10-13T11:00:00Z"))
    elif case == "other account":
        story = [comment(PENDING["body"], login="someone")]
    elif case == "other PR":
        story = [comment(f"{hand_off_pending_prefix(80)}head={HEAD} -->")]
    result = plan(row(4, pr=90, draft=case == "draft PR", story=story))
    assert steps(result)["hand_off"] == ([4] if listed else [])


@pytest.mark.parametrize("kind,listed", [("dependency", True), ("external", True), ("conflict", True),
                                         ("resource", True), ("decision", False)])
def test_a_story_without_a_pr_is_in_flight_while_a_non_decision_blocker_is_open(kind, listed):
    blocker = comment(f"## Blocked Declaration\nType: {kind}\nDeclared by: dispatcher", author_association="OWNER")
    result = plan(row(7, story=[blocker]))
    assert result["in_flight"] == ([7] if listed else []) and result["in_implementation"] == []
    assert all(v == [] for v in steps(result).values())


def test_a_later_po_unblock_lifts_the_blocker():
    blocker = comment("## Blocked Declaration\nType: external\nDeclared by: dispatcher", author_association="OWNER")
    lifted = comment("Unblocked: the dependency is closed", login=PO, at="2026-10-13T11:00:00Z")
    assert plan(row(7, story=[blocker, lifted]))["in_flight"] == []


def finding_summary(next_: str = "finding", at: str = "2026-10-13T10:00:00Z") -> dict:
    return comment(f"## Session Summary\nCommand: implement\nNext: {next_}", at=at, author_association="OWNER")


def test_ac2_a_story_with_a_finding_and_no_pr_is_in_flight_until_the_po_unblocks():
    assert plan(row(7, story=[finding_summary()]))["in_flight"] == [7]
    lifted = comment("/unblock", login=PO, at="2026-10-13T11:00:00Z")
    assert plan(row(7, story=[finding_summary(), lifted]))["in_flight"] == []


def test_ac2_a_later_implement_summary_or_an_untrusted_one_does_not_hold_the_story():
    assert plan(row(7, story=[finding_summary(), finding_summary("review", at="2026-10-13T12:00:00Z")]))["in_flight"] == []
    assert plan(row(7, story=[comment("## Session Summary\nCommand: implement\nNext: finding", login="stranger")]))["in_flight"] == []


def test_a_story_with_nothing_in_flight_is_in_no_list():
    """#475 AC 6: no linked PR and no dispatcher marker: no step and no scheduler list."""
    result = plan(row(8), row(9, story=[comment("a note")]))
    assert all(v == [] for v in steps(result).values())
    assert result["in_implementation"] == [] and result["in_flight"] == []


def test_rows_are_ordered_by_number():
    result = plan(row(5, pr=95), row(2, pr=92))
    assert steps(result)["review"] == [2, 5] and result["in_flight"] == [2, 5]


def test_command_reads_the_input_file(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("DECISION_BLOCKER_PO_LOGIN", PO)
    (tmp_path / "rows.json").write_text(json.dumps([row(1, pr=91, gates=True)]), encoding="utf-8")
    rc = cli.main(["in-flight", "plan", "--repo", "o/r", "--input", str(tmp_path / "rows.json"),
                   "--dispatcher", BOT, "--bookkeeping", BK])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["ok"] is True and out["block"] == "in-flight" and out["result"] == "read"
    assert [e["number"] for e in out["merge"]] == [1] and out["in_flight"] == [1]


@pytest.mark.parametrize("content", ["not json", '{"rows": []}', "[1, 2]"])
def test_command_fails_closed_on_unreadable_input(tmp_path, capsys, content):
    (tmp_path / "rows.json").write_text(content, encoding="utf-8")
    rc = cli.main(["in-flight", "plan", "--repo", "o/r", "--input", str(tmp_path / "rows.json")])
    out = json.loads(capsys.readouterr().out)
    assert rc == 3 and out["result"] == "unreadable" and out["error"]


def test_command_without_an_input_file_fails_closed(tmp_path, capsys):
    rc = cli.main(["in-flight", "plan", "--repo", "o/r", "--input", str(tmp_path / "missing.json")])
    assert rc == 3 and json.loads(capsys.readouterr().out)["result"] == "unreadable"


# ── The one pending hand-off rule: hpw dispatcher in-flight hand-off (issue #648) ──


def hand_off_command(capsys, data, *extra: str) -> tuple[int, dict]:
    import io
    import sys

    stdin = sys.stdin
    sys.stdin = io.TextIOWrapper(io.BytesIO(json.dumps(data).encode("utf-8")), encoding="utf-8")
    try:
        rc = cli.main(["in-flight", "hand-off", "--dispatcher", BOT, "--po-login", PO, *extra])
    finally:
        sys.stdin = stdin
    return rc, json.loads(capsys.readouterr().out)


AT_11 = "2026-10-13T11:00:00Z"
HAND_OFF_STORIES = {
    "pending": ([PENDING], True, "holds"),
    "pending for an older head": ([comment(f"{hand_off_pending_prefix(90)}head={'b' * 40} -->")], True, "holds"),
    "done after it": ([PENDING, comment(hand_off_done_marker(90), at=AT_11)], False, "cancelled"),
    "PO unblock after it": ([PENDING, comment("/unblock", login=PO, at=AT_11)], False, "unblocked"),
    "other account": ([comment(PENDING["body"], login="someone")], False, "absent"),
    "other PR": ([comment(f"{hand_off_pending_prefix(80)}head={HEAD} -->")], False, "absent"),
    "newest pending listed first": ([comment(PENDING["body"], at="2026-10-13T12:00:00Z"),
                                     comment(hand_off_done_marker(90), at=AT_11), PENDING], True, "holds"),
}  # fmt: skip


@pytest.mark.parametrize("case", sorted(HAND_OFF_STORIES))
def test_648_the_command_and_plan_decide_the_hand_off_alike(case, capsys):
    story, pending, word = HAND_OFF_STORIES[case]
    rc, out = hand_off_command(capsys, {"pr": {"number": 90, "head": {"sha": HEAD}}, "story_comments": story})
    assert rc == 0 and out["ok"] is True and out["block"] == "in-flight" and out["result"] == "read"
    assert (out["pr"], out["pending"], out["word"]) == (90, pending, word)
    assert steps(plan(row(4, pr=90, story=story)))["hand_off"] == ([4] if pending else [])


def test_648_the_command_names_the_deciding_comment_time(capsys):
    _, out = hand_off_command(capsys, {"pr": {"number": 90}, "story_comments": [PENDING]})
    assert out["pending_at"] == PENDING["created_at"]


def test_648_the_command_counts_each_of_several_dispatcher_logins(capsys):
    story = [comment(PENDING["body"], login="hpw-automation[bot]")]
    _, out = hand_off_command(capsys, {"pr": {"number": 90}, "story_comments": story},
                              "--dispatcher", f"{BOT},hpw-automation[bot]")  # fmt: skip
    assert out["pending"] is True


@pytest.mark.parametrize("data,error", [
    ([], "input"),
    ({"story_comments": []}, "facts: the PR is not read"),
    ({"pr": {"number": 0}, "story_comments": []}, "facts: the PR number"),
    ({"pr": {"number": True}, "story_comments": []}, "facts: the PR number"),
    ({"pr": {"number": 90}}, "comments: story_comments"),
    ({"pr": {"number": 90}, "story_comments": None}, "comments: story_comments"),
    ({"pr": {"number": 90}, "story_comments": ["x"]}, "comments: story_comments"),
])  # fmt: skip
def test_648_the_command_fails_closed_on_unread_facts(capsys, data, error):
    rc, out = hand_off_command(capsys, data)
    assert rc == 3 and out["result"] == "unreadable" and out["error"].startswith(error)
    assert out["pending"] is None


def test_648_the_command_fails_closed_without_the_dispatcher_account(capsys):
    rc, out = hand_off_command(capsys, {"pr": {"number": 90}, "story_comments": [PENDING]}, "--dispatcher", " ")
    assert rc == 3 and out["result"] == "unreadable" and out["pending"] is None


def test_648_the_command_reads_an_input_file_and_needs_no_repo(tmp_path, capsys):
    (tmp_path / "facts.json").write_text(json.dumps({"pr": {"number": 90}, "story_comments": [PENDING]}),
                                         encoding="utf-8")  # fmt: skip
    rc = cli.main(["in-flight", "hand-off", "--input", str(tmp_path / "facts.json"), "--dispatcher", BOT])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["pending"] is True


def test_command_needs_the_repo_and_input(capsys):
    assert cli.main(["in-flight", "plan", "--repo", "o/r"]) == 2
    assert json.loads(capsys.readouterr().out)["result"] == "invalid"


# ── AC 12: the docs ──────────────────────────────────────────────────────────

DOCS = REPO_ROOT / "docs"


def _section(path, heading: str) -> str:
    text = path.read_text(encoding="utf-8")
    level = heading.split(" ", 1)[0]
    match = re.search(rf"^{re.escape(heading)}$\n(.*?)(?=^#{{1,{len(level)}}} |\Z)", text, re.MULTILINE | re.DOTALL)
    assert match, heading
    return match.group(1)


def test_ac12_dispatcher_config_names_the_fact_behind_each_step():
    flow = _section(DOCS / "DISPATCHER-CONFIG.md", "## Codex review loop hand-off and resume")
    facts = _section(DOCS / "DISPATCHER-CONFIG.md", "### Work in flight from PR facts")
    for needle in ("ignoring the mergeability gate", "`policy`, `checks`, `approval`, `threads` and `head`",
                   "a merged linked PR", "the bookkeeping job's findings marker", "`hand-off-pending` marker",
                   "with no `hand-off-done` marker", "not in the merge step", "`hpw dispatcher in-flight plan`",
                   "Moving a card starts nothing"):
        assert needle in facts, needle
    # The stale rule and its log lines.
    for needle in ("[RESUME SKIP] #<n>: stale spec record (<record commit> is older than the Epic's <current commit>); "
                   "no fix round, conflict round, /review or /merge until it is re-refined",
                   "[RESUME SKIP] facts unreadable: <error>; no in-flight session in this run",
                   "[RESUME SKIP] #<n>: facts unreadable (<reason>); trying again on the next run",
                   "is not held back"):
        assert needle in facts, needle
    # The two scheduler lists.
    for needle in ("`--in-implementation`: the stories whose current head has a fix round due and the stories in the "
                   "continue step", "Every other draft PR is in `--in-flight`", "`--in-flight`: every other open Story, Task or Bug with an open linked PR",
                   "does not count them for the WIP limit"):
        assert needle in facts, needle
    # No board status starts a step any more.
    for stale in ("### Resume at `Mergeable`", "the story's board status is `In review`",
                  "the story's board status is `In implementation`", "Neither (including a PR that is still a draft)",
                  "the board status, the linked PR and hidden markers", "/review left the story in"):
        assert stale not in flow, stale
    scheduler = _section(DOCS / "DISPATCHER-CONFIG.md", "## Scheduler: new work from GitHub facts")
    assert "--in-flight <n>[,<n>...]" in scheduler and "PO decision on PR #485" not in scheduler


def test_ac12_scheduler_command_page_documents_in_flight():
    text = (DOCS / "commands" / "dispatcher-scheduler.md").read_text(encoding="utf-8")
    assert "[--in-flight <n>[,<n>...]]" in text
    flag = next(line for line in text.splitlines() if line.startswith("- `--in-flight`"))
    for needle in ("never an implementation candidate", "refined only when stale", "**not** counted for the WIP limit",
                   "A number in both lists counts as `--in-implementation`"):
        assert needle in flag, needle


def test_markers_match_the_invoke_script():
    """The rule reads the markers the invoke script writes (hand_off_pending_marker, hand_off_done_marker)."""
    from tests.dispatcher_fakes import INVOKE

    text = INVOKE.read_text(encoding="utf-8")
    assert 'dispatcher_marker "action=hand-off-pending pr=$1 head=$2"' in text
    assert 'dispatcher_marker "action=hand-off-done pr=$1"' in text
    assert hand_off_pending_prefix(90) == "<!-- hpw:dispatcher action=hand-off-pending pr=90 "
    assert hand_off_done_marker(90) == "<!-- hpw:dispatcher action=hand-off-done pr=90 -->"
    assert 'BOOKKEEPING_FIX_MARKER="<!-- hpw:codex-review-bookkeeping action=move-in-implementation head="' in text


# ── The continue step (issue #578, E10) ──────────────────────────────────────

NOW = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)
EXTERNAL = comment("## Blocked Declaration\nType: external\nDeclared by: dispatcher\nBlocks: #3", at="2026-11-26T09:00:00Z",
                   author_association="OWNER")
UNBLOCK = comment("/unblock", login=PO, at="2026-11-26T10:00:00Z")


def draft_row(number: int = 3, *, story: list | None = None, green: str | None = None, review_loop: bool = False) -> dict:
    return {**row(number, pr=93, draft=True, review_loop=review_loop, story=story), "green_completed_at": green}


def plan_at(*rows: dict, minutes: int = 60) -> dict:
    return plan_in_flight(list(rows), dispatcher=BOT, bookkeeping=BK, po=PO, continue_after_minutes=minutes, now=NOW)


def continued(result: dict) -> list[int]:
    return [e["number"] for e in result["continue"]]


@pytest.mark.parametrize("executors", [["codex"], ["claude-code-sonnet", "codex"]])
def test_a_draft_of_an_executor_the_dispatcher_cannot_start_is_not_continued(executors):
    result = plan_at({**draft_row(story=[EXTERNAL, UNBLOCK]), "executors": executors},
                     {**draft_row(4, green="2026-11-26T08:00:00Z"), "executors": executors})
    assert continued(result) == [] and result["in_flight"] == [3, 4]


def test_failed_session_after_unblock_is_continued():
    result = plan_at(draft_row(story=[EXTERNAL, UNBLOCK]))
    assert continued(result) == [3] and result["continue"][0]["reason"] == "failed"
    assert result["continue"][0]["pr"] == 93 and result["continue"][0]["head"] == HEAD
    assert result["in_implementation"] == [3] and result["in_flight"] == []


@pytest.mark.parametrize("story", [
    pytest.param([EXTERNAL], id="before-unblock"),
    pytest.param([EXTERNAL, comment("/unblock", login="someone", at="2026-11-26T10:00:00Z")], id="other-login"),
    pytest.param([EXTERNAL, comment("please /unblock this", login=PO, at="2026-11-26T10:00:00Z")], id="in-prose"),
    pytest.param([EXTERNAL, UNBLOCK, comment("## Blocked Declaration\nType: external\nDeclared by: dispatcher",
                                              at="2026-11-26T11:00:00Z", author_association="OWNER")], id="later-declaration"),
    pytest.param([EXTERNAL, UNBLOCK, comment("## Blocked Declaration\nType: dependency\nDeclared by: dispatcher",
                                              at="2026-11-26T11:00:00Z", author_association="OWNER")], id="later-dependency-declaration"),
    pytest.param([EXTERNAL, UNBLOCK, comment("## Blocked Declaration\nType: decision\nDeclared by: x",
                                              at="2026-11-26T11:00:00Z", author_association="OWNER")],
                 id="open-decision-blocker"),
    pytest.param([comment("## Blocked Declaration\nType: external\nDeclared by: codex-worker", login=PO,
                          at="2026-11-26T09:00:00Z"), UNBLOCK], id="not-a-dispatcher-declaration"),
])
def test_failed_session_is_not_continued_without_its_facts(story):
    result = plan_at(draft_row(story=story))
    assert continued(result) == [] and result["in_implementation"] == [] and result["in_flight"] == [3]


def test_silent_stop_is_continued_after_the_wait():
    result = plan_at(draft_row(green="2026-11-26T10:59:00Z"))
    assert continued(result) == [3] and result["continue"][0]["reason"] == "silent"
    assert result["continue"][0]["minutes"] == 60 and result["in_implementation"] == [3]


@pytest.mark.parametrize("kwargs", [
    pytest.param({"green": None}, id="check-red-pending-or-absent"),
    pytest.param({"green": "2026-11-26T11:30:00Z"}, id="younger-than-the-wait"),
    pytest.param({"green": "2026-11-26T08:00:00Z", "story": [EXTERNAL]}, id="open-blocker"),
])
def test_silent_stop_is_not_continued_without_its_facts(kwargs):
    result = plan_at(draft_row(**kwargs))
    assert continued(result) == [] and result["in_implementation"] == [] and result["in_flight"] == [3]


def test_a_non_draft_pr_is_never_continued():
    result = plan_at({**row(3, pr=93, review_loop=False), "green_completed_at": "2026-11-26T08:00:00Z"})
    assert continued(result) == []


def test_the_wait_is_the_given_number_of_minutes():
    assert continued(plan_at(draft_row(green="2026-11-26T11:40:00Z"), minutes=20)) == [3]
    assert continued(plan_at(draft_row(green="2026-11-26T11:40:00Z"), minutes=21)) == []


def test_one_attempt_per_head():
    attempt = comment(continue_attempt_marker(93, HEAD), at="2026-11-26T11:00:00Z")
    assert continued(plan_at(draft_row(story=[EXTERNAL, UNBLOCK.copy() | {"created_at": "2026-11-26T10:00:00Z"}, attempt]))) == []
    # A new head is a new attempt; a later PO /unblock lifts the marker.
    other = comment(continue_attempt_marker(93, "b" * 40), at="2026-11-26T11:00:00Z")
    assert continued(plan_at(draft_row(story=[EXTERNAL, UNBLOCK, other]))) == [3]
    later = comment("/unblock", login=PO, at="2026-11-26T11:30:00Z")
    assert continued(plan_at(draft_row(story=[EXTERNAL, UNBLOCK, attempt, later]))) == [3]
    assert continued(plan_at(draft_row(green="2026-11-26T08:00:00Z", story=[attempt]))) == []


def test_a_fix_round_due_is_not_continued_and_stays_in_implementation():
    result = plan_at({**draft_row(review_loop=True, story=[EXTERNAL, UNBLOCK]), "pr_comments": [FINDINGS]})
    assert steps(result)["fix_round"] == [3] and continued(result) == [] and result["in_implementation"] == [3]


def test_unread_comments_continue_nothing_and_hold_no_wip_place():
    result = plan_at({**draft_row(green="2026-11-26T08:00:00Z"), "story_comments": None})
    assert continued(result) == [] and result["in_implementation"] == [] and result["in_flight"] == [3]


# ── The paused continue reason (issue #798) ──────────────────────────────────


def pause(*, step: str = "`/implement 3` for #3", pr: int = 93, head: str = HEAD, login: str = BOT,
          at: str = "2026-11-26T11:00:00Z", next_: str = "/implement starts again for #3 on a later poll, once the usage "
          "limit and the allowance check allow it, and continues on the existing branch and PR.") -> dict:
    """The dispatcher's pause record as ``usage_gate.paused_comment`` writes it."""

    return comment(f"## Paused at a provider usage limit\n\n- Step: {step}\n- Branch: claude/issue-3-x\n"
                   f"- PR: #{pr}, head `{head}`\n- Resets: 2026-11-26T11:30Z\n- Pushed when the session stopped: 1 "
                   f"commit(s), no uncommitted changes\n\nNext: {next_}\n\nNo PO action is needed.\n", login=login, at=at)


FIX_ROUND_NEXT = "the fix round is tried again on a later poll, once the usage limit and the allowance check allow it."


@pytest.mark.parametrize("green", [
    pytest.param(None, id="red-pending-or-absent"),
    pytest.param("2026-11-26T11:59:00Z", id="green-within-the-wait"),
    pytest.param("2026-11-26T08:00:00Z", id="green-past-the-wait"),
])
def test_798_a_paused_draft_is_continued_whatever_its_pytest_check(green):
    """AC 1, AC 4, AC 5: the pause alone is the fact; no wait, a WIP place and the continue branch."""

    result = plan_at(draft_row(story=[pause()], green=green))
    assert continued(result) == [3] and result["continue"][0]["reason"] == "paused"
    assert result["in_implementation"] == [3] and result["in_flight"] == []
    assert result["continue"][0]["args"] == ["start", "93", HEAD, "paused", "60"]
    assert [r for r in result["resume"] if r["step"] == "continue"][0]["args"] == ["start", "93", HEAD, "paused", "60"]


def test_798_a_paused_draft_with_a_red_check_is_continued_from_the_row_check_runs():
    """AC 6, the regression: a red ``pytest`` run on the head, as the poll reads it, no longer hides the pause."""

    runs = {"check_runs": [{"name": "pytest", "status": "completed", "conclusion": "failure",
                            "started_at": "2026-11-26T10:00:00Z", "completed_at": "2026-11-26T10:10:00Z"}]}
    row_ = {k: v for k, v in draft_row(story=[pause()]).items() if k != "green_completed_at"}
    result = plan_at({**row_, "check_runs": runs})
    assert continued(result) == [3] and result["continue"][0]["reason"] == "paused"


@pytest.mark.parametrize("story", [
    pytest.param([pause(head="b" * 40)], id="older-head"),
    pytest.param([pause(pr=94)], id="another-pr"),
    pytest.param([pause(login="someone")], id="another-account"),
    pytest.param([pause(login=PO)], id="the-po-account"),
    pytest.param([pause(step="`/implement 3` for #3 (conflict round)")], id="conflict-round"),
    pytest.param([pause(next_=FIX_ROUND_NEXT)], id="fix-round"),
    pytest.param([pause(step="`/review 93` for #3")], id="review"),
    pytest.param([pause(step="`/refine 3` for #3")], id="refine"),
    pytest.param([pause(step="`/implement 4` for #4", next_="/implement starts again for #4 on a later poll.")],
                 id="another-story"),
    pytest.param([pause(), pause(step="`/review 93` for #3", at="2026-11-26T11:30:00Z")], id="not-the-newest-record"),
    pytest.param([pause(), pause(login="someone", at="2026-11-26T11:30:00Z")], id="newest-record-by-another-account"),
])
def test_798_paused_is_not_listed_without_its_facts(story):
    """AC 2: the existing rules decide; here neither ``failed`` nor ``silent`` holds."""

    result = plan_at(draft_row(story=story))
    assert continued(result) == [] and result["in_implementation"] == [] and result["in_flight"] == [3]


def test_798_paused_falls_back_to_the_existing_rules():
    """AC 2: a pause for an older head leaves the green check to ``silent`` and the lifted blocker to ``failed``."""

    old = pause(head="b" * 40)
    assert plan_at(draft_row(story=[old], green="2026-11-26T08:00:00Z"))["continue"][0]["reason"] == "silent"
    assert plan_at(draft_row(story=[old, EXTERNAL, UNBLOCK]))["continue"][0]["reason"] == "failed"
    # ``failed`` comes first, then ``paused``, then ``silent``.
    assert plan_at(draft_row(story=[EXTERNAL, UNBLOCK, pause()]))["continue"][0]["reason"] == "failed"
    assert plan_at(draft_row(story=[pause()], green="2026-11-26T08:00:00Z"))["continue"][0]["reason"] == "paused"


def test_798_a_paused_pr_that_is_not_a_draft_is_never_continued():
    result = plan_at({**row(3, pr=93, review_loop=False, story=[pause()]), "green_completed_at": None})
    assert continued(result) == []


@pytest.mark.parametrize("blocker", ["external", "dependency", "decision", "resource"])
def test_798_paused_is_not_listed_while_a_blocker_of_any_type_waits(blocker):
    """AC 3: an open blocker of any type."""

    declaration = comment(f"## Blocked Declaration\nType: {blocker}\nDeclared by: dispatcher\nBlocks: #3",
                          at="2026-11-26T11:10:00Z", author_association="OWNER")
    result = plan_at(draft_row(story=[pause(), declaration]))
    assert continued(result) == [] and result["in_flight"] == [3]


def test_798_paused_holds_one_attempt_per_head():
    """AC 3: a ``continue-attempt`` marker for the head holds until a later PO ``/unblock`` lifts it."""

    attempt = comment(continue_attempt_marker(93, HEAD), at="2026-11-26T11:20:00Z")
    assert continued(plan_at(draft_row(story=[pause(), attempt]))) == []
    later = comment("/unblock", login=PO, at="2026-11-26T11:40:00Z")
    assert continued(plan_at(draft_row(story=[pause(), attempt, later]))) == [3]
    other = comment(continue_attempt_marker(93, "b" * 40), at="2026-11-26T11:20:00Z")
    assert continued(plan_at(draft_row(story=[pause(), other]))) == [3]


@pytest.mark.parametrize("executors", [["codex"], ["claude-code-sonnet", "codex"]])
def test_798_paused_is_not_listed_for_an_executor_other_than_claude_code(executors):
    """AC 3: ``executor:codex`` stories stay with their own worker."""

    result = plan_at({**draft_row(story=[pause()]), "executors": executors})
    assert continued(result) == [] and result["in_flight"] == [3]


def test_798_a_fix_round_due_takes_precedence_over_the_pause():
    """AC 3: a fix round due is the fix-round step, not a continue row."""

    result = plan_at({**draft_row(review_loop=True, story=[pause()]), "pr_comments": [FINDINGS]})
    assert steps(result)["fix_round"] == [3] and continued(result) == [] and result["in_implementation"] == [3]


# ── The one green-time selection (issue #745) ────────────────────────────────


def _check(started: str, conclusion: str | None, completed: str | None = None, name: str = "pytest") -> dict:
    return {"name": name, "status": "completed" if conclusion else "in_progress", "conclusion": conclusion,
            "started_at": started, "completed_at": completed}


def test_green_completed_at_is_the_completed_at_of_the_newest_successful_pytest_run():
    from headless_pr_workflow.dispatcher.in_flight import green_completed_at

    runs = {"check_runs": [_check("2026-11-26T07:00:00Z", "failure", "2026-11-26T07:10:00Z"),
                           _check("2026-11-26T08:00:00Z", "success", "2026-11-26T08:10:00Z"),
                           _check("2026-11-26T09:00:00Z", "success", "2026-11-26T09:30:00Z", name="lint")]}
    assert green_completed_at(runs) == "2026-11-26T08:10:00Z"


@pytest.mark.parametrize("runs", [
    {"check_runs": [_check("2026-11-26T08:00:00Z", "failure", "2026-11-26T08:10:00Z")]},
    {"check_runs": [_check("2026-11-26T08:00:00Z", None)]},
    {"check_runs": [_check("2026-11-26T07:00:00Z", "success", "2026-11-26T07:10:00Z"),
                    _check("2026-11-26T08:00:00Z", "failure", "2026-11-26T08:10:00Z")]},
    {"check_runs": []}, {}, None, "x",
])  # fmt: skip
def test_green_completed_at_is_none_for_a_red_pending_superseded_or_absent_run(runs):
    from headless_pr_workflow.dispatcher.in_flight import green_completed_at

    assert green_completed_at(runs) is None


def test_a_row_with_check_runs_continues_a_silent_stop_and_a_row_with_green_completed_at_still_works():
    runs = {"check_runs": [_check("2026-11-26T08:00:00Z", "success", "2026-11-26T08:10:00Z")]}
    base = row(3, pr=93, draft=True, review_loop=False)
    assert plan_at({**base, "check_runs": runs})["in_implementation"] == [3]
    assert plan_at({**base, "check_runs": runs}, minutes=1000)["in_implementation"] == []
    assert plan_at({**base, "green_completed_at": "2026-11-26T08:10:00Z"})["in_implementation"] == [3]
    assert plan_at({**base, "green_completed_at": None, "check_runs": runs})["in_implementation"] == []


def test_841_a_draft_whose_pending_pytest_check_turned_green_is_continued_as_a_silent_stop():
    base = row(3, pr=93, draft=True, review_loop=False)
    pending = {"check_runs": [_check("2026-11-26T10:00:00Z", None, None)]}
    green = {"check_runs": [_check("2026-11-26T10:00:00Z", "success", "2026-11-26T10:20:00Z")]}
    assert plan_at({**base, "check_runs": pending})["continue"] == []
    result = plan_at({**base, "check_runs": green})
    assert continued(result) == [3] and result["continue"][0]["reason"] == "silent"


# ── #774: the resume pass's one list ─────────────────────────────────────────

INVOKE_TEXT = (REPO_ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
POLL_TEXT = (REPO_ROOT / "scripts" / "dispatcher-poll.sh").read_text(encoding="utf-8")
# The step each resume command runs, written out here so a changed mapping in the plan fails.
COMMAND_STEP = {"resume_in_merge_story": "merge", "resume_finish_story": "finish", "resume_fix_round": "fix_round",
                "resume_continue_draft": "continue", "resume_pending_hand_off": "hand_off",
                "resume_review_story": "review"}  # fmt: skip
GREEN_AT = "2026-10-13T08:00:00Z"
RESUME_NOW = datetime(2026, 10, 13, 12, tzinfo=timezone.utc)


def every_step_rows() -> list[dict]:
    """Two rows per step, numbered so that the number order differs from the step order."""
    merged = {**row(12, merged=True), "merged_pr": 812}
    green = {"check_runs": [{"name": "pytest", "status": "completed", "conclusion": "success",
                             "started_at": GREEN_AT, "completed_at": GREEN_AT}]}  # fmt: skip
    return [row(15, pr=95), row(11, pr=91, gates=True), merged, row(13, pr=93, pr_comments=[FINDINGS]),
            row(14, pr=90, story=[PENDING]), {**row(16, pr=96, draft=True), "check_runs": green},
            row(21, pr=101, gates=True), {**row(22, merged=True), "merged_pr": 822}, row(25, pr=105),
            row(17)]  # fmt: skip


def test_774_resume_rows_run_each_step_in_todays_order_with_its_arguments():
    result = plan_in_flight(every_step_rows(), dispatcher=BOT, bookkeeping=BK, po=PO, now=RESUME_NOW)
    assert [(r["step"], r["number"], r["args"]) for r in result["resume"]] == [
        ("merge", 11, ["91"]), ("merge", 21, ["101"]), ("finish", 12, ["812"]), ("finish", 22, ["822"]),
        ("fix_round", 13, ["start", "93", HEAD, "1", str(DEFAULT_FIX_ROUND_MAX)]),
        ("continue", 16, ["start", "96", HEAD, "silent", "60"]), ("hand_off", 14, ["90"]),
        ("review", 15, ["loop", "95", HEAD]), ("review", 25, ["loop", "105", HEAD])]
    assert all(COMMAND_STEP[r["command"]] == r["step"] for r in result["resume"])
    assert [step for step, _ in RESUME_STEPS] == ["merge", "finish", "fix_round", "continue", "hand_off", "review"]
    # A finish entry without the merged PR's number (an older caller) gives the step no argument.
    assert resume_rows({"finish": [{"number": 3}]}) == [
        {"step": "finish", "command": "resume_finish_story", "number": 3, "args": []}]


def test_774_the_plan_command_returns_the_resume_list(tmp_path, capsys):
    rows = tmp_path / "rows.json"
    rows.write_text(json.dumps([row(1, pr=91, gates=True), {**row(2, merged=True), "merged_pr": 92}]),
                    encoding="utf-8")  # fmt: skip
    rc = cli.main(["in-flight", "plan", "--repo", "o/r", "--input", str(rows), "--dispatcher", BOT,
                   "--bookkeeping", BK])  # fmt: skip
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["result"] == "read"
    assert [(r["command"], r["number"], r["args"]) for r in out["resume"]] == [
        ("resume_in_merge_story", 1, ["91"]), ("resume_finish_story", 2, ["92"])]


def _function(text: str, name: str) -> str:
    match = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", text, re.MULTILINE | re.DOTALL)
    assert match, f"{name} not found"
    return match.group(0)


def _bash(script: str) -> str:
    import subprocess

    proc = subprocess.run([BASH, "-c", "set -uo pipefail\n" + script], capture_output=True, text=True,
                          env=windows_env(), timeout=120, check=False)  # fmt: skip
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def _poll_steps(plan_json: str) -> dict[int, str]:
    """The poll's reading of the plan: its in_merge, in_implementation and review lines, run as written."""
    lines = [line for line in POLL_TEXT.splitlines() if line.startswith(("IN_MERGE=", "IN_IMPLEMENTATION="))]
    assert len(lines) == 2
    out = _bash(f"INFLIGHT_JSON='{plan_json}'\n" + "\n".join(lines) + "\n"
                + "jq -r '.[].number' <<< \"$IN_MERGE\" | sed 's/$/ in_merge/'\n"
                + "jq -r '.[].number' <<< \"$IN_IMPLEMENTATION\" | sed 's/$/ in_implementation/'\n"
                + "jq -r '.review[].number' <<< \"$INFLIGHT_JSON\" | sed 's/$/ review/'\n")  # fmt: skip
    return {int(n): place for n, place in (line.split() for line in out.splitlines())}


def _resume_pass_steps(plan_json: str) -> list[tuple[str, int, list[str]]]:
    """The resume pass's reading of the same plan: run_resume_pass as written, with each step recorded."""
    stubs = "\n".join(f'{command}() {{ echo "{command} $*"; }}' for command in COMMAND_STEP)
    out = _bash(stubs + "\n" + f"""
retry_pending_cleanup_summaries() {{ :; }}
inflight_prepare() {{ :; }}
inflight_compute() {{ INFLIGHT_JSON='{plan_json}'; }}
drain_actionable_events() {{ :; }}
run_conflict_rounds() {{ echo conflict-rounds; }}
LOG_PREFIX=""
""" + _function(INVOKE_TEXT, "run_resume_pass") + "run_resume_pass\n")
    lines = out.splitlines()
    assert lines[-1] == "conflict-rounds"  # conflict rounds stay last (#409)
    steps = []
    for line in lines[:-1]:
        command, number, *args = line.split()
        steps.append((command, int(number), args))
    return steps


@needs_tools
def test_774_poll_and_resume_pass_give_each_row_the_same_step():
    """AC 3: the same in-flight facts through the poll and the resume pass give the same step for each row."""
    result = plan_in_flight(every_step_rows(), dispatcher=BOT, bookkeeping=BK, po=PO, now=RESUME_NOW)
    plan_json = json.dumps(result, separators=(",", ":"))
    poll = _poll_steps(plan_json)
    resumed = _resume_pass_steps(plan_json)
    place = {"merge": "in_merge", "finish": "in_merge", "fix_round": "in_implementation",
             "continue": "in_implementation", "hand_off": "in_implementation", "review": "review"}  # fmt: skip
    assert {number: place[COMMAND_STEP[command]] for command, number, _ in resumed} == poll
    # Each row once, in the plan's lists: the step the resume pass runs is the list the poll reads it from.
    for command, number, args in resumed:
        assert number in [e["number"] for e in result[COMMAND_STEP[command]]], (command, number)
    assert [n for _, n, _ in resumed] == [11, 21, 12, 22, 13, 16, 14, 15, 25]
    assert resumed[0] == ("resume_in_merge_story", 11, ["91"]) and resumed[2] == ("resume_finish_story", 12, ["812"])


@needs_tools
def test_774_a_resume_pass_that_decides_differently_fails_the_equivalence():
    result = plan_in_flight(every_step_rows(), dispatcher=BOT, bookkeeping=BK, po=PO, now=RESUME_NOW)
    result["resume"] = [{**r, "command": "resume_review_story"} if r["step"] == "hand_off" else r
                        for r in result["resume"]]  # fmt: skip
    plan_json = json.dumps(result, separators=(",", ":"))
    place = {"merge": "in_merge", "finish": "in_merge", "fix_round": "in_implementation",
             "continue": "in_implementation", "hand_off": "in_implementation", "review": "review"}  # fmt: skip
    resumed = {number: place[COMMAND_STEP[command]] for command, number, _ in _resume_pass_steps(plan_json)}
    assert resumed != _poll_steps(plan_json)


@needs_tools
def test_774_the_resume_loop_runs_no_command_outside_the_resume_steps():
    plan_json = json.dumps({"resume": [{"step": "x", "command": "rm", "number": 1, "args": ["-rf", "/"]}]})
    assert _resume_pass_steps(plan_json) == []


@needs_tools
def test_774_the_merge_step_reads_the_pr_again_and_skips_one_that_changed():
    """The merge step re-reads the linked PR before any mutation; a PR that is no longer the open ready PR is skipped."""
    for fresh in ('{"number":91,"draft":true,"head":{"sha":"abc"}}', "", '{"number":92,"draft":false}'):
        out = _bash(f"""
LOG_PREFIX=""
load_story_context() {{ :; }}
find_linked_pr_json() {{ printf '%s' '{fresh}'; }}
resume_session_allowed() {{ echo GATE-ASKED; }}
run_merge_or_block() {{ echo MERGED; }}
""" + _function(INVOKE_TEXT, "resume_in_merge_story") + "resume_in_merge_story 11 91\n")
        assert out.strip() == "[RESUME SKIP] #11: PR #91 is no longer its open ready PR; the next run decides again", fresh


# ── #775: the fix-round and continue-draft branches come from the plan ──────

ATTEMPT = comment(fix_round_attempt_text(93, HEAD), at="2026-10-13T11:00:00Z")


def branch_rows() -> list[dict]:
    """One row per branch of the two steps: start, attempted and over-max fix rounds; a started and an
    unstartable continued draft."""
    green = {"check_runs": [{"name": "pytest", "status": "completed", "conclusion": "success",
                             "started_at": GREEN_AT, "completed_at": GREEN_AT}]}  # fmt: skip
    over = [comment(bookkeeping_marker("move-in-implementation", h), login=BK) for h in ("b" * 40, "c" * 40, "d" * 40)]
    return [row(31, pr=93, pr_comments=[FINDINGS]), row(32, pr=93, story=[ATTEMPT], pr_comments=[FINDINGS]),
            row(33, pr=93, pr_comments=[FINDINGS, *over]),
            {**row(34, pr=94, draft=True, review_loop=False), "check_runs": green},
            {**row(35, pr=95, draft=True, review_loop=False), "check_runs": green, "executors": []}]  # fmt: skip


BRANCHES = {31: ["start", "93", HEAD, "1", "3"], 32: ["attempted", "93", HEAD, "1", "3"],
            33: ["over-max", "93", HEAD, "4", "3"], 34: ["start", "94", HEAD, "silent", "60"],
            35: ["no-executor", "95", HEAD, "silent", "60"]}  # fmt: skip


def test_775_the_plan_gives_each_fix_round_and_continue_row_its_branch_and_arguments():
    """AC 1: the branch and its arguments are the plan's, in today's order (maximum, then attempt, then start)."""
    result = plan_in_flight(branch_rows(), dispatcher=BOT, bookkeeping=BK, po=PO, now=RESUME_NOW, fix_round_max=3)
    assert {r["number"]: r["args"] for r in result["resume"]} == BRANCHES
    assert [(e["number"], e["branch"]) for e in result["fix_round"] + result["continue"]] == [
        (n, BRANCHES[n][0]) for n in (31, 32, 33, 34, 35)]
    # The maximum is checked before the attempt: a tried round above it still gets the blocker.
    limit = {"round": 4, "maximum": 3, "over": True}
    assert fix_round_branch({"pr": 9, "head": "e"}, {"attempted": True}, limit)["branch"] == "over-max"
    assert continue_branch({"pr": 9, "head": "e", "executors": ["a", "b"]}, "failed", 5) == {
        "branch": "no-executor", "args": ["no-executor", "9", "e", "failed", "5"]}


def test_775_the_plan_command_returns_the_branches(tmp_path, capsys):
    rows = tmp_path / "rows.json"
    rows.write_text(json.dumps(branch_rows()), encoding="utf-8")
    rc = cli.main(["in-flight", "plan", "--repo", "o/r", "--input", str(rows), "--dispatcher", BOT,
                   "--bookkeeping", BK, "--fix-round-max", "3", "--now", RESUME_NOW.isoformat()])  # fmt: skip
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["result"] == "read"
    assert {r["number"]: (r["command"], r["args"]) for r in out["resume"]} == {
        n: ("resume_fix_round" if n < 34 else "resume_continue_draft", args) for n, args in BRANCHES.items()}


def _poll_branches(plan_json: str) -> dict[int, str]:
    """The poll's reading of the plan: the fix-round and continue entries of INFLIGHT_JSON, as scripts/lib/in-flight.sh
    hands them to scripts/dispatcher-poll.sh."""
    out = _bash(f"INFLIGHT_JSON='{plan_json}'\n"
                + "jq -r '(.fix_round + .continue)[] | \"\\(.number) \\(.branch)\"' <<< \"$INFLIGHT_JSON\"\n")
    return {int(n): branch for n, branch in (line.split() for line in out.splitlines())}


@needs_tools
def test_775_poll_and_resume_pass_give_each_fix_round_and_continue_row_the_same_branch():
    """AC 3: the same in-flight facts through the poll and the resume pass give the same branch for each row."""
    result = plan_in_flight(branch_rows(), dispatcher=BOT, bookkeeping=BK, po=PO, now=RESUME_NOW, fix_round_max=3)
    plan_json = json.dumps(result, separators=(",", ":"))
    resumed = {number: args[0] for _, number, args in _resume_pass_steps(plan_json)}
    assert resumed == _poll_branches(plan_json) == {n: args[0] for n, args in BRANCHES.items()}


@needs_tools
def test_775_a_resume_entry_that_decides_differently_fails_the_equivalence():
    result = plan_in_flight(branch_rows(), dispatcher=BOT, bookkeeping=BK, po=PO, now=RESUME_NOW, fix_round_max=3)
    result["resume"] = [{**r, "args": ["start", *r["args"][1:]]} for r in result["resume"]]
    plan_json = json.dumps(result, separators=(",", ":"))
    assert {n: a[0] for _, n, a in _resume_pass_steps(plan_json)} != _poll_branches(plan_json)


SHIM_STUBS = """
LOG_PREFIX="" CONTINUE_DRAFT_AFTER_MINUTES=60 HAND_OFF_RESUMED_ISSUES="" EXECUTOR_LABEL=claude-code-sonnet TARGET_TITLE=Story
declare -A EXECUTOR_PROVIDER=([claude-code-sonnet]=anthropic) EXECUTOR_MODEL=([claude-code-sonnet]=sonnet)
load_story_context() { :; }
find_linked_pr_json() { printf '%s' "$FRESH"; }
resume_session_allowed() { echo "gate"; }
dispatcher_marker() { echo "<marker $1>"; }
fix_round_attempt_marker() { echo "<fix $1 $2>"; }
continue_attempt_marker() { echo "<continue $1 $2>"; }
post_blocker_once() { echo "blocker $3 $4"; }
complete_pending_hand_off() { echo "hand-off $2 draft=$3"; }
check_review_loop_pr() { echo "conflict-check $3"; return 1; }
resume_implement() { echo "implement $1 $2 $3 $4 $5|$6"; }
"""


def _shim(call: str, fresh: str) -> list[str]:
    return _bash(SHIM_STUBS + f"FRESH='{fresh}'\n" + _function(INVOKE_TEXT, "resume_pr_current")
                 + _function(INVOKE_TEXT, "resume_fix_round") + _function(INVOKE_TEXT, "resume_continue_draft")
                 + call + "\n").splitlines()


@needs_tools
def test_775_the_shims_run_the_plans_branch_and_choose_nothing():
    """AC 1: each shim runs the branch the plan chose, with its arguments, after the PR is read again."""
    ready, draft = (json.dumps({"number": 93, "draft": d, "head": {"sha": HEAD}}) for d in (False, True))
    h = HEAD[:7]
    assert _shim(f"resume_fix_round 31 'start' 93 {HEAD} 1 3", ready) == [
        "gate", f"implement 31 93 {HEAD} <fix 93 {HEAD}> fix round 1|fix round 1 of 3, /implement on PR #93"]
    assert _shim(f"resume_fix_round 32 'attempted' 93 {HEAD} 1 3", ready) == [
        "hand-off 93 draft=false", "conflict-check 93",
        f"[RESUME SKIP] #32: the fix round was already tried on PR #93 at head {h}; waiting for a new head or a PO /unblock line"]
    out = _shim(f"resume_fix_round 33 'over-max' 93 {HEAD} 4 3", ready)
    assert out[0] == "[RESUME SKIP] #33: fix round 4 on PR #93 is above the maximum of 3; no session started"
    assert out[1] == "blocker resource <marker action=fix-round-max pr=93>" and "gate" not in out
    assert _shim(f"resume_continue_draft 34 start 94 {HEAD} silent 60", draft.replace("93", "94")) == [
        "gate", f"implement 34 94 {HEAD} <continue 94 {HEAD}> continue|continue /implement on PR #94 (silent stop after 60 minutes)"]
    assert _shim(f"resume_continue_draft 35 no-executor 95 {HEAD} failed 60", "") == [
        "[RESUME SKIP] #35: draft PR cannot be continued: the story has no single known executor label"]


@needs_tools
@pytest.mark.parametrize("fresh", ["", '{"number":93,"draft":false,"head":{"sha":"bbbbbbb"}}',
                                   '{"number":92,"draft":true,"head":{"sha":"' + HEAD + '"}}'],
                         ids=["no-pr", "new-head", "other-pr"])
def test_775_a_pr_that_changed_since_the_plan_starts_nothing(fresh):
    """Before any mutation the step reads the PR again; a changed PR or head is left to the next run."""
    skip = f"[RESUME SKIP] #31: PR #93 is no longer its open PR at head {HEAD[:7]}; the next run decides again"
    assert _shim(f"resume_fix_round 31 start 93 {HEAD} 1 3", fresh) == [skip]
    assert _shim(f"resume_continue_draft 31 start 93 {HEAD} failed 60", fresh) == [skip]
    # The continue step also needs the PR to be a draft still.
    ready = json.dumps({"number": 93, "draft": False, "head": {"sha": HEAD}})
    assert _shim(f"resume_continue_draft 31 start 93 {HEAD} failed 60", ready) == [skip]


# ── #776: the review step's branch comes from the plan ──────────────────────


def review_rows() -> list[dict]:
    """One row per branch of the review step: the review loop, /review, two labels, no label, an unrouted label."""
    return [row(41, pr=141), {**row(42, pr=142, review_loop=False), "executors": ["codex"]},
            {**row(43, pr=143, review_loop=False), "executors": ["codex", "claude-code-opus"]},
            {**row(44, pr=144, review_loop=False), "executors": []},
            {**row(45, pr=145, review_loop=False), "executors": ["unknown"]}]  # fmt: skip


REVIEW_BRANCHES = {41: ["loop", "141", HEAD], 42: ["start", "142", HEAD, "claude-code-opus"],
                   43: ["no-single-executor", "143", HEAD, "2"], 44: ["no-single-executor", "144", HEAD, "0"],
                   45: ["no-reviewer", "145", HEAD, "unknown"]}  # fmt: skip


def test_776_the_plan_gives_each_review_row_its_branch_and_arguments():
    """AC 1: the review step's branch and its arguments are the plan's, from the one review-routing rule."""
    result = plan_in_flight(review_rows(), dispatcher=BOT, bookkeeping=BK, po=PO, now=RESUME_NOW)
    assert {r["number"]: (r["command"], r["args"]) for r in result["resume"]} == {
        n: ("resume_review_story", args) for n, args in REVIEW_BRANCHES.items()}
    assert [e["number"] for e in result["review"]] == list(REVIEW_BRANCHES)
    # A review-loop label with a second label is no loop: two labels pick no reviewer (today's order).
    assert review_branch({"pr": 9, "head": "e", "executors": ["claude-code-opus", "codex"]})["branch"] == \
        "no-single-executor"


def test_776_the_plan_command_returns_the_review_branches(tmp_path, capsys):
    rows = tmp_path / "rows.json"
    rows.write_text(json.dumps(review_rows()), encoding="utf-8")
    rc = cli.main(["in-flight", "plan", "--repo", "o/r", "--input", str(rows), "--dispatcher", BOT,
                   "--bookkeeping", BK, "--now", RESUME_NOW.isoformat()])  # fmt: skip
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["result"] == "read"
    assert {r["number"]: r["args"] for r in out["resume"]} == REVIEW_BRANCHES


# The poll's review path (dispatcher-poll.sh review_path_of, admission.review_path) for each branch.
POLL_PATH = {"start": "session", "loop": "loop", "no-single-executor": "none", "no-reviewer": "none"}


def _poll_review_paths(plan_json: str) -> dict[int, str]:
    """The poll's reading of the plan: the review rows of its CONFLICT_ROWS line, as written, each with the
    review path the poll asks for its executors (admission.review_path, what review_path_of returns)."""
    rows = re.search(r'^CONFLICT_ROWS=\$\(.*?<<< "\$INFLIGHT_JSON"\)$', POLL_TEXT, re.MULTILINE | re.DOTALL)
    assert rows, "the poll no longer reads its review rows from INFLIGHT_JSON"
    out = _bash(f"INFLIGHT_JSON='{plan_json}'\n{rows.group(0)}\n"
                + "jq -c 'select(.step == \"review\") | [.number, .executors]' <<< \"$CONFLICT_ROWS\"\n")
    return {n: review_path(executors)["path"] for n, executors in map(json.loads, out.splitlines())}


@needs_tools
def test_776_poll_and_resume_pass_give_each_review_row_the_same_branch():
    """AC 3: the same in-flight facts through the poll and the resume pass give the same branch for each review row."""
    result = plan_in_flight(review_rows() + every_step_rows(), dispatcher=BOT, bookkeeping=BK, po=PO, now=RESUME_NOW)
    plan_json = json.dumps(result, separators=(",", ":"))
    resumed = {n: POLL_PATH[a[0]] for c, n, a in _resume_pass_steps(plan_json) if c == "resume_review_story"}
    assert resumed == _poll_review_paths(plan_json)
    assert resumed == {41: "loop", 42: "session", 43: "none", 44: "none", 45: "none", 15: "loop", 25: "loop"}


@needs_tools
def test_776_a_resume_entry_that_decides_differently_fails_the_equivalence():
    result = plan_in_flight(review_rows(), dispatcher=BOT, bookkeeping=BK, po=PO, now=RESUME_NOW)
    result["resume"] = [{**r, "args": ["start", *r["args"][1:]]} if r["number"] == 41 else r for r in result["resume"]]
    plan_json = json.dumps(result, separators=(",", ":"))
    resumed = {n: POLL_PATH[a[0]] for c, n, a in _resume_pass_steps(plan_json) if c == "resume_review_story"}
    assert resumed != _poll_review_paths(plan_json)


REVIEW_STUBS = """
LOG_PREFIX="" TARGET_TITLE=Story DRY_RUN=false CLAUDE_LIMIT_STOP_RC=75 RESUME_SESSIONS=0
load_story_context() { :; }
find_linked_pr_json() { printf '%s' "$FRESH"; }
check_review_loop_pr() { echo "conflict-check $1|$2|$3"; return 1; }
review_attempt_marker() { echo "<review $1 $2>"; }
marker_holds() { [[ "$HELD" == yes ]]; }
resume_session_allowed() { echo gate; }
invoke_executor_command() { echo "invoke $*"; return "$SESSION_RC"; }
pause_at_usage_limit() { echo pause; exit 0; }
notify_decision_blocker() { :; }
post_failed_session_blocker() { echo "failed-blocker $3 $4 $8 $9"; }
post_comment() { echo "recorded $(tail -n 1 <<< "$2")"; }
inflight_gates_pass() { [[ "$GATES" == pass ]]; }
resume_in_merge_story() { echo "merge $1 $2"; }
"""


def _review_shim(call: str, fresh: str = "", held: str = "no", gates: str = "fail", rc: int = 0) -> list[str]:
    import subprocess

    script = (REVIEW_STUBS + f"FRESH='{fresh}' HELD={held} GATES={gates} SESSION_RC={rc}\n"
              + _function(INVOKE_TEXT, "resume_pr_current") + _function(INVOKE_TEXT, "resume_review_story") + call)
    proc = subprocess.run([BASH, "-c", "set -uo pipefail\n" + script], capture_output=True, text=True,
                          env=windows_env(), timeout=120, check=False)  # fmt: skip
    return proc.stdout.splitlines() + [f"rc={proc.returncode}"]


READY = json.dumps({"number": 142, "draft": False, "head": {"sha": HEAD}})


@needs_tools
def test_776_the_review_shim_runs_the_plans_branch_and_chooses_nothing():
    """AC 1: the shim runs the branch the plan chose, with its arguments, after the PR is read again."""
    start = f"resume_review_story 42 start 142 {HEAD} claude-code-opus"
    assert _review_shim(start, READY) == [
        "gate", "", "[RESUME] #42: /review on PR #142 under claude-code-opus", "invoke review 142 claude-code-opus",
        "✓ /review completed for PR #142", f"recorded <review 142 {HEAD}>",
        "[RESUME] #42: /review left PR #142 outside the merge step; no merge", "rc=0"]
    assert _review_shim(start, READY, gates="pass")[-2:] == ["merge 42 142", "rc=0"]
    assert _review_shim(start, READY, held="yes") == [
        f"[RESUME SKIP] #42: /review was already tried on PR #142 head {HEAD[:7]}; waiting for a new head or /unblock",
        "rc=0"]
    assert _review_shim(start, READY, rc=1)[-2:] == [f"failed-blocker review <review 142 {HEAD}> /review 142", "rc=1"]
    loop = READY.replace("142", "141")
    assert _review_shim(f"resume_review_story 41 loop 141 {HEAD}", loop) == ["conflict-check 41|In review|141", "rc=0"]
    assert _review_shim(f"resume_review_story 43 no-single-executor 143 {HEAD} 2") == [
        '[RESUME SKIP] #43: "In review" needs exactly one executor: label to pick a reviewer; it has 2', "rc=0"]
    assert _review_shim(f"resume_review_story 45 no-reviewer 145 {HEAD} unknown") == [
        "[RESUME SKIP] #45: no review path for executor:unknown in REVIEW_EXECUTOR_ROUTING or "
        "CODEX_REVIEW_LOOP_ROUTING", "rc=0"]


@needs_tools
@pytest.mark.parametrize("fresh", ["", '{"number":142,"draft":false,"head":{"sha":"bbbbbbb"}}',
                                   '{"number":142,"draft":true,"head":{"sha":"' + HEAD + '"}}'],
                         ids=["no-pr", "new-head", "now-draft"])
@pytest.mark.parametrize("branch", ["start", "loop"])
def test_776_a_review_pr_that_changed_since_the_plan_starts_nothing(fresh, branch):
    """Before any mutation the step reads the PR again; a changed PR, head or draft state is left to the next run."""
    out = _review_shim(f"resume_review_story 42 {branch} 142 {HEAD} claude-code-opus", fresh)
    assert out == [f"[RESUME SKIP] #42: PR #142 is no longer its open PR at head {HEAD[:7]}; the next run decides again",
                   "rc=0"]
