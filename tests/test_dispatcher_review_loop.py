"""Dispatcher hand-off to the Codex review loop and its two resume entries (issue #293).

Drives the real ``scripts/dispatcher-invoke.sh`` with the fakes in
``tests/dispatcher_fakes.py``. Each test asserts which sessions started, which
board writes the dispatcher made and which comments it posted.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from headless_pr_workflow import codex_review_bookkeeping as bookkeeping
from headless_pr_workflow.dispatcher import admission
from tests.dispatcher_fakes import (
    BASH, BOT, INVOKE, PO, REPO_ROOT, Dispatcher, bookkeeping_marker, needs_tools,
)

STORY = 500
PR = 900
HEAD = "a" * 40
NEW_HEAD = "b" * 40
ROUTING_LIB = REPO_ROOT / "scripts" / "lib" / "review-routing.sh"  # review-path tables, shared with the poll (#315)
CLAUDE_TIERS = ("claude-code-haiku", "claude-code-sonnet", "claude-code-opus")


@pytest.fixture
def d(tmp_path):
    return Dispatcher(tmp_path)


def owned(d: Dispatcher, head: str = HEAD, pr: int = PR) -> None:
    """The head was pushed by the dispatcher's own /implement: it carries the merge-owner marker.

    Without it, a clean review-loop head "In implementation" or "In review" gets
    the missing-merge-owner blocker (issue #449 AC 4).
    """
    d.add_comment(pr, f"<!-- hpw:dispatcher action=merge-owner pr={pr} head={head} -->")


def table(name: str) -> dict[str, str]:
    """Rows of a ``declare -A`` table in dispatcher-invoke.sh, or of a review-path table (``admission.py``, #709)."""
    if name in ("REVIEW_EXECUTOR_ROUTING", "CODEX_REVIEW_LOOP_ROUTING"):
        return dict(getattr(admission, name))
    text = INVOKE.read_text(encoding="utf-8") + "\n" + ROUTING_LIB.read_text(encoding="utf-8")
    block = re.search(rf"^declare -A {name}=\(\n(.*?)^\)$", text, re.MULTILINE | re.DOTALL)
    assert block, f"{name} not found in {INVOKE} or {ROUTING_LIB}"
    return dict(re.findall(r'^\s*\["([^"]+)"\]="([^"]*)"$', block.group(1), re.MULTILINE))


def new_head_on_implement(d: Dispatcher, status: str | None = "In review") -> None:
    """The /implement session pushes a commit and, like implement.md, sets the status."""
    pulls = json.dumps([{"number": PR, "body": f"Closes #{STORY}", "state": "open", "draft": False,
                         "merged_at": None, "updated_at": "2026-10-13T09:00:00Z",
                         "head": {"ref": "branch", "sha": NEW_HEAD}}])
    script = f"cat > \"$MOCK_DIR/pulls.json\" <<'EOF'\n{pulls}\nEOF\n"
    if status:
        script += (f"""jq '. + {{"ITEM_{STORY}": "{status}"}}' "$MOCK_DIR/state.json" > "$MOCK_DIR/s.tmp" """
                   """&& mv "$MOCK_DIR/s.tmp" "$MOCK_DIR/state.json"\n""")
    d.on_session("implement", script)


def new_head_on_implement_once(d: Dispatcher) -> None:
    """Only the first /implement session (the fix round) pushes a commit and sets "In review"."""
    d.on_session("implement", f"""
if [[ ! -f "$MOCK_DIR/fixed" ]]; then
    touch "$MOCK_DIR/fixed"
    jq 'map(if .number == {PR} then .head.sha = "{NEW_HEAD}" else . end)' "$MOCK_DIR/pulls.json" > "$MOCK_DIR/p.tmp" && mv "$MOCK_DIR/p.tmp" "$MOCK_DIR/pulls.json"
    jq '. + {{"ITEM_{STORY}": "In review"}}' "$MOCK_DIR/state.json" > "$MOCK_DIR/s.tmp" && mv "$MOCK_DIR/s.tmp" "$MOCK_DIR/state.json"
fi
""")


# ── Hand-off ────────────────────────────────────────────────────────────────


@needs_tools
@pytest.mark.parametrize("tier", CLAUDE_TIERS)
def test_ac1_claude_story_is_handed_to_the_review_loop(d, tier):
    d.add_story(STORY, "Ready to implement", executor=tier)
    d.add_pr(PR, STORY)

    proc = d.run_issue(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [f"implement {STORY}"]
    assert d.board_writes == []
    assert d.board_writes == []
    assert d.posted(STORY) == [] and [b for b in d.posted(PR) if "action=merge-owner" not in b] == []
    assert f"[HANDOFF] #{STORY}: handed to the Codex review loop (Codex Cloud) on PR #{PR};" in proc.stdout
    assert d.usage_count == 1  # only the /implement session counts


@needs_tools
@pytest.mark.parametrize("with_pr", [True, False])
def test_ac1_dry_run_names_the_hand_off(d, with_pr):
    d.add_story(STORY, "Ready to implement")
    if with_pr:
        d.add_pr(PR, STORY)

    proc = d.run_issue(STORY, "--dry-run")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    on = f"PR #{PR}" if with_pr else "the PR /implement opens"
    assert f"[DRY RUN] Would hand #{STORY} to the Codex review loop (Codex Cloud) on {on}: no /review session" in proc.stdout
    assert "/review" not in proc.stdout.replace("no /review session", "")
    assert d.sessions == [] and d.board_writes == [] and d.posted(STORY) == []


@needs_tools
@pytest.mark.parametrize("status_after_implement", ["In review", "Mergeable"])
def test_ac2_no_write_when_the_story_already_moved_on(d, status_after_implement):
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY)
    d.session_sets_status("implement", STORY, status_after_implement)

    proc = d.run_issue(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.board_writes == []  # the dispatcher writes no status (#478)
    assert d.status(STORY) == status_after_implement
    assert d.sessions == [f"implement {STORY}"]


@needs_tools
def test_ac2_no_write_while_a_fix_round_is_still_due(d):
    """Findings are recorded for the head /implement left behind: "In review" is not written."""
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY)
    # During the session: findings recorded before it would be a fix round for the resume pass (#475).
    findings = json.dumps([{"user": {"login": BOT}, "created_at": "2026-10-13T10:59:00Z",
                            "body": bookkeeping_marker("move-in-implementation", HEAD)}])
    (d.mock / "comments_after.json").write_text(findings, encoding="utf-8", newline="\n")
    d.on_session("implement", f'cp "$MOCK_DIR/comments_after.json" "$MOCK_DIR/comments_{PR}.json"\n')

    proc = d.run_issue(STORY)

    assert proc.returncode == 1
    assert d.board_writes == []
    assert len(d.posted(STORY)) == 1 and f"head={HEAD}" in d.posted(STORY)[0]


@needs_tools
@pytest.mark.parametrize("pr_before", [True, False])
def test_ac2_findings_recorded_during_the_session_are_not_a_tried_fix_round(d, pr_before):
    """Codex answers, and the bookkeeping job acts, before the /implement session returns."""
    d.add_story(STORY, "Ready to implement")
    if pr_before:
        d.add_pr(PR, STORY)  # a story that already had a PR, at the old head
    findings = json.dumps({"user": {"login": BOT}, "created_at": "2026-10-13T10:59:00Z",
                           "body": bookkeeping_marker("move-in-implementation", NEW_HEAD)})
    pulls = json.dumps([{"number": PR, "body": f"Closes #{STORY}", "state": "open", "draft": False,
                         "merged_at": None, "updated_at": "2026-09-27T00:00:00Z",
                         "head": {"ref": "branch", "sha": NEW_HEAD}}])
    (d.mock / "pulls_after.json").write_text(pulls, encoding="utf-8", newline="\n")
    (d.mock / "comments_after.json").write_text(f"[{findings}]", encoding="utf-8", newline="\n")
    # First session: a new head, and findings recorded for it. Second session: the fix.
    d.on_session("implement", f"""
if [[ ! -f "$MOCK_DIR/implemented" ]]; then
    touch "$MOCK_DIR/implemented"
    cp "$MOCK_DIR/pulls_after.json" "$MOCK_DIR/pulls.json"
    cp "$MOCK_DIR/comments_after.json" "$MOCK_DIR/comments_{PR}.json"
else
    jq 'map(.head.sha = "{"c" * 40}")' "$MOCK_DIR/pulls.json" > "$MOCK_DIR/p.tmp" && mv "$MOCK_DIR/p.tmp" "$MOCK_DIR/pulls.json"
fi
""")

    proc = d.run_issue(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [f"implement {STORY}"]
    assert d.board_writes == []
    assert d.posted(STORY) == []
    assert "the next run starts the fix round" in proc.stdout

    # The next run starts the first fix round; it is not skipped as already tried.
    again = d.resume()
    assert again.returncode == 0, again.stdout + again.stderr
    assert f"[RESUME] #{STORY}: fix round 1 of 3, /implement on PR #{PR}" in again.stdout
    assert d.sessions == [f"implement {STORY}"] * 2
    assert d.board_writes == []
    assert d.posted(STORY) == []


@needs_tools
@pytest.mark.parametrize("head_changes", [False, True])
def test_ac2_pending_hand_off_from_an_earlier_run_is_completed_once_without_a_write(d, head_changes):
    """A hand-off-pending marker left before #478 (a failed "In review" write) gets its done marker once."""
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY, head=NEW_HEAD if head_changes else HEAD)
    owned(d, NEW_HEAD if head_changes else HEAD)
    d.add_comment(STORY, f"<!-- hpw:dispatcher action=hand-off-pending pr={PR} head={HEAD} -->")

    first = d.resume()

    assert first.returncode == 0, first.stdout + first.stderr
    assert f"[RESUME] #{STORY}: completing the hand-off on PR #{PR}" in first.stdout
    assert d.sessions == [] and d.board_writes == []
    posted = d.posted(STORY)
    assert len(posted) == 1 and f"action=hand-off-done pr={PR}" in posted[0]

    # Completed once: a later run posts nothing more.
    second = d.resume()
    assert second.returncode == 0, second.stdout + second.stderr
    assert "completing the hand-off" not in second.stdout
    assert d.sessions == [] and d.board_writes == [] and len(d.posted(STORY)) == 1


@needs_tools
def test_a_handed_off_story_is_not_started_twice(d):
    """No status write keeps the story from a second /implement: its non-draft PR does (#475, #478)."""
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY)

    first = d.run_issue(STORY)

    assert first.returncode == 0, first.stdout + first.stderr
    assert f"[HANDOFF] #{STORY}" in first.stdout
    assert d.sessions == [f"implement {STORY}"] and d.board_writes == []
    assert d.posted(STORY) == []  # no hand-off-pending marker

    later = d.resume()
    assert later.returncode == 0, later.stdout + later.stderr
    assert d.sessions == [f"implement {STORY}"] and d.board_writes == []


@needs_tools
def test_a_pending_hand_off_does_not_block_other_ready_stories(d):
    """The pending story's hand-off is completed; another ready story still runs."""
    d.add_story(700, "Ready to implement")
    d.add_pr(970, 700)
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY)
    d.add_comment(STORY, f"<!-- hpw:dispatcher action=hand-off-pending pr={PR} head={HEAD} -->")

    proc = d.run_issue(700)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == ["implement 700"]
    assert d.board_writes == []


@needs_tools
def test_story_in_implementation_without_a_pending_hand_off_is_left_alone(d):
    """A story someone is working on, with a ready PR, is not moved to "In review"."""
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    owned(d)
    d.add_comment(STORY, f"<!-- hpw:dispatcher action=hand-off-pending pr=90 head={HEAD} -->")  # another PR
    d.add_comment(STORY, f"<!-- hpw:dispatcher action=hand-off-pending pr={PR} head={HEAD} -->",
                  login="someone-else")  # forged

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.board_writes == [] and d.sessions == [] and d.posted(STORY) == []


@needs_tools
def test_forged_dispatcher_markers_are_ignored(d):
    """Markers count only on comments by the dispatcher's own account."""
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)
    d.add_comment(STORY, f"<!-- hpw:dispatcher action=fix-round-attempt pr={PR} head={HEAD} -->", login="someone-else")
    d.add_comment(STORY, f"<!-- hpw:dispatcher action=fix-round-max pr={PR} -->", login="someone-else")
    d.add_story(600, "Mergeable")
    d.add_pr(960, 600)
    d.add_comment(600, f"<!-- hpw:dispatcher action=merge-attempt pr=960 head={HEAD} -->", login="someone-else")
    new_head_on_implement_once(d)

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.phases == ["merge 960", "cleanup 600"]
    assert d.sessions == [f"implement {STORY}"]
    assert "[RESUME SKIP]" not in proc.stdout


@needs_tools
def test_attempt_marker_is_superseded_by_a_later_findings_result_on_the_same_head(d):
    """After a no-push round, a new findings result on the same head starts a round (issue #357)."""
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)
    d.add_comment(STORY, f"<!-- hpw:dispatcher action=fix-round-attempt pr={PR} head={HEAD} -->")
    d.add_findings(PR, HEAD)
    new_head_on_implement_once(d)

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [f"implement {STORY}"]
    assert "[RESUME SKIP]" not in proc.stdout


@needs_tools
def test_forged_attempt_marker_cannot_hide_a_later_findings_result(d):
    """A copied attempt marker from another account does not push the genuine one past a new findings result (issue #357)."""
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)
    d.add_comment(STORY, f"<!-- hpw:dispatcher action=fix-round-attempt pr={PR} head={HEAD} -->")
    d.add_findings(PR, HEAD)
    d.add_comment(STORY, f"<!-- hpw:dispatcher action=fix-round-attempt pr={PR} head={HEAD} -->", login="someone-else")
    new_head_on_implement_once(d)

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [f"implement {STORY}"]
    assert "[RESUME SKIP]" not in proc.stdout


@needs_tools
@pytest.mark.parametrize("pending_head", [HEAD, NEW_HEAD], ids=["pending-on-head", "pending-for-older-head"])
def test_648_a_tried_round_completes_a_pending_hand_off_matched_by_pr(d, pending_head):
    """resume_fix_round's tried-round branch asks the one rule: the pending marker is matched by PR, not by head."""
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    owned(d)
    d.add_findings(PR, HEAD)
    d.add_comment(STORY, f"<!-- hpw:dispatcher action=fix-round-attempt pr={PR} head={HEAD} -->")
    d.add_comment(STORY, f"<!-- hpw:dispatcher action=hand-off-pending pr={PR} head={pending_head} -->")

    first = d.resume()

    assert first.returncode == 0, first.stdout + first.stderr
    assert f"[RESUME] #{STORY}: completing the hand-off on PR #{PR}" in first.stdout
    assert d.sessions == [] and d.board_writes == []
    posted = d.posted(STORY)
    assert len(posted) == 1 and f"action=hand-off-done pr={PR}" in posted[0]

    second = d.resume()
    assert second.returncode == 0, second.stdout + second.stderr
    assert "completing the hand-off" not in second.stdout
    assert d.sessions == [] and len(d.posted(STORY)) == 1


@needs_tools
def test_dispatcher_markers_by_its_own_account_are_honoured(d):
    """The same markers as above, written by the dispatcher: both stories are skipped."""
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)
    d.add_comment(STORY, f"<!-- hpw:dispatcher action=fix-round-attempt pr={PR} head={HEAD} -->")
    d.add_story(600, "Mergeable")
    d.add_pr(960, 600)
    d.add_comment(600, f"<!-- hpw:dispatcher action=merge-attempt pr=960 head={HEAD} -->")

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [] and proc.stdout.count("[RESUME SKIP]") == 2


@needs_tools
@pytest.mark.parametrize("draft", [None, True])
def test_ac3_no_open_pr_or_draft_pr_blocks_after_implement(d, draft):
    d.add_story(STORY, "Ready to implement")
    if draft:
        d.add_pr(PR, STORY, draft=True)

    proc = d.run_issue(STORY)

    assert proc.returncode != 0
    assert d.sessions == [f"implement {STORY}"]
    assert d.board_writes == []
    assert d.board_writes == []
    blockers = d.posted(STORY)
    assert len(blockers) == 1
    # Issue #880: a draft PR of a claude-code- story names the PO's /unblock reply, no PR keeps /implement.
    assert "## Blocked Declaration" in blockers[0] and (DRAFT_UNBLOCK if draft else "/implement completes successfully") in blockers[0]
    assert d.slack_calls == []


CONFLICT_PHRASE = "merge conflict with main"
DRAFT_UNBLOCK = f"Unblocked when: the PO replies /unblock on #{STORY}; the dispatcher then continues /implement {STORY} on the same branch and PR #{PR}"


@needs_tools
@pytest.mark.parametrize("extra", [
    {"mergeable": False, "mergeable_state": "dirty"},
    {"mergeable": None, "mergeable_state": "dirty"},
    {"mergeable": False},
])
def test_381_conflicting_draft_pr_gets_the_conflict_blocker(d, extra):
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY, draft=True, **extra)

    proc = d.run_issue(STORY)

    assert proc.returncode != 0
    assert "conflicts with main, so no CI run can start" in proc.stderr
    blockers = d.posted(STORY)
    assert len(blockers) == 1
    assert "## Blocked Declaration" in blockers[0]
    assert CONFLICT_PHRASE in blockers[0] and f"PR #{PR}" in blockers[0]
    assert "no CI run" in blockers[0] and DRAFT_UNBLOCK in blockers[0]  # issue #880: the cause stays, /unblock
    assert "/implement completes successfully" not in blockers[0]
    assert d.board_writes == []


@needs_tools
@pytest.mark.parametrize("extra", [
    {"mergeable": True, "mergeable_state": "clean"},
    {"mergeable": None, "mergeable_state": "unknown"},
    {},
])
def test_381_clean_or_unknown_draft_pr_keeps_the_generic_blocker(d, extra):
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY, draft=True, **extra)

    proc = d.run_issue(STORY)

    assert proc.returncode != 0
    assert "conflicts with main" not in proc.stderr
    blockers = d.posted(STORY)
    assert len(blockers) == 1
    assert DRAFT_UNBLOCK in blockers[0] and CONFLICT_PHRASE not in blockers[0]


@needs_tools
def test_381_unreadable_mergeability_keeps_the_generic_blocker_and_fails(d):
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY, draft=True, mergeable=False, mergeable_state="dirty")
    d.fail_pr_read()

    proc = d.run_issue(STORY)

    assert proc.returncode != 0
    blockers = d.posted(STORY)
    assert len(blockers) == 1
    assert DRAFT_UNBLOCK in blockers[0] and CONFLICT_PHRASE not in blockers[0]


@needs_tools
def test_ac4_codex_story_in_review_is_reviewed_on_opus_then_merged(d):
    d.add_story(STORY, "In review", executor="codex")
    d.add_pr(PR, STORY, owned=True)
    d.session_sets_status("review", STORY, "Mergeable")

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [f"review {PR}"]  # /merge and /cleanup start no session (#264)
    assert d.phases == [f"merge {PR}", f"cleanup {STORY}"]
    assert d.session_providers == ["review claude-code"]
    assert d.board_writes == []
    assert f"[RESUME] #{STORY}: /review on PR #{PR} under claude-code-opus" in proc.stdout
    assert d.usage_count == 1  # the model session; /merge and /cleanup are scripts (#264)


def test_ac5_review_path_tables():
    paired = table("REVIEW_EXECUTOR_ROUTING")
    loop = table("CODEX_REVIEW_LOOP_ROUTING")
    assert paired == {"codex": "claude-code-opus"}
    assert set(loop) == set(CLAUDE_TIERS)
    for tier in CLAUDE_TIERS:
        assert tier not in paired, f"{tier} is paired with a dispatcher /review session"
    assert set(paired) | set(loop) == set(table("EXECUTOR_ROUTING"))
    assert not set(paired) & set(loop)


def test_ac5_executor_names_appear_only_in_tables():
    """OSS invariant: no branch on an executor name outside the ``declare -A`` tables."""
    text = INVOKE.read_text(encoding="utf-8")
    code = re.sub(r"^declare -A \w+=\(\n.*?^\)$", "", text, flags=re.MULTILINE | re.DOTALL)
    code = "\n".join(line for line in code.splitlines() if not line.lstrip().startswith("#"))
    for name in table("EXECUTOR_ROUTING"):
        assert f'"{name}"' not in code and f"'{name}'" not in code and f"== {name}" not in code, name


@needs_tools
def test_ac5_executor_with_no_review_path_gets_the_blocker(d, tmp_path, monkeypatch):
    """A copy of the script and of the rule with the loop row for one tier removed: that tier fails closed."""
    scripts = tmp_path / "repo" / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "dispatcher-invoke.sh").write_text(INVOKE.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
    routing = ROUTING_LIB.read_text(encoding="utf-8")
    # The review-path tables live in admission.py (#709): the rule's copy loses the row.
    src = tmp_path / "src"
    shutil.copytree(REPO_ROOT / "src", src, ignore=shutil.ignore_patterns("__pycache__"))
    rule = src / "headless_pr_workflow" / "dispatcher" / "admission.py"
    row = '    "claude-code-haiku": "Codex Cloud",\n'
    assert row in rule.read_text(encoding="utf-8")
    rule.write_text(rule.read_text(encoding="utf-8").replace(row, ""), encoding="utf-8", newline="\n")
    (scripts / "dispatcher-usage-limit.sh").write_text(
        (REPO_ROOT / "scripts" / "dispatcher-usage-limit.sh").read_text(encoding="utf-8"),
        encoding="utf-8", newline="\n")
    (scripts / "lib").mkdir()
    for lib in ("claude-session.sh", "decision-blocker.sh", "evidence-pending.sh", "limits.sh",
                "conflict-round.sh", "scheduler.sh", "in-flight.sh", "app-token.sh"):  # sourced (#314, #296, #348, #358, #449, #474, #475, #666)
        (scripts / "lib" / lib).write_text(
            (REPO_ROOT / "scripts" / "lib" / lib).read_text(encoding="utf-8"),
            encoding="utf-8", newline="\n")
    (scripts / "lib" / "review-routing.sh").write_text(routing, encoding="utf-8", newline="\n")
    commands = tmp_path / "repo" / ".claude" / "commands"
    commands.mkdir(parents=True)
    for name in ("implement", "review", "merge", "cleanup"):
        (commands / f"{name}.md").write_text(
            (REPO_ROOT / ".claude" / "commands" / f"{name}.md").read_text(encoding="utf-8"),
            encoding="utf-8", newline="\n")
    d.add_story(STORY, "Ready to implement", executor="claude-code-haiku")
    d.add_pr(PR, STORY)

    monkeypatch.setattr("tests.dispatcher_fakes.INVOKE", scripts / "dispatcher-invoke.sh")

    hpw = d.bin / "hpw"  # the admission rule (review routing) runs from the copy
    hpw.write_text(hpw.read_text(encoding="utf-8").replace("#!/usr/bin/env bash\n", "#!/usr/bin/env bash\n"
                   'if [[ "${1:-} ${2:-}" == "dispatcher admission" ]]; then shift; '
                   f'PYTHONPATH="{src.as_posix()}" exec "{Path(sys.executable).as_posix()}" -m headless_pr_workflow.dispatcher "$@"; fi\n',
                   1), encoding="utf-8", newline="\n")  # fmt: skip
    proc = d.run_issue(STORY, env={"HPW_FAKE_SRC": src.as_posix()})

    assert proc.returncode == 1
    assert d.sessions == [f"implement {STORY}"]
    assert "No review path for executor 'executor:claude-code-haiku'" in proc.stderr
    assert len(d.posted(STORY)) == 1 and "/review completes successfully" in d.posted(STORY)[0]


# ── Resume at "Mergeable" ────────────────────────────────────────────────────


@needs_tools
@pytest.mark.parametrize("executor", ["claude-code-sonnet", "codex"])
def test_ac6_in_merge_story_with_open_pr_is_merged_and_cleaned_up(d, executor):
    d.add_story(STORY, "Mergeable", executor=executor)
    d.add_pr(PR, STORY)

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [] and d.claude_calls == []
    assert d.phases == [f"merge {PR}", f"cleanup {STORY}"]
    assert d.board_writes == []
    assert d.posted(STORY) == []
    assert f"[RESUME] #{STORY}: /merge PR #{PR}" in proc.stdout


@needs_tools
def test_ac7_in_merge_story_with_merged_pr_is_finished_without_merge(d):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, state="closed", merged=True)

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == []
    assert d.phases == [f"cleanup {STORY}"]
    assert d.board_writes == []
    assert d.posted(STORY) == []


@needs_tools
@pytest.mark.parametrize("pr", ["none", "closed-unmerged", "draft"])
def test_ac8_in_merge_story_without_a_pr_gets_no_blocker(d, pr):
    """Issue #475 AC 3: the in-merge-without-pr blocker is retired; the card "Mergeable" decides nothing."""
    d.add_story(STORY, "Mergeable")
    if pr == "closed-unmerged":
        d.add_pr(PR, STORY, state="closed")
    elif pr == "draft":
        d.add_pr(PR, STORY, draft=True)

    first = d.resume()
    second = d.resume()

    assert first.returncode == 0 and second.returncode == 0, first.stderr + second.stderr
    assert d.sessions == [] and d.board_writes == [] and d.phases == []
    assert d.posted(STORY) == [] and d.posted(PR) == []
    assert "in-merge-without-pr" not in first.stdout + second.stdout
    assert f"[RESUME SKIP] #{STORY}:" not in first.stdout + second.stdout


@needs_tools
def test_ac9_one_merge_attempt_per_head(d):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY)
    d.fail("merge")

    first = d.resume()
    assert first.returncode == 1
    assert d.phases == [f"merge {PR}"]
    blockers = d.posted(STORY)
    assert len(blockers) == 1 and "/merge completes successfully" in blockers[0]
    assert f"pr={PR} head={HEAD}" in blockers[0]
    assert d.status(STORY) == "Mergeable"

    # Same head: no session, no comment.
    second = d.resume()
    assert second.returncode == 0, second.stdout + second.stderr
    assert d.phases == [f"merge {PR}"]
    assert len(d.posted(STORY)) == 1
    assert f"[RESUME SKIP] #{STORY}: /merge was already tried on PR #{PR}" in second.stdout

    # A comment that only mentions unblocking, or an /unblock line by someone else, changes nothing.
    d.add_comment(STORY, "please /unblock this", login=PO)
    d.add_comment(STORY, "/unblock", login="someone-else")
    assert d.resume().returncode == 0
    assert d.phases == [f"merge {PR}"]

    # A standalone /unblock line from the PO after the blocker: one more try.
    d.add_comment(STORY, "Fixed the thread.\n/unblock", login=PO)
    third = d.resume()
    assert third.returncode == 1
    assert d.phases == [f"merge {PR}"] * 2
    assert len(d.posted(STORY)) == 2

    # The new blocker is newer than the /unblock: skipped again.
    assert d.resume().returncode == 0
    assert d.phases == [f"merge {PR}"] * 2

    # A new head: tried again, and this time it merges.
    d.add_pr(PR, STORY, head=NEW_HEAD)
    d.fail("merge", False)
    fourth = d.resume()
    assert fourth.returncode == 0, fourth.stdout + fourth.stderr
    assert d.phases == [f"merge {PR}"] * 3 + [f"cleanup {STORY}"]
    assert d.board_writes == []
    assert len(d.posted(STORY)) == 2


# ── Contracts with the bookkeeping job and the workflow ─────────────────────


def test_fix_round_marker_matches_the_bookkeeping_job():
    text = INVOKE.read_text(encoding="utf-8")
    declared = re.search(r'^\s*BOOKKEEPING_FIX_MARKER="(.*)"$', text, re.MULTILINE)
    assert declared
    marker = bookkeeping.action_marker(bookkeeping.ACTION_MOVE_IN_IMPLEMENTATION, HEAD)
    assert marker.startswith(declared.group(1) + HEAD + " ")
    with_source = bookkeeping.action_marker(bookkeeping.ACTION_MOVE_IN_IMPLEMENTATION, HEAD, source="x")
    assert with_source.startswith(declared.group(1) + HEAD + " ")


def test_invoke_script_never_writes_the_review_trigger_or_the_legacy_status():
    from headless_pr_workflow.review_policy import CODEX_REVIEW_TRIGGER_PHRASE

    text = INVOKE.read_text(encoding="utf-8")
    assert CODEX_REVIEW_TRIGGER_PHRASE not in text
    assert "Ready to merge" not in text




# ── Retryable merge and cleanup evidence (issue #348) ───────────────────────

OWNER_MARKER = f"<!-- hpw:dispatcher action=merge-owner pr={PR} head={HEAD} -->"
CONFIRMATION = "Merge gate: policy=pass, head=aaaaaaa\n\n## Session Summary\nCommand: merge"
CLOSING = "## Session Summary\nCommand: cleanup\nNext action: done"


def pending(item: str, payload: str, head: str = "-") -> str:
    """The evidence-pending comment, built by the library the writers use."""
    return subprocess.run(
        [BASH, "-c", f'source "{REPO_ROOT}/scripts/lib/evidence-pending.sh"; evidence_pending_comment "$@"',
         "_", item, head, payload], capture_output=True, text=True, check=True).stdout


def count_of(d: Dispatcher, target: int, text: str) -> int:
    return len([b for b in d.posted(target) if text in b])



LABELLED = ["type:story", "executor:claude-code-sonnet", "evidence:pending"]


def labels_of(d: Dispatcher, number: int) -> list[str]:
    return [label["name"] for label in d._read(f"issue_{number}.json")["labels"]]


def leave_pending_cleanup_summary(d: Dispatcher) -> None:
    """The cleanup script could not post the closing summary and left its pending copy on the story."""
    (d.mock / "pending_body").write_text(pending("cleanup-summary", CLOSING), encoding="utf-8", newline="\n")
    d.on_session("cleanup", f"""f="$MOCK_DIR/comments_{STORY}.json"; [[ -f "$f" ]] || echo '[]' > "$f"
jq --arg u "$MOCK_BOT" --rawfile b "$MOCK_DIR/pending_body" '. + [{{user: {{login: $u}}, body: $b, created_at: "2026-10-13T11:00:00Z"}}]' "$f" > "$f.tmp" && mv "$f.tmp" "$f"
""")
