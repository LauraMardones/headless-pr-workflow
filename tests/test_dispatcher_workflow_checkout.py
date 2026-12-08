"""Workflow contract for git authentication in dispatcher sessions (issue #337, AC3).

Reads .github/workflows/dispatcher.yml as text, the way
tests/test_dispatcher_workflow_allowance.py does. PyYAML is not a dev
dependency, so steps are split on their ``- name:`` lines.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKFLOW = REPO_ROOT / ".github" / "workflows" / "dispatcher.yml"

STEP_RE = re.compile(r"^      - name: (.+)$", re.MULTILINE)
GIT_AUTH_STEP = "Configure git to authenticate through gh"
GIT_IDENTITY_STEP = "Set the git commit identity"
IDENTITY = "hpw-automation[bot] <359569321+hpw-automation[bot]@users.noreply.github.com>"


def steps() -> list[tuple[str, str]]:
    text = WORKFLOW.read_text()
    matches = list(STEP_RE.finditer(text))
    out = []
    for i, m in enumerate(matches):
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        out.append((m.group(1).strip(), text[m.start():end]))
    return out


def step(name: str) -> str:
    for n, body in steps():
        if n == name:
            return body
    raise AssertionError(f"step {name!r} not found in {WORKFLOW}")


def step_if(body: str) -> str:
    m = re.search(r"^        if: (.+)$", body, re.MULTILINE)
    assert m, body
    return m.group(1).strip()


def run_text(body: str) -> str:
    if "        run:" not in body:
        return ""
    # A job's last step runs on to the next job's header or comment (issue #661).
    return re.split(r"^  \S", body.split("        run:", 1)[1], maxsplit=1, flags=re.MULTILINE)[0]


def test_checkout_keeps_no_credentials_and_full_history():
    body = step("Checkout")
    assert "        with:" in body, body
    assert re.search(r"^          persist-credentials: false$", body, re.MULTILINE), body
    assert re.search(r"^          fetch-depth: 0$", body, re.MULTILINE), body


def test_checkout_has_no_token_input():
    body = step("Checkout")
    assert not re.search(r"^          token:", body, re.MULTILINE), body
    assert "secrets." not in body, body


APP_TOKEN = "GH_TOKEN: ${{ steps.app-token.outputs.token }}"
BOARD_ONLY = "HPW_BOARD_TOKEN: ${{ secrets.PROJECT_TOKEN }}"
APP_STEPS = (
    "Run dispatcher poll",
    "Configure git to authenticate through gh",
    "Run dispatcher invoke",
    "Check the dispatch trigger",
    "Retry actionable Slack notifications",
)


def test_git_auth_step_runs_gh_setup_git_with_the_app_token():
    body = step(GIT_AUTH_STEP)
    assert "        env:\n          " + APP_TOKEN + "\n" in body, body
    assert re.search(r"^        run: bash scripts/dispatcher-workflow-step.sh git-auth\s*$", body, re.MULTILINE), body
    script = (REPO_ROOT / "scripts" / "dispatcher-workflow-step.sh").read_text(encoding="utf-8")
    assert "gh auth setup-git" in script


def test_ac1_each_non_board_step_runs_with_the_app_token():
    names = [n for n, _ in steps()]
    for name in APP_STEPS:
        assert name in names, name
        body = step(name)
        env_block = body.split("        run:", 1)[0]
        assert APP_TOKEN in env_block, name
        assert "GH_TOKEN: ${{ secrets." not in env_block, name


def test_ac1_project_token_is_only_the_board_writers_and_the_board_only_variable():
    # Every `secrets.PROJECT_TOKEN` in dispatcher.yml and board-status.yml is the GH_TOKEN of a board
    # writer job or the HPW_BOARD_TOKEN of the poll and invoke steps of the dispatch job.
    workflows = REPO_ROOT / ".github" / "workflows"
    for path in (workflows / "dispatcher.yml", workflows / "board-status.yml"):
        found = []
        job = None
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.lstrip().startswith("#"):
                continue
            if re.match(r"^  [A-Za-z_-]+:\s*$", line):
                job = line.strip().rstrip(":")
            if "secrets.PROJECT_TOKEN" in line:
                found.append((job, line.strip()))
        for job, text in found:
            if job == "board-status":
                assert text == "GH_TOKEN: ${{ secrets.PROJECT_TOKEN }}", (path.name, text)
            else:
                assert job == "dispatch" and text == BOARD_ONLY, (path.name, job, text)
        if path.name == "board-status.yml":
            assert [j for j, _ in found] == ["board-status"]
        else:
            assert [j for j, _ in found] == ["dispatch", "dispatch", "board-status"]


def test_the_dispatch_job_has_no_job_level_token_and_names_both_logins():
    text = WORKFLOW.read_text(encoding="utf-8")
    job_env = text.split("  dispatch:", 1)[1].split("    steps:", 1)[0]
    assert "\n      GH_TOKEN:" not in job_env  # a job-level env cannot read steps.*; each step passes its own
    assert "DISPATCHER_LOGIN: hpw-automation[bot]" in job_env  # AC 7
    assert "CODEX_BOOKKEEPING_LOGIN: LauraMardones" in job_env
    assert "gh api user" not in text


def test_the_private_key_reaches_only_the_token_steps():
    for name, body in steps():
        if "APP_PRIVATE_KEY" in body:
            assert name in ("Create the App installation token", "Start the App token broker"), name


def test_git_auth_step_has_the_invoke_condition():
    assert step_if(step(GIT_AUTH_STEP)) == step_if(step("Run dispatcher invoke"))


def test_git_auth_step_runs_after_checkout_and_before_invoke():
    names = [n for n, _ in steps()]
    assert names.index("Checkout") < names.index(GIT_AUTH_STEP) < names.index("Run dispatcher invoke")


def test_no_step_writes_or_prints_a_secret_in_its_run_script():
    # A secret reaches a step only through its env: block; a run script that
    # names a secret could echo it or write it into git config.
    for name, body in steps():
        assert "secrets." not in run_text(body), (name, run_text(body))


def test_git_identity_step_runs_the_subcommand():
    body = step(GIT_IDENTITY_STEP)
    assert re.search(r"^        run: bash scripts/dispatcher-workflow-step.sh git-identity\s*$", body, re.MULTILINE), body
    assert "env:" not in body


def test_git_identity_step_has_the_invoke_condition():
    assert step_if(step(GIT_IDENTITY_STEP)) == step_if(step("Run dispatcher invoke"))


def test_git_identity_step_runs_after_checkout_and_before_invoke():
    names = [n for n, _ in steps()]
    assert names.index("Checkout") < names.index(GIT_IDENTITY_STEP) < names.index("Run dispatcher invoke")


def test_dispatcher_config_documents_the_git_identity():
    text = (REPO_ROOT / "docs" / "DISPATCHER-CONFIG.md").read_text()
    assert IDENTITY in text and GIT_IDENTITY_STEP in text
    assert "push token is unchanged" in text
