"""The short lane beside a running ``/implement`` session, through the real ``scripts/dispatcher-invoke.sh`` (#1221).
"""

# Each test runs ``/implement #STORY`` with the fakes of ``tests/dispatcher_fakes.py``. The fake session holds
# (``claude_holds``) until the test's release condition, so the lane (``scripts/dispatcher-short-lane.sh``,
# ``SHORT_LANE_INTERVAL_SECONDS=1``) runs its passes while the session runs. A ``gh`` wrapper answers the
# repository-variable reads (``var_<NAME>`` files: the value, ``!unreadable`` for a failed read, no file for a
# missing variable) and hands every other call to the fake ``gh``.

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

import tests.dispatcher_fakes as fakes
from tests.dispatcher_fakes import Dispatcher, needs_tools
from tests.test_dispatcher_hpw_pin import copy as hpw_copy, git  # noqa: F401
from tests.test_dispatcher_start_commit_pin import BRANCH, copy, dispatcher, markers, pinned_env, switch  # noqa: F401

pytestmark = needs_tools

STORY, STORY_PR = 700, 970
READY, READY_PR = 600, 960
STREAM = ({"type": "system", "subtype": "init", "apiKeySource": "none", "model": "fake"},
          {"type": "result", "subtype": "success", "is_error": False, "num_turns": 2, "duration_ms": 3000,
           "result": "done", "usage": {"input_tokens": 10, "output_tokens": 5}})
VARIABLES_WRAPPER = r"""#!/usr/bin/env bash
for arg in "$@"; do
    case "$arg" in
        repos/*/actions/variables/*)
            name="${arg##*/}"; echo "variable $name" >> "$MOCK_DIR/variables.log"
            f="$MOCK_DIR/var_$name"
            [[ -f "$f" ]] || { echo "gh: Not Found (HTTP 404)" >&2; exit 1; }
            [[ "$(cat "$f")" != '!unreadable' ]] || { echo "gh: Server Error (HTTP 500)" >&2; exit 1; }
            jq -n --arg n "$name" --arg v "$(cat "$f")" '{name: $n, value: $v}'; exit 0 ;;
    esac
done
exec bash "$(dirname "$0")/gh-fake" "$@"
"""


def lane_world(tmp_path: Path, d: Dispatcher | None = None, *, pause: str | None = "true",
               lane: str | None = None) -> Dispatcher:
    """Story STORY to implement, and story READY whose PR READY_PR becomes ready while the session runs."""

    d = d or Dispatcher(tmp_path)
    real = d.bin / "gh"
    real.rename(d.bin / "gh-fake")
    real.write_text(VARIABLES_WRAPPER, encoding="utf-8", newline="\n")
    real.chmod(0o755)
    set_variable(d, "DISPATCHER_ENABLED", pause)
    set_variable(d, "DISPATCHER_SHORT_LANE", lane)
    d.add_story(STORY, "Ready to implement")
    d.add_pr(STORY_PR, STORY)
    d.add_story(READY, "Mergeable")
    d.add_pr(READY_PR, READY, draft=True, owned=True)
    d.claude_stream(*STREAM)
    d.claude_holds()
    # While the session runs, READY_PR becomes ready to merge.
    d.on_session("implement", ready_script())
    (d.mock / "on_merge.sh").write_text(merged_script(), encoding="utf-8", newline="\n")
    return d


def merged_script() -> str:
    """What a real merge leaves: READY_PR merged and closed, and the story it closes closed."""

    return (f"jq 'map(if .number == {READY_PR} then .state = \"closed\" | .merged_at = \"2026-10-13T09:45:00Z\" "
            f"else . end)' \"$MOCK_DIR/pulls.json\" > \"$MOCK_DIR/p.tmp\" && mv \"$MOCK_DIR/p.tmp\" \"$MOCK_DIR/pulls.json\"\n"
            f"jq '.state = \"closed\"' \"$MOCK_DIR/issue_{READY}.json\" > \"$MOCK_DIR/i.tmp\" "
            f"&& mv \"$MOCK_DIR/i.tmp\" \"$MOCK_DIR/issue_{READY}.json\"\n")


def ready_script() -> str:
    return (f"jq 'map(if .number == {READY_PR} then .draft = false else . end)' \"$MOCK_DIR/pulls.json\" "
            f"> \"$MOCK_DIR/p.tmp\" && mv \"$MOCK_DIR/p.tmp\" \"$MOCK_DIR/pulls.json\"\n")


def set_variable(d: Dispatcher, name: str, value: str | None) -> None:
    path = d.mock / f"var_{name}"
    if value is None:
        path.unlink(missing_ok=True)
    else:
        path.write_text(value, encoding="utf-8")


def release_on(d: Dispatcher, phase: str) -> None:
    """The session ends once the lane ran ``phase`` (merge or cleanup)."""

    with (d.mock / f"on_{phase}.sh").open("a", encoding="utf-8", newline="\n") as f:
        f.write('touch "$MOCK_DIR/claude_release"\n')


def release_after(d: Dispatcher, lines: int, needle: str) -> None:
    """The session ends once the lane's log holds ``lines`` lines containing ``needle`` (a watcher in the session)."""

    watcher = (f'( for _ in $(seq 600); do [[ $(grep -c -- "{needle}" "$RUNNER_TEMP/short-lane/77.log" 2>/dev/null '
               f'|| true) -ge {lines} ]] && break; sleep 0.1; done; touch "$MOCK_DIR/claude_release" ) &\n')
    with (d.mock / "on_implement.sh").open("a", encoding="utf-8", newline="\n") as f:
        f.write(watcher)


def lane_env(tmp_path: Path, **extra: str) -> dict[str, str]:
    return {"SHORT_LANE_INTERVAL_SECONDS": "1", "RUNNER_TEMP": tmp_path.as_posix(), "GITHUB_RUN_ID": "77", **extra}


def lane_log(tmp_path: Path) -> list[str]:
    path = tmp_path / "short-lane" / "77.log"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def run_story(d: Dispatcher, tmp_path: Path, **env: str):
    return d.run_issue(STORY, env={**lane_env(tmp_path), **env})


def test_ac1_the_lane_merges_and_cleans_up_a_pr_that_becomes_ready_during_the_session(tmp_path):
    d = lane_world(tmp_path)
    release_on(d, "cleanup")

    proc = run_story(d, tmp_path)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.phases == ["merge 960", "cleanup 600"]
    assert d.sessions == [f"implement {STORY}"]  # the lane started no model session
    seq = d.sequence
    assert seq.index(f"session implement {STORY}") < seq.index("merge 960") < seq.index("cleanup 600")
    out = proc.stdout
    # The lane has exited before the run goes on after the session, and the run goes on as today.
    assert out.index("[SHORT LANE] the lane has ended") < out.index(f"/implement completed for #{STORY}")
    assert f"[HANDOFF] #{STORY}: handed to the Codex review loop" in out
    assert "[SHORT LANE] PR #960: [RESUME] #600: /merge PR #960" in out
    assert d.usage_count == 1  # the lane counts no session


def comment_script(number: int, body: str) -> str:
    """Shell lines for a session hook: the dispatcher's account adds ``body`` as a comment on ``number``."""

    return (f'f="$MOCK_DIR/comments_{number}.json"; [[ -f "$f" ]] || echo "[]" > "$f"\n'
            f'jq --arg b "$MOCK_BOT" --arg body {json.dumps(body)} \'. + [{{user: {{login: $b}}, body: $body, '
            f'created_at: "2026-10-13T09:40:00Z"}}]\' "$f" > "$f.tmp" && mv "$f.tmp" "$f"\n')


@pytest.mark.parametrize("change, reason", [
    ('echo false > "$MOCK_DIR/var_DISPATCHER_ENABLED"\n', "paused"),
    ("FAILURE_STOP", "failure-stop"),
])
def test_ac2_the_pause_switch_and_the_failure_stop_read_live_refuse_the_lanes_merge(tmp_path, change, reason):
    from headless_pr_workflow.dispatcher.failure_stop import stop_marker

    d = lane_world(tmp_path)
    if change == "FAILURE_STOP":
        change = comment_script(STORY, stop_marker(STORY, 1000))
    with (d.mock / "on_implement.sh").open("a", encoding="utf-8", newline="\n") as f:
        f.write(change)
    release_after(d, 2, f"no pass: {reason}")

    proc = run_story(d, tmp_path)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "[SHORT LANE] PR #960: [RESUME]" not in proc.stdout  # the lane merged nothing after the change
    assert d.phases == []
    log = lane_log(tmp_path)
    assert any(f"no pass: {reason}: " in line for line in log), log  # the lane's log says why


@pytest.mark.parametrize("env", [{"USAGE_LIMIT_SESSIONS_PER_DAY": "1"}, {"ALLOWANCE_SEQ": "0,1"}],
                         ids=["daily-limit", "reserve"])
def test_ac3_the_runs_start_checks_still_refuse_while_the_lane_runs(tmp_path, env):
    d = lane_world(tmp_path)
    d.add_story(701, "Ready to implement")
    release_on(d, "cleanup")
    d.schedule(("implement", STORY), ("implement", 701), ("idle",))
    seq = env.pop("ALLOWANCE_SEQ", "0")

    proc = d.run(seq=seq, env={**lane_env(tmp_path), **env})

    assert d.phases == ["merge 960", "cleanup 600"], proc.stdout + proc.stderr
    assert d.sessions == [f"implement {STORY}"]  # the check refused 701; the lane started no story
    assert d.usage_count == 1  # the daily count holds the one session, none of the lane


def at_work_during_session(d: Dispatcher, issue: int, pr: int, body: str = "") -> None:
    """Story ``issue`` gets a draft PR ``pr`` that holds a WIP place while the session runs (before READY_PR is ready)."""

    d.add_session_at_work(issue, pr, body=body)
    pulls = d._read("pulls.json")
    entry = next(p for p in pulls if p["number"] == pr)
    d._write("pulls.json", [p for p in pulls if p["number"] != pr])
    d.on_session("implement", f"jq --argjson pr '{json.dumps(entry)}' '. + [$pr]' \"$MOCK_DIR/pulls.json\" "
                              f"> \"$MOCK_DIR/p.tmp\" && mv \"$MOCK_DIR/p.tmp\" \"$MOCK_DIR/pulls.json\"\n" + ready_script())


FILES = "## Files affected\n- `scripts/x.sh`\n"


@pytest.mark.parametrize("check", ["file-overlap", "story-limit"])
def test_ac3_the_invoke_pre_flight_still_refuses_a_start_while_the_lane_runs(tmp_path, check):
    d = lane_world(tmp_path)
    d.add_story(701, "Ready to implement", body=FILES)
    if check == "file-overlap":
        d.add_session_at_work(800, 980, body=FILES)  # owns scripts/x.sh before the run; #700 declares no files
    else:
        at_work_during_session(d, 800, 980)  # with WIP limit 1, #701 finds the limit reached after the session
    release_on(d, "cleanup")
    d.schedule(("implement", STORY), ("implement", 701), ("idle",))

    limit = {"WIP_LIMIT_IMPLEMENTATION": "1"} if check == "story-limit" else {}
    proc = d.run(env={**lane_env(tmp_path), **limit})

    out = proc.stdout + proc.stderr
    assert d.phases == ["merge 960", "cleanup 600"], out
    assert d.sessions == [f"implement {STORY}"], out  # the check refused 701; the lane started no story
    assert ("FAIL: File overlap detected" if check == "file-overlap" else "FAIL: WIP limit reached") in out
    assert d.usage_count == 1  # the daily count holds the one session, none of the lane


def test_ac3_the_dependency_check_still_refuses_a_start_while_the_lane_runs(tmp_path):
    from tests.test_dispatcher_scheduler import deps, epic, feature, issue

    d = lane_world(tmp_path)
    d.add_story(701, "Ready to implement")
    release_on(d, "cleanup")
    waiting = {**issue(701, parent=10, ready=False, reasons=["blocked-by #900"]), "dependencies": deps(900)}
    d.schedule_from_facts({"result": "read", "epics": [epic(10)], "issues": [feature(20), waiting]})

    proc = run_story(d, tmp_path)  # after #700, the real scheduler rule decides on #701

    out = proc.stdout + proc.stderr
    assert d.phases == ["merge 960", "cleanup 600"], out
    assert d.sessions == [f"implement {STORY}"], out  # #701 waits for its open dependency; the lane started none
    assert "[SCHEDULER] idle" in out
    assert d.usage_count == 1


def test_ac4_a_pr_the_lane_merged_is_not_merged_again_by_the_resume_pass_after_the_session(tmp_path):
    d = lane_world(tmp_path)
    release_on(d, "cleanup")
    d.schedule(("implement", STORY), ("idle",))

    proc = d.run(env=lane_env(tmp_path))  # the scheduled run takes the work in flight again after the story (#1216)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.phases == ["merge 960", "cleanup 600"]


def test_ac4_the_resume_pass_honours_the_merge_attempt_marker_the_lane_wrote(tmp_path):
    d = lane_world(tmp_path)
    d.fail("merge")
    (d.mock / "on_merge.sh").write_text("", encoding="utf-8")  # the merge failed: the PR stays open
    release_on(d, "merge")

    proc = d.run_issue(STORY, "--resume-pass-done", env=lane_env(tmp_path))
    again = d.resume(env=lane_env(tmp_path))

    assert d.phases == ["merge 960"], proc.stdout + again.stdout
    assert "/merge was already tried on PR #960" in again.stdout


def test_ac5_one_log_per_session_and_marked_run_log_lines(tmp_path):
    d = lane_world(tmp_path)
    release_on(d, "cleanup")

    proc = run_story(d, tmp_path)

    log = lane_log(tmp_path)
    assert log and all(line.startswith("[SHORT LANE] ") for line in log)
    assert "[SHORT LANE] PR #960: [RESUME] #600: /merge PR #960" in log
    lane_lines = [line for line in proc.stdout.splitlines() if line.startswith("[SHORT LANE]")]
    assert lane_lines == log  # every line the lane adds to the run log is marked, and kept in its log
    assert "done" in proc.stdout.splitlines()  # the session's own line is unchanged
    assert f"[SESSION] /implement #{STORY} on sonnet: success" in proc.stderr


def test_ac6_the_lane_runs_the_start_copys_merge_script_not_the_sessions_change(tmp_path, copy):
    d = lane_world(tmp_path, dispatcher(tmp_path))
    with (d.mock / "on_implement.sh").open("a", encoding="utf-8", newline="\n") as f:
        f.write(switch(copy))  # the session checks out a branch whose scripts/dispatcher-merge.sh is changed
    release_on(d, "cleanup")

    proc = d.run_issue(STORY, env=pinned_env(d, **lane_env(tmp_path)))

    assert d.phases == ["merge 960", "cleanup 600"], proc.stdout + proc.stderr
    assert markers(d, "merge") == ["main-code"] and markers(d, "cleanup") == ["main-code"]
    assert subprocess.run(["git", "branch", "--show-current"], cwd=copy, capture_output=True,
                          text=True).stdout.strip() == BRANCH


@pytest.mark.parametrize("value", ["false", "!unreadable"])
def test_ac7_a_lane_switched_off_or_unreadable_runs_no_pass(tmp_path, value):
    d = lane_world(tmp_path, lane=value)
    release_after(d, 1 if value == "false" else 2, "no pass: variable-")

    proc = run_story(d, tmp_path)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "[SHORT LANE] PR #960: [RESUME]" not in proc.stdout
    assert "Checking for resumable work" not in "\n".join(lane_log(tmp_path))  # no pass ran
    reason = "variable-false" if value == "false" else "variable-unreadable"
    assert any(f"no pass: {reason}: DISPATCHER_SHORT_LANE" in line for line in lane_log(tmp_path))
    if value == "false":
        assert "[SHORT LANE] the lane ends: DISPATCHER_SHORT_LANE is false" in lane_log(tmp_path)


def test_ac7_the_variable_set_false_during_the_session_stops_the_next_pass(tmp_path):
    d = lane_world(tmp_path)
    d.on_session("implement", "")  # READY_PR stays a draft: each pass finds nothing to merge
    (d.mock / "on_implement.sh").write_text(
        '( for _ in $(seq 600); do grep -q "Resume pass finished" "$RUNNER_TEMP/short-lane/77.log" 2>/dev/null && break;'
        ' sleep 0.1; done; echo false > "$MOCK_DIR/var_DISPATCHER_SHORT_LANE" ) &\n', encoding="utf-8", newline="\n")
    release_after(d, 1, "the lane ends")

    proc = run_story(d, tmp_path)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    log = lane_log(tmp_path)
    assert sum("Resume pass finished" in line for line in log) >= 1
    assert log.index("[SHORT LANE] the lane ends: DISPATCHER_SHORT_LANE is false") > max(
        i for i, line in enumerate(log) if "Resume pass finished" in line)


def test_the_workflow_uploads_the_lane_log_always():
    text = (fakes.REPO_ROOT / ".github" / "workflows" / "dispatcher.yml").read_text(encoding="utf-8")
    step = text[text.index("name: short-lane-log") - 400:text.index("name: short-lane-log") + 200]
    assert "actions/upload-artifact@" in step and "if: always()" in step
    assert "${{ runner.temp }}/short-lane" in step
