"""Where a blocked issue belongs, and whether a Blocked Declaration says so (issue #1109, Feature #1104).

The reader gives an issue's Feature, Epic, Found under and the Epic a decision's effect is about, each as
``#<n> <title>``, ``none`` or ``unknown``, from live GitHub reads. The check names the lines a declaration body lacks.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass
from typing import Any, Callable, Mapping

from .closure_model import _FOUND_UNDER
from .dispatcher.admission import issue_type
from .dispatcher.facts import _FEATURE_GROUP, _PARENT_EPIC
from .dispatcher.gateway import Gateway, GatewayError, GhGateway

NONE = "none"
UNKNOWN = "unknown"

_FIELD = re.compile(r"^[A-Z][A-Za-z -]+:")
_OPTION = re.compile(r"^\s*(?:[-*]\s*)?([A-Z])\)")
_DECISION = re.compile(r"^Type:[ \t]*decision\b", re.I | re.M)


@dataclass(frozen=True)
class BlockerFacts:
    feature: str
    epic: str
    found_under: str
    effect_epic: str

    def to_dict(self) -> dict[str, str]:
        return {"feature": self.feature, "epic": self.epic, "found_under": self.found_under, "effect_epic": self.effect_epic}

    def lines(self) -> list[str]:
        return [
            f"Feature: {self.feature}",
            f"Epic: {self.epic}",
            f"Found under: {self.found_under}",
            f"Effect on Epic: {self.effect_epic}",
        ]


def _reference(pattern: re.Pattern[str], body: str) -> int | None:
    match = pattern.search(body)
    return int(match.group(1)) if match else None


def _named(gateway: Gateway, number: int | None) -> str:
    if number is None:
        return NONE
    try:
        title = gateway.issue_title(number)
    except GatewayError:
        return UNKNOWN
    return f"#{number} {title}".rstrip()


def read_facts(gateway: Gateway, issue: int) -> BlockerFacts:
    """The facts of one issue, read now; an unreadable issue or reference gives ``unknown``, never an error."""

    try:
        body = gateway.issue_body(issue)
        kind = issue_type(gateway.issue_labels(issue), gateway.issue_native_type(issue))
    except GatewayError:
        return BlockerFacts(UNKNOWN, UNKNOWN, UNKNOWN, UNKNOWN)

    if kind == "feature":
        feature = _named(gateway, issue)
        epic = _named(gateway, _reference(_PARENT_EPIC, body))
    elif kind == "epic":
        feature = NONE
        epic = _named(gateway, issue)
    else:
        feature = _named(gateway, _reference(_FEATURE_GROUP, body))
        epic = _named(gateway, _reference(_PARENT_EPIC, body))
    found_under = _named(gateway, _reference(_FOUND_UNDER, body))
    effect_epic = found_under if found_under != NONE else epic
    return BlockerFacts(feature, epic, found_under, effect_epic)


def _section(lines: list[str], start: int) -> list[str]:
    """The lines of the field that starts at ``lines[start]``, up to the next field header."""

    rest = lines[start].split(":", 1)[1]
    section = [rest]
    for line in lines[start + 1:]:
        if _FIELD.match(line):
            break
        section.append(line)
    return section


def _letters(section: list[str]) -> list[str]:
    return [match.group(1) for match in (_OPTION.match(line) for line in section) if match]


def missing_lines(body: str) -> list[str]:
    """The names a declaration body lacks; empty when it is complete. Reads no GitHub state."""

    lines = body.splitlines()
    missing = [name for name in ("Feature", "Epic", "Found under") if not any(line.startswith(f"{name}:") for line in lines)]
    if not _DECISION.search(body):
        return [f"{name}:" for name in missing]
    result = [f"{name}:" for name in missing]
    starts = {name: next((i for i, line in enumerate(lines) if line.startswith(f"{name}:")), None) for name in ("Options", "Effect on Epic")}
    if starts["Effect on Epic"] is None:
        return result + ["Effect on Epic:"]
    options = _letters(_section(lines, starts["Options"])) if starts["Options"] is not None else []
    effects = set(_letters(_section(lines, starts["Effect on Epic"])))
    return result + [f"Effect on Epic: option {letter}" for letter in options if letter not in effects]


def main(argv: list[str] | None = None, *, gateway_factory: Callable[[str], Gateway] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hpw blocker")
    sub = parser.add_subparsers(dest="operation", required=True)
    facts = sub.add_parser("facts", help="Print the Feature, Epic, Found under and Effect on Epic of an issue.")
    facts.add_argument("--repo", required=True, help="Repository as <owner/repo>.")
    facts.add_argument("--issue", required=True, type=int, help="Issue number.")
    facts.add_argument("--json", action="store_true", help="Print one JSON object.")
    args = parser.parse_args(argv)
    if "/" not in args.repo or args.issue < 1:
        print("blocker facts needs --repo <owner/repo> and a positive --issue", file=sys.stderr)
        return 2
    result = read_facts((gateway_factory or GhGateway)(args.repo), args.issue)
    if args.json:
        print(json.dumps(result.to_dict()))
    else:
        print("\n".join(result.lines()))
    return 0
