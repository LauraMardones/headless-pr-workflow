"""``hpw dispatcher rate-limit report`` (issue #812): the one rule and line for a GitHub-quota stop."""

from __future__ import annotations

import io
import sys

import pytest

from headless_pr_workflow.dispatcher import cli
from headless_pr_workflow.dispatcher.rate_limit import rate_limit_line

NEXT = "next: the first poll after the reset retries; no PO action needed"
RESET = 1798200000
RESET_TEXT = "2026-12-25T12:00:00Z"


class QuotaGateway:
    """Records every GitHub call; ``GET /rate_limit`` is the only one the command may make."""

    def __init__(self, remaining=0, reset=RESET, unreadable=False) -> None:
        self.remaining, self.reset, self.unreadable = remaining, reset, unreadable
        self.calls: list[str] = []

    def rate_limit_core(self):
        self.calls.append("GET /rate_limit")
        return (None, None) if self.unreadable else (self.remaining, self.reset)


def run(monkeypatch, capsys, text, gateway, *extra, step="read open issues"):
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(text.encode())))
    code = cli.main(["rate-limit", "report", "--step", step, *extra], gateway_factory=lambda repo: gateway)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.mark.parametrize("text", [
    "gh: API rate limit exceeded for user ID 1 (HTTP 403)",
    "You have exceeded a secondary rate limit. Please wait a few minutes",
])
def test_error_text_naming_the_rate_limit_prints_the_line_and_exits_0(monkeypatch, capsys, text):
    gateway = QuotaGateway(remaining=0)
    code, out, err = run(monkeypatch, capsys, text, gateway)
    assert code == 0
    assert out == f"[RATE LIMIT] read open issues: GitHub API rate limit used up; resets {RESET_TEXT}; {NEXT}\n"
    assert err == ""
    assert gateway.calls == ["GET /rate_limit"]


@pytest.mark.parametrize("text", ["gh: Forbidden (HTTP 403)", "gh: Too Many Requests (HTTP 429)"])
def test_403_and_429_with_no_quota_left_are_a_quota_failure(monkeypatch, capsys, text):
    gateway = QuotaGateway(remaining=0)
    code, out, _ = run(monkeypatch, capsys, text, gateway)
    assert (code, out) == (0, f"[RATE LIMIT] read open issues: GitHub API rate limit used up; resets {RESET_TEXT}; {NEXT}\n")
    assert gateway.calls == ["GET /rate_limit"]


@pytest.mark.parametrize("text, remaining", [
    ("gh: Forbidden (HTTP 403)", 4999),
    ("gh: Too Many Requests (HTTP 429)", 1),
    ("gh: Bad Gateway (HTTP 502)", 0),
    ("gh: Not Found (HTTP 404)", 0),
    ("gh: something failed on pull 4030", 0),
    ("", 0),
])
def test_any_other_failure_prints_nothing_and_exits_1(monkeypatch, capsys, text, remaining):
    code, out, err = run(monkeypatch, capsys, text, QuotaGateway(remaining=remaining))
    assert (code, out, err) == (1, "", "")


def test_a_403_with_an_unreadable_quota_is_not_a_quota_failure(monkeypatch, capsys):
    assert run(monkeypatch, capsys, "gh: Forbidden (HTTP 403)", QuotaGateway(unreadable=True))[:2] == (1, "")


def test_an_unreadable_rate_limit_says_resets_unknown(monkeypatch, capsys):
    code, out, _ = run(monkeypatch, capsys, "API rate limit exceeded", QuotaGateway(unreadable=True))
    assert (code, out) == (0, f"[RATE LIMIT] read open issues: GitHub API rate limit used up; resets unknown; {NEXT}\n")


def test_detail_follows_the_cause(monkeypatch, capsys):
    code, out, _ = run(monkeypatch, capsys, "API rate limit exceeded", QuotaGateway(), "--detail", "could not write the merge-confirmation record on #12")
    assert code == 0
    assert out == ("[RATE LIMIT] read open issues: GitHub API rate limit used up — could not write the merge-confirmation record on #12; "
                   f"resets {RESET_TEXT}; {NEXT}\n")


def test_the_line_is_one_line_and_holds_no_token(monkeypatch, capsys):
    token = "ghp_" + "a" * 36
    monkeypatch.setenv("GH_TOKEN", token)
    code, out, _ = run(monkeypatch, capsys, "API rate limit exceeded", QuotaGateway(), "--detail", f"first\nsecond {token}", step="a\nb")
    assert code == 0 and out.count("\n") == 1 and token not in out
    assert out.startswith("[RATE LIMIT] a b: GitHub API rate limit used up — first second ")


def test_the_step_is_required(monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"")))
    assert cli.main(["rate-limit", "report"], gateway_factory=lambda repo: QuotaGateway()) == 2
    assert cli.main(["rate-limit", "report", "--step", " "], gateway_factory=lambda repo: QuotaGateway()) == 2


def test_the_line_builder_is_the_one_format():
    assert rate_limit_line("read open issues", RESET) == f"[RATE LIMIT] read open issues: GitHub API rate limit used up; resets {RESET_TEXT}; {NEXT}"
    assert rate_limit_line("s", None, "d") == f"[RATE LIMIT] s: GitHub API rate limit used up — d; resets unknown; {NEXT}"
