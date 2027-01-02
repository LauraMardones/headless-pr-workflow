"""Registry of the dispatcher's next-step decision rules (issue #555, ADR-014 §7)."""

# ``docs/DISPATCHER-DECISIONS.md`` is the written inventory; this module records the
# same rules as data. For each rule it names the single owning file, a marker for
# each implementation (a function, variable or constant name that appears
# literally in that file) and the known duplicate locations: every implementation
# outside the owner. The duplicates are the allowlist that the duplicate-rule guard
# (#570) shrinks as the consolidation stories (#556, #557, Feature #526) remove
# copies.
#
# This module only records today's state. No dispatcher code imports it, so it
# changes no decision. ``tests/test_dispatcher_rules_registry.py`` keeps it and the
# inventory in step.

from __future__ import annotations

from dataclasses import dataclass

ENTRY_POINTS = ("poll", "invoke", "resume", "codex-worker", "issue-event")

_PY = "src/headless_pr_workflow/dispatcher/"
INVOKE = "scripts/dispatcher-invoke.sh"
MERGE = "scripts/dispatcher-merge.sh"
IN_FLIGHT_SH = "scripts/lib/in-flight.sh"
CONFLICT_ROUND_SH = "scripts/lib/conflict-round.sh"
SCHEDULER_SH = "scripts/lib/scheduler.sh"
LIMITS_SH = "scripts/lib/limits.sh"
CLAUDE_SESSION_SH = "scripts/lib/claude-session.sh"
MERGE_GATE = "scripts/merge-gate-summary"
NOTIFY_RETRY = "scripts/dispatcher-notify-retry.sh"
BOOKKEEPING = "src/headless_pr_workflow/codex_review_bookkeeping.py"
IN_FLIGHT = _PY + "in_flight.py"
SCHEDULER = _PY + "scheduler.py"
ADMISSION = _PY + "admission.py"
FACTS = _PY + "facts.py"
IMPLEMENT_ANSWER = _PY + "implement_answer.py"
STATUS = _PY + "status.py"
GATEWAY = _PY + "gateway.py"
MARKER = _PY + "marker.py"
WRITE = _PY + "write.py"
SESSION_BLOCKER = _PY + "session_blocker.py"
CODEX_WORKER = _PY + "codex_worker.py"
CODEX_WORKER_STATE = _PY + "codex_worker_state.py"
CODEX_RESERVE = _PY + "codex_reserve.py"
MERGE_STEP = _PY + "merge_step.py"
MERGE_HOLD = _PY + "merge_hold.py"
MERGE_HOLD_REMINDER = _PY + "merge_hold_reminder.py"
CLEANUP_RETRY = _PY + "cleanup_retry.py"
USAGE_GATE = _PY + "usage_gate.py"
CONFLICT_ROUND = _PY + "conflict_round.py"
FAILURE_STOP = _PY + "failure_stop.py"
NOTIFY = _PY + "notify.py"
MISSING_PARENT_NOTE = _PY + "missing_parent_note.py"


@dataclass(frozen=True)
class Implementation:
    path: str
    marker: str


@dataclass(frozen=True)
class Rule:
    name: str
    decides: str
    owner: str
    implementations: tuple[Implementation, ...]
    duplicates: tuple[Implementation, ...] = ()
    entry_points: tuple[str, ...] = ()
    tests: tuple[str, ...] = ()
    divergence: str = ""
    copy_patterns: tuple[str, ...] = ()
    copy_exceptions: tuple[CopyException, ...] = ()


@dataclass(frozen=True)
class CopyException:
    """A place outside the owner that matches a copy pattern of the rule for another reason (#1123)."""

    path: str
    function: str
    reason: str


def _rule(name: str, decides: str, owner: str, impls: list[tuple[str, str]], entry_points: str,
          tests: str, divergence: str = "", patterns: tuple[str, ...] = (),
          exceptions: tuple[CopyException, ...] = ()) -> Rule:
    implementations = tuple(Implementation(path, marker) for path, marker in impls)
    return Rule(
        name=name,
        decides=decides,
        owner=owner,
        implementations=implementations,
        duplicates=tuple(impl for impl in implementations if impl.path != owner),
        entry_points=tuple(entry_points.split()),
        tests=tuple("tests/" + test for test in tests.split()),
        divergence=divergence,
        copy_patterns=patterns,
        copy_exceptions=exceptions,
    )


# Copy patterns (#1123): code that only the rule's owner may contain, one regular expression per form, matched
# line by line in Python, Bash and jq. A pattern needs a reading form (a regular expression over the text, an
# equality or membership test, a match call), so a comment, a help text or a message that only names the text
# does not match. ``rule_guard.find_pattern_copies`` applies them.
_READ_CALL = r"\b(?:startswith|endswith|contains|test|match|search|compile|fullmatch|findall|finditer|index|find|grep)\b"
# A closing keyword starts a word, or follows a regular-expression ``\b`` (as in ``\bcloses``).
_KEYWORD_START = r"(?i)(?:(?<![a-z])|(?<=\\b))"
LINKED_PR_PATTERNS = (
    # A closing keyword next to an issue number: the keyword, a regular-expression space and then ``#``.
    _KEYWORD_START + r"(?:close|fix|resolve)[\w\[\]()?:|]*(?:(?:\\s|\[\[:space:\]\])[*+?{]?|\x20[*+])\S*#",
    # Two closing keywords in one alternation, the keyword list of the rule written again.
    _KEYWORD_START + r"(?:close|fix|resolve)[\w\[\]()?:]*\|(?:\(\?:)?(?:close|fix|resolve)",
    r"\bCLOSING_KEYWORDS\b",
)
PO_UNBLOCK_PATTERNS = (
    # A regular expression anchored on the ``/unblock`` line.
    r"/unblock(?:\\{1,2}s\*|\[\[:space:\]\]\*)?\$",
    r"\^(?:\\{1,2}s\*|\[\[:space:\]\]\*)?/unblock",
    r"""[=!]=\s*["']/unblock["']|["']/unblock["']\s*[=!]=""",
    r"\b_UNBLOCK_LINE\b",
)
OPEN_BLOCKER_PATTERNS = (
    # The declaration heading read: a membership or equality test, a match call, an anchored expression.
    r"""["']## Blocked Declaration["']\s*(?:not\s+)?in\b""",
    r"""[=!]=\s*["']## Blocked Declaration|## Blocked Declaration["']\s*[=!]=""",
    _READ_CALL + r"[^\n]*## Blocked Declaration",
    r"""\^[^"'\n]{0,12}## Blocked Declaration""",
    # Its ``Type:`` line read the same ways with a blocker type, or by an expression over the line.
    r"""(?<![\w-])Type: ?(?:decision|dependency|external|resource|conflict|\{\w+\})["']\s*(?:not\s+)?in\b""",
    r"""[=!]=\s*["']Type: ?\w|(?<![\w-])Type: ?(?:decision|dependency|external|resource|conflict)["']\s*[=!]=""",
    _READ_CALL + r"[^\n]*(?<![\w-])Type: ?(?:decision|dependency|external|resource|conflict)",
    r"""startswith\(\s*["']Type:""",
    r"(?<![\w-])Type:(?:\\{1,2}s|\[\[:space:\]\])",
    r"\^(?:\[ \\t\]\*|\\{1,2}s\*|\[\[:space:\]\]\*)?Type:",
    # The "Unblocked" comment that lifts a declaration, read by an anchored expression.
    r"\^(?:\[ \\t\]\*|\\{1,2}s\*|\[\[:space:\]\]\*)?Unblocked\b",
    r"\b_DECLARATION\b|\b_TYPE_LINE\b",
)
NEWEST_RUN_PATTERNS = (
    # The newest check run chosen again (#1124): a sort or a max over ``started_at``, in Python or jq.
    r"\b(?:max|min|sorted)\([^\n]*\bstarted_at\b",
    r"\b(?:sort_by|max_by|min_by)\(\s*\.started_at\b",
)
MERGEABILITY_PATTERNS = (
    # The PR's mergeability read again (#1124): ``mergeable`` against false or null, ``mergeable_state`` against dirty.
    r"""\bmergeable_state["']?\)?\s*[=!]=\s*\\?["']dirty""",
    r"\.mergeable\s*[=!]=\s*(?:false|null)\b",
    r"""["']mergeable["']\)\s*is\s+(?:not\s+)?(?:False|None)\b""",
)
TRUSTED_LOGINS_PATTERNS = (
    # The list of accounts whose markers count written again (#1124): a list that holds the App's login, or its constant.
    r"""\[[^\]\n]*["']hpw-automation\[bot\]["']""",
    r"\bAPP_LOGIN\b",
)
DECISION_DOCUMENT_PATTERNS = (
    # Any spec folder (not one file in it), an ADR file written as a regular expression, or the lessons folder anchored
    # or as an alternative.
    r"specs/(?:\[0-9\]|\\d)\+-\[\^/\]\+/(?:\||\)|\$|['\"])",
    r"docs/decisions/ADR-(?:\[|\.\*|\\d)",
    r"(?:\^\(?|\|)docs/lessons/",
)

# The places outside the owner that match a copy pattern for another reason (#1123). Each names its file, its
# function and why it is no copy of the dispatcher rule; one that no longer matches fails the guard. None decides a
# next step of the dispatcher.
LINKED_PR_EXCEPTIONS = (
    CopyException("scripts/pr-context", "linked_issue",
                  "the issue a PR names, printed in the review context of /review; it decides no dispatcher step"),
    CopyException("src/headless_pr_workflow/post_mortem.py", "_CLOSES",
                  "GitHub's closing syntax with `owner/repo#n`, to count the PRs of a closed issue in its post-mortem "
                  "report; it decides no dispatcher step"),
    CopyException("src/headless_pr_workflow/review_rounds.py", "_CLOSING",
                  "the same syntax, for the review-round report of merged PRs; it decides no dispatcher step"),
)
OPEN_BLOCKER_EXCEPTIONS = (
    CopyException(NOTIFY_RETRY, "scan_job_blockers",
                  "reads the fields of the declarations the codex-review-bookkeeping job posts under the PO account, "
                  "for the Slack notice; whether the PO lifted one is `hpw dispatcher marker po-unblock` (#1121)"),
    CopyException(NOTIFY_RETRY, "po_blocker_facts",
                  "reads the Feature, Epic and Found under lines of the declaration posted at a known time, for the "
                  "Slack notice (#1112); it decides no dispatcher step"),
    CopyException("src/headless_pr_workflow/blocker_facts.py", "_DECISION",
                  "tells whether a declaration body being written is a decision, so the check asks for its "
                  "`Effect on Epic:` line (#1109); it decides no dispatcher step"),
    CopyException("src/headless_pr_workflow/post_mortem.py", "_decision_blockers",
                  "counts every decision blocker of a closed issue, open or lifted, for its post-mortem report; it "
                  "decides no dispatcher step"),
)
NEWEST_RUN_EXCEPTIONS = (
    CopyException("src/headless_pr_workflow/post_mortem.py", "_latest",
                  "the newest run of each check on a closed issue's merged head, for its post-mortem report; it "
                  "decides no dispatcher step"),
)
DECISION_DOCUMENT_EXCEPTIONS = (
    CopyException("scripts/refine-check", "DECISION_DOCUMENT",
                  "the spec and ADR paths without `docs/lessons/` on purpose (docs/REFINEMENT-PIPELINE.md), for the "
                  "`decision_document_pr` check of a story's Files affected; it decides no dispatcher step"),
)


RULES: tuple[Rule, ...] = (
    # Callers (#1118): the merge step's ``_merged_by_po`` (MERGE_STEP) calls ``closes_issue``, and
    # ``scripts/dispatcher-cleanup.sh`` without ``--pr`` takes the merged PR from ``hpw dispatcher in-flight linked``.
    _rule("linked_pr_lookup", "Which open PR is a story's linked PR, and which merged PR closes it.", FACTS,
          [(FACTS, "closes_issue"), (FACTS, "linked_pr")],
          "poll invoke resume codex-worker",
          "test_dispatcher_poll_pagination.sh test_dispatcher_status.py test_codex_worker.py "
          "test_dispatcher_review_loop.py test_dispatcher_parity_in_flight.py test_dispatcher_closing_pr_rule.py",
          patterns=LINKED_PR_PATTERNS, exceptions=LINKED_PR_EXCEPTIONS),
    _rule("merged_pr_finish", "A story with no open linked PR and a merged one goes to the finish step.", IN_FLIGHT,
          [(IN_FLIGHT, "plan_in_flight")],
          "poll resume",
          "test_dispatcher_in_flight.py test_dispatcher_in_flight_facts.py test_dispatcher_cleanup_script.py "
          "test_dispatcher_parity_in_flight.py"),
    _rule("merge_gates_pass", "Whether the merge gates pass on the PR's current head.", GATEWAY,
          [(GATEWAY, "decide_merge_gates")],
          "poll resume",
          "test_dispatcher_merge_gates.py test_dispatcher_parity_in_flight.py test_dispatcher_rule_guard.py "
          "test_dispatcher_in_flight_facts.py test_dispatcher_status.py test_merge_gate_summary.py "
          "test_dispatcher_merge_script.py"),
    _rule("in_flight_step", "Which resume step a story is in, and the in-implementation and in-flight lists.",
          IN_FLIGHT,
          [(IN_FLIGHT, "plan_in_flight")],
          "poll invoke resume codex-worker",
          "test_dispatcher_in_flight.py test_dispatcher_in_flight_facts.py test_codex_session_runbook.py "
          "test_dispatcher_status.py test_dispatcher_parity_in_flight.py test_codex_worker.py"),
    _rule("wip_limit", "No new /implement once the in-implementation count reaches `WIP_LIMIT_IMPLEMENTATION`.",
          ADMISSION, [(ADMISSION, "wip_reached")],
          "poll invoke codex-worker",
          "test_wip_queue_limits.py test_dispatcher_scheduler.py test_dispatcher_scheduler_new_work.py "
          "test_dispatcher_admission.py",
          ""),
    _rule("limits_valid", "Whether the three limit variables are valid; invalid values fail closed.", SCHEDULER,
          [(SCHEDULER, "load_limits")],
          "poll invoke codex-worker",
          "test_wip_queue_limits.py test_dispatcher_scheduler.py test_dispatcher_admission.py"),
    _rule("file_overlap", "No start for a story whose files affected overlap a story in implementation.", ADMISSION,
          [(ADMISSION, "overlapping_paths")],
          "poll invoke",
          "test_dispatcher_facts_block.py test_dispatcher_scheduler.py test_wip_queue_limits.py "
          "test_dispatcher_admission.py"),
    _rule("next_new_work_selection", "Which issue to refine or implement next, and in what order.", SCHEDULER,
          [(SCHEDULER, "choose_next"), (SCHEDULER, "codex_queue")],
          "poll invoke codex-worker",
          "test_dispatcher_scheduler.py test_dispatcher_scheduler_new_work.py test_codex_worker.py "
          "test_dispatcher_parity_new_work.py"),
    _rule("refine_executor_split", "Whether the Actions dispatcher or the Codex worker refines a story.", SCHEDULER,
          [(SCHEDULER, "choose_next"), (SCHEDULER, "codex_refine_due")],
          "poll invoke codex-worker",
          "test_codex_session_runbook.py test_dispatcher_scheduler.py test_dispatcher_parity_new_work.py"),
    _rule("executable_issue_type", "Whether an issue counts as a Story, Task or Bug.", ADMISSION,
          [(ADMISSION, "classify_executable_type")],
          "poll invoke resume codex-worker",
          "test_dispatcher_invoke_non_executable.sh test_dispatcher_facts_block.py test_dispatcher_admission.py"),
    _rule("executor_label_routing", "Which executor label decides a story and whether the dispatcher starts it.",
          ADMISSION, [(ADMISSION, "executor_labels")],
          "poll invoke resume",
          "test_dispatcher_invoke_non_executable.sh test_dispatcher_codex_pr_review.py test_dispatcher_admission.py"),
    _rule("review_path_routing", "A dispatcher /review session or the Codex review loop for a PR.", ADMISSION,
          [(ADMISSION, "review_path"), (ADMISSION, "REVIEW_EXECUTOR_ROUTING"), (ADMISSION, "CODEX_REVIEW_LOOP_ROUTING")],
          "poll invoke resume",
          "test_dispatcher_review_loop.py test_dispatcher_codex_pr_review.py test_dispatcher_admission.py "
          "test_dispatcher_parity_review_loop.py"),
    _rule("model_selection", "Which model runs a session.", INVOKE,
          [(INVOKE, "EXECUTOR_MODEL"), (INVOKE, "REFINE_TIER_BY_TYPE"), (INVOKE, "refine_executor_label")],
          "invoke resume",
          "test_dispatcher_codex_pr_review.py test_dispatcher_refine_session.py"),
    _rule("session_bounds", "The turn and wall-clock limits of a session.", INVOKE,
          [(INVOKE, "AGENT_MAX_TURNS"), (INVOKE, "AGENT_MAX_WALLCLOCK_SECONDS")],
          "invoke resume",
          "test_dispatcher_claude_session.py test_dispatcher_usage_limit_pause.py"),
    _rule("fix_round_due", "Whether the bookkeeping job's findings exist for the PR's current head; a tried round "
          "stays due and keeps its WIP place.", IN_FLIGHT,
          [(IN_FLIGHT, "decide_fix_round")],
          "poll invoke resume",
          "test_dispatcher_review_loop.py test_dispatcher_parity_review_loop.py test_dispatcher_rule_guard.py "
          "test_dispatcher_in_flight_facts.py test_dispatcher_conflict_round.py"),
    _rule("fix_round_attempt_once_per_head", "No second fix round on a head that was already tried, unless newer "
          "findings supersede the attempt.", IN_FLIGHT,
          [(IN_FLIGHT, "decide_fix_round")],
          "poll resume",
          "test_dispatcher_review_loop.py test_dispatcher_parity_review_loop.py test_dispatcher_rule_guard.py "
          "test_dispatcher_conflict_round.py test_dispatcher_marker_block.py"),
    _rule("fix_round_max", "Stop after `CODEX_FIX_ROUND_MAX` fix rounds with a resource blocker.", CONFLICT_ROUND,
          [(CONFLICT_ROUND, "decide_fix_round_limit")],
          "poll resume",
          "test_dispatcher_conflict_round.py test_dispatcher_review_loop.py test_dispatcher_po_blocker_notify.py "
          "test_dispatcher_parity_review_loop.py test_dispatcher_rule_guard.py"),
    _rule("no_push_round_expected", "Whether a fix round that pushed nothing is allowed.", SESSION_BLOCKER,
          [(SESSION_BLOCKER, "no_push_round_expected")],
          "invoke resume",
          "test_dispatcher_review_loop.py test_dispatcher_session_blocker.py test_dispatcher_parity_review_loop.py"),
    _rule("hand_off_pending", "Whether an earlier run left a hand-off to finish, matched by PR, not by head.",
          IN_FLIGHT,
          [(IN_FLIGHT, "hand_off_pending")],
          "poll resume",
          "test_dispatcher_in_flight.py test_dispatcher_in_flight_facts.py test_dispatcher_review_loop.py "
          "test_dispatcher_parity_review_loop.py test_dispatcher_rule_guard.py"),
    _rule("post_implement_outcome", "After /implement: no PR, a draft PR, a round that pushed nothing, or a hand-off, and what is posted for it (nothing, a fix-round attempt note, or a blocker).",
          SESSION_BLOCKER,
          [(SESSION_BLOCKER, "post_implement_outcome")],
          "invoke resume",
          "test_dispatcher_session_blocker.py test_dispatcher_review_loop.py test_dispatcher_parity_review_loop.py"),
    _rule("failed_step_blocker", "Which blocker the dispatcher posts after a failed step (conflict, mid-cycle, failed "
          "session): its type, text, condition, state and next step.", SESSION_BLOCKER,
          [(SESSION_BLOCKER, "blocker_declaration")],
          "invoke resume",
          "test_dispatcher_session_blocker.py test_dispatcher_next_step_blockers.py "
          "test_dispatcher_po_blocker_notify.py test_dispatcher_orchestration_matrix.py "
          "test_dispatcher_rule_guard.py"),
    _rule("failure_stop", "When repeated failed sessions stop the dispatcher, and what the failed session records and "
          "reports.", FAILURE_STOP,
          [(FAILURE_STOP, "_decide_check"), (FAILURE_STOP, "_decide_record")],
          "invoke resume",
          "test_dispatcher_failure_stop.py test_dispatcher_failure_stop_invoke.py "
          "test_dispatcher_orchestration_matrix.py test_dispatcher_rule_guard.py"),
    _rule("decision_blocker_notify", "Whether a decision-blocker or PO-blocker notification is due, and whether queued "
          "events are drained before the next story's run.", NOTIFY,
          [(NOTIFY, "decision_blocker_due"), (NOTIFY, "latest_decision_blocker"), (NOTIFY, "po_blocker_event"),
           (NOTIFY, "drain_due")],
          "invoke resume",
          "test_dispatcher_notify.py test_dispatcher_po_blocker_notify.py test_dispatcher_invoke_notifications.sh "
          "test_dispatcher_orchestration_matrix.py test_dispatcher_rule_guard.py"),
    _rule("closure_notify", "Whether a Feature closure confirmation or an Epic closure approval is due after a story finishes.",
          NOTIFY, [(NOTIFY, "closure_decision")],
          "invoke resume",
          "test_dispatcher_notify.py test_dispatcher_invoke_notifications.sh test_dispatcher_orchestration_matrix.py "
          "test_dispatcher_rule_guard.py"),
    # Callers of ``mergeability_word`` (#1124): ``pr_conflicts_with_main`` and ``pr_mergeability`` (INVOKE), through
    # ``hpw dispatcher conflict-round mergeability``.
    _rule("conflict_round_owed", "A conflict round, or tried, blocked, unknown or ownerless, for a review-loop PR.",
          CONFLICT_ROUND,
          [(CONFLICT_ROUND, "decide_conflict_round"), (CONFLICT_ROUND, "decide_outcome")],
          "poll resume",
          "test_dispatcher_conflict_round.py test_dispatcher_review_loop.py test_dispatcher_parity_review_loop.py "
          "test_dispatcher_rule_guard.py test_dispatcher_shared_reads.py test_dispatcher_rule_guard_patterns.py",
          patterns=MERGEABILITY_PATTERNS),
    _rule("merge_owner_evidence", "Whether the head carries the dispatcher's merge-owner marker.", MARKER,
          [(MARKER, "decide_merge_owner")],
          "poll resume",
          "test_dispatcher_marker_block.py test_dispatcher_parity_review_loop.py test_dispatcher_rule_guard.py "
          "test_dispatcher_in_merge_owner_missing.py test_dispatcher_conflict_round.py "
          "test_dispatcher_merge_script.py"),
    _rule("merge_step_outcome", "What follows the merge script: the merge confirmation, a blocker or a retry, and "
          "whether a completed merge carries its confirmation so cleanup may follow.", MERGE_STEP,
          [(MERGE_STEP, "decide_merge"), (MERGE_STEP, "decide_confirmation"), (MERGE_STEP, "po_merged_decision")],
          "resume",
          "test_dispatcher_merge_step.py test_dispatcher_invoke_merge_cleanup_scripts.py "
          "test_dispatcher_orchestration_matrix.py test_dispatcher_rule_guard.py"),
    _rule("merge_step_blocker", "What the dispatcher posts and logs for each merge outcome, each confirmation outcome "
          "and a merge-owner record that cannot be written.", MERGE_STEP,
          [(MERGE_STEP, "merge_post"), (MERGE_STEP, "decision_files_text"), (MERGE_STEP, "confirmation_post"),
           (MERGE_STEP, "owner_unwritten_post")],
          "invoke resume",
          "test_dispatcher_merge_step.py test_dispatcher_invoke_merge_cleanup_scripts.py "
          "test_dispatcher_in_merge_owner_missing.py test_dispatcher_orchestration_matrix.py "
          "test_dispatcher_rule_guard.py"),
    _rule("decision_documents", "Which changed files of a PR are decision documents (ADR-011) or lessons (spec #617), "
          "so the PO merges the PR personally.", MERGE_STEP,
          [(MERGE_STEP, "decision_documents")],
          "invoke resume",
          "test_dispatcher_merge_script.py test_dispatcher_merge_step.py test_dispatcher_rule_guard_patterns.py "
          "test_refine_decision_document_pr.py",
          patterns=DECISION_DOCUMENT_PATTERNS, exceptions=DECISION_DOCUMENT_EXCEPTIONS),
    _rule("merge_hold", "Whether the PO's merge-hold label on any issue, open or closed, holds the dispatcher's merge "
          "right now, and which hold is named.", MERGE_HOLD,
          [(MERGE_HOLD, "decide_hold"), (MERGE_HOLD, "standing_since")],
          "invoke resume",
          "test_dispatcher_merge_hold.py test_dispatcher_merge_script.py test_dispatcher_merge_step.py "
          "test_dispatcher_invoke_merge_cleanup_scripts.py"),
    _rule("merge_hold_reminder", "Whether a merge hold that held a PR has been on for 4 hours, so the PO gets one Slack "
          "reminder per hold (key merge_hold_reminder:<issue>:<since>), and when that reminder is resolved.",
          MERGE_HOLD_REMINDER, [(MERGE_HOLD_REMINDER, "reminder_due")],
          "invoke resume",
          "test_dispatcher_merge_hold_reminder.py test_dispatcher_notify_retry.sh "
          "test_slack_notify_merge_hold_reminder.sh"),
    _rule("cleanup_outcome", "What follows a failed cleanup (the closing summary is on the story, only its pending copy "
          "is and the label leads a later run back, or nothing is and the failure is counted), and which labelled "
          "stories' pending summaries are retried and when the label comes off.", CLEANUP_RETRY,
          [(CLEANUP_RETRY, "decide_cleanup"), (CLEANUP_RETRY, "cleanup_retry_issues"),
           (CLEANUP_RETRY, "decide_cleanup_retry")],
          "resume",
          "test_dispatcher_cleanup_retry.py test_dispatcher_invoke_merge_cleanup_scripts.py "
          "test_dispatcher_orchestration_matrix.py test_dispatcher_rule_guard.py"),
    _rule("attempt_once_per_head", "No second /merge or /review session on the same head.", MARKER,
          [(MARKER, "attempt_marker")],
          "resume",
          "test_dispatcher_marker_block.py test_dispatcher_codex_pr_review.py "
          "test_dispatcher_invoke_merge_cleanup_scripts.py"),
    _rule("marker_holds", "Whether a dispatcher marker holds: the newest own marker by `created_at`, not lifted by a "
          "later PO `/unblock` or cancelled by a later own cancel marker.", MARKER,
          [(MARKER, "decide_holds")],
          "poll invoke resume",
          "test_dispatcher_marker_block.py test_dispatcher_marker_shims.sh test_dispatcher_parity_review_loop.py "
          "test_dispatcher_conflict_round.py test_dispatcher_rule_guard.py"),
    # Callers of ``newest_run`` (#1124), each keeping its own question about the run: in_flight.py
    # ``green_completed_at`` and session_blocker.py ``_pytest_pending``.
    _rule("pytest_check_green", "Hand off only when the `pytest` check passed on the head.", CONFLICT_ROUND,
          [(CONFLICT_ROUND, "checks_value"), (CONFLICT_ROUND, "pytest_green")],
          "resume",
          "test_dispatcher_conflict_round.py test_merge_gate_summary.py test_dispatcher_parity_review_loop.py "
          "test_dispatcher_rule_guard.py test_dispatcher_shared_reads.py test_dispatcher_rule_guard_patterns.py",
          patterns=NEWEST_RUN_PATTERNS, exceptions=NEWEST_RUN_EXCEPTIONS),
    _rule("draft_ready_signal", "A draft PR means implementing; a ready PR means review, merge or the review queue. A draft PR is continued after a failed session or a silent stop and holds no WIP place while no session works on it (#578).",
          IN_FLIGHT,
          [(IN_FLIGHT, "plan_in_flight")],
          "poll invoke resume codex-worker",
          "test_dispatcher_in_flight.py test_dispatcher_status.py test_codex_reserve.py "
          "test_dispatcher_parity_in_flight.py"),
    # Callers (#1122): ``decide_open_blocker`` in session_blocker.py ``open_session_blocker``, status.py
    # ``other_blocker_open``, facts.py ``decision_blocker``, ``dependency_blocker`` and ``other_blocker``, notify.py
    # ``latest_decision_blocker`` and codex_review_bookkeeping.py ``open_decision_blocker``; ``read_declaration`` alone
    # in notify.py (``scan``), in_flight.py ``failed_session_unblocked`` and implement_answer.py.
    _rule("open_blocker", "Whether a story has an open Blocked Declaration.", SESSION_BLOCKER,
          [(SESSION_BLOCKER, "decide_open_blocker")],
          "poll invoke resume codex-worker",
          "test_dispatcher_session_blocker.py test_dispatcher_parity_in_flight.py test_dispatcher_rule_guard.py "
          "test_dispatcher_facts_block.py test_dispatcher_status.py test_dispatcher_conflict_round.py "
          "test_dispatcher_in_flight.py test_dispatcher_open_blocker_entries.py",
          patterns=OPEN_BLOCKER_PATTERNS, exceptions=OPEN_BLOCKER_EXCEPTIONS),
    # Callers of ``po_unblocks`` (#1119), each keeping only its own question: ``_po_unblocked_after`` (write.py;
    # marker.py, in_flight.py, session_blocker.py), notify.py ``_po_unblock_after``, failure_stop.py
    # ``_first_unblock``, facts.py ``_unblock_times``, implement_answer.py ``candidate_answer``,
    # codex_review_bookkeeping.py ``open_decision_blocker`` (through ``decide_open_blocker``, #1122) and marker.py
    # ``decide_po_unblock`` (#1121).
    _rule("po_unblock", "Whether a standalone PO `/unblock` line after a time lifts a blocker or marker.", WRITE,
          [(WRITE, "po_unblocks"), (WRITE, "_po_unblocked_after")],
          "poll invoke resume codex-worker",
          "test_dispatcher_po_unblock_rule.py test_dispatcher_notify_unblock_entry.py test_dispatcher_po_login_env.py "
          "test_dispatcher_marker_block.py test_dispatcher_in_flight.py test_dispatcher_invoke_resume.sh",
          "", patterns=PO_UNBLOCK_PATTERNS),
    # Callers of ``trusted_logins`` (#1124): marker.py ``resolve_logins`` and ``whoami`` (``resolve_dispatcher_login``
    # in INVOKE takes the list from whoami), codex_worker.py and codex_worker_queue.py.
    _rule("trusted_marker_logins", "Which accounts' dispatcher markers count: the dispatcher's own, the App's and the "
          "`PROJECT_TOKEN` account's.", WRITE,
          [(WRITE, "trusted_logins")],
          "poll invoke resume codex-worker",
          "test_dispatcher_shared_reads.py test_dispatcher_marker_block.py test_dispatcher_marker_shims.sh "
          "test_dispatcher_rule_guard_patterns.py",
          "", patterns=TRUSTED_LOGINS_PATTERNS),
    _rule("stale_spec_gate", "No session for a story whose spec record is stale.", SCHEDULER,
          [(SCHEDULER, "choose_next"), (SCHEDULER, "spec_record_gate")],
          "poll invoke resume codex-worker",
          "test_dispatcher_in_flight.py test_dispatcher_in_flight_facts.py test_dispatcher_scheduler.py "
          "test_dispatcher_parity_in_flight.py test_dispatcher_rule_guard.py "
          "test_codex_worker_refine_after_unblock.py"),
    _rule("refine_after_unblock", "A story in flight whose refinement is older than the PO's /unblock is refined "
          "again, and no session but that refinement starts for it until one after the /unblock passes.", SCHEDULER,
          [(SCHEDULER, "choose_next"), (SCHEDULER, "refine_after_unblock_gate")],
          "poll invoke resume codex-worker",
          "test_dispatcher_scheduler_unblocked.py test_dispatcher_in_flight_resume.py "
          "test_dispatcher_parity_in_flight.py test_dispatcher_rule_guard.py "
          "test_codex_worker_refine_after_unblock.py"),
    _rule("implement_answer", "Whether the PO's /unblock answers a decision blocker /implement declared on a story "
          "with a draft PR: the story keeps its refinement (no summary-before-unblock) and its draft is continued "
          "with the reason decision.",
          IMPLEMENT_ANSWER,
          [(IMPLEMENT_ANSWER, "candidate_answer"), (IMPLEMENT_ANSWER, "decide_implement_answer"),
           (IMPLEMENT_ANSWER, "read_implement_answer")],
          "poll invoke resume codex-worker",
          "test_dispatcher_implement_answer.py test_dispatcher_implement_answer_entries.py "
          "test_dispatcher_rule_guard.py"),
    _rule("resume_gate", "Whether the resume pass may start a fix round, conflict round, /review or /merge for an "
          "in-flight story: not an executable story, no known executor label, unreadable facts, a stale spec record, "
          "a refinement older than the PO's /unblock.",
          IN_FLIGHT,
          [(IN_FLIGHT, "resume_gate")],
          "resume codex-worker",
          "test_dispatcher_in_flight_facts.py test_dispatcher_parity_in_flight.py test_dispatcher_rule_guard.py "
          "test_dispatcher_invoke_resume.sh test_codex_worker_refine_after_unblock.py"),
    _rule("resume_step", "Which resume step runs for an in-flight row, with which command and arguments, and in "
          "which order the resume pass runs them (merge, finish, fix round, continue draft, hand-off, review).",
          IN_FLIGHT,
          [(IN_FLIGHT, "resume_rows"), (IN_FLIGHT, "RESUME_STEPS")],
          "poll resume",
          "test_dispatcher_in_flight.py test_dispatcher_in_flight_facts.py test_dispatcher_rule_guard.py "
          "test_dispatcher_invoke_resume.sh"),
    _rule("resume_branch", "Which branch the fix-round and continue-draft resume steps run for an in-flight row, "
          "and with which arguments (fix round: over the maximum, already tried, or start; continue: no single "
          "executor label, or start).",
          IN_FLIGHT,
          [(IN_FLIGHT, "fix_round_branch"), (IN_FLIGHT, "continue_branch")],
          "poll resume",
          "test_dispatcher_in_flight.py test_dispatcher_rule_guard.py test_dispatcher_review_loop.py "
          "test_dispatcher_continue_draft.py test_dispatcher_orchestration_matrix.py"),
    _rule("review_branch", "Which branch the review resume step runs for an in-flight row, and with which arguments "
          "(the Codex review loop's conflict check, no single executor label, no review path, or /review).",
          IN_FLIGHT,
          [(IN_FLIGHT, "review_branch")],
          "poll resume",
          "test_dispatcher_in_flight.py test_dispatcher_rule_guard.py test_dispatcher_codex_pr_review.py "
          "test_dispatcher_parity_in_flight.py test_dispatcher_orchestration_matrix.py"),
    _rule("codex_claim_lease", "Whether the Codex worker's claim on a story is held, expired or retried.",
          CODEX_WORKER_STATE,
          [(CODEX_WORKER_STATE, "derive_state"), (CODEX_WORKER_STATE, "DEFAULT_LEASE_MINUTES"),
           (CODEX_WORKER_STATE, "DEFAULT_RETRY_MINUTES")],
          "codex-worker",
          "test_codex_worker.py"),
    _rule("codex_resume_branch", "Whether the Codex worker resumes an existing branch or PR for a story.",
          CODEX_WORKER,
          [(CODEX_WORKER, "resolve_resume")],
          "codex-worker",
          "test_codex_worker.py"),
    _rule("codex_eligibility_reserve", "Whether the Codex worker may start a session given the Codex windows.",
          CODEX_RESERVE,
          [(CODEX_RESERVE, "below_reserve")],
          "codex-worker",
          "test_codex_reserve.py"),
    _rule("codex_new_work", "Whether a story is new Codex work: it has no `codex/issue-<n>-*` branch yet.",
          CODEX_RESERVE,
          [(CODEX_RESERVE, "is_new_work")],
          "codex-worker",
          "test_codex_reserve.py test_dispatcher_parity_codex.py"),
    _rule("codex_review_queue", "How many ready Codex PRs (`codex/issue-<n>-*`) wait for a Claude review of their head.",
          CODEX_RESERVE,
          [(CODEX_RESERVE, "waiting_codex_prs")],
          "codex-worker",
          "test_codex_reserve.py test_dispatcher_parity_in_flight.py"),
    _rule("claude_allowance_usage_gate", "Whether a Claude session may start, given the usage limit and allowance, "
          "and what a refusal and a pause at a provider usage limit leave on the story.",
          USAGE_GATE,
          [(USAGE_GATE, "decide_allowance"), (USAGE_GATE, "decide_usage_limit"), (USAGE_GATE, "decide_pause"),
           (USAGE_GATE, "limit_stop")],
          "invoke resume",
          "test_dispatcher_usage_gate.py test_dispatcher_allowance_invoke.py test_dispatcher_usage_limit.py "
          "test_dispatcher_usage_limit_pause.py test_dispatcher_orchestration_matrix.py test_dispatcher_rule_guard.py"),
    _rule("evidence_retry_max", "How many times an unwritten evidence comment is retried before a blocker, and when a "
          "failed evidence write is retried or given up.", WRITE,
          [(WRITE, "DEFAULT_EVIDENCE_RETRY_MAX"), (WRITE, "EVIDENCE_RETRY_MAX"), (WRITE, "retry_pending"),
           (WRITE, "record_failure"), (WRITE, "unwritable_alert")],
          "resume",
          "test_dispatcher_evidence_unwritable.py test_dispatcher_write_block.py "
          "test_dispatcher_orchestration_matrix.py test_dispatcher_rule_guard.py test_dispatcher_parity_codex.py"),
    _rule("missing_parent_note", "Whether an open story, task or bug with no `Parent epic:` or `Feature group:` line "
          "gets the placement comment, and that the comment and the `no-feature` note are written once per issue together.",
          MISSING_PARENT_NOTE,
          [(MISSING_PARENT_NOTE, "HELD_MARKERS")],
          "issue-event",
          "test_dispatcher_missing_parent_note.py test_dispatcher_no_feature_note.py "
          "test_issue_parent_note_workflow.py test_dispatcher_rule_guard.py"),
)
