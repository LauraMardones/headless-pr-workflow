"""The poll/resume equivalence tests for the in-flight rule (issues #774, #775, #776).

They check that the poll's lists and the resume pass's loop and shims give each row the
same step and branch. The rule's own tests are in ``tests/test_dispatcher_in_flight.py``.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone

import pytest

from headless_pr_workflow.dispatcher import cli
from headless_pr_workflow.dispatcher.admission import review_path
from headless_pr_workflow.dispatcher.conflict_round import DEFAULT_FIX_ROUND_MAX
from headless_pr_workflow.dispatcher.in_flight import (
    RESUME_STEPS,
    continue_branch,
    fix_round_attempt_text,
    fix_round_branch,
    plan_in_flight,
    resume_rows,
    review_branch,
)
from tests.dispatcher_fakes import BASH, REPO_ROOT, bookkeeping_marker, needs_tools
from tests.script_tools import windows_env
from tests.test_dispatcher_in_flight import (
    BK,
    BOT,
    FINDINGS,
    HEAD,
    PENDING,
    PO,
    comment,
    row,
)

# ── #774: the resume pass's one list ─────────────────────────────────────────

INVOKE_TEXT = (REPO_ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
POLL_TEXT = (REPO_ROOT / "scripts" / "dispatcher-poll.sh").read_text(encoding="utf-8")
# The step each resume command runs, written out here so a changed mapping in the plan fails.
COMMAND_STEP = {"resume_in_merge_story": "merge", "resume_finish_story": "finish", "resume_fix_round": "fix_round",
                "resume_continue_draft": "continue", "resume_pending_hand_off": "hand_off",
                "resume_review_story": "review"}  # fmt: skip
GREEN_AT = "2026-10-13T08:00:00Z"
RESUME_NOW = datetime(2026, 10, 13, 12, tzinfo=timezone.utc)
SILENT_96 = "continue /implement on PR #96 (silent stop after 60 minutes)"  # the plan's log text (#1051)


def every_step_rows() -> list[dict]:
    """Two rows per step, numbered so that the number order differs from the step order."""
    merged = {**row(12, merged=True), "merged_pr": 812}
    green = {"check_runs": [{"name": "pytest", "status": "completed", "conclusion": "success",
                             "started_at": GREEN_AT, "completed_at": GREEN_AT}]}  # fmt: skip
    return [row(15, pr=95), row(11, pr=91, gates=True), merged, row(13, pr=93, pr_comments=[FINDINGS]),
            row(14, pr=90, story=[PENDING]), {**row(16, pr=96, draft=True), "check_runs": green},
            row(21, pr=101, gates=True), {**row(22, merged=True), "merged_pr": 822}, row(25, pr=105),
            row(17)]  # fmt: skip


def test_774_resume_rows_run_each_step_in_todays_order_with_its_arguments():
    result = plan_in_flight(every_step_rows(), dispatcher=BOT, bookkeeping=BK, po=PO, now=RESUME_NOW)
    assert [(r["step"], r["number"], r["args"]) for r in result["resume"]] == [
        ("merge", 11, ["91"]), ("merge", 21, ["101"]), ("finish", 12, ["812"]), ("finish", 22, ["822"]),
        ("fix_round", 13, ["start", "93", HEAD, "1", str(DEFAULT_FIX_ROUND_MAX)]),
        ("continue", 16, ["start", "96", HEAD, "silent", "60", SILENT_96]), ("hand_off", 14, ["90"]),
        ("review", 15, ["loop", "95", HEAD]), ("review", 25, ["loop", "105", HEAD])]
    assert all(COMMAND_STEP[r["command"]] == r["step"] for r in result["resume"])
    assert [step for step, _ in RESUME_STEPS] == ["merge", "finish", "fix_round", "continue", "hand_off", "review"]
    # A finish entry without the merged PR's number (an older caller) gives the step no argument.
    assert resume_rows({"finish": [{"number": 3}]}) == [
        {"step": "finish", "command": "resume_finish_story", "number": 3, "args": []}]


def test_774_the_plan_command_returns_the_resume_list(tmp_path, capsys):
    rows = tmp_path / "rows.json"
    rows.write_text(json.dumps([row(1, pr=91, gates=True), {**row(2, merged=True), "merged_pr": 92}]),
                    encoding="utf-8")  # fmt: skip
    rc = cli.main(["in-flight", "plan", "--repo", "o/r", "--input", str(rows), "--dispatcher", BOT,
                   "--bookkeeping", BK])  # fmt: skip
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["result"] == "read"
    assert [(r["command"], r["number"], r["args"]) for r in out["resume"]] == [
        ("resume_in_merge_story", 1, ["91"]), ("resume_finish_story", 2, ["92"])]


def _function(text: str, name: str) -> str:
    match = re.search(rf"^{name}\(\) \{{\n.*?^\}}\n", text, re.MULTILINE | re.DOTALL)
    assert match, f"{name} not found"
    return match.group(0)


def _bash(script: str) -> str:
    import subprocess

    proc = subprocess.run([BASH, "-c", "set -uo pipefail\n" + script], capture_output=True, text=True,
                          env=windows_env(), timeout=120, check=False)  # fmt: skip
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def _poll_steps(plan_json: str) -> dict[int, str]:
    """The poll's reading of the plan: its in_merge, in_implementation and review lines, run as written."""
    lines = [line for line in POLL_TEXT.splitlines() if line.startswith(("IN_MERGE=", "IN_IMPLEMENTATION="))]
    assert len(lines) == 2
    out = _bash(f"INFLIGHT_JSON='{plan_json}'\n" + "\n".join(lines) + "\n"
                + "jq -r '.[].number' <<< \"$IN_MERGE\" | sed 's/$/ in_merge/'\n"
                + "jq -r '.[].number' <<< \"$IN_IMPLEMENTATION\" | sed 's/$/ in_implementation/'\n"
                + "jq -r '.review[].number' <<< \"$INFLIGHT_JSON\" | sed 's/$/ review/'\n")  # fmt: skip
    return {int(n): place for n, place in (line.split() for line in out.splitlines())}


def _resume_pass_steps(plan_json: str) -> list[tuple[str, int, list[str]]]:
    """The resume pass's reading of the same plan: run_resume_pass as written, with each step recorded."""
    stubs = "\n".join(f'{command}() {{ echo "{command} $*"; }}' for command in COMMAND_STEP)
    out = _bash(stubs + "\n" + f"""
retry_pending_cleanup_summaries() {{ :; }}
inflight_prepare() {{ :; }}
inflight_compute() {{ INFLIGHT_JSON='{plan_json}'; }}
drain_actionable_events() {{ :; }}
run_conflict_rounds() {{ echo conflict-rounds; }}
LOG_PREFIX=""
""" + _function(INVOKE_TEXT, "run_resume_pass") + "run_resume_pass\n")
    lines = out.splitlines()
    assert lines[-1] == "conflict-rounds"  # conflict rounds stay last (#409)
    steps = []
    for line in lines[:-1]:
        command, number, *args = line.split()
        steps.append((command, int(number), args))
    return steps


@needs_tools
def test_774_poll_and_resume_pass_give_each_row_the_same_step():
    """AC 3: the same in-flight facts through the poll and the resume pass give the same step for each row."""
    result = plan_in_flight(every_step_rows(), dispatcher=BOT, bookkeeping=BK, po=PO, now=RESUME_NOW)
    plan_json = json.dumps(result, separators=(",", ":"))
    poll = _poll_steps(plan_json)
    resumed = _resume_pass_steps(plan_json)
    place = {"merge": "in_merge", "finish": "in_merge", "fix_round": "in_implementation",
             "continue": "in_implementation", "hand_off": "in_implementation", "review": "review"}  # fmt: skip
    assert {number: place[COMMAND_STEP[command]] for command, number, _ in resumed} == poll
    # Each row once, in the plan's lists: the step the resume pass runs is the list the poll reads it from.
    for command, number, args in resumed:
        assert number in [e["number"] for e in result[COMMAND_STEP[command]]], (command, number)
    assert [n for _, n, _ in resumed] == [11, 21, 12, 22, 13, 16, 14, 15, 25]
    assert resumed[0] == ("resume_in_merge_story", 11, ["91"]) and resumed[2] == ("resume_finish_story", 12, ["812"])


@needs_tools
def test_774_a_resume_pass_that_decides_differently_fails_the_equivalence():
    result = plan_in_flight(every_step_rows(), dispatcher=BOT, bookkeeping=BK, po=PO, now=RESUME_NOW)
    result["resume"] = [{**r, "command": "resume_review_story"} if r["step"] == "hand_off" else r
                        for r in result["resume"]]  # fmt: skip
    plan_json = json.dumps(result, separators=(",", ":"))
    place = {"merge": "in_merge", "finish": "in_merge", "fix_round": "in_implementation",
             "continue": "in_implementation", "hand_off": "in_implementation", "review": "review"}  # fmt: skip
    resumed = {number: place[COMMAND_STEP[command]] for command, number, _ in _resume_pass_steps(plan_json)}
    assert resumed != _poll_steps(plan_json)


@needs_tools
def test_774_the_resume_loop_runs_no_command_outside_the_resume_steps():
    plan_json = json.dumps({"resume": [{"step": "x", "command": "rm", "number": 1, "args": ["-rf", "/"]}]})
    assert _resume_pass_steps(plan_json) == []


@needs_tools
def test_774_the_merge_step_reads_the_pr_again_and_skips_one_that_changed():
    """The merge step re-reads the linked PR before any mutation; a PR that is no longer the open ready PR is skipped."""
    for fresh in ('{"number":91,"draft":true,"head":{"sha":"abc"}}', "", '{"number":92,"draft":false}'):
        out = _bash(f"""
LOG_PREFIX=""
load_story_context() {{ :; }}
find_linked_pr_json() {{ printf '%s' '{fresh}'; }}
resume_session_allowed() {{ echo GATE-ASKED; }}
run_merge_or_block() {{ echo MERGED; }}
""" + _function(INVOKE_TEXT, "resume_in_merge_story") + "resume_in_merge_story 11 91\n")
        assert out.strip() == "[RESUME SKIP] #11: PR #91 is no longer its open ready PR; the next run decides again", fresh


# ── #775: the fix-round and continue-draft branches come from the plan ──────

ATTEMPT = comment(fix_round_attempt_text(93, HEAD), at="2026-10-13T11:00:00Z")


def branch_rows() -> list[dict]:
    """One row per branch of the two steps: start, attempted and over-max fix rounds; a started and an
    unstartable continued draft."""
    green = {"check_runs": [{"name": "pytest", "status": "completed", "conclusion": "success",
                             "started_at": GREEN_AT, "completed_at": GREEN_AT}]}  # fmt: skip
    over = [comment(bookkeeping_marker("move-in-implementation", h), login=BK) for h in ("b" * 40, "c" * 40, "d" * 40)]
    return [row(31, pr=93, pr_comments=[FINDINGS]), row(32, pr=93, story=[ATTEMPT], pr_comments=[FINDINGS]),
            row(33, pr=93, pr_comments=[FINDINGS, *over]),
            {**row(34, pr=94, draft=True, review_loop=False), "check_runs": green},
            {**row(35, pr=95, draft=True, review_loop=False), "check_runs": green, "executors": []}]  # fmt: skip


BRANCHES = {31: ["start", "93", HEAD, "1", "3"], 32: ["attempted", "93", HEAD, "1", "3"],
            33: ["over-max", "93", HEAD, "4", "3"], 34: ["start", "94", HEAD, "silent", "60", "continue /implement on PR #94 (silent stop after 60 minutes)"],
            35: ["no-executor", "95", HEAD, "silent", "60", "continue /implement on PR #95 (silent stop after 60 minutes)"]}  # fmt: skip


def test_775_the_plan_gives_each_fix_round_and_continue_row_its_branch_and_arguments():
    """AC 1: the branch and its arguments are the plan's, in today's order (maximum, then attempt, then start)."""
    result = plan_in_flight(branch_rows(), dispatcher=BOT, bookkeeping=BK, po=PO, now=RESUME_NOW, fix_round_max=3)
    assert {r["number"]: r["args"] for r in result["resume"]} == BRANCHES
    assert [(e["number"], e["branch"]) for e in result["fix_round"] + result["continue"]] == [
        (n, BRANCHES[n][0]) for n in (31, 32, 33, 34, 35)]
    # The maximum is checked before the attempt: a tried round above it still gets the blocker.
    limit = {"round": 4, "maximum": 3, "over": True}
    assert fix_round_branch({"pr": 9, "head": "e"}, {"attempted": True}, limit)["branch"] == "over-max"
    assert continue_branch({"pr": 9, "head": "e", "executors": ["a", "b"]}, "failed", 5) == {
        "branch": "no-executor", "args": ["no-executor", "9", "e", "failed", "5",
                                          "continue /implement on PR #9 (failed session after /unblock)"]}


def test_775_the_plan_command_returns_the_branches(tmp_path, capsys):
    rows = tmp_path / "rows.json"
    rows.write_text(json.dumps(branch_rows()), encoding="utf-8")
    rc = cli.main(["in-flight", "plan", "--repo", "o/r", "--input", str(rows), "--dispatcher", BOT,
                   "--bookkeeping", BK, "--fix-round-max", "3", "--now", RESUME_NOW.isoformat()])  # fmt: skip
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["result"] == "read"
    assert {r["number"]: (r["command"], r["args"]) for r in out["resume"]} == {
        n: ("resume_fix_round" if n < 34 else "resume_continue_draft", args) for n, args in BRANCHES.items()}


def _poll_branches(plan_json: str) -> dict[int, str]:
    """The poll's reading of the plan: the fix-round and continue entries of INFLIGHT_JSON, as scripts/lib/in-flight.sh
    hands them to scripts/dispatcher-poll.sh."""
    out = _bash(f"INFLIGHT_JSON='{plan_json}'\n"
                + "jq -r '(.fix_round + .continue)[] | \"\\(.number) \\(.branch)\"' <<< \"$INFLIGHT_JSON\"\n")
    return {int(n): branch for n, branch in (line.split() for line in out.splitlines())}


@needs_tools
def test_775_poll_and_resume_pass_give_each_fix_round_and_continue_row_the_same_branch():
    """AC 3: the same in-flight facts through the poll and the resume pass give the same branch for each row."""
    result = plan_in_flight(branch_rows(), dispatcher=BOT, bookkeeping=BK, po=PO, now=RESUME_NOW, fix_round_max=3)
    plan_json = json.dumps(result, separators=(",", ":"))
    resumed = {number: args[0] for _, number, args in _resume_pass_steps(plan_json)}
    assert resumed == _poll_branches(plan_json) == {n: args[0] for n, args in BRANCHES.items()}


@needs_tools
def test_775_a_resume_entry_that_decides_differently_fails_the_equivalence():
    result = plan_in_flight(branch_rows(), dispatcher=BOT, bookkeeping=BK, po=PO, now=RESUME_NOW, fix_round_max=3)
    result["resume"] = [{**r, "args": ["start", *r["args"][1:]]} for r in result["resume"]]
    plan_json = json.dumps(result, separators=(",", ":"))
    assert {n: a[0] for _, n, a in _resume_pass_steps(plan_json)} != _poll_branches(plan_json)


SHIM_STUBS = """
LOG_PREFIX="" CONTINUE_DRAFT_AFTER_MINUTES=60 HAND_OFF_RESUMED_ISSUES="" EXECUTOR_LABEL=claude-code-sonnet TARGET_TITLE=Story
declare -A EXECUTOR_PROVIDER=([claude-code-sonnet]=anthropic) EXECUTOR_MODEL=([claude-code-sonnet]=sonnet)
load_story_context() { :; }
find_linked_pr_json() { printf '%s' "$FRESH"; }
resume_session_allowed() { echo "gate"; }
dispatcher_marker() { echo "<marker $1>"; }
fix_round_attempt_marker() { echo "<fix $1 $2>"; }
continue_attempt_marker() { echo "<continue $1 $2>"; }
post_blocker_once() { echo "blocker $3 $4"; }
complete_pending_hand_off() { echo "hand-off $2 draft=$3"; }
check_review_loop_pr() { echo "conflict-check $3"; return 1; }
resume_implement() { echo "implement $1 $2 $3 $4 $5|$6"; }
"""


def _shim(call: str, fresh: str) -> list[str]:
    return _bash(SHIM_STUBS + f"FRESH='{fresh}'\n" + _function(INVOKE_TEXT, "resume_pr_current")
                 + _function(INVOKE_TEXT, "resume_fix_round") + _function(INVOKE_TEXT, "resume_continue_draft")
                 + call + "\n").splitlines()


@needs_tools
def test_775_the_shims_run_the_plans_branch_and_choose_nothing():
    """AC 1: each shim runs the branch the plan chose, with its arguments, after the PR is read again."""
    ready, draft = (json.dumps({"number": 93, "draft": d, "head": {"sha": HEAD}}) for d in (False, True))
    h = HEAD[:7]
    assert _shim(f"resume_fix_round 31 'start' 93 {HEAD} 1 3", ready) == [
        "gate", f"implement 31 93 {HEAD} <fix 93 {HEAD}> fix round 1|fix round 1 of 3, /implement on PR #93"]
    assert _shim(f"resume_fix_round 32 'attempted' 93 {HEAD} 1 3", ready) == [
        "hand-off 93 draft=false", "conflict-check 93",
        f"[RESUME SKIP] #32: the fix round was already tried on PR #93 at head {h}; waiting for a new head or a PO /unblock line"]
    out = _shim(f"resume_fix_round 33 'over-max' 93 {HEAD} 4 3", ready)
    assert out[0] == "[RESUME SKIP] #33: fix round 4 on PR #93 is above the maximum of 3; no session started"
    assert out[1] == "blocker resource <marker action=fix-round-max pr=93>" and "gate" not in out
    log = "'continue /implement on PR #94 (silent stop after 60 minutes)'"
    assert _shim(f"resume_continue_draft 34 start 94 {HEAD} silent 60 {log}", draft.replace("93", "94")) == [
        "gate", f"implement 34 94 {HEAD} <continue 94 {HEAD}> continue|continue /implement on PR #94 (silent stop after 60 minutes)"]
    assert _shim(f"resume_continue_draft 35 no-executor 95 {HEAD} failed 60", "") == [
        "[RESUME SKIP] #35: draft PR cannot be continued: the story has no single known executor label"]


@needs_tools
@pytest.mark.parametrize("fresh", ["", '{"number":93,"draft":false,"head":{"sha":"bbbbbbb"}}',
                                   '{"number":92,"draft":true,"head":{"sha":"' + HEAD + '"}}'],
                         ids=["no-pr", "new-head", "other-pr"])
def test_775_a_pr_that_changed_since_the_plan_starts_nothing(fresh):
    """Before any mutation the step reads the PR again; a changed PR or head is left to the next run."""
    skip = f"[RESUME SKIP] #31: PR #93 is no longer its open PR at head {HEAD[:7]}; the next run decides again"
    assert _shim(f"resume_fix_round 31 start 93 {HEAD} 1 3", fresh) == [skip]
    assert _shim(f"resume_continue_draft 31 start 93 {HEAD} failed 60", fresh) == [skip]
    # The continue step also needs the PR to be a draft still.
    ready = json.dumps({"number": 93, "draft": False, "head": {"sha": HEAD}})
    assert _shim(f"resume_continue_draft 31 start 93 {HEAD} failed 60", ready) == [skip]


# ── #776: the review step's branch comes from the plan ──────────────────────


def review_rows() -> list[dict]:
    """One row per branch of the review step: the review loop, /review, two labels, no label, an unrouted label."""
    return [row(41, pr=141), {**row(42, pr=142, review_loop=False), "executors": ["codex"]},
            {**row(43, pr=143, review_loop=False), "executors": ["codex", "claude-code-opus"]},
            {**row(44, pr=144, review_loop=False), "executors": []},
            {**row(45, pr=145, review_loop=False), "executors": ["unknown"]}]  # fmt: skip


REVIEW_BRANCHES = {41: ["loop", "141", HEAD], 42: ["start", "142", HEAD, "claude-code-opus"],
                   43: ["no-single-executor", "143", HEAD, "2"], 44: ["no-single-executor", "144", HEAD, "0"],
                   45: ["no-reviewer", "145", HEAD, "unknown"]}  # fmt: skip


def test_776_the_plan_gives_each_review_row_its_branch_and_arguments():
    """AC 1: the review step's branch and its arguments are the plan's, from the one review-routing rule."""
    result = plan_in_flight(review_rows(), dispatcher=BOT, bookkeeping=BK, po=PO, now=RESUME_NOW)
    assert {r["number"]: (r["command"], r["args"]) for r in result["resume"]} == {
        n: ("resume_review_story", args) for n, args in REVIEW_BRANCHES.items()}
    assert [e["number"] for e in result["review"]] == list(REVIEW_BRANCHES)
    # A review-loop label with a second label is no loop: two labels pick no reviewer (today's order).
    assert review_branch({"pr": 9, "head": "e", "executors": ["claude-code-opus", "codex"]})["branch"] == \
        "no-single-executor"


def test_776_the_plan_command_returns_the_review_branches(tmp_path, capsys):
    rows = tmp_path / "rows.json"
    rows.write_text(json.dumps(review_rows()), encoding="utf-8")
    rc = cli.main(["in-flight", "plan", "--repo", "o/r", "--input", str(rows), "--dispatcher", BOT,
                   "--bookkeeping", BK, "--now", RESUME_NOW.isoformat()])  # fmt: skip
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and out["result"] == "read"
    assert {r["number"]: r["args"] for r in out["resume"]} == REVIEW_BRANCHES


# The poll's review path (dispatcher-poll.sh review_path_of, admission.review_path) for each branch.
POLL_PATH = {"start": "session", "loop": "loop", "no-single-executor": "none", "no-reviewer": "none"}


def _poll_review_paths(plan_json: str) -> dict[int, str]:
    """The poll's reading of the plan: the review rows of its CONFLICT_ROWS line, as written, each with the
    review path the poll asks for its executors (admission.review_path, what review_path_of returns)."""
    rows = re.search(r'^CONFLICT_ROWS=\$\(.*?<<< "\$INFLIGHT_JSON"\)$', POLL_TEXT, re.MULTILINE | re.DOTALL)
    assert rows, "the poll no longer reads its review rows from INFLIGHT_JSON"
    out = _bash(f"INFLIGHT_JSON='{plan_json}'\n{rows.group(0)}\n"
                + "jq -c 'select(.step == \"review\") | [.number, .executors]' <<< \"$CONFLICT_ROWS\"\n")
    return {n: review_path(executors)["path"] for n, executors in map(json.loads, out.splitlines())}


@needs_tools
def test_776_poll_and_resume_pass_give_each_review_row_the_same_branch():
    """AC 3: the same in-flight facts through the poll and the resume pass give the same branch for each review row."""
    result = plan_in_flight(review_rows() + every_step_rows(), dispatcher=BOT, bookkeeping=BK, po=PO, now=RESUME_NOW)
    plan_json = json.dumps(result, separators=(",", ":"))
    resumed = {n: POLL_PATH[a[0]] for c, n, a in _resume_pass_steps(plan_json) if c == "resume_review_story"}
    assert resumed == _poll_review_paths(plan_json)
    assert resumed == {41: "loop", 42: "session", 43: "none", 44: "none", 45: "none", 15: "loop", 25: "loop"}


@needs_tools
def test_776_a_resume_entry_that_decides_differently_fails_the_equivalence():
    result = plan_in_flight(review_rows(), dispatcher=BOT, bookkeeping=BK, po=PO, now=RESUME_NOW)
    result["resume"] = [{**r, "args": ["start", *r["args"][1:]]} if r["number"] == 41 else r for r in result["resume"]]
    plan_json = json.dumps(result, separators=(",", ":"))
    resumed = {n: POLL_PATH[a[0]] for c, n, a in _resume_pass_steps(plan_json) if c == "resume_review_story"}
    assert resumed != _poll_review_paths(plan_json)


REVIEW_STUBS = """
LOG_PREFIX="" TARGET_TITLE=Story DRY_RUN=false CLAUDE_LIMIT_STOP_RC=75 RESUME_SESSIONS=0
load_story_context() { :; }
find_linked_pr_json() { printf '%s' "$FRESH"; }
check_review_loop_pr() { echo "conflict-check $1|$2|$3"; return 1; }
review_attempt_marker() { echo "<review $1 $2>"; }
marker_holds() { [[ "$HELD" == yes ]]; }
resume_session_allowed() { echo gate; }
invoke_executor_command() { echo "invoke $*"; return "$SESSION_RC"; }
pause_at_usage_limit() { echo pause; exit 0; }
notify_decision_blocker() { :; }
post_failed_session_blocker() { echo "failed-blocker $3 $4 $8 $9"; }
post_comment() { echo "recorded $(tail -n 1 <<< "$2")"; }
inflight_gates_pass() { [[ "$GATES" == pass ]]; }
resume_in_merge_story() { echo "merge $1 $2"; }
"""


def _review_shim(call: str, fresh: str = "", held: str = "no", gates: str = "fail", rc: int = 0) -> list[str]:
    import subprocess

    script = (REVIEW_STUBS + f"FRESH='{fresh}' HELD={held} GATES={gates} SESSION_RC={rc}\n"
              + _function(INVOKE_TEXT, "resume_pr_current") + _function(INVOKE_TEXT, "resume_review_story") + call)
    proc = subprocess.run([BASH, "-c", "set -uo pipefail\n" + script], capture_output=True, text=True,
                          env=windows_env(), timeout=120, check=False)  # fmt: skip
    return proc.stdout.splitlines() + [f"rc={proc.returncode}"]


READY = json.dumps({"number": 142, "draft": False, "head": {"sha": HEAD}})


@needs_tools
def test_776_the_review_shim_runs_the_plans_branch_and_chooses_nothing():
    """AC 1: the shim runs the branch the plan chose, with its arguments, after the PR is read again."""
    start = f"resume_review_story 42 start 142 {HEAD} claude-code-opus"
    assert _review_shim(start, READY) == [
        "gate", "", "[RESUME] #42: /review on PR #142 under claude-code-opus", "invoke review 142 claude-code-opus",
        "✓ /review completed for PR #142", f"recorded <review 142 {HEAD}>",
        "[RESUME] #42: /review left PR #142 outside the merge step; no merge", "rc=0"]
    assert _review_shim(start, READY, gates="pass")[-2:] == ["merge 42 142", "rc=0"]
    assert _review_shim(start, READY, held="yes") == [
        f"[RESUME SKIP] #42: /review was already tried on PR #142 head {HEAD[:7]}; waiting for a new head or /unblock",
        "rc=0"]
    assert _review_shim(start, READY, rc=1)[-2:] == [f"failed-blocker review <review 142 {HEAD}> /review 142", "rc=1"]
    loop = READY.replace("142", "141")
    assert _review_shim(f"resume_review_story 41 loop 141 {HEAD}", loop) == ["conflict-check 41|In review|141", "rc=0"]
    assert _review_shim(f"resume_review_story 43 no-single-executor 143 {HEAD} 2") == [
        '[RESUME SKIP] #43: "In review" needs exactly one executor: label to pick a reviewer; it has 2', "rc=0"]
    assert _review_shim(f"resume_review_story 45 no-reviewer 145 {HEAD} unknown") == [
        "[RESUME SKIP] #45: no review path for executor:unknown in REVIEW_EXECUTOR_ROUTING or "
        "CODEX_REVIEW_LOOP_ROUTING", "rc=0"]


@needs_tools
@pytest.mark.parametrize("fresh", ["", '{"number":142,"draft":false,"head":{"sha":"bbbbbbb"}}',
                                   '{"number":142,"draft":true,"head":{"sha":"' + HEAD + '"}}'],
                         ids=["no-pr", "new-head", "now-draft"])
@pytest.mark.parametrize("branch", ["start", "loop"])
def test_776_a_review_pr_that_changed_since_the_plan_starts_nothing(fresh, branch):
    """Before any mutation the step reads the PR again; a changed PR, head or draft state is left to the next run."""
    out = _review_shim(f"resume_review_story 42 {branch} 142 {HEAD} claude-code-opus", fresh)
    assert out == [f"[RESUME SKIP] #42: PR #142 is no longer its open PR at head {HEAD[:7]}; the next run decides again",
                   "rc=0"]


# ── Issue #824: no fix round, conflict round, /review or /merge before the refinement after /unblock ──

UNBLOCKED_AT = "2026-11-03T00:00:00Z"
STOP_824 = ("[RESUME SKIP] #30: refinement older than the PO's /unblock; no fix round, conflict round, /review or "
            "/merge until it is re-refined")  # fmt: skip


def _answered(reasons, *, refined=False, state="unblocked", stale=False):
    entry = {"number": 30, "type": "bug", "epic": 10, "refined": refined, "stale": stale, "reasons": list(reasons),
             "record": {"state": "stale" if stale else "current", "commit": "b" * 40},
             "decision_blocker": {"state": state, "unblocked_at": UNBLOCKED_AT if state == "unblocked" else None}}
    return {"result": "read", "epics": [{"number": 10, "spec": {"commit": "a" * 40}}], "issues": [entry]}  # fmt: skip


@pytest.mark.parametrize("reasons", [
    ["summary-before-unblock"],  # the latest refinement is older than the /unblock
    ["no-passing-summary"],  # the refinement after it failed, or waits for a spec merge
    ["no-passing-summary", "summary-before-unblock"],
], ids=["before-unblock", "waits-for-spec", "both"])  # fmt: skip
def test_824_the_gate_command_stops_a_story_whose_refinement_after_unblock_has_not_passed(reasons, capsys, monkeypatch):
    import io

    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(json.dumps({"facts": _answered(reasons)}).encode())))
    rc = cli.main(["in-flight", "gate", "--issue", "30"])
    out = json.loads(capsys.readouterr().out)
    assert rc == 0 and (out["block"], out["operation"], out["result"]) == ("in-flight", "gate", "read")
    assert (out["allowed"], out["reason"], out["detail"], out["log"], out["stderr"]) == (
        False, "refine-after-unblock", "refinement older than the PO's /unblock", STOP_824, False)  # fmt: skip


@pytest.mark.parametrize("facts", [
    _answered([]),  # a refinement after the /unblock passed
    _answered(["summary-before-unblock"], refined=True),  # spec #519's exemption
    _answered(["no-passing-summary"], state="none"),  # no answered decision blocker
    _answered(["open-decision-blocker"], state="open"),
], ids=["refined-after", "exemption", "no-answer", "open-blocker"])  # fmt: skip
def test_824_the_gate_allows_a_story_with_no_refinement_due_after_unblock(facts):
    from headless_pr_workflow.dispatcher.in_flight import resume_gate

    assert resume_gate(30, facts=facts, read_facts=True)["allowed"] is True


def test_824_a_stale_record_is_reported_before_the_refinement_after_unblock():
    from headless_pr_workflow.dispatcher.in_flight import resume_gate

    assert resume_gate(30, facts=_answered(["summary-before-unblock"], stale=True), read_facts=True)["reason"] == \
        "stale-record"
