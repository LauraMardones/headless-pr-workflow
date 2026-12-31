"""Tests of `hpw post-mortem lessons`: a closure with a bug or a deviation proposes a lesson or names what it read."""

import pytest

from headless_pr_workflow import cli
from headless_pr_workflow.closure_verification import LESSON_PROPOSALS_HEADING, lesson_proposals_section, parse_technical_summary
from headless_pr_workflow.lessons_check import NOT_CHECKED_EPIC, check_lessons
from tests.test_post_mortem import REPO, Gh, feature_gh
from tests.test_verify_closure_command_post_mortem import PROPOSAL as LESSON, SUMMARY_TIME, _summary_body

NO_BUG = "| #1 | type:story | none | 0 | 0 | 0 | 0 | 0 |"
PROPOSAL = "#### A lesson\n\nTags: workflow\n\n##### Lesson\n\nDo it."


def draft(section, facts="| #1 | type:story |"):
    return f"### Post-mortem facts\n{facts}\n\n### Lesson proposals\n{section}\n\n### Checks\n| x | PASS |\n"


def clean_feature():
    """Feature #100 with one clean story #1 and no bug."""
    gh = feature_gh()
    del gh.issues[2]
    gh.search_items["Feature%20group"] = [i for i in gh.search_items["Feature%20group"] if i["number"] != 2]
    return gh


def deviating_feature():
    """Feature #100 with story #1 (review blocker) and bug #2 without a merged PR."""
    gh = feature_gh()
    gh.reviews[10] = [{"id": 5, "user": {"login": "human"}, "submitted_at": "2026-01-01T02:00:00Z", "state": "CHANGES_REQUESTED"}]
    return gh


def run(gh, section, issue=100, **kw):
    return check_lessons(REPO, issue, draft(section, **kw), fetch=gh)


@pytest.mark.parametrize("section", ["none", "none — read #1: no cause found", "none — read #3: a reason"])
def test_bug_child_must_be_named_by_a_reason_line(section):
    code, lines = run(feature_gh(), section)
    assert code == 1
    assert lines[0] == "lessons: #2 not named — type:bug"
    assert lines[-1] == "lessons: write a proposal, or none — read #2: <reason>"


def test_bare_none_refused_for_a_deviation():
    gh = deviating_feature()
    code, lines = run(gh, "none")
    assert code == 1
    assert "lessons: #1 not named — review blocker" in lines
    assert "lessons: #2 not named — type:bug" in lines
    assert lines[-1] == "lessons: write a proposal, or none — read #1, #2: <reason>"


def test_reason_line_missing_one_child_names_only_that_child():
    gh = deviating_feature()
    code, lines = run(gh, "none — read #1: the finding was fixed in the PR")
    assert code == 1 and lines[0] == "lessons: #2 not named — type:bug" and len(lines) == 2


@pytest.mark.parametrize("section", ["none — read #2:", "none — read #2: ", "none — read: because"])
def test_empty_reason_names_every_child(section):
    code, lines = run(feature_gh(), section)
    assert code == 1 and lines[0] == "lessons: #2 not named — type:bug"


@pytest.mark.parametrize("section", [PROPOSAL, "none — read #2: a typo in the issue, no workflow cause", "none — read #1, #2: ok"])
def test_a_proposal_or_a_complete_reason_line_is_accepted(section):
    assert run(feature_gh(), section) == (0, ["lessons: ok"])


def test_bare_none_is_accepted_without_a_bug_or_deviation():
    assert run(clean_feature(), "none") == (0, ["lessons: ok"])


def test_a_pasted_facts_table_is_ignored():
    pasted = "| #2 | type:bug | none |\n| #1 | type:story | review blocker |"
    assert run(clean_feature(), "none", facts=pasted) == (0, ["lessons: ok"])
    code, lines = run(feature_gh(), "none", facts=NO_BUG)
    assert code == 1 and lines[0] == "lessons: #2 not named — type:bug"


def test_epic_target_is_not_checked_and_reads_no_closure():
    gh = Gh()
    gh.add_issue(200, label="type:epic")
    assert check_lessons(REPO, 200, "no section at all", fetch=gh) == (0, [NOT_CHECKED_EPIC])
    assert [c[-1] for c in gh.calls] == [f"repos/{REPO}/issues/200"]


def test_a_draft_without_the_section_is_unreadable():
    with pytest.raises(Exception, match="Lesson proposals"):
        check_lessons(REPO, 100, "### Checks\n", fetch=feature_gh())


def test_the_check_makes_get_reads_only():
    gh = deviating_feature()
    run(gh, "none")
    assert gh.calls and all(c[0] == "api" for c in gh.calls)


def test_a_reason_line_is_no_proposal_in_the_parsed_summary():
    body = _summary_body("type:feature")
    assert parse_technical_summary(body, SUMMARY_TIME, "s").lesson_proposals == 1
    reason = body.replace(lesson_proposals_section((LESSON,)), f"{LESSON_PROPOSALS_HEADING}\nnone — read #2: no cause")
    assert "none — read #2" in reason
    assert parse_technical_summary(reason, SUMMARY_TIME, "s").lesson_proposals == 0


def run_cli(monkeypatch, capsys, gh, path, *extra):
    import headless_pr_workflow.lessons_check as lc

    real = lc.check_lessons
    monkeypatch.setattr(cli, "gh_json", gh)
    monkeypatch.setattr(cli, "check_lessons", lambda *a, **k: real(*a, fetch=gh, **k))
    code = cli.main(["post-mortem", "lessons", "--issue", "100", "--repo", REPO, *(["--summary", str(path)] if path else []), *extra])
    out = capsys.readouterr()
    return code, out.out, out.err


def test_cli_exit_codes(monkeypatch, capsys, tmp_path):
    path = tmp_path / "draft.md"
    path.write_text(draft("none"), encoding="utf-8")
    code, out, err = run_cli(monkeypatch, capsys, feature_gh(), path)
    assert code == 1 and err == "" and out.splitlines()[0] == "lessons: #2 not named — type:bug"
    path.write_text(draft("none — read #2: a reason"), encoding="utf-8")
    assert run_cli(monkeypatch, capsys, feature_gh(), path) == (0, "lessons: ok\n", "")


@pytest.mark.parametrize("case", ["no-summary", "missing-file", "no-section", "not-a-closure"])
def test_cli_exit_2_with_a_one_line_reason(monkeypatch, capsys, tmp_path, case):
    path = tmp_path / "draft.md"
    path.write_text("### Checks\n" if case == "no-section" else draft("none"), encoding="utf-8")
    gh = feature_gh()
    if case == "not-a-closure":
        gh.add_issue(100, label="type:story")
    arg = None if case == "no-summary" else (tmp_path / "gone.md" if case == "missing-file" else path)
    code, out, err = run_cli(monkeypatch, capsys, gh, arg)
    assert code == 2 and out == "" and len(err.strip().splitlines()) == 1 and err.startswith("post-mortem:")
