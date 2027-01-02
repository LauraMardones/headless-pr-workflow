"""Scenario matrix of the dispatcher's orchestration today (issue #680 AC 1 and AC 2, Feature #526).
"""

# Each row runs one entry point of the real dispatcher against the fakes of ``tests/dispatcher_fakes.py``:
# ``scripts/dispatcher-invoke.sh`` (the resume pass ``--resume``, new work ``--issue N`` or the
# scheduler's pick, and ``--refine N``) or ``scripts/dispatcher-poll.sh``. The test records what the
# step does on main today, against literal values written here, never computed by the code under test:
#
# - ``next_step``: the sessions and script-only phases started, in order (``implement 500``,
#   ``merge 900``); for the poll, the non-empty routing keys and the scheduler's result. Empty is none.
# - ``blocker``: the ``Type:`` of every ``## Blocked Declaration`` the step posted, or None.
# - ``gate_line``: the ``Merge gate:`` lines the step read from the merge-gate script, or None.
# - ``writes``: the ``action=`` values of the ``hpw`` markers in the posted comments, the posted
#   comments by heading (``#<target> <heading>``), the labels added and the board writes.
# - ``exit_code``: the exit code of the run.
#
# A row only observes the run it names: a setup that needs an earlier run (cleanup retry) runs it
# first, and the observation starts after it. A row whose decision a parity fixture already records
# at the entry-point level points to that fixture (``covered_by``) instead of running it again.
#
# Rows, in order (``ROW_IDS``):
#
#  1. ``refinement_start``: invoke ``--refine 600``.
#  2. ``refinement_start_poll``: the poll, the scheduler picks a refinement.
#  3. ``implementation_start``: invoke, the scheduler picks ``/implement``; the session opens the PR.
#  4. ``review_loop_hand_off``: invoke ``--issue 500``; ``/implement`` pushes a head, Codex gets the PR.
#  5. ``review_step``: invoke ``--resume``, a Codex story's ready PR gets a ``/review``.
#  6. ``fix_round_due``: invoke ``--resume``, findings on the head start a fix round.
#  7. ``fix_round_due_poll``: the poll lists the fix round under ``in_implementation``.
#  8. ``conflict_round``: invoke ``--resume``, a conflicting PR in review gets a conflict round.
#  9. ``conflict_round_poll``: the poll lists it under ``conflict_due``.
# 10. ``merge_gates_pass``: invoke ``--resume``, the gates pass: ``/merge`` then ``/cleanup``.
# 11. ``merge_gates_pass_poll``: the poll lists it under ``in_merge``.
# 12. ``merge_gates_fail``: invoke ``--resume``, a review-loop PR whose gates fail: nothing starts.
# 13. ``merge_owner_missing``: invoke ``--resume``, a head without a merge owner gets a blocker.
# 14. ``merge_owner_missing_poll``: the poll lists an ownerless head under ``owner_missing_due``.
# 15. ``cleanup``: invoke ``--resume``, a merged PR gets ``/cleanup`` only.
# 16. ``cleanup_retry``: invoke ``--resume`` after a run whose ``/cleanup`` failed: ``/cleanup`` again.
# 17. ``allowance_below_reserve``: invoke ``--resume``, the allowance refuses the ``/review``.
# 18. ``allowance_below_reserve_entries``: points to the parity fixture (three entry points).
# 19. ``usage_limit_pause``: invoke ``--issue 500``, the session stops at a provider usage limit.
# 20. ``usage_limit_pause_entries``: points to the parity fixture (three entry points).
# 21. ``unreadable_facts``: invoke ``--resume``, ``hpw dispatcher facts read`` fails.
# 22. ``unreadable_facts_poll``: the poll, the scheduler's facts cannot be read.
# 23. ``failed_github_write``: invoke ``--issue 500``, ``/implement`` fails and its blocker cannot be posted.
# 24. ``failed_session``: invoke ``--issue 500``, ``/implement`` fails.
# 25. ``session_time_bound``: invoke ``--issue 500``, the session passes ``AGENT_MAX_WALLCLOCK_SECONDS``.

from __future__ import annotations

import ast
import json
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

import pytest

from tests.dispatcher_fakes import (
    BASH, BOT, HAVE_TOOLS, REPO_ROOT, Dispatcher, bookkeeping_marker, poll_fakes, scheduler_output,
)
from tests.hpw_dispatcher_route import fake_in_flight_route, fake_state_route
from tests.script_tools import script_path, windows_env

pytestmark = pytest.mark.skipif(not HAVE_TOOLS, reason="requires bash, jq and timeout")

STORY = 500
PR = 900
HEAD = "a" * 40
NEW_HEAD = "b" * 40
CONFLICTING = {"mergeable": False, "mergeable_state": "dirty"}
INIT = {"type": "system", "subtype": "init", "apiKeySource": "none", "model": "fake"}
LIMITED = (INIT, {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1760000000}},
           {"type": "result", "subtype": "error_during_execution", "is_error": True, "num_turns": 2,
            "duration_ms": 1000, "result": "limit reached", "error": "rate_limit"})
POLL = REPO_ROOT / "scripts" / "dispatcher-poll.sh"

# Logs every `Merge gate:` line the step reads; the fake gate itself runs unchanged.
GATE_TAP = """#!/usr/bin/env bash
out=$("$(dirname "$0")/gate-fake.sh" "$@"); rc=$?
printf '%s\\n' "$out" | grep '^Merge gate:' >> "${GATE_LINES:-$MOCK_DIR/gate_lines.log}"
printf '%s\\n' "$out"
exit "$rc"
"""


def tap_gate(gate: Path, log: Path) -> None:
    """Put GATE_TAP in front of the fake gate at ``gate``; the lines go to ``log``."""
    gate.rename(gate.with_name("gate-fake.sh"))
    gate.write_text(GATE_TAP, encoding="utf-8", newline="\n")
    gate.chmod(0o755)
    log.write_text("")


# ── observing one invoke run ────────────────────────────────────────────────


def _heading(body: str) -> str:
    match = re.search(r"^## (.+)$", body, re.MULTILINE)
    return match.group(1).strip() if match else "(marker only)"


def _comments(d: Dispatcher) -> list[tuple[str, int, str]]:
    """Every comment the dispatcher posted, as ``(created_at, target, body)``."""
    found = []
    for path in d.mock.glob("comments_*.json"):
        target = int(path.stem.removeprefix("comments_"))
        found += [(c["created_at"], target, c["body"]) for c in json.loads(path.read_text(encoding="utf-8"))
                  if c.get("posted")]
    return sorted(found)


def _labels(d: Dispatcher) -> dict[int, set[str]]:
    return {int(p.stem.removeprefix("issue_")): {label["name"] for label in json.loads(p.read_text())["labels"]}
            for p in d.mock.glob("issue_*.json")}


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


class Snapshot:
    """What the fakes held before the run, so the observation covers that run only."""

    def __init__(self, d: Dispatcher) -> None:
        self.seq = len(d.sequence)
        self.comments = len(_comments(d))
        self.labels = _labels(d)
        self.board = len(d.board_writes)
        self.gates = len(_lines(d.mock / "gate_lines.log"))

    def observe(self, d: Dispatcher, proc: subprocess.CompletedProcess) -> dict[str, Any]:
        steps = [line.removeprefix("session ") for line in d.sequence[self.seq:] if line not in ("scheduler", "slack")]
        # The normal-flow trial records on #160 before each /implement start (#811) are checked in
        # tests/test_dispatcher_trial_record.py; the matrix records the flow's own writes.
        posted = [c for c in _comments(d)[self.comments:] if "action=trial-" not in c[2]]
        blockers = [m.group(1) for _, _, body in posted
                    for m in [re.search(r"^## Blocked Declaration\nType: (\S+)", body, re.MULTILINE)] if m]
        gates = _lines(d.mock / "gate_lines.log")[self.gates:]
        labels = [f"#{n} {name}" for n, names in sorted(_labels(d).items())
                  for name in sorted(names - self.labels.get(n, set()))]
        return {
            "next_step": steps,
            "blocker": blockers or None,
            "gate_line": gates or None,
            "writes": {
                "markers": [a for _, _, body in posted for a in re.findall(r"<!-- hpw:[\w-]+ action=([\w-]+)", body)],
                "comments": [f"#{target} {_heading(body)}" for _, target, body in posted],
                "labels": labels,
                "board": d.board_writes[self.board:],
            },
            "exit_code": proc.returncode,
        }


def dispatcher(tmp_path: Path) -> Dispatcher:
    d = Dispatcher(tmp_path)
    tap_gate(d.bin / "gate.sh", d.mock / "gate_lines.log")
    return d


# ── invoke setups: each builds the fake state and returns the run to observe ─

Run = Callable[[], subprocess.CompletedProcess]


def refinement_start(d: Dispatcher) -> Run:
    d.add_story(600, "In refinement", executor=None, labels=["type:story", "executor:claude-code-haiku"])
    return lambda: d.run_refine(600)


def implementation_start(d: Dispatcher) -> Run:
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY, opened_by_implement=True)
    d.schedule(("implement", STORY))
    return lambda: d.run()


def pushes_new_head(d: Dispatcher, status: str | None = None) -> None:
    """The /implement session pushes ``NEW_HEAD`` (a clean PR) and, when given, sets the status."""
    script = (f"jq 'map(if .number == {PR} then .head.sha = \"{NEW_HEAD}\" | .mergeable = true"
              f" | .mergeable_state = \"clean\" else . end)' \"$MOCK_DIR/pulls.json\" > \"$MOCK_DIR/p.tmp\""
              " && mv \"$MOCK_DIR/p.tmp\" \"$MOCK_DIR/pulls.json\"\n")
    if status:
        script += (f"jq '. + {{\"ITEM_{STORY}\": \"{status}\"}}' \"$MOCK_DIR/state.json\" > \"$MOCK_DIR/s.tmp\""
                   " && mv \"$MOCK_DIR/s.tmp\" \"$MOCK_DIR/state.json\"\n")
    d.on_session("implement", script)


def review_loop_hand_off(d: Dispatcher) -> Run:
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY)
    pushes_new_head(d, "In review")
    return lambda: d.run_issue(STORY)


def review_step(d: Dispatcher) -> Run:
    d.add_story(STORY, "In review", executor="codex")
    d.add_pr(PR, STORY, owned=True)
    return lambda: d.resume()


def fix_round_due(d: Dispatcher) -> Run:
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)
    pushes_new_head(d, "In review")
    return lambda: d.resume()


def conflict_round(d: Dispatcher) -> Run:
    d.add_story(STORY, "In review", executor="claude-code-opus")
    d.add_pr(PR, STORY, head=HEAD, **CONFLICTING)
    pushes_new_head(d, "In review")
    return lambda: d.resume()


def merge_gates_pass(d: Dispatcher) -> Run:
    d.add_story(STORY, "Mergeable", executor="codex")
    d.add_pr(PR, STORY)
    d.set_gates(PR, "pass")
    return lambda: d.resume()


def merge_gates_fail(d: Dispatcher) -> Run:
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY)
    d.set_gates(PR, "fail")
    return lambda: d.resume()


def merge_owner_missing(d: Dispatcher) -> Run:
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, head=NEW_HEAD, owned=False)
    return lambda: d.resume()


def cleanup(d: Dispatcher) -> Run:
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, state="closed", merged=True)
    return lambda: d.resume()


def cleanup_retry(d: Dispatcher) -> Run:
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY)
    d.on_session("merge", f"jq 'map(if .number == {PR} then .state = \"closed\" | .merged_at = \"2026-10-13T09:30:00Z\""
                          " else . end)' \"$MOCK_DIR/pulls.json\" > \"$MOCK_DIR/p.tmp\" && mv \"$MOCK_DIR/p.tmp\""
                          " \"$MOCK_DIR/pulls.json\"\n")  # the merge closes the PR, as on GitHub
    d.fail("cleanup")
    assert d.resume().returncode == 0  # the earlier run: merged, /cleanup failed and left no evidence
    d.fail("cleanup", False)
    return lambda: d.resume()


def allowance_below_reserve(d: Dispatcher) -> Run:
    review_step(d)
    return lambda: d.resume(seq="1")


def usage_limit_pause(d: Dispatcher) -> Run:
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY)
    d.claude_stream(*LIMITED, exit_code=1)
    return lambda: d.run_issue(STORY)


def unreadable_facts(d: Dispatcher) -> Run:
    review_step(d)
    d.set_facts({"ok": False, "block": "facts", "operation": "read", "result": "unreadable",
                 "error": "open issues: HTTP 502"}, rc=3)
    return lambda: d.resume()


def failed_github_write(d: Dispatcher) -> Run:
    failed_session(d)
    d.fail_comment_writes(STORY, 99)
    return lambda: d.run_issue(STORY)


def failed_session(d: Dispatcher) -> Run:
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY)
    d.fail("implement")
    return lambda: d.run_issue(STORY)


def session_time_bound(d: Dispatcher) -> Run:
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY)
    d.claude_sleeps(180)
    # The bound counts from the job start. The pre-flight takes seconds on Linux and up to about 30 s
    # on Windows under `-n 4` (#428), so 60 s leaves it time to start the session, as in
    # tests/test_dispatcher_claude_session.py.
    return lambda: d.run_issue(STORY, env={"AGENT_MAX_WALLCLOCK_SECONDS": "60"})


# ── the poll ────────────────────────────────────────────────────────────────

POLL_KEYS = ("in_merge", "in_implementation", "review_due", "conflict_due", "owner_missing_due")
POLL_CURL = """#!/usr/bin/env bash
url="${@: -1}"
# A write is any call with a method or a body, but a GraphQL query (the board read)
case "$*" in *graphql*) [[ "$*" == *mutation* ]] && echo "graphql mutation" >> "$WRITE_LOG" ;;
             *" -X "*|*--data*|*" -d "*) echo "$url" >> "$WRITE_LOG" ;; esac
case "$url" in
  *hooks.slack*) echo "slack" >> "$WRITE_LOG" ;;
  */user) echo '{"login": "BOT"}' ;;
  */issues/*/comments*)
    n="${url%/comments*}"; n="${n##*/}"; f="$FAKE/comments_$n.json"
    if [[ "$url" == *page=1 && -f "$f" ]]; then cat "$f"; else echo '[]'; fi ;;
  */pulls/[0-9]*) jq -e --argjson n "${url##*/}" '.[] | select(.number == $n)' "$PULLS_FILE" || exit 22 ;;
  *state=closed*) echo '[]' ;;
  */pulls*) cat "$PULLS_FILE" ;;
  *labels=evidence*) echo '[]' ;;
  *"/issues?state=open"*) cat "$ISSUES_FILE" ;;
  *) cat "$FAKE/board.json" ;;
esac
""".replace("BOT", BOT)


@dataclass
class PollFacts:
    """One story (``STORY``, its ``executor:`` label) and what the poll reads about it."""

    executor: str = "claude-code-opus"
    pr: dict | None = None
    gate: str = "fail"
    comments: dict[int, list] = field(default_factory=dict)
    scheduler: tuple = ("idle",)


def poll_pr(head: str = HEAD, **extra) -> dict:
    return {"number": PR, "draft": False, "body": f"Closes #{STORY}", "state": "open", "head": {"sha": head},
            "mergeable": True, "mergeable_state": "clean", **extra}


def poll_comment(body: str) -> dict:
    return {"user": {"login": BOT}, "author_association": "COLLABORATOR", "created_at": "2026-10-13T10:00:00Z",
            "body": body}


def run_poll(tmp_path: Path, facts: PollFacts) -> dict[str, Any]:
    fake = tmp_path / "fake"
    bin_dir = tmp_path / "bin"
    fake.mkdir()
    bin_dir.mkdir()
    env = poll_fakes(tmp_path, bin_dir, [(STORY, [f"executor:{facts.executor}"])],
                     gates={PR: facts.gate}, comments=facts.comments)
    tap_gate(Path(env["MERGE_GATE_SCRIPT"]), fake / "gate_lines.log")
    (tmp_path / "pulls.json").write_text(json.dumps([facts.pr] if facts.pr else []), encoding="utf-8")
    for number, rows in facts.comments.items():
        (fake / f"comments_{number}.json").write_text(json.dumps(rows), encoding="utf-8")
    (fake / "board.json").write_text(json.dumps({"data": {"repository": {"projectsV2": {"nodes": [{
        "number": 3, "title": "board",
        "items": {"pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": []}}]}}}}), encoding="utf-8")
    (fake / "writes.log").write_text("")
    result, issue, error = (*facts.scheduler, None, "")[:3]
    out, err, rc = scheduler_output(result, issue, error=error)
    (fake / "scheduler.json").write_text(out, encoding="utf-8")
    (fake / "scheduler.err").write_text(err, encoding="utf-8")
    for name, text in (("curl", POLL_CURL), ("hpw", "#!/usr/bin/env bash\n" + fake_state_route() + fake_in_flight_route()
                       + 'if [[ "${1:-} ${2:-} ${3:-}" == "dispatcher scheduler next" ]]; then\n'
                       '    cat "$FAKE/scheduler.err" >&2; cat "$FAKE/scheduler.json"; exit ' + str(rc) + '\nfi\n'
                       'if [[ "${1:-} ${2:-} ${3:-}" == "dispatcher marker whoami" ]]; then\n'
                       f'    echo \'{{"result": "read", "dispatcher": "{BOT}", "bookkeeping": "{BOT}"}}\'; exit 0\nfi\n'
                       f'exec "{(REPO_ROOT / "scripts" / "hpw").as_posix()}" "$@"\n')):
        (bin_dir / name).write_text(text, encoding="utf-8", newline="\n")
        (bin_dir / name).chmod(0o755)
    env.update({"PATH": script_path(bin_dir.as_posix()), "GH_TOKEN": "fake", "HOME": tmp_path.as_posix(),
                "FAKE": fake.as_posix(), "PULLS_FILE": (tmp_path / "pulls.json").as_posix(),
                "WRITE_LOG": (fake / "writes.log").as_posix(), "GATE_LINES": (fake / "gate_lines.log").as_posix(),
                "HPW_BIN": (bin_dir / "hpw").as_posix(), "SLACK_WEBHOOK_URL": "https://hooks.slack.test/T000/B000",
                "DISPATCHER_STATE_DIR": (tmp_path / "state").as_posix(),
                "WIP_LIMIT_IMPLEMENTATION": "2", "READY_BUFFER_MIN": "3", "READY_BUFFER_MAX": "5", **windows_env()})
    proc = subprocess.run([BASH, POLL.as_posix(), "--repo", "o/r"], env=env, capture_output=True, text=True,
                          encoding="utf-8", timeout=300)
    result = json.loads(proc.stdout) if proc.returncode == 0 else {}
    steps = [f"{key} {item['number']}" for key in POLL_KEYS for item in result.get(key, [])]
    steps.append(f"scheduler {result.get('scheduler_result')}" + (
        f" {result['next_issue']}" if result.get("next_issue") is not None else ""))
    return {
        "next_step": steps,
        "blocker": None,  # the poll posts no comment
        "gate_line": _lines(fake / "gate_lines.log") or None,
        "writes": {"markers": [], "comments": [], "labels": [], "board": [],
                   "other": _lines(fake / "writes.log")},
        "exit_code": proc.returncode,
    }


def refinement_start_poll() -> PollFacts:
    return PollFacts(scheduler=("refine", 600))


def fix_round_due_poll() -> PollFacts:
    findings = poll_comment("## Session Summary\nCommand: review\n\n"
                            + bookkeeping_marker("move-in-implementation", HEAD))
    return PollFacts(executor="claude-code-sonnet", pr=poll_pr(), comments={PR: [findings]})


def conflict_round_poll() -> PollFacts:
    return PollFacts(pr=poll_pr(**CONFLICTING))


def merge_gates_pass_poll() -> PollFacts:
    return PollFacts(executor="codex", pr=poll_pr(), gate="pass")


def merge_owner_missing_poll() -> PollFacts:
    owner = poll_comment(f"<!-- hpw:dispatcher action=merge-owner pr={PR} head={HEAD} -->")
    return PollFacts(pr=poll_pr(NEW_HEAD), comments={PR: [owner]})


def unreadable_facts_poll() -> PollFacts:
    return PollFacts(scheduler=("unreadable", None, "facts: GitHub is down"))


# ── the matrix ──────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Row:
    """One scenario: ``setup`` builds the fake state; ``expected`` is today's observed record.

    ``log`` is a line the run prints, which shows the run reached the flow the row names. A row with
    ``covered_by`` runs nothing: it names the parity case that records the same decision."""

    id: str
    entry: str
    setup: Callable | None = None
    expected: dict[str, Any] | None = None
    log: str | None = None
    covered_by: str | None = None


def expect(next_step=(), blocker=None, gate_line=None, exit_code=0, markers=(), comments=(), labels=(), board=(),
           **other) -> dict[str, Any]:
    return {"next_step": list(next_step), "blocker": blocker, "gate_line": gate_line,
            "writes": {"markers": list(markers), "comments": list(comments), "labels": list(labels),
                       "board": list(board), **other},
            "exit_code": exit_code}


def poll_expect(next_step, gate_line=None) -> dict[str, Any]:
    """The poll posts nothing (``other`` lists any GitHub write or Slack call it made)."""
    return expect(next_step, gate_line=gate_line, other=[])


# The lines of the fake merge-gate script (tests/dispatcher_fakes.py) the steps read today.
GATE = "Merge gate: policy=pass(present_non_required), checks=pass, approval={}, threads=none, mergeable=yes, head={}"
NO_APPROVAL_A = GATE.format("none", "aaaaaaa")
NO_APPROVAL_B = GATE.format("none", "bbbbbbb")
PASS_A = GATE.format("separate-session", "aaaaaaa")
PASS_B = GATE.format("separate-session", "bbbbbbb")

ROWS = (
    Row("refinement_start", "invoke --refine 600", refinement_start,
        expect(["refine 600"])),
    Row("refinement_start_poll", "poll", refinement_start_poll,
        poll_expect(["scheduler refine 600"])),
    Row("implementation_start", "invoke (scheduler picks)", implementation_start,
        expect(["implement 500"], gate_line=[NO_APPROVAL_A] * 2, markers=["merge-owner"], comments=["#900 (marker only)"]),
        log="[SCHEDULER] implement #500"),  # the gate line again: the pass after the story (#1216)
    Row("review_loop_hand_off", "invoke --issue 500", review_loop_hand_off,
        expect(["implement 500"], gate_line=[NO_APPROVAL_B], markers=["merge-owner"], comments=["#900 (marker only)"]),
        log="[HANDOFF] #500: handed to the Codex review loop"),
    Row("review_step", "invoke --resume", review_step,
        expect(["review 900"], gate_line=[NO_APPROVAL_A, NO_APPROVAL_A], markers=["review-attempt"],
               comments=["#500 (marker only)"]),
        log="[RESUME] #500: /review on PR #900"),
    Row("fix_round_due", "invoke --resume", fix_round_due,
        expect(["implement 500"], gate_line=[NO_APPROVAL_A], markers=["merge-owner"], comments=["#900 (marker only)"]),
        log="[RESUME] #500: fix round 1 of 3, /implement on PR #900"),
    Row("fix_round_due_poll", "poll", fix_round_due_poll,
        poll_expect(["in_implementation 500", "scheduler idle"], gate_line=[NO_APPROVAL_A])),
    Row("conflict_round", "invoke --resume", conflict_round,
        expect(["implement 500"], gate_line=[NO_APPROVAL_A], markers=["merge-owner"], comments=["#900 (marker only)"]),
        log="[RESUME] #500: PR #900 conflicts with main; conflict round, /implement on PR #900"),
    Row("conflict_round_poll", "poll", conflict_round_poll,
        poll_expect(["conflict_due 500", "scheduler idle"], gate_line=[NO_APPROVAL_A])),
    Row("merge_gates_pass", "invoke --resume", merge_gates_pass,
        expect(["merge 900", "cleanup 500"], gate_line=[PASS_A]),
        log="[RESUME] #500: /merge PR #900"),
    Row("merge_gates_pass_poll", "poll", merge_gates_pass_poll,
        poll_expect(["in_merge 500", "scheduler idle"], gate_line=[PASS_A])),
    Row("merge_gates_fail", "invoke --resume", merge_gates_fail,
        expect([], gate_line=[NO_APPROVAL_A])),
    Row("merge_owner_missing", "invoke --resume", merge_owner_missing,
        expect([], blocker=["resource"], gate_line=[PASS_B], markers=["merge-owner-missing"],
               comments=["#500 Blocked Declaration"]),
        log="[RESUME SKIP] #500: PR #900 head bbbbbbb has no merge-owner evidence; blocker posted"),
    Row("merge_owner_missing_poll", "poll", merge_owner_missing_poll,
        poll_expect(["owner_missing_due 500", "scheduler idle"], gate_line=[NO_APPROVAL_B])),
    Row("cleanup", "invoke --resume", cleanup,
        expect(["cleanup 500"])),
    Row("cleanup_retry", "invoke --resume", cleanup_retry,
        expect(["cleanup 500"])),
    Row("allowance_below_reserve", "invoke --resume", allowance_below_reserve,
        expect([], gate_line=[NO_APPROVAL_A], comments=["#500 Subscription allowance check"]),
        log="[RESERVE SKIP] #500: /review not started"),
    Row("allowance_below_reserve_entries", "invoke --issue, --resume (review, fix round)",
        covered_by="tests/test_dispatcher_parity_codex.py::CASES['claude_allowance_usage_gate']['allowance-refused']"),
    Row("usage_limit_pause", "invoke --issue 500", usage_limit_pause,
        expect(["implement 500"], comments=["#500 Paused at a provider usage limit"]),
        log="[SESSION RATE LIMIT] /implement #500 stopped at a provider usage limit"),
    Row("usage_limit_pause_entries", "invoke --issue, --resume (review, fix round)",
        covered_by="tests/test_dispatcher_parity_codex.py::CASES['claude_allowance_usage_gate']['limit-stop-in-result']"),
    Row("unreadable_facts", "invoke --resume", unreadable_facts,
        expect([], gate_line=[NO_APPROVAL_A]),
        log="[RESUME SKIP] facts unreadable: open issues: HTTP 502; no in-flight session in this run"),
    Row("unreadable_facts_poll", "poll", unreadable_facts_poll,
        poll_expect(["scheduler unreadable"])),
    Row("failed_github_write", "invoke --issue 500", failed_github_write,
        expect(["implement 500"], exit_code=1),
        log="Warning: the comment on #500 was not written"),
    Row("failed_session", "invoke --issue 500", failed_session,
        expect(["implement 500"], blocker=["external"], markers=["session-failed"],
               comments=["#500 Blocked Declaration"], exit_code=1),
        log="MID-CYCLE FAILURE: posting blocker on #500 (/implement failed)"),
    Row("session_time_bound", "invoke --issue 500", session_time_bound,
        expect(["implement 500"], blocker=["external"], markers=["session-failed"],
               comments=["#500 Blocked Declaration"], exit_code=1),
        log="stopped by the wall-clock bound"),
)

ROW_IDS = (
    "refinement_start",
    "refinement_start_poll",
    "implementation_start",
    "review_loop_hand_off",
    "review_step",
    "fix_round_due",
    "fix_round_due_poll",
    "conflict_round",
    "conflict_round_poll",
    "merge_gates_pass",
    "merge_gates_pass_poll",
    "merge_gates_fail",
    "merge_owner_missing",
    "merge_owner_missing_poll",
    "cleanup",
    "cleanup_retry",
    "allowance_below_reserve",
    "allowance_below_reserve_entries",
    "usage_limit_pause",
    "usage_limit_pause_entries",
    "unreadable_facts",
    "unreadable_facts_poll",
    "failed_github_write",
    "failed_session",
    "session_time_bound",
)
SCENARIOS = [row for row in ROWS if row.covered_by is None]
POINTERS = [row for row in ROWS if row.covered_by is not None]


@pytest.mark.parametrize("row", SCENARIOS, ids=[row.id for row in SCENARIOS])
def test_680_row_records_todays_behaviour(tmp_path, row):
    if row.entry == "poll":
        observed = run_poll(tmp_path, row.setup())
    else:
        d = dispatcher(tmp_path)
        run = row.setup(d)
        before = Snapshot(d)
        proc = run()
        observed = before.observe(d, proc)
        assert row.log is None or row.log in proc.stdout + proc.stderr, proc.stdout + proc.stderr
    assert observed == row.expected


def _case_keys(path: Path) -> dict[str, list[str]]:
    """The keys of ``CASES`` in a parity file and of each rule's cases, read from the source."""
    keys: dict[str, list[str]] = {}
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        target = node.targets[0] if isinstance(node, ast.Assign) else getattr(node, "target", None)
        value = getattr(node, "value", None)
        if isinstance(target, ast.Name) and target.id == "CASES" and isinstance(value, ast.Dict):
            for key, cases in zip(value.keys, value.values):
                keys[ast.literal_eval(key)] = ([ast.literal_eval(k) for k in cases.keys]
                                               if isinstance(cases, ast.Dict) else [])
        if (isinstance(target, ast.Subscript) and isinstance(target.value, ast.Name) and target.value.id == "CASES"
                and isinstance(value, ast.Dict)):
            keys[ast.literal_eval(target.slice)] = [ast.literal_eval(k) for k in value.keys]
    return keys


@pytest.mark.parametrize("row", POINTERS, ids=[row.id for row in POINTERS])
def test_680_pointer_names_an_existing_parity_case(row):
    match = re.fullmatch(r"(tests/[\w./]+\.py)::CASES\['([\w-]+)'\](?:\['([\w-]+)'\])?", row.covered_by)
    assert match, row.covered_by
    path, rule, case = match.groups()
    assert (REPO_ROOT / path).is_file(), path
    keys = _case_keys(REPO_ROOT / path)
    assert rule in keys, f"{path} has no CASES[{rule!r}]"
    assert case is None or case in keys[rule], f"{path} has no CASES[{rule!r}][{case!r}]"


def test_680_row_ids_name_the_rows_in_order_and_every_row_runs_or_points():
    assert ROW_IDS == tuple(row.id for row in ROWS)
    assert len(set(ROW_IDS)) == len(ROW_IDS)
    for row in ROWS:
        assert (row.setup is None) == (row.covered_by is not None), row.id


def test_680_the_doc_names_every_row_the_measurement_and_the_baselines():
    doc = (REPO_ROOT / "docs" / "DISPATCHER-DECISIONS.md").read_text(encoding="utf-8")
    section = doc.split("## Orchestration matrix and shell size", 1)[1]
    for row_id in ROW_IDS:
        assert f"`{row_id}`" in section, row_id
    for text in ("wc -l", "4,137", "6,976", "never raise it"):
        assert text in section, text
    config = (REPO_ROOT / "docs" / "DISPATCHER-CONFIG.md").read_text(encoding="utf-8")
    assert "DISPATCHER-DECISIONS.md#orchestration-matrix-and-shell-size" in config
