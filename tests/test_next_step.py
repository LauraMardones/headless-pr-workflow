"""The shared next-step source (issue #605): ``headless_pr_workflow.next_step``,
``hpw next-step render`` and the ``Next step`` boundary of
``scripts/lib/decision-blocker.sh``."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from headless_pr_workflow.cli import main as hpw_main
from headless_pr_workflow.next_step import (
    PLACES,
    TERMINAL,
    NextStep,
    NextStepError,
    build,
    parse,
    parse_declaration,
    render,
)
from headless_pr_workflow.review_policy import CODEX_REVIEW_TRIGGER_PHRASE
from tests.script_tools import BASH, host_env, requires


ROOT = Path(__file__).resolve().parents[1]
PARTS = {"command": "/implement", "number": 605, "where": "Claude Code or Codex", "then": "the story starts"}


def test_render_names_the_three_parts() -> None:
    assert render(**PARTS) == "Next step: run `/implement 605` in Claude Code or Codex; then the story starts."


def test_a_reply_on_github_names_the_exact_reply_and_where_to_post_it() -> None:
    text = render("/unblock", 605, "a reply on GitHub", "the dispatcher resumes the story.")

    assert text == "Next step: reply `/unblock` on #605 on GitHub; then the dispatcher resumes the story."


@pytest.mark.parametrize(
    ("part", "value", "message"),
    [
        ("command", "", "the command is missing"),
        ("command", "   ", "the command is missing"),
        ("number", "", "the issue or PR number is missing"),
        ("number", 0, "the issue or PR number is missing"),
        ("number", "abc", "the issue or PR number is missing"),
        ("where", "", "where to run it is missing"),
        ("then", "", "what happens afterwards is missing"),
        ("then", " . ", "what happens afterwards is missing"),
    ],
)
def test_render_rejects_each_missing_part(part: str, value: object, message: str) -> None:
    with pytest.raises(NextStepError, match=message):
        render(**{**PARTS, part: value})


@pytest.mark.parametrize("where", list(PLACES) + ["Claude Code or Codex", "Codex or Claude Code"])
def test_allowed_places(where: str) -> None:
    parts = {**PARTS, "number": None} if where == TERMINAL else PARTS
    assert build(**{**parts, "where": where}).where == where


@pytest.mark.parametrize(
    "where",
    ["Slack", "a terminal window", "Claude Code or a reply on GitHub", "Codex or Codex", "Claude Code, Codex or a reply on GitHub"],
)
def test_a_place_outside_the_allowed_places_is_rejected(where: str) -> None:
    with pytest.raises(NextStepError, match="where to run it must be one of"):
        render(**{**PARTS, "where": where})


@pytest.mark.parametrize("part", ["command", "then"])
@pytest.mark.parametrize("phrase", [CODEX_REVIEW_TRIGGER_PHRASE, CODEX_REVIEW_TRIGGER_PHRASE.upper()])
def test_a_text_with_the_codex_review_trigger_phrase_is_rejected(part: str, phrase: str) -> None:
    with pytest.raises(NextStepError, match="never its trigger phrase"):
        render(**{**PARTS, part: f"post {phrase} on the PR"})


def test_parse_rejects_a_text_with_the_codex_review_trigger_phrase() -> None:
    line = f"Next step: run `/implement 605` in Codex; then post {CODEX_REVIEW_TRIGGER_PHRASE}."

    with pytest.raises(NextStepError, match="never its trigger phrase"):
        parse(line)


@pytest.mark.parametrize("where", ["Claude Code", "Codex", "Claude Code or Codex", "a reply on GitHub"])
@pytest.mark.parametrize("option", [None, "a"])
def test_round_trip(where: str, option: str | None) -> None:
    step = build("hpw pr-takeover", 12, where, "the merge continues", option)

    assert parse(step.text) == step


@pytest.mark.parametrize(
    "line",
    [
        "Next step: run `/implement` in Codex; then the story starts.",
        "Next step: run `/implement 605`; then the story starts.",
        "Next step: run `/implement 605` in Codex.",
        "Next step: run `/implement 605` in Slack; then the story starts.",
        "Next step: reply `/unblock` on GitHub; then the story starts.",
        "Next step: n/a",
    ],
    ids=["no-number", "no-place", "no-outcome", "bad-place", "reply-no-number", "n/a"],
)
def test_parse_fails_for_each_missing_part(line: str) -> None:
    with pytest.raises(NextStepError):
        parse(line)


def test_parse_rejects_a_line_that_is_no_next_step() -> None:
    with pytest.raises(NextStepError, match="not a next step"):
        parse("Resume instruction: n/a")


# --- the #545 case: a decision blocker names a next step per option ----------

def _decision_declaration_545() -> str:
    step_a = build("/spec", 418, "Claude Code or Codex",
                   "the PO merges the spec PR and the next `/refine 545` continues", option="a")
    step_b = build("/unblock", 545, "a reply on GitHub",
                   "the next `/refine 545` continues with the current spec", option="b")
    return "\n".join([
        "## Blocked Declaration",
        "Type: decision",
        "Checked: docs/PROJECT-STATUS.md, docs/decisions/ADR-*.md, Epic #418 → Decisions; no existing decision found",
        "Question: Does the answer change the spec of Epic #418?",
        "Options: a) change the spec — the story waits for a spec PR",
        "b) keep the spec — refinement continues",
        "Recommendation: a — the answer changes an acceptance criterion.",
        "Declared by: claude",
        "Blocks: #545 — Story",
        "Unblocked when: the PO replies with a decision and a line that is exactly `/unblock`",
        "Owner: PO",
        "State of in-progress work: none",
        step_a.text,
        step_b.text,
    ])


def test_545_decision_blocker_names_spec_418_in_claude_code_for_option_a() -> None:
    steps = parse_declaration(_decision_declaration_545())

    assert set(steps) == {"a", "b"}
    assert steps["a"] == NextStep("/spec", 418, "Claude Code or Codex",
                                  "the PO merges the spec PR and the next `/refine 545` continues", "a")
    assert "`/spec 418`" in steps["a"].text and "Claude Code" in steps["a"].text
    for letter, step in steps.items():
        assert parse(step.text) == step
        assert step.text.startswith(f"Next step {letter}: ")


def test_parse_declaration_fails_when_an_option_step_lacks_a_part() -> None:
    body = _decision_declaration_545().replace(" in Claude Code or Codex", "")

    with pytest.raises(NextStepError, match="lacks a part"):
        parse_declaration(body)


def test_parse_declaration_rejects_a_repeated_option() -> None:
    body = _decision_declaration_545()
    line_a = body.splitlines()[-2]

    with pytest.raises(NextStepError, match="appears twice"):
        parse_declaration(body + "\n" + line_a)


# --- hpw next-step render ------------------------------------------------------

def _render_args(**overrides: str) -> list[str]:
    parts = {"--command": "/implement", "--number": "605", "--where": "Claude Code or Codex", "--then": "the story starts"}
    parts.update(overrides)
    args = ["next-step", "render"]
    for flag, value in parts.items():
        if value is not None:
            args += [flag, value]
    return args


def test_cli_prints_the_same_text_as_the_function(capsys: pytest.CaptureFixture[str]) -> None:
    assert hpw_main(_render_args()) == 0

    assert capsys.readouterr().out == render(**PARTS) + "\n"


def test_cli_json_prints_the_three_parts(capsys: pytest.CaptureFixture[str]) -> None:
    assert hpw_main(_render_args() + ["--json"]) == 0

    data = json.loads(capsys.readouterr().out)
    assert data == {**PARTS, "text": render(**PARTS)}


@pytest.mark.parametrize(
    ("flag", "message"),
    [
        ("--command", "the command is missing"),
        ("--number", "the issue or PR number is missing"),
        ("--where", "where to run it is missing"),
        ("--then", "what happens afterwards is missing"),
    ],
)
def test_cli_exits_1_with_a_stderr_message_on_a_missing_part(
    flag: str, message: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert hpw_main(_render_args(**{flag: None})) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert message in captured.err


def test_cli_exits_1_on_a_place_that_is_not_allowed(capsys: pytest.CaptureFixture[str]) -> None:
    assert hpw_main(_render_args(**{"--where": "Slack"})) == 1

    assert "where to run it must be one of" in capsys.readouterr().err


@pytest.mark.parametrize("args", [["next-step", "draw"], ["next-step"], _render_args() + ["--colour", "red"]])
def test_cli_exits_2_on_a_usage_error(args: list[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        hpw_main(args)

    assert exc.value.code == 2


# --- hpw next-step check -------------------------------------------------------

@pytest.mark.parametrize("where", ["Claude Code or Codex", "a reply on GitHub"])
def test_check_accepts_a_rendered_line_of_both_shapes(where: str, capsys: pytest.CaptureFixture[str]) -> None:
    line = render("/unblock" if where.startswith("a reply") else "/implement", 605, where, "the story starts")

    assert hpw_main(["next-step", "check", "--line", line]) == 0
    assert capsys.readouterr().out == line + "\n"
    assert hpw_main(["next-step", "check", "--line", line, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["number"] == 605


@pytest.mark.parametrize(
    ("line", "message"),
    [
        ("Next step: run `/implement` in Codex; then it goes on.", "lacks a part"),
        ("Next step: run `/implement 9`; then it goes on.", "lacks a part"),
        ("Next step: run `/implement 9` in Codex.", "lacks a part"),
        ("", "not a next step"),
    ],
)
def test_check_rejects_a_line_with_a_missing_part(line: str, message: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert hpw_main(["next-step", "check", "--line", line]) == 1

    captured = capsys.readouterr()
    assert captured.out == "" and captured.err.startswith("next-step: ") and message in captured.err


_SHELL_CALLER = r"""
set -u
hpw="$REPO/scripts/hpw"
step=$("$hpw" next-step render --command /spec --number 418 --where "Claude Code or Codex" \
    --then "the PO merges the spec PR")
printf 'text=%s\n' "$step"
"$hpw" next-step render --command /spec --number 418 --where "Claude Code" --then "" 2>err.txt
printf 'missing=%s\n' "$?"
printf 'err=%s\n' "$(cat err.txt)"
"$hpw" next-step render --command /unblock --number 605 --where "a reply on GitHub" --then "x" --json \
    | jq -r '[.command, (.number | tostring), .where, .then] | join("|")'
"""


@requires("bash", "jq")
def test_bash_caller_gets_the_text_and_the_exit_codes(tmp_path: Path) -> None:
    env = {**host_env(), "REPO": ROOT.as_posix()}

    result = subprocess.run([BASH, "-c", _SHELL_CALLER], cwd=tmp_path, env=env, capture_output=True,
                            text=True, timeout=120)

    lines = result.stdout.splitlines()
    assert result.returncode == 0, result.stderr
    assert lines[0] == "text=" + render("/spec", 418, "Claude Code or Codex", "the PO merges the spec PR")
    assert lines[1] == "missing=1"
    assert lines[2] == "err=next-step: what happens afterwards is missing"
    assert lines[3] == "/unblock|605|a reply on GitHub|x"


# --- scripts/lib/decision-blocker.sh: Options ends before a Next step ---------

_CONTEXT_CALLER = r"""
set -eu
. "$REPO/scripts/lib/decision-blocker.sh"
decision_blocker_context "$(cat "$BODY")" "Story" "https://example.test/545"
"""


@requires("bash", "jq")
def test_decision_blocker_context_options_stop_before_a_next_step_line(tmp_path: Path) -> None:
    body = tmp_path / "body.txt"
    body.write_text(_decision_declaration_545(), encoding="utf-8")
    env = {**host_env(), "REPO": ROOT.as_posix(), "BODY": body.as_posix()}

    result = subprocess.run([BASH, "-c", _CONTEXT_CALLER], cwd=tmp_path, env=env, capture_output=True,
                            text=True, timeout=60)

    assert result.returncode == 0, result.stderr
    context = json.loads(result.stdout)
    assert context["options"] == (
        "a) change the spec — the story waits for a spec PR\nb) keep the spec — refinement continues"
    )
    assert context["recommendation"] == "a — the answer changes an acceptance criterion."
    # Issue #608: the next steps are their own field, never part of another one.
    assert context["next_steps"].startswith("Next step a:")
    assert "Next step" not in json.dumps({k: v for k, v in context.items() if k != "next_steps"})


@requires("bash", "jq")
def test_decision_blocker_context_options_stop_before_a_plain_next_step_line(tmp_path: Path) -> None:
    body = tmp_path / "body.txt"
    body.write_text(
        "## Blocked Declaration\nType: decision\nOptions: a) one — x\nb) two — y\n"
        + render("/unblock", 545, "a reply on GitHub", "refinement continues") + "\n",
        encoding="utf-8",
    )
    env = {**host_env(), "REPO": ROOT.as_posix(), "BODY": body.as_posix()}

    result = subprocess.run([BASH, "-c", _CONTEXT_CALLER], cwd=tmp_path, env=env, capture_output=True,
                            text=True, timeout=60)

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["options"] == "a) one — x\nb) two — y"


# --- Issue #890: a next step without a number, in a terminal --------------------

CHECK = "gh run list --workflow dispatcher.yml --branch main --limit 5"
TERMINAL_PARTS = {"command": CHECK, "number": None, "where": TERMINAL, "then": "the PO sees whether the trigger runs"}
TERMINAL_LINE = f"Next step: run `{CHECK}` in a terminal; then the PO sees whether the trigger runs."


def test_render_without_a_number_in_a_terminal_returns_the_number_less_line() -> None:
    assert render(**TERMINAL_PARTS) == TERMINAL_LINE
    assert render(**{**TERMINAL_PARTS, "number": ""}) == TERMINAL_LINE


def test_parse_reads_the_number_less_line_back_with_a_command_that_ends_in_a_number() -> None:
    step = parse(TERMINAL_LINE)

    assert (step.command, step.number, step.where, step.then) == (CHECK, None, TERMINAL, TERMINAL_PARTS["then"])
    assert step.as_dict().keys() == {"command", "where", "then", "text"}
    assert parse(render(**{**TERMINAL_PARTS, "option": "b"})).option == "b"
    assert parse_declaration(f"Question: x\n{TERMINAL_LINE}\n")[None].number is None


@pytest.mark.parametrize("part", ["command", "then"])
def test_the_number_less_form_rejects_a_missing_part(part: str) -> None:
    with pytest.raises(NextStepError, match="missing"):
        render(**{**TERMINAL_PARTS, part: ""})
    with pytest.raises(NextStepError, match="where to run it is missing"):
        render(**{**TERMINAL_PARTS, "where": ""})


@pytest.mark.parametrize("part", ["command", "then"])
def test_the_number_less_form_rejects_the_codex_review_trigger_phrase(part: str) -> None:
    with pytest.raises(NextStepError, match="never its trigger phrase"):
        render(**{**TERMINAL_PARTS, part: f"post {CODEX_REVIEW_TRIGGER_PHRASE}"})


@pytest.mark.parametrize("where", ["Claude Code", "Codex", "Claude Code or Codex", "a reply on GitHub"])
def test_only_the_terminal_may_omit_the_number(where: str) -> None:
    with pytest.raises(NextStepError, match="the issue or PR number is missing"):
        render(**{**TERMINAL_PARTS, "where": where})


def test_a_terminal_step_with_a_number_is_rejected() -> None:
    with pytest.raises(NextStepError, match="names no issue or PR number"):
        render(**{**TERMINAL_PARTS, "number": 5})


def test_cli_without_a_number_prints_the_number_less_line(capsys: pytest.CaptureFixture[str]) -> None:
    args = _render_args(**{"--number": None, "--command": CHECK, "--where": TERMINAL, "--then": TERMINAL_PARTS["then"]})

    assert hpw_main(args) == 0
    assert capsys.readouterr().out == TERMINAL_LINE + "\n"
    assert hpw_main(args + ["--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert "number" not in data and data["text"] == TERMINAL_LINE and data["where"] == TERMINAL


def test_cli_numbered_output_is_unchanged(capsys: pytest.CaptureFixture[str]) -> None:
    assert hpw_main(_render_args()) == 0
    assert capsys.readouterr().out == "Next step: run `/implement 605` in Claude Code or Codex; then the story starts.\n"


def test_cli_check_reads_the_number_less_line(capsys: pytest.CaptureFixture[str]) -> None:
    assert hpw_main(["next-step", "check", "--line", TERMINAL_LINE, "--json"]) == 0
    assert "number" not in json.loads(capsys.readouterr().out)


# --- the quoted working title of the catch-all sort's new-Epic option (#1009) ---

_TITLE_COMMAND = '/spec "Standing review of flaky tests"'
_TITLE_THEN = "the PO replies Home: #<epic> with /unblock on #1012"


def test_a_quoted_working_title_with_spaces_round_trips() -> None:
    step = build(_TITLE_COMMAND, 1012, "Claude Code or Codex", _TITLE_THEN, option="b")

    assert step.text == (
        'Next step b: run `/spec "Standing review of flaky tests" 1012` in Claude Code or Codex; '
        "then the PO replies Home: #<epic> with /unblock on #1012."
    )
    assert parse(step.text) == NextStep(_TITLE_COMMAND, 1012, "Claude Code or Codex", _TITLE_THEN, "b")


def test_a_quoted_working_title_ending_in_a_number_keeps_the_issue_number_apart() -> None:
    step = parse(render('/spec "Phase 2"', 1012, "Claude Code or Codex", "the spec PR opens", option="b"))

    assert (step.command, step.number) == ('/spec "Phase 2"', 1012)


def test_a_quoted_working_title_without_the_issue_number_is_rejected() -> None:
    with pytest.raises(NextStepError, match="the issue or PR number is missing"):
        render(_TITLE_COMMAND, None, "Claude Code or Codex", _TITLE_THEN)
    with pytest.raises(NextStepError, match="lacks a part"):
        parse(f"Next step b: run `{_TITLE_COMMAND}` in Claude Code or Codex; then {_TITLE_THEN}.")


@pytest.mark.parametrize(
    ("command", "message"),
    [
        ('/spec "Flaky `pytest` runs"', "the working title must not contain a backtick"),
        ('/spec ""', "the working title is missing"),
        ('/spec "Flaky tests', "the working title must be one quoted text"),
        ('/spec "Flaky" "tests"', "the working title must be one quoted text"),
    ],
    ids=["backtick", "empty", "unbalanced", "two-titles"],
)
def test_an_invalid_working_title_is_rejected_naming_the_title(command: str, message: str) -> None:
    with pytest.raises(NextStepError, match=message):
        render(command, 1012, "Claude Code or Codex", _TITLE_THEN)


def test_cli_renders_the_quoted_working_title(capsys: pytest.CaptureFixture[str]) -> None:
    args = _render_args(**{"--command": _TITLE_COMMAND, "--number": "1012", "--then": _TITLE_THEN})
    assert hpw_main(args + ["--json"]) == 0

    data = json.loads(capsys.readouterr().out)
    assert data["command"] == _TITLE_COMMAND and data["number"] == 1012
    assert parse(data["text"]) == NextStep(_TITLE_COMMAND, 1012, "Claude Code or Codex", _TITLE_THEN)
    lettered = data["text"].replace("Next step:", "Next step b:", 1)
    assert parse(lettered) == NextStep(_TITLE_COMMAND, 1012, "Claude Code or Codex", _TITLE_THEN, "b")


def test_parse_declaration_reads_a_four_option_catch_all_blocker() -> None:
    steps = [
        build("/spec", 566, "Claude Code or Codex",
              "the PO merges the spec PR and the next `/refine 1012` resumes", option="a"),
        build(_TITLE_COMMAND, 1012, "Claude Code or Codex", _TITLE_THEN, option="b"),
        build("/unblock", 1012, "a reply on GitHub", "the issue is closed as not planned with Decision c", option="c"),
        build("/unblock", 1012, "a reply on GitHub", "the issue is refined as a PO one-off with Decision d", option="d"),
    ]
    body = "\n".join([
        "## Blocked Declaration",
        "Type: decision",
        "Checked: specs/530-standing-slask-epic/spec.md → Decisions; no existing decision found",
        "Question: Which home does the finding of #1012 get?",
        "Options: a) Epic #566 — a Feature with the draft criteria below",
        "b) a new Epic — the PO writes its spec",
        "c) close as not planned — the finding is dropped",
        "d) PO one-off — spec #566 → Decisions decides the content",
        "Recommendation: d — a merged spec decides the content.",
        *(step.text for step in steps),
        "Proposals (not scope): only the PO's /spec session makes them scope (ADR-009 item 4).",
    ])

    read = parse_declaration(body)

    assert list(read) == ["a", "b", "c", "d"]
    assert list(read.values()) == steps

