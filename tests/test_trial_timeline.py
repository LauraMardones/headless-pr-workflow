"""`hpw trial timeline` with recorded GitHub payloads (issue #814); no network."""

from __future__ import annotations

import json
import re

import pytest

from headless_pr_workflow import trial_timeline as tt
from headless_pr_workflow.codex_review_bookkeeping import MARKER_PREFIX

REPO = "o/r"
STORY, PR, HEAD = 50, 51, "a" * 40
RUN = "https://github.com/o/r/actions/runs/700"
BOT = {"login": "hpw-automation[bot]", "type": "Bot"}
PO = {"login": "po", "type": "User"}
CODEX = {"login": "chatgpt-codex-connector[bot]", "type": "Bot"}
CLEAN = f"Codex Review: Didn't find any major issues.\n\n**Reviewed commit:** `{HEAD[:10]}`"


def at(minute: int, second: int = 0) -> str:
    return f"2026-12-01T10:{minute:02d}:{second:02d}Z"


def comment(actor, minute, body, **extra):
    return {"event": "commented", "actor": actor, "created_at": at(minute), "body": body, "html_url": f"https://x/c{minute}", **extra}


def marked(run=RUN):
    return f"summary\n{MARKER_PREFIX} action=move-in-merge head={HEAD} -->\nRun: {run}\n"


def _created_in(run, low, high):
    """GitHub's `created=<low>..<high>` filter: a bare date covers its whole UTC day."""
    stamp = run.get("created_at") or run.get("run_started_at")
    if not stamp:
        return True
    low = low if "T" in low else f"{low}T00:00:00Z"
    high = high if "T" in high else f"{high}T23:59:59Z"
    return low <= stamp <= high


class Pages(list):
    """The pages one paged endpoint returns, first page first."""


class Fake:
    """Routes `gh` reads by endpoint and fails on anything that is not a read."""

    def __init__(self, **over):
        self.calls: list[list[str]] = []
        self.logs: dict[str, str] = {"700": f"x\t{at(30, 5)} [THREAD RESOLVED] thread=T1 pr={PR} head={HEAD} run={RUN}\n",
                                     "900": f"x [SESSION] /implement #{STORY} on sonnet: success, 3 turns, 5 s, apiKeySource none, y\n"}
        self.fail: set[str] = set()
        self.data = {
            f"issues/{STORY}/timeline": [
                comment(BOT, 0, "Next action: Ready for implementation"),
                {"event": "labeled", "actor": PO, "created_at": at(1), "label": {"name": "x"}},
                {"event": "cross-referenced", "created_at": at(2), "source": {"issue": {"number": PR, "pull_request": {"url": "u"}}}},
                comment(PO, 5, "hand typed"),
            ],
            f"pulls/{PR}": {"number": PR, "merged_at": at(40), "created_at": at(3), "body": f"Closes #{STORY}", "user": BOT,
                           "html_url": "https://x/pr", "head": {"sha": HEAD}, "base": {"ref": "main"}},
            f"issues/{PR}/timeline": [
                comment(PO, 10, marked()),
                comment(PO, 11, marked("https://github.com/o/r/actions/runs/701")),
                comment(PO, 12, marked("https://github.com/o/r/actions/runs/702")),
                comment(PO, 13, f"{MARKER_PREFIX} action=x head=y -->"),
                comment(None, 14, "who"),
                comment(CODEX, 15, CLEAN),
                {"event": "merged", "actor": PO, "created_at": at(40)},
                {"event": "head_ref_deleted", "actor": BOT, "created_at": at(50)},
                comment(PO, 55, "after the end"),
            ],
            f"pulls/{PR}/reviews": [],
            "graphql": {"data": {"repository": {"pullRequest": {"reviewThreads": {"nodes": [
                {"id": "T1", "isResolved": True, "resolvedBy": PO},
                {"id": "T2", "isResolved": True, "resolvedBy": PO},
                {"id": "T3", "isResolved": False, "resolvedBy": None}]}}}}},
            "issues/160/comments": [{"body": f"<!-- hpw:dispatcher action=trial-start trial=nft-1 seq=2 story={STORY} round=first run=900 -->\nResult: eligible",
                                     "created_at": at(0, 30), "html_url": "https://x/rec"}],
            "actions/runs/700": self.run(700, "codex-review-bookkeeping.yml", at(8), at(35)),
            "actions/runs/701": self.run(701, "dispatcher.yml", at(8), at(35)),
            "actions/runs/702": self.run(702, "codex-review-bookkeeping.yml", at(20), at(21)),
            "workflows/codex-review-bookkeeping.yml/runs": {"workflow_runs": [{"id": 700}]},
            "workflows/dispatcher.yml/runs": {"workflow_runs": [
                {"html_url": "https://x/merge", "run_started_at": at(39), "updated_at": at(41)},
                {"html_url": "https://x/clean", "run_started_at": at(49), "updated_at": at(52)}]},
            "branches/main/protection/required_status_checks": {"checks": [{"context": "pytest"}]},
            f"commits/{HEAD}/check-runs": {"check_runs": [{"name": "pytest", "conclusion": "success"}]},
            f"commits/{HEAD}/status": {"statuses": []},
            f"issues/{STORY}":{"labels": [{"name": "type:story"}, {"name": "executor:claude-code-sonnet"}]},
        }
        self.data.update(over)

    @staticmethod
    def run(number, path, start, end, repo=REPO):
        return {"id": number, "path": f".github/workflows/{path}", "run_started_at": start, "updated_at": end,
                "html_url": f"https://github.com/o/r/actions/runs/{number}", "repository": {"full_name": repo}}

    def gh(self, args):
        self.calls.append(args)
        assert "--method" not in args and "-X" not in args, args
        if "graphql" in args:
            assert not any("mutation" in a for a in args)
            value = self.data["graphql"]
            if isinstance(value, Pages):
                after = next((a.split("=", 1)[1] for a in args if a.startswith("after=")), "c0")
                return value[int(after[1:])]
            return value
        endpoint = next(a for a in args if a.startswith("repos/")).split("repos/o/r/", 1)[1]
        if any(endpoint.split("?")[0].endswith(f) for f in self.fail):
            raise RuntimeError("boom")
        key = endpoint.split("?")[0]
        matches = [k for k in self.data if key == k or key.endswith("/" + k)]
        value = self.data[max(matches, key=len)]
        created = re.search(r"[?&]created=([^&]+)\.\.([^&]+)", endpoint)
        if created and isinstance(value, dict) and "workflow_runs" in value:
            value = {**value, "workflow_runs": [r for r in value["workflow_runs"] if _created_in(r, *created.groups())]}
        if "--slurp" in args:
            assert "--paginate" in args, args
            return list(value) if isinstance(value, Pages) else [value]
        assert not isinstance(value, Pages), f"paged endpoint read as one page: {args}"
        return value

    def text(self, args):
        assert args[:2] == ["run", "view"] and "--log" in args
        if args[2] in self.fail:
            raise RuntimeError("expired")
        if "--attempt" in args:
            return self.logs.get(f"{args[2]}#{args[args.index('--attempt') + 1]}", "")
        return self.logs[args[2]]


def build(fake=None):
    fake = fake or Fake()
    return fake, tt.build_timeline(STORY, repo=REPO, gh=fake.gh, gh_text=fake.text)


def by_basis(report):
    return {(a["kind"], a["actor"], a["time"]): (a["classification"], a["basis"]) for a in report["actions"]}


def test_each_classification_and_the_time_order():
    _, report = build()
    got = by_basis(report)
    assert got[("commented", "hpw-automation[bot]", at(0))] == ("automatic", "app bot")
    assert got[("commented", "po", at(5))] == ("PO action", "no job evidence")
    assert got[("commented", "po", at(10))][0] == "automatic" and RUN in got[("commented", "po", at(10))][1]
    assert got[("commented", "po", at(11))] == ("PO action", "bookkeeping marker whose run could not be verified")  # other workflow
    assert got[("commented", "po", at(12))][0] == "PO action"  # time outside the run window
    assert got[("commented", "po", at(13))] == ("PO action", "bookkeeping marker without a Run line")
    assert got[("commented", "unknown", at(14))] == ("PO action", "actor unreadable")
    assert got[("review thread resolved T1", "po", at(30, 5))] == ("automatic", f"thread resolution logged in run {RUN}")
    assert got[("review thread resolved T2", "po", "unknown")] == ("PO action", "no job evidence")
    times = [a["time"] for a in report["actions"] if a["time"] != "unknown"]
    assert times == sorted(times)
    assert report["actions"][-1]["time"] == "unknown"


def test_bounds_ready_point_to_branch_deletion():
    _, report = build()
    kinds = [(a["kind"], a["time"]) for a in report["actions"]]
    assert ("commented", at(55)) not in kinds
    assert ("head_ref_deleted", at(50)) in kinds and ("PR opened", at(3)) in kinds
    assert report["ready_point"]["time"] == at(0)
    assert report["trial_period"] == {"start": at(0, 30), "end": at(50), "trial_id": "nft-1", "sequence": 2, "result": "eligible"}


def test_a_story_without_a_ready_point_says_so():
    fake = Fake()
    fake.data[f"issues/{STORY}/timeline"] = fake.data[f"issues/{STORY}/timeline"][1:]
    _, report = build(fake)
    assert report["ready_point"]["found"] is False and "first event" in report["ready_point"]["cause"]


def test_evidence_sections():
    _, report = build()
    assert report["merged_head"]["sha"] == HEAD
    assert report["independent_review"]["reviewer"] == CODEX["login"]
    assert report["required_checks"]["checks"] == [{"name": "pytest", "result": "success"}]
    assert report["session_start"]["run"].endswith("/runs/900") and "apiKeySource none" in report["session_start"]["line"]
    assert report["merge_run"]["run"] == "https://x/merge" and report["cleanup_run"]["run"] == "https://x/clean"
    assert report["trial_record"]["sequence"] == 2
    assert report["po_action_count"] == sum(a["classification"] == "PO action" for a in report["actions"])


def _timeline_with(fake, *items):
    fake.data[f"issues/{PR}/timeline"] = [*items, {"event": "head_ref_deleted", "actor": BOT, "created_at": at(50)}]
    return build(fake)[1]["independent_review"]


def test_independent_review_recognizes_the_documented_paths():
    review = _timeline_with(Fake(), comment(CODEX, 15, CLEAN))
    assert review["found"] and review["state"] == "clean Codex comment"
    # a commit after the clean comment makes it stale
    assert not _timeline_with(Fake(), comment(CODEX, 15, CLEAN), {"event": "committed", "sha": "b" * 40})["found"]
    # a clean comment naming another commit is not evidence for this head
    assert not _timeline_with(Fake(), comment(CODEX, 15, CLEAN.replace(HEAD[:10], "c" * 10)))["found"]
    # a user-typed clean comment is not Codex
    assert not _timeline_with(Fake(), comment(PO, 15, CLEAN))["found"]
    fake = Fake()
    body = f"solo-maintainer override accepted\nNo blockers remain for {HEAD}\napproval to rely on for the current head SHA\nReviewer provider: codex\n"
    fake.data[f"pulls/{PR}/reviews"] = [{"id": 2, "user": PO, "state": "COMMENTED", "commit_id": HEAD, "body": body,
                                          "submitted_at": at(21), "html_url": "https://x/sep"}]
    review = _timeline_with(fake)
    assert review["found"] and review["reviewer"] == "po" and review["state"] == "COMMENTED"
    # the same provider as the story's implementer is not independent (docs/MERGE-POLICY.md path 2)
    fake.data[f"issues/{STORY}"] = {"labels": [{"name": "type:story"}, {"name": "executor:codex"}]}
    assert not _timeline_with(fake)["found"]
    fake.data[f"issues/{STORY}"] = {"labels": [{"name": "type:story"}, {"name": "executor:claude-code-sonnet"}]}
    assert _timeline_with(fake)["found"]
    fake.data[f"pulls/{PR}/reviews"][0]["body"] = "looks fine"
    assert not _timeline_with(fake)["found"]
    # path 2 from the PR author's own account (solo maintainer) counts; independence is the provider, not the account
    fake = Fake()
    fake.data[f"pulls/{PR}"] = {**fake.data[f"pulls/{PR}"], "user": PO}
    fake.data[f"pulls/{PR}/reviews"] = [{"id": 3, "user": PO, "state": "COMMENTED", "commit_id": HEAD, "body": body,
                                          "submitted_at": at(21), "html_url": "https://x/sep"}]
    review = _timeline_with(fake)
    assert review["found"] and review["reviewer"] == "po" and review["state"] == "COMMENTED"
    # a formal approval still needs an account other than the PR author
    fake.data[f"pulls/{PR}/reviews"] = [{"id": 4, "user": PO, "state": "APPROVED", "commit_id": HEAD, "body": "",
                                          "submitted_at": at(22), "html_url": "https://x/self"}]
    assert not _timeline_with(fake)["found"]
    fake.data[f"pulls/{PR}/reviews"][0]["user"] = {"login": "other", "type": "User"}
    assert _timeline_with(fake)["found"]


def test_a_clean_codex_comment_superseded_by_newer_codex_findings_is_not_evidence():
    findings = {"user": CODEX, "state": "COMMENTED", "commit_id": HEAD, "body": f"findings\n**Reviewed commit:** `{HEAD[:10]}`",
                "html_url": "https://x/findings"}
    # a later Codex findings review in the PR timeline supersedes the clean comment (docs/MERGE-POLICY.md path 1)
    later = {"event": "reviewed", "id": 5, "submitted_at": at(20), **findings}
    assert not _timeline_with(Fake(), comment(CODEX, 15, CLEAN), later)["found"]
    # the same when the review appears only in the reviews list: it is placed by its submission time
    fake = Fake()
    fake.data[f"pulls/{PR}/reviews"] = [{"id": 6, "submitted_at": at(20), **findings}]
    assert not _timeline_with(fake, comment(CODEX, 15, CLEAN))["found"]
    # a newer Codex findings comment also supersedes it
    assert not _timeline_with(Fake(), comment(CODEX, 15, CLEAN), comment(CODEX, 20, "Codex found problems"))["found"]
    # Codex findings before the clean comment do not
    fake = Fake()
    fake.data[f"pulls/{PR}/reviews"] = [{"id": 7, "submitted_at": at(10), **findings}]
    review = _timeline_with(fake, comment(CODEX, 15, CLEAN))
    assert review["found"] and review["url"] == "https://x/c15"
    # a Codex review counts only for a Claude-implemented story (path 1)
    fake = Fake()
    fake.data[f"issues/{STORY}"] = {"labels": [{"name": "type:story"}, {"name": "executor:codex"}]}
    assert not _timeline_with(fake, comment(CODEX, 15, CLEAN))["found"]


def test_evidence_that_cannot_be_found_reads_not_found_with_the_cause():
    fake = Fake()
    fake.fail |= {"900"}
    fake.data[f"issues/{PR}/timeline"] = [e for e in fake.data[f"issues/{PR}/timeline"] if e.get("actor") != CODEX]
    fake.data["workflows/dispatcher.yml/runs"] = {"workflow_runs": []}
    fake.data["issues/160/comments"] = []
    _, report = build(fake)
    assert report["session_start"]["found"] is False and "trial-start" in report["session_start"]["cause"]
    assert report["independent_review"]["found"] is False
    assert report["merge_run"]["found"] is False and report["cleanup_run"]["found"] is False
    fake.data["issues/160/comments"] = [{"body": f"<!-- hpw:dispatcher action=trial-start trial=t seq=1 story={STORY} round=first run=900 -->",
                                         "created_at": at(0)}]
    _, report = build(fake)
    assert report["session_start"]["cause"].startswith("the log of run") and report["trial_record"]["result"] == "unknown"
    fake.logs["900"] = "nothing"
    fake.fail.clear()
    assert "no `[SESSION]" in build(fake)[1]["session_start"]["cause"]
    fake.logs["900"] = ("[SESSION] /implement #999 on sonnet: success, 3 turns, 5 s, apiKeySource none, y\n"
                        f"[SESSION] /implement #{STORY} on sonnet: success, 3 turns, 5 s, apiKeySource env, y\n")
    assert build(fake)[1]["session_start"]["found"] is False


def test_every_page_of_a_list_read_is_searched_before_evidence_reads_not_found():
    fake = Fake()
    later = [{"html_url": f"https://x/later{i}", "run_started_at": at(55, i % 60), "updated_at": at(56)} for i in range(100)]
    fake.data["workflows/dispatcher.yml/runs"] = Pages([{"total_count": 102, "workflow_runs": later},
                                                        fake.data["workflows/dispatcher.yml/runs"]])
    fake.data["workflows/codex-review-bookkeeping.yml/runs"] = Pages([{"workflow_runs": [{"id": 9}]}, {"workflow_runs": [{"id": 700}]}])
    fake.logs["9"] = ""
    others = [{"name": f"other{i}", "conclusion": "success"} for i in range(100)]
    fake.data[f"commits/{HEAD}/check-runs"] = Pages([{"check_runs": others}, {"check_runs": [{"name": "pytest", "conclusion": "success"}]}])
    first = fake.data["graphql"]["data"]["repository"]["pullRequest"]["reviewThreads"]["nodes"]
    fake.data["graphql"] = Pages([
        {"data": {"repository": {"pullRequest": {"reviewThreads": {"nodes": [{"id": f"X{i}", "isResolved": False} for i in range(100)],
                                                                   "pageInfo": {"hasNextPage": True, "endCursor": "c1"}}}}}},
        {"data": {"repository": {"pullRequest": {"reviewThreads": {"nodes": first, "pageInfo": {"hasNextPage": False, "endCursor": "c1"}}}}}},
    ])
    _, report = build(fake)
    assert report["merge_run"]["run"] == "https://x/merge" and report["cleanup_run"]["run"] == "https://x/clean"
    assert report["required_checks"]["checks"] == [{"name": "pytest", "result": "success"}]
    assert by_basis(report)[("review thread resolved T1", "po", at(30, 5))] == ("automatic", f"thread resolution logged in run {RUN}")


def test_a_dispatcher_run_that_crosses_midnight_utc_holds_the_merge_and_cleanup():
    fake = Fake()
    merged, deleted = "2026-12-02T00:05:00Z", "2026-12-02T00:10:00Z"
    fake.data[f"pulls/{PR}"] = {**fake.data[f"pulls/{PR}"], "merged_at": merged}
    fake.data[f"issues/{PR}/timeline"] = [
        {"event": "merged", "actor": PO, "created_at": merged},
        {"event": "head_ref_deleted", "actor": BOT, "created_at": deleted},
    ]
    fake.data["workflows/dispatcher.yml/runs"] = {"workflow_runs": [
        {"html_url": "https://x/night", "created_at": "2026-12-01T23:55:00Z",
         "run_started_at": "2026-12-01T23:55:00Z", "updated_at": "2026-12-02T00:15:00Z"}]}
    _, report = build(fake)
    assert report["merge_run"]["run"] == "https://x/night"
    assert report["cleanup_run"]["run"] == "https://x/night"


def test_a_re_run_keeps_its_first_attempt_as_evidence():
    fake = Fake()
    # re-run: run_started_at moves to attempt 2, after the comment (at 10) and the logged resolution (at 30:05)
    fake.data["actions/runs/700"] = {**fake.data["actions/runs/700"], "created_at": at(8), "run_started_at": at(33), "run_attempt": 2}
    fake.logs["700#1"], fake.logs["700#2"] = fake.logs.pop("700"), "attempt two\n"
    fake.data["workflows/dispatcher.yml/runs"] = {"workflow_runs": [
        {"html_url": "https://x/rerun", "created_at": at(38), "run_started_at": at(45), "updated_at": at(52)}]}
    _, report = build(fake)
    got = by_basis(report)
    assert got[("commented", "po", at(10))][0] == "automatic"
    assert got[("review thread resolved T1", "po", at(30, 5))] == ("automatic", f"thread resolution logged in run {RUN}")
    assert report["merge_run"]["run"] == "https://x/rerun" and report["cleanup_run"]["run"] == "https://x/rerun"


def test_a_run_of_a_workflow_whose_name_only_ends_like_bookkeeping_is_not_verified():
    fake = Fake()
    fake.data["actions/runs/700"] = {**fake.data["actions/runs/700"], "path": ".github/workflows/x-codex-review-bookkeeping.yml"}
    _, report = build(fake)
    assert by_basis(report)[("commented", "po", at(10))] == ("PO action", "bookkeeping marker whose run could not be verified")


def test_required_checks_take_the_latest_run_and_commit_statuses():
    fake = Fake()
    fake.data["branches/main/protection/required_status_checks"] = {"checks": [{"context": "pytest"}, {"context": "legacy"}]}
    fake.data[f"commits/{HEAD}/check-runs"] = {"check_runs": [
        {"name": "pytest", "conclusion": "success", "started_at": at(30)},
        {"name": "pytest", "conclusion": "failure", "started_at": at(20)}]}
    fake.data[f"commits/{HEAD}/status"] = {"statuses": [{"context": "legacy", "state": "success"}]}
    _, report = build(fake)
    assert report["required_checks"]["checks"] == [{"name": "pytest", "result": "success"}, {"name": "legacy", "result": "success"}]


def test_a_closing_keyword_with_the_repository_name_finds_the_pr():
    fake = Fake()
    fake.data[f"pulls/{PR}"] = {**fake.data[f"pulls/{PR}"], "body": f"Closes {REPO}#{STORY}"}
    assert build(fake)[1]["pr"] == PR


def test_an_unreadable_run_log_leaves_a_thread_resolution_a_po_action():
    fake = Fake()
    fake.fail.add("700")
    _, report = build(fake)
    assert by_basis(report)[("review thread resolved T1", "po", "unknown")] == ("PO action", "no job evidence")


def test_exit_codes(capsys):
    fake = Fake()
    assert tt.run_timeline(STORY, repo=REPO, gh=fake.gh, gh_text=fake.text, as_json=False) == 0
    assert "PO actions:" in capsys.readouterr().out

    not_story = Fake(**{f"issues/{STORY}": {"labels": []}})
    assert tt.run_timeline(STORY, repo=REPO, gh=not_story.gh, gh_text=not_story.text, as_json=True) == 1

    no_pr = Fake()
    no_pr.data[f"issues/{STORY}/timeline"] = [e for e in no_pr.data[f"issues/{STORY}/timeline"] if e["event"] != "cross-referenced"]
    assert tt.run_timeline(STORY, repo=REPO, gh=no_pr.gh, gh_text=no_pr.text, as_json=True) == 1

    broken = Fake()
    broken.fail.add(f"issues/{PR}/timeline")
    capsys.readouterr()
    assert tt.run_timeline(STORY, repo=REPO, gh=broken.gh, gh_text=broken.text, as_json=True) == 2
    assert capsys.readouterr().out == ""  # no partial timeline


def test_json_shape(capsys):
    fake = Fake()
    assert tt.run_timeline(STORY, repo=REPO, gh=fake.gh, gh_text=fake.text, as_json=True) == 0
    report = json.loads(capsys.readouterr().out)
    assert {"issue", "pr", "repo", "trial_period", "actions", "merged_head", "independent_review", "required_checks",
            "session_start", "merge_run", "cleanup_run", "po_action_count"} <= set(report)
    assert set(report["actions"][0]) == {"time", "actor", "actor_type", "kind", "url", "classification", "basis"}


def test_the_command_makes_no_github_write():
    fake, _ = build()
    assert fake.calls and all(args[0] == "api" for args in fake.calls)
    with pytest.raises(ValueError):
        tt.Reader(REPO, fake.gh, fake.text).graphql("mutation { x }")


def test_the_catalog_lists_trial_and_the_cli_routes_to_the_timeline(monkeypatch, capsys):
    from headless_pr_workflow import cli
    from headless_pr_workflow.catalog import find_command

    assert find_command("trial") is not None
    seen = {}
    monkeypatch.setattr(cli, "run_timeline", lambda issue, **kw: seen.update(issue=issue, repo=kw["repo"]) or 0)
    assert cli.main(["trial", "timeline", "--issue", "7", "--repo", "o/r"]) == 0
    assert seen == {"issue": 7, "repo": "o/r"}
    assert cli.main(["trial", "timeline"]) == 2
