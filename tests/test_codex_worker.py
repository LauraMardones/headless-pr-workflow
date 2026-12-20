"""Local Codex worker: ``hpw dispatcher codex-worker`` and ``scripts/codex-worker.sh`` (issue #528).

Every path runs against an in-memory GitHub (the Block 1 fake plus the board, branches and pull
requests) and a fake eligibility hook: no network, no real ``gh`` or ``codex``.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from headless_pr_workflow.dispatcher import codex_worker
from headless_pr_workflow.dispatcher.codex_worker import Config, claim, finish, parse_marks, record_progress
from headless_pr_workflow.dispatcher.gateway import BoardCard, BoardSnapshot, GatewayError
from headless_pr_workflow.dispatcher.marker import merge_owner_marker
from headless_pr_workflow.dispatcher.write import Settings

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
