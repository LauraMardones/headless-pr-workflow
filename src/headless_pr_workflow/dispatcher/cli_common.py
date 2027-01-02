"""Names the ``hpw dispatcher`` CLI files share: the argument patterns, the block list,
the argument parser class and the one-line JSON printer, so no file imports ``cli.py``.
"""

from __future__ import annotations

import argparse
import json
import re
from typing import Callable, Sequence

from .gateway import Gateway
from .write import Result

GatewayFactory = Callable[[str], Gateway]

_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SHA_OR_DASH = re.compile(r"^(-|[0-9a-fA-F]{7,40})$")
_ITEM = re.compile(r"^[A-Za-z0-9_.-]+$")
_SHA = re.compile(r"^[0-9a-fA-F]{7,40}$")
# The worker compares heads with GitHub's own: only a full SHA is accepted, and it is kept in lower case (#528).
_FULL_SHA = re.compile(r"^[0-9a-fA-F]{40}$")
_BRANCH = re.compile(r"^[A-Za-z0-9_./-]+$")
_BLOCKS = ("write", "marker", "state", "facts", "scheduler", "status", "in-flight", "session-blocker", "merge-gates", "merge-step", "cleanup-retry", "usage-gate", "conflict-round", "codex-worker", "catch-all", "admission", "failure-stop", "no-feature-note", "catch-all-age", "missing-parent-note", "notify", "trial", "board", "rate-limit", "session-slot")


class InvalidArguments(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # noqa: D401 - argparse hook
        raise InvalidArguments(message)


def _positive(text: str) -> int:
    if not re.fullmatch(r"[1-9][0-9]*", text or ""):
        raise argparse.ArgumentTypeError(f"must be a positive integer: {text!r}")
    return int(text)


def _issue_list(text: str) -> list[int]:
    if not (text or "").strip():
        return []
    return [_positive(part.strip()) for part in text.split(",")]


def _operation_of(argv: Sequence[str]) -> str:
    return argv[1] if len(argv) > 1 and argv[0] in _BLOCKS else ""


def _block_of(argv: Sequence[str]) -> str:
    return argv[0] if argv and argv[0] in _BLOCKS[1:] else "write"


def _emit(result: Result) -> int:
    print(json.dumps(result.to_dict(), separators=(", ", ": ")))
    return result.exit_code
