"""The ``Delivery:`` line of a catch-all sort blocker and the ``decision_blocker`` event (issue #1172, Feature #1162 → F18.1, F18.2).

AC 1: the sort's Decision outcome and the docs state both ``Delivery:`` forms. AC 2: a question awaiting delivery counts as
sorted and is held. AC 3: a trusted weekly sort blocker is never due. AC 4: every other case stays due in both modes.
AC 5: ``notify.py`` reads a sort blocker only through ``placement.is_weekly_sort_blocker``.
"""

from __future__ import annotations

import ast
import io
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest

from headless_pr_workflow.catch_all import CATCH_ALL_FEATURE
from headless_pr_workflow.dispatcher import cli, notify, placement
from headless_pr_workflow.dispatcher.cli import main as dispatcher_main
from headless_pr_workflow.dispatcher.facts import has_sort_entry
from headless_pr_workflow.dispatcher.scheduler import choose_next
from headless_pr_workflow.next_step import render

from tests.test_dispatcher_facts_block import PO, FakeGateway, spec_line, story_body, summary
from tests.test_dispatcher_scheduler import LIMITS, skips

ROOT = Path(__file__).resolve().parent.parent
NOTIFY_PY = ROOT / "src/headless_pr_workflow/dispatcher/notify.py"
ISSUE = 1146
BOT = "hpw-automation[bot]"
CONDITIONS = ("security", "data-loss", "outage", "work-in-progress")
WEEKLY = "Delivery: weekly list"
SORT = "Declared by: claude-code (/catch-all-sort)"


def immediate(condition: str) -> str:
    return f"Delivery: immediate — {condition}: the finding's Origin names it."


def sort_blocker(delivery: str | None = WEEKLY, declared_by: str | None = SORT) -> str:
    """A sort Decision declaration in the shape of the sort's comments (#1146), with ``Delivery:`` after ``Effect on Epic:``."""

    lines = [
        "## Blocked Declaration", "Type: decision", f"Blocks: #{ISSUE}",
        "Feature: #538 Feature: Catch-all: work found outside an Epic's scope",
        "Epic: #530 Epic: Standing catch-all: maintenance and out-of-scope findings",
        "Found under: #306 Epic: Tech Lead", "Question: Which home takes the finding?", "Options:",
        "a) Epic #418 (merged spec).", "b) A new Epic.", f"c) Close #{ISSUE} as not planned.", "Recommendation: a",
        "Effect on Epic: #306 Epic: Tech Lead", "a) unchanged; closed.", "b) unchanged; closed.", "c) unchanged; closed.",
        *([delivery] if delivery is not None else []), *([declared_by] if declared_by is not None else []),
        f"Next step a: run `/spec 418` in Claude Code or Codex; then the next `/refine {ISSUE}` resumes.",
    ]  # fmt: skip
    return "\n".join(lines) + "\n"


def comment(body: str, at: str, *, login: str = BOT, user_type: str = "Bot", association: str = "NONE") -> dict[str, Any]:
    return {"body": body, "created_at": at, "html_url": f"https://github.com/o/r/issues/{ISSUE}#c-{at}", "id": len(at),
            "user": {"login": login, "type": user_type}, "author_association": association}  # fmt: skip


def due(comments: list[dict[str, Any]], mode: str) -> dict[str, Any] | None:
    return notify.decision_blocker_due(comments, mode, PO)


T1, T2, T3 = "2027-01-01T09:00:00Z", "2027-01-01T10:00:00Z", "2027-01-01T11:00:00Z"
WEEKLY_BLOCKER = comment(sort_blocker(), T1)


# ── AC 3: the weekly form sends nothing ───────────────────────────────────────


@pytest.mark.parametrize("mode", notify.MODES)
def test_ac3_a_trusted_weekly_sort_blocker_is_not_due(mode):
    assert due([WEEKLY_BLOCKER], mode) is None


@pytest.mark.parametrize("mode", notify.MODES)
def test_ac3_after_a_lifting_unblock_it_stays_not_due(mode):
    lifted = [WEEKLY_BLOCKER, comment("Decision a.\n/unblock", T2, login=PO, user_type="User", association="OWNER")]
    assert notify.latest_decision_blocker(lifted, PO)["unblocked"] is True  # the /unblock lifts it
    assert due(lifted, mode) is None


def run_cli(monkeypatch, capsys, mode: str, comments: list[dict[str, Any]]) -> dict[str, Any]:
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(comments).encode("utf-8")), encoding="utf-8"))
    assert dispatcher_main(["notify", "decision-blocker", "--mode", mode, "--po-login", PO]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1, lines
    return json.loads(lines[0])


@pytest.mark.parametrize("mode", notify.MODES)
def test_ac3_the_cli_prints_event_null_for_the_weekly_form(monkeypatch, capsys, mode):
    assert run_cli(monkeypatch, capsys, mode, [WEEKLY_BLOCKER])["event"] is None
    out = run_cli(monkeypatch, capsys, mode, [comment(sort_blocker(immediate("outage")), T1)])
    assert out["event"] == "decision_blocker" and out["since"] == T1


# ── AC 4: every other case stays due ──────────────────────────────────────────


DUE_CASES = {
    **{f"immediate {c}": comment(sort_blocker(immediate(c)), T1) for c in CONDITIONS},
    "no Delivery line (before #1172)": comment(sort_blocker(delivery=None), T1),
    "no Delivery and no Declared by line (older sort)": comment(sort_blocker(delivery=None, declared_by=None), T1),
    "neither form": comment(sort_blocker("Delivery: next Tuesday"), T1),
    "empty-looking weekly": comment(sort_blocker("Delivery: weekly"), T1),
    "ADR-009 refinement blocker": comment(sort_blocker(declared_by=f"Declared by: claude-code (/refine-story {ISSUE})"), T1),
    "/implement blocker": comment(sort_blocker(declared_by=f"Declared by: claude-code (/implement {ISSUE})"), T1),
    "another session's decision blocker": comment(sort_blocker(declared_by="Declared by: codex (/review 1194)"), T1),
}


@pytest.mark.parametrize("mode", notify.MODES)
@pytest.mark.parametrize("name", DUE_CASES)
def test_ac4_the_immediate_form_and_every_other_blocker_stay_due(name, mode):
    blocker = DUE_CASES[name]
    found = due([comment("hello", "2027-01-01T08:00:00Z"), blocker], mode)
    assert found is not None and found["created_at"] == T1 and found["body"] == blocker["body"], name


@pytest.mark.parametrize("mode", notify.MODES)
def test_ac4_an_untrusted_weekly_looking_blocker_is_read_as_today(mode):
    # The suppression is trust-gated: the answer is the one for the same comment without a Delivery line. ``scan`` picks
    # the newest decision declaration whoever wrote it; ``open`` reads only trusted ones, as before #1172.
    untrusted = comment(sort_blocker(), T2, login="stranger", user_type="User")
    without_line = comment(sort_blocker(delivery=None), T2, login="stranger", user_type="User")
    trusted_older = comment(sort_blocker(immediate("security")), T1)
    found = due([trusted_older, untrusted], mode)
    assert found is not None and found["created_at"] == due([trusted_older, without_line], mode)["created_at"]
    assert found["created_at"] == (T2 if mode == "scan" else T1)


def test_ac4_in_scan_a_newest_weekly_blocker_is_not_replaced_by_an_older_immediate_one():
    older = comment(sort_blocker(immediate("data-loss")), T1)
    newer = comment(sort_blocker(), T2)
    assert due([older, newer], "scan") is None
    assert due([newer, comment(sort_blocker(immediate("outage")), T3)], "scan")["created_at"] == T3


# ── AC 2: a question awaiting delivery counts as sorted and is held ───────────


FORMS = {"weekly": WEEKLY, **{c: immediate(c) for c in CONDITIONS}}


def test_ac2_each_delivery_form_is_sorted_and_held_with_the_body_unchanged(monkeypatch, capsys):
    monkeypatch.setenv("DECISION_BLOCKER_PO_LOGIN", PO)
    monkeypatch.delenv("GH_TOKEN", raising=False)
    gw = FakeGateway()
    gw.add_issue(10, ["type:epic", "prio:P1"], spec_line())
    gw.comment(10, summary(), login=BOT, kind="Bot")
    gw.add_issue(CATCH_ALL_FEATURE, ["type:feature", "prio:P1"],
                 story_body().replace("Feature group:", "X:") + "\nCriterion prefix: F1\n")  # fmt: skip
    gw.comment(CATCH_ALL_FEATURE, summary(), login=BOT, kind="Bot")  # the Epic and the Feature are refined
    numbers = {}
    for offset, (name, delivery) in enumerate(FORMS.items()):
        number = 40 + offset
        numbers[number] = name
        gw.add_issue(number, ["type:task", "executor:claude-code-sonnet", "prio:P2"],
                     story_body(feature=CATCH_ALL_FEATURE))  # fmt: skip
        gw.comment(number, sort_blocker(delivery), login=BOT, kind="Bot")
    bodies = {i["number"]: i["body"] for i in gw.issues if i["number"] in numbers}

    assert cli.main(["facts", "read", "--repo", "o/r"], gateway_factory=lambda repo: gw) == 0
    out = json.loads(capsys.readouterr().out)
    decision = choose_next(out, in_implementation=[], limits=LIMITS)

    unsorted = {i["number"]: i["unsorted"] for i in out["issues"]}
    assert {n: unsorted[n] for n in numbers} == {n: False for n in numbers}
    assert {n: skips(decision).get(n) for n in numbers} == {n: "open-decision-blocker" for n in numbers}
    assert decision.action is None or decision.action["issue"] not in numbers
    assert {i["number"]: i["body"] for i in gw.issues if i["number"] in numbers} == bodies
    assert not [c for c in gw.calls if c.startswith("WRITE")]
    assert not any(has_sort_entry(b) for b in bodies.values())


# ── AC 1: the texts ───────────────────────────────────────────────────────────


def _text(path: str) -> str:
    return (ROOT / path).read_text(encoding="utf-8")


SORT_TEXTS = {
    "catch-all-sort.md": _text(".claude/commands/catch-all-sort.md"),
    "REFINEMENT-PIPELINE.md → Catch-all sort": _text("docs/REFINEMENT-PIPELINE.md").split("### Catch-all sort", 1)[1],
}
REQUIRED = [
    "exactly one `Delivery:` line",
    "`Delivery: weekly list`",
    "`Delivery: immediate — <security | data-loss | outage | work-in-progress>: <one-sentence reason>`",
    "`security` an active security risk",
    "`data-loss` a risk of data loss",
    "`outage` an outage",
    "`work-in-progress` work in progress that cannot safely continue without the PO's decision",
    "a doubt is `weekly list`",
    '--command "#<n>: Decision <letter>" --number <CATCH_ALL_FEATURE> --where "a reply on GitHub" --then "the dispatcher applies the choice and the next run resumes"',
    "the body stays unchanged and no sort entry is written",
    "Declared by: claude-code (/catch-all-sort)",
]


@pytest.mark.parametrize("name", SORT_TEXTS)
@pytest.mark.parametrize("phrase", REQUIRED)
def test_ac1_both_sort_texts_state_the_delivery_rule(name, phrase):
    assert phrase.lower() in " ".join(SORT_TEXTS[name].split()).lower(), (name, phrase)


def test_ac1_the_declaration_format_lists_delivery_between_effect_on_epic_and_declared_by():
    status = _text("docs/PROJECT-STATUS.md")
    block = status.split("### Declaration format", 1)[1].split("```", 2)[1]
    fields = [line.split(":", 1)[0] for line in block.splitlines() if ":" in line]
    assert fields.index("Effect on Epic") + 1 == fields.index("Delivery") == fields.index("Declared by") - 1
    assert "catch-all sort's Type: decision declaration" in block


@pytest.mark.parametrize("path", ["docs/DISPATCHER-CONFIG.md", "docs/commands/dispatcher-scheduler.md"])
def test_the_dispatcher_docs_state_the_weekly_delivery_and_the_hold(path):
    text = " ".join(_text(path).split())
    assert "Delivery: weekly list" in text and "#1172" in text and "open-decision-blocker" in text, path


def test_ac1_the_weekly_next_action_is_a_reply_the_placement_rule_reads():
    step = render(f"#{ISSUE}: Decision <letter>", CATCH_ALL_FEATURE, "a reply on GitHub",
                  "the dispatcher applies the choice and the next run resumes")  # fmt: skip
    reply = re.search(r"`([^`]+)`", step).group(1).replace("<letter>", "b")
    assert CATCH_ALL_FEATURE == 538 and f"on #{CATCH_ALL_FEATURE}" in step
    assert placement._CHOICE.match(reply) is not None


def test_ac1_the_weekly_next_action_names_the_catch_all_feature_on_538():
    sort = " ".join(SORT_TEXTS["catch-all-sort.md"].split())
    pipeline = " ".join(SORT_TEXTS["REFINEMENT-PIPELINE.md → Catch-all sort"].split())
    assert "`<CATCH_ALL_FEATURE>` the number read from `src/headless_pr_workflow/catch_all.py`" in sort
    assert f"weekly placement list on #{CATCH_ALL_FEATURE} (the catch-all Feature)" in pipeline

# ── AC 5: one reading of a catch-all sort blocker ─────────────────────────────


def own_patterns(source: str) -> list[str]:
    """The ``Delivery:`` or ``Declared by:`` patterns a module passes to a ``re`` call or compiles itself."""

    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and getattr(node.func.value, "id", "") == "re":
            for arg in node.args[:1]:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and re.search(r"Delivery|Declared", arg.value, re.I):
                    found.append(arg.value)
    return found


def test_ac5_notify_calls_the_public_reading_and_copies_no_pattern():
    source = NOTIFY_PY.read_text(encoding="utf-8")
    assert own_patterns(source) == []
    assert "from .placement import is_weekly_sort_blocker" in source and "is_weekly_sort_blocker(_body(" in source


@pytest.mark.parametrize("copy", [
    '_DELIVERY = re.compile(r"^Delivery:[ \\t]*weekly list", re.M)\n',
    'def f(b):\n    return re.search(r"^Declared by:.*catch-all", b)\n',
])
def test_ac5_the_check_fails_when_notify_defines_its_own_pattern(copy):
    assert own_patterns(NOTIFY_PY.read_text(encoding="utf-8") + "\n" + copy) != []


def test_ac5_the_public_reading_needs_the_explicit_weekly_value():
    assert placement.is_weekly_sort_blocker(sort_blocker()) is True
    assert placement.is_weekly_sort_blocker(sort_blocker(delivery=None)) is False
    assert placement._is_weekly(sort_blocker(delivery=None)) is True  # the listing rule still lists it (#1170)
    assert placement.is_weekly_sort_blocker(sort_blocker(declared_by=f"Declared by: claude-code (/implement {ISSUE})")) is False
