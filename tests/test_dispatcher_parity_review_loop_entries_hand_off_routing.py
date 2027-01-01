"""Entry-equivalence tests of the pending hand-off rule (#648) and the review-loop routing rules (#709).

The same labels, PR and comments go through every entry; the baseline cases and helpers stay in
``tests/test_dispatcher_parity_review_loop.py``.
"""

from __future__ import annotations

import re
import sys

import pytest

from headless_pr_workflow.dispatcher.admission import executable_stories, review_path
from headless_pr_workflow.dispatcher.session_blocker import no_push_round_expected
from tests.dispatcher_fakes import REPO_ROOT, needs_tools
from tests.test_dispatcher_parity_review_loop import (
    CASES,
    HAND_OFF,
    INVOKE_TEXT,
    LIB,
    MEMBER,
    NO_PUSH_BLOCKER,
    OUTCOME,
    PHRASE,
    POLL_TEXT,
    PR,
    STORY,
    T0,
    T1,
    T_FIND,
    _function,
    bash,
    comment,
    facts,
    plan,
    poll_hand_off,
    post_implement_outcome_decisions,
    resume_hand_off,
    step,
)

pytestmark = [
    needs_tools,
    pytest.mark.skipif(sys.platform == "win32",
                       reason="the real hpw runs gh through Python subprocess, which cannot start the bash gh fake"),
]  # fmt: skip

# The same story comments go through the poll path (plan_in_flight's hand_off step) and the resume path
# (complete_pending_hand_off, which resume_pending_hand_off and both branches of resume_fix_round call).
# A path changed to decide differently (a copy of its own, the full marker with the head, another account)
# fails here.

HAND_OFF_CASES = sorted(CASES["hand_off_pending"])


@pytest.mark.parametrize("case", HAND_OFF_CASES)
def test_648_poll_and_resume_decide_the_hand_off_alike(case, tmp_path):
    f, baseline = CASES["hand_off_pending"][case]

    poll, resume = poll_hand_off(f), resume_hand_off(tmp_path, f)

    assert poll == resume == baseline[HAND_OFF[0]], case


def test_648_pending_for_older_head_is_completed_at_every_entry(tmp_path):
    """The resolved divergence: a pending marker for a head the PR no longer has is still pending (#478)."""

    f, _ = CASES["hand_off_pending"]["pending-for-older-head"]
    assert poll_hand_off(f) == resume_hand_off(tmp_path, f) == "pending"


def test_648_unreadable_story_comments_complete_nothing_on_either_entry(tmp_path):
    f, _ = CASES["hand_off_pending"]["story-comments-unreadable"]

    rc, _ = bash(tmp_path / "shim", f, f"hand_off_pending_facts {STORY} {PR}")
    assert rc == 3
    assert resume_hand_off(tmp_path / "complete", f) == "none"
    assert step(f) == "review" and plan(f)["hand_off"] == []


def test_648_each_entry_calls_the_one_rule():
    shim = _function("hand_off_pending_facts")
    assert '"$HPW_BIN" dispatcher in-flight hand-off' in shim
    complete = _function("complete_pending_hand_off")
    assert "hand_off_pending_facts " in complete and "marker_holds" not in complete
    resume = _function("resume_fix_round")
    # Since #775 a row is in the fix-round step only when a round is due: the tried branch completes the hand-off.
    assert resume.count("complete_pending_hand_off ") == 1 and "hand_off_pending_marker" not in resume
    assert "complete_pending_hand_off " in _function("resume_pending_hand_off")
    assert not re.search(r"^hand_off_pending_prefix\(\)", INVOKE_TEXT, re.MULTILINE)
    assert not re.search(r"marker_holds [^\n]*hand_off_pending", INVOKE_TEXT)
    in_flight = (REPO_ROOT / "src" / "headless_pr_workflow" / "dispatcher" / "in_flight.py").read_text(encoding="utf-8")
    plan_source = in_flight.split("def plan_in_flight(", 1)[1].split("\ndef ", 1)[0]
    assert "hand_off_pending(" in plan_source


# ── Entry equivalence of the review-loop rules (issue #709, AC 3) ─────────────
# The same labels, PR and comments go through every entry that applies each rule and through the Python rule:
# the review path through the poll (review_path_of), the new-work path and the resume pass (admission_executor,
# is_review_loop_story and the hand-off check) and the in-flight list (admission stories); the no-push round and
# the outcome after /implement through hand_off_to_codex_review_loop, which the new-work path, the fix round and
# the resume pass all call. An entry changed to decide by itself (a table of its own, another count) fails here.

ROUTING_LABELS = [("claude-code-opus",), ("claude-code-haiku",), ("claude-code-sonnet",), ("codex",),
                  ("codex", "claude-code-opus"), ("claude-code-opus", "codex"), ("someone",), ()]  # fmt: skip


@pytest.mark.parametrize("labels", ROUTING_LABELS, ids=["+".join(x) or "none" for x in ROUTING_LABELS])
def test_709_every_entry_routes_the_review_alike(labels, tmp_path):
    f = facts(labels=labels)
    route = review_path(list(labels))

    _, poll = bash(tmp_path / "poll", f, 'review_path_of "${LABELS[@]}"')
    _, story = bash(tmp_path / "story", f, 'echo "$STORY_REVIEW_PATH|$STORY_REVIEW_EXECUTOR|$STORY_HAND_OFF_REVIEWER"; '
                                           "is_review_loop_story && echo loop || echo other")  # fmt: skip
    issue = {"number": STORY, "labels": [{"name": "type:story"}, *({"name": f"executor:{x}"} for x in labels)]}
    in_flight = executable_stories([issue])[0]["review_loop"]

    assert poll == route["path"]
    assert story.splitlines() == [f'{route["path"]}|{route["review_executor"]}|{route["hand_off"]}',
                                  "loop" if route["path"] == "loop" else "other"]  # fmt: skip
    assert in_flight == (route["path"] == "loop")


def test_709_an_unreadable_routing_answer_routes_nothing(tmp_path):
    f = facts(labels=("claude-code-opus",))
    body = 'HPW_BIN=false; review_path_of claude-code-opus; admission_executor "executor:claude-code-opus"; echo "rc=$? $STORY_REVIEW_PATH [$STORY_HAND_OFF_REVIEWER]"'

    _, out = bash(tmp_path, f, body)

    assert out.splitlines() == ["none", "rc=1 none []"]


POST_IMPLEMENT_ENTRIES = ("new work", "fix round", "resume")


@pytest.mark.parametrize("case", sorted(CASES["post_implement_outcome"]))
def test_709_the_hand_off_acts_on_the_one_outcome_rule(case, tmp_path):
    f, baseline = CASES["post_implement_outcome"][case]

    decisions = post_implement_outcome_decisions(f, tmp_path)

    assert set(decisions.values()) == {baseline[OUTCOME[0]]}, case


def test_709_each_entry_calls_the_one_rule():
    routing = (LIB / "review-routing.sh").read_text(encoding="utf-8")
    assert "dispatcher admission executor" in routing and "declare -A" not in routing
    assert "review_path_of " in POLL_TEXT and "ROUTING[" not in POLL_TEXT
    in_flight_sh = (LIB / "in-flight.sh").read_text(encoding="utf-8")
    assert "ROUTING[" not in in_flight_sh and ".review_loop" in in_flight_sh
    assert "CODEX_REVIEW_LOOP_ROUTING[" not in INVOKE_TEXT and "REVIEW_EXECUTOR_ROUTING[" not in INVOKE_TEXT
    assert '"$HPW_BIN" dispatcher admission executor' in _function("admission_executor")
    assert _function("is_review_loop_story").count("\n") == 3  # one test of the rule's answer
    for gone in ("review_by_dispatcher_session", "no_push_round_is_expected", "review_request_after",
                 "codex_review_trigger_phrase", "NO_PUSH_ROUND_REASON"):
        assert not re.search(rf"\b{gone}\b", INVOKE_TEXT + POLL_TEXT + routing), gone
    hand_off = _function("hand_off_to_codex_review_loop")
    assert '"$HPW_BIN" dispatcher session-blocker outcome' in hand_off and "no_push_round_facts " in hand_off
    assert "is_codex_review_request" in (REPO_ROOT / "src" / "headless_pr_workflow" / "dispatcher"
                                         / "session_blocker.py").read_text(encoding="utf-8")  # fmt: skip
    # Every entry that ends /implement for a review-loop story reaches the same shim.
    assert INVOKE_TEXT.count("hand_off_to_codex_review_loop \"") >= len(POST_IMPLEMENT_ENTRIES)


@pytest.mark.parametrize(("blocker", "markers", "prc", "expected"), [
    (None, [], [], (False, "", False)),
    ({"created_at": T1, "unblocked": False}, [], [], (True, "waiting for the PO's decision", False)),
    ({"created_at": T_FIND, "unblocked": False}, [], [], (False, "", False)),  # the blocker from before the session
    (NO_PUSH_BLOCKER, [{"created_at": T0}], [comment(MEMBER, PHRASE, T1)], (False, "", False)),  # newer findings
    (NO_PUSH_BLOCKER, None, [comment(MEMBER, PHRASE, T1)], (False, "", False)),  # markers unreadable
    (NO_PUSH_BLOCKER, [], None, (False, "", True)),  # PR comments unreadable: no request
    (NO_PUSH_BLOCKER, [], [comment(MEMBER, PHRASE, T1)],
     (True, "post-waiver round: the PO's /unblock follows the decision blocker", False)),
])  # fmt: skip
def test_709_no_push_round_rule(blocker, markers, prc, expected):
    out = no_push_round_expected(blocker, T_FIND, markers, prc)

    assert (out["expected"], out["reason"], out["missing_request"]) == expected


def test_709_an_unreadable_outcome_answer_posts_the_blocker(tmp_path):
    """The hand-off fails closed when the one outcome rule cannot answer: the generic blocker, exit 1."""

    f = facts()
    body = ('post_mid_cycle_blocker() { echo "BLOCKER generic"; }\n'
            'HPW_BIN=false; hand_off_to_codex_review_loop "" "" 2>&1')

    rc, out = bash(tmp_path, f, body)

    assert "could not decide the end of /implement" in out and "BLOCKER generic" in out
    assert "handed to the Codex review loop" not in out and rc == 1
