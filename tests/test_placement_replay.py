"""Tests of scripts/placement-replay: the replay count, the report over a period and the command page (issue #1174)."""

from __future__ import annotations

import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "placement-replay"
PAGE = ROOT / "docs" / "commands" / "placement-replay.md"
REAL = ROOT / "tests" / "fixtures" / "placement_replay" / "stops-2026-12-24.json"
REPORT = ROOT / "tests" / "fixtures" / "placement_replay" / "report.json"
REPO = "LauraMardones/headless-pr-workflow"
LINK = f"https://github.com/{REPO}/issues/"

FAKE_GH = """#!{python}
import json, os, sys
from urllib.parse import urlsplit, parse_qs
args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a") as log:
    log.write(json.dumps(args) + "\\n")
if os.environ.get("FAKE_GH_FAIL"):
    sys.stderr.write("HTTP 500: boom\\n")
    sys.exit(1)
if args[0] != "api" or any(a in ("-X", "--method", "-f", "-F", "--input") for a in args):
    sys.stderr.write("write call\\n")
    sys.exit(1)
url = urlsplit(args[-1])
key = url.path.lstrip("/")
if key.endswith("/issues"):
    key += "?state=" + parse_qs(url.query).get("state", ["open"])[0]
data = json.load(open(os.environ["FAKE_GH_DATA"]))
if key not in data:
    if key.endswith("/comments") or key.endswith("/files") or "?state=" in key:
        data[key] = []
    else:
        sys.stderr.write("HTTP 404: Not Found\\n")
        sys.exit(1)
print(json.dumps(data[key]))
"""


def case(n, blocker_at, *, urgency="routine", answered=None, scope=False, refined=None, merged=None):
    return {"issue": f"{LINK}{n}", "blocker_at": blocker_at, "spec_versions": {"530": "abc1234"}, "urgency": urgency,
            "urgency_reason": "test", "answered_at": answered, "scope_change": scope,
            "refinement_passed_at": refined, "spec_pr_merged_at": merged}


def fixture(tmp_path, cases, name="f.json"):
    path = tmp_path / name
    path.write_text(json.dumps({"cases": cases}), encoding="utf-8")
    return str(path)


def padded(cases):
    """``cases`` plus answered routine filler cases sorted far earlier, to reach the 15 the fixture must hold."""

    fill = [case(900 + i, "2021-03-02T10:00:00Z", answered="2021-03-02T10:01:00Z") for i in range(15 - len(cases))]
    return fill + cases


def run(*args, env=None):
    proc = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, encoding="utf-8", env=env, check=False)
    return proc


def replay(tmp_path, cases):
    proc = run("--replay", fixture(tmp_path, cases), "--json")
    return proc, (json.loads(proc.stdout) if proc.stdout else None)


def kinds(result):
    return [(e["kind"], e["at"], e["issues"]) for e in result["timeline"] if e["kind"] != "sort"]


# ── AC 1: the real fixture ───────────────────────────────────────────────────


def test_real_fixture_has_15_cases_in_order_and_at_most_seven_interruptions():
    data = json.loads(REAL.read_text(encoding="utf-8"))
    assert len(data["cases"]) == 15
    proc = run("--replay", str(REAL))
    assert proc.returncode == 0, proc.stderr
    links = [line.split(". ", 1)[1] for line in proc.stdout.splitlines() if re.match(r"^ +\d+\. https://", line)]
    assert links == [c["issue"] for c in data["cases"]]
    assert [c["blocker_at"] for c in data["cases"]] == sorted(c["blocker_at"] for c in data["cases"])
    result = json.loads(run("--replay", str(REAL), "--json").stdout)
    assert result["interruptions"]["total"] <= 7
    assert "timeline:" in proc.stdout and "reminder stand-in" in proc.stdout
    assert "scope entered without a PO-merged spec PR: 0" in proc.stdout


# ── AC 2: the delivery rules of placement.py ─────────────────────────────────


def test_sorted_before_monday_0600_joins_that_weeks_list_and_at_or_after_the_next(tmp_path):
    # 2021-03-08 is a Monday; 2021-03-15 is the next one.
    cases = padded([case(1, "2021-03-08T05:59:59Z", answered="2021-03-08T07:00:00Z"),
                    case(2, "2021-03-08T06:00:00Z", answered="2021-03-15T07:00:00Z")])
    proc, result = replay(tmp_path, cases)
    assert proc.returncode == 0
    lists = [(e[1], e[2]) for e in kinds(result) if e[0] == "list"]
    assert [n for at, n in lists if at == "2021-03-08T06:00:00Z"][0].count(1) == 1 and 2 not in lists[0][1]
    assert lists[1] == ("2021-03-15T06:00:00Z", [2])


def test_an_urgent_case_is_one_immediate_request_and_joins_no_list(tmp_path):
    cases = [case(i, f"2021-03-0{i}T10:00:00Z", urgency="outage", answered=f"2021-03-0{i}T10:30:00Z") for i in range(1, 10)]
    cases += [case(20 + i, f"2021-03-1{i}T10:00:00Z", urgency="security", answered=f"2021-03-1{i}T10:30:00Z") for i in range(6)]
    proc, result = replay(tmp_path, cases)
    assert result["interruptions"] == {"list": 0, "immediate": 15, "reminder": 0, "total": 15}
    assert proc.returncode == 1 and "15" in proc.stderr + proc.stdout
    assert all(e[0] == "immediate" for e in kinds(result))


def test_a_week_with_no_waiting_row_sends_nothing(tmp_path):
    proc, result = replay(tmp_path, padded([]))
    # all fillers sort in one week: one list, and none for the weeks around it
    assert [e[0] for e in kinds(result)] == ["list"]
    assert result["interruptions"]["total"] == 1


def test_the_script_imports_placement_and_does_not_repeat_its_constants():
    text = SCRIPT.read_text(encoding="utf-8")
    assert "from headless_pr_workflow.dispatcher import placement" in text
    assert "placement.week_due_at" in text and "placement.is_due" in text  # iso_week is applied inside is_due
    assert "DUE_HOUR" not in text and "isocalendar" not in text and "hour=6" not in text


# ── AC 3: each interruption counts once; the reminder stand-in ───────────────


def test_two_rows_in_one_list_are_one_interruption_and_an_answer_in_time_gives_no_reminder(tmp_path):
    cases = padded([case(1, "2021-03-03T10:00:00Z", answered="2021-03-09T10:00:00Z"),
                    case(2, "2021-03-04T10:00:00Z", answered="2021-03-10T10:00:00Z")])
    _, result = replay(tmp_path, cases)
    assert [e[2] for e in kinds(result) if e[0] == "list"] == [sorted([1, 2, *range(900, 913)])]
    assert result["interruptions"]["list"] == 1
    assert result["interruptions"]["reminder"] == 0


def test_two_rows_due_for_a_reminder_on_one_day_give_one_combined_reminder(tmp_path):
    cases = padded([case(1, "2021-03-03T10:00:00Z"), case(2, "2021-03-04T10:00:00Z")])
    _, result = replay(tmp_path, cases)
    reminders = [e for e in kinds(result) if e[0] == "reminder"]
    assert reminders == [("reminder", "2021-03-13T06:00:00Z", [1, 2])]
    assert result["interruptions"]["total"] == 2  # one list, one combined reminder


def test_an_answer_after_120_hours_still_gets_the_reminder(tmp_path):
    cases = padded([case(1, "2021-03-03T10:00:00Z", answered="2021-03-13T06:00:01Z")])
    _, result = replay(tmp_path, cases)
    assert result["interruptions"]["reminder"] == 1


# ── AC 4: exit codes of the replay ───────────────────────────────────────────


def test_a_count_over_seven_exits_1_and_names_the_count(tmp_path):
    cases = [case(i, f"2021-03-{i:02d}T10:00:00Z", urgency="outage", answered=f"2021-03-{i:02d}T10:30:00Z") for i in range(1, 9)]
    cases += padded([])[: 7]
    proc = run("--replay", fixture(tmp_path, cases))
    assert proc.returncode == 1
    assert "interruptions total: 9 (target at most 7)" in proc.stdout and "9 interruptions, more than 7" in proc.stdout


@pytest.mark.parametrize("what", ["unreadable", "missing-field", "fourteen", "sixteen", "bad-urgency", "bad-time"])
def test_an_unusable_fixture_exits_2_with_the_reason_and_prints_no_count(tmp_path, what):
    cases = padded([])
    path = tmp_path / "bad.json"
    if what == "unreadable":
        path = tmp_path / "missing.json"
    else:
        if what == "missing-field":
            del cases[3]["urgency_reason"]
        elif what == "fourteen":
            cases = cases[:14]
        elif what == "sixteen":
            cases = cases + cases[:1]
        elif what == "bad-urgency":
            cases[0]["urgency"] = "boring"
        elif what == "bad-time":
            cases[0]["blocker_at"] = "yesterday"
        path.write_text(json.dumps({"cases": cases}), encoding="utf-8")
    proc = run("--replay", str(path))
    assert proc.returncode == 2
    assert "unreadable:" in proc.stderr and "interruptions" not in proc.stdout


# ── AC 6: scope without a PO-merged spec PR, replay ──────────────────────────


def test_replay_lists_a_case_refined_before_its_spec_pr_merged_and_one_with_no_spec_pr(tmp_path):
    cases = padded([
        case(1, "2021-03-03T10:00:00Z", answered="2021-03-04T10:00:00Z", scope=True, refined="2021-03-05T10:00:00Z", merged="2021-03-06T10:00:00Z"),
        case(2, "2021-03-03T11:00:00Z", answered="2021-03-04T10:00:00Z", scope=True, refined="2021-03-05T10:00:00Z"),
        case(3, "2021-03-03T12:00:00Z", answered="2021-03-04T10:00:00Z", scope=True, refined="2021-03-07T10:00:00Z", merged="2021-03-06T10:00:00Z"),
        case(4, "2021-03-03T13:00:00Z", answered="2021-03-04T10:00:00Z", scope=True),  # still waiting: no scope entered
    ])
    proc, result = replay(tmp_path, cases)
    assert result["scope_without_spec_pr"] == [f"{LINK}1", f"{LINK}2"]
    assert proc.returncode == 1
    assert "scope entered without a PO-merged spec PR: 2" in run("--replay", fixture(tmp_path, cases)).stdout


# ── report mode with a fake gh ───────────────────────────────────────────────


@pytest.fixture
def fake(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH.format(python=sys.executable), encoding="utf-8")
    gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "gh.log"
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_LOG": str(log),
           "FAKE_GH_DATA": str(REPORT), "DECISION_BLOCKER_PO_LOGIN": "LauraMardones"}
    env.pop("FAKE_GH_FAIL", None)
    env.pop("HPW_READ_STORE_DIR", None)
    return env, log


def test_report_counts_by_kind_findings_sorted_and_the_scope_case(fake):
    env, _ = fake
    proc = run("--since", "2021-03-03", "--json", env=env)
    result = json.loads(proc.stdout)
    assert proc.returncode == 1, proc.stderr
    assert result["interruptions"] == {"list": 1, "immediate": 1, "escalation": 1, "reminder": "not delivered", "total": 3}
    assert result["findings_sorted"] == 4  # #104 has a sort entry in its body only; #103 was placed out of the catch-all Feature
    assert result["scope_without_spec_pr"] == ["#101"]  # #102 was refined after its spec PR #9 merged


def test_report_reads_answers_from_the_affected_issue_and_counts_a_placed_finding():
    data = json.loads(REPORT.read_text(encoding="utf-8"))
    base = "repos/LauraMardones/headless-pr-workflow/"
    assert not any("placement-answer" in c["body"] for c in data[base + "issues/538/comments"])  # answers live on #101/#102
    assert any("placement-answer" in c["body"] for c in data[base + "issues/101/comments"])
    placed = next(i for i in data[base + "issues?state=open"] if i["number"] == 103)
    assert "#538" not in placed["body"]  # #103 left the catch-all Feature, yet its immediate request and escalation count


def test_report_text_prints_not_delivered_and_the_scope_line(fake):
    env, _ = fake
    out = run("--since", "2021-03-03", env=env).stdout
    assert "reminder not delivered" in out and "findings sorted: 4" in out
    assert "scope entered without a PO-merged spec PR: 1" in out and "  #101" in out


def test_report_for_a_period_with_no_event_prints_zeros_and_exits_0(fake):
    env, _ = fake
    proc = run("--since", "2099-01-01", "--json", env=env)
    result = json.loads(proc.stdout)
    assert proc.returncode == 0
    assert result["interruptions"] == {"list": 0, "immediate": 0, "escalation": 0, "reminder": "not delivered", "total": 0}
    assert result["findings_sorted"] == 0 and result["scope_without_spec_pr"] == []
    assert "scope entered without a PO-merged spec PR: 0" in run("--since", "2099-01-01", env=env).stdout


def test_report_exits_2_with_the_reason_when_github_cannot_be_read(fake):
    env, _ = fake
    proc = run("--since", "2021-03-03", env={**env, "FAKE_GH_FAIL": "1"})
    assert proc.returncode == 2
    assert "unreadable:" in proc.stderr and "interruptions" not in proc.stdout


def test_report_rejects_a_date_that_is_not_iso(fake):
    env, _ = fake
    assert run("--since", "03/03/2021", env=env).returncode == 2


# ── AC 7: JSON equals text; read calls only ──────────────────────────────────


def test_json_and_text_outputs_carry_the_same_facts(tmp_path, fake):
    env, _ = fake
    as_json = json.loads(run("--replay", str(REAL), "--json").stdout)
    text = run("--replay", str(REAL)).stdout
    assert f"interruptions total: {as_json['interruptions']['total']}" in text
    for event in as_json["timeline"]:
        assert event["at"] in text and event["kind"] in text
    assert set(as_json) >= {"mode", "interruptions", "timeline", "scope_without_spec_pr", "result"}
    report = json.loads(run("--since", "2021-03-03", "--json", env=env).stdout)
    text = run("--since", "2021-03-03", env=env).stdout
    assert f"interruptions total: {report['interruptions']['total']}" in text
    assert set(report) >= {"mode", "interruptions", "timeline", "findings_sorted", "scope_without_spec_pr", "result"}


def test_no_mode_writes_and_the_fake_gh_sees_only_read_calls(fake, tmp_path):
    env, log = fake
    before = sorted(p.name for p in ROOT.joinpath("tests/fixtures/placement_replay").iterdir())
    run("--since", "2021-03-03", env=env)
    run("--replay", str(REAL), env=env)
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert calls and all(c[0] == "api" for c in calls)
    assert not any(a in ("-X", "--method", "-f", "-F", "--input", "POST", "PATCH", "PUT", "DELETE") for c in calls for a in c)
    assert before == sorted(p.name for p in ROOT.joinpath("tests/fixtures/placement_replay").iterdir())


# ── AC 8: the command page ───────────────────────────────────────────────────


def test_the_command_page_names_the_options_exit_codes_schema_and_stand_in():
    page = PAGE.read_text(encoding="utf-8")
    for option in ("--replay", "--since", "--json"):
        assert option in page
    for code in ("`0`", "`1`", "`2`"):
        assert code in page
    for field in ("issue", "blocker_at", "spec_versions", "urgency", "urgency_reason", "answered_at", "scope_change",
                  "refinement_passed_at", "spec_pr_merged_at"):
        assert f"`{field}`" in page
    assert "120 hours" in page and "#1163" in page and "spec PR" in page


def _report_with(fake, tmp_path, edit):
    env, _ = fake
    data = json.loads(REPORT.read_text(encoding="utf-8"))
    edit(data, "repos/LauraMardones/headless-pr-workflow/")
    path = tmp_path / "report-edited.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return json.loads(run("--since", "2021-03-03", "--json", env={**env, "FAKE_GH_DATA": str(path)}).stdout)


def test_report_scope_uses_the_first_passing_refinement_not_the_latest(fake, tmp_path):
    def edit(data, base):
        data[base + "issues/101/comments"].append({
            "id": 99, "user": {"login": "hpw-automation[bot]", "type": "Bot"}, "author_association": "NONE",
            "created_at": "2021-03-11T09:00:00Z", "html_url": "https://github.com/x/y/issues/1#issuecomment-99",
            "body": "## Session Summary\nCommand: refine\nIssue / PR: #101\nChecks run: refine-check — pass\nBlockers: none\nNext action: Ready for implementation\n"})

    assert _report_with(fake, tmp_path, edit)["scope_without_spec_pr"] == ["#101"]  # a later passing refinement does not erase it


def test_report_counts_a_body_sort_entry_only_when_dated_in_the_period(fake, tmp_path):
    def edit(data, base):
        issue = next(i for i in data[base + "issues?state=open"] if i["number"] == 104)
        issue["body"] = "### Catch-all sort — 2020-01-01\nMaintenance: allowed, no question.\n"
        issue["updated_at"] = "2021-03-09T10:00:00Z"  # touched in the period by something else

    assert _report_with(fake, tmp_path, edit)["findings_sorted"] == 3


def test_report_keeps_an_answer_older_than_the_period_when_the_scope_event_is_inside_it(fake, tmp_path):
    env, _ = fake
    proc = run("--since", "2021-03-10", "--json", env=env)  # #101 answered 03-09, its passing refinement is 03-10
    assert json.loads(proc.stdout)["scope_without_spec_pr"] == ["#101"]


def test_report_ignores_scope_that_entered_before_the_period(fake, tmp_path):
    env, _ = fake
    assert json.loads(run("--since", "2021-03-11", "--json", env=env).stdout)["scope_without_spec_pr"] == []


def test_report_compares_the_closing_time_with_the_spec_merge(fake, tmp_path):
    def edit(data, base):
        comments = data[base + "issues/102/comments"]
        data[base + "issues/102/comments"] = [c for c in comments if "Command: refine" not in c["body"]]  # no refinement at all
        issue = next(i for i in data[base + "issues?state=open"] if i["number"] == 102)
        issue.update(state="closed", closed_at="2021-03-05T12:00:00Z")  # closed by a PR before the spec PR merged
        data[base + "issues/102"] = {"number": 102, "state": "closed"}

    assert "#102" in _report_with(fake, tmp_path, edit)["scope_without_spec_pr"]
