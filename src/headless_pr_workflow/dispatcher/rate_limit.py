"""The GitHub-quota stop line: ``hpw dispatcher rate-limit report`` (issue #812, spec #160 → E12)."""

# One rule decides whether a failed GitHub call hit the API quota, and one function builds the ``[RATE LIMIT]``
# line, so the board sync and every shell call site print the same text. A failure is a quota failure when its
# error text names the rate limit (primary or secondary), or names HTTP 403 or 429 while ``GET /rate_limit``
# shows ``remaining`` 0. ``GET /rate_limit`` does not count against the quota. Nothing here retries or waits.

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from .gateway import mask_tokens

CAUSE = "GitHub API rate limit used up"
NEXT = "next: the first poll after the reset retries; no PO action needed"

_NAMES_RATE_LIMIT = re.compile(r"rate limit", re.IGNORECASE)  # "API rate limit exceeded", "secondary rate limit"
_NAMES_QUOTA_STATUS = re.compile(r"(?<![\w.])(?:403|429)(?![\w.])")


def _one_line(text: str) -> str:
    return " ".join(mask_tokens(str(text)).split())


def rate_limit_line(step: str, reset: int | None, detail: str = "") -> str:
    """``[RATE LIMIT] <step>: <cause>[ — <detail>]; resets <UTC time | unknown>; next: ...`` (one line, no token)."""

    when = "unknown"
    if isinstance(reset, int):
        try:
            when = datetime.fromtimestamp(reset, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        except (OverflowError, OSError, ValueError):
            pass
    extra = f" — {_one_line(detail)}" if _one_line(detail) else ""
    return f"[RATE LIMIT] {_one_line(step)}: {CAUSE}{extra}; resets {when}; {NEXT}"


def _core(gateway: Any) -> tuple[int | None, int | None]:
    """``(remaining, reset)`` of the core quota; a figure the gateway cannot read is ``None`` (a courtesy, never a failure)."""

    reader = getattr(gateway, "rate_limit_core", None)
    try:
        if callable(reader):
            remaining, reset = reader()
            return remaining, reset
        reset_reader = getattr(gateway, "rate_limit_reset", None)
        return None, (reset_reader() if callable(reset_reader) else None)
    except Exception:  # noqa: BLE001 - the reset time is a courtesy: a failed read must not hide the quota stop
        return None, None


def report(gateway: Any, step: str, error_text: str, detail: str = "") -> str | None:
    """The ``[RATE LIMIT]`` line when ``error_text`` is a quota failure, else ``None``."""

    named = bool(_NAMES_RATE_LIMIT.search(error_text))
    if not named and not _NAMES_QUOTA_STATUS.search(error_text):
        return None
    remaining, reset = _core(gateway)
    if not named and remaining != 0:
        return None  # a 403 or 429 with quota left, or with no readable quota, is another failure
    return rate_limit_line(step, reset, detail)
