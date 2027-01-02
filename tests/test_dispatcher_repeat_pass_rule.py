"""The repeated-pass rule: ``hpw dispatcher in-flight repeat-pass`` (issue #1216, ADR-014).

After a finished story the run takes the work in flight again before it asks the scheduler for new work;
after a skip, a failed story and in a dry run it does not. The script test is
``tests/test_dispatcher_repeat_pass_run.py``.
"""

from __future__ import annotations

import json

import pytest

from headless_pr_workflow.dispatcher import in_flight
from headless_pr_workflow.dispatcher.cli import main


def test_after_a_finished_story_the_pass_runs_again():
    result = in_flight.repeat_pass("finished", dry_run=False)
    assert (result.result, result.fields["repeat_pass"]) == ("read", True)


@pytest.mark.parametrize("end, dry_run, reason", [
    ("skip", False, "a skip repeats no pass"),
    ("failed", False, "a failed story ends the run"),
    ("finished", True, "a dry run runs no pass"),
    ("skip", True, "a skip repeats no pass"),
])
def test_no_pass_after_a_skip_a_failure_or_in_a_dry_run(end, dry_run, reason):
    result = in_flight.repeat_pass(end, dry_run=dry_run)
    assert result.result == "read"
    assert result.fields == {"repeat_pass": False, "reason": reason}


def test_a_run_for_one_issue_repeats_no_pass(capsys):
    result = in_flight.repeat_pass("finished", dry_run=False, scheduled=False)
    assert result.fields == {"repeat_pass": False, "reason": "a run for one --issue repeats no pass"}
    code, out = _cli(capsys, "--repo", "o/r", "--end", "finished", "--scheduled", "false")
    assert (code, out["repeat_pass"]) == (0, False)


def test_the_default_is_a_scheduled_run():
    result = in_flight.repeat_pass("finished", dry_run=False)
    assert result.fields == in_flight.repeat_pass("finished", dry_run=False, scheduled=True).fields
    assert result.fields["repeat_pass"] is True


@pytest.mark.parametrize("end", ["", "Finished", "stopped"])
def test_an_unknown_end_is_unreadable(end):
    result = in_flight.repeat_pass(end, dry_run=False)
    assert result.result == "unreadable" and "repeat_pass" not in result.fields


def _cli(capsys, *args: str) -> tuple[int, dict]:
    code = main(["in-flight", "repeat-pass", *args])
    return code, json.loads(capsys.readouterr().out)


def test_the_command_prints_the_rule_on_one_json_line(capsys):
    code, out = _cli(capsys, "--repo", "o/r", "--end", "finished", "--dry-run", "false")
    assert code == 0
    assert out["block"] == "in-flight" and out["operation"] == "repeat-pass" and out["repeat_pass"] is True


def test_the_command_passes_the_dry_run(capsys):
    code, out = _cli(capsys, "--repo", "o/r", "--end", "finished", "--dry-run", "true")
    assert (code, out["repeat_pass"]) == (0, False)


@pytest.mark.parametrize("args, code", [
    (("--repo", "o/r", "--end", "bogus"), 3),           # unreadable: the script keeps the old order
    (("--repo", "o/r", "--end", "finished", "--dry-run", "yes"), 2),
    (("--end", "finished"), 2),
])
def test_bad_input_is_no_repeat(capsys, args, code):
    got, out = _cli(capsys, *args)
    assert got == code and out["ok"] is False and "repeat_pass" not in out

