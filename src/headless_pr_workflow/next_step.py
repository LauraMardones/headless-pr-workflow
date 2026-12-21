"""The one source of the PO's next-step text (issue #605, Epic #566)."""

# A next step names three parts: the command with its issue or PR number,
# where to run it, and what happens afterwards. ``render`` builds the text
# from the parts and rejects an empty or invalid part; ``parse`` reads the
# parts back from a rendered line, so the producers' tests and the E4 check
# (``tests/test_next_step_kinds_check.py``) use one parser.
#
# Three line shapes, chosen by the place:
#
# - a session command: ``Next step: run `/spec 418` in Claude Code or Codex; then <outcome>.``
# - a reply on GitHub: ``Next step: reply `/unblock` on #605 on GitHub; then <outcome>.``
# - a terminal command for a notification that concerns no issue or PR (issue
#   #890): ``Next step: run `gh run list --limit 5` in a terminal; then <outcome>.``
#   It is the only line without a number, and the terminal is the only place
#   that has none; every other place requires the number.
#
# A session command may carry one quoted working title (issue #1009): the
# catch-all sort's option for a new Epic is
# ``Next step b: run `/spec "<working title>" 1009` in Claude Code or Codex; then <outcome>.``
# It still names the catch-all issue's number; ``build`` checks the title and
# names it in its error.
#
# A reply is written on the issue or PR, so its command keeps the exact text
# the PO posts (``/unblock`` must be a line of its own, docs/PROJECT-STATUS.md
# → Resolution) and the number names where to post it. A ``Type: decision``
# declaration carries one ``Next step <letter>:`` line per option.
#
# The text never contains the Codex review trigger phrase (AGENTS.md → Codex
# Review Requests): a next step names the command that posts it.

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from .review_policy import CODEX_REVIEW_TRIGGER_PHRASE


CLAUDE_CODE = "Claude Code"
CODEX = "Codex"
GITHUB_REPLY = "a reply on GitHub"
TERMINAL = "a terminal"
PLACES: tuple[str, ...] = (CLAUDE_CODE, CODEX, GITHUB_REPLY, TERMINAL)
# Two places join only as session places: a command written in a reply on
# GitHub is not run in a session, so it does not pair with one.
SESSION_PLACES: tuple[str, ...] = (CLAUDE_CODE, CODEX)

LABEL = "Next step"
_LABEL_RE = r"Next step(?: (?P<option>[a-z]))?:"
_SESSION_LINE = re.compile(
    rf"^{_LABEL_RE} run `(?P<command>[^`\n]+) (?P<number>[1-9][0-9]*)` in (?P<where>[^;\n]+); then (?P<then>[^\n]+)\.$"
)
_TERMINAL_LINE = re.compile(
    rf"^{_LABEL_RE} run `(?P<command>[^`\n]+)` in a terminal; then (?P<then>[^\n]+)\.$"
)
_REPLY_LINE = re.compile(
    rf"^{_LABEL_RE} reply `(?P<command>[^`\n]+)` on #(?P<number>[1-9][0-9]*) on GitHub; then (?P<then>[^\n]+)\.$"
)
_LINE_START = re.compile(rf"^{_LABEL_RE}")


class NextStepError(ValueError):
    """A part is missing or invalid; the message names the part."""


def _check_working_title(command: str) -> None:
    """Raise unless a slash command with a quote carries exactly one non-empty quoted title after its name."""
    _, _, rest = command.partition(" ")
    if rest.count('"') != 2 or not (rest.startswith('"') and rest.endswith('"')):
        raise NextStepError('the working title must be one quoted text after the command, as in `/spec "<working title>"`')
    title = rest[1:-1].strip()
    if not title:
        raise NextStepError("the working title is missing")
    if "`" in title:
        raise NextStepError("the working title must not contain a backtick")


@dataclass(frozen=True)
class NextStep:
    command: str
    number: int | None
    where: str
    then: str
    option: str | None = None

    @property
    def text(self) -> str:
        label = f"{LABEL} {self.option}:" if self.option else f"{LABEL}:"
        if self.where == TERMINAL:
            return f"{label} run `{self.command}` in a terminal; then {self.then}."
        if self.where == GITHUB_REPLY:
            return f"{label} reply `{self.command}` on #{self.number} on GitHub; then {self.then}."
        return f"{label} run `{self.command} {self.number}` in {self.where}; then {self.then}."

    def as_dict(self) -> dict[str, object]:
        data = asdict(self)
        if self.option is None:
            del data["option"]
        if self.number is None:
            del data["number"]
        data["text"] = self.text
        return data


def normalize_where(where: str) -> str:
    """Return the allowed place, or raise: one of PLACES, or two session places joined by "or"."""
    value = " ".join((where or "").split())
    if not value:
        raise NextStepError("where to run it is missing")
    if value in PLACES:
        return value
    parts = value.split(" or ")
    if len(parts) == 2 and all(p in SESSION_PLACES for p in parts) and parts[0] != parts[1]:
        return value
    allowed = ", ".join(f"`{p}`" for p in PLACES)
    raise NextStepError(f"where to run it must be one of {allowed}, or `Claude Code or Codex`; got `{value}`")


def build(command: str, number: int | str | None, where: str, then: str, option: str | None = None) -> NextStep:
    """Check every part and return the next step; raise NextStepError naming a missing or invalid part."""
    command = " ".join((command or "").split())
    if not command:
        raise NextStepError("the command is missing")
    if command.startswith("/") and '"' in command:
        _check_working_title(command)
    if "`" in command:
        raise NextStepError("the command must not contain a backtick")
    where = normalize_where(where)
    if where == TERMINAL:
        if number is not None and str(number).strip():
            raise NextStepError("a next step in a terminal names no issue or PR number")
        number = None
    else:
        try:
            number = int(str(number if number is not None else "").strip())
        except ValueError:
            raise NextStepError("the issue or PR number is missing") from None
        if number < 1:
            raise NextStepError("the issue or PR number is missing")
    then = " ".join((then or "").split()).rstrip(".").rstrip()
    if not then:
        raise NextStepError("what happens afterwards is missing")
    if option is not None and not re.fullmatch(r"[a-z]", option):
        raise NextStepError("the option must be one lower-case letter")
    for part in (command, then):
        if CODEX_REVIEW_TRIGGER_PHRASE in part.lower():
            raise NextStepError("a next step names the command that requests a Codex review, never its trigger phrase")
    return NextStep(command=command, number=number, where=where, then=then, option=option)


def render(command: str, number: int | str | None, where: str, then: str, option: str | None = None) -> str:
    """The one-line next-step text; raise NextStepError on a missing or invalid part."""
    return build(command, number, where, then, option).text


def parse(line: str) -> NextStep:
    """Read the three parts back from one rendered line; raise NextStepError when a part is missing."""
    line = (line or "").strip()
    match = _TERMINAL_LINE.match(line)
    if match is not None:
        where = TERMINAL
        number = None
    else:
        match = _SESSION_LINE.match(line)
        if match is None:
            match = _REPLY_LINE.match(line)
            where = GITHUB_REPLY
        else:
            where = match.group("where")
        number = match.group("number") if match else None
    if match is None:
        if not _LINE_START.match(line):
            raise NextStepError("the line is not a next step")
        raise NextStepError(
            "the next step lacks a part: it must name the command with its number, where to run it and what happens afterwards"
        )
    step = build(match.group("command"), number, where, match.group("then"), match.group("option"))
    if step.text != line:
        raise NextStepError("the next step is not in the rendered form")
    return step


def parse_declaration(body: str) -> dict[str | None, NextStep]:
    """Every ``Next step:`` and ``Next step <letter>:`` line of a comment, by option letter (None for the plain field)."""
    steps: dict[str | None, NextStep] = {}
    for raw in (body or "").replace("\r", "").split("\n"):
        if _LINE_START.match(raw.strip()):
            step = parse(raw)
            if step.option in steps:
                raise NextStepError(f"the next step for option {step.option or '(none)'} appears twice")
            steps[step.option] = step
    return steps
