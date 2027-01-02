"""The scopes of `PROJECT_TOKEN` are listed in one place and everything else points to it (issue #329)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from headless_pr_workflow.codex_review_bookkeeping import APP_PERMISSIONS_DOC, TOKEN_SCOPES_DOC


REPO_ROOT = Path(__file__).resolve().parents[1]
TOKEN_DOC = "docs/DISPATCHER-CONFIG.md"
TOKEN_HEADING = "## GitHub Token — `PROJECT_TOKEN`"
TOKEN_ANCHOR = "DISPATCHER-CONFIG.md#github-token--project_token"
REQUIRED_SCOPES = {"repo", "project", "workflow", "read:org"}
POINTING_FILES = [
    "README.md",
    "docs/HEADLESS-PR-WORKFLOW.md",
    ".github/workflows/codex-review-bookkeeping.yml",
    "scripts/dispatcher-invoke.sh",
]
SCOPE_NAME = re.compile(r"`((?:read:|write:|admin:)?(?:repo|project|workflow|org|discussion))`")


def read(path: str) -> str:
    return (REPO_ROOT / path).read_text(encoding="utf-8")


def token_section() -> str:
    text = read(TOKEN_DOC)
    start = text.index(TOKEN_HEADING + "\n")
    end = text.find("\n## ", start + len(TOKEN_HEADING))
    return text[start : end if end != -1 else len(text)]


def scope_rows(text: str) -> dict[str, str]:
    """Rows of a `| Scope | Reason |` table: scope name -> reason."""

    rows = re.findall(r"^\| `([^`|]+)` \| ([^|\n]+) \|$", text, flags=re.MULTILINE)
    return {scope: reason.strip() for scope, reason in rows}


def test_token_section_lists_the_four_scopes_each_with_a_reason():
    rows = scope_rows(token_section())

    assert set(rows) == REQUIRED_SCOPES
    assert all(rows.values())
    assert "PR read" in rows["read:org"]


def test_dispatcher_config_has_exactly_one_scope_list():
    text = read(TOKEN_DOC)

    assert text.count(TOKEN_HEADING + "\n") == 1
    assert "## GitHub Authentication Token" not in text
    assert len(re.findall(r"^\| Scope \|", text, flags=re.MULTILINE)) == 1
    assert not re.search(r"^\|.*scopes? \|$", text, flags=re.MULTILINE | re.IGNORECASE)


@pytest.mark.parametrize("path", [TOKEN_DOC, *POINTING_FILES])
def test_read_project_is_not_given_as_a_scope_of_the_token(path):
    assert "read:project" not in read(path)


@pytest.mark.parametrize("path", POINTING_FILES)
def test_other_places_point_to_the_token_section_instead_of_listing_scopes(path):
    text = read(path)
    mentions = [line for line in text.splitlines() if "PROJECT_TOKEN" in line and "secrets.PROJECT_TOKEN" not in line]

    assert "DISPATCHER-CONFIG.md" in text and "GitHub Token — `PROJECT_TOKEN`" in text
    assert mentions, f"{path} does not mention PROJECT_TOKEN"
    for line in mentions:
        assert SCOPE_NAME.findall(line) == [], f"{path} names a scope next to PROJECT_TOKEN: {line.strip()}"


@pytest.mark.parametrize("path", ["README.md", "docs/HEADLESS-PR-WORKFLOW.md"])
def test_markdown_pointers_link_to_the_section_anchor(path):
    assert TOKEN_ANCHOR in read(path)


def test_readme_names_the_bookkeeping_workflow_as_a_user_of_the_secret():
    (row,) = [line for line in read("README.md").splitlines() if line.startswith("| `PROJECT_TOKEN` |")]

    assert ".github/workflows/codex-review-bookkeeping.yml" in row


def test_the_error_message_names_a_section_that_exists():
    path, _, heading = TOKEN_SCOPES_DOC.partition(" → ")

    assert path == TOKEN_DOC
    assert heading.strip('"') == TOKEN_HEADING.removeprefix("## ")


# ── Issue #666 (AC 10): the final state of the token split ───────────────────


def _app_section() -> str:
    text = read(TOKEN_DOC)
    start = text.index("## GitHub App — the account of the automation (ADR-016)\n")
    end = text.find("\n## ", start + 10)
    return text[start : end if end != -1 else len(text)]


def test_666_the_docs_name_the_app_for_non_board_calls_and_project_token_for_the_board():
    app = _app_section()
    assert "Until the Feature" not in app  # the planned-state text is gone
    assert "The App takes every non-board call" in app
    assert "`PROJECT_TOKEN` takes every board read and write" in app
    assert "the PO's own sessions and the Codex review bookkeeping job" in app
    assert "with no Projects permission" in app
    assert "Administration | Read-only" in app
    assert "Projects |" not in app  # no Projects permission row
    token = token_section()
    assert "every Projects v2 board read and write" in token
    assert "the PO's own sessions and of the Codex review bookkeeping job" in token
    config = read(TOKEN_DOC)
    assert "Dispatcher sessions use `PROJECT_TOKEN`" not in config
    assert "GH_TOKEN: ${{ secrets.PROJECT_TOKEN }}` and `scripts/lib/claude-session.sh` removes only" not in config


def test_666_the_readme_row_names_the_same_users():
    row = next(line for line in read("README.md").splitlines() if line.startswith("| `PROJECT_TOKEN` |"))
    assert "board" in row and "PO's own sessions" in row and "codex-review-bookkeeping.yml" in row
    assert "App" in row


# ── Issue #893 (AC 6): the bookkeeping job's thread resolution takes the App's token ──────────


def test_893_the_docs_give_the_thread_resolution_to_the_app_and_the_rest_of_the_job_to_project_token():
    token = token_section()
    assert "except that job's review-thread resolution, which takes the GitHub App's installation token" in token
    assert "hands it to that step alone as `HPW_THREAD_RESOLVE_TOKEN`" in token
    assert "never falls back to `PROJECT_TOKEN` for the resolution" in token
    assert "The Codex review bookkeeping job resolves review threads with this token" not in token
    (row,) = [line for line in token.splitlines() if line.startswith("| Review-thread resolution (`resolveReviewThread`) |")]
    assert "The App's installation token" in row and "`HPW_THREAD_RESOLVE_TOKEN`" in row
    assert "Pull requests: Read and write" in row
    app = _app_section()
    assert "**the App's token takes the bookkeeping job's `resolveReviewThread`**" in app
    assert "`CODEX_BOOKKEEPING_LOGIN` is the `PROJECT_TOKEN` account, unchanged by issue #893" in app


def test_893_the_error_message_names_a_section_that_exists():
    path, _, heading = APP_PERMISSIONS_DOC.partition(" → ")

    assert path == TOKEN_DOC
    assert f"\n## {heading.strip(chr(34))}" in read(TOKEN_DOC)
    assert "| Pull requests | Read and write |" in _app_section()


def test_893_the_workflow_doc_names_the_app_token_for_the_thread_resolution():
    text = read("docs/HEADLESS-PR-WORKFLOW.md")
    assert "The thread resolution alone (`resolveReviewThread`) takes the GitHub App's installation token" in text
    assert "`HPW_THREAD_RESOLVE_TOKEN`" in text


def test_893_the_trial_closure_reading_names_the_bot_resolver_and_keeps_the_old_limit():
    text = read("docs/NORMAL-FLOW-TRIAL.md")
    closure = text[text.index("## Closure reading\n") :]
    assert "Issue #893 moves the job's thread resolutions to the App identity; until then" not in closure
    assert "a thread it resolved after that change shows a Bot as its resolver" in closure
    assert "is automatic by this rule alone, with no log line" in closure
    assert "For a thread resolved before issue #893 merged" in closure and "[THREAD RESOLVED]" in closure
    assert "closure may proceed with this limit named for those resolutions" in closure


# ── Issue #1221: the short lane reads repository variables with the App's token ──


def test_1221_the_app_permissions_grant_variables_read_for_the_short_lane():
    app = _app_section()
    row = next(line for line in app.splitlines() if line.startswith("| Variables |"))
    assert "| Read-only |" in row
    assert "DISPATCHER_SHORT_LANE" in row and "DISPATCHER_ENABLED" in row
    assert "actions/variables" in row
    assert "Variables: Read-only" in read(TOKEN_DOC).split("## GitHub App")[0]
