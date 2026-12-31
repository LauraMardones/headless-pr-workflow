"""Tests of the post-mortem report: which stories need one and the deviation lines it reads from comments and review findings."""

import json
from pathlib import Path

import pytest

from headless_pr_workflow import cli
from headless_pr_workflow.github import GHCommandError
from headless_pr_workflow.lessons_check import LINE_SHAPE, check_lessons
from headless_pr_workflow.post_mortem import DEVIATION_REASONS, PostMortemError, collect_closure, collect_story, format_closure, format_story
from headless_pr_workflow.review_policy import CODEX_BOT_LOGIN

REPO = "o/r"
P1 = "![P1 Badge](https://img.shields.io/badge/P1-orange) Finding"
CODEX = {"login": f"{CODEX_BOT_LOGIN}[bot]"}
DOC = (Path(__file__).parent.parent / "docs" / "POST-MORTEM.md").read_text(encoding="utf-8")


def summary(next_="review", deviation=None, command="implement"):
    text = f"## Session Summary\nCommand: {command}\nIssue/PR: #1\nNext: {next_}\n"
    return text + (f"Deviation: {deviation}\n" if deviation else "")


class Gh:
    """A fake `gh`: GET reads of recorded payloads; any other call fails."""

    def __init__(self):
        self.issues, self.timeline, self.pulls, self.comments = {}, {}, {}, {}
        self.reviews, self.review_comments, self.commits, self.checks = {}, {}, {}, {}
        self.issue_comments, self.search_items, self.calls = {}, {}, []

    def add_issue(self, number, label="type:story", body="", state="closed", reopened=0, prs=(), comments=()):
        self.issues[number] = {"number": number, "labels": [{"name": label}], "body": body, "state": state}
        events = [{"event": "reopened"}] * reopened
        events += [{"event": "cross-referenced", "source": {"issue": {"number": p, "pull_request": {"url": "u"}, "repository": {"full_name": REPO}}}} for p in prs]
        self.timeline[number] = events
        self.issue_comments[number] = [{"body": b} for b in comments]

    def add_pr(self, number, closes, merged=True, shas=("a",), reviews=(), review_comments=(), comments=(), failed=(), nopytest=(), parts=None):
        self.pulls[number] = {
            "number": number, "title": "t", "body": f"Closes #{closes}", "state": "closed" if not merged else "closed",
            "created_at": "2026-01-01T00:00:00Z", "merged_at": "2026-01-01T06:00:00Z" if merged else None,
            "changed_files": 1, "additions": 1, "deletions": 1,
        }
        self.issue_comments[number] = [{"body": b} for b in comments]
        self.reviews[number], self.review_comments[number] = list(reviews), list(review_comments)
        self.commits[number] = [{"sha": s, "commit": {"committer": {"date": "2026-01-01T01:00:00Z"}}} for s in shas]
        for s in shas:
            if s in nopytest:
                self.checks[s] = []
            else:
                self.checks[s] = [{"name": "pytest", "id": 1, "started_at": "t", "conclusion": "failure" if s in failed else "success"}]
            for i, (name, conclusion) in enumerate((parts or {}).get(s, ()), start=2):
                self.checks[s].append({"name": name, "id": i, "started_at": "t", "conclusion": conclusion})

    def __call__(self, args):
        self.calls.append(args)
        assert args[0] == "api", args
        assert not {"-X", "--method", "-f", "-F", "--field", "--raw-field", "--input"} & set(args), args
        path = args[-1]
        rest = path.split("/")
        if path.startswith("search/issues"):
            return [{"items": self.search_items.get(path, [])}] if False else [{"items": [i for k, v in self.search_items.items() if k in path for i in v]}]
        assert rest[0] == "repos" and "/".join(rest[1:3]) == REPO, path
        tail = rest[3:]
        if tail[0] == "issues" and len(tail) == 2:
            if int(tail[1]) not in self.issues:
                raise GHCommandError(["gh"], 1, "HTTP 404 Not Found")
            return self.issues[int(tail[1])]
        if tail[0] == "issues" and tail[2] == "timeline":
            return self.timeline[int(tail[1])]
        if tail[0] == "issues" and tail[2] == "comments":
            return self.issue_comments.get(int(tail[1]), [])
        if tail[0] == "pulls" and len(tail) == 2:
            if int(tail[1]) not in self.pulls:
                raise GHCommandError(["gh"], 1, "HTTP 404 Not Found")
            return self.pulls[int(tail[1])]
        if tail[0] == "pulls":
            return {"reviews": self.reviews, "comments": self.review_comments, "commits": self.commits}[tail[2]][int(tail[1])]
        if tail[0] == "commits" and tail[2] == "check-runs":
            return [{"check_runs": self.checks[tail[1]]}]
        raise AssertionError(path)


def story(gh, issue=1, label="type:story", **kw):
    gh.add_issue(issue, label=label, prs=[10], **{k: v for k, v in kw.items() if k in ("reopened", "comments")})
    return gh


def facts(gh, **kw):
    return collect_story(REPO, 1, fetch=gh, **kw)[0]


def clean():
    gh = story(Gh())
    gh.add_pr(10, 1)
    return gh


def test_clean_story_has_no_deviation_and_is_not_required():
    f = facts(clean())
    assert f["deviation"] == [] and f["required"] is False
    assert f["pr"] == 10 and f["hours_to_merge"] == 6.0


def test_clean_bug_is_required_with_deviation_none():
    gh = story(Gh(), label="type:bug")
    gh.add_pr(10, 1)
    f = facts(gh)
    assert f["required"] is True
    assert "- Deviation: none" in format_story(f)


def test_review_blocker_from_p1_finding():
    gh = clean()
    gh.reviews[10] = [{"id": 5, "user": CODEX, "submitted_at": "2026-01-01T02:00:00Z", "state": "COMMENTED"}]
    gh.review_comments[10] = [{"user": CODEX, "in_reply_to_id": None, "pull_request_review_id": 5, "body": P1}]
    f = facts(gh)
    assert f["deviation"] == ["review blocker"] and f["review"]["p1_findings"] == 1 and f["required"]


def test_review_blocker_from_changes_requested():
    gh = clean()
    gh.reviews[10] = [{"id": 5, "user": {"login": "human"}, "submitted_at": "2026-01-01T02:00:00Z", "state": "CHANGES_REQUESTED"}]
    f = facts(gh)
    assert f["deviation"] == ["review blocker"] and f["review"]["changes_requested"] == 1


def test_one_failed_pytest_head_is_no_ci_loop_and_two_are():
    gh = clean()
    gh.add_pr(10, 1, shas=("a", "b", "c"), failed=("a",))
    f = facts(gh)
    assert f["deviation"] == [] and f["ci"] == {"failed_heads": 1, "commits_checked": 3}
    gh.add_pr(10, 1, shas=("a", "b", "c"), failed=("a", "b"), nopytest=("c",))
    f = facts(gh)
    assert f["deviation"] == ["CI loop"] and f["ci"] == {"failed_heads": 2, "commits_checked": 2}


def _parts(*conclusions):
    return [(f"pytest-part ({i})", c) for i, c in enumerate(conclusions, start=1)]


def test_cancelled_parts_under_a_failed_summary_are_no_ci_loop():
    gh = clean()
    cancelled = _parts("cancelled", "cancelled", "cancelled")
    gh.add_pr(10, 1, shas=("a", "b"), failed=("a", "b"), parts={"a": cancelled, "b": cancelled})
    f = facts(gh)
    assert f["deviation"] == [] and f["ci"] == {"failed_heads": 0, "commits_checked": 2}


@pytest.mark.parametrize(
    "conclusions, failed",
    [
        (("cancelled", "success", "success"), 0),
        (("failure", "cancelled", "success"), 1),
        (("timed_out", "success", "success"), 1),
        (("skipped", "success", "success"), 0),
    ],
)
def test_one_head_is_failed_only_when_a_part_failed_or_timed_out(conclusions, failed):
    gh = clean()
    gh.add_pr(10, 1, failed=("a",), parts={"a": _parts(*conclusions)})
    assert facts(gh)["ci"] == {"failed_heads": failed, "commits_checked": 1}


def test_a_part_whose_later_run_succeeded_is_not_failed():
    gh = clean()
    gh.add_pr(10, 1, parts={"a": _parts("success", "success", "success")})
    gh.checks["a"].append({"name": "pytest-part (1)", "id": 9, "started_at": "s", "conclusion": "failure"})
    assert facts(gh)["ci"] == {"failed_heads": 0, "commits_checked": 1}


def test_a_head_with_parts_and_no_pytest_run_is_checked():
    gh = clean()
    gh.add_pr(10, 1, nopytest=("a",))
    gh.checks["a"] = [{"name": "pytest-part (1)", "id": 1, "started_at": "t", "conclusion": "failure"}]
    assert facts(gh)["ci"] == {"failed_heads": 1, "commits_checked": 1}


def test_rework_from_reopened_event():
    gh = story(Gh(), reopened=1)
    gh.add_pr(10, 1)
    assert facts(gh)["deviation"] == ["rework"]


def test_rework_from_other_pr_closed_without_merge():
    gh = Gh()
    gh.add_issue(1, prs=[9, 10])
    gh.add_pr(9, 1, merged=False)
    gh.add_pr(10, 1)
    f = facts(gh)
    assert f["deviation"] == ["rework"] and f["rework"]["other_prs_closed_without_merge"] == [9]


def test_residual_risk_read_only_from_latest_implement_summary():
    gh = clean()
    gh.issue_comments[10] = [
        {"body": summary("implementation", "pre-mortem: 1 operations checked; residual risks: 1; residual risk: push — retried — accepted")},
        {"body": summary("review", "pre-mortem: 1 operations checked; residual risks: none")},
        {"body": summary(command="review", deviation="residual risk: other — x — y")},
    ]
    f = facts(gh)
    assert f["deviation"] == [] and f["residual_risks"] == []
    assert f["sessions"] == {"implement": 2, "next_implementation": 1}
    gh.issue_comments[10].append({"body": summary("review", "residual risk: push — retried — accepted")})
    f = facts(gh)
    assert f["deviation"] == ["residual risk"] and f["residual_risks"] == ["residual risk: push — retried — accepted"]


def test_all_reasons_together_in_documented_order():
    gh = story(Gh(), reopened=1)
    gh.add_pr(10, 1, shas=("a", "b"), failed=("a", "b"), comments=[summary("review", "residual risk: x — y — z")],
              reviews=[{"id": 5, "user": {"login": "h"}, "submitted_at": "2026-01-01T02:00:00Z", "state": "CHANGES_REQUESTED"}])
    assert facts(gh)["deviation"] == list(DEVIATION_REASONS)
    assert "- Deviation: review blocker, CI loop, rework, residual risk" in format_story(facts(gh))


def test_catch_all_issues_from_review_thread_replies():
    gh = clean()
    gh.review_comments[10] = [
        {"user": {"login": "x"}, "in_reply_to_id": 1, "body": "Classification: Out of scope\nCatch-all issue: #77"},
        {"user": {"login": "x"}, "in_reply_to_id": None, "body": "Catch-all issue: #88"},
    ]
    assert facts(gh)["catch_all_issues"] == [77]


def test_block_format_and_json_keys():
    gh = clean()
    f = facts(gh)
    lines = format_story(f).splitlines()
    assert lines[0] == "## Post-mortem facts"
    assert lines[1] == "<!-- hpw:post-mortem issue=1 pr=10 -->"
    assert [l.split(":")[0] for l in lines[2:]] == [
        "- Issue", "- Merged PR", "- Review", "- CI", "- Sessions", "- Rework", "- Residual risks", "- Catch-all issues", "- Deviation"]
    assert list(f) == ["issue", "type", "pr", "merged_at", "hours_to_merge", "review", "ci", "sessions", "rework",
                       "residual_risks", "catch_all_issues", "deviation", "required"]


def test_explicit_pr_is_used():
    gh = clean()
    gh.add_pr(11, 1)
    assert facts(gh, pr=11)["pr"] == 11


@pytest.mark.parametrize("setup", ["not_type", "no_merged", "pr_unmerged", "pr_missing"])
def test_story_exit_2_cases_via_library(setup):
    gh = Gh()
    if setup == "not_type":
        gh.add_issue(1, label="type:epic", prs=[10])
        gh.add_pr(10, 1)
    elif setup == "no_merged":
        gh.add_issue(1, prs=[10])
        gh.add_pr(10, 1, merged=False)
    elif setup == "pr_unmerged":
        gh.add_issue(1, prs=[10])
        gh.add_pr(10, 1, merged=False)
        gh.add_pr(11, 1, merged=False)
    else:
        gh.add_issue(1, prs=[10])
        gh.add_pr(10, 1)
    from headless_pr_workflow.post_mortem import PostMortemError

    with pytest.raises(PostMortemError):
        collect_story(REPO, 1, pr={"pr_unmerged": 11, "pr_missing": 99}.get(setup), fetch=gh)


def run_cli(monkeypatch, capsys, gh, *argv):
    monkeypatch.setattr(cli, "gh_json", gh)
    monkeypatch.setattr("headless_pr_workflow.post_mortem.gh_json", gh)
    import headless_pr_workflow.post_mortem as pm

    real_story, real_closure, real_retro = pm.collect_story, pm.collect_closure, pm.render_retro
    monkeypatch.setattr(cli, "render_retro", lambda *a, **k: real_retro(*a, fetch=gh, **k))
    monkeypatch.setattr(cli, "collect_story", lambda *a, **k: real_story(*a, fetch=gh, **k))
    monkeypatch.setattr(cli, "collect_closure", lambda *a, **k: real_closure(*a, fetch=gh, **k))
    code = cli.main(["post-mortem", *argv, "--repo", REPO])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_cli_when_required_prints_nothing_for_clean_story(monkeypatch, capsys):
    code, out, err = run_cli(monkeypatch, capsys, clean(), "story", "--issue", "1", "--when-required")
    assert (code, out, err) == (0, "", "")


def test_cli_story_prints_block_and_json(monkeypatch, capsys):
    code, out, _ = run_cli(monkeypatch, capsys, clean(), "story", "--issue", "1")
    assert code == 0 and out.startswith("## Post-mortem facts")
    code, out, _ = run_cli(monkeypatch, capsys, clean(), "story", "--issue", "1", "--json")
    assert code == 0 and json.loads(out)["deviation"] == []


def test_cli_exit_2_prints_one_line_reason_and_nothing_on_stdout(monkeypatch, capsys):
    gh = Gh()
    gh.add_issue(1, prs=[])
    code, out, err = run_cli(monkeypatch, capsys, gh, "story", "--issue", "1")
    assert code == 2 and out == "" and len(err.strip().splitlines()) == 1
    gh.add_issue(2, label="type:feature")
    code, out, err = run_cli(monkeypatch, capsys, gh, "story", "--issue", "2")
    assert code == 2 and out == "" and "type:story" in err
    code, out, err = run_cli(monkeypatch, capsys, gh, "story", "--issue", "404")
    assert code == 2 and out == "" and len(err.strip().splitlines()) == 1


def test_cli_unreadable_fact_exits_2(monkeypatch, capsys):
    gh = clean()
    gh.checks["a"] = None

    def broken(args):
        if args[-1].endswith("check-runs"):
            raise GHCommandError(["gh"], 1, "HTTP 500\nboom")
        return gh(args)

    code, out, err = run_cli(monkeypatch, capsys, broken, "story", "--issue", "1")
    assert code == 2 and out == "" and len(err.strip().splitlines()) == 1


def test_cli_closure_on_a_story_exits_2(monkeypatch, capsys):
    code, out, err = run_cli(monkeypatch, capsys, clean(), "closure", "--issue", "1")
    assert code == 2 and out == "" and "type:feature or type:epic" in err


def item(number, label="type:story", state="closed", body=""):
    return {"number": number, "labels": [{"name": label}], "state": state, "body": body}


def feature_gh():
    gh = Gh()
    gh.add_issue(100, label="type:feature", comments=["## Blocked Declaration\nType: decision\n"])
    gh.add_issue(1, prs=[10], comments=["## Blocked Declaration\nType: decision\n", "## Blocked Declaration\nType: other\n"])
    gh.add_issue(2, label="type:bug", prs=[])
    gh.add_issue(3, state="open")
    gh.add_pr(10, 1)
    gh.search_items["Feature+group"] = []
    gh.search_items["Feature%20group"] = [
        item(1, body="Feature group: #100"), item(2, label="type:bug", body="Feature group: #100"),
        item(3, state="open", body="Feature group: #100"), item(4, body="Feature group: #1000"),
    ]
    return gh


def test_feature_closure_table_totals_and_blockers():
    report = collect_closure(REPO, 100, fetch=feature_gh())
    text = format_closure(report)
    lines = text.splitlines()
    assert lines[0] == "| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |"
    assert lines[2] == "| #1 | type:story | none | 0 | 0 | 0 | 0 | 0 |"
    assert lines[3].startswith("| #2 | type:bug | no merged PR")
    assert len(lines) == 4 + 3
    assert report["totals"]["children"] == 2 and report["totals"]["with_merged_pr"] == 1
    assert "Decision blockers declared: 2" in text
    assert "Elapsed: 6.0 hours" in text
    assert set(report) == {"target", "type", "children", "totals", "decision_blockers", "elapsed_hours"}


def test_epic_closure_has_feature_column_and_includes_direct_stories():
    gh = Gh()
    gh.add_issue(200, label="type:epic")
    gh.add_issue(100, label="type:feature")
    gh.add_issue(1, prs=[10])
    gh.add_issue(5, prs=[11])
    gh.add_pr(10, 1)
    gh.add_pr(11, 5)
    gh.search_items["Parent%20epic"] = [item(100, "type:feature", "open", "Parent epic: #200"), item(5, body="Parent epic: #200")]
    gh.search_items["Feature%20group"] = [item(1, body="Feature group: #100\nParent epic: #200")]
    report = collect_closure(REPO, 200, fetch=gh)
    assert [(c["child"], c["feature"]) for c in report["children"]] == [(1, 100), (5, None)]
    lines = format_closure(report).splitlines()
    assert lines[0].startswith("| Child | Feature | Type |")
    assert lines[2].startswith("| #1 | #100 | type:story |") and lines[3].startswith("| #5 | - | type:story |")


def test_closure_unreadable_child_fact_fails():
    from headless_pr_workflow.post_mortem import PostMortemError

    gh = feature_gh()
    del gh.pulls[10]
    with pytest.raises(PostMortemError):
        collect_closure(REPO, 100, fetch=gh)


def test_commands_only_issue_get_reads():
    gh = feature_gh()
    collect_closure(REPO, 100, fetch=gh)
    assert gh.calls and all(c[0] == "api" for c in gh.calls)


def test_read_only_fake_rejects_writes():
    with pytest.raises(AssertionError):
        Gh()(["api", "-X", "POST", "repos/o/r/issues/1/comments"])


def test_doc_names_the_four_reasons_and_the_fact_headings():
    for reason in DEVIATION_REASONS:
        assert f"`{reason}`" in DOC
    assert "## Facts" in DOC and "## Deviation test" in DOC


# Issue #871: hpw post-mortem retro.


def closure_summary(number, facts="| #1 | type:story |", proposals="none", created="2026-12-01T00:00:00Z"):
    body = (
        f"## Technical Closure Verification\n<!-- verify-closure:issue={number};main={'a' * 40} -->\n\n"
        f"### Checks\n| Check | Result |\n\n### Post-mortem facts\n{facts}\n\n### Lesson proposals\n{proposals}\n\n"
        "### Blockers\nnone\n"
    )
    return {"body": body, "created_at": created, "html_url": f"https://example.test/{number}#{created}"}


def retro_gh():
    gh = Gh()
    gh.add_issue(200, label="type:epic", state="closed")
    gh.issues[200].update(title="Learning loop", closed_at="2026-12-10T09:00:00Z")
    gh.issue_comments[200] = [{"body": "unrelated"}, closure_summary(200, "Totals: 2 children")]
    gh.issue_comments[100] = [
        closure_summary(100, "old", created="2026-11-01T00:00:00Z"),
        closure_summary(100, "| #1 | type:story |", "#### A lesson\n\nTags: workflow\n\n##### Lesson\n\nDo it."),
    ]
    gh.issue_comments[101] = [closure_summary(101)]
    gh.search_items["Parent%20epic"] = [
        dict(item(101, "type:feature", body="Parent epic: #200"), title="Second"),
        dict(item(100, "type:feature", body="Parent epic: #200"), title="First"),
        item(5, body="Parent epic: #200"),
    ]
    return gh


def test_retro_renders_epic_and_feature_sections():
    from headless_pr_workflow.post_mortem import render_retro

    gh = retro_gh()
    text = render_retro(REPO, 200, fetch=gh)
    lines = text.splitlines()
    assert lines[0] == "# Retro: Epic #200 — Learning loop"
    assert "Closed: 2026-12-10" in lines
    headings = [line for line in lines if line.startswith("## ")]
    assert headings == ["## Epic #200", "## Feature #100 — First", "## Feature #101 — Second"]
    assert "Summary: https://example.test/100#2026-12-01T00:00:00Z" in lines
    assert "old" not in lines and "Totals: 2 children" in lines
    assert "##### Lesson" in lines and "### Blockers" not in text
    assert text.count("### Post-mortem facts") == 3 and text.count("### Lesson proposals") == 3
    assert all(c[0] == "api" for c in gh.calls)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda gh: gh.issues[200].update(state="open"), "Epic #200 is open"),
        (lambda gh: gh.search_items["Parent%20epic"][0].update(state="open"), "Feature #101 is open"),
        (lambda gh: gh.issue_comments.update({101: [{"body": "no summary"}]}), "#101 has no Technical Closure Verification summary"),
        (lambda gh: gh.issue_comments.update({101: [{"body": closure_summary(101)["body"].replace("### Lesson proposals", "### Other")}]}), "no Lesson proposals section"),
        (lambda gh: gh.issue_comments.update({200: [closure_summary(200, facts="")]}), "no Post-mortem facts section"),
        (lambda gh: gh.issues[200].update(labels=[{"name": "type:feature"}]), "is not type:epic"),
    ],
)
def test_retro_exit_2_cases(monkeypatch, capsys, change, reason):
    gh = retro_gh()
    change(gh)
    code, out, err = run_cli(monkeypatch, capsys, gh, "retro", "--epic", "200")
    assert code == 2 and out == "" and reason in err and len(err.strip().splitlines()) == 1


def test_retro_cli_prints_the_retro_and_requires_epic(monkeypatch, capsys):
    code, out, err = run_cli(monkeypatch, capsys, retro_gh(), "retro", "--epic", "200")
    assert code == 0 and out.startswith("# Retro: Epic #200") and err == ""
    code, out, err = run_cli(monkeypatch, capsys, retro_gh(), "retro")
    assert code == 2 and out == "" and "--epic is required" in err


def test_doc_states_the_retro_rule():
    section = DOC.split("## retro.md")[1].split("\n## ")[0]
    for phrase in (
        "After an Epic closes, the Tech Lead opens one PR that adds `specs/<n>-<slug>/retro.md`",
        "`hpw post-mortem retro --epic <n>`",
        "the lesson proposals the Tech Lead accepts",
        "The PO merges that PR",
        "ADR-011",
        "#862",
        "`/verify-closure` writes neither file",
    ):
        assert phrase in section, phrase


# Issue #1143: an Epic's closure reads its Features' lessons sections first and names the Features it read again.

def epic_gh(section_100="none", section_101="none", *, bug_in_100=False, summary_101=True):
    """Epic #200 with clean Feature #100 (story #1) and Feature #101 (bug #2 without a merged PR)."""
    gh = Gh()
    gh.add_issue(200, label="type:epic", state="open")
    gh.add_issue(100, label="type:feature")
    gh.add_issue(101, label="type:feature")
    gh.add_issue(1, prs=[10])
    gh.add_issue(2, label="type:bug", prs=[])
    gh.add_pr(10, 1)
    if bug_in_100:
        gh.reviews[10] = [{"id": 5, "user": {"login": "human"}, "submitted_at": "2026-01-01T02:00:00Z", "state": "CHANGES_REQUESTED"}]
    gh.issue_comments[100] = [closure_summary(100, proposals=section_100)]
    gh.issue_comments[101] = [closure_summary(101, proposals=section_101)] if summary_101 else []
    gh.search_items["Parent%20epic"] = [item(100, "type:feature", body="Parent epic: #200"), item(101, "type:feature", body="Parent epic: #200")]
    gh.search_items["Feature%20group"] = [item(1, body="Feature group: #100"), item(2, "type:bug", body="Feature group: #101")]
    return gh


def read_line(section_of="#100", again="#101"):
    return f"Features read: lessons section of {section_of}; bugs and P1 findings again of {again}"


def epic_run(gh, section):
    return check_lessons(REPO, 200, f"### Lesson proposals\n{section}\n\n### Checks\n", fetch=gh)


def test_epic_accepts_each_feature_once_in_its_group_with_a_reason_line():
    section = f"{read_line()}\nnone — read #101: bug #2 was a typo with no workflow cause"
    assert epic_run(epic_gh(), section) == (0, ["lessons: ok"])


def test_epic_accepts_all_features_section_used_with_a_proposal():
    gh = epic_gh(section_101="#### A lesson\n\nTags: workflow\n\n##### Lesson\n\nDo it.")
    assert epic_run(gh, f"{read_line('#100, #101', 'none')}\nnone — read #101: because") == (0, ["lessons: ok"])


def test_epic_accepts_the_line_alone_when_no_feature_has_a_bug_or_deviation():
    gh = epic_gh()
    gh.issues.pop(2), gh.search_items["Feature%20group"].pop()
    assert epic_run(gh, read_line("#100, #101", "none")) == (0, ["lessons: ok"])


@pytest.mark.parametrize(
    ("section", "expected"),
    [
        ("none — read #101: a reason", f"lessons: the section must open with `{LINE_SHAPE}`"),
        (f"{read_line('#100', 'none')}\nnone — read #101: r", "lessons: #101 not named in the Features read line"),
        (f"{read_line('#100', '#101, #101')}\nnone — read #101: r", "lessons: #101 named twice in the Features read line"),
        (f"{read_line('#100, #101', '#101')}\nnone — read #101: r", "lessons: #101 named twice in the Features read line"),
        (f"{read_line('#100, #101', 'none')}\nnone — read #101: r", "lessons: #101 is read again, not lessons section of"),
        (f"{read_line('#100', '#100, #101')}\nnone — read #101: r", "lessons: #100 is lessons section of, not read again"),
        (f"{read_line('#100, #300', '#101')}\nnone — read #101: r", "lessons: #300 is not a Feature under the Epic"),
    ],
)
def test_epic_refuses_a_wrong_features_read_line(section, expected):
    code, lines = epic_run(epic_gh(), section)
    assert code == 1 and expected in lines


def test_bare_none_without_bug_or_deviation_is_lessons_section_of():
    gh = epic_gh()
    assert epic_run(gh, f"{read_line()}\nnone — read #101: r")[0] == 0
    code, lines = epic_run(gh, f"{read_line('#100, #101', 'none')}\nnone — read #101: r")
    assert code == 1 and "lessons: #101 is read again, not lessons section of" in lines


def test_a_missing_section_with_a_bug_is_read_again_and_without_one_is_not():
    gh = epic_gh()
    gh.issue_comments[101] = [{"body": closure_summary(101)["body"].replace("### Lesson proposals\nnone\n\n", ""), "created_at": "2026-12-01T00:00:00Z"}]
    gh.issue_comments[100] = [{"body": closure_summary(100)["body"].replace("### Lesson proposals\nnone\n\n", ""), "created_at": "2026-12-01T00:00:00Z"}]
    assert epic_run(gh, f"{read_line()}\nnone — read #101: r") == (0, ["lessons: ok"])


def test_a_none_with_a_reason_is_not_bare():
    gh = epic_gh(section_101="none — read #2: no cause")
    assert epic_run(gh, f"{read_line('#100, #101', 'none')}\nnone — read #101: r") == (0, ["lessons: ok"])


def test_a_deviation_without_a_bug_puts_a_bare_none_feature_in_the_read_again_group():
    gh = epic_gh(bug_in_100=True)
    assert epic_run(gh, f"{read_line('none', '#100, #101')}\nnone — read #100, #101: r") == (0, ["lessons: ok"])
    code, lines = epic_run(gh, f"{read_line('#100', '#101')}\nnone — read #100, #101: r")
    assert code == 1 and "lessons: #100 is read again, not lessons section of" in lines


@pytest.mark.parametrize(
    ("rest", "first"),
    [("", "lessons: #100 not named"), ("none", "lessons: #100 not named"), ("none — read #100: r", "lessons: #101 not named")],
)
def test_reason_line_must_name_every_feature_with_a_bug_or_deviation(rest, first):
    code, lines = epic_run(epic_gh(bug_in_100=True), f"{read_line('none', '#100, #101')}\n{rest}")
    assert code == 1 and lines[0].startswith(first)
    assert lines[-1] == "lessons: write a proposal, or none — read #100, #101: <reason>"


def test_epic_summary_not_readable_exits_with_a_reason():
    with pytest.raises(PostMortemError, match="#101 has no Technical Closure Verification summary"):
        epic_run(epic_gh(summary_101=False), read_line())


def test_epic_read_failure_is_not_a_missing_section():
    gh = epic_gh()

    def broken(args):
        if args[-1].endswith("issues/101/comments"):
            raise GHCommandError(["gh"], 1, "HTTP 500")
        return gh(args)

    with pytest.raises(PostMortemError, match="cannot read"):
        epic_run(broken, read_line())


def test_epic_check_makes_get_reads_only():
    gh = epic_gh()
    epic_run(gh, f"{read_line()}\nnone — read #101: r")
    assert gh.calls and all(c[0] == "api" for c in gh.calls)


def test_doc_describes_the_features_read_line_and_the_epic_refusals():
    text = " ".join(DOC.split())
    for part in (
        "Features read: lessons section of <#f, ... | none>; bugs and P1 findings again of <#f, ... | none>",
        "bugs and P1 findings again",
        "exactly `none`",
        "a section `none — read ...` is not bare",
        "a Feature is named twice",
        "lessons: #<n> not named in the Features read line",
    ):
        assert part in text, part
    assert "checked by #1143" not in text
