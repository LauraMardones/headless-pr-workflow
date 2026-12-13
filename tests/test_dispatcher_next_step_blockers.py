"""Dispatcher Blocked Declarations name the PO's next step (issue #606, Epic #566).

Drives the real ``scripts/dispatcher-invoke.sh`` with the fakes in
``tests/dispatcher_fakes.py``; the fake ``hpw`` renders ``hpw next-step render``
with the real module. Every body is read back with the shared parser of #605.
"""

from __future__ import annotations

import json

import pytest

from headless_pr_workflow.next_step import NextStepError, parse, parse_declaration
from tests.dispatcher_fakes import Dispatcher, needs_tools

pytestmark = needs_tools

STORY = 500
PR = 900
HEAD = "a" * 40
CONFLICTING = {"mergeable": False, "mergeable_state": "dirty"}
SESSION = "Claude Code or Codex"


@pytest.fixture
def d(tmp_path):
    return Dispatcher(tmp_path)


def blockers(d: Dispatcher) -> list[str]:
    return [b for b in d.posted(STORY) if b.startswith("## Blocked Declaration")]


def step_of(body: str):
    """The one plain next step of a declaration, read by the shared parser."""
    steps = parse_declaration(body)
    assert list(steps) == [None], body
    return steps[None]


def po_context(d: Dispatcher) -> dict:
    [event] = [e for e in d.queued_events if e["event"] == "po_blocker"]
    return json.loads(event["context"])


def test_wip_limit_conflict_blocker_names_implement_and_registers_no_event(d):
    d.add_session_at_work(501, 901)
    board = d._read("board.json")
    for item in board["items"]:
        item["updatedAt"] = "2999-01-01T00:00:00Z"
    d._write("board.json", board)
    d.add_story(STORY, "Ready to implement")

    d.run_issue(STORY, env={"WIP_LIMIT_IMPLEMENTATION": "1"})

    [body] = blockers(d)
    step = step_of(body)
    assert (step.command, step.number, step.where) == ("/implement", STORY, SESSION)
    assert "the story starts" in step.then
    assert "Type: conflict" in body and "Unblocked when: Fewer than 1 stories" in body
    assert d.queued_events == []  # a conflict blocker was never a po_blocker


def test_mid_cycle_blocker_names_the_failed_command_and_the_unblock_reply(d):
    d.add_story(STORY, "Ready to implement")
    d.fail("implement")

    d.run_issue(STORY)

    [body] = blockers(d)
    step = step_of(body)
    assert (step.command, step.number, step.where) == ("/implement", STORY, SESSION)
    assert f"/unblock on #{STORY}" in step.then and "resumes" in step.then
    assert f"Unblocked when: /implement completes successfully for #{STORY} with exit code 0" in body
    assert "Type: external" in body and "Declared by:" in body
    assert po_context(d)["next_step"] == step.text.removeprefix("Next step: ")


def test_mid_cycle_blocker_on_a_conflicting_draft_keeps_its_cause_and_names_the_unblock_reply(d):
    """Issue #880 AC 1: ``draft_conflict`` of a claude-code- story; the cause stays, the next step is /unblock."""
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY, draft=True, **CONFLICTING)

    d.run_issue(STORY)

    [body] = blockers(d)
    assert "merge conflict with main" in body
    assert_unblock_blocker(body)
    assert po_context(d)["next_step"] == step_of(body).text.removeprefix("Next step: ")


def test_fix_round_maximum_blocker_names_a_command_never_fixed_by_hand(d):
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    for head in ("1" * 40, "2" * 40, HEAD):
        d.add_findings(PR, head)

    d.resume(env={"CODEX_FIX_ROUND_MAX": "2"})

    [body] = blockers(d)
    step = step_of(body)
    assert (step.command, step.number, step.where) == ("/implement", STORY, SESSION)
    assert "CODEX_FIX_ROUND_MAX" in step.then and "/unblock" in step.then
    assert "fixed by hand" not in step.text
    assert "Type: resource" in body and "Unblocked when: the findings on PR #900 are fixed by hand" in body
    assert po_context(d)["next_step"].startswith("run `/implement 500`")


def test_evidence_give_up_blocker_names_the_by_hand_evidence_and_the_unblock_reply(d):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY)
    d.fail("cleanup")

    for _ in range(4):
        d.resume()

    [body] = blockers(d)
    step = step_of(body)
    assert (step.command, step.number, step.where) == ("/unblock", STORY, "a reply on GitHub")
    assert "by hand" in step.then and "dispatcher continues" in step.then
    assert "Type: external" in body and "Unblocked when: the evidence" in body


def test_merge_conflict_blocker_names_the_resolution_and_the_unblock_reply(d):
    d.add_story(STORY, "Mergeable", labels=["type:story", "executor:codex"])
    d.add_pr(PR, STORY, head=HEAD, **CONFLICTING)

    d.resume()

    [body] = blockers(d)
    step = step_of(body)
    assert (step.command, step.number, step.where) == ("/unblock", STORY, "a reply on GitHub")
    assert f"resolves the conflict in {SESSION} on the branch of PR #{PR}" in step.then
    assert "Unblocked when: the PR branch is merged with main and the conflict resolved, or the PO posts /unblock" in body


def assert_merge_owner_cause(body: str) -> None:
    """Issue #724: one Cause: line keeps the PO off /unblock and /implement for an ownerless head."""
    causes = [line for line in body.splitlines() if line.startswith("Cause: ")]
    assert len(causes) == 1, body
    [cause] = causes
    assert "has no dispatcher merge owner, so the dispatcher does not merge it" in cause
    assert "a draft a dispatcher session left stopped is continued by the dispatcher after the PO's /unblock" in cause
    assert "this head is not one, so the Merge Takeover applies" in cause
    assert "/implement" not in body, body


def test_in_merge_owner_blocker_matches_merge_takeover_merge_then_cleanup(d):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, head="b" * 40, owned=False)

    d.resume()

    [body] = blockers(d)
    step = step_of(body)
    assert (step.command, step.number, step.where) == ("/merge", PR, SESSION)
    assert f"/cleanup {PR}" in step.then and "Merge Takeover" in step.then
    assert f"/merge {PR} and then runs /cleanup {PR}" in body  # the unchanged Unblocked when
    assert_merge_owner_cause(body)
    assert po_context(d)["next_step"] == step.text.removeprefix("Next step: ")


def test_other_merge_owner_blocker_names_pr_takeover(d):
    d.add_story(STORY, "In review", executor="claude-code-opus")
    d.add_pr(PR, STORY, head="b" * 40)

    d.resume()

    [body] = blockers(d)
    step = step_of(body)
    assert (step.command, step.number, step.where) == ("hpw pr-takeover", PR, SESSION)
    assert "Merge Takeover" in step.then and "Type: resource" in body
    assert f"Unblocked when: the PO follows docs/TAKEOVER-RULES.md → Merge Takeover for PR #{PR}" in body
    assert_merge_owner_cause(body)


def test_a_declaration_without_a_part_fails_the_shared_parser():
    with pytest.raises(NextStepError):
        parse("Next step: run `/implement` in Claude Code or Codex; then the story starts.")
    with pytest.raises(NextStepError):
        parse("Next step: run `/implement 5` in Claude Code or Codex.")


def test_no_blocker_writes_the_codex_review_trigger_phrase(d):
    from headless_pr_workflow.review_policy import CODEX_REVIEW_TRIGGER_PHRASE

    d.add_story(STORY, "Ready to implement")
    d.fail("implement")
    d.run_issue(STORY)

    assert all(CODEX_REVIEW_TRIGGER_PHRASE.lower() not in b.lower() for b in d.posted(STORY))


# ── Entry equivalence: one rule for the blocker after a failed session (issue #684) ──


def _failed_new_work(d: Dispatcher) -> None:
    d.add_story(STORY, "Ready to implement")
    d.fail("implement")
    assert d.run_issue(STORY).returncode == 1


def _failed_resume(d: Dispatcher) -> None:
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_comment(PR, f"<!-- hpw:dispatcher action=merge-owner pr={PR} head={HEAD} -->")
    d.add_findings(PR, HEAD)
    d.fail("implement")
    assert d.resume().returncode == 1


def _failed_refine(d: Dispatcher) -> None:
    d.add_story(STORY, "In refinement", executor=None, labels=["type:story"])
    d.fail("refine")
    assert d.run_refine(STORY).returncode == 1


@pytest.mark.parametrize("entry,step", [(_failed_new_work, "implement"), (_failed_resume, "implement"),
                                        (_failed_refine, "refine")])
def test_684_every_path_posts_the_same_failed_session_blocker(tmp_path, entry, step):
    """New work, the resume pass and ``--refine`` send one failure through ``blocker_declaration``."""
    d = Dispatcher(tmp_path)
    entry(d)

    [body] = blockers(d)
    declaration = body.split("<!--")[0].rstrip()  # the hidden markers differ by path, the declaration does not
    next_step = step_of(body)
    assert "Type: external" in declaration and "Owner: PO (@LauraMardones)" in declaration
    assert f"Unblocked when: /{step} completes successfully for #{STORY} with exit code 0" in declaration
    assert f"State of in-progress work: execution loop halted after /{step} failed; board reflects last successful state" in declaration
    assert (next_step.command, next_step.number, next_step.where) == (f"/{step}", STORY, SESSION)
    assert next_step.then == f"the PO replies /unblock on #{STORY} and the dispatcher resumes the story"
    assert po_context(d)["next_step"] == next_step.text.removeprefix("Next step: ")


# ── A stopped dispatcher draft names the PO's /unblock reply (issue #880) ────


def set_draft(draft: bool = True) -> str:
    """A session script that adds or updates PR #900 for the story as a draft (or not), as /implement leaves it."""
    return (f"jq --argjson d {str(draft).lower()} '[.[] | select(.number != {PR})] + [{{number: {PR}, body: \"Closes #{STORY}\", "
            f"state: \"open\", draft: $d, merged_at: null, updated_at: \"2026-09-27T00:00:00Z\", "
            f"head: {{ref: \"branch\", sha: \"{HEAD}\"}}, mergeable: true, mergeable_state: \"clean\"}}]' "
            f"\"$MOCK_DIR/pulls.json\" > \"$MOCK_DIR/p.tmp\" && mv \"$MOCK_DIR/p.tmp\" \"$MOCK_DIR/pulls.json\"\n")


def assert_unblock_blocker(body: str) -> None:
    """AC 1 to AC 3: the /unblock reply; /implement named only as what the dispatcher continues."""
    step = step_of(body)
    assert (step.command, step.number, step.where) == ("/unblock", STORY, "a reply on GitHub")
    assert step.then == f"the dispatcher continues /implement {STORY} on draft PR #{PR} on its next run"
    assert (f"Unblocked when: the PO replies /unblock on #{STORY}; the dispatcher then continues /implement {STORY} "
            f"on the same branch and PR #{PR}") in body
    assert "Type: external" in body and "Declared by: dispatcher" in body
    assert "`/implement" not in body and SESSION not in body


def assert_implement_blocker(d: Dispatcher) -> None:
    """AC 4: the failed-session blocker keeps its manual /implement next step."""
    [body] = blockers(d)
    step = step_of(body)
    assert (step.command, step.number, step.where) == ("/implement", STORY, SESSION)
    assert f"Unblocked when: /implement completes successfully for #{STORY} with exit code 0" in body


UNREADABLE = 'echo "not json" > "$MOCK_DIR/pulls.json"\n'  # the PR list read when the blocker is posted fails


def _fails_first_start(d: Dispatcher, script: str | None) -> None:
    d.add_story(STORY, "Ready to implement")
    d.fail("implement")
    if script is not None:
        d.on_failed_session("implement", script)
    assert d.run_issue(STORY).returncode == 1


def _fails_fix_round(d: Dispatcher, script: str | None) -> None:
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_comment(PR, f"<!-- hpw:dispatcher action=merge-owner pr={PR} head={HEAD} -->")
    d.add_findings(PR, HEAD)
    d.fail("implement")
    if script is not None:
        d.on_failed_session("implement", script)  # a review-fix run re-drafts the PR before it pushes
    assert d.resume().returncode == 1


def _fails_continue_step(d: Dispatcher, script: str | None) -> None:
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY, draft=True)
    d.set_pytest(HEAD, "success", completed_at="2026-10-13T10:05:00Z")  # a silent stop: the draft is continued
    d.fail("implement")
    if script is not None:
        d.on_failed_session("implement", script)
    proc = d.resume()
    assert proc.returncode == 1 and f"continue /implement on PR #{PR}" in proc.stdout


FAILED_PATHS = [_fails_first_start, _fails_fix_round, _fails_continue_step]


@pytest.mark.parametrize("entry", FAILED_PATHS)
def test_880_ac2_ac3_a_failed_session_on_a_draft_pr_names_the_unblock_reply(tmp_path, entry):
    d = Dispatcher(tmp_path)
    entry(d, set_draft(True))

    [body] = blockers(d)
    assert_unblock_blocker(body)
    assert "<!-- hpw:dispatcher action=session-failed " in body  # the failure-stop marker stays
    assert po_context(d)["next_step"] == step_of(body).text.removeprefix("Next step: ")


@pytest.mark.parametrize("entry", FAILED_PATHS)
@pytest.mark.parametrize("script", [set_draft(False), UNREADABLE], ids=["ready-pr", "unreadable-pr-read"])
def test_880_ac4_a_failed_session_on_a_ready_pr_or_a_failed_pr_read_keeps_the_implement_step(tmp_path, entry, script):
    d = Dispatcher(tmp_path)
    entry(d, script)
    assert_implement_blocker(d)


def test_880_ac4_a_failed_first_start_without_a_pr_keeps_the_implement_step(d):
    _fails_first_start(d, None)
    assert_implement_blocker(d)
