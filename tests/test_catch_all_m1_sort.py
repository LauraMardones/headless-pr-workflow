"""Paired evidence for #504 E2: `hpw catch-all-m1` sorts a regression against closed Epic #518 as M1 and an extension as a PO decision (issue #1168).
Paired inputs: `tests/fixtures/catch_all_m1_sort/restoring.json` and `extension.json`, which differ only in the request.
"""

# The pinned criterion is Epic #518 E1 at `59ba7e9b96c0622e77a93a796272b1f4e9dedb4c`; the spec text at that commit is
# `tests/fixtures/catch_all_m1_sort/spec-518-at-59ba7e9.md`, committed into a temporary repository because CI checks out
# two commits only. Only the GitHub read of the Epic state is simulated, and no test writes to GitHub: the proposed issue
# edit and decision request are the command's JSON output, applied to a local copy of the issue body.

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from headless_pr_workflow import catch_all_m1
from headless_pr_workflow.cli import main as hpw_main

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "catch_all_m1_sort"
REAL_PIN = "59ba7e9b96c0622e77a93a796272b1f4e9dedb4c"
SPEC_PATH = "specs/518-codex-unattended-executor/spec.md"
SPEC_FIXTURE = "spec-518-at-59ba7e9.md"
WORDING = "Codex refines and implements at least two real eligible stories through the WSL 2 worker without the PO starting model sessions."
DATE = "2027-01-01"
CASES = ("restoring.json", "extension.json")

# The unclassified finding's issue body: no class, sort entry or blocker.
ISSUE_BODY = """Parent epic: #530
Feature group: #538

## Acceptance Criteria

- [ ] An eligible story gets its Codex implementation session without a manual start.
"""

# Every open Feature when the task was implemented (2027-01-01), as (number, parent Epic, title).
OPEN_FEATURES = (
    (237, 236, "Start a new app project with HPW"),
    (238, 236, "Turn an approved spec into an Epic or Feature"),
    (239, 236, "Use Spec Kit to write the spec (optional)"),
    (488, 418, "Fewer implementation sessions end at the turn limit"),
    (538, 530, "Catch-all: work found outside an Epic's scope"),
    (878, 519, "/implement continues on the same PR after the PO answers its decision blocker"),
    (1161, 530, "A finding a merged spec fully decides is refined under the catch-all on pinned evidence that refine-check verifies, with no PO reply"),
    (1162, 530, "Routine placement questions reach the PO in one weekly list, urgent ones at once, and one reply answers several"),
    (1163, 530, "Overdue catch-all findings and missed lists reach the PO in one combined reminder"),
    (1185, 418, "Separate verdicts and an evidence plan for each criterion"),
)


def _facts(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _git(root: Path, *args: str) -> str:
    cmd = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> dict:
    """A repository whose `main` holds the pinned spec text; returns its root and the local commit that stands for the pin."""
    root = tmp_path / "repo"
    (root / SPEC_PATH).parent.mkdir(parents=True)
    _git(root, "init", "-q", "-b", "main")
    (root / SPEC_PATH).write_text((FIXTURES / SPEC_FIXTURE).read_text(encoding="utf-8"), encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "spec")
    return {"root": root, "pin": _git(root, "rev-parse", "HEAD")}


@pytest.fixture
def epic_reads(monkeypatch) -> list[tuple[str, int]]:
    """Simulate the one GitHub read, the state of closed Epic #518, and fail on any `gh` call; returns the reads made."""
    reads: list[tuple[str, int]] = []

    def epic_state(self, repo_name: str, number: int) -> str:
        reads.append((repo_name, number))
        return "closed" if number == 518 else "open"

    real_run = subprocess.run

    def guarded_run(cmd, *args, **kwargs):
        assert cmd[0] != "gh", f"no GitHub call is allowed offline: {cmd}"
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(catch_all_m1.LocalReaders, "epic_state", epic_state)
    monkeypatch.setattr(catch_all_m1.subprocess, "run", guarded_run)
    return reads


def _sort(name: str, tmp_path: Path, repo: dict, capsys) -> dict:
    """The command's JSON output for one facts file; only the pinned commit is swapped for the temporary repository's."""
    path = tmp_path / name
    path.write_text((FIXTURES / name).read_text(encoding="utf-8").replace(REAL_PIN, repo["pin"]), encoding="utf-8")
    code = hpw_main(["catch-all-m1", str(path), "--json", "--date", DATE, "--repo-root", str(repo["root"])])
    out, err = capsys.readouterr()
    assert code == 0, err
    return json.loads(out)


def _apply(body: str, output: dict) -> str:
    """The issue body after the command's proposed edit, applied as returned."""
    if output["body_change"] == "none":
        return body
    assert output["body_change"] == "entry-only"
    return f"{body}\n{output['entry']}\n"


def assert_restoring_case(output: dict) -> None:
    """AC 2: M1 under #530 and #538, the violated criterion as rationale, refinement next and no PO question."""
    assert output["result"] == "m1", output["reasons"]
    assert output["reasons"] == []
    assert output["blocker_request"] is None
    assert output["session_summary_line"] == "Catch-all sort: maintenance M1"
    assert output["next_action"] == "Sorted; refinement next"
    entry = output["entry"]
    assert "Maintenance M1 under #530 and #538" in entry
    assert "restores criterion E1 of closed Epic #518's merged spec and nothing else" in entry
    assert f'/{SPEC_PATH}) → E1: "{WORDING}"' in entry
    assert "Breach: R1 under C1" in entry
    body = _apply(ISSUE_BODY, output)
    assert body.startswith(ISSUE_BODY), "the parent lines and criteria stay as they are"
    assert body.removeprefix(ISSUE_BODY).strip() == entry


def assert_extension_case(output: dict) -> None:
    """AC 3: a PO decision request that explains the gap, unchanged body and criteria, no M1 entry and no refinement."""
    assert output["result"] == "decision"
    assert output["entry"] is None
    assert _apply(ISSUE_BODY, output) == ISSUE_BODY
    assert output["session_summary_line"] == "Catch-all sort: decision general-line"
    assert output["next_action"].startswith("Needs PO decision — reply `/unblock` on #1201 on GitHub")
    request = output["blocker_request"]
    assert request is not None and request["type"] == "decision"
    assert (
        "general line: Q2 (a worker on a macOS computer also starts implementation sessions for eligible stories) "
        "restores no required behaviour; the criterion does not require it"
    ) in request["explanation"]


def test_the_pair_is_sorted_as_m1_and_as_a_po_decision(tmp_path, repo, epic_reads, capsys) -> None:
    restoring = _sort("restoring.json", tmp_path, repo, capsys)
    extension = _sort("extension.json", tmp_path, repo, capsys)
    assert_restoring_case(restoring)
    assert_extension_case(extension)
    assert epic_reads == [("LauraMardones/headless-pr-workflow", 518)] * 2


def test_the_inputs_share_one_pinned_criterion_and_differ_only_in_the_request() -> None:
    restoring, extension = (_facts(name) for name in CASES)
    assert {k for k in restoring if restoring[k] != extension[k]} == {"requested_behaviours"}
    assert restoring["requested_behaviours"] == extension["requested_behaviours"][:1]
    assert restoring["spec_url"] == f"https://github.com/LauraMardones/headless-pr-workflow/blob/{REAL_PIN}/{SPEC_PATH}"
    spec = (FIXTURES / SPEC_FIXTURE).read_text(encoding="utf-8")
    assert restoring["criterion"] == {"id": "E1", "wording": WORDING}
    assert catch_all_m1.criterion_wording(spec, "E1") == WORDING


def test_no_open_feature_covers_either_case() -> None:
    epic = _facts("restoring.json")["epic"]
    assert [number for number, parent, _ in OPEN_FEATURES if parent == epic] == []
    words = ("codex", "wsl", "macos", "worker")
    assert [number for number, _, title in OPEN_FEATURES if any(w in title.lower() for w in words)] == []


# Mutation checks: each production rule is load-bearing for the pair (spec #530 E2 → "M1 evidence for #504 E2").


def test_removing_the_closed_epic_m1_rule_breaks_the_restoring_case(tmp_path, repo, epic_reads, capsys, monkeypatch) -> None:
    monkeypatch.setattr(catch_all_m1, "_admits_m1", lambda reasons: False)
    with pytest.raises(AssertionError):
        assert_restoring_case(_sort("restoring.json", tmp_path, repo, capsys))


def test_admitting_the_extension_as_maintenance_breaks_the_extension_case(tmp_path, repo, epic_reads, capsys, monkeypatch) -> None:
    monkeypatch.setattr(catch_all_m1, "_request_reasons", lambda facts, breaches: [])
    with pytest.raises(AssertionError):
        assert_extension_case(_sort("extension.json", tmp_path, repo, capsys))


@pytest.mark.parametrize(
    ("name", "check"), [("restoring.json", assert_restoring_case), ("extension.json", assert_extension_case)]
)
def test_a_subcommand_that_stops_calling_compare_breaks_both_cases(tmp_path, repo, epic_reads, capsys, monkeypatch, name, check) -> None:
    monkeypatch.setattr(catch_all_m1, "compare", lambda *a, **k: catch_all_m1.Comparison("decision", ("stub comparison",)))
    with pytest.raises(AssertionError):
        check(_sort(name, tmp_path, repo, capsys))
