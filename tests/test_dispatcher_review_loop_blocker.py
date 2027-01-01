"""Dispatcher tests for the decision blocker, the no-push round and the Codex reviewer of the review loop (issue #357)."""

from __future__ import annotations

import json

from tests.dispatcher_fakes import BOT, PO, Dispatcher, needs_tools
from tests.test_dispatcher_review_loop import (  # noqa: F401
    STORY, PR, HEAD, new_head_on_implement, d,
)


# ── Decision blocker: alert, no-push round, Codex reviewer (issue #357) ─────

DECLARATION = ("## Blocked Declaration\nType: decision\nQuestion: waive the listed findings for this PR?\n"
               "Options:\nA) waive\nB) fix here\nRecommendation: A\n")


def session_declares_blocker(d: Dispatcher, command: str, issue: int = STORY, push: bool = False) -> None:
    """The ``command`` session leaves a decision blocker on the story (and, with ``push``, a new head)."""
    body = json.dumps(DECLARATION)
    script = (f"""jq --argjson b '{body}' '. + [{{user: {{login: "{BOT}"}}, author_association: "COLLABORATOR", created_at: "2026-10-13T12:00:00Z", body: $b}}]' """
              f""""$MOCK_DIR/comments_{issue}.json" > "$MOCK_DIR/c.tmp" && mv "$MOCK_DIR/c.tmp" "$MOCK_DIR/comments_{issue}.json"\n""")
    if push:
        new_head_on_implement(d, status="In review")
        script = (d.mock / f"on_{command}.sh").read_text(encoding="utf-8") + script
    d.on_session(command, script)


def session_requests_review(d: Dispatcher, pr: int = PR, login: str = BOT) -> None:
    """The ``/implement`` session posts the post-waiver review request on the PR (pushing nothing)."""
    from headless_pr_workflow.review_policy import CODEX_REVIEW_TRIGGER_PHRASE

    body = json.dumps(CODEX_REVIEW_TRIGGER_PHRASE + "\n")
    d.on_session("implement", f"""jq --argjson b '{body}' '. + [{{user: {{login: "{login}"}}, author_association: "COLLABORATOR", created_at: "2026-10-13T12:00:00Z", body: $b}}]' """
                 f""""$MOCK_DIR/comments_{pr}.json" > "$MOCK_DIR/c.tmp" && mv "$MOCK_DIR/c.tmp" "$MOCK_DIR/comments_{pr}.json"\n""")


def decision_events(d: Dispatcher) -> list[dict]:
    return [e for e in d.queued_events if e["event"] == "decision_blocker"]


@needs_tools
def test_357_first_implement_that_exits_0_with_a_decision_blocker_registers_one_event(d):
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY)
    session_declares_blocker(d, "implement", push=True)

    proc = d.run_issue(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert [(e["issue"], e["delivered"]) for e in decision_events(d)] == [(STORY, False)]


@needs_tools
def test_357_first_implement_without_a_decision_blocker_registers_nothing(d):
    d.add_story(STORY, "Ready to implement")
    d.add_pr(PR, STORY)
    new_head_on_implement(d, status="In review")

    proc = d.run_issue(STORY)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert decision_events(d) == []


@needs_tools
def test_357_fix_round_that_exits_0_with_a_decision_blocker_registers_one_event(d):
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)
    session_declares_blocker(d, "implement", push=True)

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert [e["issue"] for e in decision_events(d)] == [STORY]


@needs_tools
def test_357_lifted_blocker_is_not_announced_again(d):
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_comment(STORY, DECLARATION)
    d.add_comment(STORY, "Waived.\n/unblock\n", login=PO)
    d.add_findings(PR, HEAD)
    new_head_on_implement(d, status="In review")

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert decision_events(d) == []


@needs_tools
def test_357_review_that_exits_0_with_a_decision_blocker_registers_one_event_and_never_a_second(d):
    d.add_story(STORY, "In review", executor="codex")
    d.add_pr(PR, STORY)
    session_declares_blocker(d, "review")

    first = d.resume()

    assert first.returncode == 0, first.stdout + first.stderr
    assert d.phases == []  # the story stays "In review": no merge
    assert [e["issue"] for e in decision_events(d)] == [STORY]

    # Forget the reviewed-head record so /review runs again over the same declaration.
    kept = [c for c in json.loads((d.mock / f"comments_{STORY}.json").read_text()) if "Blocked Declaration" in c["body"]]
    (d.mock / f"comments_{STORY}.json").write_text(json.dumps(kept))
    second = d.resume()

    assert second.returncode == 0, second.stdout + second.stderr
    assert d.sessions == [f"review {PR}", f"review {PR}"]
    assert len(decision_events(d)) == 1


@needs_tools
def test_357_review_without_a_decision_blocker_registers_nothing(d):
    d.add_story(STORY, "In review", executor="codex")
    d.add_pr(PR, STORY)

    assert d.resume().returncode == 0
    assert decision_events(d) == []


@needs_tools
def test_357_only_out_of_scope_round_is_not_a_failure_and_is_not_repeated(d):
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)
    session_declares_blocker(d, "implement")  # exits 0, pushes nothing

    first = d.resume()

    assert first.returncode == 0, first.stdout + first.stderr
    assert d.sessions == [f"implement {STORY}"]
    posted = d.posted(STORY)
    assert not any("Type: external" in body for body in posted)
    assert "pushed no new commit" not in first.stderr
    assert any(f"action=fix-round-attempt pr={PR} head={HEAD}" in body for body in posted)
    assert d.status(STORY) == "In implementation" and d.board_writes == []
    assert [e["issue"] for e in decision_events(d)] == [STORY]

    second = d.resume()

    assert second.returncode == 0, second.stdout + second.stderr
    assert d.sessions == [f"implement {STORY}"]  # no second /implement on the same head


@needs_tools
def test_357_post_waiver_round_that_pushes_nothing_reaches_review(d):
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)
    d.add_comment(STORY, DECLARATION)
    d.add_comment(STORY, "Waived F1 (#400).\n/unblock\n", login=PO)
    session_requests_review(d)

    proc = d.resume()

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert d.sessions == [f"implement {STORY}"]
    assert not any("Type: external" in body for body in d.posted(STORY))
    assert any(f"action=fix-round-attempt pr={PR} head={HEAD}" in body for body in d.posted(STORY))
    assert d.board_writes == []
    assert d.posted(PR) == []  # the one review request is the session's; the dispatcher posts none

    again = d.resume()
    assert again.returncode == 0 and d.sessions == [f"implement {STORY}"]


@needs_tools
def test_357_post_waiver_round_without_a_fresh_review_request_is_a_failure(d):
    # The request that produced the waived findings predates the /unblock; the
    # session pushes nothing and posts no new request, so the head's latest
    # review event stays the waived findings result.
    from headless_pr_workflow.review_policy import CODEX_REVIEW_TRIGGER_PHRASE

    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_comment(PR, CODEX_REVIEW_TRIGGER_PHRASE + "\n")
    d.add_findings(PR, HEAD)
    d.add_comment(STORY, DECLARATION)
    d.add_comment(STORY, "Waived F1 (#400).\n/unblock\n", login=PO)
    d.add_comment(PR, "Thanks, " + CODEX_REVIEW_TRIGGER_PHRASE + " later.\n")  # not a request: phrase not first

    proc = d.resume()

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "posted no review request" in proc.stderr
    blockers = [b for b in d.posted(STORY) if "Type: external" in b]
    assert len(blockers) == 1 and "posted no review request" in blockers[0]
    assert f"action=fix-round-attempt pr={PR} head={HEAD}" in blockers[0]
    assert not any("without a new commit" in body for body in d.posted(STORY))
    assert d.board_writes == []

    again = d.resume()
    assert d.sessions == [f"implement {STORY}"], again.stdout + again.stderr  # no second round on the head


@needs_tools
def test_357_post_waiver_review_request_by_a_bot_does_not_end_the_round(d):
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)
    d.add_comment(STORY, DECLARATION)
    d.add_comment(STORY, "Waived F1 (#400).\n/unblock\n", login=PO)
    session_requests_review(d)
    script = (d.mock / "on_implement.sh").read_text(encoding="utf-8")
    d.on_session("implement", script.replace("user: {login:", 'user: {type: "Bot", login:'))

    proc = d.resume()

    assert proc.returncode == 1 and "posted no review request" in proc.stderr


@needs_tools
def test_357_consumed_waiver_does_not_excuse_a_later_unrelated_no_push_round(d):
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)
    d.add_comment(STORY, DECLARATION)
    d.add_comment(STORY, "Waived F1 (#400).\n/unblock\n", login=PO)
    d.add_findings(PR, HEAD)  # a later, unrelated findings result after the waiver

    proc = d.resume()

    assert proc.returncode == 1 and "pushed no new commit" in proc.stderr
    assert not any("without a new commit" in body for body in d.posted(STORY))


@needs_tools
def test_357_no_push_without_a_decision_blocker_is_still_a_failure(d):
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)
    d.add_comment(STORY, "Blocked Declaration is only mentioned in prose, /unblock too.\n")

    proc = d.resume()

    assert proc.returncode == 1
    assert "pushed no new commit" in proc.stderr
    assert len([b for b in d.posted(STORY) if "/implement completes successfully" in b]) == 1


@needs_tools
def test_357_blocker_declared_before_the_session_and_still_open_does_not_excuse_a_missing_push(d):
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)
    d.add_comment(STORY, DECLARATION)  # an earlier declaration the session did not make

    proc = d.resume()

    assert proc.returncode == 1 and "pushed no new commit" in proc.stderr


@needs_tools
def test_357_declaration_forged_by_an_outsider_does_not_excuse_a_missing_push(d):
    d.add_story(STORY, "In implementation")
    d.add_pr(PR, STORY)
    d.add_findings(PR, HEAD)
    comments = d._read(f"comments_{STORY}.json", [])
    comments.append({"user": {"login": "stranger"}, "author_association": "NONE", "body": DECLARATION,
                     "created_at": "2026-10-13T12:00:00Z"})
    d._write(f"comments_{STORY}.json", comments)

    proc = d.resume()

    assert proc.returncode == 1 and "pushed no new commit" in proc.stderr


@needs_tools
def test_357_codex_review_that_leaves_the_story_in_review_runs_no_merge_and_unblock_reviews_again(d):
    d.add_story(STORY, "In review", executor="codex")
    d.add_pr(PR, STORY, owned=True)

    first = d.resume()  # /review exits 0 and leaves the story "In review" (a COMMENT review)

    assert first.returncode == 0, first.stdout + first.stderr
    assert d.sessions == [f"review {PR}"] and d.phases == []
    assert any(f"action=review-attempt pr={PR} head={HEAD}" in body for body in d.posted(STORY))

    skipped = d.resume()
    assert d.sessions == [f"review {PR}"] and "/review was already tried" in skipped.stdout

    d.add_comment(STORY, "Waived.\n/unblock\n", login=PO)
    d.session_sets_status("review", STORY, "Mergeable")
    third = d.resume()

    assert third.returncode == 0, third.stdout + third.stderr
    assert d.sessions == [f"review {PR}", f"review {PR}"]  # the same head is reviewed again
    assert d.phases == [f"merge {PR}", f"cleanup {STORY}"]
