"""Local Codex worker tests: an interrupted session resumes its pushed work, and unavailable, usage-limit
and unreadable runs all wait (issue #528, AC 4 and AC 5).
"""

from __future__ import annotations

import json
from datetime import timedelta

import pytest

from headless_pr_workflow.dispatcher import codex_worker
from headless_pr_workflow.dispatcher.codex_worker import claim, finish, record_progress, status
from headless_pr_workflow.dispatcher.gateway import GatewayError
from tests.test_codex_worker import (  # noqa: F401
    BRANCH, CONFIG, H1, H2, H3, REPO, T0, Gate, _env, _scheduler, claims, do_claim, gh, interrupted, settings,
)


def test_an_interrupted_session_is_resumed_from_the_current_remote_head(gh, settings):
    interrupted(gh)
    later = T0 + timedelta(hours=5)
    result = do_claim(gh, settings, run="r2", at=later)
    assert result.result == "claimed" and result.fields["attempt"] == 2
    assert result.fields["invocation"]["resume"] == {"pr": 12, "branch": BRANCH, "head": H2}
    [end] = [m for m in gh.marks(5) if m.action == "end"]
    assert end.fields["attempt"] == "1" and end.fields["run"] == "r1" and end.fields["reason"] == "interrupted"
    assert end.fields["by"] == "r2"
    [_, second] = claims(gh)
    assert second.fields["branch"] == BRANCH and second.fields["head"] == H2 and second.fields["pr"] == "12"
    assert gh.branches == {BRANCH: H2} and list(gh.prs) == [12]  # no new branch and no new PR


def test_a_lost_progress_write_still_finds_the_pushed_branch(gh, settings):
    interrupted(gh, progress=False)
    result = do_claim(gh, settings, run="r2", at=T0 + timedelta(hours=5))
    assert result.fields["invocation"]["resume"] == {"pr": 12, "branch": BRANCH, "head": H2}


def test_the_lease_keeps_a_running_session_from_being_resumed_twice(gh, settings):
    interrupted(gh)
    result = do_claim(gh, settings, run="r2", at=T0 + timedelta(hours=3))
    assert result.result == "waiting" and len(claims(gh)) == 1 and gh.writes() == []


def test_the_interrupted_session_cannot_record_progress_after_the_resume(gh, settings):
    interrupted(gh)
    do_claim(gh, settings, run="r2", at=T0 + timedelta(hours=5))
    late = record_progress(gh, REPO, 5, 1, "r1", branch=BRANCH, head=H3, settings=settings, env={}, config=CONFIG)
    assert late.result == "not-owner"


def owner_progress(gh, settings, head=H1, run="r1"):
    return record_progress(gh, REPO, 5, 1, run, branch=BRANCH, head=head, settings=settings, env={}, config=CONFIG,
                           now=lambda: gh.at)


def test_an_owner_record_that_lands_before_the_interruption_keeps_the_attempt(gh, settings):
    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.at = T0 + timedelta(hours=5)
    seen = {}
    # The recovering run read attempt 1 as expired; the owner's progress reaches GitHub before its interruption.
    gh.before_post = lambda: seen.setdefault("progress", owner_progress(gh, settings))
    recovery = do_claim(gh, settings, run="r2", at=gh.at)
    assert seen["progress"].result == "written"
    assert recovery.result == "waiting" and recovery.exit_code == 1 and "invocation" not in recovery.fields
    assert recovery.fields["skipped"] == [{"issue": 5, "reason": "lease-held"}]
    assert [m.fields["run"] for m in claims(gh)] == ["r1"]
    # The owner keeps the attempt: its later records and its end still count, and the item stays held.
    gh.branches[BRANCH] = H2
    assert owner_progress(gh, settings, head=H2).result == "written"
    assert do_claim(gh, settings, run="r3", at=T0 + timedelta(hours=6)).fields["skipped"] == [
        {"issue": 5, "reason": "claimed"}]
    assert finish(gh, REPO, 5, 1, "r1", result="done", reason="handoff", head=H2, settings=settings, env={},
                  config=CONFIG, now=lambda: gh.at).result == "written"


@pytest.mark.parametrize("operation", ["progress", "finish"])
def test_an_owner_record_that_lands_after_the_interruption_reports_not_owner(gh, settings, operation):
    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.at = T0 + timedelta(hours=5)
    seen = {}
    # The owner read its attempt as open; another run's interruption and new claim reach GitHub first.
    gh.before_post = lambda: seen.setdefault("recovery", do_claim(gh, settings, run="r2", at=gh.at))
    if operation == "progress":
        late = owner_progress(gh, settings)
    else:
        late = finish(gh, REPO, 5, 1, "r1", result="done", reason="handoff", head=H1, settings=settings, env={},
                      config=CONFIG, now=lambda: gh.at)
    assert seen["recovery"].result == "claimed" and seen["recovery"].fields["attempt"] == 2
    assert late.result == "not-owner" and late.exit_code == 1 and "stop the session" in late.error


@pytest.mark.parametrize("operation", ["progress", "finish"])
def test_a_record_whose_read_back_fails_is_unreadable_not_written(gh, settings, monkeypatch, operation):
    gh.story(5)
    do_claim(gh, settings, run="r1")
    real, reads = codex_worker._owned, []

    def owned(*args, **kwargs):
        reads.append(1)
        if len(reads) > 1:
            raise GatewayError("read comments on #5", "HTTP 502")
        return real(*args, **kwargs)

    monkeypatch.setattr(codex_worker, "_owned", owned)
    if operation == "progress":
        result = owner_progress(gh, settings)
    else:
        result = finish(gh, REPO, 5, 1, "r1", result="done", reason="handoff", head=H1, settings=settings, env={},
                        config=CONFIG, now=lambda: gh.at)
    assert result.result == "unreadable" and result.exit_code == 3 and len(reads) == 2


@pytest.mark.parametrize("end, reason", [
    (dict(result="wait", reason="usage-limit", until="2026-11-13T22:00:00Z"), "retry-later"),
    (dict(result="done", reason="handoff", head=H1), "handed-off-on-head"),
])
def test_an_owner_end_that_lands_before_the_interruption_is_honoured(gh, settings, end, reason):
    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.branches[BRANCH] = H1
    gh.at = T0 + timedelta(hours=5)
    seen = {}
    # The recovering run read attempt 1 as expired; the owner's own end reaches GitHub before its interruption.
    gh.before_post = lambda: seen.setdefault("end", finish(gh, REPO, 5, 1, "r1", settings=settings, env={},
                                                            config=CONFIG, now=lambda: gh.at, **end))
    recovery = do_claim(gh, settings, run="r2", at=gh.at)
    assert seen["end"].result == "written"
    assert recovery.result == "waiting" and "invocation" not in recovery.fields
    assert recovery.fields["skipped"][0]["reason"] == reason
    assert [m.fields["run"] for m in claims(gh)] == ["r1"]


def test_another_runs_recovery_that_lands_first_holds_the_item(gh, settings):
    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.at = T0 + timedelta(hours=5)
    seen = {}
    gh.before_post = lambda: seen.setdefault("b", do_claim(gh, settings, run="r2", at=gh.at))
    late = do_claim(gh, settings, run="r3", at=gh.at)
    assert seen["b"].result == "claimed" and seen["b"].fields["attempt"] == 2
    assert late.result == "waiting" and late.fields["skipped"] == [{"issue": 5, "reason": "claimed"}]
    assert [(m.fields["attempt"], m.fields["run"]) for m in claims(gh)] == [("1", "r1"), ("2", "r2")]


# Every pair of writes that can race on one expired attempt: the outer operation reads first, the inner one lands
# between that read and the outer write. Whatever the order, at most one run may believe it holds a live attempt,
# and that run is the one GitHub shows; an owner's end that reports written is the end that counts.
RACE_OPS = {
    "recover-r2": lambda gh, s: do_claim(gh, s, run="r2", at=gh.at),
    "recover-r3": lambda gh, s: do_claim(gh, s, run="r3", at=gh.at),
    "replay-r1": lambda gh, s: do_claim(gh, s, run="r1", at=gh.at),
    "progress": lambda gh, s: owner_progress(gh, s),
    "finish-wait": lambda gh, s: finish(gh, REPO, 5, 1, "r1", result="wait", reason="usage-limit",
                                        until="2026-11-14T03:00:00Z", settings=s, env={}, config=CONFIG,
                                        now=lambda: gh.at),
    "finish-done": lambda gh, s: finish(gh, REPO, 5, 1, "r1", result="done", reason="handoff", head=H1, settings=s,
                                        env={}, config=CONFIG, now=lambda: gh.at),
}
OWNER_OPS = ("progress", "finish", "replay")
RACES = [(outer, inner) for outer in RACE_OPS for inner in RACE_OPS
         if outer != inner and not (outer.startswith(OWNER_OPS) and inner.startswith(OWNER_OPS))]


@pytest.mark.parametrize("outer, inner", RACES)
def test_every_write_order_on_an_expired_attempt_leaves_one_owner(gh, settings, outer, inner):
    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.branches[BRANCH] = H1
    gh.at = T0 + timedelta(hours=5)
    results = {}
    gh.before_post = lambda: results.setdefault(inner, RACE_OPS[inner](gh, settings))
    results[outer] = RACE_OPS[outer](gh, settings)
    final = codex_worker.derive_state(5, gh.marks(5), now=gh.at, config=CONFIG)
    live = {"r1"} if any(results.get(op) and results[op].result == "written" for op in ("progress",)) else set()
    live |= {r.fields["run"] for op, r in results.items()
             if op.startswith(("recover", "replay")) and r.result in ("claimed", "continued")}
    assert len(live) <= 1, results
    if live:
        assert final.attempt.run == live.pop() and final.attempt.end is None
    for op in ("finish-wait", "finish-done"):
        if op in results and results[op].result == "written":
            ended = [a for a in [final.attempt] if a and a.number == 1]
            counted = ended[0].end if ended else None
            assert counted is not None and not counted.get("by"), results


def test_a_replay_whose_own_session_renewed_the_lease_recovers_after_a_later_expiry(gh, settings):
    gh.story(5)
    do_claim(gh, settings)
    gh.at = T0 + timedelta(hours=5)
    gh.before_post = lambda: owner_progress(gh, settings, run="run-a")
    replay = do_claim(gh, settings, at=gh.at)
    assert replay.result == "waiting" and replay.fields["skipped"] == [{"issue": 5, "reason": "lease-held"}]
    assert len(claims(gh)) == 1
    # The voided interruption does not block a valid one by the same run once the lease runs out again.
    gh.branches[BRANCH] = H1
    later = do_claim(gh, settings, at=T0 + timedelta(hours=10))
    assert later.result == "claimed" and later.fields["attempt"] == 2
    assert [(m.fields["attempt"], m.fields["by"]) for m in gh.marks(5) if m.action == "end"] == [
        ("1", "run-a"), ("1", "run-a")]


def test_an_interruption_recorded_within_the_lease_by_github_time_does_not_end_the_attempt(gh, settings):
    # A computer clock ahead of GitHub's reads the lease as expired; GitHub's timestamps decide.
    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.at = T0 + timedelta(hours=1)
    result = claim(gh, REPO, owner="pc", run="r2", eligibility=Gate(), now=lambda: T0 + timedelta(hours=5),
                   config=CONFIG, settings=settings, env={})
    assert result.result == "waiting" and result.fields["skipped"] == [{"issue": 5, "reason": "lease-held"}]
    assert owner_progress(gh, settings).result == "written"


@pytest.mark.parametrize("change, reason", [
    (lambda gh: gh.ancestors.clear(), "head-diverged"),
    (lambda gh: gh.branches.clear(), "branch-missing"),
    (lambda gh: gh.prs[12].update(state="closed"), "pr-closed"),
    (lambda gh: gh.prs[12]["head"].update(ref="codex/issue-5-other"), "pr-branch-mismatch"),
    (lambda gh: gh.add_pr(40, "claude/issue-5-x", H3, body="Closes #5"), "foreign-pr"),
])
def test_resume_facts_that_do_not_match_github_start_nothing(gh, settings, change, reason):
    interrupted(gh)
    change(gh)
    result = do_claim(gh, settings, run="r2", at=T0 + timedelta(hours=5))
    assert result.result == "waiting" and result.fields["skipped"][0]["reason"] == reason
    assert len(claims(gh)) == 1
    assert [m.fields["reason"] for m in gh.marks(5) if m.action == "wait"] == [reason]


def test_two_pushed_branches_without_a_record_are_ambiguous(gh, settings):
    gh.story(5, "In implementation")
    gh.branches = {BRANCH: H1, "codex/issue-5-second-try": H2}
    result = do_claim(gh, settings)
    assert result.fields["skipped"][0]["reason"] == "ambiguous-branch" and claims(gh) == []


def test_a_handed_off_head_is_not_started_again(gh, settings):
    interrupted(gh)
    gh.comments[5] = []
    gh.add(5, codex_worker.dispatcher_marker(
        f"action=codex-claim issue=5 attempt=1 owner=po-laptop run=r1 command=implement pr=12 branch={BRANCH} head={H2}"))
    gh.add(5, codex_worker.dispatcher_marker(
        f"action=codex-end issue=5 attempt=1 run=r1 result=done reason=handoff head={H2}"))
    result = do_claim(gh, settings, run="r2")
    assert result.fields["skipped"] == [{"issue": 5, "reason": "handed-off-on-head"}] and len(claims(gh)) == 1


# ── AC 5: unavailable, usage limit and unreadable all wait ────────────────────


def test_a_usage_limit_waits_and_a_later_run_resumes_the_work(gh, settings):
    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.branches[BRANCH] = H1
    record_progress(gh, REPO, 5, 1, "r1", branch=BRANCH, head=H1, settings=settings, env={}, config=CONFIG,
                    now=lambda: gh.at)
    stopped = finish(gh, REPO, 5, 1, "r1", result="wait", reason="usage-limit", until="2026-11-13T15:00:00Z",
                     settings=settings, env={}, config=CONFIG, now=lambda: gh.at)
    assert stopped.result == "written"
    early = do_claim(gh, settings, run="r2", at=T0 + timedelta(hours=2))
    assert early.result == "waiting" and early.fields["skipped"][0]["reason"] == "retry-later"
    assert early.fields["skipped"][0]["not_before"] == "2026-11-13T15:00:00Z" and len(claims(gh)) == 1
    later = do_claim(gh, settings, run="r3", at=T0 + timedelta(hours=6))
    assert later.result == "claimed" and later.fields["attempt"] == 2
    assert later.fields["invocation"]["resume"] == {"pr": None, "branch": BRANCH, "head": H1}


def test_a_wait_without_until_retries_after_the_retry_interval(gh, settings):
    gh.story(5)
    do_claim(gh, settings, run="r1")
    finish(gh, REPO, 5, 1, "r1", result="wait", reason="unavailable", settings=settings, env={}, config=CONFIG)
    assert do_claim(gh, settings, run="r2", at=T0 + timedelta(minutes=59)).result == "waiting"
    assert do_claim(gh, settings, run="r3", at=T0 + timedelta(minutes=61)).result == "claimed"


@pytest.mark.parametrize("answer, reason", [
    ((False, "reserve"), "reserve"),
    ((False, "eligibility-unconfigured"), "eligibility-unconfigured"),
])
def test_an_ineligible_run_waits_with_evidence_once_and_starts_nothing(gh, settings, answer, reason):
    gh.story(5)
    gh.story(6)
    gate = Gate(answer)
    first = do_claim(gh, settings, gate=gate)
    second = do_claim(gh, settings, gate=gate, run="run-b")
    assert first.result == second.result == "waiting" and first.exit_code == 1
    assert gate.calls == [(REPO, 5, "implement"), (REPO, 5, "implement")]  # the reserve is shared: #6 is not tried
    assert claims(gh) == [] and [m.fields["reason"] for m in gh.marks(5) if m.action == "wait"] == [reason]


@pytest.mark.parametrize("fail", ["board", "comments", "login"])
def test_unreadable_github_starts_nothing_and_writes_nothing(gh, settings, fail, monkeypatch):
    gh.story(5)
    if fail == "board":
        gh.board_failures = 1
    elif fail == "comments":
        gh.list_failures = 1
    else:
        monkeypatch.setattr(gh, "viewer_login", lambda: (_ for _ in ()).throw(GatewayError("resolve dispatcher login", "HTTP 401")))
    result = do_claim(gh, settings)
    assert result.result == "unreadable" and result.exit_code == 3 and gh.writes() == []


@pytest.mark.parametrize("name", ["OPENAI_API_KEY", "CODEX_API_KEY"])
def test_an_api_key_in_the_environment_refuses_before_any_github_call(gh, settings, name):
    gh.story(5)
    result = do_claim(gh, settings, env={name: "sk-test"})
    assert result.result == "refused" and result.fields["reason"] == "api-key-set" and gh.calls == []
    assert "sk-test" not in json.dumps(result.to_dict())


def test_a_session_that_never_came_back_is_recorded_as_interrupted_by_the_next_run(gh, settings):
    # The computer or the app was off: no run wrote anything until the lease ran out.
    gh.story(5)
    do_claim(gh, settings, run="r1")
    later = do_claim(gh, settings, run="r2", gate=Gate((False, "reserve")), at=T0 + timedelta(hours=5))
    assert later.result == "waiting"
    reasons = [(m.action, m.fields.get("reason")) for m in gh.marks(5) if m.action in ("end", "wait")]
    assert reasons == [("end", "interrupted"), ("wait", "reserve")]


def test_status_reads_the_queue_and_each_claim_from_github(gh, settings):
    interrupted(gh)
    gh.story(6)
    result = status(gh, REPO, now=lambda: T0 + timedelta(hours=1), config=CONFIG, env={})
    assert result.result == "read" and gh.writes() == []
    by_issue = {item["issue"]: item for item in result.fields["items"]}
    assert by_issue[5]["state"] == "held" and by_issue[5]["run"] == "r1"
    assert by_issue[5]["recorded"] == {"pr": "12", "branch": BRANCH, "head": H1}
    assert by_issue[6]["state"] == "free" and by_issue[6]["attempt"] is None
