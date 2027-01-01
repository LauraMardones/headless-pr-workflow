"""The Opus allowance trade-off in docs/ADAPTERS.md weighs the labelled baseline (issue #1054, F3.7)."""

from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
HEADING = "### Orchestration and critical-path stories use Opus"


def section() -> str:
    text = (REPO_ROOT / "docs/ADAPTERS.md").read_text(encoding="utf-8")
    start = text.index(HEADING)
    return text[start : text.index("\n### ", start + 1)]


def test_trade_off_gives_the_baseline_command_and_totals():
    text = section()
    assert "hpw review-rounds" in text
    assert "--flow orchestration-or-critical-path" in text
    assert "15 PRs, 56 P1 findings and 34 fix rounds" in text
    assert "not yet available" not in text


def test_trade_off_claims_no_effect_of_opus():
    text = section()
    assert "show no effect of Opus" in text
    assert "/verify-closure 487" in text
