"""Local Codex worker tests: the bounded fix round after a Claude review with blockers (#536, #894).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from headless_pr_workflow.dispatcher import codex_worker
from headless_pr_workflow.dispatcher.codex_worker import Config, claim, finish, record_progress
from headless_pr_workflow.dispatcher.gateway import GatewayError
from headless_pr_workflow.dispatcher.marker import merge_owner_marker
from headless_pr_workflow.dispatcher.write import APP_LOGIN
from tests.test_dispatcher_write_block import PO
from tests.test_codex_worker import (  # noqa: F401
    BOT, BRANCH, CONFIG, H1, H2, H3, H4, REPO, REVIEW_SUMMARY, T0, Gate, _env, _scheduler, blockers, claims, do_claim, gh, handed_off, settings,
)


# ── #894: a fix round from a card the board keeps In review ──────────────────


def test_894_ac1_a_blocking_review_on_the_handed_off_head_claims_a_fix_round_from_in_review(gh, settings):
    handed_off(gh, status="In review")
    gh.review(12, H1)
    assert codex_worker.read_queue(gh, lambda: [], BOT, PO) == [{"issue": 5, "status": "In review",
                                                                  "command": "implement"}]  # fmt: skip
    gate = Gate()
    result = do_claim(gh, settings, run="r2", gate=gate)
    assert result.result == "claimed" and gate.calls == [(REPO, 5, "implement")]
    call = result.fields["invocation"]
    assert call["command"] == "implement" and call["attempt"] == 2
    assert call["resume"] == {"pr": 12, "branch": BRANCH, "head": H1}
    assert call["fix_round"] == {"round": 1, "max": 3, "pr": 12, "reviewed_head": H1}
    assert claims(gh)[-1].fields["fix"] == H1
    assert all(c.startswith("post ") for c in gh.writes())  # a claim comment only: no board status, no label


def _moved_by_someone_else(gh):
    gh.branches[BRANCH] = H2
    gh.prs[12]["head"]["sha"] = H2
    gh.review(12, H2)


@pytest.mark.parametrize("facts", [
    pytest.param(lambda gh: None, id="no-review"),
    pytest.param(lambda gh: gh.review(12, H1, "APPROVED"), id="approving-review"),
    pytest.param(lambda gh: (gh.review(12, H1), _moved_and_handed_off(gh)), id="blockers-only-on-an-older-head"),
    pytest.param(_moved_by_someone_else, id="head-not-handed-off"),
    pytest.param(lambda gh: gh.review(12, H1, login="chatgpt-codex-connector", association="NONE"), id="codex-bot"),
    pytest.param(lambda gh: gh.review(12, H1, login="stranger", association="NONE"), id="untrusted"),
])
def test_894_ac2_an_in_review_card_without_a_fix_round_is_not_claimed(gh, settings, facts):
    handed_off(gh, status="In review")
    facts(gh)
    gate = Gate()
    result = do_claim(gh, settings, run="r3", gate=gate)
    assert result.result == "idle" and result.fields["skipped"] == [] and gate.calls == [] and gh.writes() == []


def _moved_and_handed_off(gh):
    """A later attempt handed off H2 on the same PR; the blockers name only H1."""
    gh.branches[BRANCH] = H2
    gh.prs[12]["head"]["sha"] = H2
    gh.add(5, codex_worker.dispatcher_marker(
        f"action=codex-claim issue=5 attempt=2 owner=po-laptop run=r2 command=implement pr=12 branch={BRANCH} "
        f"head={H1} fix={H1}"))
    gh.add(5, codex_worker.dispatcher_marker(
        f"action=codex-end issue=5 attempt=2 run=r2 result=done reason=handoff head={H2}"))
    gh.add(12, merge_owner_marker(12, H2))  # the hand-off's merge-owner marker (#886)


def test_894_ac3_an_open_fix_round_on_an_in_review_card_is_resumed_and_ends_idle(gh, settings):
    handed_off(gh, status="In review")
    gh.review(12, H1)
    assert do_claim(gh, settings, run="r2").result == "claimed"
    # The session pushes before it records anything, so the PR head is no longer the handed-off head.
    gh.branches[BRANCH] = H2
    gh.ancestors.add((H1, H2))
    gh.prs[12]["head"]["sha"] = H2
    replay = do_claim(gh, settings, run="r2", at=T0 + timedelta(minutes=30))
    assert replay.result == "continued" and replay.fields["invocation"]["fix_round"]["reviewed_head"] == H1
    assert replay.fields["invocation"]["resume"] == {"pr": 12, "branch": BRANCH, "head": H2}

    # After the lease a new run records the interruption and claims the next attempt on the same PR and branch.
    later = do_claim(gh, settings, run="r3", at=T0 + timedelta(minutes=30 + 241))
    assert later.result == "claimed" and later.fields["invocation"]["attempt"] == 3
    assert later.fields["invocation"]["resume"] == {"pr": 12, "branch": BRANCH, "head": H2}
    assert later.fields["invocation"]["fix_round"] == {"round": 1, "max": 3, "pr": 12, "reviewed_head": H1}
    record_progress(gh, REPO, 5, 3, "r3", branch=BRANCH, head=H2, pr=12, settings=settings, env={}, config=CONFIG,
                    now=lambda: gh.at)
    finish(gh, REPO, 5, 3, "r3", result="done", reason="handoff", head=H2, settings=settings, env={}, config=CONFIG,
           now=lambda: gh.at)
    assert sorted(gh.prs) == [12] and sorted(gh.branches) == [BRANCH]  # no second PR or branch

    # H2 has no review yet: nothing is in flight and nothing is written.
    before = len(gh.writes())
    assert do_claim(gh, settings, run="r4").result == "idle" and len(gh.writes()) == before


def test_894_ac3_a_fix_round_that_waits_on_an_in_review_card_resumes_after_its_wait(gh, settings):
    handed_off(gh, status="In review")
    gh.review(12, H1)
    assert do_claim(gh, settings, run="r2").result == "claimed"
    finish(gh, REPO, 5, 2, "r2", result="wait", reason="usage-limit", until="2026-11-13T15:00:00Z",
           settings=settings, env={}, config=CONFIG, now=lambda: gh.at)
    early = do_claim(gh, settings, run="r3")
    assert early.result == "waiting" and early.fields["skipped"][0]["reason"] == "retry-later"
    later = do_claim(gh, settings, run="r4", at=datetime(2026, 11, 13, 15, 1, tzinfo=timezone.utc))
    assert later.result == "claimed" and later.fields["invocation"]["fix_round"]["reviewed_head"] == H1


@pytest.mark.parametrize("stop", ["lease", "wait"])
def test_894_ac3_a_recovered_fix_round_that_pushed_keeps_its_round_until_it_hands_off(gh, settings, stop):
    # Codex finding on PR #901: a fix round for H1 pushes H2 and stops without a handoff; every recovery claim keeps
    # the round of H1, so the card stays in flight and its replays continue instead of stranding the work.
    handed_off(gh, status="In review")
    gh.review(12, H1)
    assert do_claim(gh, settings, run="r2").result == "claimed"
    gh.branches[BRANCH] = H2
    gh.ancestors.add((H1, H2))
    gh.prs[12]["head"]["sha"] = H2
    record_progress(gh, REPO, 5, 2, "r2", branch=BRANCH, head=H2, pr=12, settings=settings, env={}, config=CONFIG,
                    now=lambda: gh.at)
    at = T0 + timedelta(minutes=241)
    if stop == "wait":
        finish(gh, REPO, 5, 2, "r2", result="wait", reason="usage-limit", until="2026-11-13T15:00:00Z",
               settings=settings, env={}, config=CONFIG, now=lambda: gh.at)
        at = datetime(2026, 11, 13, 15, 1, tzinfo=timezone.utc)
    round1 = {"round": 1, "max": 3, "pr": 12, "reviewed_head": H1}
    for attempt, run in ((3, "r3"), (4, "r4")):
        recovered = do_claim(gh, settings, run=run, at=at)
        assert recovered.result == "claimed" and recovered.fields["invocation"]["attempt"] == attempt
        assert recovered.fields["invocation"]["fix_round"] == round1 and claims(gh)[-1].fields["fix"] == H1
        assert recovered.fields["invocation"]["resume"] == {"pr": 12, "branch": BRANCH, "head": H2}
        replay = do_claim(gh, settings, run=run, at=at + timedelta(minutes=30))
        assert replay.result == "continued" and replay.fields["invocation"]["fix_round"] == round1
        at += timedelta(minutes=30 + 241)  # the recovery is interrupted too
    finish(gh, REPO, 5, 4, "r4", result="done", reason="handoff", head=H2, settings=settings, env={}, config=CONFIG,
           now=lambda: gh.at)
    assert do_claim(gh, settings, run="r5", at=at).result == "idle"
    assert sorted(gh.prs) == [12] and sorted(gh.branches) == [BRANCH]


def test_894_ac4_above_the_maximum_an_in_review_card_starts_nothing_and_posts_one_resource_blocker(gh, settings):
    handed_off(gh, H4, status="In review", fix=H3)
    for head in (H1, H2, H3, H4):
        gh.review(12, head)
    gate = Gate()
    for run in ("r2", "r3"):
        result = do_claim(gh, settings, run=run, gate=gate)
        assert result.result == "waiting" and result.fields["skipped"][0]["reason"] == "fix-round-max"
    [blocker] = blockers(gh)
    assert "Type: resource" in blocker["body"] and "<!-- hpw:dispatcher action=fix-round-max pr=12 -->" in blocker["body"]
    assert len(claims(gh)) == 1 and gate.calls == []
    assert not any(c.startswith(("set ", "add-label", "remove-label")) for c in gh.calls)


def test_894_unreadable_reviews_of_an_in_review_card_start_nothing(gh, settings, monkeypatch):
    handed_off(gh, status="In review")
    gh.story(6)  # new work that must not start in its place
    monkeypatch.setattr(gh, "pr_reviews", lambda _n: (_ for _ in ()).throw(GatewayError("read reviews", "HTTP 502")))
    gate = Gate()
    result = do_claim(gh, settings, run="r2", gate=gate)
    assert result.result == "unreadable" and gate.calls == [] and gh.writes() == []


def test_894_reviews_are_read_only_for_in_review_codex_cards_with_an_open_linked_pr(gh, settings):
    handed_off(gh, status="In implementation")
    gh.story(7, "In review")  # no linked PR
    gh.story(8, "In review", "type:story", "executor:claude-code-opus")
    gh.add_pr(14, "claude/issue-8-x", H3, body="Closes #8")
    codex_worker.read_queue(gh, lambda: [], BOT, PO)
    assert not any(c.startswith(("reviews ", "list ")) for c in gh.calls)


def test_ac2_a_claude_review_with_blockers_claims_a_fix_round_on_the_same_pr_and_branch(gh, settings):
    handed_off(gh)
    gh.review(12, H1)
    result = do_claim(gh, settings, run="r2", at=T0 + timedelta(minutes=5))
    assert result.result == "claimed"
    call = result.fields["invocation"]
    assert call["command"] == "implement" and call["attempt"] == 2
    assert call["resume"] == {"pr": 12, "branch": BRANCH, "head": H1}
    assert call["fix_round"] == {"round": 1, "max": 3, "pr": 12, "reviewed_head": H1}
    claim_mark = claims(gh)[-1]
    assert claim_mark.fields["fix"] == H1 and claim_mark.fields["pr"] == "12" and claim_mark.fields["branch"] == BRANCH

    # The session pushes a new head on the same branch and PR, records it and ends the attempt with it.
    gh.branches[BRANCH] = H2
    gh.prs[12]["head"]["sha"] = H2
    other = record_progress(gh, REPO, 5, 2, "r2", branch="codex/issue-5-second", head=H2, pr=13, settings=settings,
                            env={}, config=CONFIG, now=lambda: gh.at)
    assert other.result == "refused" and other.fields["reason"] == "fix-round-target"
    pushed = record_progress(gh, REPO, 5, 2, "r2", branch=BRANCH, head=H2, pr=12, settings=settings, env={},
                             config=CONFIG, now=lambda: gh.at)
    done = finish(gh, REPO, 5, 2, "r2", result="done", reason="handoff", head=H2, settings=settings, env={},
                  config=CONFIG, now=lambda: gh.at)
    assert pushed.result == "written" and done.result == "written"
    progress = [m for m in gh.marks(5) if m.action == "progress"][-1]
    end = [m for m in gh.marks(5) if m.action == "end"][-1]
    assert (progress.fields["pr"], progress.fields["branch"], progress.fields["head"]) == ("12", BRANCH, H2)
    assert end.fields["head"] == H2
    assert sorted(gh.prs) == [12] and sorted(gh.branches) == [BRANCH]  # no second PR or branch

    # The new head waits for its own review: nothing starts on it again.
    result = do_claim(gh, settings, run="r3")
    assert result.fields["skipped"] == [{"issue": 5, "reason": "handed-off-on-head"}]


def test_ac2_a_replayed_fix_round_claim_keeps_its_round(gh, settings):
    handed_off(gh)
    gh.review(12, H1)
    do_claim(gh, settings, run="r2")
    result = do_claim(gh, settings, run="r2")
    assert result.result == "continued"
    assert result.fields["invocation"]["fix_round"] == {"round": 1, "max": 3, "pr": 12, "reviewed_head": H1}


@pytest.mark.parametrize(("state", "body", "login", "association", "blocking"), [
    ("COMMENTED", REVIEW_SUMMARY.format(head=H1, blockers="test missing for AC 2", next="implementation"), PO, "OWNER", True),
    ("COMMENTED", REVIEW_SUMMARY.format(head=H1, blockers="none", next="implementation"), PO, "OWNER", False),
    ("COMMENTED", REVIEW_SUMMARY.format(head=H1, blockers="none", next="merge"), PO, "OWNER", False),
    ("APPROVED", "", PO, "OWNER", False),
    ("CHANGES_REQUESTED", "", "chatgpt-codex-connector", "NONE", False),
    ("CHANGES_REQUESTED", "", "stranger", "NONE", False),
    ("CHANGES_REQUESTED", "", "teammate", "COLLABORATOR", True),
    # #955: the dispatcher's own Claude /review account counts, though GitHub shows it as a CONTRIBUTOR.
    ("CHANGES_REQUESTED", "", APP_LOGIN, "CONTRIBUTOR", True),
    ("COMMENTED", REVIEW_SUMMARY.format(head=H1, blockers="test missing for AC 2", next="implementation"), APP_LOGIN,
     "CONTRIBUTOR", True),
    ("COMMENTED", REVIEW_SUMMARY.format(head=H1, blockers="none", next="merge"), APP_LOGIN, "CONTRIBUTOR", False),
    ("APPROVED", "", APP_LOGIN, "CONTRIBUTOR", False),
    ("CHANGES_REQUESTED", "", "contributor", "CONTRIBUTOR", False),
    ("CHANGES_REQUESTED", "", "", "OWNER", False),
])
def test_ac3_only_a_trusted_non_codex_review_with_blockers_starts_a_fix_round(gh, settings, state, body, login,
                                                                               association, blocking):
    handed_off(gh)
    gh.review(12, H1, state, body, login, association)
    result = do_claim(gh, settings, run="r2")
    if blocking:
        assert result.result == "claimed" and result.fields["invocation"]["fix_round"]["round"] == 1
    else:
        assert result.fields["skipped"] == [{"issue": 5, "reason": "handed-off-on-head"}]


def test_955_a_dispatcher_review_with_blockers_on_the_handed_off_head_claims_a_fix_round_from_in_review(gh, settings):
    handed_off(gh, status="In review")
    gh.review(12, H1, login=APP_LOGIN, association="CONTRIBUTOR")
    assert codex_worker.read_queue(gh, lambda: [], BOT, PO) == [{"issue": 5, "status": "In review",
                                                                  "command": "implement"}]  # fmt: skip
    result = do_claim(gh, settings, run="r2")
    assert result.result == "claimed"
    assert result.fields["invocation"]["resume"] == {"pr": 12, "branch": BRANCH, "head": H1}
    assert result.fields["invocation"]["fix_round"] == {"round": 1, "max": 3, "pr": 12, "reviewed_head": H1}


@pytest.mark.parametrize(("env", "blocking"), [
    ({"CODEX_BOOKKEEPING_LOGIN": "hpw-bookkeeper"}, True),
    ({}, False),  # unset: the account is an ordinary CONTRIBUTOR
])
def test_955_the_codex_bookkeeping_login_counts_only_when_it_is_set(gh, settings, env, blocking):
    handed_off(gh)
    gh.review(12, H1, login="hpw-bookkeeper", association="CONTRIBUTOR")
    result = do_claim(gh, settings, run="r2", env=env)
    if blocking:
        assert result.result == "claimed" and result.fields["invocation"]["fix_round"]["round"] == 1
    else:
        assert result.fields["skipped"] == [{"issue": 5, "reason": "handed-off-on-head"}]


def test_ac3_a_fix_round_that_ended_on_the_head_it_was_to_fix_is_not_run_again(gh, settings):
    handed_off(gh, H1, fix=H1)
    gh.review(12, H1)
    result = do_claim(gh, settings, run="r2")
    assert result.fields["skipped"] == [{"issue": 5, "reason": "fix-round-tried-on-head"}] and gh.writes() == []


def test_ac3_rounds_are_counted_per_pr_one_per_reviewed_head(gh, settings):
    handed_off(gh, H3, fix=H2)
    gh.review(12, H1)
    gh.review(12, H1, "COMMENTED", REVIEW_SUMMARY.format(head=H1, blockers="still open", next="implementation"))
    gh.review(12, H2)
    gh.review(12, H3)
    gh.review(13, H4)  # another PR's reviews never count
    result = do_claim(gh, settings, run="r2")
    assert result.result == "claimed" and result.fields["invocation"]["fix_round"]["round"] == 3


def test_ac3_above_the_maximum_the_worker_starts_nothing_and_posts_one_resource_blocker(gh, settings):
    handed_off(gh, H4, fix=H3)
    for head in (H1, H2, H3, H4):
        gh.review(12, head)
    gate = Gate()
    result = do_claim(gh, settings, run="r2", gate=gate)
    assert result.result == "waiting" and gate.calls == []
    assert result.fields["skipped"] == [{"issue": 5, "reason": "fix-round-max", "round": 4, "max": 3,
                                         "evidence": "written"}]
    [blocker] = blockers(gh)
    assert "Type: resource" in blocker["body"] and "PR #12" in blocker["body"]
    assert "<!-- hpw:dispatcher action=fix-round-max pr=12 -->" in blocker["body"]
    assert len(claims(gh)) == 1  # only the first attempt's claim: no session starts

    # A replay, and a later run, post nothing more and still start nothing; the item stays with Codex.
    for run in ("r2", "r3"):
        again = do_claim(gh, settings, run=run, gate=gate)
        assert again.fields["skipped"][0]["reason"] == "fix-round-max" and again.fields["skipped"][0]["evidence"] == "already"
    assert len(blockers(gh)) == 1 and len(claims(gh)) == 1 and gate.calls == []
    assert not any(c.startswith(("set ", "add-label", "remove-label")) for c in gh.calls)


def test_ac3_the_maximum_is_configured_with_codex_fix_round_max():
    assert Config.from_env({}).fix_round_max == 3
    assert Config.from_env({"CODEX_FIX_ROUND_MAX": "4"}).fix_round_max == 4
    with pytest.raises(codex_worker.InvalidConfig, match="CODEX_FIX_ROUND_MAX"):
        Config.from_env({"CODEX_FIX_ROUND_MAX": "0"})


def test_ac3_a_raised_maximum_lets_the_round_start(gh, settings):
    handed_off(gh, H4, fix=H3)
    for head in (H1, H2, H3, H4):
        gh.review(12, head)
    result = claim(gh, REPO, owner="po-laptop", run="r2", eligibility=Gate(), now=lambda: gh.at,
                   config=replace(CONFIG, fix_round_max=4), settings=settings, env={})
    assert result.result == "claimed" and result.fields["invocation"]["fix_round"] == {
        "round": 4, "max": 4, "pr": 12, "reviewed_head": H4}


def test_unreadable_reviews_start_nothing(gh, settings, monkeypatch):
    handed_off(gh)
    monkeypatch.setattr(gh, "pr_reviews", lambda _n: (_ for _ in ()).throw(GatewayError("read reviews", "HTTP 502")))
    result = do_claim(gh, settings, run="r2")
    assert result.result == "unreadable" and gh.writes() == []


def test_fix_round_blocker_names_the_unblock_command_and_not_a_bare_hand_fix():
    from headless_pr_workflow.next_step import GITHUB_REPLY, NextStepError, parse, parse_declaration
    from headless_pr_workflow.review_policy import CODEX_REVIEW_TRIGGER_PHRASE

    body = codex_worker.fix_round_blocker(5, 12, "a" * 40, 3)
    step = parse_declaration(body)[None]

    assert (step.command, step.number, step.where) == ("/unblock", 5, GITHUB_REPLY)
    assert step.then and "CODEX_FIX_ROUND_MAX" in step.then
    assert "fixed by hand" not in body
    assert CODEX_REVIEW_TRIGGER_PHRASE not in body.lower()
    for field in ("Type: resource", "Declared by: codex-worker", "Blocks: #5", "Unblocked when: ", "Owner: ",
                  "State of in-progress work: "):
        assert field in body
    line = next(l for l in body.splitlines() if l.startswith("Next step"))
    for broken in (line.replace("`/unblock`", ""), line.replace("#5", "#"), line.split("; then")[0] + "."):
        with pytest.raises(NextStepError):
            parse(broken)


# ── Feature, Epic and Found under on the fix-round blocker (issue #1110) ─────────────────


def _fix_round_blocker_after_max(gh, settings, monkeypatch, issues):
    handed_off(gh, status="In review")
    for head in (H1, H2, H3, H4):
        gh.review(12, head)
    if issues is not None:
        monkeypatch.setattr(gh, "issue_body", lambda n: issues[n][0], raising=False)
        monkeypatch.setattr(gh, "issue_labels", lambda n: issues[n][1], raising=False)
        monkeypatch.setattr(gh, "issue_native_type", lambda n: "", raising=False)
        monkeypatch.setattr(gh, "issue_title", lambda n: issues[n][2], raising=False)
    do_claim(gh, settings, run="r2", gate=Gate())
    [blocker] = blockers(gh)
    return blocker["body"]


def _lines_after_blocks(body):
    lines = body.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("Blocks:"))
    return lines[start + 1:start + 4]


def test_1110_the_fix_round_blocker_writes_feature_epic_and_found_under_after_blocks():
    body = codex_worker.fix_round_blocker(5, 12, "a" * 40, 3, ("#20 F", "#10 E", "none"))

    assert body.splitlines()[3:7] == ["Blocks: #5", "Feature: #20 F", "Epic: #10 E", "Found under: none"]
    assert _lines_after_blocks(codex_worker.fix_round_blocker(5, 12, "a" * 40, 3)) == [
        "Feature: unknown", "Epic: unknown", "Found under: unknown"]


def test_1110_the_posted_blocker_shows_the_facts_read_and_is_still_a_declaration(gh, settings, monkeypatch):
    from headless_pr_workflow.dispatcher.session_blocker import read_declaration

    issues = {5: ("Parent epic: #10\nFeature group: #20\n", ["type:story"], "S"), 10: ("", ["type:epic"], "Epic ten"),
              20: ("Parent epic: #10\n", ["type:feature"], "Feature twenty")}  # fmt: skip
    body = _fix_round_blocker_after_max(gh, settings, monkeypatch, issues)

    assert _lines_after_blocks(body) == ["Feature: #20 Feature twenty", "Epic: #10 Epic ten", "Found under: none"]
    assert read_declaration(body) == {"type": "resource", "declared_by": "codex-worker"}


def test_1110_a_failed_fact_read_still_posts_the_blocker_with_unknown(gh, settings, monkeypatch):
    def fail(_n):
        raise GatewayError("read issue", "HTTP 502")

    monkeypatch.setattr(gh, "issue_body", fail, raising=False)
    body = _fix_round_blocker_after_max(gh, settings, monkeypatch, None)

    assert _lines_after_blocks(body) == ["Feature: unknown", "Epic: unknown", "Found under: unknown"]
