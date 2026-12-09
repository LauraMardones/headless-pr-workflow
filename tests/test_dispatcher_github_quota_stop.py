"""A used-up GitHub quota stops the invoke script's reads with a named cause (issue #838, spec #160 → E12).

Drives the real ``scripts/dispatcher-invoke.sh`` with the fakes in ``tests/dispatcher_fakes.py``. A wrapper
around the fake ``gh`` fails one read the way ``gh`` does when the quota is used up (HTTP 403, "API rate limit
exceeded") or with a ``502``. The line itself is built by ``hpw dispatcher rate-limit report`` (issue #812, see
``tests/test_dispatcher_rate_limit.py``); this file tests the call sites: one line per failed read on a quota
error, none on another error, no session and no GitHub write afterwards.
"""

from __future__ import annotations

import pytest

from tests.dispatcher_fakes import BASH, Dispatcher, needs_tools

pytestmark = needs_tools

STORY = 500
OTHER = 501
PR = 900
HEAD = "a" * 40
RESET = "2026-12-25T12:00:00Z"
NEXT = "next: the first poll after the reset retries; no PO action needed"

WRAPPER = r"""#!/usr/bin/env bash
# Fails the reads whose arguments match $MOCK_DIR/quota_match from the $MOCK_DIR/quota_from-th such call on.
case "${1:-} ${2:-}" in
    "api rate_limit")
        echo "gh $*" >> "$MOCK_DIR/gh.log"
        [[ "$(cat "$MOCK_DIR/quota_kind")" == quota ]] \
            && echo '{"resources":{"core":{"limit":5000,"remaining":0,"reset":1798200000}}}' \
            || echo '{"resources":{"core":{"limit":5000,"remaining":5000,"reset":1798200000}}}'
        exit 0 ;;
esac
if [[ "$*" =~ $(cat "$MOCK_DIR/quota_match") ]]; then
    n=$(( $(cat "$MOCK_DIR/quota_calls" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$MOCK_DIR/quota_calls"
    if (( n >= $(cat "$MOCK_DIR/quota_from") )); then
        echo "gh $* (failed)" >> "$MOCK_DIR/gh.log"
        if [[ "$(cat "$MOCK_DIR/quota_kind")" == quota ]]; then
            echo "gh: API rate limit exceeded for user ID 1. If you reach out to GitHub Support (HTTP 403)" >&2
        else
            echo "gh: Bad Gateway (HTTP 502)" >&2
        fi
        exit 1
    fi
fi
exec bash "$(dirname "$0")/gh.real" "$@"
"""


@pytest.fixture
def d(tmp_path):
    return Dispatcher(tmp_path)


def fail_read(d: Dispatcher, match: str, kind: str, from_call: int = 1) -> None:
    """Fail the ``gh`` calls whose arguments match ``match``, from the ``from_call``-th on, as ``kind``: quota or 502."""
    gh = d.bin / "gh"
    gh.rename(d.bin / "gh.real")
    gh.write_text(WRAPPER, encoding="utf-8", newline="\n")
    gh.chmod(0o755)
    for name, value in (("quota_match", match), ("quota_kind", kind), ("quota_from", str(from_call))):
        (d.mock / name).write_text(value, encoding="utf-8")


def writes(d: Dispatcher) -> list[str]:
    """Every write the run made to GitHub: a board status, a posted comment, or a ``gh`` mutation."""
    calls = [line for line in d._log("gh.log") if " -X " in line or "--input" in line or "itemId=" in line]
    posted = [body for n in (STORY, OTHER, PR, PR + 1) for body in d.posted(n)]
    return calls + posted + d.board_writes


def rate_limit_lines(proc) -> list[str]:
    return [line for line in (proc.stdout + proc.stderr).splitlines() if line.startswith("[RATE LIMIT]")]


def in_flight_read(d: Dispatcher):
    d.add_story(STORY, "In review", executor="codex")
    d.add_pr(PR, STORY, draft=False, owned=True)
    d.set_gates(PR, "pass")
    fail_read(d, r"pulls\?state=open", "quota")
    return d.resume()


def facts_read(d: Dispatcher, kind: str):
    d.add_story(STORY, "In review", executor="codex")
    d.add_pr(PR, STORY, draft=False, owned=True)
    d.set_gates(PR, "pass")
    fail_read(d, r"issues\?state=open", kind, from_call=3)  # the first two listings are the board pre-sync and the in-flight read
    return d.resume()


def wip_read(d: Dispatcher, kind: str):
    files = "## Files affected\n\n- `scripts/a.sh`\n"
    d.add_story(STORY, "Ready to implement", body=files)
    d.add_session_at_work(OTHER, PR + 1, body=files)  # a session about to work on its draft PR holds a WIP place (#478)
    fail_read(d, rf"api repos/o/r/issues/{OTHER}$", kind)
    return d.run_issue(STORY)


def test_the_in_flight_read_names_the_quota_stop_and_starts_nothing(d):
    proc = in_flight_read(d)

    assert rate_limit_lines(proc) == [
        f"[RATE LIMIT] read open pull requests: GitHub API rate limit used up; resets {RESET}; {NEXT}"]
    assert d.sessions == [] and d.phases == [] and writes(d) == []


def test_the_in_flight_read_prints_no_rate_limit_line_for_a_502(d):
    d.add_story(STORY, "In review", executor="codex")
    d.add_pr(PR, STORY, draft=False, owned=True)
    d.set_gates(PR, "pass")
    fail_read(d, r"pulls\?state=open", "502")

    proc = d.resume()

    assert rate_limit_lines(proc) == []
    assert d.sessions == [] and d.phases == [] and writes(d) == []


def test_the_facts_read_names_the_quota_stop_and_starts_nothing(d):
    proc = facts_read(d, "quota")

    assert rate_limit_lines(proc) == [f"[RATE LIMIT] read the facts: GitHub API rate limit used up; resets {RESET}; {NEXT}"]
    assert d.sessions == [] and d.phases == [] and writes(d) == []


def test_the_facts_read_prints_no_rate_limit_line_for_a_502(d):
    proc = facts_read(d, "502")

    assert rate_limit_lines(proc) == []
    assert d.sessions == [] and d.phases == [] and writes(d) == []


def test_the_wip_preflight_read_names_the_quota_stop_and_starts_nothing(d):
    proc = wip_read(d, "quota")

    assert proc.returncode == 1
    assert rate_limit_lines(proc) == [
        f"[RATE LIMIT] WIP pre-flight read of #{OTHER}: GitHub API rate limit used up; resets {RESET}; {NEXT}"]
    assert f"could not read #{OTHER} for the WIP pre-flight of #{STORY}; /implement not started." in proc.stderr
    assert d.sessions == [] and writes(d) == []


def test_the_wip_preflight_read_prints_no_rate_limit_line_for_a_502(d):
    proc = wip_read(d, "502")

    assert proc.returncode == 1 and rate_limit_lines(proc) == []
    assert d.sessions == [] and writes(d) == []
