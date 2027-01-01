"""The closed-Epic M1 decision of the catch-all sort runs offline through `hpw catch-all-m1` (issue #1190, Epic #530 E2).
Paired inputs: `tests/fixtures/catch_all_m1/restoring.json` and `extension.json`, which differ only in the request.
"""

# The pinned criterion is Epic #735 E2 at `f9a895012f11ec4ee429130deab11088838fdd9b`; the spec text at that commit is
# `tests/fixtures/catch_all_m1/spec-735-at-f9a8950.md`, committed into a temporary repository because CI checks out
# two commits only. The spec read runs against that repository's git object store; only the GitHub read of the Epic
# state is simulated, and no test writes to GitHub.

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from headless_pr_workflow import catch_all_m1
from headless_pr_workflow.cli import main as hpw_main

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "catch_all_m1"
REAL_PIN = "f9a895012f11ec4ee429130deab11088838fdd9b"
SPEC_PATH = "specs/735-code-atlas/spec.md"
DATE = "2027-01-01"
ROUTING = "a closed-Epic M1 decision is made only through `hpw catch-all-m1"


def _git(root: Path, *args: str) -> str:
    cmd = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> dict:
    """A repository whose `main` holds the fixture spec; returns its root, the pinned commit and an unreachable commit."""
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    (root / SPEC_PATH).parent.mkdir(parents=True)
    (root / SPEC_PATH).write_text((FIXTURES / "spec-735-at-f9a8950.md").read_text(encoding="utf-8"), encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "spec")
    pin = _git(root, "rev-parse", "HEAD")
    _git(root, "switch", "-q", "-c", "side")
    (root / "other.txt").write_text("x\n")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "side")
    side = _git(root, "rev-parse", "HEAD")
    _git(root, "switch", "-q", "main")
    return {"root": root, "pin": pin, "side": side}


@pytest.fixture
def github(monkeypatch) -> dict:
    """The simulated GitHub read: the Epic state. Any other subprocess call to `gh` fails the test."""
    states = {735: "closed"}
    calls: list[tuple[str, int]] = []

    def epic_state(self, repo_name: str, number: int) -> str:
        calls.append((repo_name, number))
        return states.get(number, "open")

    monkeypatch.setattr(catch_all_m1.LocalReaders, "epic_state", epic_state)
    real_run = subprocess.run

    def guarded_run(cmd, *args, **kwargs):
        assert cmd[0] != "gh", f"no GitHub call is allowed offline: {cmd}"
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(catch_all_m1.subprocess, "run", guarded_run)
    return {"states": states, "calls": calls}


def _facts(name: str, pin: str, **changes) -> dict:
    facts = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    facts["spec_url"] = facts["spec_url"].replace(REAL_PIN, pin)
    facts.update(changes)
    return facts


def _hpw(tmp_path: Path, repo: dict, facts: dict | str, *extra: str, capsys) -> tuple[int, str, str]:
    path = tmp_path / "facts.json"
    path.write_text(facts if isinstance(facts, str) else json.dumps(facts), encoding="utf-8")
    code = hpw_main(["catch-all-m1", str(path), "--date", DATE, "--repo-root", str(repo["root"]), *extra])
    out, err = capsys.readouterr()
    return code, out, err


def _json(tmp_path, repo, facts, capsys) -> dict:
    code, out, err = _hpw(tmp_path, repo, facts, "--json", capsys=capsys)
    assert code == 0, err
    return json.loads(out)


def assert_restoring_case(output: dict) -> None:
    """AC 3: M1 under #530 and #538, the violated criterion cited, refinement next and no PO question."""
    assert output["result"] == "m1", output["reasons"]
    assert output["reasons"] == []
    assert output["blocker_request"] is None
    assert output["body_change"] == "entry-only"
    assert output["session_summary_line"] == "Catch-all sort: maintenance M1"
    assert output["next_action"] == "Sorted; refinement next"
    entry = output["entry"]
    assert entry.startswith(f"### Catch-all sort — {DATE}\n")
    assert "Maintenance M1 under #530 and #538" in entry
    assert "closed Epic #735" in entry
    assert "→ E2: \"A pull request cannot merge when a code, script or test file has no description at its top" in entry
    assert "Breach: R1 under C1" in entry
    assert sorted(set(re.findall(r"\bM\d+\b", entry))) == ["M1"], "refine-check needs exactly one class token"
    assert not re.search(r"^(?:Deciding provision|Part):", entry, re.M)


def assert_extension_case(output: dict) -> None:
    """AC 4: body and criteria unchanged, a PO decision request that explains the gap, no M1 entry, no refinement next."""
    assert output["result"] == "decision"
    assert output["entry"] is None
    assert output["body_change"] == "none"
    assert output["session_summary_line"] == "Catch-all sort: decision general-line"
    assert output["next_action"].startswith("Needs PO decision — reply `/unblock` on #1200 on GitHub")
    assert "refinement next" not in output["next_action"]
    request = output["blocker_request"]
    assert request["type"] == "decision"
    assert "Q2 (the atlas check also writes the missing description into the file) restores no required behaviour" in request["explanation"]
    assert [line.split(":")[0] for line in request["next_steps"]] == ["Next step a", "Next step b", "Next step c"]


# AC 3 and AC 4: the paired inputs through the subcommand.


def test_restoring_case_proposes_m1(tmp_path, repo, github, capsys) -> None:
    output = _json(tmp_path, repo, _facts("restoring.json", repo["pin"]), capsys)
    assert_restoring_case(output)
    assert github["calls"] == [("LauraMardones/headless-pr-workflow", 735)]


def test_extension_case_requests_a_po_decision(tmp_path, repo, github, capsys) -> None:
    output = _json(tmp_path, repo, _facts("extension.json", repo["pin"]), capsys)
    assert_extension_case(output)
    assert output["reasons"] == [
        "general line: Q2 (the atlas check also writes the missing description into the file) restores no required behaviour; "
        "the criterion does not require it"
    ]


def test_the_paired_inputs_differ_only_in_the_request() -> None:
    restoring = json.loads((FIXTURES / "restoring.json").read_text(encoding="utf-8"))
    extension = json.loads((FIXTURES / "extension.json").read_text(encoding="utf-8"))
    assert {k: v for k, v in restoring.items() if k != "requested_behaviours"} == {
        k: v for k, v in extension.items() if k != "requested_behaviours"
    }
    assert extension["requested_behaviours"][: len(restoring["requested_behaviours"])] == restoring["requested_behaviours"]
    assert REAL_PIN in restoring["spec_url"]


def test_the_next_steps_are_the_rendered_decision_options(tmp_path, repo, github, capsys) -> None:
    request = _json(tmp_path, repo, _facts("extension.json", repo["pin"]), capsys)["blocker_request"]
    assert request["next_steps"] == [
        "Next step a: run `/spec 735` in Claude Code or Codex; then the PO merges the spec PR and the next `/refine 1200` resumes.",
        'Next step b: run `/spec "Atlas check for undescribed files" 1200` in Claude Code or Codex; '
        "then the PO replies `Home: #<epic>` with `/unblock` on #1200.",
        "Next step c: reply `/unblock` on #1200 on GitHub; then the issue is closed as not planned with the chosen `Decision c`.",
    ]


@pytest.mark.parametrize("name", ["restoring.json", "extension.json"])
@pytest.mark.parametrize("as_json", [True, False])
def test_two_runs_on_the_same_facts_give_identical_output(tmp_path, repo, github, capsys, name, as_json) -> None:
    facts = _facts(name, repo["pin"])
    extra = ("--json",) if as_json else ()
    first = _hpw(tmp_path, repo, facts, *extra, capsys=capsys)
    second = _hpw(tmp_path, repo, facts, *extra, capsys=capsys)
    assert first == second and first[0] == 0


def test_human_output_prints_the_same_parts(tmp_path, repo, github, capsys) -> None:
    code, out, _ = _hpw(tmp_path, repo, _facts("extension.json", repo["pin"]), capsys=capsys)
    assert code == 0
    assert "Result: decision" in out and "Type: decision" in out and "Next step c: reply `/unblock` on #1200" in out
    assert out.rstrip().endswith("Next action: Needs PO decision — reply `/unblock` on #1200 on GitHub; then the dispatcher's next run starts `/refine 1200`.")


# AC 2: every branch of the comparison.


def _decision(tmp_path, repo, facts, capsys) -> dict:
    output = _json(tmp_path, repo, facts, capsys)
    assert output["result"] == "decision" and output["entry"] is None and output["body_change"] == "none"
    return output


@pytest.mark.parametrize(
    "path",
    ["docs/MERGE-POLICY.md", "docs/required-check-policy.json", "docs/decisions/ADR-006.md", "specs/735-code-atlas/spec.md",
     "src/headless_pr_workflow/approval_check.py", "scripts/merge-gate-summary", "scripts/dispatcher-merge.sh",
     "src/headless_pr_workflow/pre_merge.py", "src/headless_pr_workflow/merge_pr.py", "src/headless_pr_workflow/cli_pr_review.py",
     "src/headless_pr_workflow/codex_review_bookkeeping.py", ".claude/commands/merge.md"],
)
def test_an_m9_path_is_never_m1(tmp_path, repo, github, capsys, path) -> None:
    facts = _facts("restoring.json", repo["pin"], changed_paths=["src/headless_pr_workflow/atlas.py", path])
    output = _decision(tmp_path, repo, facts, capsys)
    assert output["reasons"] == [f"M9: the fix changes `{path}`"]
    assert output["session_summary_line"] == "Catch-all sort: decision M9"


def test_every_approval_gate_entry_point_is_an_m9_path() -> None:
    """Each file that evaluates or enforces the approval gate falls under M9, not only the policy modules (PR #1191 review)."""
    root = Path(__file__).resolve().parent.parent
    gate = subprocess.run(
        ["git", "grep", "-l", "-E", "hard_gate_passed|approval_gate_passed", "--", "src", "scripts"],
        cwd=root, capture_output=True, text=True,
    )
    if gate.returncode not in (0, 1):
        pytest.skip(f"git grep failed: {gate.stderr.strip()}")
    readers = {p for p in gate.stdout.split() if p != "src/headless_pr_workflow/catch_all_m1.py"}
    assert readers, "no file names the approval gate result"
    assert sorted(p for p in readers if not catch_all_m1._m9_paths([p])) == []


def test_a_request_beyond_the_required_behaviour_fails_the_general_line(tmp_path, repo, github, capsys) -> None:
    facts = _facts("restoring.json", repo["pin"])
    facts["requested_behaviours"][0]["behaviour"] = "the required pytest check fails and prints a warning"
    output = _decision(tmp_path, repo, facts, capsys)
    assert output["reasons"][0].startswith("general line: Q1 asks for the required pytest check fails and prints a warning; R1 requires")


def test_a_criterion_wording_that_differs_from_the_pinned_spec_is_a_decision(tmp_path, repo, github, capsys) -> None:
    facts = _facts("restoring.json", repo["pin"])
    facts["criterion"]["wording"] = "A pull request cannot merge when a code file has no description."
    output = _decision(tmp_path, repo, facts, capsys)
    assert output["reasons"] == [f"the wording of E2 differs from {SPEC_PATH} at {repo['pin'][:12]}"]


def test_no_breach_under_a_covered_condition_is_a_decision(tmp_path, repo, github, capsys) -> None:
    facts = _facts("restoring.json", repo["pin"])
    facts["required_behaviours"][0]["condition"] = "C9"
    output = _decision(tmp_path, repo, facts, capsys)
    assert "R1 names the condition C9, which the criterion does not cover" in output["reasons"]
    assert any(r.startswith("no breach") for r in output["reasons"])


def test_an_observation_that_meets_the_requirement_is_no_breach(tmp_path, repo, github, capsys) -> None:
    facts = _facts("restoring.json", repo["pin"])
    facts["required_behaviours"][0]["observed"] = "the required pytest check fails"
    assert any(r.startswith("no breach") for r in _decision(tmp_path, repo, facts, capsys)["reasons"])


@pytest.mark.parametrize("key", ["covered_conditions", "required_behaviours", "requested_behaviours", "changed_paths", "issue"])
def test_a_missing_fact_is_a_decision(tmp_path, repo, github, capsys, key) -> None:
    facts = _facts("restoring.json", repo["pin"], **{key: [] if key != "issue" else None})
    assert f"missing fact: `{key}`" in _decision(tmp_path, repo, facts, capsys)["reasons"]


def test_an_open_epic_is_a_decision(tmp_path, repo, github, capsys) -> None:
    github["states"][735] = "open"
    output = _decision(tmp_path, repo, _facts("restoring.json", repo["pin"]), capsys)
    assert output["reasons"] == ["Epic #735 is not closed (state: open)"]


def test_a_failed_read_of_the_epic_state_is_a_decision(tmp_path, repo, github, capsys, monkeypatch) -> None:
    def fail(self, repo_name, number):
        raise RuntimeError("HTTP 502")

    monkeypatch.setattr(catch_all_m1.LocalReaders, "epic_state", fail)
    output = _decision(tmp_path, repo, _facts("restoring.json", repo["pin"]), capsys)
    assert output["reasons"] == ["the state of Epic #735 is unreadable: HTTP 502"]


def test_an_unreadable_pin_is_a_decision(tmp_path, repo, github, capsys) -> None:
    output = _decision(tmp_path, repo, _facts("restoring.json", "0" * 40), capsys)
    assert any(r.startswith(f"the spec at the pinned commit {'0' * 12} is unreadable") for r in output["reasons"])


def test_a_pin_not_reachable_from_main_is_a_decision(tmp_path, repo, github, capsys) -> None:
    facts = _facts("restoring.json", repo["side"])
    output = _decision(tmp_path, repo, facts, capsys)
    assert f"the pinned commit {repo['side'][:12]} is not reachable from main" in output["reasons"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda f: f.update(outcome="m1"), "verdict-carrying field `outcome`"),
        (lambda f: f.update({"class": "M1"}), "verdict-carrying field `class`"),
        (lambda f: f.update(entry="### Catch-all sort"), "verdict-carrying field `entry`"),
        (lambda f: f.update(blocker=None), "verdict-carrying field `blocker`"),
        (lambda f: f.update(next_action="Sorted; refinement next"), "verdict-carrying field `next_action`"),
        (lambda f: f["requested_behaviours"][0].update(restores_only=True), "verdict-carrying field `restores_only`"),
        (lambda f: f.update(note="x"), "unknown field `note`"),
        (lambda f: f.pop("changed_paths"), "lacks the field `changed_paths`"),
        (lambda f: f.update(spec_url="https://github.com/LauraMardones/headless-pr-workflow/blob/main/specs/735-code-atlas/spec.md"),
         "the pin cannot be read"),
    ],
)
def test_a_facts_file_with_a_verdict_or_a_bad_field_is_refused(tmp_path, repo, github, capsys, change, message) -> None:
    facts = _facts("restoring.json", repo["pin"])
    change(facts)
    code, out, err = _hpw(tmp_path, repo, facts, "--json", capsys=capsys)
    assert (code, out) == (2, "")
    assert message in err


def test_an_unreadable_or_invalid_facts_file_is_refused(tmp_path, repo, github, capsys) -> None:
    assert _hpw(tmp_path, repo, "{not json", capsys=capsys)[:2] == (2, "")
    code = hpw_main(["catch-all-m1", str(tmp_path / "absent.json"), "--repo-root", str(repo["root"])])
    assert code == 2 and capsys.readouterr().out == ""


# AC 5: the subcommand is connected to the comparison, and each rule is load-bearing.


def test_the_subcommand_fails_when_it_stops_calling_the_comparison(tmp_path, repo, github, capsys, monkeypatch) -> None:
    facts = _facts("restoring.json", repo["pin"])
    real = _json(tmp_path, repo, facts, capsys)
    monkeypatch.setattr(catch_all_m1, "compare", lambda *a, **k: catch_all_m1.Comparison("decision", ("stub comparison",)))
    stubbed = _json(tmp_path, repo, facts, capsys)
    assert stubbed != real, "the subcommand's output did not depend on the comparison"
    assert stubbed["reasons"] == ["stub comparison"]


def test_removing_the_closed_epic_m1_rule_fails_the_restoring_case(tmp_path, repo, github, capsys, monkeypatch) -> None:
    monkeypatch.setattr(catch_all_m1, "_admits_m1", lambda reasons: False)
    output = _json(tmp_path, repo, _facts("restoring.json", repo["pin"]), capsys)
    with pytest.raises(AssertionError):
        assert_restoring_case(output)


def test_admitting_the_extension_as_maintenance_fails_the_extension_case(tmp_path, repo, github, capsys, monkeypatch) -> None:
    monkeypatch.setattr(catch_all_m1, "_request_reasons", lambda facts, breaches: [])
    output = _json(tmp_path, repo, _facts("extension.json", repo["pin"]), capsys)
    with pytest.raises(AssertionError):
        assert_extension_case(output)


# AC 1: the commands reach the closed-Epic M1 decision only through the subcommand.

COMMAND_FILES = [".claude/commands/catch-all-sort.md", ".claude/commands/refine-story.md", ".claude/commands/refine-bug.md",
                 ".claude/commands/refine-task.md"]
PROSE_DECISIONS = ("the Tech Lead decides M1", "decide M1 in prose", "judge M1 by reading")


def _section(text: str, heading: str) -> str:
    match = re.search(rf"^{re.escape(heading)}\n(.*?)(?=^#{{2,3}} |\Z)", text, re.M | re.S)
    assert match, f"missing section {heading}"
    return match.group(1)


@pytest.mark.parametrize("path", [*COMMAND_FILES, "docs/REFINEMENT-PIPELINE.md"])
def test_each_sort_text_routes_the_closed_epic_m1_decision_through_the_subcommand(path: str) -> None:
    text = (ROOT / path).read_text(encoding="utf-8")
    section = _section(text, "### Catch-all sort" if path.startswith("docs/") else "## Catch-all sort")
    assert ROUTING in section, f"{path} → Catch-all sort lacks the routing through `hpw catch-all-m1`"
    assert "applied as returned" in section
    assert "after moved" in section.lower()
    for phrase in PROSE_DECISIONS:
        assert phrase not in text


def test_outcome_two_of_the_sort_carries_the_routing() -> None:
    text = (ROOT / ".claude/commands/catch-all-sort.md").read_text(encoding="utf-8")
    outcome = next(line for line in text.splitlines() if line.startswith("2. **Maintenance:**"))
    assert ROUTING in outcome and "applied as returned" in outcome
