"""The whole dispatcher run uses the code of its start commit (issue #1038).
"""

# A session leaves its story branch checked out. The tests run the real
# ``scripts/dispatcher-invoke.sh`` from a throwaway git copy (the fixture of
# ``tests/test_dispatcher_hpw_pin.py``) in which ``dispatcher-invoke.sh``, a sourced library, the
# usage-limit, merge and cleanup scripts and ``.claude/commands/implement.md`` print a marker:
# ``main-code`` on the start commit, ``branch-code`` on the story branch a stub session switches to.
# ``HPW_BIN`` is left unset, so the run makes its copy of the start commit.

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

import tests.dispatcher_fakes as fakes
from tests.dispatcher_fakes import FAKE_PHASE, needs_tools
from tests.test_dispatcher_hpw_pin import copy as hpw_copy, git  # noqa: F401

pytestmark = needs_tools

FIRST, NEXT = 700, 701
BRANCH = f"claude/issue-{NEXT}-story"
PROMPT_MARKER = "start-commit-pin prompt marker"


def write_markers(repo: Path, marker: str) -> None:
    log = 'echo "{what} ' + marker + '" >> "$MOCK_DIR/markers.log"\n'
    invoke = repo / "scripts" / "dispatcher-invoke.sh"
    text = invoke.read_text(encoding="utf-8")
    head = "\n{\n"
    invoke.write_text(text.replace(head, head + log.format(what="invoke"), 1), encoding="utf-8", newline="\n")
    with (repo / "scripts" / "lib" / "limits.sh").open("a", encoding="utf-8", newline="\n") as f:
        f.write(log.format(what="lib"))
    usage = repo / "scripts" / "dispatcher-usage-limit.sh"
    first, rest = usage.read_text(encoding="utf-8").split("\n", 1)
    usage.write_text(first + "\n" + log.format(what="usage-limit") + rest, encoding="utf-8", newline="\n")
    for phase in ("merge", "cleanup"):
        stub = FAKE_PHASE.replace("PHASE_NAME", phase).replace("\n", "\n" + log.format(what=phase), 1)
        (repo / "scripts" / f"dispatcher-{phase}.sh").write_text(stub, encoding="utf-8", newline="\n")
    with (repo / ".claude" / "commands" / "implement.md").open("a", encoding="utf-8", newline="\n") as f:
        f.write(f"\n{PROMPT_MARKER} {marker}\n")


@pytest.fixture
def copy(hpw_copy, monkeypatch):
    """The hpw-pin copy, with markers on main and on the story branch; merge and cleanup unset."""
    repo = hpw_copy
    write_markers(repo, "main-code")
    git(repo, "commit", "-q", "-am", "main markers")
    git(repo, "switch", "-q", "-c", BRANCH)
    write_markers(repo, "branch-code")
    git(repo, "commit", "-q", "-am", "branch markers")
    git(repo, "switch", "-q", "main")
    pinned_run_tree = fakes.run_tree

    def run_tree_with_default_scripts(cmd, *, env, **kwargs):
        env = {k: v for k, v in env.items() if k not in ("MERGE_SCRIPT", "CLEANUP_SCRIPT")}
        return pinned_run_tree(cmd, env=env, **kwargs)

    monkeypatch.setattr(fakes, "run_tree", run_tree_with_default_scripts)
    return repo


def switch(repo: Path) -> str:
    return f'git -C "{repo.as_posix()}" switch -q "{BRANCH}"\n'


def markers(d, what: str) -> list[str]:
    path = d.mock / "markers.log"
    lines = path.read_text().splitlines() if path.exists() else []
    return [line.split()[1] for line in lines if line.split()[0] == what]


def dispatcher(tmp_path) -> fakes.Dispatcher:
    d = (tmp_path / "fx").mkdir() or fakes.Dispatcher(tmp_path / "fx")
    # The child PATH holds only the fake bin and the system dirs; give scripts/hpw its `python`.
    python = d.bin / "python"
    python.write_text(f'#!/bin/sh\nexec "{Path(sys.executable).as_posix()}" "$@"\n')
    python.chmod(0o755)
    return d


def pinned_env(d, **env) -> dict[str, str]:
    return {"HPW_BIN": "", "FAKE_HPW": (d.bin / "hpw").as_posix(), **env}


def two_stories(tmp_path, first_session: str, failed_session: str | None = None):
    """Story 700 then, after the restart, story 701; the first session runs ``first_session``."""
    pins = tmp_path / "pins"
    pins.mkdir()
    d = dispatcher(tmp_path)
    for story, pr in ((FIRST, 970), (NEXT, 971)):
        d.add_story(story, "Ready to implement")
        d.add_pr(pr, story)
    d.schedule(("implement", FIRST), ("implement", NEXT), ("idle",))
    d.on_session("implement", first_session)
    if failed_session:
        d.on_failed_session("implement", failed_session)
    proc = d.run(env=pinned_env(d, TMPDIR=pins.as_posix()))
    return d, proc, pins


def test_ac1_ac3_the_restart_and_the_next_prompt_are_the_start_commits(tmp_path, copy):
    d, proc, _ = two_stories(tmp_path, switch(copy))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [f"implement {FIRST}", f"implement {NEXT}"]
    branch = subprocess.run(["git", "branch", "--show-current"], cwd=copy, capture_output=True, text=True)
    assert branch.stdout.strip() == BRANCH  # the first session left the story branch checked out
    assert markers(d, "invoke") == ["main-code"] * 3  # first process and the restart after each story (#1216)
    assert markers(d, "lib") == ["main-code"] * 3
    prompts = [call["stdin"] for call in d.claude_calls]
    assert len(prompts) == 2
    assert all(f"{PROMPT_MARKER} main-code" in p and "branch-code" not in p for p in prompts)


def test_ac2_merge_cleanup_and_usage_limit_scripts_are_the_start_commits(tmp_path, copy):
    d = dispatcher(tmp_path)
    d.add_story(500, "In review", executor="codex")
    d.add_pr(900, 500, owned=True)
    d.session_sets_status("review", 500, "Mergeable")
    with (d.mock / "on_review.sh").open("a", encoding="utf-8", newline="\n") as f:
        f.write(switch(copy))
    proc = d.resume(seq="0,1,1", env=pinned_env(d))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == ["review 900"]
    assert d.phases == ["merge 900", "cleanup 500"]
    branch = subprocess.run(["git", "branch", "--show-current"], cwd=copy, capture_output=True, text=True)
    assert branch.stdout.strip() == BRANCH  # the review session left the story branch checked out
    assert markers(d, "merge") == ["main-code"]
    assert markers(d, "cleanup") == ["main-code"]
    assert markers(d, "usage-limit") and set(markers(d, "usage-limit")) == {"main-code"}
    assert d.usage_count == 1  # the copy's usage-limit script keeps its state in the run's state folder


def test_ac4_ac6_the_session_and_the_hand_off_use_the_checkout_and_the_copy_outlives_the_restart(
        tmp_path, copy):
    first = switch(copy) + 'touch "$MOCK_DIR/fail_implement"\n'
    second = (f'pwd > "$MOCK_DIR/cwd.log"\n'
              f'ls "{(tmp_path / "pins").as_posix()}"/*/scripts/dispatcher-invoke.sh > "$MOCK_DIR/copies.log"\n')
    d, proc, pins = two_stories(tmp_path, first, second)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert d.sessions == [f"implement {FIRST}", f"implement {NEXT}"]
    assert markers(d, "invoke") == ["main-code", "main-code"]
    assert Path((d.mock / "cwd.log").read_text().strip()).resolve() == copy.resolve()  # AC 4
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=copy, capture_output=True, text=True).stdout
    state = next(line for c in d.posted(NEXT) for line in c.splitlines()
                 if line.startswith("State of in-progress work:"))
    assert f"branch {BRANCH}" in state and head[:7] in state  # the hand-off read the checkout
    for call in d.claude_calls:  # a session gets neither the checkout root nor the state folders
        assert not {"DISPATCH_CHECKOUT_ROOT", "DISPATCH_HPW_PIN_DIR", "DISPATCHER_STATE_DIR",
                    "USAGE_LIMIT_STATE_DIR", "ALLOWANCE_STATE_DIR"} & set(call["env"])
    assert len((d.mock / "copies.log").read_text().split()) == 1  # AC 6: present after the restart
    assert list(pins.iterdir()) == []  # removed at the final exit


def test_ac5_no_copy_runs_no_session_and_no_script(tmp_path, copy):
    not_a_dir = tmp_path / "file"
    not_a_dir.write_text("")
    d = dispatcher(tmp_path)
    d.add_story(FIRST, "Ready to implement")
    d.schedule(("implement", FIRST), ("idle",))
    proc = d.run(env=pinned_env(d, TMPDIR=not_a_dir.as_posix()))

    assert proc.returncode == 1
    assert d.sessions == []
    assert "cannot pin hpw to the run's start commit" in proc.stderr
    lines = (d.mock / "markers.log").read_text().splitlines()
    assert lines == ["invoke main-code"]  # the first process only: no library or script ran from the checkout
