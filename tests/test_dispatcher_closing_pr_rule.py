"""Which merged PR closes a story: one rule for the plan, the merge step and cleanup (issue #1118, Feature #525)."""

# The owner is ``facts.closes_issue`` (GitHub's full closing-keyword list, #556 option A). The plan reaches it through
# ``in_flight.linked`` and ``plan_in_flight``'s finish step, the merge step through ``_merged_by_po``, and
# ``scripts/dispatcher-cleanup.sh`` without ``--pr`` through ``hpw dispatcher in-flight linked``: the harness's ``hpw``
# runs the real dispatcher block for it (``tests/hpw_dispatcher_route.py``). Each test sends the same closed PRs through
# all three and asserts one answer; the ``*_fails_*`` tests show the check catches an entry that decides differently.

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import tests.phase_script_fakes as phase_fakes
from headless_pr_workflow.dispatcher import merge_step
from headless_pr_workflow.dispatcher.in_flight import linked, plan_in_flight
from tests.phase_script_fakes import PhaseHarness, needs_tools

pytestmark = needs_tools

STORY = 5
REPO = "o/r"
PO = "po-user"
T0 = "2026-12-28T09:00:00Z"
SYNC_OK = {"ok": True, "classification": "safe_fast_forward", "blocking_reasons": [], "manual_commands": [],
           "execution": {"failed_step": None}}
BRANCHES_OK = {"ok": True, "deleted": [], "kept": [], "manual_commands": []}


def pr(number: int, body: str, merged: bool = True) -> dict:
    return {"number": number, "body": body, "merged_at": T0 if merged else None,
            "merged_by": {"login": PO} if merged else None}


# The bodies of the probe of 2026-12-28 (#1118 → User Story), in more than one letter case.
CASES = {
    "closes": ([pr(70, f"Closes #{STORY}")], 70),
    "closed": ([pr(70, f"Closed #{STORY}")], 70),
    "fix": ([pr(70, f"Fix #{STORY}")], 70),
    "resolve": ([pr(70, f"Resolve #{STORY}")], 70),
    "upper-case": ([pr(70, f"FIXES #{STORY}")], 70),
    "mixed-case": ([pr(70, f"cLoSeD #{STORY}")], 70),
    "discloses": ([pr(70, f"This discloses #{STORY}")], None),
    "other-story": ([pr(70, f"Closes #{STORY}0")], None),
    "unmerged-first": ([pr(71, f"Fix #{STORY}", merged=False), pr(70, f"discloses #{STORY}"),
                        pr(72, f"Resolved #{STORY}")], 72),
}


def plan_answer(prs: list[dict]) -> int | None:
    merged = linked({"issues": [STORY], "open": [], "closed": prs}).fields["merged"][str(STORY)]
    row = {"number": STORY, "pr": None, "merged": merged is not None, "merged_pr": merged, "story_comments": []}
    plan = plan_in_flight([row], dispatcher="bot", bookkeeping="bk", po=PO)
    return merged if any(entry["number"] == STORY for entry in plan["finish"]) else None


def merge_step_answer(prs: list[dict]) -> int | None:
    return next((p["number"] for p in prs if merge_step._merged_by_po(p, STORY, PO)[0]), None)


def cleanup_answer(tmp_path: Path, prs: list[dict]) -> int | None:
    h = PhaseHarness(tmp_path)
    h.fixture(f"repos/{REPO}/pulls", prs)
    for p in prs:
        h.fixture(f"repos/{REPO}/pulls/{p['number']}", {"merged_at": p["merged_at"]})
    h.set("hpw_post-merge-sync.json", json.dumps(SYNC_OK))
    h.set("hpw_branch-cleanup.json", json.dumps(BRANCHES_OK))
    proc = h.run("dispatcher-cleanup.sh", "--issue", str(STORY), "--repo", REPO,
                 env_overrides={"SESSION_SUMMARY_SCRIPT": (Path(__file__).parent.parent / "scripts" /
                                                           "session-summary.sh").as_posix()})
    if proc.returncode == 1 and f"no merged PR that closes #{STORY} was found" in proc.stderr:
        assert h.log("hpw.log") == [] and h.posts == [], "cleanup changed something before it stopped"
        return None
    found = re.search(r"^PR #(\d+) is merged on GitHub", proc.stdout, re.M)
    assert proc.returncode == 0 and found, proc.stdout + proc.stderr
    return int(found.group(1))


def answers(tmp_path: Path, prs: list[dict]) -> dict[str, int | None]:
    return {"plan": plan_answer(prs), "merge step": merge_step_answer(prs), "cleanup": cleanup_answer(tmp_path, prs)}


def assert_one_answer(found: dict[str, int | None], expected: int | None) -> None:
    assert set(found.values()) == {expected}, found


@pytest.mark.parametrize("case", CASES)
def test_ac1_ac4_the_plan_the_merge_step_and_cleanup_give_the_owners_answer(tmp_path, case):
    prs, expected = CASES[case]
    assert_one_answer(answers(tmp_path, prs), expected)


def test_ac4_the_check_fails_when_the_merge_step_decides_differently(tmp_path, monkeypatch):
    old = re.compile(rf"(closes|fixes|resolves)\s+#{STORY}\b")  # the deleted copy
    monkeypatch.setattr(merge_step, "closes_issue", lambda body, n: old.search(body.lower()) is not None)
    found = answers(tmp_path, CASES["fix"][0])
    assert found == {"plan": 70, "merge step": None, "cleanup": 70}
    with pytest.raises(AssertionError):
        assert_one_answer(found, 70)


def test_ac4_the_check_fails_when_cleanup_decides_differently(tmp_path, monkeypatch):
    root = tmp_path / "root"
    (root / "scripts").mkdir(parents=True)
    script = (phase_fakes.REPO_ROOT / "scripts" / "dispatcher-cleanup.sh").read_text(encoding="utf-8")
    rule_input = "'{issues: [$n], open: [], closed: .}'"
    assert rule_input in script
    narrowed = "'{issues: [$n], open: [], closed: map(select(.body | test(\"(closes|fixes|resolves) #\")))}'"
    (root / "scripts" / "dispatcher-cleanup.sh").write_text(script.replace(rule_input, narrowed), encoding="utf-8",
                                                           newline="\n")
    monkeypatch.setattr(phase_fakes, "REPO_ROOT", root)
    (tmp_path / "run").mkdir()
    found = answers(tmp_path / "run", CASES["closed"][0])
    assert found == {"plan": 70, "merge step": 70, "cleanup": None}
    with pytest.raises(AssertionError):
        assert_one_answer(found, 70)


def test_ac2_neither_caller_keeps_a_closing_keyword_pattern_of_its_own():
    root = Path(__file__).resolve().parent.parent
    for path in ("scripts/dispatcher-cleanup.sh", "src/headless_pr_workflow/dispatcher/merge_step.py"):
        text = (root / path).read_text(encoding="utf-8").lower()
        assert not re.search(r"close[sd]?\W*\|\W*fix|resolve[sd]?\W*\)", text), path
    assert "closes_issue(" in (root / "src/headless_pr_workflow/dispatcher/merge_step.py").read_text(encoding="utf-8")
    assert "in-flight linked" in (root / "scripts/dispatcher-cleanup.sh").read_text(encoding="utf-8")
