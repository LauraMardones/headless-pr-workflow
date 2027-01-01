"""The PO is alerted once when required evidence is missing and the story cannot be written (issue #372).
"""

# Drives the real ``scripts/dispatcher-invoke.sh`` with the fakes in
# ``tests/dispatcher_fakes.py``: comment writes on the story fail, reads work.
# The delivery and resolution of the queued event are tested in
# tests/test_dispatcher_notify_retry.sh.

from __future__ import annotations

import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from headless_pr_workflow import next_step
from headless_pr_workflow.dispatcher.write import unwritable_alert

from tests.dispatcher_fakes import BASH, HAVE_TOOLS, REPO_ROOT, Dispatcher

pytestmark = pytest.mark.skipif(not HAVE_TOOLS, reason="requires bash, jq and timeout")

STORY = 500
PR = 900
HEAD = "a" * 40
CONFIRMATION = "Merge gate: policy=pass, head=aaaaaaa\n\n## Session Summary\nCommand: merge"
MANY = 99


@pytest.fixture
def d(tmp_path):
    return Dispatcher(tmp_path)


def pending(item: str, payload: str, head: str = "-") -> str:
    return subprocess.run(
        [BASH, "-c", f'source "{REPO_ROOT}/scripts/lib/evidence-pending.sh"; evidence_pending_comment "$@"',
         "_", item, head, payload], capture_output=True, text=True, check=True).stdout


def ago(minutes: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def events(d: Dispatcher) -> list[dict]:
    return [e for e in d.queued_events if e["event"] == "evidence_unwritable"]


def pending_confirmation_setup(d: Dispatcher, age_minutes: int, login: str | None = None) -> None:
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, state="closed", merged=True)
    kwargs = {"login": login} if login else {}
    d.add_comment(PR, pending("merge-confirmation", CONFIRMATION, HEAD), at=ago(age_minutes), **kwargs)
    d.fail_comment_writes(PR, MANY)
    d.fail_comment_writes(STORY, MANY)


def test_ac1_pending_item_older_than_15_minutes_and_unwritable_story_queues_one_event(d):
    pending_confirmation_setup(d, 20)
    proc = d.resume()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    [event] = events(d)
    assert event["issue"] == STORY
    assert event["key"].startswith(f"evidence_unwritable:{STORY}:") and "merge-confirmation" in event["key"]
    assert f"[RESUME SKIP] #{STORY}: the merge-confirmation evidence on #{PR} has been missing for 20 min" in proc.stdout
    assert "PO alert queued" in proc.stdout
    assert event["delivered"] is True and len(d.slack_calls) == 1  # the drain between resume items (#349) sends it once


def test_ac2_pending_item_younger_than_15_minutes_queues_no_event(d):
    pending_confirmation_setup(d, 5)
    assert d.resume().returncode == 0
    assert events(d) == []


def test_ac3_a_later_run_with_the_same_item_queues_no_second_event(d):
    pending_confirmation_setup(d, 20)
    d.resume()
    first = events(d)
    d.resume()
    d.resume()
    assert events(d) == first and len(first) == 1


def test_ac2_writable_story_posts_the_348_marker_and_queues_no_event(d):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, state="closed", merged=True)
    d.add_comment(PR, pending("merge-confirmation", CONFIRMATION, HEAD), at=ago(60))
    d.fail_comment_writes(PR, MANY)
    assert d.resume().returncode == 0
    assert any("action=evidence-retry-failed item=merge-confirmation" in b for b in d.posted(STORY))
    assert events(d) == []


def test_ac1_without_a_pending_comment_the_time_runs_from_the_prs_merge(d):
    """merge-confirmation-missing: no confirmation and no pending text exist."""
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, state="closed", merged=True, merged_at=ago(30))
    d._write(f"comments_{PR}.json", [])
    d.fail_comment_writes(STORY, MANY)
    assert d.resume().returncode == 0
    [event] = events(d)
    assert "merge-confirmation-missing" in event["key"] and ago(30)[:13] in event["key"]


def test_ac2_without_a_pending_comment_a_recent_merge_queues_no_event(d):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, state="closed", merged=True, merged_at=ago(3))
    d._write(f"comments_{PR}.json", [])
    d.fail_comment_writes(STORY, MANY)
    assert d.resume().returncode == 0
    assert events(d) == []


def test_ac1_cleanup_summary_unrecorded_is_timed_from_the_merge(d):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, state="closed", merged=True, merged_at=ago(40))
    d.fail("cleanup")
    d.fail_comment_writes(STORY, MANY)
    assert d.resume().returncode == 0
    [event] = events(d)
    assert "cleanup-summary-unrecorded" in event["key"]


def test_ac3_a_different_missing_item_on_the_same_story_is_a_separate_event(d):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, state="closed", merged=True, merged_at=ago(40))
    d._write(f"comments_{PR}.json", [])
    d.fail_comment_writes(STORY, MANY)
    d.resume()
    items = {e["key"] for e in events(d)}
    d.add_comment(PR, CONFIRMATION)  # the confirmation is now there: cleanup follows and fails
    d.fail("cleanup")
    d.resume()
    # The first event is dropped once its evidence is posted by the dispatcher's own
    # account (the lookup now reads the account through Block 2, #433); each item
    # was queued as its own event.
    items |= {e["key"] for e in events(d)}
    assert len(items) == 2 and any("merge-confirmation-missing" in k for k in items) \
        and any("cleanup-summary-unrecorded" in k for k in items)


def test_ac7_a_pending_comment_of_another_account_starts_no_timer(d):
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY)
    d.add_comment(PR, pending("merge-owner", "<!-- hpw:dispatcher action=merge-owner -->", HEAD),
                  login="someone-else", at=ago(120))
    d.fail_comment_writes(PR, MANY)
    d.fail_comment_writes(STORY, MANY)
    d.resume()
    assert events(d) == []


def test_ac8_dry_run_registers_nothing(d):
    pending_confirmation_setup(d, 20)
    proc = d.resume("--dry-run")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert events(d) == []


def test_ac1_the_last_retry_run_keeps_the_pending_time_when_the_give_up_blocker_fails(d):
    """The failed give-up blocker write must not replace the retry's pending_at and payload (#432)."""
    pending_confirmation_setup(d, 20)
    proc = d.resume(env={"EVIDENCE_RETRY_MAX": "1"})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "start of the missing" not in proc.stderr
    [event] = events(d)
    assert "merge-confirmation" in event["key"]
    assert "PO alert queued" in proc.stdout


# ── Issue #685: the evidence retry is decided in Python, whatever path reaches it ─────────────────


def retry_decision(d: Dispatcher) -> tuple[int, int, bool]:
    posted = d.posted(STORY)
    return (sum("action=evidence-retry-failed" in b for b in posted), sum("action=evidence-gave-up" in b for b in posted),
            any("retrying stopped" in b for b in posted))


def test_685_every_path_that_retries_evidence_gives_up_at_the_same_run(tmp_path):
    """AC 3: the same facts through --resume, --issue and a scheduled run give the same retry decision, run by run."""
    runs = {"resume": Dispatcher.resume, "issue": lambda d, **kw: d.run_issue(STORY, **kw),
            "scheduled": lambda d, **kw: d.run(**kw)}
    decisions: dict[str, list[tuple[int, int, bool]]] = {}
    for entry, run in runs.items():
        (tmp_path / entry).mkdir()
        d = Dispatcher(tmp_path / entry)
        d.add_story(STORY, "Mergeable")
        d.add_pr(PR, STORY, state="closed", merged=True)
        d.add_comment(PR, pending("merge-confirmation", CONFIRMATION, HEAD), at=ago(1))
        d.fail_comment_writes(PR, MANY)  # the story stays writable: the failed runs are counted on it
        decisions[entry] = []
        for _ in range(3):
            run(d, env={"EVIDENCE_RETRY_MAX": "2"})
            decisions[entry].append(retry_decision(d))
    assert decisions["issue"] == decisions["resume"] == decisions["scheduled"], decisions
    assert [(failed, gave_up) for failed, gave_up, _ in decisions["resume"]] == [(1, 0), (2, 1), (2, 1)]


def test_685_a_refine_run_retries_no_evidence(tmp_path):
    """--refine ends after its one session and never reaches the resume pass, so it retries nothing."""
    d = Dispatcher(tmp_path)
    d.add_story(STORY, "Mergeable")
    d.add_pr(PR, STORY, state="closed", merged=True)
    d.add_comment(PR, pending("merge-confirmation", CONFIRMATION, HEAD), at=ago(1))
    d.fail_comment_writes(PR, MANY)
    d.run_refine(STORY)
    assert retry_decision(d) == (0, 0, False)


@pytest.mark.parametrize("value, runs_before_blocker", [
    pytest.param("abc", 3, id="non-numeric"), pytest.param("2.5", 3, id="decimal"),
    pytest.param("08", 8, id="leading-zero-eight"), pytest.param("0", 1, id="zero"),
    pytest.param("-1", 1, id="negative"), pytest.param(None, 3, id="default")])
def test_685_the_retry_maximum_has_one_reading_in_python(value, runs_before_blocker):
    """AC 4, the inventory's three cases and the clamp: ``abc`` and ``2.5`` fall back to 3, ``08`` is eight."""
    from headless_pr_workflow.dispatcher.write import Settings

    env = {} if value is None else {"EVIDENCE_RETRY_MAX": value}
    assert Settings.from_env(env).evidence_retry_max == runs_before_blocker


# Issue #892: the queued context carries the PO's next step and the token documentation link.
@pytest.mark.parametrize("kind,outcome,target", [
    ("merge-gate", "posts the merge confirmation", 900),
    ("cleanup-summary", "posts the cleanup closing summary", 500),
    ("payload", "posts the text of the evidence-pending comment", 900),
])
def test_892_the_alert_context_carries_a_next_step_per_item_kind(kind, outcome, target):
    result = unwritable_alert(STORY, "T", "item-x", f"ref{target}", target, ago(30), kind, "text", "o/r")
    ctx = result.fields["context"]
    step = next_step.parse(f"Next step: {ctx['next_step']}")
    # Only the dispatcher's own account resolves the alert, so the step is the PO's `/unblock` on the story and
    # the dispatcher posts the evidence on the target (Codex finding on #918).
    assert step.command == "/unblock" and step.number == STORY
    assert step.where == "a reply on GitHub" and outcome in step.then and f"#{target}" in step.then
    assert ctx["docs_url"] == "https://github.com/o/r/blob/main/docs/DISPATCHER-CONFIG.md#github-token--project_token"
    for part in ("/unblock", str(STORY), str(target), outcome, "GitHub"):  # a missing part would change the text
        assert part in ctx["next_step"]
