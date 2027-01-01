"""The catch-all age block: ``hpw dispatcher catch-all-age`` (issue #1013, Feature #912, F16.1 and F16.2)."""

# A fake gateway (the one of test_dispatcher_facts_block.py) with the standing catch-all Epic and Feature;
# "now" is 2026-12-21T12:00:00Z. It also holds the working-title case of ``refinement.waits_for_spec`` (AC 4).

from __future__ import annotations

import json

import pytest
from pathlib import Path

from headless_pr_workflow.catch_all import CATCH_ALL_EPIC, CATCH_ALL_FEATURE
from headless_pr_workflow.dispatcher import catch_all_age, cli, placement_step
from headless_pr_workflow.dispatcher.facts import read_facts
from tests.test_dispatcher_facts_block import PO, FakeGateway, summary

H = "[CATCH-ALL AGE]"
ROOT = Path(__file__).resolve().parent.parent
NOW = "2026-12-21T12:00:00Z"
BODY = f"Parent epic: #{CATCH_ALL_EPIC} Epic: x\nFeature group: #{CATCH_ALL_FEATURE} Feature: y\n\n## Goal\n\nx\n"
BLOCKER = "## Blocked Declaration\nType: decision\nQuestion: x"
SORT = "\n### Catch-all sort\n\nHome: #1\n"


@pytest.fixture(autouse=True)
def _po(monkeypatch):
    monkeypatch.setenv("DECISION_BLOCKER_PO_LOGIN", PO)
    monkeypatch.delenv("GH_TOKEN", raising=False)


@pytest.fixture
def gw():
    g = FakeGateway()
    g.add_issue(CATCH_ALL_EPIC, ["type:epic"], "")
    return g


def add(gw, number, created, *, body=BODY, title=None):
    return gw.add_issue(number, ["type:task"], body, title=title or f"Title {number}", created_at=created,
                        html_url=f"https://x/issues/{number}")  # fmt: skip


def say(gw, number, at, body, login=PO):
    gw.comments.setdefault(number, []).append({
        "user": {"login": login, "type": "User"}, "author_association": "NONE", "body": body,
        "created_at": at, "html_url": f"https://x/{number}#{at}"})  # fmt: skip


def unanswered(gw, number, at, created="2026-12-01T00:00:00Z"):
    add(gw, number, created, body=BODY + SORT)
    say(gw, number, at, BLOCKER)


def waiting(gw, number, blocked, unblocked, refined, *, step='run `/spec 418` in Claude Code or Codex; then it resumes.',
            check="fail: spec_record", body=BODY + SORT):
    add(gw, number, "2026-12-01T00:00:00Z", body=body)
    say(gw, number, blocked, BLOCKER)
    say(gw, number, unblocked, "/unblock")
    say(gw, number, refined, f"{summary(check)}\nNext action: {step}")


def block(gw, capsys, *args):
    now = catch_all_age.datetime.fromisoformat(NOW.replace("Z", "+00:00"))
    real = catch_all_age.run
    catch_all_age.run = lambda g, r: real(g, r, now=now)
    try:
        rc = cli.main(["catch-all-age", "--repo", "o/r", *args], gateway_factory=lambda repo: gw)
    finally:
        catch_all_age.run = real
    out, _ = capsys.readouterr()
    assert not any(c.startswith("WRITE") for c in gw.calls)
    return rc, out.splitlines()


def three_kinds(gw):
    add(gw, 950, "2026-12-18T08:00:00Z")  # unsorted 3d
    unanswered(gw, 823, "2026-12-14T10:00:00Z")  # 7d
    waiting(gw, 738, "2026-12-04T00:00:00Z", "2026-12-05T09:12:00Z", "2026-12-05T10:00:00Z")  # 16d


def test_the_block_lists_each_kind_oldest_first_and_leaves_younger_items_out(gw, capsys):
    three_kinds(gw)
    add(gw, 960, "2026-12-19T13:00:00Z")  # unsorted, 47h
    unanswered(gw, 961, "2026-12-16T13:00:00Z")  # 4d 23h
    waiting(gw, 962, "2026-12-14T00:00:00Z", "2026-12-16T13:00:00Z", "2026-12-16T14:00:00Z")
    rc, lines = block(gw, capsys)
    assert rc == 0 and lines == [
        f"{H} 3 catch-all issues wait too long, oldest first:",
        f"{H} #738 waits-for-spec 16d since 2026-12-05T09:12:00Z: /spec 418 not merged — Title 738",
        f"{H} #823 unanswered 7d since 2026-12-14T10:00:00Z: https://x/823#2026-12-14T10:00:00Z — Title 823",
        f"{H} #950 unsorted 3d since 2026-12-18T08:00:00Z: no sort entry — Title 950",
    ]  # fmt: skip


def test_one_item_uses_the_singular_header_and_ties_go_by_issue_number(gw, capsys):
    add(gw, 951, "2026-12-10T00:00:00Z")
    _, lines = block(gw, capsys)
    assert lines[0] == f"{H} 1 catch-all issue waits too long, oldest first:" and len(lines) == 2
    add(gw, 940, "2026-12-10T00:00:00Z")
    _, lines = block(gw, capsys)
    assert [line.split()[2] for line in lines[1:]] == ["#940", "#951"]


def test_with_no_item_it_prints_none(gw, capsys):
    add(gw, 960, "2026-12-20T00:00:00Z")
    assert block(gw, capsys) == (0, [f"{H} none"])


def test_json_shape_follows_the_block_order(gw, capsys):
    three_kinds(gw)
    rc, lines = block(gw, capsys, "--json", "--dry-run")
    data = json.loads(lines[0])
    assert rc == 0 and len(lines) == 1 and data["operation"] == "catch-all-age" and data["result"] == "listed"
    assert [(i["issue"], i["kind"], i["days"], i["url"]) for i in data["items"]] == [
        (738, "waits-for-spec", 16, "https://x/issues/738"), (823, "unanswered", 7, "https://x/issues/823"),
        (950, "unsorted", 3, "https://x/issues/950")]  # fmt: skip
    assert set(data["items"][0]) == {"issue", "kind", "since", "days", "url", "title"} and "error" not in data


def test_an_issue_whose_facts_are_unreadable_is_named_in_json_not_taken_for_resolved(gw, capsys):
    three_kinds(gw)
    gw.fail.add("comments 823")
    rc, lines = block(gw, capsys, "--json")
    data = json.loads(lines[0])
    assert rc == 0 and data["result"] == "listed" and data["unreadable"] == [823]
    assert [i["issue"] for i in data["items"]] == [738, 950]


def test_json_names_no_unreadable_issue_when_every_read_works(gw, capsys):
    three_kinds(gw)
    _, lines = block(gw, capsys, "--json")
    assert json.loads(lines[0])["unreadable"] == []


def test_each_issue_is_at_most_one_kind(gw, capsys):
    unanswered(gw, 823, "2026-12-14T10:00:00Z")
    waiting(gw, 738, "2026-12-04T00:00:00Z", "2026-12-05T09:12:00Z", "2026-12-05T10:00:00Z")
    _, lines = block(gw, capsys, "--json")
    assert [(i["issue"], i["kind"]) for i in json.loads(lines[0])["items"]] == [(738, "waits-for-spec"), (823, "unanswered")]


@pytest.mark.parametrize("end", ["merged", "passes", "closed", "leaves-feature"])
def test_a_wait_ends_when_the_spec_merges_a_refinement_passes_the_issue_closes_or_leaves(gw, capsys, end):
    waiting(gw, 738, "2026-12-04T00:00:00Z", "2026-12-05T09:12:00Z", "2026-12-05T10:00:00Z",
            step="reply `review and merge the spec PR` on #640 on GitHub; then it resumes.")
    gw.spec_prs[640] = None
    assert block(gw, capsys)[1][1].startswith(f"{H} #738 waits-for-spec")
    if end == "merged":
        gw.spec_prs[640] = "2026-12-10T00:00:00Z"
    elif end == "passes":
        say(gw, 738, "2026-12-11T00:00:00Z", summary("pass"))
    elif end == "closed":
        gw.issues = [i for i in gw.issues if i["number"] != 738]
    else:
        gw.issues[-1]["body"] = BODY.replace(f"#{CATCH_ALL_FEATURE}", "#999")
    assert block(gw, capsys) == (0, [f"{H} none"])


def test_a_refinement_before_the_unblock_is_not_a_wait_on_a_spec(gw, capsys):
    waiting(gw, 738, "2026-12-04T00:00:00Z", "2026-12-10T00:00:00Z", "2026-12-05T10:00:00Z")
    assert block(gw, capsys) == (0, [f"{H} none"])


def test_a_read_failure_prints_unreadable_and_exits_zero(gw, capsys):
    three_kinds(gw)
    gw.fail.add("issues")
    rc, lines = block(gw, capsys)
    assert rc == 0 and len(lines) == 1 and lines[0].startswith(f"{H} unreadable: ") and "HTTP 500" in lines[0]
    rc, lines = block(gw, capsys, "--json")
    data = json.loads(lines[0])
    assert rc == 0 and data["result"] == "unreadable" and data["items"] == [] and "HTTP 500" in data["error"]


def test_an_unreadable_spec_is_not_listed_as_waiting(gw, capsys):
    waiting(gw, 738, "2026-12-04T00:00:00Z", "2026-12-05T09:12:00Z", "2026-12-05T10:00:00Z",
            step="reply `review and merge the spec PR` on #641 on GitHub; then it resumes.")
    gw.fail.add("pr 641")
    assert block(gw, capsys) == (0, [f"{H} none"])


def test_an_issue_whose_comments_are_unreadable_is_not_listed(gw, capsys):
    add(gw, 950, "2026-12-01T00:00:00Z")
    gw.fail.add("comments 950")
    assert block(gw, capsys) == (0, [f"{H} none"])


def test_a_working_title_spec_step_is_read_as_not_merged_with_no_epic_or_pr(gw, capsys):
    waiting(gw, 738, "2026-12-04T00:00:00Z", "2026-12-05T09:12:00Z", "2026-12-05T10:00:00Z",
            step='run `/spec "Standing catch-all"` in Claude Code or Codex; then it resumes.')
    facts = read_facts(gw, "o/r", epic=CATCH_ALL_EPIC).fields["issues"]
    assert facts[0]["refinement"]["waits_for_spec"] == {"epic": None, "pr": None, "state": "not-merged", "merged_at": None,
                                                         "spec_epic": None}
    assert block(gw, capsys)[1][1] == f"{H} #738 waits-for-spec 16d since 2026-12-05T09:12:00Z: /spec not merged — Title 738"


def test_the_rule_only_reads(gw, capsys):
    three_kinds(gw)
    block(gw, capsys)
    assert not any(c.startswith("WRITE") for c in gw.calls)


# ── the placement step (#1171, AC 4) ─────────────────────────────────────────


@pytest.fixture
def steps(monkeypatch):
    calls: list[dict] = []
    monkeypatch.setattr(placement_step, "run", lambda g, repo, **kw: calls.append({"repo": repo, **kw}))
    monkeypatch.setattr(catch_all_age, "queue", lambda *a, **kw: None)
    return calls


def test_queue_runs_the_placement_step_also_when_the_age_list_is_empty(gw, capsys, steps):
    add(gw, 960, "2026-12-20T00:00:00Z")
    assert block(gw, capsys, "--queue") == (0, [f"{H} none"])
    assert steps == [{"repo": "o/r", "dry_run": False}]


def test_a_run_without_queue_runs_no_placement_step(gw, capsys, steps):
    three_kinds(gw)
    block(gw, capsys)
    block(gw, capsys, "--json")
    assert steps == []


def test_dry_run_reaches_the_placement_step(gw, capsys, steps):
    block(gw, capsys, "--queue", "--dry-run")
    assert steps == [{"repo": "o/r", "dry_run": True}]


def test_a_failing_placement_step_leaves_exit_zero_and_the_age_block(gw, capsys, monkeypatch):
    three_kinds(gw)
    monkeypatch.setattr(catch_all_age, "queue", lambda *a, **kw: None)

    def boom(*a, **kw):
        raise RuntimeError("step broke")

    monkeypatch.setattr(placement_step, "run", boom)
    now = catch_all_age.datetime.fromisoformat(NOW.replace("Z", "+00:00"))
    real = catch_all_age.run
    monkeypatch.setattr(catch_all_age, "run", lambda g, r: real(g, r, now=now))
    rc = cli.main(["catch-all-age", "--repo", "o/r", "--queue"], gateway_factory=lambda repo: gw)
    out, err = capsys.readouterr()
    assert rc == 0 and out.splitlines()[0].startswith(f"{H} 3 catch-all issues wait too long")
    assert "[PLACEMENT] Error: step broke" in err


def test_the_placement_step_changes_no_counted_dispatcher_shell_file():
    step = (ROOT / "scripts" / "dispatcher-workflow-step.sh").read_text(encoding="utf-8")
    assert "dispatcher catch-all-age --queue" in step and "placement" not in step
