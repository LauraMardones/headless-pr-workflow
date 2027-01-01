"""The placement step of ``hpw dispatcher catch-all-age --queue`` (#1171, Feature #1162): it writes what ``placement.plan`` returns.

A fake gateway holds the blockers of #1146, #1147 and #1148 (the strings of test_dispatcher_placement.py) and #538's
comments; its posts are comments by the automation account, so the verified write reads them back. "now" is an argument.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from headless_pr_workflow.catch_all import CATCH_ALL_FEATURE
from headless_pr_workflow.dispatcher import placement, placement_step
from headless_pr_workflow.dispatcher.gateway import GatewayError
from headless_pr_workflow.dispatcher.write import Settings
from tests.dispatcher_fakes import needs_tools
from tests.test_dispatcher_placement import B1146, B1147, B1148, BODY, BOT, PO, PO_USER, SORT_TITLES, T

REPO_ROOT = Path(__file__).resolve().parent.parent
MONDAY = datetime(2027, 1, 4, 6, 0, tzinfo=timezone.utc)
ENV = {"DECISION_BLOCKER_PO_LOGIN": PO}
BLOCKERS = {1146: B1146, 1147: B1147, 1148: B1148}


class Gateway:
    def __init__(self, numbers=(1146, 1147, 1148)) -> None:
        self.issues = [{"number": n, "title": SORT_TITLES[n], "state": "open", "body": BODY,
                        "html_url": f"https://github.com/o/r/issues/{n}"} for n in numbers]  # fmt: skip
        self.comments: dict[int, list[dict]] = {n: [self._comment(n, BLOCKERS[n], T[n], BOT)] for n in numbers}
        self.comments.setdefault(CATCH_ALL_FEATURE, [])
        self.fail: set[str] = set()
        self.posts: list[tuple[int, str]] = []
        self.clock = datetime(2027, 1, 4, 10, 0, tzinfo=timezone.utc)
        self._id = 5000

    def _comment(self, number, body, at, user, assoc="NONE"):
        self._id = getattr(self, "_id", 5000) + 1
        return {"id": self._id, "user": user, "author_association": assoc, "body": body, "created_at": at,
                "html_url": f"https://github.com/o/r/issues/{number}#issuecomment-{self._id}"}  # fmt: skip

    def say(self, number, body, at, user=PO_USER, assoc="OWNER"):
        comment = self._comment(number, body, at, user, assoc)
        self.comments.setdefault(number, []).append(comment)
        return comment

    def list_open_issues(self):
        if "issues" in self.fail:
            raise GatewayError("read open issues", "HTTP 500")
        return self.issues

    def list_comments(self, number):
        if f"comments {number}" in self.fail:
            raise GatewayError(f"read comments on #{number}", "HTTP 500")
        return list(self.comments.get(number, []))

    def viewer_login(self):
        return BOT["login"]

    def post_comment(self, number, body):
        if f"post {number}" in self.fail:
            raise GatewayError(f"write comment on #{number}", "HTTP 502")
        self.clock += timedelta(minutes=1)
        comment = self.say(number, body, self.clock.isoformat().replace("+00:00", "Z"), BOT, "NONE")
        self.posts.append((number, body))
        return comment


def step(gw, now=MONDAY, *, dry_run=False, registered=None, register_ok=True):
    registered = [] if registered is None else registered
    register = lambda argv: registered.append(argv) or register_ok  # noqa: E731
    return placement_step.run(gw, "o/r", dry_run=dry_run, now=now, env=ENV, settings=Settings(sleep=lambda _: None),
                              register=register)  # fmt: skip


def lists_on_538(gw):
    return [b for n, b in gw.posts if n == CATCH_ALL_FEATURE and b.startswith(f"<!-- {placement.LIST_MARKER_PREFIX} ")]


# ── AC 1: the due list ───────────────────────────────────────────────────────


def test_a_due_list_is_posted_once_verbatim_with_one_event(capsys):
    gw = Gateway()
    issues, comments = placement_step.read(gw)
    expected = placement.plan(MONDAY, issues, comments, po_login=PO)["list"]
    registered: list = []
    step(gw, registered=registered)
    assert lists_on_538(gw) == [expected] and "<!-- hpw:placement-list week=2027-W01 issues=1146,1147,1148 -->" in expected
    assert [n for n, _ in gw.posts] == [CATCH_ALL_FEATURE]
    assert len(registered) == 1
    assert "[PLACEMENT] list for 2027-W01 posted on #538: https://github.com/o/r/issues/538#issuecomment-" in capsys.readouterr().err


def test_before_monday_0600_utc_nothing_is_posted(capsys):
    gw = Gateway()
    registered: list = []
    step(gw, MONDAY - timedelta(minutes=1), registered=registered)
    assert gw.posts == [] and registered == []
    assert "[PLACEMENT] nothing due: before Monday 06:00 UTC" in capsys.readouterr().err


def test_a_week_with_no_waiting_row_posts_and_registers_nothing(capsys):
    gw = Gateway(numbers=())
    registered: list = []
    step(gw, registered=registered)
    assert gw.posts == [] and registered == []
    assert "no waiting row in 2027-W01" in capsys.readouterr().err


def key_of(argv):
    return ":".join(argv[argv.index(flag) + 1] for flag in ("--event", "--issue", "--since"))


def test_a_week_that_has_its_list_posts_nothing_again_and_registers_only_the_same_key():
    gw = Gateway()
    registered: list = []
    step(gw, registered=registered)
    step(gw, MONDAY + timedelta(hours=5), registered=registered)
    assert len(lists_on_538(gw)) == 1
    assert [key_of(argv) for argv in registered] == ["placement_list:538:2027-W01"] * 2


def test_a_failed_registration_after_the_post_is_tried_again_by_the_next_cycle(capsys):
    gw = Gateway()
    first: list = []
    step(gw, registered=first, register_ok=False)
    assert len(lists_on_538(gw)) == 1 and len(first) == 1
    assert "[PLACEMENT] Warning: could not register placement_list:538:2027-W01" in capsys.readouterr().err
    again: list = []
    step(gw, MONDAY + timedelta(hours=1), registered=again)
    assert len(lists_on_538(gw)) == 1 and [key_of(argv) for argv in again] == ["placement_list:538:2027-W01"]
    context = json.loads(again[0][again[0].index("--context") + 1])
    posted = json.loads(first[0][first[0].index("--context") + 1])
    assert context == posted


def test_a_list_of_an_earlier_week_is_not_registered_again():
    gw = Gateway()
    step(gw)
    gw.issues = []
    registered: list = []
    step(gw, MONDAY + timedelta(days=7), registered=registered)
    assert registered == []


def test_a_failed_list_post_registers_no_event_and_the_next_run_posts_it(capsys):
    gw = Gateway()
    gw.fail.add(f"post {CATCH_ALL_FEATURE}")
    registered: list = []
    assert step(gw, registered=registered)["posted"] == []
    assert gw.posts == [] and registered == []
    assert "[PLACEMENT] Error: could not post list for 2027-W01 on #538" in capsys.readouterr().err
    gw.fail.clear()
    step(gw, MONDAY + timedelta(minutes=10), registered=registered)
    assert len(lists_on_538(gw)) == 1 and len(registered) == 1


# ── AC 2: the Slack event ────────────────────────────────────────────────────


def test_the_event_carries_week_count_url_rows_and_a_rendered_next_step():
    gw = Gateway()
    registered: list = []
    step(gw, registered=registered)
    (argv,) = registered
    flag = lambda name: argv[argv.index(name) + 1]  # noqa: E731
    assert (flag("--event"), flag("--issue"), flag("--since"), flag("--repo")) == ("placement_list", "538", "2027-W01", "o/r")
    context = json.loads(flag("--context"))
    assert context["week"] == "2027-W01" and context["count"] == 3
    assert context["url"].startswith("https://github.com/o/r/issues/538#issuecomment-")
    assert [r["issue"] for r in context["rows"]] == [1146, 1147, 1148] and context["rows"][0]["title"] == SORT_TITLES[1146]
    assert context["next_step"] == ("reply `#<n>: Decision <letter>` on #538 on GitHub; then the dispatcher's next cycle "
                                    "posts a Placement answer on each issue you named.")  # fmt: skip


@needs_tools
def test_the_real_register_keys_the_event_by_the_week(tmp_path, monkeypatch):
    monkeypatch.setenv("DISPATCHER_STATE_DIR", str(tmp_path))
    monkeypatch.setenv("HPW_BIN", str(REPO_ROOT / "scripts" / "hpw"))
    gw = Gateway()
    placement_step.run(gw, "o/r", now=MONDAY, env=ENV, settings=Settings(sleep=lambda _: None))
    placement_step.run(gw, "o/r", now=MONDAY + timedelta(hours=1), env=ENV, settings=Settings(sleep=lambda _: None))
    state = tmp_path / "o" / "r" / "actionable-events"
    (record,) = [json.loads(line) for line in state.read_text().splitlines()]  # the second run queues no second event
    assert record["key"] == "placement_list:538:2027-W01" and record["event"] == "placement_list"
    assert json.loads(record["context"])["count"] == 3


def test_the_next_step_kind_is_in_the_inventory():
    kinds = (REPO_ROOT / "docs" / "NEXT-STEP-KINDS.md").read_text(encoding="utf-8")
    row = next(line for line in kinds.splitlines() if line.startswith("| slack-placement-list |"))
    assert "slack:placement_list" in row and "`scripts/slack-notify.sh`" in row
    assert f"Next step: {placement_step.next_step()}" in row


# ── AC 3: the reply ──────────────────────────────────────────────────────────


def replied(body, *, user=PO_USER):
    gw = Gateway()
    step(gw)
    gw.say(CATCH_ALL_FEATURE, body, "2027-01-04T12:00:00Z", user)
    gw.clock = datetime(2027, 1, 4, 13, 0, tzinfo=timezone.utc)
    gw.posts.clear()
    return gw


def planned_reply(gw, now):
    issues, comments = placement_step.read(gw)
    (reply,) = placement.plan(now, issues, comments, po_login=PO)["replies"]
    return reply


def test_a_reply_answering_two_of_three_posts_two_answers_then_the_acknowledgement():
    gw = replied("#1146: Decision a\n#1148: Decision c")
    now = MONDAY + timedelta(hours=7)
    reply = planned_reply(gw, now)
    step(gw, now)
    assert gw.posts == [(1146, reply.answers[1146]), (1148, reply.answers[1148]), (CATCH_ALL_FEATURE, reply.ack)]
    answer = reply.answers[1146]
    assert "## Placement answer" in answer and f"Answered by: @{PO}" in answer and "Decision a" in answer
    assert f"Reply: https://github.com/o/r/issues/538#issuecomment-{reply.comment_id}" in answer
    assert all(c["user"] == BOT for n, _ in gw.posts for c in gw.comments[n][-1:])
    step(gw, now + timedelta(hours=1))
    assert len(gw.posts) == 3  # read once


def test_a_run_that_stopped_half_way_posts_only_the_missing_comments(capsys):
    gw = replied("#1146: Decision a\n#1148: Decision c")
    now = MONDAY + timedelta(hours=7)
    reply = planned_reply(gw, now)
    gw.fail.add("post 1148")
    step(gw, now)
    assert gw.posts == [(1146, reply.answers[1146])]  # no acknowledgement while an answer is missing
    assert "[PLACEMENT] Error: could not post answer to reply" in capsys.readouterr().err
    gw.fail.clear()
    step(gw, now + timedelta(hours=1))
    assert gw.posts == [(1146, reply.answers[1146]), (1148, reply.answers[1148]), (CATCH_ALL_FEATURE, reply.ack)]
    step(gw, now + timedelta(hours=2))
    assert len(gw.posts) == 3


def test_a_failed_acknowledgement_is_posted_by_the_next_run_without_a_second_answer():
    gw = replied("#1147: Decision b")
    now = MONDAY + timedelta(hours=7)
    gw.fail.add(f"post {CATCH_ALL_FEATURE}")
    step(gw, now)
    assert [n for n, _ in gw.posts] == [1147]
    gw.fail.clear()
    step(gw, now + timedelta(hours=1))
    assert [n for n, _ in gw.posts] == [1147, CATCH_ALL_FEATURE]


def test_another_accounts_comment_posts_nothing():
    gw = replied("#1146: Decision a", user={"login": "someone", "type": "User"})
    step(gw, MONDAY + timedelta(hours=7))
    assert gw.posts == []


def test_free_text_and_an_unknown_letter_post_only_the_acknowledgement():
    gw = replied("thanks\n#1147: Decision z")
    now = MONDAY + timedelta(hours=7)
    reply = planned_reply(gw, now)
    step(gw, now)
    assert reply.answers == {} and gw.posts == [(CATCH_ALL_FEATURE, reply.ack)]


# ── AC 5: fail closed and dry run ────────────────────────────────────────────


@pytest.mark.parametrize("fail", ["issues", f"comments {CATCH_ALL_FEATURE}", "comments 1147"])
def test_an_unreadable_read_posts_and_registers_nothing(fail, capsys):
    gw = replied("#1146: Decision a")
    gw.fail.add(fail)
    registered: list = []
    outcome = step(gw, MONDAY + timedelta(days=7), registered=registered)
    assert outcome["result"] == "unreadable" and gw.posts == [] and registered == []
    assert "[PLACEMENT] Error: cannot read the catch-all issues or comments" in capsys.readouterr().err


def test_a_plan_that_cannot_run_posts_nothing(monkeypatch, capsys):
    gw = Gateway()
    monkeypatch.setattr(placement, "plan", lambda *a, **k: (_ for _ in ()).throw(ValueError("bad input")))
    registered: list = []
    assert step(gw, registered=registered)["result"] == "unreadable"
    assert gw.posts == [] and registered == []
    assert "[PLACEMENT] Error: the placement plan cannot run: bad input" in capsys.readouterr().err


def test_dry_run_prints_what_it_would_post_and_posts_and_registers_nothing(capsys):
    gw = Gateway()
    registered: list = []
    step(gw, dry_run=True, registered=registered)
    err = capsys.readouterr().err
    assert gw.posts == [] and registered == []
    assert "[PLACEMENT] [DRY RUN] would post the list for 2027-W01 on #538" in err and "## Placement questions, week 2027-W01" in err
    gw = replied("#1146: Decision a")
    step(gw, MONDAY + timedelta(hours=7), dry_run=True, registered=registered)
    err = capsys.readouterr().err
    assert gw.posts == [] and registered == []
    assert "would post the answer to reply" in err and "would post the acknowledgement of reply" in err


def test_the_step_reads_no_clock_of_its_own_when_now_is_given(monkeypatch):
    monkeypatch.setattr(placement_step, "datetime", None)  # a call of datetime.now() would fail
    step(Gateway())
