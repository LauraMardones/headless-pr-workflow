"""Refine Session Summaries name the PO's next step (issue #612, Epic #566).

The refine rule lives in ``.claude/commands/refine*.md`` and the tests read
those texts. The steps themselves come from the shared source, rendered
through the ``hpw next-step render`` CLI and read back by the shared parser.
"""

import re
from pathlib import Path

import pytest

from headless_pr_workflow.cli import main
from headless_pr_workflow.next_step import NextStepError, parse


ROOT = Path(__file__).resolve().parents[1]
COMMANDS = ("refine", "refine-epic", "refine-feature", "refine-story", "refine-task", "refine-bug")
DECISION_PREFIX = "Needs PO decision — "


def read(name: str) -> str:
    return (ROOT / ".claude" / "commands" / f"{name}.md").read_text(encoding="utf-8")


def render_cli(capsys, command: str, number: int, where: str, then: str) -> str:
    code = main(["next-step", "render", "--command", command, "--number", str(number),
                 "--where", where, "--then", then])
    assert code == 0
    return capsys.readouterr().out.strip()


def refine_next_action(rendered: str, answered: bool) -> str:
    """The `Next action:` line the refine rule produces from a rendered step."""
    value = rendered.removeprefix("Next step: ")
    return f"Next action: {value if answered else DECISION_PREFIX + value}"


@pytest.mark.parametrize("name", COMMANDS)
def test_open_decision_blocker_names_the_reply_and_the_next_run(name: str) -> None:
    text = read(name)

    assert "Next action: Needs PO decision — <next step>" in text
    assert "hpw next-step render --command /unblock" in text
    assert "Decision <letter>" in text and "a line `/unblock`" in text
    assert "a reply on GitHub" in text
    assert "the dispatcher's next run starts `/refine <n>`" in text


@pytest.mark.parametrize("name", COMMANDS)
def test_scope_answer_without_spec_pr_names_spec_command_place_and_follow_up(name: str) -> None:
    text = read(name)

    assert "--command /spec --number <epic>" in text
    assert '--where "Claude Code or Codex"' in text
    assert "the PO merges the spec PR and the next `/refine <n>` resumes" in text


@pytest.mark.parametrize("name", COMMANDS)
def test_scope_answer_with_spec_pr_open_names_review_and_merge_on_github(name: str) -> None:
    text = read(name)

    assert "the PO's review and merge of spec PR #<pr> on GitHub" in text
    assert "--number <pr>" in text
    assert "the next `/refine <n>` resumes" in text


@pytest.mark.parametrize("name", COMMANDS)
def test_after_an_answer_the_next_action_never_reads_needs_po_decision(name: str) -> None:
    text = read(name)

    assert re.search(r"with no \"Needs PO decision\", after the PO's answer", text)


def test_refine_rule_forbids_needs_po_decision_after_an_answer() -> None:
    assert 'After an answer, `Next action:` never reads "Needs PO decision"' in read("refine")


@pytest.mark.parametrize("name", COMMANDS)
def test_flow_owned_outcomes_and_checks_line_are_unchanged(name: str) -> None:
    text = read(name)

    assert "`Next action: Ready for implementation`" in text
    assert "`Next action: Refined; blocked by #X`" in text
    assert "`Checks run:` line carries the result: `refine-check — pass`" in text or name == "refine"


def test_issue_545_replay_names_spec_418_where_and_what_follows(capsys) -> None:
    # `Decision a` + `/unblock` on #545: the answer changes scope, no spec PR is open.
    rendered = render_cli(
        capsys, "/spec", 418, "Claude Code or Codex",
        "the PO merges the spec PR and the next `/refine 545` resumes",
    )
    step = parse(rendered)
    line = refine_next_action(rendered, answered=True)

    assert step.command == "/spec" and step.number == 418
    assert step.where == "Claude Code or Codex"
    assert step.then == "the PO merges the spec PR and the next `/refine 545` resumes"
    assert "Needs PO decision" not in line
    assert line.startswith("Next action: run `/spec 418` in Claude Code or Codex")
    assert parse("Next step: " + line.removeprefix("Next action: ")) == step


def test_open_decision_step_is_read_back_by_the_shared_parser(capsys) -> None:
    rendered = render_cli(capsys, "/unblock", 545, "a reply on GitHub", "the dispatcher's next run starts `/refine 545`")
    line = refine_next_action(rendered, answered=False)
    step = parse("Next step: " + line.removeprefix(f"Next action: {DECISION_PREFIX}"))

    assert line.startswith("Next action: Needs PO decision — reply `/unblock` on #545 on GitHub")
    assert step.command == "/unblock" and step.number == 545 and step.where == "a reply on GitHub"


def test_spec_pr_open_step_is_read_back_and_names_the_pr(capsys) -> None:
    rendered = render_cli(capsys, "review and merge the spec PR", 640, "a reply on GitHub", "the next `/refine 545` resumes")
    line = refine_next_action(rendered, answered=True)

    assert "Needs PO decision" not in line
    assert parse(rendered).number == 640


def test_a_needs_po_decision_line_after_an_answer_is_not_a_next_step() -> None:
    with pytest.raises(NextStepError):
        parse("Next step: Needs PO decision")


def test_dispatcher_facts_reads_next_action_only_for_the_waited_for_spec() -> None:
    # Issue #872 narrows #612 AC 4: the facts read `Next action:` only for the spec a failed summary waits for,
    # never for a status (`refine_check` still comes from `Checks run:`).
    facts = (ROOT / "src" / "headless_pr_workflow" / "dispatcher" / "facts.py").read_text(encoding="utf-8")

    uses = [line for line in facts.splitlines() if "_NEXT_ACTION" in line and not line.lstrip().startswith("#")]
    assert len(uses) == 2 and uses[0].startswith("_NEXT_ACTION = ") and "line = _NEXT_ACTION.search(body)" in uses[1]
    assert "_CHECK_RESULT" in facts


# --- catch-all sort (issue #1063) ---------------------------------------------------
# `catch-all-sort` is a producer of `refine-decision-summary` (docs/NEXT-STEP-KINDS.md) but is not in
# COMMANDS, whose tests assert refine-only text; its Session Summary rule is checked here.

def catch_all_sort_summary_rule() -> str:
    return read("catch-all-sort").split("\n## Session Summary\n", 1)[1]


def test_catch_all_sort_decision_next_action_names_command_place_and_follow_up() -> None:
    rule = catch_all_sort_summary_rule()

    assert "Next action: <\"Sorted; refinement next\", or \"Needs PO decision — <next step>\">" in rule
    assert "`Needs PO decision — <next step>`" in rule
    assert "hpw next-step render --command /unblock --number <n>" in rule
    assert '--where "a reply on GitHub"' in rule
    assert "--then \"the dispatcher's next run starts `/refine <n>`\"" in rule
    assert "without its leading `Next step: `" in rule
    assert "never written by hand" in rule
    assert "`Next action: Sorted; refinement next`" in rule


def test_catch_all_sort_decision_next_action_is_read_back_by_the_shared_parser(capsys) -> None:
    then = "the dispatcher's next run starts `/refine 1032`"
    rendered = render_cli(capsys, "/unblock", 1032, "a reply on GitHub", then)
    line = refine_next_action(rendered, answered=False)
    step = parse("Next step: " + line.removeprefix(f"Next action: {DECISION_PREFIX}"))

    assert line.startswith(f"Next action: {DECISION_PREFIX}reply `/unblock` on #1032 on GitHub")
    assert step.command == "/unblock" and step.number == 1032
    assert step.where == "a reply on GitHub" and step.then == then
