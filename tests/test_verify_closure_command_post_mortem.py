"""Tests for /verify-closure post-mortem facts, lesson proposals, retro line and template next steps."""

import os
import re
import shutil
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from headless_pr_workflow.next_step import NextStep, parse_declaration
from headless_pr_workflow.closure_verification import (
    CATCH_ALL_CHOICE,
    CATCH_ALL_HEADING,
    CheckResult,
    Issue,
    TechnicalSummary,
    VerificationBlocked,
    continue_closure,
    verify_closure,
    LESSON_PROPOSALS_HEADING,
    POST_MORTEM_HEADING,
    LessonProposal,
    lesson_proposals_section,
    parse_technical_summary,
    post_mortem_check_command,
    post_mortem_check_result,
    summary_section,
)
from tests.script_tools import host_script_path, windows_env
from tests.test_verify_closure_command import (  # noqa: F401
    SHA,
    FACTS,
    SUMMARY_TIME,
    github,
    local,
    closure_github,
)



SHA = "a" * 40
RUN_URL = "https://example.test/actions/runs/1"
SUMMARY_TIME = "2026-08-09T10:00:00Z"
CONFIRMATION_TIME = "2026-08-09T10:01:00Z"


# Issue #871: post-mortem facts, lesson proposals and the retro line.

REPO = Path(__file__).resolve().parent.parent
COMMAND_TEXT = (
    Path(__file__).resolve().parent.parent / ".claude/commands/verify-closure.md"
).read_text(encoding="utf-8")
PROPOSAL = LessonProposal(
    "Split a story before its third fix round",
    ("workflow", "implement"),
    617,
    "Fix rounds row of #11",
    "Split the story.",
    "Rounds grew.",
    "Check the fix rounds.",
)


def test_871_post_mortem_check_is_required_and_blocks_when_it_fails(
    github: Mock, local: Mock
) -> None:
    assert post_mortem_check_command(10) == (
        "scripts/hpw post-mortem closure --issue 10 --repo LauraMardones/headless-pr-workflow"
    )
    assert post_mortem_check_result(10, 0, "x\n").outcome == "PASS"
    for code in (1, 2, 127):
        assert post_mortem_check_result(10, code, "boom").outcome == "BLOCKED"

    local.check_results.return_value = [
        CheckResult("python -m pytest tests/test_verify_closure_command.py", "PASS"),
        post_mortem_check_result(10, 2, "post-mortem: cannot read issues/11"),
    ]
    with pytest.raises(VerificationBlocked, match="check is BLOCKED: scripts/hpw post-mortem"):
        verify_closure("10", github, local)

    local.check_results.return_value = local.check_results.return_value[:1]
    with pytest.raises(VerificationBlocked, match="required check is missing: scripts/hpw post-mortem"):
        verify_closure("10", github, local)


def test_871_command_runs_the_post_mortem_check_in_section_6() -> None:
    section_6 = COMMAND_TEXT.split("## 6. Run and record checks")[1].split("## 7.")[0]
    assert (
        "`scripts/hpw post-mortem closure --issue $ARGUMENTS --repo LauraMardones/headless-pr-workflow`"
        in section_6
    )
    assert "any other\n   exit is `BLOCKED`" in section_6
    section_7 = COMMAND_TEXT.split("## 7.")[1].split("## 8.")[0]
    assert "`scripts/hpw post-mortem closure`\n  check" in section_7


def test_1060_every_hpw_command_runs_through_scripts_hpw() -> None:
    plain = [
        line
        for line in COMMAND_TEXT.splitlines()
        if re.search(r"(?<![/\w-])hpw (post-mortem|next-step|dispatcher|[a-z-]+ )", line)
        and not line.startswith("- Retro:")
    ]
    assert [line for line in plain if "hpw" in line and "scripts/hpw" not in line] == plain
    flat = " ".join(COMMAND_TEXT.split())
    for command in ("post-mortem closure", "next-step render"):
        assert f"`hpw {command}" not in flat
        assert f"scripts/hpw {command}" in flat
    section_6 = COMMAND_TEXT.split("## 6. Run and record checks")[1].split("## 7.")[0]
    assert "from the root of the verified\ncheckout" in section_6
    assert "An `hpw` from `PATH`" in section_6 and "never evidence" in section_6


def test_1060_scripts_hpw_wins_over_another_copy_of_the_package(tmp_path: Path) -> None:
    checkout = tmp_path / "checkout"
    (checkout / "scripts").mkdir(parents=True)
    shutil.copy(REPO / "scripts/hpw", checkout / "scripts/hpw")
    pkg = checkout / "src/headless_pr_workflow"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "cli.py").write_text("print('ran: checkout')\n")
    other = tmp_path / "other/headless_pr_workflow"
    other.mkdir(parents=True)
    (other / "__init__.py").write_text("")
    (other / "cli.py").write_text("print('ran: other')\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "hpw").write_text("#!/bin/sh\necho ran: path\n")
    (bin_dir / "hpw").chmod(0o755)
    env = {
        **os.environ,
        **windows_env(),
        "PATH": host_script_path(str(bin_dir)),
        "PYTHONPATH": str(tmp_path / "other"),
    }
    result = subprocess.run(
        ["sh", str(checkout / "scripts/hpw"), "post-mortem", "closure"],
        env=env, capture_output=True, text=True, cwd=tmp_path,
    )
    assert result.stdout.strip() == "ran: checkout", result.stderr


def test_871_facts_section_holds_the_exact_stdout(github: Mock, local: Mock) -> None:
    result = verify_closure("10", github, local)
    assert result.post_mortem_section == f"{POST_MORTEM_HEADING}\n{FACTS}"
    assert [row.result for row in result.evidence] == ["PASS"]


def test_871_lesson_proposals_none_and_block_format() -> None:
    assert lesson_proposals_section(()) == f"{LESSON_PROPOSALS_HEADING}\nnone"
    lines = lesson_proposals_section((PROPOSAL,)).splitlines()
    assert lines[0] == LESSON_PROPOSALS_HEADING
    assert lines[2] == "#### Split a story before its third fix round"
    assert lines[4:7] == [
        "Tags: workflow, implement",
        "Seen in: #617",
        "Source: Fix rounds row of #11",
    ]
    headings = [line for line in lines if line.startswith("##### ")]
    assert headings == ["##### Lesson", "##### Why", "##### How to apply"]


def test_871_summary_template_orders_the_two_sections_after_checks() -> None:
    template = COMMAND_TEXT.split("## 9. Post the single successful summary")[1]
    order = [
        template.index(heading)
        for heading in (
            "### Checks",
            "### Post-mortem facts",
            "### Lesson proposals",
            "### PO hands-on checks",
            "### Blockers",
        )
    ]
    assert order == sorted(order)
    assert "only from a fact in `### Post-mortem facts`" in template
    assert "A proposal is not a lesson until a lessons PR merges." in template
    assert "Phase 1 writes no file" in template


def _summary_body(target_type: str = "type:epic") -> str:
    return "\n".join(
        (
            "## Technical Closure Verification",
            f"<!-- verify-closure:issue=10;main={SHA} -->",
            "",
            "- Repository: `LauraMardones/headless-pr-workflow`",
            "- Target: #10 — Epic",
            f"- Type: `{target_type}`",
            f"- Verified `main`: `{SHA}`",
            f"- Spec: specs/10-x/spec.md @ {SHA}",
            "",
            CATCH_ALL_HEADING,
            "| Issue | Title | Origin | PO choice |",
            "|---|---|---|---|",
            f"| #40 | Gap | link | {CATCH_ALL_CHOICE} |",
            "",
            "### Checks",
            "| Check | Result |",
            "|---|---|",
            "| `python -m pytest tests/test_verify_closure_command.py` | PASS |",
            f"| `{post_mortem_check_command(10)}` | PASS |",
            "",
            POST_MORTEM_HEADING,
            "| Child | Feature | Type |",
            "|---|---|---|",
            "| #11 | #12 | type:story |",
            "Totals: 1 children",
            "",
            lesson_proposals_section((PROPOSAL,)),
            "",
            "### PO hands-on checks",
            "1. `E2`",
            "   1. Open it.",
            "",
            "### Blockers",
            "none",
        )
    )


def test_871_continuation_parses_a_summary_with_both_sections(
    closure_github: Mock,
) -> None:
    summary = parse_technical_summary(_summary_body(), SUMMARY_TIME, "summary")
    assert summary == TechnicalSummary(
        10,
        "type:epic",
        SHA,
        SUMMARY_TIME,
        "summary",
        (
            "`python -m pytest tests/test_verify_closure_command.py`",
            f"`{post_mortem_check_command(10)}`",
        ),
        ("E2",),
        (40,),
        "specs/10-x/spec.md",
        1,
    )
    assert summary_section(_summary_body(), POST_MORTEM_HEADING).endswith("Totals: 1 children")
    assert "##### How to apply" in summary_section(_summary_body(), LESSON_PROPOSALS_HEADING)

    closure_github.issue.return_value = Issue(10, "Epic", "OPEN", frozenset({"type:epic"}))
    closure_github.technical_summaries.return_value = [summary]
    assert continue_closure("10", closure_github).action == "CLOSED"


def test_871_unreadable_summary_marker_is_rejected() -> None:
    with pytest.raises(VerificationBlocked, match="unreadable"):
        parse_technical_summary(_summary_body().replace("main=", "main=x"), SUMMARY_TIME, "s")


def test_871_epic_closing_evidence_names_the_retro_and_a_feature_does_not(
    closure_github: Mock,
) -> None:
    line = (
        "- Retro: specs/10-x/retro.md through a later PR"
        " — hpw post-mortem retro --epic 10 (docs/POST-MORTEM.md)"
    )
    continue_closure("10", closure_github)
    assert "- Retro:" not in closure_github.post_closing_evidence.call_args.args[1]

    closure_github.issue.return_value = Issue(10, "Epic", "OPEN", frozenset({"type:epic"}))
    closure_github.technical_summaries.return_value = [
        parse_technical_summary(_summary_body(), SUMMARY_TIME, "summary")
    ]
    continue_closure("10", closure_github)
    body = closure_github.post_closing_evidence.call_args.args[1]
    assert line in body.splitlines()
    assert body.index("- Catch-all issues listed: #40") < body.index(line) < body.index("- Blockers: none")

    closure_github.reset_mock()
    closure_github.issue.return_value = Issue(10, "Epic", "CLOSED", frozenset({"type:epic"}))
    assert continue_closure("10", closure_github).action == "REPAIRED"
    closure_github.close_issue.assert_not_called()
    assert line in closure_github.post_closing_evidence.call_args.args[1].splitlines()


def test_871_epic_without_spec_names_a_slug_placeholder(closure_github: Mock) -> None:
    closure_github.issue.return_value = Issue(10, "Epic", "OPEN", frozenset({"type:epic"}))
    closure_github.technical_summaries.return_value = [
        TechnicalSummary(10, "type:epic", SHA, SUMMARY_TIME, "summary")
    ]
    continue_closure("10", closure_github)
    assert "- Retro: specs/10-<slug>/retro.md through a later PR" in (
        closure_github.post_closing_evidence.call_args.args[1]
    )


def test_871_command_text_names_the_retro_line() -> None:
    assert (
        "- Retro: specs/<n>-<slug>/retro.md through a later PR — hpw post-mortem retro --epic <n> (docs/POST-MORTEM.md) (Epic only)"
        in COMMAND_TEXT
    )
    assert "`parse_technical_summary`" in COMMAND_TEXT


# Issue #891: the closure request names the PO's next step.


def _template_next_steps(text: str) -> dict[str | None, NextStep]:
    template = text.split("## 9. Post the single successful summary")[1]
    block = template[template.index("### Next action") :].split("```")[0]
    return parse_declaration(block.replace("<n>", "891"))


def test_891_template_next_steps_parse_with_reply_number_place_and_outcome() -> None:
    steps = _template_next_steps(COMMAND_TEXT)

    assert set(steps) == {"a", "b"}
    assert [(s.command, s.number, s.where) for s in steps.values()] == [
        ("yes", 891, "a reply on GitHub"),
        ("no", 891, "a reply on GitHub"),
    ]
    assert "/verify-closure 891" in steps["a"].then and "close" in steps["a"].then
    assert steps["b"].then


def test_891_po_check_variant_keeps_the_same_next_steps() -> None:
    assert "The two `Next step` lines stay the same in both variants" in COMMAND_TEXT


@pytest.mark.parametrize("missing", ["reply `yes` on #<n> on GitHub", "on GitHub; then run /verify-closure <n>", "#<n>"])
def test_891_a_template_missing_a_part_fails_the_parse(missing: str) -> None:
    broken = COMMAND_TEXT.replace(missing, "", 1) if missing != "#<n>" else COMMAND_TEXT.replace("reply `yes` on #<n>", "reply `yes`", 1)
    with pytest.raises(Exception):
        steps = _template_next_steps(broken)
        assert set(steps) == {"a", "b"}


# Issue #1080: a Feature under the catch-all Epic names its lessons PR.
LESSONS_LINE = (
    "- Lessons: docs/lessons/ through a later PR"
    " — 2 lesson proposals (docs/POST-MORTEM.md → retro.md)"
)


def _lessons_case(
    closure_github: Mock, target_type: str, parent: int | None, proposals: int
) -> None:
    closure_github.issue.return_value = Issue(
        10, "T", "OPEN", frozenset({target_type}), parent_number=parent
    )
    closure_github.technical_summaries.return_value = [
        TechnicalSummary(
            10, target_type, SHA, SUMMARY_TIME, "summary", lesson_proposals=proposals
        )
    ]


def test_1080_feature_under_catch_all_epic_names_the_lessons_pr(
    closure_github: Mock,
) -> None:
    _lessons_case(closure_github, "type:feature", 530, 2)
    continue_closure("10", closure_github)
    body = closure_github.post_closing_evidence.call_args.args[1]
    assert LESSONS_LINE in body.splitlines()
    assert "- Retro:" not in body

    closure_github.reset_mock()
    closure_github.issue.return_value = Issue(
        10, "T", "CLOSED", frozenset({"type:feature"}), parent_number=530
    )
    assert continue_closure("10", closure_github).action == "REPAIRED"
    assert LESSONS_LINE in closure_github.post_closing_evidence.call_args.args[1].splitlines()


@pytest.mark.parametrize(
    ("target_type", "parent", "proposals"),
    [("type:feature", 20, 2), ("type:epic", None, 2), ("type:feature", 530, 0)],
)
def test_1080_no_lessons_line_elsewhere(
    closure_github: Mock, target_type: str, parent: int | None, proposals: int
) -> None:
    _lessons_case(closure_github, target_type, parent, proposals)
    continue_closure("10", closure_github)
    body = closure_github.post_closing_evidence.call_args.args[1]
    assert "- Lessons:" not in body
    assert ("- Retro:" in body) == (target_type == "type:epic")


def test_1080_summary_counts_lesson_proposals() -> None:
    assert parse_technical_summary(_summary_body(), SUMMARY_TIME, "s").lesson_proposals == 1
    none_body = _summary_body().replace(lesson_proposals_section((PROPOSAL,)), lesson_proposals_section(()))
    assert parse_technical_summary(none_body, SUMMARY_TIME, "s").lesson_proposals == 0


def test_1080_docs_state_the_lessons_pr_rule_and_the_line() -> None:
    text = Path("docs/POST-MORTEM.md").read_text(encoding="utf-8")
    for part in (
        "`Parent epic:` is the catch-all Epic #530",
        "one lessons PR",
        "`## Index` entry",
        "not accepted, with a reason",
        "The PO merges it (ADR-011, #862)",
        "`/verify-closure` writes no file",
    ):
        assert part in text
    assert "- Lessons: docs/lessons/ through a later PR — <k> lesson proposals" in COMMAND_TEXT


def test_1101_section_9_states_the_read_rule_and_the_reason_line() -> None:
    for part in (
        "child row with type `type:bug` or a",
        "Deviation other than `none`",
        "exactly one line\n`none — read #<n>[, #<n>...]: <reason>` that names every such child",
        "With no bug and no deviation, a bare `none` stays allowed",
        "A\nproposal still needs a fact row as its `Source:`",
        "- `type:bug`: the bug's body and its merged PR's description.",
        "- `review blocker`: the P1/P0 Codex findings and the `CHANGES_REQUESTED` review",
        "- `CI loop`: the names of the failed test parts and the failing tests of each",
        "- `rework`: the comments around each `reopened` event",
        "- `residual risk`: the `residual risk:` items of the latest implement Session",
    ):
        assert part in COMMAND_TEXT, part


def test_1101_command_runs_the_lessons_check_before_posting_and_rewrites() -> None:
    check = "scripts/hpw post-mortem lessons --issue <n> --repo LauraMardones/headless-pr-workflow --summary <draft>"
    assert f"| `{check}` | PASS |" in COMMAND_TEXT
    assert COMMAND_TEXT.index(check) < COMMAND_TEXT.index("## Continuation after PO confirmation")
    for part in ("Before posting", "On exit `1`", "rewrite `### Lesson proposals`", "run the check again, without asking the PO", "GET reads only"):
        assert part in " ".join(COMMAND_TEXT.split()), part


def test_1101_docs_describe_the_lessons_check_and_the_retro_rule() -> None:
    text = " ".join(Path("docs/POST-MORTEM.md").read_text(encoding="utf-8").split())
    for part in (
        "hpw post-mortem lessons --issue <n> --repo <owner/repo> --summary <draft file>",
        "## Lessons check",
        "lessons: #<n> not named",
        "`none — read #<n>[, #<n>...]: <reason>`",
        "exits `1`",
        "prints `lessons: ok` and exits `0`",
        "`lessons` exits `1` when the section leaves a bug or deviation child unnamed",
        "holds a proposal",
        "is no proposal",
    ):
        assert part in text, part


def test_1143_epic_branch_and_section_9_state_the_features_first_rule() -> None:
    text = " ".join(COMMAND_TEXT.split())
    for part in (
        "Read each Feature's `### Lesson proposals` section first (section 9).",
        "read the `### Lesson proposals` section of each direct child Feature's latest closure summary first",
        "look for causes that two or more Features share",
        "such a proposal names each Feature's fact row on `Source:`",
        "only for a Feature whose section is a bare `none`, or missing, while its facts include a bug or a deviation",
        "Features read: lessons section of <#f, ... | none>; bugs and P1 findings again of <#f, ... | none>",
        "every Feature under the Epic appears on it exactly once",
        "When the section is a reason line, it names the Features with a bug or a deviation",
        "A Feature with no closure summary makes it exit `2`",
    ):
        assert part in text, part
    assert "checked by #1143" not in text


def test_1143_template_shows_the_features_read_line_first_in_the_section() -> None:
    template = COMMAND_TEXT[COMMAND_TEXT.index("### Lesson proposals\n(Epic only") :]
    first = template.splitlines()[1]
    assert "Features read: lessons section of <#f, ... | none>; bugs and P1 findings again of <#f, ... | none>" in first


def test_1143_docs_describe_the_features_read_line_and_the_group_rule() -> None:
    text = " ".join(Path("docs/POST-MORTEM.md").read_text(encoding="utf-8").split())
    for part in ("Features read:", "Group rule", "exactly `none`", "named twice", "exits `2` with a one-line reason"):
        assert part in text, part
