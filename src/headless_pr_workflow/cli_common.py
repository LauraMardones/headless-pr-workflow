"""Shared helper for the hpw command groups: prints a GitHub CLI failure."""

from __future__ import annotations

import json
import sys

from .github import GHCommandError


def _print_gh_error(error: GHCommandError, *, as_json: bool) -> int:
    if as_json:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": error.error,
                    "command": error.command,
                    "returncode": error.returncode,
                    "stderr": error.stderr,
                },
                indent=2,
            )
        )
    else:
        print(error, file=sys.stderr)
    return 1
