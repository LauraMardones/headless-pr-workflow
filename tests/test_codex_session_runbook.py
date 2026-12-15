"""Codex sessions run the HPW /refine and /implement contracts from the worker invocation (issue #535).

No model session runs: the worker runs against the in-memory GitHub of ``tests/test_codex_worker.py``, the
scheduler rule against fixed facts, and the runbook is read as text.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest

from headless_pr_workflow.dispatcher import codex_worker, scheduler
from headless_pr_workflow.dispatcher.codex_worker import claim, finish
from headless_pr_workflow.dispatcher.gateway import GatewayError
from tests.test_codex_worker import BOT, CONFIG, H1, REPO, Gate, WorkerGitHub, gh, settings  # noqa: F401

DOC = (Path(__file__).resolve().parents[1] / "docs" / "DISPATCHER-CODEX-WORKER.md").read_text(encoding="utf-8")
LIMITS = scheduler.Limits(wip=2, buffer_min=2, buffer_max=4)


def facts(*stories: dict) -> dict:
    epic = {"number": 1, "prio": None, "spec": {"state": "merged", "committed_at": "2026-01-01T00:00:00Z"},
            "record": {"state": "current"}, "refinement": {"refine_check": "pass", "created_at": "2026-01-02T00:00:00Z"},
            "decision_blocker": {"state": "none"}, "stale": False}  # fmt: skip
    feature = {"number": 2, "type": "feature", "epic": 1, "feature": None, "refined": True, "stale": False,
               "reasons": [], "criterion_prefix": "F1", "refinement": {}, "decision_blocker": {"state": "none"},
               "prio": None, "executor": None}  # fmt: skip
    rows = [{"type": "story", "epic": 1, "feature": 2, "refined": False, "ready": False, "stale": False,
             "reasons": [], "refinement": {"refine_check": None, "created_at": None},
             "decision_blocker": {"state": "none"}, "prio": None, "executor": None, **s} for s in stories]  # fmt: skip
    return {"result": "read", "epics": [epic], "issues": [feature, *rows]}


def refine(*numbers: int):
    """A scheduler answer (``scheduler.codex_queue``) that refines these stories, in this order (issue #712)."""

    return lambda: [{"kind": "refine", "issue": n} for n in numbers]


def refine_due(gh, env: dict) -> list[int]:
    """The stories the worker's new-work source (``scheduler_new_work``) refines."""

    return [a["issue"] for a in codex_worker.scheduler_new_work(gh, REPO, env)() if a["kind"] == "refine"]


def due(*stories: dict, executor: str = "claude"):
    return scheduler.choose_next(facts(*stories), in_implementation=[], limits=LIMITS, executor=executor)


# ── AC 4: the scheduler ───────────────────────────────────────────────────────


def test_actions_scheduler_skips_refinement_of_a_codex_story_but_not_a_claude_one():
    decision = due({"number": 10, "executor": "executor:codex"}, {"number": 11, "executor": "executor:claude-code-opus"})
    assert decision.action and decision.action["issue"] == 11
    assert {"issue": 10, "reason": "codex-assigned"} in decision.skipped


def test_actions_scheduler_is_idle_when_only_a_codex_story_is_due():
    decision = due({"number": 10, "executor": "executor:codex"})
    assert decision.result == "idle"


def test_codex_refine_due_lists_only_codex_stories_in_order():
    rows = facts({"number": 12, "executor": "executor:codex"}, {"number": 11, "executor": "executor:claude-code-opus"},
                 {"number": 10, "executor": "executor:codex"})  # fmt: skip
    assert scheduler.codex_refine_due(rows, in_implementation=[], limits=LIMITS) == [10, 12]


def test_codex_refine_due_leaves_features_and_epics_to_claude():
    rows = facts({"number": 10, "executor": "executor:codex"})
    rows["issues"][0].update(refined=False, executor="executor:codex")  # the Feature is due, and is not a story
    assert scheduler.codex_refine_due(rows, in_implementation=[], limits=LIMITS) == []


# ── AC 1, 4: the worker queues refine ─────────────────────────────────────────


def test_claim_queues_a_due_codex_story_with_command_refine(gh, settings):  # noqa: F811
    gh.story(10, "Backlog", "type:story", "executor:codex")
    gh.story(11, "Backlog", "type:story", "executor:codex")
    result = claim(gh, REPO, owner="po", run="r1", eligibility=Gate(), now=lambda: gh.at, config=CONFIG,
                   settings=settings, env={}, new_work=refine(10))  # fmt: skip
    call = result.fields["invocation"]
    assert result.result == "claimed" and call["issue"] == 10 and call["command"] == "refine"
    assert call["command_file"] == ".claude/commands/refine.md" and call["branch_prefix"].startswith("codex/issue-10")


def test_claim_without_a_refine_source_queues_no_refinement(gh, settings):  # noqa: F811
    gh.story(10, "Backlog", "type:story", "executor:codex")
    result = claim(gh, REPO, owner="po", run="r1", eligibility=Gate(), now=lambda: gh.at, config=CONFIG,
                   settings=settings, env={})  # fmt: skip
    assert result.result == "idle"


def test_claim_does_not_queue_a_due_story_of_another_executor_or_a_feature(gh, settings):  # noqa: F811
    gh.story(10, "Backlog", "type:story", "executor:claude-code-opus")
    gh.story(11, "Backlog", "type:feature", "executor:codex")
    result = claim(gh, REPO, owner="po", run="r1", eligibility=Gate(), now=lambda: gh.at, config=CONFIG,
                   settings=settings, env={}, new_work=refine(10, 11))  # fmt: skip
    assert result.result == "idle"


def test_claim_is_unreadable_when_refinement_facts_cannot_be_read(gh, settings):  # noqa: F811
    def broken():
        raise GatewayError("read refinement facts", "HTTP 502")

    gh.story(5, "Ready to implement")
    result = claim(gh, REPO, owner="po", run="r1", eligibility=Gate(), now=lambda: gh.at, config=CONFIG,
                   settings=settings, env={}, new_work=broken)  # fmt: skip
    assert result.result == "unreadable" and gh.writes() == []


def test_a_claimed_refinement_ends_done_or_waits_for_a_decision(gh, settings):  # noqa: F811
    gh.story(10, "Backlog", "type:story", "executor:codex")
    run = lambda: claim(gh, REPO, owner="po", run="r1", eligibility=Gate(), now=lambda: gh.at, config=CONFIG,  # noqa: E731
                        settings=settings, env={}, new_work=refine(10))  # fmt: skip
    assert run().result == "claimed"
    ended = finish(gh, REPO, 10, 1, "r1", result="wait", reason="decision-blocker", head=None, until=None,
                   config=CONFIG, settings=settings)  # fmt: skip
    assert ended.result == "written"
    end = [m for m in gh.marks(10) if m.action == "end"][0]
    assert end.fields["result"] == "wait" and end.fields["reason"] == "decision-blocker"


def test_scheduler_new_work_queues_nothing_when_the_limits_are_unusable(gh):  # noqa: F811
    assert refine_due(gh, {}) == []


def test_the_api_key_refusal_still_applies_to_a_refine_claim(gh, settings):  # noqa: F811
    gh.story(10, "Backlog", "type:story", "executor:codex")
    result = claim(gh, REPO, owner="po", run="r1", eligibility=Gate(), now=lambda: gh.at, config=CONFIG,
                   settings=settings, env={"OPENAI_API_KEY": "x"}, new_work=refine(10))  # fmt: skip
    assert result.result == "refused" and result.fields["reason"] == "api-key-set"


# ── AC 2, 3, 5, 6: the runbook text ───────────────────────────────────────────


@pytest.mark.parametrize("needle", [
    "### Session runbook", "`command: refine`", "`command: implement`", "branch_prefix", "invocation.resume",
    "open no second branch or PR", "gh-graphql-missing", "required-check-unreadable", "decision-blocker",
    "`refine-check`, `ac-summary` and the required `pytest` check are never skipped",
    "no Codex review trigger comment", "`finish --result done --head <full-sha>`", "No `OPENAI_API_KEY`",
    "codex-assigned", "`refine` |",
])  # fmt: skip
def test_the_docs_describe_the_runbook(needle):
    assert needle in DOC


# ── a finished refinement is not an implementation handoff ────────────────────


def test_a_finished_refinement_does_not_suppress_the_first_implementation_claim(gh, settings):  # noqa: F811
    gh.story(10, "Backlog", "type:story", "executor:codex")
    first = claim(gh, REPO, owner="po", run="r1", eligibility=Gate(), now=lambda: gh.at, config=CONFIG,
                  settings=settings, env={}, new_work=refine(10))  # fmt: skip
    assert first.fields["invocation"]["command"] == "refine"
    branch = first.fields["invocation"]["branch_prefix"] + "refine"
    gh.branches[branch] = H1  # the refinement session published its branch at the main SHA
    finish(gh, REPO, 10, 1, "r1", result="done", reason="refined", head=H1, until=None, config=CONFIG,
           settings=settings)  # fmt: skip
    gh.cards.clear()
    gh.story(10, "Ready to implement", "type:story", "executor:codex")
    second = claim(gh, REPO, owner="po", run="r2", eligibility=Gate(), now=lambda: gh.at, config=CONFIG,
                   settings=settings, env={}, new_work=lambda: [{"kind": "implement", "issue": 10}])  # fmt: skip
    assert second.result == "claimed" and second.fields["invocation"]["command"] == "implement"


def test_a_finished_refinement_does_not_suppress_a_later_re_refinement(gh, settings):  # noqa: F811
    gh.story(10, "Backlog", "type:story", "executor:codex")
    first = claim(gh, REPO, owner="po", run="r1", eligibility=Gate(), now=lambda: gh.at, config=CONFIG,
                  settings=settings, env={}, new_work=refine(10))  # fmt: skip
    gh.branches[first.fields["invocation"]["branch_prefix"] + "refine"] = H1
    finish(gh, REPO, 10, 1, "r1", result="done", reason="refined", head=H1, until=None, config=CONFIG,
           settings=settings)  # fmt: skip
    second = claim(gh, REPO, owner="po", run="r2", eligibility=Gate(), now=lambda: gh.at, config=CONFIG,
                   settings=settings, env={}, new_work=refine(10))  # fmt: skip
    assert second.result == "claimed" and second.fields["invocation"]["command"] == "refine"


def test_a_due_refinement_is_queued_for_a_story_already_in_implementation(gh, settings):  # noqa: F811
    gh.story(10, "In implementation", "type:story", "executor:codex")
    result = claim(gh, REPO, owner="po", run="r1", eligibility=Gate(), now=lambda: gh.at, config=CONFIG,
                   settings=settings, env={}, new_work=refine(10))  # fmt: skip
    assert result.result == "claimed" and result.fields["invocation"]["command"] == "refine"


# ── work in flight reaches the refinement rule, as on the Actions path ────────

LIMIT_ENV = {"WIP_LIMIT_IMPLEMENTATION": "2", "READY_BUFFER_MIN": "2", "READY_BUFFER_MAX": "4",
             "DECISION_BLOCKER_PO_LOGIN": "po"}  # fmt: skip


def stale_story_and_full_buffer() -> dict:
    """Codex story #10 has a stale record; two ready stories fill the ready buffer."""

    return facts({"number": 10, "executor": "executor:codex", "stale": True},
                 {"number": 20, "refined": True, "ready": True}, {"number": 21, "refined": True, "ready": True})  # fmt: skip


@pytest.fixture
def read_facts_returns(monkeypatch):
    def use(rows: dict) -> None:
        class Read:
            result = "read"
            error = None

            def to_dict(self) -> dict:
                return rows

        monkeypatch.setattr("headless_pr_workflow.dispatcher.facts.read_facts", lambda *a, **k: Read())
        use.rows = rows

    return use


def test_a_stale_story_in_review_is_due_for_refinement_whatever_the_ready_buffer(gh, read_facts_returns):  # noqa: F811
    read_facts_returns(stale_story_and_full_buffer())
    gh.story(10, "In review", "type:story", "executor:codex")
    assert refine_due(gh, LIMIT_ENV) == []  # no PR yet: the buffer is full
    gh.add_pr(30, "codex/issue-10-x", H1, body="Closes #10")  # a non-draft PR in review
    assert refine_due(gh, LIMIT_ENV) == [10]


def test_a_draft_pr_and_a_ready_pr_are_in_flight_for_the_refine_queue_as_for_the_poll(gh, read_facts_returns):  # noqa: F811
    """Issue #711: the refine queue takes its in-flight list from the one in-flight rule, so a draft PR and a ready
    PR give the same answer as the poll's in-flight list (a stale record is refined in both cases)."""

    read_facts_returns(stale_story_and_full_buffer())
    gh.story(10, "In implementation", "type:story", "executor:codex")
    gh.add_pr(30, "codex/issue-10-x", H1, body="Closes #10")
    gh.prs[30]["draft"] = True
    assert refine_due(gh, LIMIT_ENV) == [10]


def test_work_in_flight_lists_linked_prs_and_open_blockers_as_the_actions_path(gh):  # noqa: F811
    rows = facts({"number": 10}, {"number": 11}, {"number": 12}, {"number": 13})
    gh.add_pr(30, "codex/issue-10-x", H1, body="Closes #10")
    gh.add_pr(31, "claude/issue-11-x", H1, body="Fixes #11", state="closed")  # a closed PR is not in flight
    gh.add(12, "## Blocked Declaration\nType: external\nReason: waiting", login="po")
    gh.add(13, "## Blocked Declaration\nType: external\nReason: waiting", login="po")
    gh.at += timedelta(minutes=1)
    gh.add(13, "/unblock", login="po")  # a later PO /unblock lifts the blocker
    assert codex_worker.work_in_flight(gh, rows, LIMIT_ENV) == [10, 12]


def test_a_stale_story_with_an_open_pr_is_refined_not_continued(gh, settings, read_facts_returns):  # noqa: F811
    """Codex finding 1 on PR #728: the scheduler's refine action for a story in flight is kept, not replaced by the
    continuation's implement."""

    read_facts_returns(stale_story_and_full_buffer())
    gh.story(10, "In implementation", "type:story", "executor:codex")
    gh.add_pr(30, "codex/issue-10-x", H1, body="Closes #10")
    assert [item["command"] for item in codex_worker.read_queue(gh, refine(10), "bot")] == ["refine"]
    result = claim(gh, REPO, owner="po", run="r1", eligibility=Gate(), now=lambda: gh.at, config=CONFIG,
                   settings=settings, env={}, new_work=refine(10))  # fmt: skip
    assert result.result == "claimed" and result.fields["invocation"]["command"] == "refine"


def test_work_in_flight_of_a_story_with_only_a_native_type_is_continued(gh, monkeypatch):  # noqa: F811
    """Codex finding 3 on PR #728: continuation classifies the type with the issue's native type, as new work does."""

    gh.story(10, "In implementation", "executor:codex")  # no type: label
    gh.add_pr(30, "codex/issue-10-x", H1, body="Closes #10")
    issues = gh.list_open_issues
    monkeypatch.setattr(gh, "list_open_issues", lambda: [{**i, "type": {"name": "Story"}} for i in issues()])
    assert codex_worker.read_queue(gh, lambda: [], "bot") == [
        {"issue": 10, "status": "In implementation", "command": "implement"}]


def test_continuation_fails_closed_when_the_open_issues_cannot_be_read(gh, settings, monkeypatch):  # noqa: F811
    def broken():
        raise GatewayError("read open issues", "HTTP 502")

    gh.story(10, "In implementation", "type:story", "executor:codex")
    gh.add_pr(30, "codex/issue-10-x", H1, body="Closes #10")
    monkeypatch.setattr(gh, "list_open_issues", broken)
    result = claim(gh, REPO, owner="po", run="r1", eligibility=Gate(), now=lambda: gh.at, config=CONFIG,
                   settings=settings, env={}, new_work=lambda: [])  # fmt: skip
    assert result.result == "unreadable" and not gh.writes()


def test_a_claude_draft_due_for_silent_continuation_holds_a_wip_place_for_the_worker(gh, read_facts_returns):  # noqa: F811
    """AC 7 of #712 (divergence wip_limit / claude-draft-continuation, exact facts in #745): with
    WIP_LIMIT_IMPLEMENTATION=1, a draft PR of an executor:claude-code-* story whose pytest check went green long
    ago is in implementation for the Actions scheduler; the worker counts it too, so it starts no Codex story."""

    from headless_pr_workflow.dispatcher.in_flight import plan_in_flight

    read_facts_returns(facts({"number": 10, "executor": "executor:codex", "refined": True, "ready": True},
                             {"number": 11, "executor": "executor:claude-code-opus", "refined": True}))  # fmt: skip
    gh.story(10, "Ready to implement", "type:story", "executor:codex")
    gh.story(11, "In implementation", "type:story", "executor:claude-code-opus")
    gh.add_pr(31, "claude/issue-11-x", H1, body="Closes #11")
    gh.prs[31]["draft"] = True
    gh.runs[H1] = {"check_runs": [{"name": "pytest", "status": "completed", "conclusion": "success",
                                   "started_at": "2019-12-31T23:00:00Z", "completed_at": "2020-01-01T00:00:00Z"}]}
    env = {**LIMIT_ENV, "WIP_LIMIT_IMPLEMENTATION": "1", "DISPATCHER_LOGIN": "bot"}
    actions = plan_in_flight([{"number": 11, "executors": ["claude-code-opus"], "story_comments": [],
                               "pr": {"number": 31, "draft": True, "head": H1},
                               "green_completed_at": "2020-01-01T00:00:00Z"}], dispatcher="bot", bookkeeping="", po="po")
    assert actions["in_implementation"] == [11]  # the Actions scheduler's list
    assert codex_worker.in_flight_lists(gh, read_facts_returns.rows, env) == {"in_implementation": [11], "in_flight": []}
    assert codex_worker.scheduler_new_work(gh, REPO, env)() == []
    assert [a["issue"] for a in codex_worker.scheduler_new_work(gh, REPO, {**env, "WIP_LIMIT_IMPLEMENTATION": "2"})()
            if a["kind"] == "implement"] == [10]  # fmt: skip


def _claude_draft(gh, read_facts_returns, *, runs: bool = True) -> None:
    read_facts_returns(facts({"number": 10, "executor": "executor:codex", "refined": True, "ready": True},
                             {"number": 11, "executor": "executor:claude-code-opus", "refined": True}))  # fmt: skip
    gh.story(10, "Ready to implement", "type:story", "executor:codex")
    gh.story(11, "In implementation", "type:story", "executor:claude-code-opus")
    gh.add_pr(31, "claude/issue-11-x", H1, body="Closes #11")
    gh.prs[31]["draft"] = True
    if runs:
        gh.runs[H1] = {"check_runs": [{"name": "pytest", "status": "completed", "conclusion": "success",
                                       "started_at": "2019-12-31T23:00:00Z", "completed_at": "2020-01-01T00:00:00Z"}]}


def test_a_claude_draft_whose_check_runs_cannot_be_read_holds_a_wip_place_and_logs_the_pr(  # noqa: F811
        gh, read_facts_returns, capsys):
    """AC 4 of #745: fail closed — the worker may start less than the scheduler, never more."""

    _claude_draft(gh, read_facts_returns)
    gh.runs_fail = True
    env = {**LIMIT_ENV, "WIP_LIMIT_IMPLEMENTATION": "1"}
    assert codex_worker.in_flight_lists(gh, read_facts_returns.rows, env) == {"in_implementation": [11], "in_flight": []}
    assert "PR #31" in capsys.readouterr().err
    assert codex_worker.scheduler_new_work(gh, REPO, env)() == []


def test_a_claude_draft_with_a_recent_green_check_holds_no_wip_place_for_the_worker(gh, read_facts_returns):  # noqa: F811
    """AC 1 of #745: the fallback is gone; the check runs decide."""

    _claude_draft(gh, read_facts_returns, runs=False)
    env = {**LIMIT_ENV, "WIP_LIMIT_IMPLEMENTATION": "1"}
    assert codex_worker.in_flight_lists(gh, read_facts_returns.rows, env) == {"in_implementation": [], "in_flight": [11]}


@pytest.mark.parametrize("value", ["0", "abc", "-5", "1.5", " 60"])
def test_an_invalid_continuation_threshold_queues_no_new_work_and_names_the_variable(  # noqa: F811
        gh, read_facts_returns, capsys, value):
    _claude_draft(gh, read_facts_returns)
    env = {**LIMIT_ENV, "WIP_LIMIT_IMPLEMENTATION": "2", "CONTINUE_DRAFT_AFTER_MINUTES": value}
    assert codex_worker.scheduler_new_work(gh, REPO, env)() == []
    assert "CONTINUE_DRAFT_AFTER_MINUTES" in capsys.readouterr().err


def test_a_due_fix_round_of_the_default_bookkeeping_account_holds_a_wip_place(gh, read_facts_returns):  # noqa: F811
    """Codex finding on PR #728 (head a2ebf76): with CODEX_BOOKKEEPING_LOGIN unset, the bookkeeping account is the
    authenticated one (marker.resolve_login), so its findings marker on a ready Claude PR makes the fix round due
    and the story holds the only WIP place."""

    read_facts_returns(facts({"number": 10, "executor": "executor:codex", "refined": True, "ready": True},
                             {"number": 11, "executor": "executor:claude-code-opus", "refined": True}))  # fmt: skip
    gh.story(10, "Ready to implement", "type:story", "executor:codex")
    gh.story(11, "In implementation", "type:story", "executor:claude-code-opus")
    gh.add_pr(31, "claude/issue-11-x", H1, body="Closes #11")
    gh.add(31, f"<!-- hpw:codex-review-bookkeeping action=move-in-implementation head={H1} source=x -->", login=BOT)
    env = {**LIMIT_ENV, "WIP_LIMIT_IMPLEMENTATION": "1"}
    assert "CODEX_BOOKKEEPING_LOGIN" not in env
    assert codex_worker.in_flight_lists(gh, read_facts_returns.rows, env) == {"in_implementation": [11], "in_flight": []}
    assert codex_worker.scheduler_new_work(gh, REPO, env)() == []


def test_work_in_flight_fails_closed_when_the_open_prs_cannot_be_read(gh, monkeypatch):  # noqa: F811
    def broken():
        raise GatewayError("read open PRs", "HTTP 502")

    monkeypatch.setattr(gh, "list_open_prs", broken)
    with pytest.raises(GatewayError):
        codex_worker.work_in_flight(gh, facts({"number": 10}), LIMIT_ENV)


# ── the Setup section: sandbox, network and GitHub token (#640) ───────────────


def _setup_section() -> str:
    start = DOC.index("\n### Setup\n")
    return DOC[start : DOC.index("\n### Queue and claim\n", start)]


@pytest.mark.parametrize("needle", [
    'extends = ":workspace"', "enabled = true", "api.github.com", "network_proxy = true", "default_permissions",
    "cannot be combined with `sandbox_mode`", "ignore_default_excludes = true", "GH_TOKEN",
    "`repo`", "`project`", "`read:org`", "expiry", "ADR-016", "decision 4", '[windows] sandbox = "unelevated"',
    "0xC0000142",
    # the WSL 2 setup (#788)
    "WSLENV=GH_TOKEN/u:CLAUDE_CODE_OAUTH_TOKEN/u", "`~/.local`", "~/dev/hpw-venv", "pip install -e",
    "!~/.local/bin/gh auth git-credential", "~/.codex/config.toml", 'exclude = ["CLAUDE_CODE_OAUTH_TOKEN"',
    "`HPW Codex worker`", "conhost.exe", "--headless wsl.exe -d Ubuntu -- bash -lc ~/.hpw/codex-run.sh",
    "every 30 minutes", "logged on", "do not start a new instance", "longer than 4 hours",
    "Ubuntu 24.04", "Codex CLI 0.174.0", "HTTP 200", "`example.com` was blocked", "-1073741502", "`GIT_ASKPASS`",
    "setup evidence only", "is still required",
    # the git write and approval policy (#828)
    "[dev]", "`--add-dir <git directory>`", "approval_policy=\"never\"", "git rev-parse --git-common-dir",
    "issue #828", "no `danger-full-access`", '[permissions.ghnet.filesystem.":workspace_roots"]',
    '".git" = "write"', "https://learn.chatgpt.com/docs/permissions", '"$HOME/dev/headless-pr-workflow[dev]"',
])  # fmt: skip
def test_the_setup_section_states_the_sandbox_profile_environment_and_token_rules(needle):
    assert needle in _setup_section()


def test_the_setup_install_line_does_not_quote_a_tilde():
    # a quoted `~` is not expanded by the shell, so pip would look for a literal `~` directory (#828)
    assert "'~/" not in _setup_section() and '"~/' not in _setup_section()


def test_the_setup_section_keeps_the_claude_token_out_of_the_codex_task():
    assert "`CLAUDE_CODE_OAUTH_TOKEN` is not in the Codex task's environment" in _setup_section()


def test_the_setup_section_proposes_no_git_config_environment_line_and_no_credential():
    setup = _setup_section()
    for line in setup.splitlines():
        assert not line.strip().startswith(("GIT_CONFIG_COUNT", "GIT_CONFIG_KEY", "GIT_CONFIG_VALUE")), line
    assert "ghp_" not in setup and "github_pat_" not in setup
