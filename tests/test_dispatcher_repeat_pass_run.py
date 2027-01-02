"""After a finished story the run takes the work in flight again before the next new story (issue #1216).

Drives the real ``scripts/dispatcher-invoke.sh`` in its scheduled form with the fakes in
``tests/dispatcher_fakes.py``. Work in flight appears during the first ``/implement`` session (the
session's side effect, ``on_session``), as when a PR becomes ready while the dispatcher is busy; the
run log (``d.sequence``) shows when the resume pass took it.
"""

from __future__ import annotations

import json

import pytest

from tests.dispatcher_fakes import BOT, Dispatcher, bookkeeping_marker, needs_tools

pytestmark = needs_tools

STORY = 700
OTHER = 701
PR = 970
MERGE_STORY = 20
MERGE_PR = 920
FIX_STORY = 30
FIX_PR = 930
FIX_HEAD = "f" * 40


@pytest.fixture
def d(tmp_path):
    return Dispatcher(tmp_path)


def two_stories(d: Dispatcher) -> None:
    """Two ready stories the scheduler chooses one after the other; /implement opens each one's PR."""
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY, opened_by_implement=True)
    d.add_story(OTHER, "Ready to implement")
    d.add_pr(PR + 1, OTHER, opened_by_implement=True)
    d.schedule(("implement", STORY), ("implement", OTHER), ("idle",))


def appears_during_first_implement(d: Dispatcher, pr: int) -> None:
    """Take PR ``pr`` (as ``add_pr`` left it) and its comments away, and put them back in the first /implement."""
    pulls = d._read("pulls.json")
    (d.mock / f"later_pr_{pr}.json").write_text(json.dumps(next(p for p in pulls if p["number"] == pr)),
                                                encoding="utf-8", newline="\n")  # fmt: skip
    d._write("pulls.json", [p for p in pulls if p["number"] != pr])
    comments = d.mock / f"comments_{pr}.json"
    if comments.exists():
        comments.rename(d.mock / f"later_comments_{pr}.json")
    script = d.mock / "on_implement.sh"
    before = script.read_text(encoding="utf-8") if script.exists() else ""
    d.on_session("implement", before + f"""
if [[ ! -f "$MOCK_DIR/appeared_{pr}" ]]; then
    touch "$MOCK_DIR/appeared_{pr}"
    jq --slurpfile pr "$MOCK_DIR/later_pr_{pr}.json" '. + $pr' "$MOCK_DIR/pulls.json" > "$MOCK_DIR/p.tmp" \\
        && mv "$MOCK_DIR/p.tmp" "$MOCK_DIR/pulls.json"
    [[ -f "$MOCK_DIR/later_comments_{pr}.json" ]] && cp "$MOCK_DIR/later_comments_{pr}.json" "$MOCK_DIR/comments_{pr}.json"
fi
""")


def ready_to_merge_during_first_story(d: Dispatcher) -> None:
    d.add_story(MERGE_STORY, "Mergeable")
    d.add_pr(MERGE_PR, MERGE_STORY)
    appears_during_first_implement(d, MERGE_PR)
    # The merge closes the PR and, through its "Closes #20", the story, as on GitHub.
    d.on_session("merge", f"""
jq 'map(if .number == {MERGE_PR} then .state = "closed" | .merged_at = "2026-10-13T11:00:00Z" else . end)' \\
    "$MOCK_DIR/pulls.json" > "$MOCK_DIR/p.tmp" && mv "$MOCK_DIR/p.tmp" "$MOCK_DIR/pulls.json"
jq '.state = "closed"' "$MOCK_DIR/issue_{MERGE_STORY}.json" > "$MOCK_DIR/i.tmp" && mv "$MOCK_DIR/i.tmp" "$MOCK_DIR/issue_{MERGE_STORY}.json"
""")


def fix_round_due_during_first_story(d: Dispatcher) -> None:
    d.add_story(FIX_STORY, "In review")
    d.add_pr(FIX_PR, FIX_STORY, head=FIX_HEAD)
    d.add_comment(FIX_PR, f"<!-- hpw:dispatcher action=merge-owner pr={FIX_PR} head={FIX_HEAD} -->")
    d.add_comment(FIX_PR, "## Session Summary\nCommand: review\nNext action: implementation\n\n"
                  + bookkeeping_marker("move-in-implementation", FIX_HEAD), login=BOT)
    appears_during_first_implement(d, FIX_PR)
    # The fix round is the second /implement session of the run: it pushes a new head to the PR.
    d.on_session("implement", (d.mock / "on_implement.sh").read_text(encoding="utf-8") + f"""
count=$(( $(cat "$MOCK_DIR/implement_count" 2>/dev/null || echo 0) + 1 )); echo "$count" > "$MOCK_DIR/implement_count"
if [[ "$count" == 2 ]]; then
    jq 'map(if .number == {FIX_PR} then .head.sha = "{"e" * 40}" else . end)' "$MOCK_DIR/pulls.json" > "$MOCK_DIR/p.tmp" \\
        && mv "$MOCK_DIR/p.tmp" "$MOCK_DIR/pulls.json"
fi
""")


def test_ac1_a_pr_ready_during_the_first_story_is_merged_before_the_second(d):
    two_stories(d)
    ready_to_merge_during_first_story(d)

    proc = d.run()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    seq = d.sequence
    first, second = seq.index(f"session implement {STORY}"), seq.index(f"session implement {OTHER}")
    assert first < seq.index(f"merge {MERGE_PR}") < seq.index(f"cleanup {MERGE_STORY}") < second


def test_ac2_the_repeated_pass_keeps_the_order_merge_then_fix_round_then_new_story(d):
    two_stories(d)
    fix_round_due_during_first_story(d)
    ready_to_merge_during_first_story(d)

    proc = d.run()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    seq = d.sequence
    assert seq == ["scheduler", f"session implement {STORY}", f"merge {MERGE_PR}", f"cleanup {MERGE_STORY}",
                   f"session implement {FIX_STORY}", "scheduler", f"session implement {OTHER}", "scheduler"]
    # The next story comes from the scheduler decision made after the pass, on the facts it left.
    assert d.scheduler_calls[1].startswith(f"dispatcher scheduler next --repo o/r --in-implementation  --in-flight "
                                           f"{FIX_STORY},{STORY} --exclude {STORY}")


# ── AC3: nothing twice, no pass after a skip, every gate between stories ─────

PASS_LINE = "Checking for resumable work"


def test_ac3_nothing_already_started_in_the_run_is_started_again(d):
    """The fix round and the /review of the pass after the first story are not started again after the second,
    and the first story is not started again when the scheduler chooses it."""
    two_stories(d)
    d.schedule(("implement", STORY), ("implement", OTHER), ("implement", STORY))
    fix_round_due_during_first_story(d)
    d.add_story(40, "In review", executor="codex")  # a Codex PR: its /review is a resume step (#315)
    d.add_pr(940, 40)
    d.set_gates(940, "fail")  # the /review leaves it outside the merge step, so the next pass sees it again
    appears_during_first_implement(d, 940)

    proc = d.run()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [f"implement {STORY}", f"implement {FIX_STORY}", "review 940", f"implement {OTHER}"]
    assert proc.stdout.count(PASS_LINE) == 3  # the start, after the first story and after the second
    assert f"Scheduler: implement #{STORY}, which this run already started or skipped" in proc.stdout


def test_ac3_a_skip_without_a_session_repeats_no_pass(d):
    d.add_story(STORY, "Ready to implement", labels=["type:epic"])
    d.add_story(OTHER, "Ready to implement")
    d.add_pr(PR + 1, OTHER, opened_by_implement=True)
    d.schedule(("implement", STORY), ("implement", OTHER), ("idle",))

    proc = d.run()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [f"implement {OTHER}"]
    out = proc.stdout
    skip, second_story = out.index("After non-executable skip"), out.index(f"E1: /implement #{OTHER}")
    assert out.count(PASS_LINE) == 2 and out.index(PASS_LINE) < skip < second_story < out.rindex(PASS_LINE)


def _today() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def daily_session_limit(d: Dispatcher) -> dict:
    return {"env": {"USAGE_LIMIT_SESSIONS_PER_DAY": "1", "USAGE_LIMIT_TODAY": _today()}}


def allowance_reserve(d: Dispatcher) -> dict:
    return {"seq": "0,1"}  # the first session's allowance read starts it; the next one is below the reserve


def provider_usage_limit(d: Dispatcher) -> dict:
    """The fix round of the repeated pass stops at the provider's usage limit."""
    stream = [{"type": "system", "subtype": "init", "apiKeySource": "none", "model": "fake"},
              {"type": "result", "subtype": "error_during_execution", "is_error": True, "num_turns": 2,
               "duration_ms": 1000, "result": "limit reached", "error": "rate_limit"}]
    (d.mock / "limited.jsonl").write_text("".join(json.dumps(e) + "\n" for e in stream), encoding="utf-8",
                                          newline="\n")  # fmt: skip
    d.on_session("implement", (d.mock / "on_implement.sh").read_text(encoding="utf-8") + """
[[ "$count" == 2 ]] && cp "$MOCK_DIR/limited.jsonl" "$MOCK_DIR/claude_stream.jsonl" && echo 1 > "$MOCK_DIR/claude_exit"
""")
    return {}


@pytest.mark.parametrize("gate, refused", [
    (daily_session_limit, "[USAGE LIMIT SKIP]"),
    (allowance_reserve, "[RESERVE SKIP]"),
    (provider_usage_limit, "provider usage limit"),
])
def test_ac3_each_gate_stops_a_session_between_stories(d, gate, refused):
    two_stories(d)
    fix_round_due_during_first_story(d)
    run_args = gate(d)

    proc = d.run(**run_args)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert f"implement {OTHER}" not in d.sessions
    assert d.sessions[0] == f"implement {STORY}"
    if gate is provider_usage_limit:
        assert d.sessions == [f"implement {STORY}", f"implement {FIX_STORY}"]  # the stop ends the run
    else:
        assert d.sessions == [f"implement {STORY}"]  # the repeated pass's fix round is refused
    assert refused in proc.stdout + proc.stderr


def test_ac3_the_pause_switch_guards_the_repeated_pass_as_the_start_of_a_run():
    """The pause switch is the workflow guard in front of the invoke step (docs/DISPATCHER-CONFIG.md → "Gates,
    unchanged for both kinds"): the repeated pass runs in that same guarded step, by ``exec``, never in a job
    the guard did not pass."""
    import re

    from tests.dispatcher_fakes import REPO_ROOT

    workflow = (REPO_ROOT / ".github" / "workflows" / "dispatcher.yml").read_text(encoding="utf-8")
    step = re.search(r"^      - name: Run dispatcher invoke\n(.*?)(?=^      - name: |\Z)", workflow, re.M | re.S)
    assert step and re.search(r"^        if: steps\.guard\.outputs\.enabled == 'true'", step.group(1), re.M)
    text = (REPO_ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
    body = text[text.index("continue_with_next_new_work() {"):]
    body = body[:body.index("\n}\n")]
    assert 'exec bash "$SCRIPT_DIR/dispatcher-invoke.sh" "${_NEXT_ARGS[@]}"' in body
    assert "in-flight repeat-pass" in body


def test_a_dry_run_prints_the_exec_and_runs_no_second_pass(d):
    two_stories(d)

    proc = d.run("--dry-run")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.count(PASS_LINE) == 1
    assert "[DRY RUN] Would exec: bash " in proc.stdout
    assert f"--issue {OTHER} --resume-pass-done --dry-run" in proc.stdout
