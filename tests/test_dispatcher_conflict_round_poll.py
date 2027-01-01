"""Tests of the poll's conflict_due and owner_missing_due lists for the conflict round (#409, #449).
The fixture and helpers they share stay in the conflict-round test file."""

from __future__ import annotations

import json
import subprocess

import pytest

from tests.dispatcher_fakes import BASH, BOT, PO, REPO_ROOT, needs_tools, poll_fakes
from tests.hpw_dispatcher_route import fake_in_flight_route, fake_state_route
from tests.script_tools import script_path, windows_env
from tests.test_dispatcher_conflict_round import (  # noqa: F401
    BLOCKED, HEAD, NEW_HEAD, PAUSED, PR, UNKNOWN, attempt_marker, d, decision_blocker, fix_round_attempt_marker, owner_marker, ownerless_marker,
)

pytestmark = needs_tools

# ── #409 AC 2, #449 AC 2: the poll lists conflict_due ───────────────────────


def poll(tmp_path, items: list[tuple], pulls: list[dict], details: dict[int, dict],
         comments: dict[int, list[dict]] | None = None) -> tuple[dict, str]:
    """Run the real dispatcher-poll.sh against a fake ``curl``.

    ``details`` maps a PR number to its single-PR read; a PR missing from it
    cannot be read (curl fails, as on an HTTP error). ``comments`` maps an
    issue or PR number to its comments; a ``details/unreadable_<n>`` file
    makes the comment read of <n> fail. An item is ``(number, status, executor)``: the poll finds
    work in flight from PR facts (issue #475), so the status is not served; it only names the card.
    """
    board = {"data": {"repository": {"projectsV2": {"nodes": [{
        "number": 3, "title": "board",
        "items": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []}}]}}}}
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fakes = poll_fakes(tmp_path, bin_dir, [(n, [f"executor:{executor}"]) for n, _status, executor in items],
                       comments=comments)
    detail_dir = tmp_path / "details"
    detail_dir.mkdir(exist_ok=True)
    (tmp_path / "board.json").write_text(json.dumps(board), encoding="utf-8")
    (tmp_path / "pulls.json").write_text(json.dumps(pulls), encoding="utf-8")
    for number, detail in details.items():
        (detail_dir / f"pr_{number}.json").write_text(json.dumps({"number": number, **detail}), encoding="utf-8")
    for number, items_ in (comments or {}).items():
        (detail_dir / f"comments_{number}.json").write_text(json.dumps(items_), encoding="utf-8")
    curl = bin_dir / "curl"
    curl.write_text(f"""#!/usr/bin/env bash
url="${{@: -1}}"
echo "$url" >> "$CURL_LOG"
case "$url" in
  */user) echo '{{"login": "{BOT}"}}' ;;
  */issues/*/comments*)
    n="${{url%/comments*}}"; n="${{n##*/}}"
    [[ "$url" == *"page=1" ]] || {{ echo '[]'; exit 0; }}
    [[ -f "$DETAIL_DIR/unreadable_$n" ]] && exit 22
    f="$DETAIL_DIR/comments_$n.json"; [[ -f "$f" ]] && cat "$f" || echo '[]' ;;
  */pulls/[0-9]*) f="$DETAIL_DIR/pr_${{url##*/}}.json"; [[ -f "$f" ]] || exit 22; cat "$f" ;;
  *state=closed*) echo '[]' ;;
  */pulls*) cat "$PULLS_FILE" ;;
  *labels=evidence*) echo '[]' ;;
  *"/issues?state=open"*) cat "$ISSUES_FILE" ;;
  *) cat "$BOARD_FILE" ;;
esac
""", encoding="utf-8", newline="\n")
    curl.chmod(0o755)
    # The token's login comes from Block 2 (`hpw dispatcher marker whoami`, issue #433).
    hpw = bin_dir / "hpw"
    hpw.write_text(f"""#!/usr/bin/env bash
{fake_state_route()}{fake_in_flight_route()}[[ "$1 $2 $3" == "dispatcher marker whoami" ]] || {{ echo "fake hpw: unsupported: $*" >&2; exit 2; }}
echo '{{"ok": true, "block": "marker", "operation": "whoami", "result": "read", "error": null, "dispatcher": "{BOT}", "bookkeeping": "{BOT}"}}'
""", encoding="utf-8", newline="\n")
    hpw.chmod(0o755)
    env = {"PATH": script_path(bin_dir.as_posix()), "GH_TOKEN": "fake", "HPW_BIN": hpw.as_posix(), "HOME": tmp_path.as_posix(),
           "BOARD_FILE": (tmp_path / "board.json").as_posix(),
           "PULLS_FILE": (tmp_path / "pulls.json").as_posix(),
           "DETAIL_DIR": detail_dir.as_posix(), "CURL_LOG": (tmp_path / "curl.log").as_posix(), **fakes,
           "DISPATCHER_STATE_DIR": (tmp_path / "state").as_posix(),
           "WIP_LIMIT_IMPLEMENTATION": "2", "READY_BUFFER_MIN": "3", "READY_BUFFER_MAX": "5", **windows_env()}
    proc = subprocess.run(
        [BASH, (REPO_ROOT / "scripts" / "dispatcher-poll.sh").as_posix(), "--repo", "o/r", "--dry-run"],
        env=env, capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout), proc.stderr


def open_pr(number: int, issue: int, draft: bool = False) -> dict:
    return {"number": number, "draft": draft, "body": f"Closes #{issue}"}


def comment(body: str, login: str = BOT, at: str = "2026-10-13T10:00:00Z", **extra) -> dict:
    return {"user": {"login": login}, "body": body, "created_at": at, **extra}


def findings(head: str, at: str = "2026-10-13T09:00:00Z") -> dict:
    from tests.dispatcher_fakes import bookkeeping_marker
    return comment("## Session Summary\nCommand: review\n\n" + bookkeeping_marker("move-in-implementation", head),
                   at=at)


DIRTY = {"mergeable": False, "mergeable_state": "dirty", "state": "open", "draft": False}


def test_ac2_poll_lists_only_review_loop_stories_in_review_with_a_conflicting_pr(tmp_path):
    out, stderr = poll(
        tmp_path,
        [(1, "In review", "claude-code-opus"),     # conflicting (mergeable false)
         (2, "In review", "claude-code-sonnet"),   # conflicting (dirty)
         (3, "In review", "claude-code-haiku"),    # clean
         (4, "In review", "claude-code-opus"),     # unknown mergeability
         (5, "In review", "claude-code-opus"),     # PR cannot be read
         (6, "In review", "claude-code-opus"),     # draft PR
         (7, "In review", "codex"),                # no review-loop row
         (8, "Mergeable", "claude-code-opus")],     # conflicting: the card decides nothing (#475)
        pulls=[open_pr(11, 1), open_pr(12, 2), open_pr(13, 3), open_pr(14, 4), open_pr(15, 5),
               open_pr(16, 6, draft=True), open_pr(17, 7), open_pr(18, 8)],
        details={11: {"mergeable": False, "mergeable_state": "dirty", "head": {"sha": HEAD}},
                 12: {"mergeable": None, "mergeable_state": "dirty", "head": {"sha": HEAD}},
                 13: {"mergeable": True, "mergeable_state": "clean"},
                 14: {"mergeable": None, "mergeable_state": "unknown"},
                 16: {"mergeable": False, "mergeable_state": "dirty"},
                 17: {"mergeable": False, "mergeable_state": "dirty"},
                 18: {"mergeable": False, "mergeable_state": "dirty"}},
    )
    assert out["conflict_due"] == [{"number": 1, "title": "Story 1"}, {"number": 2, "title": "Story 2"},
                                   {"number": 8, "title": "Story 8"}]
    assert "[POLL] Warning: could not read PR #15 for #5; conflict_due and owner_missing_due skip it this cycle" in stderr
    assert out["review_due"] == [{"number": 7, "title": "Story 7"}]  # unchanged for the codex story
    # #449: the clean head of story 3 has no merge-owner evidence (no comments at all)
    assert out["owner_missing_due"] == [{"number": 3, "title": "Story 3"}]


def test_ac2_poll_conflict_due_is_empty_when_nothing_conflicts(tmp_path):
    out, _ = poll(tmp_path, [(1, "In review", "claude-code-opus")], pulls=[open_pr(11, 1)],
                  details={11: {"mergeable": True, "mergeable_state": "clean", "head": {"sha": HEAD}}},
                  comments={11: [comment(owner_marker(HEAD).replace(f"pr={PR}", "pr=11"))]})
    assert out["conflict_due"] == [] and out["owner_missing_due"] == []


# ── #449 AC 4, AC 5: the poll routes an ownerless "In review" head to a run ──
# A round that stops after it set "In review" leaves only this story: without
# owner_missing_due the workflow would start no run and the blocker would never
# be posted (Codex finding on PR #443, head dbd588b).


def pr11(marker: str) -> str:
    return marker.replace(f"pr={PR}", "pr=11")


CLEAN = {"mergeable": True, "mergeable_state": "clean", "state": "open", "draft": False}
OWNER_CONDITIONS = {
    # condition: (PR fields, story comments, PR comments, listed)
    "no merge-owner evidence": (CLEAN, [], [comment(pr11(owner_marker(HEAD)))], True),
    "merge-owner marker": (CLEAN, [], [comment(pr11(owner_marker(NEW_HEAD)))], False),
    "evidence-pending copy": (CLEAN, [], [comment(
        f"x\n\n<!-- hpw:dispatcher action=evidence-pending item=merge-owner head={NEW_HEAD} payload=eA== -->")], False),
    "marker from another account": (CLEAN, [], [comment(pr11(owner_marker(NEW_HEAD)), login="someone")], True),
    "blocker already posted": (CLEAN, [comment(f"{BLOCKED}\n\n{pr11(ownerless_marker(NEW_HEAD))}")], [], False),
    "blocker posted for an older head": (CLEAN, [comment(f"{BLOCKED}\n\n{pr11(ownerless_marker(HEAD))}")], [], True),
    "conflict-round blocker on the head": (CLEAN, [comment(f"{BLOCKED}\n\n{pr11(attempt_marker(NEW_HEAD))}")], [], False),
    "fix round due": (CLEAN, [], [findings(NEW_HEAD)], False),
    "unknown mergeability": (UNKNOWN, [], [], False),
}


@pytest.mark.parametrize("condition", list(OWNER_CONDITIONS))
def test_449_ac4_poll_lists_an_ownerless_head_in_review(tmp_path, condition):
    fields, story_comments, pr_comments, listed = OWNER_CONDITIONS[condition]
    # #475 AC 7: the card shows "In implementation"; the PR facts decide.
    out, stderr = poll(tmp_path, [(1, "In implementation", "claude-code-opus")], pulls=[open_pr(11, 1)],
                       details={11: {**fields, "head": {"sha": NEW_HEAD}}},
                       comments={1: story_comments, 11: pr_comments})
    assert out["owner_missing_due"] == ([{"number": 1, "title": "Story 1"}] if listed else []), stderr
    assert out["conflict_due"] == []


def test_449_ac5_a_round_stopped_after_in_review_is_routed_to_a_run(tmp_path):
    """The only work left on the board is the stopped round: the poll must report it.

    The workflow's own expression turns a non-empty owner_missing_due into
    resumable=true (test_dispatcher_review_loop.py::test_ac14_workflow_resumable_expression).
    """
    out, _ = poll(tmp_path, [(1, "In review", "claude-code-opus")], pulls=[open_pr(11, 1)],
                  details={11: {**CLEAN, "head": {"sha": NEW_HEAD}}},
                  comments={1: [comment(f"{PAUSED}\n\n- Step: `/implement 1` for #1 (conflict round)\n")],
                            11: [comment(pr11(owner_marker(HEAD)))]})
    assert out["owner_missing_due"] == [{"number": 1, "title": "Story 1"}]
    assert all(out[key] == [] for key in out if isinstance(out[key], list) and key != "owner_missing_due")
    assert out["resumable"] is True and out["next_issue"] is None  # issue #434: the poll reports what the workflow decides


POLL_CONDITIONS = {
    # condition: (story comments, PR comments, listed)
    "owed": ([], [], True),
    "fix round due": ([], [findings(HEAD)], False),
    "open blocker": ([comment(decision_blocker()[0], login=PO)], [], False),
    "attempt marker on the head": ([comment(f"{BLOCKED}\n\n" + attempt_marker().replace(f"pr={PR}", "pr=11"))],
                                   [], False),
    "blocker lifted by /unblock": ([comment(decision_blocker()[0], login=PO),
                                    comment("/unblock", login=PO, at="2026-10-13T11:00:00Z")], [], True),
    "completed fix round on the head": (
        [comment(fix_round_attempt_marker().replace(f"pr={PR}", "pr=11"))], [findings(HEAD)], True),
    "marker from another account": ([comment(attempt_marker().replace(f"pr={PR}", "pr=11"), login="someone")],
                                    [], True),
}


@pytest.mark.parametrize("condition", list(POLL_CONDITIONS))
def test_449_ac2_poll_applies_the_owed_round_rule(tmp_path, condition):
    story_comments, pr_comments, listed = POLL_CONDITIONS[condition]
    # #475 AC 7: the card shows "Ready to implement"; the PR facts decide.
    out, stderr = poll(tmp_path, [(1, "Ready to implement", "claude-code-opus")], pulls=[open_pr(11, 1)],
                       details={11: {**DIRTY, "head": {"sha": HEAD}}},
                       comments={1: story_comments, 11: pr_comments})
    assert out["conflict_due"] == ([{"number": 1, "title": "Story 1"}] if listed else []), stderr
    assert out["resumable"] is bool(listed)  # issue #434: conflict_due makes the run resumable


def test_449_ac2_poll_lists_nothing_when_the_comments_cannot_be_read(tmp_path):
    (tmp_path / "details").mkdir()
    (tmp_path / "details" / "unreadable_1").write_text("")
    out, stderr = poll(tmp_path, [(1, "In review", "claude-code-opus")], pulls=[open_pr(11, 1)],
                       details={11: {**DIRTY, "head": {"sha": HEAD}}})
    assert out["conflict_due"] == []
    assert "[POLL] Warning: could not read the comments of #1 or PR #11; conflict_due and owner_missing_due skip it this cycle" in stderr
