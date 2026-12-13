"""Local Codex worker: ``hpw dispatcher codex-worker`` and ``scripts/codex-worker.sh`` (issue #528).

Every path runs against an in-memory GitHub (the Block 1 fake plus the board, branches and pull
requests) and a fake eligibility hook: no network, no real ``gh`` or ``codex``.
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from headless_pr_workflow.dispatcher import cli, codex_worker
from headless_pr_workflow.dispatcher.codex_worker import Config, claim, finish, parse_marks, record_progress, status
from headless_pr_workflow.dispatcher.gateway import BoardCard, BoardSnapshot, GatewayError
from headless_pr_workflow.dispatcher.marker import decide_merge_owner, merge_owner_evidence, merge_owner_marker
from headless_pr_workflow.dispatcher.write import Settings

from tests.script_tools import find_bash, host_env, requires
from tests.test_dispatcher_write_block import BOT, PO, FakeGateway

REPO_ROOT = Path(__file__).resolve().parents[1]
REPO = "o/r"
T0 = datetime(2026, 11, 13, 10, 0, tzinfo=timezone.utc)
H1 = "1" * 40
H2 = "2" * 40
H3 = "3" * 40
BRANCH = "codex/issue-5-local-worker"
CONFIG = Config(lease=timedelta(minutes=240), retry=timedelta(minutes=60))


class WorkerGitHub(FakeGateway):
    """The Block 1 fake plus what the worker reads. ``at`` is the time a new comment gets."""

    def __init__(self) -> None:
        super().__init__()
        self.at = T0
        self.cards: list[BoardCard] = []
        self.branches: dict[str, str] = {}
        self.prs: dict[int, dict] = {}
        self.ancestors: set[tuple[str, str]] = set()
        self.reviews: dict[int, list[dict]] = {}
        self.board_failures = 0
        self.on_post = None  # called after a comment is stored, e.g. to let a second run interleave
        self.before_post = None  # called before a comment is stored
        self.runs: dict[str, dict] = {}  # head sha -> check-runs document; unset: no check runs
        self.runs_fail = False

    def add(self, number: int, body: str, login: str = BOT) -> None:
        self.clock += 1
        self.comments.setdefault(number, []).append({
            "id": 1000 + self.clock, "user": {"login": login}, "body": body,
            "created_at": self.at.strftime("%Y-%m-%dT%H:%M:%SZ"), "html_url": f"https://x/{number}#c{self.clock}",
        })

    def post_comment(self, number: int, body: str) -> dict:
        hook, self.before_post = self.before_post, None
        if hook:
            hook()
        try:
            return super().post_comment(number, body)
        finally:
            hook, self.on_post = self.on_post, None
            if hook:
                hook()

    def story(self, number: int, status: str = "Ready to implement", *labels: str, state: str = "open") -> None:
        self.cards.append(BoardCard(item_id=f"I{number}", number=number, state=state, status=status,
                                    labels=labels or ("type:story", "executor:codex")))

    def list_board_items(self) -> BoardSnapshot:
        self.calls.append("board-items")
        if self.board_failures:
            self.board_failures -= 1
            raise GatewayError("read board items", "HTTP 502")
        return BoardSnapshot(options=dict(self.options), cards=list(self.cards))

    def matching_branches(self, prefix: str) -> dict[str, str]:
        self.calls.append(f"branches {prefix}")
        return {name: sha for name, sha in self.branches.items() if name.startswith(prefix)}

    def list_open_issues(self) -> list[dict]:
        self.calls.append("open-issues")
        return [{"number": c.number, "title": "", "labels": [{"name": label} for label in c.labels]}
                for c in self.cards if c.number is not None and c.state == "open"]  # fmt: skip

    def list_open_prs(self) -> list[dict]:
        self.calls.append("open-prs")
        return [pr for pr in self.prs.values() if pr["state"] == "open"]

    def pull_request(self, number: int) -> dict:
        self.calls.append(f"pr {number}")
        if number not in self.prs:
            raise GatewayError(f"read PR #{number}", "HTTP 404: Not Found", not_found=True)
        return self.prs[number]

    def check_runs(self, sha: str) -> dict:
        self.calls.append(f"check-runs {sha[:7]}")
        if self.runs_fail:
            raise GatewayError(f"read check runs of {sha[:7]}", "HTTP 502")
        return self.runs.get(sha, {"check_runs": []})

    def pr_reviews(self, number: int) -> list[dict]:
        self.calls.append(f"reviews {number}")
        return list(self.reviews.get(number, []))

    def review(self, pr: int, head: str, state: str = "CHANGES_REQUESTED", body: str = "", login: str = PO,
               association: str = "OWNER") -> None:
        self.reviews.setdefault(pr, []).append({"user": {"login": login}, "commit_id": head, "state": state,
                                                "body": body, "author_association": association})

    def add_pr(self, number: int, branch: str, head: str, body: str = "", state: str = "open") -> None:
        self.prs[number] = {"number": number, "state": state, "body": body, "head": {"ref": branch, "sha": head}}

    def compare_commits(self, base: str, head: str) -> str:
        self.calls.append(f"compare {base[:7]} {head[:7]}")
        if head.lower().startswith(base.lower()):
            return "identical"  # GitHub's answer for the same commit, also when one SHA is abbreviated
        return "ahead" if (base, head) in self.ancestors else "diverged"

    def writes(self) -> list[str]:
        return [c for c in self.calls if c.startswith(("post ", "set ", "add-label", "remove-label", "create-label"))]

    def marks(self, number: int) -> list:
        return parse_marks([c for c in self.comments.get(number, []) if c["user"]["login"] == BOT])


@pytest.fixture
def gh() -> WorkerGitHub:
    return WorkerGitHub()


@pytest.fixture
def settings() -> Settings:
    return Settings(retry_delay=0, evidence_retry_max=3, po_login=PO, sleep=lambda _s: None)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for name in ("CODEX_BOOKKEEPING_LOGIN", "DISPATCHER_LOGIN", "OPENAI_API_KEY", "CODEX_API_KEY", "CODEX_WORKER_ID",
                 "CODEX_WORKER_RUN_ID", "CODEX_WORKER_ELIGIBILITY_COMMAND", "CODEX_WORKER_LEASE_MINUTES",
                 "CODEX_WORKER_RETRY_MINUTES", "CODEX_FIX_ROUND_MAX", "WIP_LIMIT_IMPLEMENTATION", "READY_BUFFER_MIN",
                 "READY_BUFFER_MAX"):
        monkeypatch.delenv(name, raising=False)


def scheduler_answer(gateway: WorkerGitHub):
    """The scheduler's new work for these cards (``scheduler.codex_queue``, #712): each open executable
    ``executor:codex`` story whose card shows Ready to implement or In implementation stands for a ready story, by
    number. The scheduler's own order is tested in ``test_dispatcher_parity_new_work.py``; these tests decide only
    what the worker does with its answer."""

    return lambda: [{"kind": "implement", "issue": card.number} for card in sorted(gateway.cards, key=lambda c: c.number)
                    if card.status in ("Ready to implement", "In implementation")
                    and codex_worker._codex_card(card)]  # fmt: skip


@pytest.fixture(autouse=True)
def _scheduler(monkeypatch):
    monkeypatch.setattr(codex_worker, "scheduler_new_work", lambda gateway, repo, env: scheduler_answer(gateway))


class Gate:
    """The #524 eligibility hook, recorded."""

    def __init__(self, answer: tuple[bool, str] = (True, "eligible")) -> None:
        self.answer = answer
        self.calls: list[tuple[str, int, str]] = []

    def __call__(self, repo: str, issue: int, command: str) -> tuple[bool, str]:
        self.calls.append((repo, issue, command))
        return self.answer


def do_claim(gh, settings, *, run="run-a", owner="po-laptop", gate=None, at=None, env=None):
    if at is not None:
        gh.at = at  # GitHub stamps the run's comments at the run's time
    return claim(gh, REPO, owner=owner, run=run, eligibility=gate or Gate(), now=lambda: gh.at,
                 config=CONFIG, settings=settings, env=env or {})


def claims(gh, number=5):
    return [m for m in gh.marks(number) if m.action == "claim"]


# ── AC 1: one scheduled run selects one eligible item and starts one session ──


def test_a_run_claims_the_first_eligible_codex_item_and_prints_its_invocation(gh, settings):
    gh.story(3, "Ready to implement", "type:story", "executor:claude-code-opus")
    gh.story(4, "In review")
    gh.story(6, "Ready to implement", "type:epic", "executor:codex")
    gh.story(7, "Ready to implement", "type:story", "executor:codex", "executor:claude-code-opus")
    gh.story(8, "Ready to implement", state="closed")
    gh.story(9, "Ready to implement", "type:story", "executor:codex", "prio:P2")
    gh.story(5, "Ready to implement", "type:story", "executor:codex", "prio:P1")
    gate = Gate()
    result = do_claim(gh, settings, gate=gate)
    assert result.result == "claimed" and result.exit_code == 0
    call = result.fields["invocation"]
    assert call["issue"] == 5 and call["attempt"] == 1 and call["command"] == "implement" and call["run"] == "run-a"
    assert call["command_file"] == ".claude/commands/implement.md" and call["branch_prefix"] == "codex/issue-5-"
    assert call["resume"] is None and "progress" in call["progress"] and "finish" in call["finish"]
    assert gate.calls == [(REPO, 5, "implement")]
    assert gh.writes() == ["post 5"]
    [mark] = claims(gh)
    assert mark.fields == {"issue": "5", "attempt": "1", "owner": "po-laptop", "run": "run-a", "command": "implement",
                           "pr": "-", "branch": "-", "head": "-"}


def test_work_in_implementation_is_resumed_before_new_work(gh, settings):
    gh.story(2, "Ready to implement", "type:story", "executor:codex", "prio:P0")
    gh.story(5, "In implementation")
    gh.add_pr(12, BRANCH, H1, body="Closes #5")  # the draft PR is the work in flight; the card alone is not
    assert do_claim(gh, settings).fields["issue"] == 5


def test_712_a_card_in_implementation_without_work_in_flight_is_new_work_in_the_schedulers_order(gh, settings):
    # next_new_work_selection / board-in-implementation-first (#712): no claim and no PR, so the scheduler orders it.
    gh.story(2, "Ready to implement", "type:story", "executor:codex", "prio:P0")
    gh.story(5, "In implementation")
    assert do_claim(gh, settings).fields["issue"] == 2


def test_nothing_queued_is_idle_and_writes_nothing(gh, settings):
    gh.story(4, "In review")
    result = do_claim(gh, settings)
    assert result.result == "idle" and result.exit_code == 1 and gh.writes() == []


def test_the_worker_never_writes_a_board_status_or_a_label(gh, settings):
    gh.story(5)
    do_claim(gh, settings)
    do_claim(gh, settings, run="run-b")
    assert all(c.startswith("post ") for c in gh.writes())


# ── AC 2: concurrent runs and replays give one owner ──────────────────────────


def test_two_concurrent_runs_on_one_item_give_one_owner(gh, settings):
    gh.story(5)
    seen = {}
    # Both runs read the item as free; run B posts and reads back before run A's claim is stored.
    gh.before_post = lambda: seen.setdefault("b", do_claim(gh, settings, run="run-b"))
    a = do_claim(gh, settings, run="run-a")
    b = seen["b"]
    assert (b.result, a.result) == ("claimed", "lost") and a.exit_code == 1 and "invocation" not in a.fields
    assert [m.fields["run"] for m in claims(gh)] == ["run-b", "run-a"]
    # A replay of either run gives the same answer.
    assert do_claim(gh, settings, run="run-a").result == "lost"
    assert do_claim(gh, settings, run="run-b").result == "continued"
    assert len(claims(gh)) == 2


def other_claim(run: str = "run-z", attempt: int = 1) -> str:
    return codex_worker.dispatcher_marker(
        f"action=codex-claim issue=5 attempt={attempt} owner=other-pc run={run} command=implement pr=- branch=- head=-")


def test_a_claim_that_lands_after_another_runs_claim_loses(gh, settings):
    gh.story(5)
    # The other computer's claim reaches GitHub after this run read the issue but before its own claim.
    gh.before_post = lambda: gh.add(5, other_claim())
    result = do_claim(gh, settings)
    assert result.result == "lost" and result.exit_code == 1 and "invocation" not in result.fields
    assert [m.fields["run"] for m in claims(gh)] == ["run-z", "run-a"]


def test_an_item_another_run_holds_is_skipped_without_a_write(gh, settings):
    gh.story(5)
    gh.add(5, other_claim())
    result = do_claim(gh, settings)
    assert result.result == "waiting" and result.fields["skipped"] == [{"issue": 5, "reason": "claimed"}]
    assert gh.writes() == []


def renewals(gh, number=5):
    return [m for m in gh.marks(number) if m.action == "renew"]


def test_a_replay_of_the_same_run_continues_and_only_renews_its_claim(gh, settings):
    gh.story(5)
    first = do_claim(gh, settings)
    posts = len(gh.posts())
    again = do_claim(gh, settings)
    assert again.result == "continued" and again.exit_code == 0 and len(gh.posts()) == posts + 1
    assert again.fields["invocation"]["attempt"] == first.fields["invocation"]["attempt"] == 1
    assert len(claims(gh)) == 1
    assert [m.fields for m in renewals(gh)] == [{"issue": "5", "attempt": "1", "run": "run-a"}]


def test_a_replay_whose_lease_runs_out_during_its_checks_starts_nothing_when_another_run_took_over(gh, settings):
    gh.story(5)
    do_claim(gh, settings)
    seen = {}

    def slow_gate(repo, issue, command):
        # The lease was valid when the replay read it; it runs out while the hook answers, and another run recovers.
        gh.at = T0 + timedelta(hours=4, minutes=1)
        seen["b"] = do_claim(gh, settings, run="run-b", at=gh.at)
        return True, "eligible"

    gh.at = T0 + timedelta(hours=3, minutes=59)
    replay = claim(gh, REPO, owner="po-laptop", run="run-a", eligibility=slow_gate, now=lambda: gh.at, config=CONFIG,
                   settings=settings, env={})
    assert seen["b"].result == "claimed" and seen["b"].fields["attempt"] == 2
    assert replay.result == "lost" and replay.exit_code == 1 and "invocation" not in replay.fields


def test_a_replay_renewal_that_lands_before_another_runs_recovery_keeps_the_attempt(gh, settings):
    gh.story(5)
    do_claim(gh, settings)
    gh.at = T0 + timedelta(hours=4, minutes=1)
    seen = {}
    # The replay's renewal reaches GitHub first; the other run then reads a fresh lease and starts nothing.
    gh.on_post = lambda: seen.setdefault("b", do_claim(gh, settings, run="run-b", at=gh.at))
    replay = claim(gh, REPO, owner="po-laptop", run="run-a", eligibility=Gate(), now=lambda: T0 + timedelta(hours=3),
                   config=CONFIG, settings=settings, env={})
    assert replay.result == "continued" and replay.fields["invocation"]["attempt"] == 1
    assert seen["b"].result == "waiting" and seen["b"].fields["skipped"] == [{"issue": 5, "reason": "claimed"}]
    assert len(claims(gh)) == 1


@pytest.mark.parametrize("answer, reason", [
    ((False, "reserve"), "reserve"),
    ((False, "eligibility-unreadable"), "eligibility-unreadable"),
])
def test_a_replay_asks_the_eligibility_hook_again_and_keeps_the_claim_on_refusal(gh, settings, answer, reason):
    gh.story(5)
    do_claim(gh, settings)
    gate = Gate(answer)
    again = do_claim(gh, settings, gate=gate)
    assert gate.calls == [(REPO, 5, "implement")]
    assert again.result == "waiting" and again.exit_code == 1 and "invocation" not in again.fields
    assert again.fields["attempt"] == 1 and again.fields["skipped"][0]["reason"] == reason
    assert [(m.fields["attempt"], m.fields["reason"]) for m in gh.marks(5) if m.action == "wait"] == [("1", reason)]
    assert len(claims(gh)) == 1 and not [m for m in gh.marks(5) if m.action == "end"]
    # The claim is kept: once the hook answers eligible, the same replay continues the same attempt.
    assert do_claim(gh, settings, gate=gate).result == "waiting"
    assert len([m for m in gh.marks(5) if m.action == "wait"]) == 1
    later = do_claim(gh, settings)
    assert later.result == "continued" and later.fields["invocation"]["attempt"] == 1


def test_a_replay_resumes_the_branch_its_session_pushed_before_recording_progress(gh, settings):
    gh.story(5)
    do_claim(gh, settings)
    posts = len(gh.posts())
    gh.branches[BRANCH] = H1
    gh.add_pr(12, BRANCH, H1, body="Closes #5")
    again = do_claim(gh, settings)
    assert again.result == "continued" and again.fields["invocation"]["attempt"] == 1
    assert again.fields["invocation"]["resume"] == {"pr": 12, "branch": BRANCH, "head": H1}
    assert len(gh.posts()) == posts + 1 and len(renewals(gh)) == 1 and list(gh.prs) == [12]


def test_a_replay_resumes_from_the_current_remote_head_not_the_recorded_one(gh, settings):
    gh.story(5)
    do_claim(gh, settings)
    gh.branches[BRANCH] = H1
    gh.add_pr(12, BRANCH, H1, body="Closes #5")
    record_progress(gh, REPO, 5, 1, "run-a", branch=BRANCH, head=H1, pr=12, settings=settings, env={}, config=CONFIG,
                    now=lambda: gh.at)
    gh.branches[BRANCH] = H2
    gh.ancestors.add((H1, H2))
    again = do_claim(gh, settings)
    assert again.result == "continued" and again.fields["invocation"]["resume"] == {"pr": 12, "branch": BRANCH, "head": H2}


@pytest.mark.parametrize("change, reason", [
    (lambda gh: gh.ancestors.clear(), "head-diverged"),
    (lambda gh: gh.branches.clear(), "branch-missing"),
    (lambda gh: gh.prs[12].update(state="closed"), "pr-closed"),
    (lambda gh: gh.prs.clear(), "pr-missing"),
    (lambda gh: gh.add_pr(40, "claude/issue-5-x", H3, body="Closes #5"), "foreign-pr"),
])
def test_a_replay_on_resume_facts_that_no_longer_hold_starts_nothing_and_keeps_the_claim(gh, settings, change, reason):
    gh.story(5)
    do_claim(gh, settings)
    gh.branches[BRANCH] = H1
    gh.add_pr(12, BRANCH, H1, body="Closes #5")
    record_progress(gh, REPO, 5, 1, "run-a", branch=BRANCH, head=H1, pr=12, settings=settings, env={}, config=CONFIG,
                    now=lambda: gh.at)
    gh.branches[BRANCH] = H2
    gh.ancestors.add((H1, H2))
    change(gh)
    gate = Gate()
    again = do_claim(gh, settings, gate=gate)
    assert again.result == "waiting" and again.exit_code == 1 and "invocation" not in again.fields
    assert again.fields["attempt"] == 1 and again.fields["skipped"][0]["reason"] == reason and gate.calls == []
    assert [(m.fields["attempt"], m.fields["reason"]) for m in gh.marks(5) if m.action == "wait"] == [("1", reason)]
    assert len(claims(gh)) == 1 and not [m for m in gh.marks(5) if m.action == "end"]


def test_a_replay_that_cannot_read_the_remote_branches_is_unreadable(gh, settings, monkeypatch):
    gh.story(5)
    do_claim(gh, settings)
    posts = len(gh.posts())

    def broken(prefix):
        raise GatewayError("list branches", "HTTP 502")

    monkeypatch.setattr(gh, "matching_branches", broken)
    gate = Gate()
    again = do_claim(gh, settings, gate=gate)
    assert again.result == "unreadable" and again.exit_code == 3 and "invocation" not in again.fields
    assert gate.calls == [] and len(gh.posts()) == posts


def test_a_retry_after_a_lost_claim_response_asks_the_eligibility_hook_again(gh, settings):
    gh.story(5)
    gh.post_modes = ["lost"]

    def github_goes_away():
        gh.list_failures = 50

    gh.on_post = github_goes_away
    do_claim(gh, settings)
    gh.list_failures = 0
    gate = Gate((False, "eligibility-unreadable"))
    retry = do_claim(gh, settings, gate=gate)
    assert gate.calls == [(REPO, 5, "implement")]
    assert retry.result == "waiting" and retry.exit_code == 1 and "invocation" not in retry.fields
    assert len(claims(gh)) == 1


def test_a_new_run_of_the_task_while_the_claim_is_held_starts_nothing(gh, settings):
    gh.story(5)
    do_claim(gh, settings)
    result = do_claim(gh, settings, run="run-b", at=T0 + timedelta(minutes=30))
    assert result.result == "waiting" and result.exit_code == 1 and len(claims(gh)) == 1


def test_a_replay_of_a_run_that_lost_its_attempt_reports_lost(gh, settings):
    gh.story(5)
    gh.add(5, other_claim("run-z"))
    gh.add(5, other_claim("run-b"))
    result = do_claim(gh, settings, run="run-b")
    assert result.result == "lost" and result.exit_code == 1 and len(gh.posts()) == 0


def test_a_replay_after_the_lease_ran_out_renews_ownership_through_a_new_attempt(gh, settings):
    gh.story(5)
    do_claim(gh, settings)
    gh.at = T0 + timedelta(hours=5)
    replay = do_claim(gh, settings, at=gh.at)
    # The replay does not continue the expired attempt: it records the interruption and wins a new attempt.
    assert replay.result == "claimed" and replay.fields["invocation"]["attempt"] == 2
    assert [(m.fields["attempt"], m.fields["reason"]) for m in gh.marks(5) if m.action == "end"] == [("1", "interrupted")]
    # A new run half an hour later finds the renewed claim held and starts nothing.
    gh.at = T0 + timedelta(hours=5, minutes=30)
    later = do_claim(gh, settings, run="run-b", at=gh.at)
    assert later.result == "waiting" and later.fields["skipped"] == [{"issue": 5, "reason": "claimed"}]
    assert [m.fields["run"] for m in claims(gh)] == ["run-a", "run-a"]
    again = do_claim(gh, settings, at=gh.at)
    assert again.result == "continued" and again.fields["invocation"]["attempt"] == 2


def test_a_replay_after_the_lease_ran_out_asks_the_eligibility_hook_before_a_new_attempt(gh, settings):
    gh.story(5)
    do_claim(gh, settings)
    gh.at = T0 + timedelta(hours=5)
    gate = Gate((False, "reserve"))
    replay = do_claim(gh, settings, gate=gate, at=gh.at)
    assert replay.result == "waiting" and "invocation" not in replay.fields and gate.calls == [(REPO, 5, "implement")]
    assert len(claims(gh)) == 1


def test_a_replay_after_another_run_recovered_the_expired_attempt_reports_lost(gh, settings):
    gh.story(5)
    do_claim(gh, settings)
    gh.at = T0 + timedelta(hours=5)
    assert do_claim(gh, settings, run="run-b", at=gh.at).result == "claimed"
    replay = do_claim(gh, settings, at=gh.at)
    assert replay.result == "lost" and "invocation" not in replay.fields and len(claims(gh)) == 2


def test_a_replay_and_a_new_run_recovering_one_expired_attempt_give_one_owner(gh, settings):
    gh.story(5)
    do_claim(gh, settings)
    gh.at = T0 + timedelta(hours=5)
    seen = {}
    # Both read attempt 1 as expired; the new run recovers it before the replay's first write is stored.
    gh.before_post = lambda: seen.setdefault("b", do_claim(gh, settings, run="run-b", at=gh.at))
    replay = do_claim(gh, settings, at=gh.at)
    assert (seen["b"].result, replay.result) == ("claimed", "lost") and "invocation" not in replay.fields
    # The replay reads the other run's recovery back and posts no losing claim.
    assert [(m.fields["attempt"], m.fields["run"]) for m in claims(gh)] == [("1", "run-a"), ("2", "run-b")]


def leave_queue(gh: WorkerGitHub, number: int, status: str, state: str) -> None:
    gh.cards = [replace(c, status=status, state=state) if c.number == number else c for c in gh.cards]


@pytest.mark.parametrize("status, state", [("In review", "open"), ("Done", "closed")])
def test_a_replay_whose_item_left_the_queue_claims_no_other_item(gh, settings, status, state):
    gh.story(5)
    gh.story(6)
    assert do_claim(gh, settings).fields["issue"] == 5
    leave_queue(gh, 5, status, state)
    posts = len(gh.posts())
    gate = Gate()
    replay = do_claim(gh, settings, gate=gate)
    assert replay.result == "waiting" and replay.exit_code == 1 and "invocation" not in replay.fields
    assert replay.fields["issue"] == 5 and replay.fields["skipped"] == [{"issue": 5, "reason": "not-queued"}]
    assert len(gh.posts()) == posts and claims(gh, 6) == [] and gate.calls == []
    # A new run still claims the next item.
    assert do_claim(gh, settings, run="run-b").fields["issue"] == 6


def test_a_replay_after_its_item_was_handed_off_and_left_the_queue_reports_ended(gh, settings):
    gh.story(5)
    gh.story(6)
    do_claim(gh, settings)
    finish(gh, REPO, 5, 1, "run-a", result="done", reason="handoff", head=H1, settings=settings, env={}, config=CONFIG,
           now=lambda: gh.at)
    leave_queue(gh, 5, "In review", "open")
    replay = do_claim(gh, settings)
    assert replay.result == "ended" and replay.fields["issue"] == 5 and claims(gh, 6) == []


def test_only_a_named_run_reads_the_items_outside_the_queue(gh, settings):
    gh.story(4, "In review")
    gh.story(5)
    fresh = claim(gh, REPO, owner="pc", eligibility=Gate(), now=lambda: gh.at, config=CONFIG, settings=settings, env={})
    assert fresh.result == "claimed" and "list 4" not in gh.calls
    do_claim(gh, settings, run="run-b")
    assert "list 4" in gh.calls


@pytest.mark.parametrize("marker", [
    "action=codex-claim issue=5 attempt=one owner=x run=r command=implement",
    "action=codex-claim issue=5 attempt=1 owner=x run=r command=deploy",
    "action=codex-claim issue=6 attempt=1 owner=x run=r command=implement",
    "action=codex-claim issue=5 attempt=1 owner=x run=r command=implement stray",
])
def test_a_malformed_claim_fails_closed_with_waiting_evidence(gh, settings, marker):
    gh.story(5)
    gh.add(5, codex_worker.dispatcher_marker(marker))
    result = do_claim(gh, settings)
    assert result.result == "waiting" and result.fields["skipped"][0]["reason"] == "malformed-marker"
    assert [m.fields["reason"] for m in gh.marks(5) if m.action == "wait"] == ["conflicting-claim"]
    assert not [m for m in claims(gh) if m.fields.get("run") == "run-a"]


def test_a_replay_on_a_conflicting_item_reports_lost_and_starts_nothing(gh, settings):
    gh.story(5)
    gh.add(5, codex_worker.dispatcher_marker(
        "action=codex-claim issue=5 attempt=one owner=x run=run-a command=implement pr=- branch=- head=-"))
    result = do_claim(gh, settings)
    assert result.result == "lost" and result.fields["reason"] == "malformed-marker" and gh.writes() == []


def test_progress_from_a_run_that_lost_the_attempt_is_a_conflict(gh, settings):
    gh.story(5)
    gh.add(5, codex_worker.dispatcher_marker(
        "action=codex-claim issue=5 attempt=1 owner=x run=r1 command=implement pr=- branch=- head=-"))
    gh.add(5, codex_worker.dispatcher_marker(
        f"action=codex-progress issue=5 attempt=1 run=r2 pr=- branch={BRANCH} head={H1}"))
    result = do_claim(gh, settings, at=T0 + timedelta(days=1))
    assert result.result == "waiting" and result.fields["skipped"][0]["reason"] == "foreign-run"
    assert len(claims(gh)) == 1


def test_a_marker_from_another_account_is_ignored(gh, settings):
    gh.story(5)
    gh.add(5, codex_worker.dispatcher_marker(
        "action=codex-claim issue=5 attempt=1 owner=x run=r1 command=implement pr=- branch=- head=-"), login="intruder")
    result = do_claim(gh, settings)
    assert result.result == "claimed" and result.fields["attempt"] == 1


# ── AC 3: a lost response after a successful write ────────────────────────────


def test_a_lost_claim_response_is_reconciled_in_the_same_call(gh, settings):
    gh.story(5)
    gh.post_modes = ["lost"]
    result = do_claim(gh, settings)
    assert result.result == "claimed" and len(claims(gh)) == 1 and len(gh.posts()) == 1


def test_a_retry_after_a_lost_claim_response_continues_the_attempt(gh, settings):
    gh.story(5)
    gh.post_modes = ["lost"]

    def github_goes_away():
        gh.list_failures = 50

    gh.on_post = github_goes_away
    first = do_claim(gh, settings)
    assert first.result in ("failed", "unreadable") and first.exit_code != 0  # no session starts
    gh.list_failures = 0
    retry = do_claim(gh, settings)
    assert retry.result == "continued" and retry.fields["attempt"] == 1
    assert len(claims(gh)) == 1 and len(gh.posts()) == 2 and len(renewals(gh)) == 1


def test_a_retried_progress_write_is_not_recorded_twice(gh, settings):
    gh.story(5)
    do_claim(gh, settings)
    gh.post_modes = ["lost"]
    one = record_progress(gh, REPO, 5, 1, "run-a", branch=BRANCH, head=H1, settings=settings, env={}, config=CONFIG,
                          now=lambda: gh.at)
    two = record_progress(gh, REPO, 5, 1, "run-a", branch=BRANCH, head=H1, settings=settings, env={}, config=CONFIG,
                          now=lambda: gh.at)
    assert one.result == "written" and two.result == "already" and two.exit_code == 0
    assert len([m for m in gh.marks(5) if m.action == "progress"]) == 1


def test_a_retried_finish_is_not_recorded_twice(gh, settings):
    gh.story(5)
    do_claim(gh, settings)
    kwargs = dict(result="done", reason="handoff", head=H1, settings=settings, env={}, config=CONFIG, now=lambda: gh.at)
    assert finish(gh, REPO, 5, 1, "run-a", **kwargs).result == "written"
    assert finish(gh, REPO, 5, 1, "run-a", **kwargs).result == "already"
    assert len([m for m in gh.marks(5) if m.action == "end"]) == 1


def test_progress_and_finish_from_a_run_that_does_not_own_the_attempt_write_nothing(gh, settings):
    gh.story(5)
    do_claim(gh, settings)
    posts = len(gh.posts())
    other = record_progress(gh, REPO, 5, 1, "run-x", branch=BRANCH, head=H1, settings=settings, env={}, config=CONFIG)
    late = finish(gh, REPO, 5, 2, "run-a", result="done", reason="handoff", head=H1, settings=settings, env={},
                  config=CONFIG)
    assert other.result == late.result == "not-owner" and other.exit_code == 1 and len(gh.posts()) == posts


# ── AC 4: an interrupted session resumes its pushed work ──────────────────────


def interrupted(gh: WorkerGitHub, *, progress: bool = True) -> None:
    gh.story(5, "In implementation")
    gh.add(5, codex_worker.dispatcher_marker(
        "action=codex-claim issue=5 attempt=1 owner=po-laptop run=r1 command=implement pr=- branch=- head=-"))
    if progress:
        gh.add(5, codex_worker.dispatcher_marker(
            f"action=codex-progress issue=5 attempt=1 run=r1 pr=12 branch={BRANCH} head={H1}"))
    gh.branches[BRANCH] = H2  # a commit pushed after the last progress record
    gh.ancestors.add((H1, H2))
    gh.add_pr(12, BRANCH, H2, body="Closes #5")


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


# ── AC 6: the eligibility hook and the CLI contract ───────────────────────────


def gate_command(tmp_path: Path, code: int, stdout: str = "", sleep: float = 0) -> str:
    script = tmp_path / "gate.py"
    script.write_text(f"import sys, time\ntime.sleep({sleep})\nprint({stdout!r})\nsys.exit({code})\n", encoding="utf-8")
    return f'"{Path(sys.executable).as_posix()}" "{script.as_posix()}"'


@pytest.mark.parametrize("code, stdout, expected", [
    (0, "", (True, "eligible")),
    (1, '{"reason": "weekly-reserve"}', (False, "weekly-reserve")),
    (1, "no", (False, "ineligible")),
    (1, '{"reason": "has space"}', (False, "ineligible")),
    (2, "", (False, "eligibility-unreadable")),
])
def test_the_eligibility_hook_fails_closed(tmp_path, code, stdout, expected):
    assert codex_worker.command_gate(gate_command(tmp_path, code, stdout))(REPO, 5, "implement") == expected


@pytest.mark.parametrize("command", [None, "", "   ", "/no/such/gate-command", '"unbalanced'])
def test_a_missing_or_broken_hook_command_is_not_eligible(command):
    eligible, reason = codex_worker.command_gate(command)(REPO, 5, "implement")
    assert eligible is False and reason in ("eligibility-unconfigured", "eligibility-unreadable")


def test_the_hook_receives_the_item(tmp_path):
    script = tmp_path / "gate.py"
    out = tmp_path / "argv.json"
    script.write_text(f"import json, sys\nopen({str(out)!r}, 'w').write(json.dumps(sys.argv[1:]))\n", encoding="utf-8")
    codex_worker.command_gate(f'"{Path(sys.executable).as_posix()}" "{script.as_posix()}"')(REPO, 5, "implement")
    assert json.loads(out.read_text()) == ["--repo", REPO, "--issue", "5", "--command", "implement"]


def test_a_hook_that_does_not_answer_in_time_is_unreadable(tmp_path):
    command = gate_command(tmp_path, 0, sleep=5)
    assert codex_worker.command_gate(command, timeout=0.5)(REPO, 5, "implement") == (False, "eligibility-unreadable")


def run_cli(gh, settings, capsys, *argv):
    rc = cli.main(["codex-worker", *argv], gateway_factory=lambda repo: gh, settings=settings)
    out, _ = capsys.readouterr()
    lines = out.splitlines()
    assert len(lines) == 1, out
    return rc, json.loads(lines[0])


def test_the_cli_claims_with_the_configured_hook_and_prints_one_json_line(gh, settings, capsys, monkeypatch, tmp_path):
    gh.story(5)
    monkeypatch.setenv("CODEX_WORKER_ID", "po-laptop")
    monkeypatch.setenv("CODEX_WORKER_ELIGIBILITY_COMMAND", gate_command(tmp_path, 0))
    rc, out = run_cli(gh, settings, capsys, "claim", "--repo", REPO, "--run", "r1")
    assert rc == 0 and out["ok"] is True and out["block"] == "codex-worker" and out["result"] == "claimed"
    assert out["invocation"]["issue"] == 5 and out["owner"] == "po-laptop"
    rc, out = run_cli(gh, settings, capsys, "progress", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r1",
                      "--branch", BRANCH, "--head", H1, "--pr", "12")
    assert rc == 0 and out["result"] == "written"
    rc, out = run_cli(gh, settings, capsys, "finish", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r1",
                      "--result", "wait", "--reason", "usage-limit", "--until", "2026-11-13T18:00:00+01:00")
    assert rc == 0 and out["result"] == "written"
    [end] = [m for m in gh.marks(5) if m.action == "end"]
    assert end.fields["until"] == "2026-11-13T17:00:00Z"
    rc, out = run_cli(gh, settings, capsys, "status", "--repo", REPO)
    assert rc == 0 and out["items"][0]["ended"] == "wait"


def test_the_cli_without_a_hook_waits(gh, settings, capsys):
    gh.story(5)
    rc, out = run_cli(gh, settings, capsys, "claim", "--repo", REPO, "--owner", "pc")
    assert rc == 1 and out["result"] == "waiting" and out["skipped"][0]["reason"] == "eligibility-unconfigured"


@pytest.mark.parametrize("argv", [
    ["claim", "--repo", REPO],  # no owner
    ["claim", "--repo", REPO, "--owner", "has space"],
    ["claim", "--repo", "bad", "--owner", "pc"],
    ["progress", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--branch", "claude/issue-5-x", "--head", H1],
    ["progress", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--branch", "codex/issue-5-", "--head", H1],
    ["progress", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--branch", BRANCH, "--head", "main"],
    ["progress", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--branch", BRANCH, "--head", H1[:7]],
    ["finish", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--result", "done", "--head", H1[:7]],
    ["finish", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--result", "wait", "--reason", "x",
     "--head", H1[:12]],
    ["finish", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--result", "done"],
    ["finish", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--result", "wait"],
    ["finish", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--result", "wait", "--reason", "a b"],
    ["finish", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r", "--result", "wait", "--reason", "x",
     "--until", "tomorrow"],
    ["finish", "--repo", REPO, "--issue", "5", "--attempt", "0", "--run", "r", "--result", "done", "--head", H1],
])
def test_invalid_arguments_exit_2_without_github_calls(gh, settings, capsys, argv):
    rc, out = run_cli(gh, settings, capsys, *argv)
    assert rc == 2 and out["result"] == "invalid" and out["block"] == "codex-worker" and gh.calls == []


def test_a_handed_off_head_in_another_spelling_still_stops_a_new_attempt(gh, settings, capsys):
    head = "ab" * 20
    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.branches[BRANCH] = head
    rc, out = run_cli(gh, settings, capsys, "finish", "--repo", REPO, "--issue", "5", "--attempt", "1", "--run", "r1",
                      "--result", "done", "--head", head.upper())
    assert rc == 0 and out["result"] == "written"
    [end] = [m for m in gh.marks(5) if m.action == "end"]
    assert end.fields["head"] == head
    later = do_claim(gh, settings, run="r2")
    assert later.fields["skipped"] == [{"issue": 5, "reason": "handed-off-on-head"}] and len(claims(gh)) == 1


def test_a_recorded_head_that_names_the_remote_head_another_way_is_not_diverged(gh, settings):
    interrupted(gh, progress=False)
    gh.add(5, codex_worker.dispatcher_marker(
        f"action=codex-progress issue=5 attempt=1 run=r1 pr=12 branch={BRANCH} head={H2[:7]}"))
    result = do_claim(gh, settings, run="r2", at=T0 + timedelta(hours=5))
    assert result.result == "claimed" and result.fields["invocation"]["resume"] == {"pr": 12, "branch": BRANCH,
                                                                                  "head": H2}


def test_an_invalid_lease_setting_exits_2(gh, settings, capsys, monkeypatch):
    monkeypatch.setenv("CODEX_WORKER_LEASE_MINUTES", "0")
    rc, out = run_cli(gh, settings, capsys, "status", "--repo", REPO)
    assert rc == 2 and "CODEX_WORKER_LEASE_MINUTES" in out["error"]


@requires("bash")
def test_the_scheduled_task_script_passes_through_to_hpw(tmp_path):
    fake = tmp_path / "hpw"
    fake.write_text('#!/usr/bin/env bash\necho "{\\"args\\": \\"$*\\"}"\nexit 3\n', encoding="utf-8", newline="\n")
    fake.chmod(0o755)
    env = {**host_env(), "HPW_BIN": str(fake)}
    script = str(REPO_ROOT / "scripts" / "codex-worker.sh")
    done = subprocess.run([find_bash(), script, "claim", "--repo", REPO], capture_output=True, text=True, env=env,
                          timeout=60)
    assert done.returncode == 3 and json.loads(done.stdout) == {"args": f"dispatcher codex-worker claim --repo {REPO}"}
    bad = subprocess.run([find_bash(), script, "merge", "--repo", REPO], capture_output=True, text=True, env=env,
                         timeout=60)
    assert bad.returncode == 2 and bad.stdout == ""


# ── AC 7: the documentation names the same protocol ───────────────────────────


def test_the_dispatcher_config_documents_the_worker_protocol():
    doc = (REPO_ROOT / "docs" / "DISPATCHER-CONFIG.md").read_text(encoding="utf-8")
    section = doc[doc.index("## Local Codex worker"):]
    section = section[:section.index("\n## ", 3)]
    for word in ("codex-claim", "codex-progress", "codex-renew", "codex-end", "codex-wait", "CODEX_WORKER_ID", "CODEX_WORKER_RUN_ID",
                 "CODEX_WORKER_ELIGIBILITY_COMMAND", "CODEX_WORKER_LEASE_MINUTES", "CODEX_WORKER_RETRY_MINUTES",
                 "scripts/codex-worker.sh claim", "interrupted", "usage-limit", "eligibility-unconfigured",
                 "lowest comment id", "OPENAI_API_KEY", codex_worker.CONTINUE_STATUS, "scheduler.codex_queue"):
        assert word in section, word
    for reason in ("head-diverged", "branch-missing", "pr-closed", "pr-missing", "pr-branch-mismatch", "foreign-pr",
                   "ambiguous-branch", "ambiguous-pr", "conflicting-claim", "retry-later", "handed-off-on-head",
                   "lease-held", "not-queued"):
        assert f"`{reason}`" in section, reason
    assert f"{codex_worker.DEFAULT_LEASE_MINUTES}" in section and f"{codex_worker.DEFAULT_RETRY_MINUTES}" in section


# ── #536: a bounded fix round after a Claude review with blockers ────────────

H4 = "4" * 40
REVIEW_SUMMARY = ("## Session Summary\nCommand: review\nIssue/PR: #5 / #12\nHead: {head}\nChecks: pytest\n"
                  "Blockers: {blockers}\nNext: {next}\n")


def handed_off(gh: WorkerGitHub, head: str = H1, *, status: str = "In implementation", fix: str | None = None,
               owner: bool = True) -> None:
    """A Codex attempt that pushed ``head`` on PR #12 and handed it off; ``fix`` names the head it was to fix.

    With ``owner`` the hand-off's merge-owner marker is on the PR (#886), so the catch-up writes nothing more.
    """

    gh.story(5, status)
    gh.branches[BRANCH] = head
    gh.add_pr(12, BRANCH, head, body="Closes #5")
    extra = f" fix={fix}" if fix else ""
    gh.add(5, codex_worker.dispatcher_marker(
        f"action=codex-claim issue=5 attempt=1 owner=po-laptop run=r1 command=implement pr=12 branch={BRANCH} "
        f"head={fix or '-'}{extra}"))
    gh.add(5, codex_worker.dispatcher_marker(
        f"action=codex-progress issue=5 attempt=1 run=r1 pr=12 branch={BRANCH} head={head}"))
    gh.add(5, codex_worker.dispatcher_marker(
        f"action=codex-end issue=5 attempt=1 run=r1 result=done reason=handoff head={head}"))
    if owner:
        gh.add(12, merge_owner_marker(12, head))


def blockers(gh, number=5):
    return [c for c in gh.comments.get(number, []) if "## Blocked Declaration" in c["body"]]


@pytest.mark.parametrize("status", ["Mergeable", "Done"])
def test_ac1_a_story_in_mergeable_or_done_is_not_claimed(gh, settings, status):
    handed_off(gh, status=status)
    gh.review(12, H1)  # even a blocking review on the handed-off head does not claim a merged or mergeable story
    gate = Gate()
    result = do_claim(gh, settings, run="r2", gate=gate)
    assert result.result == "idle" and gate.calls == [] and gh.writes() == []
    assert do_claim(gh, settings, run="r1").result in ("ended", "waiting") and gh.writes() == []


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


# ── #886: the worker writes the merge-owner marker for the head its own done record names ──


def merge_owner_comments(gh, pr=12, head=H1):
    return [c for c in gh.comments.get(pr, []) if merge_owner_marker(pr, head) in c["body"].lower()]


def hand_off(gh, settings, *, head=H1, pr=12, command="implement", record_pr=True):
    """A Codex session claims #5, pushes ``head`` on PR ``pr`` and finishes with ``done``; returns the result."""

    gh.story(5)
    if command == "refine":
        scheduler = codex_worker.scheduler_new_work
        codex_worker.scheduler_new_work = lambda gateway, repo, env: lambda: [{"kind": "refine", "issue": 5}]
        try:
            assert do_claim(gh, settings, run="r1").result == "claimed"
        finally:
            codex_worker.scheduler_new_work = scheduler
    else:
        assert do_claim(gh, settings, run="r1").result == "claimed"
    gh.branches[BRANCH] = head
    gh.add_pr(pr, BRANCH, head, body="Closes #5")
    record_progress(gh, REPO, 5, 1, "r1", branch=BRANCH, head=head, pr=pr if record_pr else None, settings=settings,
                    env={}, config=CONFIG, now=lambda: gh.at)
    return do_finish(gh, settings, head=head)


def do_finish(gh, settings, *, head=H1, result="done"):
    return finish(gh, REPO, 5, 1, "r1", result=result, reason="handoff", head=head, settings=settings, env={},
                  config=CONFIG, now=lambda: gh.at)


@pytest.mark.parametrize("record_pr", [True, False], ids=["recorded-pr", "linked-pr"])
def test_886_ac1_ac7_a_done_hand_off_posts_one_merge_owner_marker_for_its_head(gh, settings, record_pr):
    done = hand_off(gh, settings, record_pr=record_pr)
    assert done.result == "written" and done.exit_code == 0
    assert done.fields["merge_owner"] == {"result": "written", "issue": 5, "pr": 12, "head": H1}
    assert len(merge_owner_comments(gh)) == 1 and merge_owner_comments(gh)[0]["user"]["login"] == BOT
    assert merge_owner_evidence(gh, 12, H1, env={}).result == "holds"
    # A replay posts no second marker and no second end.
    posts = len(gh.posts())
    again = do_finish(gh, settings)
    assert again.result == "already" and again.fields["merge_owner"]["result"] == "already"
    assert len(gh.posts()) == posts and len(merge_owner_comments(gh)) == 1


def test_886_ac1_an_abbreviated_done_head_marks_the_full_pr_head(gh, settings):
    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.add_pr(12, BRANCH, H1, body="Closes #5")
    record_progress(gh, REPO, 5, 1, "r1", branch=BRANCH, head=H1, pr=12, settings=settings, env={}, config=CONFIG,
                    now=lambda: gh.at)
    done = do_finish(gh, settings, head=H1[:7].upper())
    assert done.fields["merge_owner"]["result"] == "written" and len(merge_owner_comments(gh)) == 1


def test_886_ac4_a_failed_marker_write_keeps_the_end_and_the_next_claim_catches_up(gh, settings):
    gh.post_modes = ["ok", "ok", *["fail"] * 10]  # the claim and the progress land; the end lands, the marker fails
    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.branches[BRANCH] = H1
    gh.add_pr(12, BRANCH, H1, body="Closes #5")
    record_progress(gh, REPO, 5, 1, "r1", branch=BRANCH, head=H1, pr=12, settings=settings, env={}, config=CONFIG,
                    now=lambda: gh.at)
    gh.post_modes = ["ok", *["fail"] * 10]
    done = do_finish(gh, settings)
    gh.post_modes = []
    assert done.result == "written" and done.exit_code == 0  # the end is recorded; the marker is not
    assert done.fields["merge_owner"]["result"] == "failed" and done.fields["merge_owner"]["error"]
    assert [m.get("result") for m in gh.marks(5) if m.action == "end"] == ["done"] and merge_owner_comments(gh) == []
    # AC 2: the next scheduled run writes the marker before it claims anything; a second run writes nothing more.
    first = do_claim(gh, settings, run="r2")
    assert first.fields["merge_owner"] == [{"result": "written", "issue": 5, "pr": 12, "head": H1}]
    assert len(merge_owner_comments(gh)) == 1 and merge_owner_evidence(gh, 12, H1, env={}).result == "holds"
    posts = len(gh.posts())
    second = do_claim(gh, settings, run="r3")
    assert second.fields["merge_owner"] == [{"result": "already", "issue": 5, "pr": 12, "head": H1}]
    assert len(gh.posts()) == posts and len(merge_owner_comments(gh)) == 1


def test_886_a_lost_response_on_the_marker_write_posts_one_marker(gh, settings):
    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.add_pr(12, BRANCH, H1, body="Closes #5")
    record_progress(gh, REPO, 5, 1, "r1", branch=BRANCH, head=H1, pr=12, settings=settings, env={}, config=CONFIG,
                    now=lambda: gh.at)
    gh.post_modes = ["ok", "lost"]
    done = do_finish(gh, settings)
    assert done.fields["merge_owner"]["result"] in ("written", "already") and len(merge_owner_comments(gh)) == 1
    do_claim(gh, settings, run="r2")
    assert len(merge_owner_comments(gh)) == 1


def test_886_ac2_the_catch_up_marks_a_handed_off_head_with_no_evidence_once(gh, settings):
    handed_off(gh, status="In review", owner=False)
    first = do_claim(gh, settings, run="r2")
    assert first.result == "idle" and first.fields["merge_owner"][0]["result"] == "written"
    assert len(merge_owner_comments(gh)) == 1
    second = do_claim(gh, settings, run="r3")
    assert second.fields["merge_owner"][0]["result"] == "already" and len(merge_owner_comments(gh)) == 1


def test_886_ac2_an_evidence_pending_copy_counts_as_evidence(gh, settings):
    handed_off(gh, status="In review", owner=False)
    gh.add(12, f"{codex_worker.dispatcher_marker(f'action=evidence-pending item=merge-owner head={H1} key=x')}")
    result = do_claim(gh, settings, run="r2")
    assert result.fields["merge_owner"][0]["result"] == "already" and merge_owner_comments(gh) == []


def _pushed_by_someone_else(gh):
    gh.branches[BRANCH] = H2
    gh.prs[12]["head"]["sha"] = H2


def _no_done_record(gh):
    gh.comments[5] = [c for c in gh.comments[5] if "action=codex-end" not in c["body"]]


def _done_by_another_account(gh):
    gh.comments[5] = [c for c in gh.comments[5] if "action=codex-end" not in c["body"]]
    gh.add(5, codex_worker.dispatcher_marker(f"action=codex-end issue=5 attempt=1 run=r1 result=done reason=handoff "
                                             f"head={H1}"), login="someone-else")


def _a_later_wait_after_a_new_push(gh):
    _pushed_by_someone_else(gh)
    gh.add(5, codex_worker.dispatcher_marker(
        f"action=codex-claim issue=5 attempt=2 owner=po-laptop run=r2 command=implement pr=12 branch={BRANCH} head={H1}"))
    gh.add(5, codex_worker.dispatcher_marker(
        f"action=codex-end issue=5 attempt=2 run=r2 result=wait reason=usage-limit head={H2}"))


@pytest.mark.parametrize("facts", [
    pytest.param(_pushed_by_someone_else, id="head-pushed-after-the-hand-off"),
    pytest.param(_no_done_record, id="no-done-record"),
    pytest.param(_done_by_another_account, id="done-record-of-another-account"),
    pytest.param(_a_later_wait_after_a_new_push, id="latest-done-names-an-older-head"),
])
def test_886_ac3_a_head_no_done_record_of_this_account_names_gets_no_marker(gh, settings, facts):
    handed_off(gh, status="In review", owner=False)
    facts(gh)
    result = do_claim(gh, settings, run="r9")
    assert result.fields["merge_owner"] == [] and gh.comments.get(12, []) == []


def test_886_ac3_a_done_that_landed_after_another_runs_recovery_gets_no_marker(gh, settings):
    """Codex finding on PR #907: the late ``done`` stays on the issue, but it ends nothing, so no catch-up marks it."""

    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.branches[BRANCH] = H1
    gh.add_pr(12, BRANCH, H1, body="Closes #5")
    gh.at = T0 + timedelta(hours=5)
    seen = {}
    # The owner read its attempt as open; another run's interruption and new claim reach GitHub first.
    gh.before_post = lambda: seen.setdefault("recovery", do_claim(gh, settings, run="r2", at=gh.at))
    late = do_finish(gh, settings)
    gh.before_post = None
    assert seen["recovery"].result == "claimed" and late.result == "not-owner"
    assert [m.get("result") for m in gh.marks(5) if m.action == "end" and m.get("run") == "r1"] == ["wait", "done"]
    later = do_claim(gh, settings, run="r3")
    assert later.fields["merge_owner"] == [] and merge_owner_comments(gh) == []
    assert merge_owner_evidence(gh, 12, H1, env={}).result == "absent"


def test_886_ac3_a_head_pushed_after_the_hand_off_keeps_only_the_handed_off_heads_marker(gh, settings):
    hand_off(gh, settings)
    _pushed_by_someone_else(gh)
    do_claim(gh, settings, run="r2")
    assert merge_owner_comments(gh, head=H2) == [] and merge_owner_evidence(gh, 12, env={}).result == "absent"


def test_886_a_refinement_hand_off_and_a_wait_post_no_marker(gh, settings):
    refined = hand_off(gh, settings, command="refine", record_pr=False)
    assert refined.fields["merge_owner"] == {"result": "skipped", "reason": "refine-attempt"}
    do_claim(gh, settings, run="r2")  # the catch-up skips a refinement's done record too
    assert gh.comments.get(12, []) == []


def test_886_a_wait_end_posts_no_marker(gh, settings):
    gh.story(5)
    do_claim(gh, settings, run="r1")
    gh.add_pr(12, BRANCH, H1, body="Closes #5")
    stopped = do_finish(gh, settings, result="wait")
    assert stopped.fields["merge_owner"] == {"result": "skipped", "reason": "not-done"} and gh.comments.get(12, []) == []


def test_886_a_hand_off_with_no_pr_posts_nothing_and_reports_it(gh, settings):
    gh.story(5)
    do_claim(gh, settings, run="r1")
    done = do_finish(gh, settings)
    assert done.result == "written" and done.fields["merge_owner"] == {"result": "skipped", "reason": "no-pr"}


def test_886_unreadable_pr_comments_in_the_catch_up_never_stop_the_claim(gh, settings):
    handed_off(gh, status="In review", owner=False)
    gh.story(6)
    real = gh.list_comments

    def broken(number):
        if number == 12:
            raise GatewayError("read comments on #12", "HTTP 502")
        return real(number)

    gh.list_comments = broken
    result = do_claim(gh, settings, run="r2")
    assert result.result == "claimed" and result.fields["issue"] == 6
    assert result.fields["merge_owner"][0]["result"] == "failed" and gh.comments.get(12, []) == []


def test_886_ac5_ac6_the_dispatchers_merge_owner_read_holds_for_the_workers_marker(gh, settings):
    """End to end over fakes: the worker runs as the PO's account (``CODEX_BOOKKEEPING_LOGIN``); the dispatcher, as
    another account, reads the PR's merge-owner evidence with the unchanged ``decide_merge_owner`` and
    ``trusted_logins``, the read ``scripts/dispatcher-merge.sh`` gates its script-only ``/merge`` on."""

    hand_off(gh, settings)
    comments = gh.list_comments(12)
    dispatcher_env = {"CODEX_BOOKKEEPING_LOGIN": BOT}
    from headless_pr_workflow.dispatcher.write import trusted_logins

    assert decide_merge_owner(comments, trusted_logins("hpw-automation[bot]", dispatcher_env), 12, H1)[0] == "holds"
    assert decide_merge_owner(comments, trusted_logins("hpw-automation[bot]", {}), 12, H1)[0] == "absent"
    assert decide_merge_owner(comments, trusted_logins("hpw-automation[bot]", dispatcher_env), 12, H2)[0] == "absent"
    assert merge_owner_evidence(gh, 12, env={}).result == "holds"  # the PR's current head, read as the merge does


def test_886_ac6_the_docs_name_the_worker_as_a_merge_owner_writer():
    policy = (REPO_ROOT / "docs" / "MERGE-POLICY.md").read_text(encoding="utf-8")
    config = (REPO_ROOT / "docs" / "DISPATCHER-CONFIG.md").read_text(encoding="utf-8")
    for doc in (policy, config):
        assert "codex-end result=done" in doc and "#886" in doc
    section = config[config.index("## Local Codex worker"):]
    section = section[:section.index("\n## ", 3)]
    assert "`merge_owner`" in section and "catch-up" in section
