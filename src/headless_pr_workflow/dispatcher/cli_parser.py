"""The ``hpw dispatcher`` argument parser: every block, its operations and their arguments."""

from __future__ import annotations

import argparse

from . import notify
from . import trial
from .marker import ATTEMPT_KINDS, AUTHORS, DEFAULT_AUTHOR
from .write import DEFAULT_ATTEMPTS
from .cli_common import _issue_list, _Parser, _positive


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="hpw dispatcher", add_help=False)
    blocks = parser.add_subparsers(dest="block", parser_class=_Parser)
    write = blocks.add_parser("write", add_help=False)
    operations = write.add_subparsers(dest="operation", parser_class=_Parser)

    def common(sub: argparse.ArgumentParser, *, attempts: bool = True) -> None:
        sub.add_argument("--repo", required=True)
        if attempts:
            sub.add_argument("--attempts", type=_positive, default=DEFAULT_ATTEMPTS)
        sub.add_argument("--dry-run", action="store_true")

    comment = operations.add_parser("comment", add_help=False)
    comment.add_argument("--number", type=_positive, required=True)
    comment.add_argument("--body-file", required=True)
    comment.add_argument("--evidence-item")
    comment.add_argument("--evidence-head")
    common(comment)

    board = operations.add_parser("board-status", add_help=False)
    board.add_argument("--issue", type=_positive, required=True)
    board.add_argument("--status", required=True)
    common(board)

    label = operations.add_parser("label", add_help=False)
    label.add_argument("--number", type=_positive, required=True)
    action = label.add_mutually_exclusive_group(required=True)
    action.add_argument("--add")
    action.add_argument("--remove")
    common(label)

    pending = operations.add_parser("retry-pending", add_help=False)
    pending.add_argument("--target", type=_positive, required=True)
    pending.add_argument("--item", required=True)
    pending.add_argument("--ref", required=True)
    pending.add_argument("--story", type=_positive, required=True)
    pending.add_argument("--expected-head")
    common(pending, attempts=False)

    alert = operations.add_parser("unwritable-alert", add_help=False)
    alert.add_argument("--story", type=_positive, required=True)
    alert.add_argument("--title", default="")
    alert.add_argument("--item", required=True)
    alert.add_argument("--ref", required=True)
    alert.add_argument("--target", type=_positive, required=True)
    alert.add_argument("--since", default="")
    alert.add_argument("--kind", required=True, choices=["payload", "merge-gate", "cleanup-summary"])
    alert.add_argument("--text", default="")
    alert.add_argument("--repo", required=True)
    alert.add_argument("--dry-run", action="store_true")  # accepted: the command never writes

    failure = operations.add_parser("record-failure", add_help=False)
    failure.add_argument("--story", type=_positive, required=True)
    failure.add_argument("--item", required=True)
    failure.add_argument("--ref", required=True)
    failure.add_argument("--what", required=True)
    common(failure, attempts=False)

    facts = blocks.add_parser("facts", add_help=False)
    facts_ops = facts.add_subparsers(dest="operation", parser_class=_Parser)
    f_read = facts_ops.add_parser("read", add_help=False)
    f_read.add_argument("--repo", required=True)
    f_read.add_argument("--epic", type=_positive)
    f_read.add_argument("--dry-run", action="store_true")  # accepted: the command never writes

    scheduler = blocks.add_parser("scheduler", add_help=False)
    scheduler_ops = scheduler.add_subparsers(dest="operation", parser_class=_Parser)
    s_next = scheduler_ops.add_parser("next", add_help=False)
    s_next.add_argument("--repo", required=True)
    s_next.add_argument("--facts-file")
    s_next.add_argument("--in-implementation", type=_issue_list, default=[])
    s_next.add_argument("--in-flight", type=_issue_list, default=[])
    s_next.add_argument("--exclude", type=_issue_list, default=[])
    s_next.add_argument("--dry-run", action="store_true")  # accepted: the command never writes

    session_blocker = blocks.add_parser("session-blocker", add_help=False)
    session_blocker_ops = session_blocker.add_subparsers(dest="operation", parser_class=_Parser)
    sb_read = session_blocker_ops.add_parser("read", add_help=False)
    sb_read.add_argument("--repo", required=True)
    sb_read.add_argument("--issue", type=_positive, required=True)
    sb_read.add_argument("--pr", type=_positive, default=None)  # also read the PR's comments (turn-budget hand-off, #813)
    sb_read.add_argument("--dry-run", action="store_true")  # accepted: the command never writes
    # The one open-blocker rule (#646): ``decide`` over comments already read, ``open`` over the story's comments.
    sb_decide = session_blocker_ops.add_parser("decide", add_help=False)
    sb_decide.add_argument("--input", default="-")  # one JSON array of comments, all authors; "-" reads stdin
    sb_open = session_blocker_ops.add_parser("open", add_help=False)
    sb_open.add_argument("--repo", required=True)
    sb_open.add_argument("--issue", type=_positive, required=True)
    # The outcome after /implement (#709): reads the facts hand_off_to_codex_review_loop collected (one JSON object) from stdin.
    session_blocker_ops.add_parser("outcome", add_help=False)
    # The blocker after a failed step (#684): the Blocked Declaration to post, from the facts the caller passes (no repository; an optional --repo reads the issue's Feature, Epic and Found under, #1110).
    sb_declare = session_blocker_ops.add_parser("declare", add_help=False)
    sb_declare.add_argument("--kind", required=True)
    sb_declare.add_argument("--issue", type=_positive, required=True)
    sb_declare.add_argument("--title", required=True)
    sb_declare.add_argument("--declared-by", required=True)
    for part in ("type", "step", "marker", "reason", "unblocked-when", "state", "ns-command", "ns-number", "ns-where",
                 "ns-then", "draft-pr", "executor", "repo"):  # draft-pr, executor: a stopped dispatcher draft (#880)
        sb_declare.add_argument(f"--{part}", default="")
    for sb_rule in (sb_decide, sb_open):
        sb_rule.add_argument("--type", action="append", dest="types", default=None)  # repeatable; none: all five
        sb_rule.add_argument("--any-type", action="store_true")  # every declaration, with or without a Type: line
        sb_rule.add_argument("--exclude-declarer", action="append", default=[])
        sb_rule.add_argument("--po-login", default=None)
        sb_rule.add_argument("--bot", default="")
        sb_rule.add_argument("--head", default="")
        sb_rule.add_argument("--refine-pass-at", default="")
        sb_rule.add_argument("--dry-run", action="store_true")  # accepted: the command never writes

    # The merge-step outcome (#681): what follows the merge script's exit code, and what is posted for it (#778).
    merge_step_block = blocks.add_parser("merge-step", add_help=False)
    merge_step_ops = merge_step_block.add_subparsers(dest="operation", parser_class=_Parser)
    ms_merge = merge_step_ops.add_parser("merge", add_help=False)
    ms_merge.add_argument("--repo", required=True)
    ms_merge.add_argument("--pr", type=_positive, required=True)
    ms_merge.add_argument("--merge-rc", type=int, required=True)
    ms_merge.add_argument("--issue", type=int, default=0)
    ms_merge.add_argument("--head", default="")
    ms_merge.add_argument("--files-from", default="")
    ms_merge.add_argument("--log-prefix", default="")
    ms_confirm = merge_step_ops.add_parser("confirmation", add_help=False)
    ms_confirm.add_argument("--repo", required=True)
    ms_confirm.add_argument("--pr", type=_positive, required=True)
    ms_confirm.add_argument("--issue", type=_positive, required=True)
    ms_confirm.add_argument("--retry-rc", type=int, required=True)
    ms_confirm.add_argument("--log-prefix", default="")
    ms_owner = merge_step_ops.add_parser("owner", add_help=False)
    ms_owner.add_argument("--repo", required=True)
    ms_owner.add_argument("--issue", type=_positive, required=True)
    ms_owner.add_argument("--pr", type=_positive, required=True)
    ms_owner.add_argument("--head", required=True)
    ms_owner.add_argument("--cause", default="")
    ms_owner.add_argument("--log-prefix", default="")
    ms_documents = merge_step_ops.add_parser("decision-documents", add_help=False)  # the one rule (#1125)
    ms_documents.add_argument("--input", default="-")  # the changed paths, one per line; "-" reads stdin
    ms_hold = merge_step_ops.add_parser("hold", add_help=False)  # the PO's merge hold (#1225), read live
    ms_hold.add_argument("--repo", required=True)
    ms_hold.add_argument("--json", action="store_true")  # accepted: the answer is always one JSON line

    # The cleanup outcome and the cleanup retry (#754).
    cleanup_block = blocks.add_parser("cleanup-retry", add_help=False)
    cleanup_ops = cleanup_block.add_subparsers(dest="operation", parser_class=_Parser)
    cr_outcome = cleanup_ops.add_parser("outcome", add_help=False)
    cr_outcome.add_argument("--repo", required=True)
    cr_outcome.add_argument("--issue", type=_positive, required=True)
    cr_outcome.add_argument("--label-rc", type=int, default=None)
    cr_list = cleanup_ops.add_parser("list", add_help=False)
    cr_list.add_argument("--repo", required=True)
    cr_retry = cleanup_ops.add_parser("retry", add_help=False)
    cr_retry.add_argument("--repo", required=True)
    cr_retry.add_argument("--retry-rc", type=int, required=True)

    # The usage-limit pause and the subscription allowance gate (#682): the facts are one JSON object on stdin.
    gate_block = blocks.add_parser("usage-gate", add_help=False)
    gate_ops = gate_block.add_subparsers(dest="operation", parser_class=_Parser)
    gate_ops.add_parser("limit-stop", add_help=False).add_argument("--events", required=True)  # no repository (#713)
    for gate_operation in ("allowance", "usage-limit", "pause"):
        gate_ops.add_parser(gate_operation, add_help=False).add_argument("--repo", required=True)

    # The one merge-gate rule (#629): ``decide`` over merge-gate-summary output already read, ``read`` over the PR now.
    merge_gates = blocks.add_parser("merge-gates", add_help=False)
    merge_gates_ops = merge_gates.add_subparsers(dest="operation", parser_class=_Parser)
    mg_decide = merge_gates_ops.add_parser("decide", add_help=False)
    # scripts/merge-gate-summary's stdout ("-" reads stdin); the caller counts a script exit above 1 as unreadable.
    mg_decide.add_argument("--input", default="-")
    mg_read = merge_gates_ops.add_parser("read", add_help=False)
    mg_read.add_argument("--repo", required=True)
    mg_read.add_argument("--pr", type=_positive, required=True)
    for mg_rule in (mg_decide, mg_read):
        mg_rule.add_argument("--head", required=True)  # the PR's current head SHA
        mg_rule.add_argument("--dry-run", action="store_true")  # accepted: the command never writes

    in_flight = blocks.add_parser("in-flight", add_help=False)
    in_flight_ops = in_flight.add_subparsers(dest="operation", parser_class=_Parser)
    i_plan = in_flight_ops.add_parser("plan", add_help=False)
    i_plan.add_argument("--repo", required=True)
    i_plan.add_argument("--input", required=True)
    i_plan.add_argument("--dispatcher", default="")
    i_plan.add_argument("--bookkeeping", default="")
    i_plan.add_argument("--continue-after-minutes", type=int, default=60)
    i_plan.add_argument("--fix-round-max", default="")  # CODEX_FIX_ROUND_MAX; empty: the default (#683)
    i_plan.add_argument("--now", default="")  # an ISO time, for tests; default: the clock
    i_plan.add_argument("--dry-run", action="store_true")  # accepted: the command never writes
    i_linked = in_flight_ops.add_parser("linked", add_help=False)
    i_linked.add_argument("--repo", required=True)
    i_linked.add_argument("--input", required=True)  # {"issues", "open", "closed"}; "-" reads stdin
    i_fix = in_flight_ops.add_parser("fix-round", add_help=False)  # the fix-round rule (#630)
    i_fix.add_argument("--input", default="-")  # {"pr", "story_comments", "pr_comments"}; "-" reads stdin
    i_fix.add_argument("--dispatcher", default="")
    i_fix.add_argument("--bookkeeping", default="")
    i_fix.add_argument("--po-login", default=None)
    i_gate = in_flight_ops.add_parser("gate", add_help=False)  # the resume gate (#773)
    i_gate.add_argument("--input", default="-")  # {"labels", "native"} and/or {"facts"}; "-" reads stdin
    i_gate.add_argument("--issue", type=_positive, required=True)
    i_gate.add_argument("--executors", default="")  # the known executor: label suffixes, space-separated
    i_hand = in_flight_ops.add_parser("hand-off", add_help=False)  # the pending hand-off rule (#648)
    i_hand.add_argument("--input", default="-")  # {"pr", "story_comments"}; "-" reads stdin
    i_hand.add_argument("--dispatcher", default="")
    i_hand.add_argument("--po-login", default=None)
    i_repeat = in_flight_ops.add_parser("repeat-pass", add_help=False)  # the repeated resume pass (#1216)
    i_repeat.add_argument("--repo", required=True)  # the run's repository, checked like plan's; nothing is read
    i_repeat.add_argument("--end", required=True)  # finished, skip or failed: how the run's last story ended
    i_repeat.add_argument("--dry-run", choices=("true", "false"), default="false")  # the run's DRY_RUN
    i_repeat.add_argument("--scheduled", choices=("true", "false"), default="true")  # no --issue: the run's SCHEDULED

    conflict = blocks.add_parser("conflict-round", add_help=False)  # the conflict-round rule (#683)
    conflict_ops = conflict.add_subparsers(dest="operation", parser_class=_Parser)
    c_decide = conflict_ops.add_parser("decide", add_help=False)
    c_decide.add_argument("--dispatcher", default="")
    c_decide.add_argument("--bookkeeping", default="")
    c_decide.add_argument("--po-login", default=None)
    c_outcome = conflict_ops.add_parser("outcome", add_help=False)
    c_outcome.add_argument("--session-rc", type=int, required=True)
    c_pytest = conflict_ops.add_parser("pytest", add_help=False)
    c_pytest.add_argument("--head", required=True)
    c_max = conflict_ops.add_parser("fix-round-max", add_help=False)
    c_max.add_argument("--max", default="")  # CODEX_FIX_ROUND_MAX; empty: the default
    c_merge = conflict_ops.add_parser("mergeability", add_help=False)  # conflicting, unknown or clean (#1124)
    for c_rule in (c_decide, c_outcome, c_pytest, c_max, c_merge):
        c_rule.add_argument("--input", default="-")  # the facts as JSON; "-" reads stdin

    board_block = blocks.add_parser("board", add_help=False)  # the start-of-run board check (#779)
    board_ops = board_block.add_subparsers(dest="operation", parser_class=_Parser)
    board_ops.add_parser("check", add_help=False).add_argument("--repo", required=True)

    rate_limit_block = blocks.add_parser("rate-limit", add_help=False)  # the GitHub-quota stop line (#812)
    rate_limit_ops = rate_limit_block.add_subparsers(dest="operation", parser_class=_Parser)
    rl_report = rate_limit_ops.add_parser("report", add_help=False)  # the failed call's error text is stdin
    rl_report.add_argument("--step", required=True)
    rl_report.add_argument("--detail", default="")

    status = blocks.add_parser("status", add_help=False)
    status_ops = status.add_subparsers(dest="operation", parser_class=_Parser)
    st_read = status_ops.add_parser("read", add_help=False)
    st_read.add_argument("--repo", required=True)
    st_read.add_argument("--epic", type=_positive)
    st_read.add_argument("--dry-run", action="store_true")  # accepted: the command never writes
    st_sync = status_ops.add_parser("sync", add_help=False)
    st_sync.add_argument("--repo", required=True)
    st_sync.add_argument("--epic", type=_positive)
    st_sync.add_argument("--attempts", type=_positive, default=DEFAULT_ATTEMPTS)
    st_sync.add_argument("--dry-run", action="store_true")

    marker = blocks.add_parser("marker", add_help=False)
    marker_ops = marker.add_subparsers(dest="operation", parser_class=_Parser)

    def author_arg(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--author", choices=AUTHORS, default=DEFAULT_AUTHOR)

    m_write = marker_ops.add_parser("write", add_help=False)
    m_write.add_argument("--number", type=_positive, required=True)
    m_write.add_argument("--action", required=True)
    m_write.add_argument("--field", action="append", default=[])
    m_write.add_argument("--body-file")
    m_write.add_argument("--once", action="store_true")
    common(m_write)

    m_holds = marker_ops.add_parser("holds", add_help=False)
    m_holds.add_argument("--number", type=_positive, required=True)
    m_holds.add_argument("--marker", required=True)
    m_holds.add_argument("--cancel", default="")
    author_arg(m_holds)
    common(m_holds, attempts=False)

    m_decide = marker_ops.add_parser("decide", add_help=False)  # marker holds over comments already read (#628)
    m_decide.add_argument("--login", required=True)
    m_decide.add_argument("--marker", required=True)
    m_decide.add_argument("--cancel", default="")
    m_decide.add_argument("--po-login", default=None)
    m_decide.add_argument("--input", default="-")  # one JSON array of comments, all authors; "-" reads stdin

    m_unblock = marker_ops.add_parser("po-unblock", add_help=False)  # the PO's /unblock over comments already read (#1121)
    m_unblock.add_argument("--since", required=True)
    m_unblock.add_argument("--po-login", default=None)
    m_unblock.add_argument("--input", default="-")  # one JSON array of comments; "-" reads stdin

    m_owner = marker_ops.add_parser("merge-owner", add_help=False)  # merge-owner evidence for a head (#647)
    m_owner.add_argument("--pr", type=_positive, required=True)
    m_owner.add_argument("--head", default="")  # empty: the PR's current head is read
    common(m_owner, attempts=False)

    m_owner_decide = marker_ops.add_parser("merge-owner-decide", add_help=False)  # over comments already read
    m_owner_decide.add_argument("--login", required=True)
    m_owner_decide.add_argument("--pr", type=_positive, required=True)
    m_owner_decide.add_argument("--head", required=True)
    m_owner_decide.add_argument("--input", default="-")  # one JSON array of the PR's comments; "-" reads stdin

    m_attempt = marker_ops.add_parser("attempt", add_help=False)  # the per-head attempt marker text (#710)
    m_attempt.add_argument("--kind", choices=ATTEMPT_KINDS, required=True)
    m_attempt.add_argument("--pr", type=_positive, required=True)
    m_attempt.add_argument("--head", required=True)

    marker_ops.add_parser("po-login", add_help=False)  # the configured or default PO login (#710)

    m_list = marker_ops.add_parser("list", add_help=False)
    m_list.add_argument("--number", type=_positive, required=True)
    m_list.add_argument("--marker", default="")
    author_arg(m_list)
    common(m_list, attempts=False)

    m_who = marker_ops.add_parser("whoami", add_help=False)
    common(m_who, attempts=False)

    failure = blocks.add_parser("failure-stop", add_help=False)
    failure_ops = failure.add_subparsers(dest="operation", parser_class=_Parser)
    f_check = failure_ops.add_parser("check", add_help=False)
    f_check.add_argument("--json", action="store_true")  # accepted: the output is always one JSON line
    common(f_check, attempts=False)
    f_record = failure_ops.add_parser("record", add_help=False)
    f_record.add_argument("--issue", type=_positive, required=True)
    f_record.add_argument("--step", required=True)
    f_record.add_argument("--run-url", required=True)
    f_record.add_argument("--json", action="store_true")
    common(f_record, attempts=False)

    state = blocks.add_parser("state", add_help=False)
    state_ops = state.add_subparsers(dest="operation", parser_class=_Parser)
    s_read = state_ops.add_parser("read", add_help=False)
    s_read.add_argument("--name", required=True)
    s_read.add_argument("--repo", default="")
    s_write = state_ops.add_parser("write", add_help=False)
    s_write.add_argument("--name", required=True)
    s_write.add_argument("--data-file", required=True)
    s_write.add_argument("--repo", default="")
    s_write.add_argument("--dry-run", action="store_true")
    s_lock = state_ops.add_parser("lock", add_help=False)
    s_lock.add_argument("--name", required=True)
    s_lock.add_argument("--repo", default="")
    s_lock.add_argument("command", nargs=argparse.REMAINDER)
    s_pending = state_ops.add_parser("read-pending", add_help=False)
    s_pending.add_argument("--number", type=_positive, required=True)
    s_pending.add_argument("--item", required=True)
    s_pending.add_argument("--expected-head")
    common(s_pending, attempts=False)

    worker = blocks.add_parser("codex-worker", add_help=False)
    worker_ops = worker.add_subparsers(dest="operation", parser_class=_Parser)
    w_claim = worker_ops.add_parser("claim", add_help=False)
    w_claim.add_argument("--owner", default=None)
    w_claim.add_argument("--run", default=None)
    common(w_claim, attempts=False)

    def attempt_args(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--issue", type=_positive, required=True)
        sub.add_argument("--attempt", type=_positive, required=True)
        sub.add_argument("--run", required=True)
        common(sub, attempts=False)

    w_progress = worker_ops.add_parser("progress", add_help=False)
    w_progress.add_argument("--branch", required=True)
    w_progress.add_argument("--head", required=True)
    w_progress.add_argument("--pr", type=_positive)
    attempt_args(w_progress)
    w_finish = worker_ops.add_parser("finish", add_help=False)
    w_finish.add_argument("--result", choices=("done", "wait"), required=True)
    w_finish.add_argument("--reason")
    w_finish.add_argument("--head")
    w_finish.add_argument("--until")
    attempt_args(w_finish)
    w_status = worker_ops.add_parser("status", add_help=False)
    w_status.add_argument("--repo", required=True)
    w_status.add_argument("--dry-run", action="store_true")  # accepted: the command never writes
    catch_all = blocks.add_parser("catch-all", add_help=False)
    catch_all_ops = catch_all.add_subparsers(dest="operation", parser_class=_Parser)
    catch_all_ops.add_parser("numbers", add_help=False)
    note = blocks.add_parser("no-feature-note", add_help=False)  # the no-feature note (#616)
    note.set_defaults(operation="note")
    note.add_argument("--repo", required=True)
    note.add_argument("--scheduler-file", default="-")  # the scheduler's JSON; "-" is stdin
    note.add_argument("--dry-run", action="store_true")
    note.add_argument("--json", action="store_true")
    age = blocks.add_parser("catch-all-age", add_help=False)  # the catch-all age block (#1013)
    age.set_defaults(operation="list")
    age.add_argument("--repo", required=True)
    age.add_argument("--dry-run", action="store_true")  # with --queue it only logs the registrations
    age.add_argument("--queue", action="store_true")  # register a catch_all_wait event per item over 5 days (#1014)
    age.add_argument("--json", action="store_true")
    parent_note = blocks.add_parser("missing-parent-note", add_help=False)  # the missing-placement comment (#699)
    parent_note.set_defaults(operation="note")
    parent_note.add_argument("--repo", required=True)
    parent_note.add_argument("--issue", type=_positive, required=True)
    parent_note.add_argument("--dry-run", action="store_true")
    parent_note.add_argument("--json", action="store_true")
    # The decision-blocker and PO-blocker notifications (#771): which event is due, from comments the caller read.
    notify_block = blocks.add_parser("notify", add_help=False)
    notify_ops = notify_block.add_subparsers(dest="operation", parser_class=_Parser)
    n_decision = notify_ops.add_parser("decision-blocker", add_help=False)
    n_decision.add_argument("--mode", required=True, choices=notify.MODES)
    n_decision.add_argument("--po-login", default="")
    n_latest = notify_ops.add_parser("latest-blocker", add_help=False)
    n_latest.add_argument("--po-login", default="")
    n_po = notify_ops.add_parser("po-blocker", add_help=False)
    n_po.add_argument("--repo", required=True)
    n_po.add_argument("--issue", type=_positive, required=True)
    for part in ("title", "type", "unblocked-when", "state"):
        n_po.add_argument(f"--{part}", required=True)
    n_po.add_argument("--cause", default="")
    n_po.add_argument("--next-step", default="")
    n_closure = notify_ops.add_parser("closure", add_help=False)  # the closure notification (#772); the story body is stdin
    n_closure.add_argument("--repo", required=True)
    n_closure.add_argument("--story", type=_positive, required=True)
    n_closure.add_argument("--finished", default="")  # the stories finished in this run, space separated
    n_closure.add_argument("--dry-run", action="store_true")
    n_drain = notify_ops.add_parser("drain-due", add_help=False)
    n_drain.add_argument("--dry-run", action="store_true")
    admission = blocks.add_parser("admission", add_help=False)
    admission_ops = admission.add_subparsers(dest="operation", parser_class=_Parser)
    admission_ops.add_parser("limits", add_help=False)
    a_type = admission_ops.add_parser("type", add_help=False)
    a_type.add_argument("--labels", default="")
    a_type.add_argument("--native", default="")
    a_executor = admission_ops.add_parser("executor", add_help=False)
    a_executor.add_argument("--labels", default="")
    admission_ops.add_parser("stories", add_help=False)  # reads the open issues (a JSON list) from stdin
    admission_ops.add_parser("start", add_help=False)  # reads {"target_body", "active", "limit"} from stdin
    trial_block = blocks.add_parser("trial", add_help=False)  # the normal-flow trial record (#811)
    trial_ops = trial_block.add_subparsers(dest="operation", parser_class=_Parser)
    t_record = trial_ops.add_parser("record", add_help=False)
    common(t_record)
    t_record.add_argument("--story", type=_positive, required=True)
    t_record.add_argument("--round", choices=trial.ROUNDS, required=True)
    t_record.add_argument("--run", default="")  # default: GITHUB_RUN_ID, or "local" outside Actions
    t_record.add_argument("--run-url", default="")  # default: the Actions run URL built from GITHUB_SERVER_URL and GITHUB_REPOSITORY
    t_record.add_argument("--turns", type=_positive, required=True)
    t_record.add_argument("--wallclock", type=_positive, required=True)
    t_record.add_argument("--allowance", default="")
    lane = blocks.add_parser("short-lane", add_help=False)  # the short lane beside an /implement session (#1221)
    lane_ops = lane.add_subparsers(dest="operation", parser_class=_Parser)
    l_enabled = lane_ops.add_parser("enabled", add_help=False)
    l_enabled.add_argument("--row", default="")  # the plan row the answer is for, as the `rows` operation prints it
    l_enabled.add_argument("--line", action="store_true")  # print the [SHORT LANE] line instead of the JSON
    l_rows = lane_ops.add_parser("rows", add_help=False)  # reads the in-flight plan (JSON) from stdin
    l_line = lane_ops.add_parser("line", add_help=False)
    l_line.add_argument("--pr", type=_positive)
    l_line.add_argument("--text", required=True)
    l_run = lane_ops.add_parser("run", add_help=False)
    l_run.add_argument("--stop-file", required=True)
    l_run.add_argument("--invoke", required=True)
    l_run.add_argument("--bash", default="bash")
    l_stop = lane_ops.add_parser("stop", add_help=False)
    l_stop.add_argument("--stop-file", required=True)
    l_stop.add_argument("--pid", type=int)
    for sub in (l_enabled, l_rows, l_line, l_run, l_stop):
        sub.add_argument("--json", action="store_true")  # accepted: the output is one JSON line
        common(sub, attempts=False)
    return parser
