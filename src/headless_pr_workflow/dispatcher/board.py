"""The start-of-run board check: ``hpw dispatcher board check`` (issue #779)."""

# The dispatcher run stops before any session when the repository has no Projects
# (v2) board or the board cannot be read. The board is read through the gateway
# (``list_board_items``, every page); the run keeps no copy of it. A board with
# more pages than the gateway's cap is read as far as the cap and the check still
# passes with a warning, as the Bash reader did.
#
# Result words and exit codes: ``read`` (0), ``missing`` (1: no board), ``unreadable`` (3).

from __future__ import annotations

from .gateway import BoardMissingError, BoardPageCapError, Gateway, GatewayError
from .write import Result, log

BLOCK = "board"
OPERATION = "check"


def check(gateway: Gateway, repo: str) -> Result:
    """Read the board once; report whether one exists and can be read."""

    try:
        items = len(gateway.list_board_items().cards)
    except BoardPageCapError as exc:
        log(f"Warning: {exc}; board results may be incomplete.")
        return Result(OPERATION, "read", fields={"items": None, "capped": True}, block=BLOCK)
    except BoardMissingError as exc:
        return Result(OPERATION, "missing", error=f"No GitHub Projects (v2) board found on {repo}. ({exc.reason})",
                      fields={"items": None, "capped": False}, block=BLOCK)  # fmt: skip
    except GatewayError as exc:
        return Result(OPERATION, "unreadable", error=str(exc), fields={"items": None, "capped": False}, block=BLOCK)
    return Result(OPERATION, "read", fields={"items": items, "capped": False}, block=BLOCK)
