"""Codex review bookkeeping tests for configuration, board parsing, the `gh` gateway, the command
surface, the missing-scope messages and the CLI exit codes."""

from __future__ import annotations

import headless_pr_workflow.codex_review_bookkeeping as bookkeeping
import json
import pytest
from dataclasses import replace
from headless_pr_workflow import cli
from headless_pr_workflow.catalog import find_command
from headless_pr_workflow.codex_review_bookkeeping import BookkeepingConfig, BookkeepingError, GhCliGateway, StoryBoard, TOKEN_SCOPES_DOC, missing_scope_message, parse_story_board, review_request_body
from headless_pr_workflow.github import GHCommandError
from tests.github_scenarios import HEAD_SHA, codex_comment
from tests.test_codex_review_bookkeeping import (
    Completed,
    FakeGitHub,
    PR,
    STORY,
    pr,
    refused,
    request,
    usage_limit,
)


# --- Configuration ------------------------------------------------------------------------


def test_config_defaults_and_repository_variable_overrides():
    assert BookkeepingConfig.from_env({}) == BookkeepingConfig(retry_hours=5, max_requests=3)
    # An unset repository variable reaches the job as an empty string.
    assert BookkeepingConfig.from_env({"CODEX_REVIEW_RETRY_HOURS": "", "CODEX_REVIEW_MAX_REQUESTS": " "}) == BookkeepingConfig()
    configured = BookkeepingConfig.from_env({"CODEX_REVIEW_RETRY_HOURS": "1.5", "CODEX_REVIEW_MAX_REQUESTS": "5"})
    assert configured == BookkeepingConfig(retry_hours=1.5, max_requests=5)


@pytest.mark.parametrize(
    "env",
    [
        {"CODEX_REVIEW_RETRY_HOURS": "soon"},
        {"CODEX_REVIEW_RETRY_HOURS": "-1"},
        {"CODEX_REVIEW_RETRY_HOURS": "nan"},
        {"CODEX_REVIEW_RETRY_HOURS": "inf"},
        {"CODEX_REVIEW_MAX_REQUESTS": "2.5"},
        {"CODEX_REVIEW_MAX_REQUESTS": "-1"},
    ],
)
def test_invalid_configuration_is_an_error(env):
    with pytest.raises(BookkeepingError) as error:
        BookkeepingConfig.from_env(env)

    assert error.value.step == "read configuration"


# --- GitHub access --------------------------------------------------------------------------


def board_payload(*nodes, has_next_page: bool = False) -> dict:
    return {
        "data": {
            "repository": {
                "issue": {"title": "Story: scenario", "projectItems": {"pageInfo": {"hasNextPage": has_next_page}, "nodes": list(nodes)}}
            }
        }
    }


def board_item(status: str | None = "In review", *, archived: bool = False) -> dict:
    value = None if status is None else {"name": status}
    return {"isArchived": archived, "fieldValueByName": value}


def test_story_board_status_is_parsed():
    story = parse_story_board(board_payload(board_item(archived=True), board_item()), number=STORY)

    assert story == StoryBoard(STORY, "Story: scenario", "In review")
    assert parse_story_board(board_payload(), number=STORY).status is None
    assert parse_story_board(board_payload(board_item(None)), number=STORY).status is None


@pytest.mark.parametrize(
    "payload",
    [
        board_payload(board_item(), has_next_page=True),
        board_payload(board_item(), board_item()),
        {"data": {"repository": {"issue": None}}},
        {"errors": [{"message": "boom"}], **board_payload(board_item())},
    ],
)
def test_partial_or_ambiguous_story_board_state_is_an_error(payload):
    with pytest.raises(BookkeepingError) as error:
        parse_story_board(payload, number=STORY)

    assert error.value.step == "read story board state"


def test_gateway_posts_the_comment_body_as_json_on_stdin(monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs.get("input")))
        return Completed(json.dumps({"html_url": "https://github.com/owner/repo/pull/123#issuecomment-9"}))

    monkeypatch.setattr(bookkeeping.subprocess, "run", fake_run)
    body = review_request_body(HEAD_SHA, ordinal=1)

    url = GhCliGateway("owner/repo").post_comment(PR, body)

    command, stdin = calls[0]
    assert url.endswith("#issuecomment-9")
    assert command == ["gh", "api", "repos/owner/repo/issues/123/comments", "--method", "POST", "--input", "-"]
    # The body starts with `@`, which `gh api -F` would read as a file name; it never reaches argv.
    assert json.loads(stdin) == {"body": body}


def test_gateway_reports_the_failed_step_and_claims_no_comment(monkeypatch):
    monkeypatch.setattr(bookkeeping.subprocess, "run", lambda command, **kwargs: Completed(returncode=1, stderr="HTTP 403: nope"))
    gateway = GhCliGateway("owner/repo")

    with pytest.raises(BookkeepingError) as error:
        gateway.post_comment(PR, "body")

    assert (error.value.step, error.value.message) == ("post comment on #123", "HTTP 403: nope")
    with pytest.raises(BookkeepingError):
        gateway.fetch_story(STORY)
    with pytest.raises(BookkeepingError):
        gateway.fetch_issue_comments(STORY)


def test_gateway_requires_confirmation_of_a_comment(monkeypatch):
    monkeypatch.setattr(bookkeeping.subprocess, "run", lambda command, **kwargs: Completed("{}"))
    gateway = GhCliGateway("owner/repo")

    with pytest.raises(BookkeepingError):
        gateway.post_comment(PR, "body")


def test_gateway_lists_only_open_non_draft_prs_and_reads_story_comments(monkeypatch):
    outputs = iter(
        [
            json.dumps([{"number": 9, "isDraft": False}, {"number": 4, "isDraft": True}, {"number": 2, "isDraft": False}]),
            '{"body":"first"}\n{"body":null}\n',
        ]
    )
    monkeypatch.setattr(bookkeeping.subprocess, "run", lambda command, **kwargs: Completed(next(outputs)))
    gateway = GhCliGateway("owner/repo")

    assert gateway.list_open_ready_prs() == (2, 9)
    assert gateway.fetch_issue_comments(STORY) == ("first", "")
    with pytest.raises(BookkeepingError):
        GhCliGateway("not-a-repo")


# --- Command surface ----------------------------------------------------------------------------


def run_cli(monkeypatch, capsys, github, *arguments, env=None):
    monkeypatch.setattr(cli, "GhCliGateway", lambda repo: github)
    for name in ("CODEX_REVIEW_RETRY_HOURS", "CODEX_REVIEW_MAX_REQUESTS"):
        monkeypatch.delenv(name, raising=False)
    for name, value in (env or {}).items():
        monkeypatch.setenv(name, value)
    exit_code = cli.main(["codex-review-bookkeeping", *arguments, "--repo", "owner/repo"])
    captured = capsys.readouterr()
    return exit_code, captured.out, captured.err


def test_cli_json_output_follows_the_output_contract(monkeypatch, capsys):
    # The CLI reads the real clock, so the fixture times are far in the past.
    github = FakeGitHub(pr(request("2026-01-01T00:00:00Z"), usage_limit("2026-01-01T00:05:00Z")))

    exit_code, out, _ = run_cli(monkeypatch, capsys, github, str(PR), "--json", env={"CODEX_REVIEW_RETRY_HOURS": "0"})

    assert exit_code == 0
    assert json.loads(out) == {
        "pr": PR,
        "head_sha": HEAD_SHA,
        "story": STORY,
        "story_status": "In review",
        "codex_result": {"result": "usage-limit", "url": "https://x/usage-limit"},
        "action": "request-review",
        "reason": "Codex hit its usage limit and the 0-hour back-off has passed.",
        "requests_posted": 0,
        "max_requests": 3,
        "applied": {"state": "applied", "comment_urls": [f"https://github.com/owner/repo/pull/{PR}#issuecomment-job-0"]},
        "threads_resolved": [],
        "threads_remaining": [],
    }


def test_cli_human_output_is_one_line_per_pr(monkeypatch, capsys):
    github = FakeGitHub(pr(request(), codex_comment()), status="Mergeable")

    exit_code, out, _ = run_cli(monkeypatch, capsys, github, "--all", "--dry-run")

    assert exit_code == 0
    assert out.splitlines() == [
        "PR #123: result=clean action=none applied=not-needed - Story #290 is `Mergeable`, not `In review` or `Blocked`."
    ]


def test_cli_dry_run_mutates_nothing(monkeypatch, capsys):
    github = FakeGitHub(pr(request(), codex_comment()))

    exit_code, out, _ = run_cli(monkeypatch, capsys, github, str(PR), "--dry-run", "--json")

    assert exit_code == 0
    assert json.loads(out)["applied"] == {"state": "dry-run", "comment_urls": []}
    assert github.pr_comments == []


def test_cli_exits_non_zero_and_names_the_failed_step(monkeypatch, capsys):
    github = FakeGitHub(pr(request(), codex_comment()))

    def refuse(number: int, body: str) -> str:
        raise BookkeepingError(f"post comment on #{number}", "GitHub did not confirm the comment")

    github.post_comment = refuse

    exit_code, out, err = run_cli(monkeypatch, capsys, github, str(PR))

    assert exit_code == 1
    assert out == ""
    assert "PR #123: failed at step `post comment on #123`" in err


def test_cli_all_continues_after_one_pr_fails(monkeypatch, capsys):
    good = FakeGitHub(pr(request(), codex_comment()))
    broken = pr(request(), review_evidence_error="PR head changed while the PR timeline was being read")
    good.list_open_ready_prs = lambda: (7, PR)
    fetch = good.fetch_context
    good.fetch_context = lambda number: broken if number == 7 else fetch(number)

    exit_code, out, _ = run_cli(monkeypatch, capsys, good, "--all", "--json")

    payload = json.loads(out)
    assert exit_code == 1
    assert payload["ok"] is False
    assert payload["errors"] == [
        {"pr": 7, "step": "read PR", "error": "PR head changed while the PR timeline was being read"}
    ]
    assert [result["action"] for result in payload["results"]] == ["move-in-merge"]
    assert good.status == "In review"


@pytest.mark.parametrize(
    ("arguments", "env"),
    [
        ((), None),
        ((str(PR), "--all"), None),
        (("abc",), None),
        ((str(PR),), {"CODEX_REVIEW_MAX_REQUESTS": "many"}),
    ],
)
def test_cli_rejects_bad_invocations_before_reading_github(monkeypatch, capsys, arguments, env):
    github = FakeGitHub(pr(request(), codex_comment()))
    github.fetch_context = None  # must not be called

    exit_code, out, _ = run_cli(monkeypatch, capsys, github, *arguments, "--json", env=env)

    payload = json.loads(out)
    assert exit_code == 1
    assert payload["ok"] is False and payload["results"] == []
    assert payload["errors"][0]["step"] in {"read arguments", "read configuration"}


def test_command_is_in_the_catalog():
    command = find_command("codex-review-bookkeeping")

    assert command is not None
    assert (command.status, command.command_type, command.layer) == ("implemented", "action", "core")


# --- Missing token scope (issue #329) -----------------------------------------------------------



# The PR read asks for a team's organisation login, name and slug (`reviewRequests`).
PR_READ_REFUSED = "GraphQL: " + ", ".join(
    [
        refused("login", "read:org"),
        refused("name", "read:org", "read:discussion"),
        refused("slug", "read:org", "read:discussion"),
    ]
)


def gateway_with_refused_pr_read(monkeypatch, stderr: str = PR_READ_REFUSED) -> GhCliGateway:
    def refuse(target, *, repo):
        raise GHCommandError(["gh", "pr", "view", target], 1, stderr)

    monkeypatch.setattr(bookkeeping, "fetch_pr_context", refuse)
    monkeypatch.setattr(
        bookkeeping.subprocess,
        "run",
        lambda command, **kwargs: Completed(json.dumps([{"number": PR, "isDraft": False}])),
    )
    return GhCliGateway("owner/repo")


def assert_names_read_org_and_the_docs(message: str) -> None:
    assert "`read:org`" in message
    assert "read:discussion" not in message  # it would not allow the `login` field
    assert "docs/DISPATCHER-CONFIG.md" in message and "GitHub Token — `PROJECT_TOKEN`" in message
    assert TOKEN_SCOPES_DOC in message


@pytest.mark.parametrize("target", [str(PR), "--all"])
def test_cli_names_the_missing_scope_and_the_docs_section_on_stderr(monkeypatch, capsys, target):
    github = gateway_with_refused_pr_read(monkeypatch)

    exit_code, out, err = run_cli(monkeypatch, capsys, github, target)

    assert exit_code == 1
    assert out == ""
    lines = err.splitlines()
    assert len(lines) == 1 and lines[0].startswith("PR #123: failed at step `read PR`: ")
    assert_names_read_org_and_the_docs(lines[0])


@pytest.mark.parametrize("target", [str(PR), "--all"])
def test_cli_names_the_missing_scope_and_the_docs_section_in_json(monkeypatch, capsys, target):
    github = gateway_with_refused_pr_read(monkeypatch)

    exit_code, out, err = run_cli(monkeypatch, capsys, github, target, "--json")

    payload = json.loads(out)
    assert exit_code == 1 and err == ""
    assert set(payload) == {"ok", "results", "errors"}
    assert payload["ok"] is False and payload["results"] == []
    (entry,) = payload["errors"]
    assert set(entry) == {"pr", "step", "error"}
    assert (entry["pr"], entry["step"]) == (PR, "read PR")
    assert_names_read_org_and_the_docs(entry["error"])


def test_missing_scope_in_a_later_step_is_reported_the_same_way(monkeypatch, capsys):
    stderr = "gh: " + refused("projectItems", "read:project")
    monkeypatch.setattr(bookkeeping, "fetch_pr_context", lambda target, *, repo: pr(request(), codex_comment()))
    monkeypatch.setattr(bookkeeping.subprocess, "run", lambda command, **kwargs: Completed(returncode=1, stderr=stderr))

    exit_code, out, err = run_cli(monkeypatch, capsys, GhCliGateway("owner/repo"), str(PR))

    assert exit_code == 1 and out == ""
    assert err.startswith("PR #123: failed at step `read story board state`: ")
    assert "`read:project`" in err and TOKEN_SCOPES_DOC in err


def test_missing_scope_is_named_for_every_gh_read_and_write(monkeypatch):
    stderr = "gh: " + refused("login", "read:org")
    monkeypatch.setattr(bookkeeping.subprocess, "run", lambda command, **kwargs: Completed(returncode=1, stderr=stderr))

    def refuse(*arguments, **kwargs):
        raise GHCommandError(["gh", "api"], 1, stderr)

    monkeypatch.setattr(bookkeeping, "fetch_required_status_check_context", refuse)
    gateway = GhCliGateway("owner/repo")
    calls = {
        "read required checks": lambda: gateway.fetch_ci(pr(request(), codex_comment())),
        "read story comments": lambda: gateway.fetch_issue_comments(STORY),
        "post comment on #123": lambda: gateway.post_comment(PR, "body"),
        "list open pull requests": gateway.list_open_ready_prs,
    }

    for step, call in calls.items():
        with pytest.raises(BookkeepingError) as error:
            call()
        assert error.value.step == step
        assert "`read:org`" in error.value.message and TOKEN_SCOPES_DOC in error.value.message


def test_gh_failure_that_is_not_a_missing_scope_keeps_its_message(monkeypatch, capsys):
    github = gateway_with_refused_pr_read(monkeypatch, "HTTP 502: Bad Gateway")

    exit_code, _, err = run_cli(monkeypatch, capsys, github, str(PR))

    assert exit_code == 1
    assert err == "PR #123: failed at step `read PR`: GitHub CLI failed with exit code 1: HTTP 502: Bad Gateway\n"


def test_missing_scope_message_falls_back_when_the_wording_is_not_recognized():
    assert missing_scope_message("HTTP 403: Resource not accessible by personal access token") is None
    # The signal without a scope list: nothing to name, so the caller keeps today's text.
    assert missing_scope_message("Your token has not been granted the required scopes to execute this query.") is None


def test_missing_scope_message_names_every_listed_scope_when_no_single_one_is_enough():
    message = missing_scope_message(refused("a", "read:org") + ", " + refused("b", "read:discussion"))

    assert message is not None
    assert "`read:org`, `read:discussion`" in message
    assert "`project`, `repo`, `workflow`" in message  # what the token has



# --- Exit code 3 and the errors file (issue #330) ------------------------------------------------


def _changing_story(github):
    statuses = iter(["In review", "In implementation"])
    fetch_story = github.fetch_story
    github.fetch_story = lambda number: replace(fetch_story(number), status=next(statuses))


def test_cli_exits_3_when_the_only_failure_is_the_pr_changing_during_the_run(monkeypatch, capsys, tmp_path):
    github = FakeGitHub(pr(request(), codex_comment()))
    _changing_story(github)
    errors_file = tmp_path / "errors.json"

    exit_code, out, err = run_cli(monkeypatch, capsys, github, str(PR), "--json", "--errors-file", str(errors_file))

    assert exit_code == 3
    assert json.loads(out)["ok"] is False
    assert "failed at step `revalidate decision`" not in err  # --json keeps stderr empty
    saved = json.loads(errors_file.read_text())
    assert saved["dry_run"] is False
    assert [error["step"] for error in saved["errors"]] == ["revalidate decision"]
    assert github.pr_comments == []


def test_cli_exits_1_when_the_pr_change_comes_with_another_failure(monkeypatch, capsys):
    github = FakeGitHub(pr(request(), codex_comment()))
    _changing_story(github)
    broken = pr(request(), review_evidence_error="PR head changed while the PR timeline was being read")
    github.list_open_ready_prs = lambda: (7, PR)
    fetch = github.fetch_context
    github.fetch_context = lambda number: broken if number == 7 else fetch(number)

    exit_code, out, _ = run_cli(monkeypatch, capsys, github, "--all", "--json")

    assert exit_code == 1
    assert [error["step"] for error in json.loads(out)["errors"]] == ["read PR", "revalidate decision"]


@pytest.mark.parametrize("arguments", [(), ("12x",), ("--all", "5")])
def test_cli_exits_1_for_a_failure_before_any_pr_is_read(monkeypatch, capsys, tmp_path, arguments):
    github = FakeGitHub(pr(request(), codex_comment()))
    errors_file = tmp_path / "errors.json"

    exit_code, _, _ = run_cli(monkeypatch, capsys, github, *arguments, "--errors-file", str(errors_file))

    assert exit_code == 1
    assert json.loads(errors_file.read_text())["errors"][0]["pr"] is None
