"""Command files tell a session to write the facts lines and the effect of each option (issue #1111, Feature #1104)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from headless_pr_workflow.blocker_facts import missing_lines

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = ROOT / ".claude" / "commands"

PRODUCERS = (
    "refine.md",
    "refine-epic.md",
    "refine-feature.md",
    "refine-story.md",
    "refine-task.md",
    "refine-bug.md",
    "catch-all-sort.md",
    "implement.md",
    "review.md",
)
# The files of the kinds docs/NEXT-STEP-KINDS.md lists for a `Type: decision` declaration.
DECISION_KINDS = {
    "refine-decision-blocker": PRODUCERS[:7],
    "implement-decision-blocker": ("implement.md",),
    "implement-waiver-blocker": ("implement.md",),
    "review-decision-blocker": ("review.md",),
    "review-waiver-blocker": ("review.md",),
}
DECISION_FILES = sorted({name for names in DECISION_KINDS.values() for name in names})

FACTS_STATEMENTS = (
    "run `hpw blocker facts --repo <owner/repo> --issue <n>`",
    "write its `Feature:`, `Epic:` and `Found under:` lines right after `Blocks:`",
    "a fact printed as `unknown` or `none` is written as printed and the declaration is still posted",
)
EFFECT_STATEMENTS = (
    "write `Effect on Epic:` right after `Recommendation:`",
    "with the Epic of the fourth line of the command's output",
    "`<letter>) <effect on the Epic's goal>; <effect on when the Epic can close>` line for every option letter of `Options`, in that order",
    "also for an option that is not recommended",
)
DECISIONS_STATEMENT = "it is not recorded in a Feature's or Epic's `## Decisions`"


def _text(name: str) -> str:
    return (COMMANDS / name).read_text(encoding="utf-8")


def _lacking(text: str, statements: tuple[str, ...]) -> list[str]:
    return [statement for statement in statements if statement not in text]


@pytest.mark.parametrize("name", PRODUCERS)
def test_command_file_tells_the_session_to_write_the_facts_lines(name: str) -> None:
    assert _lacking(_text(name), FACTS_STATEMENTS) == [], name


@pytest.mark.parametrize("name", DECISION_FILES)
def test_decision_command_file_tells_the_session_to_write_the_effect_of_every_option(name: str) -> None:
    assert _lacking(_text(name), EFFECT_STATEMENTS) == [], name


@pytest.mark.parametrize("name", DECISION_FILES)
def test_decision_command_file_keeps_the_effect_out_of_decisions(name: str) -> None:
    assert DECISIONS_STATEMENT in _text(name), name


def test_the_check_fails_on_a_file_without_the_instruction() -> None:
    old = (ROOT / "tests" / "fixtures" / "catch-all-sort-7f2bd16.md").read_text(encoding="utf-8")
    assert _lacking(old, FACTS_STATEMENTS) == list(FACTS_STATEMENTS)
    assert _lacking(old, EFFECT_STATEMENTS) == list(EFFECT_STATEMENTS)
    assert DECISIONS_STATEMENT not in old
    for name in PRODUCERS:
        stripped = _text(name).replace("hpw blocker facts", "hpw blocker")
        assert _lacking(stripped, FACTS_STATEMENTS), name


def _example_step(kind: str) -> tuple[str, str]:
    """The letter and the `Next step <letter>:` line of the kind's example in docs/NEXT-STEP-KINDS.md."""

    for line in (ROOT / "docs" / "NEXT-STEP-KINDS.md").read_text(encoding="utf-8").splitlines():
        if line.startswith(f"| {kind} |"):
            match = re.search(r"(Next step ([a-z]):[^`]*(?:`[^`]*`[^`]*)*?\.)``", line)
            assert match, kind
            return match.group(2), match.group(1)
    raise AssertionError(f"{kind} is not listed in docs/NEXT-STEP-KINDS.md")


def _declaration(kind: str, *, drop: str | None = None) -> str:
    letter, step = _example_step(kind)
    letters = [chr(ord("A") + i) for i in range(max(2, ord(letter.upper()) - ord("A") + 1))]
    effects = [f"{item}) goal effect {item}; closure effect {item}" for item in letters if item != drop]
    return "\n".join(
        [
            "## Blocked Declaration",
            "Blocks: #1111",
            "Feature: #1104 Feature",
            "Epic: #566 Epic",
            "Found under: none",
            "Type: decision",
            "Checked: docs",
            "Question: Which one?",
            "Options:",
            *[f"{item}) option {item} — consequence" for item in letters],
            "Recommendation: A, reason",
            "Effect on Epic: #566 Epic",
            *effects,
            step,
            "Unblocked when: the PO replies",
        ]
    )


@pytest.mark.parametrize("kind", sorted(DECISION_KINDS))
def test_a_declaration_built_for_each_decision_kind_passes_the_shared_check(kind: str) -> None:
    assert missing_lines(_declaration(kind)) == []


@pytest.mark.parametrize("kind", sorted(DECISION_KINDS))
def test_a_declaration_without_one_options_effect_line_fails(kind: str) -> None:
    assert missing_lines(_declaration(kind, drop="B")) == ["Effect on Epic: option B"]
