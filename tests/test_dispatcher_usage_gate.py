"""The usage-limit pause and the subscription allowance gate decided in Python (issue #682).

Unit tests of ``headless_pr_workflow.dispatcher.usage_gate``, the ``hpw dispatcher usage-gate`` call contract, and the
entry-equivalence test: the same allowance and usage facts through each session start (refinement, implementation,
review, fix round) of the real ``scripts/dispatcher-invoke.sh`` give the same decision.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from headless_pr_workflow.dispatcher import usage_gate
from tests.dispatcher_fakes import REPO_ROOT, Dispatcher, needs_tools
from tests.test_dispatcher_parity_codex import fix_round_entry, invoke_entry, review_entry

REFUSE = {"decision": "refuse", "reason": "five-hour window below reserve",
          "five_hour": {"remaining_percent": 4, "reserve_percent": 10, "resets_at": "2026-12-01T10:00:00Z"},
          "weekly": {"remaining_percent": 80.0, "reserve_percent": 10, "resets_at": None}}
ERROR = {"decision": "error", "reason": "usage unreadable", "five_hour": {}, "weekly": {"remaining_percent": 50, "reserve_percent": 5}}
HEADING = usage_gate.ALLOWANCE_HEADING


class Comments:
    """A gateway whose own comments are ``bodies`` (oldest first)."""

    def __init__(self, *bodies: str, fail: bool = False) -> None:
        self.bodies, self.fail = bodies, fail

    def viewer_login(self) -> str:
        return "bot"

    def list_comments(self, number: int) -> list[dict[str, Any]]:
        if self.fail:
            from headless_pr_workflow.dispatcher.gateway import GatewayError

            raise GatewayError("read comments", "HTTP 502")
        return [{"user": {"login": "bot"}, "body": b, "created_at": f"2026-12-01T10:00:{i:02d}Z", "id": i}
                for i, b in enumerate(self.bodies)]


ENV = {"DISPATCHER_LOGIN": "bot", "CODEX_BOOKKEEPING_LOGIN": "bk"}


def allowance(step="review", rc=1, decision=REFUSE, gateway=None, **extra):
    facts = {"step": step, "issue": 500, "rc": rc, "decision": decision, **extra}
    return usage_gate.decide_allowance(facts, gateway or Comments(), env=ENV)


def usage(step="review", rc=1, output="5 5", gateway=None, **extra):
    facts = {"step": step, "issue": 500, "rc": rc, "output": output, **extra}
    return usage_gate.decide_usage_limit(facts, gateway or Comments(), env=ENV)


# ── the allowance gate ───────────────────────────────────────────────────────


def test_allowance_start_on_exit_zero():
    assert allowance(rc=0)["action"] == "start"


def test_allowance_refusal_before_review_comments_and_exits_zero():
    out = allowance()
    assert (out["action"], out["exit"], out["post"]) == ("stop", 0, True)
    assert out["stdout"] == ["[RESERVE SKIP] #500: /review not started; commenting on the story"]
    assert out["comment"] == "\n".join([
        "## Subscription allowance check", "",
        "/review was not started for #500: the subscription allowance is below the reserve the PO set.", "",
        "- five-hour window: 4% left, reserve 10%, resets 2026-12-01T10:00:00Z", "",
        "Reason: five-hour window below reserve", "",
        "The story stays at its current step. The dispatcher tries /review again on a later poll."])


def test_allowance_refusal_before_implement_writes_nothing():
    out = allowance(step="implement")
    assert (out["exit"], out["post"], out["comment"]) == (0, False, "")
    assert out["stdout"] == ["[RESERVE SKIP] #500: /implement not started; the scheduler may choose the story again on a later poll"]


def test_allowance_refusal_of_a_fix_round_names_its_place():
    out = allowance(step="implement", fix_round=True, resumed_round="fix round", resumed_place="In review")
    assert out["stdout"] == ["[RESERVE SKIP] #500: fix round not started; story stays in In review and the fix round is tried again on a later run"]
    assert out["post"] is False


def test_allowance_error_exits_one_and_comments_with_the_readable_windows():
    out = allowance(rc=2, decision=ERROR)
    assert (out["exit"], out["post"]) == (1, True)
    assert out["stderr"] == ["[ALLOWANCE ERROR] #500: /review not started: usage unreadable"]
    assert "the subscription allowance could not be read, so nothing starts." in out["comment"]
    assert "- weekly window: 50% left, reserve 5%, resets unknown" in out["comment"]


@pytest.mark.parametrize("decision", [None, "text", {"reason": "no decision field"}, {"decision": 3}])
def test_allowance_without_a_decision_fails_closed_whatever_the_exit_code(decision):
    out = allowance(rc=1, decision=decision)
    assert (out["action"], out["exit"]) == ("stop", 1)
    assert out["stderr"][0] == "[ALLOWANCE ERROR] #500: /review not started: allowance check exited 1 without a decision"


def test_allowance_comment_is_not_posted_again_when_it_is_the_newest():
    first = allowance()["comment"]
    out = allowance(gateway=Comments("other", first))
    assert out["post"] is False
    assert out["stdout"][-1] == "#500: the allowance comment for /review is already the newest comment; not posting it again"
    assert allowance(gateway=Comments(first, "something newer"))["post"] is True
    assert allowance(step="refine", gateway=Comments(first))["post"] is True  # another step is not the same comment


def test_allowance_comment_is_posted_when_the_comments_cannot_be_read():
    assert allowance(gateway=Comments(fail=True))["post"] is True


# ── the usage limit ──────────────────────────────────────────────────────────


def test_usage_limit_start_on_exit_zero():
    assert usage(rc=0)["action"] == "start"


def test_usage_limit_refusal_comments_exits_zero_and_asks_for_the_notification():
    out = usage()
    assert (out["action"], out["exit"], out["post"], out["notify"]) == ("stop", 0, True, True)
    assert out["stdout"] == ["[USAGE LIMIT SKIP] #500: /review not started; 5 of 5 sessions today"]
    assert out["comment"] == (
        "## Usage limit\n\n/review was not started for #500: the dispatcher has started 5 of 5 sessions today, the daily "
        "limit the PO set. New sessions start again at 00:00 UTC.\n\nThe story stays at its current step. The dispatcher "
        "tries /review again on a later poll.\n")


def test_usage_limit_refusal_before_implement_writes_nothing_but_still_notifies():
    out = usage(step="implement")
    assert (out["exit"], out["post"], out["notify"]) == (0, False, True)
    assert out["stdout"][-1] == "#500: /implement not started; the scheduler may choose the story again on a later poll"
    fix = usage(step="implement", fix_round=True, resumed_round="fix round", resumed_place="In review")
    assert fix["stdout"][-1] == "#500 stays in In review; the fix round is tried again on a later run"


def test_usage_limit_error_exits_one_names_no_count_and_never_notifies():
    out = usage(rc=2, output="")
    assert (out["exit"], out["post"], out["notify"]) == (1, True, False)
    assert "USAGE_LIMIT_SESSIONS_PER_DAY is not set or is not a whole number of zero or more" in out["comment"]
    implement = usage(step="implement", rc=2, output="")
    assert implement["stderr"] == ["#500: /implement not started; the scheduler may choose the story again on a later poll"]


def test_usage_limit_comment_is_not_posted_again_when_it_is_the_newest():
    first = usage()["comment"].rstrip("\n")
    out = usage(gateway=Comments(first))
    assert out["post"] is False and "usage limit comment for /review is already the newest" in out["stdout"][-1]


# ── the pause ────────────────────────────────────────────────────────────────

PAUSE = {"step": "review", "target": "77", "issue": 500, "pr_number": 77, "pr_head": "abc1234", "branch": "story-500",
         "reset_ts": "1760000000", "unpushed": 2, "dirty": True}


def pause(gateway=None, **extra):
    return usage_gate.decide_pause({**PAUSE, **extra}, gateway or Comments(), env=ENV)


def test_pause_comment_of_a_review():
    out = pause()
    assert (out["action"], out["exit"], out["post"], out["handoff_due"]) == ("stop", 0, True, False)
    assert out["comment"] == "\n".join([
        "## Paused at a provider usage limit", "",
        "- Step: `/review 77` for #500", "- Branch: story-500", "- PR: #77, head `abc1234`", "- Resets: 2025-10-09T08:53Z",
        "- Not pushed when the session stopped: 2 commit(s), uncommitted changes", "",
        "Only pushed commits survive; anything not pushed is redone by the next start.", "",
        'Next: the story stays in "In review" and /review is tried again on a later poll, once the usage limit and the '
        "allowance check allow it.", "", "No PO action is needed.", ""])


def test_pause_comment_names_the_push_and_an_unknown_reset():
    out = pause(reset_ts="", pr_number="", pr_head="", branch="", dirty=False, push_text="3 commit(s) pushed", push_pushed=3)
    comment = out["comment"]
    assert "- Resets: unknown — the dispatcher checks the allowance on every poll" in comment
    assert "- PR: no PR yet" in comment and "- Branch: unknown" in comment
    assert "- Pushed when the session stopped: 3 commit(s) pushed, no uncommitted changes" in comment
    assert "- pytest was not run on the pushed head" in comment
    assert "uncommitted changes are never committed or pushed" in comment


@pytest.mark.parametrize("step,fragment", [
    ("refine", "a later `--refine 500` starts a fresh session"),
    ("implement", "/implement starts again for #500 on a later poll"),
    ("review", 'the story stays in "In review"'),
])
def test_pause_next_text_per_step(step, fragment):
    assert fragment in pause(step=step)["next"]


def test_pause_of_a_conflict_round_is_for_information_only():
    out = pause(step="implement", conflict_round=True, fix_round=True, fix_round_start_head="aaa", pr_head="bbb")
    assert out["handoff_due"] is False and "(conflict round)" in out["comment"]
    assert "a fresh conflict round while the PR still conflicts with main" in out["next"]


def test_pause_of_a_fix_round_that_pushed_a_head_owes_the_hand_off_once():
    facts = {"step": "implement", "fix_round": True, "fix_round_start_head": "AAA1111", "pr_head": "bbb2222", "pr_draft": False}
    first = pause(**facts)
    assert first["handoff_due"] is True and first["post"] is False  # nothing is posted before the hand-off ran
    done = pause(**facts, handed_off=True)
    assert done["handoff_due"] is False and done["post"] is True
    assert "handed off to the Codex review loop in this run" in done["next"]


def test_pause_of_a_fix_round_whose_pr_is_still_a_draft_hands_off_nothing():
    out = pause(step="implement", fix_round=True, fix_round_start_head="aaa", pr_head="bbb", pr_draft=True)
    assert out["handoff_due"] is False and "the PR is still a draft" in out["next"]



@pytest.mark.parametrize("start,head", [("aaa", "aaa"), ("aaa", "bbb")])
def test_pause_of_a_continue_session_on_a_draft_pr_is_an_implement_pause(start, head):
    """Issue #798: a continued /implement on a draft PR pauses as /implement, so the in-flight plan continues it again."""
    out = pause(step="implement", fix_round=True, continue_session=True, fix_round_start_head=start, pr_head=head,
                pr_draft=True)
    assert out["handoff_due"] is False and out["next"].startswith("/implement starts again for #500 on a later poll")
    assert "fix round" not in out["comment"]


def test_pause_of_a_continue_session_that_left_the_pr_ready_owes_the_hand_off():
    out = pause(step="implement", fix_round=True, continue_session=True, fix_round_start_head="aaa", pr_head="bbb",
                pr_draft=False)
    assert out["handoff_due"] is True and out["post"] is False

@pytest.mark.parametrize("start,head", [("", "bbb"), ("aaa", ""), ("ABC", "abc")])
def test_pause_of_a_fix_round_with_the_same_or_unknown_head_is_tried_again(start, head):
    out = pause(step="implement", fix_round=True, fix_round_start_head=start, pr_head=head)
    assert out["handoff_due"] is False and out["next"].startswith("the fix round is tried again on a later poll")


def test_pause_comment_is_not_posted_again_for_the_same_step_and_pr():
    first = pause()["comment"].rstrip("\n")
    out = pause(gateway=Comments(first))
    assert out["post"] is False and out["stdout"] == ["#500: the pause record for /review is already the newest comment; not posting it again"]
    assert pause(gateway=Comments(first), pr_head="def5678")["post"] is True  # a new head is a new record


# ── the call contract: hpw dispatcher usage-gate ─────────────────────────────


class Factory:
    def __init__(self, *bodies: str) -> None:
        self.gateway = Comments(*bodies)

    def __call__(self, repo: str):
        return self.gateway


def run_cli(operation: str, facts: Any, monkeypatch, capsys, *bodies: str):
    import io

    from headless_pr_workflow.dispatcher import cli

    monkeypatch.setenv("DISPATCHER_LOGIN", "bot")
    monkeypatch.setattr("sys.stdin", io.StringIO(facts if isinstance(facts, str) else json.dumps(facts)))
    rc = cli._main(["usage-gate", operation, "--repo", "o/r"], gateway_factory=Factory(*bodies))
    return rc, json.loads(capsys.readouterr().out)


def test_cli_allowance_reads_the_script_output_as_text(monkeypatch, capsys):
    facts = {"step": "review", "issue": 500, "rc": 1, "decision_text": json.dumps(REFUSE)}
    rc, out = run_cli("allowance", facts, monkeypatch, capsys)
    assert rc == 0 and (out["block"], out["operation"], out["result"], out["action"], out["exit"]) == ("usage-gate", "allowance", "read", "stop", 0)
    assert out["post"] is True and out["error"] is None


def test_cli_allowance_with_an_unparseable_script_output_fails_closed(monkeypatch, capsys):
    rc, out = run_cli("allowance", {"step": "review", "issue": 500, "rc": 1, "decision_text": "not json"}, monkeypatch, capsys)
    assert (rc, out["action"], out["exit"]) == (0, "stop", 1)


def test_cli_usage_limit_and_pause(monkeypatch, capsys):
    rc, out = run_cli("usage-limit", {"step": "implement", "issue": 500, "rc": 0}, monkeypatch, capsys)
    assert (rc, out["action"]) == (0, "start")
    rc, out = run_cli("pause", PAUSE, monkeypatch, capsys)
    assert (rc, out["action"], out["post"]) == (0, "stop", True)


def test_cli_unreadable_facts_are_the_unreadable_exit(monkeypatch, capsys):
    rc, out = run_cli("pause", "[1]", monkeypatch, capsys)
    assert rc == 3 and out["result"] == "unreadable"


# ── entry equivalence: every session start applies the same gate ─────────────

REFINE = 600


def refine_entry(d: Dispatcher):
    d.add_story(REFINE, "In refinement", executor=None, labels=["type:story", "executor:claude-code-haiku"])
    return lambda **kw: d.run_refine(REFINE, **kw), f"refine {REFINE}"


ENTRIES = {"refine": refine_entry, "implement": invoke_entry, "review": review_entry, "fix round": fix_round_entry}
FACTS = {
    "start": ({}, "start"),
    "usage-limit-reached": ({"limit": "0"}, "not started, exit 0"),
    "usage-limit-invalid": ({"limit": "many"}, "not started, exit 1"),
    "allowance-refused": ({"seq": "1"}, "not started, exit 0"),
    "allowance-unreadable": ({"seq": "2"}, "not started, exit 1"),
}


@needs_tools
@pytest.mark.parametrize("case", sorted(FACTS))
def test_every_session_start_decides_the_same(tmp_path: Path, case: str):
    facts, expected = FACTS[case]
    decisions = {}
    for name, entry in ENTRIES.items():
        (tmp_path / name.replace(" ", "-")).mkdir()
        d = Dispatcher(tmp_path / name.replace(" ", "-"))
        d.fake_git()
        run, first = entry(d)
        proc = run(seq=facts.get("seq", "0"), env={"USAGE_LIMIT_SESSIONS_PER_DAY": facts.get("limit", "1000")})
        started = d.sessions[:1] == [first]
        decisions[name] = "start" if started else f"not started, exit {proc.returncode}"
    assert decisions == {name: expected for name in ENTRIES}, decisions


def test_the_invoke_script_keeps_no_copy_of_the_rule():
    text = (REPO_ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
    for name in ("allowance_comment", "usage_limit_comment", "paused_comment", "post_allowance_comment",
                 "post_usage_limit_comment", "newest_own_comment_body"):
        assert f"{name}()" not in text, name
    assert text.count("usage_gate ") >= 3


def _stream(*events: dict[str, Any]) -> str:
    return "".join(json.dumps(event) + "\n" for event in events)


@pytest.mark.parametrize("events,expected", [
    ([{"type": "result", "subtype": "error", "is_error": True, "error": "rate_limit"}], ""),
    ([{"type": "result", "subtype": "success", "is_error": True, "api_error_status": 429}], ""),
    ([{"type": "result", "subtype": "success", "is_error": False, "error": "rate_limit"}], None),
    ([{"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1780000000.5}}],
     "1780000000"),
    ([{"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1}},
      {"type": "result", "subtype": "success", "is_error": False}], None),
    ([{"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "unifiedWindows": {
        "a": {"utilization": 1, "resetsAt": 5}, "b": {"utilization": 1.2, "resetsAt": 9},
        "c": {"utilization": 0.5, "resetsAt": 99}}}}], "9"),
    ([{"type": "result", "subtype": "error", "is_error": True}], None),
    ([], None),
])
def test_limit_stop_reads_the_stream(events: list[dict[str, Any]], expected: str | None) -> None:
    assert usage_gate.limit_stop(_stream(*events)) == expected


def test_limit_stop_treats_an_unreadable_stream_as_no_limit() -> None:
    good = json.dumps({"type": "result", "subtype": "error", "is_error": True, "error": "rate_limit"})
    assert usage_gate.limit_stop(good + "\nnot json\n") is None
    assert usage_gate.limit_stop(good + "\n[1]\n") is None
