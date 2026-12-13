"""``hpw dispatcher <block> <operation> ...`` (ADR-014 → Decision → 2).

Prints exactly one JSON object on one line to stdout, on success and on
failure. Exit codes: ``0`` yes, ``1`` no, ``2`` invalid arguments, ``3``
(``marker``, ``state``, ``facts``, ``scheduler``, ``status``, ``in-flight``, ``session-blocker``, ``merge-gates``, ``merge-step``, ``cleanup-retry``, ``usage-gate``, ``conflict-round``, ``codex-worker``, ``failure-stop`` and ``notify``) unreadable, ``1`` for ``trial record`` a record that could not be written, ``4`` (``write retry-pending`` and ``record-failure`` only) retrying
stopped until the PO's ``/unblock``. ``rate-limit report`` (issue #812) is the exception: it prints one
``[RATE LIMIT]`` line (not JSON) and exits ``0`` for a GitHub-quota failure, else prints nothing and exits ``1``.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Sequence

from .admission import check_start, classify_executable_type, executable_stories, executor_labels, review_path
from . import board as board_check
from .board_sync import sync_board
from .facts import _Facts, read_facts
from .failure_stop import InvalidRecord, validate_record
from .failure_stop import check as failure_stop_check
from .failure_stop import record as failure_stop_record
from .gateway import Gateway, GhGateway, decide_merge_gates, mask_tokens, parse_gate_line, read_merge_gates
from .in_flight import fix_round as decide_fix_round_result
from .in_flight import gate as decide_resume_gate
from .in_flight import hand_off as decide_hand_off_result
from .in_flight import linked as linked_prs
from .in_flight import plan as plan_in_flight
from . import no_feature_note, notify
from . import cleanup_retry, conflict_round, merge_step, trial, usage_gate
from .marker import (ATTEMPT_KINDS, AUTHORS, DEFAULT_AUTHOR, InvalidMarker, attempt_marker, decide_marker, decide_merge_owner_result, list_markers,
                     marker_holds, marker_text, merge_owner_evidence, whoami, write_marker)
from .rate_limit import report as report_rate_limit
from .scheduler import InvalidLimits, load_limits, next_action
from .session_blocker import (BLOCKED_TYPES, blocker_declaration_result, decide_open_blocker_result, post_implement_outcome_result, read_open_blocker,
                              read_session_blocker)
from .state import FILE_NAMES, read_pending, read_state, write_state
from .status import read_status
from .write import (
    DEFAULT_ATTEMPTS,
    EXIT_INVALID,
    EXIT_UNREADABLE,
    Result,
    Settings,
    record_failure,
    unwritable_alert,
    retry_pending,
    write_board_status,
    write_comment,
    write_label,
)

GatewayFactory = Callable[[str], Gateway]

_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_SHA_OR_DASH = re.compile(r"^(-|[0-9a-fA-F]{7,40})$")
_ITEM = re.compile(r"^[A-Za-z0-9_.-]+$")
_SHA = re.compile(r"^[0-9a-fA-F]{7,40}$")
# The worker compares heads with GitHub's own: only a full SHA is accepted, and it is kept in lower case (#528).
_FULL_SHA = re.compile(r"^[0-9a-fA-F]{40}$")
_BRANCH = re.compile(r"^[A-Za-z0-9_./-]+$")
_BLOCKS = ("write", "marker", "state", "facts", "scheduler", "status", "in-flight", "session-blocker", "merge-gates", "merge-step", "cleanup-retry", "usage-gate", "conflict-round", "codex-worker", "catch-all", "admission", "failure-stop", "no-feature-note", "notify", "trial", "board", "rate-limit")


class InvalidArguments(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # noqa: D401 - argparse hook
        raise InvalidArguments(message)


def _positive(text: str) -> int:
    if not re.fullmatch(r"[1-9][0-9]*", text or ""):
        raise argparse.ArgumentTypeError(f"must be a positive integer: {text!r}")
    return int(text)


def _issue_list(text: str) -> list[int]:
    if not (text or "").strip():
        return []
    return [_positive(part.strip()) for part in text.split(",")]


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
    # The blocker after a failed step (#684): the Blocked Declaration to post, from the facts the caller passes (no repository).
    sb_declare = session_blocker_ops.add_parser("declare", add_help=False)
    sb_declare.add_argument("--kind", required=True)
    sb_declare.add_argument("--issue", type=_positive, required=True)
    sb_declare.add_argument("--title", required=True)
    sb_declare.add_argument("--declared-by", required=True)
    for part in ("type", "step", "marker", "reason", "unblocked-when", "state", "ns-command", "ns-number", "ns-where",
                 "ns-then", "draft-pr", "executor"):  # draft-pr, executor: a stopped dispatcher draft (#880)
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
    for c_rule in (c_decide, c_outcome, c_pytest, c_max):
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
    return parser


def _run_usage_gate(args: argparse.Namespace, gateway: Gateway) -> int:
    """The three ``usage-gate`` operations; the facts are one JSON object on stdin."""

    try:
        facts = json.loads(sys.stdin.read())
        if not isinstance(facts, dict):
            raise ValueError("the facts are not an object")
    except ValueError as exc:
        return _emit(Result(args.operation, "unreadable", error=f"input: {exc}", block="usage-gate"))
    if args.operation == "allowance":
        try:
            facts["decision"] = json.loads(str(facts.get("decision_text") or ""))
        except ValueError:
            facts["decision"] = None
        return _emit(usage_gate.read_allowance(gateway, facts))
    if args.operation == "usage-limit":
        return _emit(usage_gate.read_usage_limit(gateway, facts))
    return _emit(usage_gate.read_pause(gateway, facts))


def _run_limit_stop(args: argparse.Namespace) -> int:
    """``usage-gate limit-stop``: prints ``limit:<reset seconds>`` or ``none``; exits 1 when the stream is unreadable."""

    try:
        text = Path(args.events).read_text(encoding="utf-8")
    except (OSError, ValueError):
        print("none")
        return 1
    reset = usage_gate.limit_stop(text)
    print("none" if reset is None else f"limit:{reset}")
    return 0


def _run_admission(args: argparse.Namespace) -> int:
    """The admission rules of ``admission.py`` for Bash callers; no GitHub call, no repository."""

    def emit(operation: str, ok: bool, **fields: object) -> int:
        print(json.dumps({"ok": ok, "block": "admission", "operation": operation, **fields}))
        return 0 if ok else 1

    if args.operation == "limits":
        try:
            limits = load_limits(os.environ)
        except InvalidLimits as exc:
            for problem in exc.problems:
                print(f"[LIMITS ERROR] {problem} — starting nothing", file=sys.stderr)
            return emit("limits", False, result="invalid", problems=exc.problems)
        return emit("limits", True, result="valid", limits=limits.to_dict())
    if args.operation == "type":
        executable, detail = classify_executable_type(args.labels.split(), args.native)
        return emit("type", executable, result="executable" if executable else "not-executable", detail=detail)
    if args.operation == "executor":
        labels = executor_labels(args.labels.split())
        route = review_path(labels)  # the review path (#709): session, loop or none, and the hand-off reviewer
        return emit("executor", bool(labels), result="found" if labels else "none", labels=labels,
                    first=labels[0] if labels else "", count=len(labels), review_path=route["path"],
                    review_executor=route["review_executor"], hand_off=route["hand_off"])  # fmt: skip
    if args.operation == "stories":
        try:
            issues = json.loads(sys.stdin.read())
            if not isinstance(issues, list) or not all(isinstance(i, dict) and isinstance(i.get("number"), int) for i in issues):
                raise ValueError("the open issues are not a list of issues")
            stories = executable_stories(issues)
        except (ValueError, TypeError, AttributeError) as exc:
            print(json.dumps({"ok": False, "block": "admission", "operation": "stories", "result": "unreadable",
                              "error": mask_tokens(f"input: {exc}")}))  # fmt: skip
            return EXIT_UNREADABLE
        return emit("stories", True, result="read", stories=stories)
    try:
        data = json.loads(sys.stdin.read())
        body, active, limit = str(data["target_body"]), list(data["active"]), int(data["limit"])
        if limit < 1 or not all(isinstance(item, dict) for item in active):
            raise ValueError("limit or active items")
    except (ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"ok": False, "block": "admission", "operation": "start", "result": "unreadable",
                          "error": mask_tokens(f"input: {exc}")}))  # fmt: skip
        return EXIT_UNREADABLE
    decision = check_start(body, active, limit)
    return emit("start", decision["result"] == "pass", **decision)


def _run_rate_limit(args: argparse.Namespace, factory: GatewayFactory) -> int:
    """``rate-limit report``: the error text on stdin; one ``[RATE LIMIT]`` line and exit 0 for a quota failure, else nothing and exit 1."""

    error_text = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    line = report_rate_limit(factory(""), args.step, error_text, args.detail)
    if line is None:
        return 1
    print(line)
    return 0


def _run_catch_all_numbers() -> int:
    """Print the standing catch-all Epic and Feature numbers; exit 2 when they cannot be read."""

    try:
        catch_all = importlib.import_module("headless_pr_workflow.catch_all")
        epic, feature = catch_all.CATCH_ALL_EPIC, catch_all.CATCH_ALL_FEATURE
        if not all(type(n) is int and n > 0 for n in (epic, feature)):
            raise ValueError("a constant is not a positive integer")
    except (ImportError, AttributeError, ValueError) as exc:
        print(f"Error: cannot read the catch-all numbers from catch_all.py: {mask_tokens(str(exc))}", file=sys.stderr)
        return EXIT_INVALID
    print(json.dumps({"epic": epic, "feature": feature}, separators=(", ", ": ")))
    return 0


def _fields(args: argparse.Namespace) -> list[tuple[str, str]]:
    pairs = []
    for item in args.field:
        key, sep, value = item.partition("=")
        if not sep:
            raise InvalidArguments(f"--field must be key=value: {item!r}")
        pairs.append((key, value))
    return pairs


def _validate(args: argparse.Namespace) -> None:
    if args.block not in _BLOCKS or not args.operation:
        raise InvalidArguments(
            "usage: hpw dispatcher write comment|board-status|label|retry-pending|record-failure|unwritable-alert ... "
            "| hpw dispatcher marker write|holds|decide|merge-owner|merge-owner-decide|list|whoami ... "
            "| hpw dispatcher state read|write|read-pending ... "
            "| hpw dispatcher facts read ... "
            "| hpw dispatcher scheduler next ... "
            "| hpw dispatcher status read|sync ... "
            "| hpw dispatcher in-flight plan|linked|fix-round|hand-off|gate ... "
            "| hpw dispatcher session-blocker read|decide|open|outcome|declare ... "
            "| hpw dispatcher merge-gates decide|read ... "
            "| hpw dispatcher merge-step merge|confirmation|owner ... "
            "| hpw dispatcher cleanup-retry outcome|list|retry ... "
            "| hpw dispatcher usage-gate allowance|usage-limit|pause ... "
            "| hpw dispatcher conflict-round decide|outcome|pytest|fix-round-max ... "
            "| hpw dispatcher codex-worker claim|progress|finish|status ... "
            "| hpw dispatcher catch-all numbers "
            "| hpw dispatcher failure-stop check|record ... "
            "| hpw dispatcher notify decision-blocker|latest-blocker|po-blocker|closure|drain-due ... "
            "| hpw dispatcher board check ... "
            "| hpw dispatcher rate-limit report --step <step> [--detail <text>] "
            "| hpw dispatcher admission limits|type|executor|stories|start ... "
            "| hpw dispatcher trial record ... "
            "| hpw dispatcher no-feature-note --repo <owner/repo> [--scheduler-file <file>|-] [--dry-run] [--json]")
    if args.block == "rate-limit":
        if not args.step.strip():
            raise InvalidArguments("--step must not be empty")
        return  # reads the error text on stdin and GET /rate_limit: no repository
    if args.block in ("catch-all", "admission", "conflict-round") or (args.block, args.operation) in (
            ("session-blocker", "outcome"), ("session-blocker", "declare"), ("usage-gate", "limit-stop")) or (
            args.block == "notify" and args.operation != "closure"):
        return  # reads a constant or its input: no repository
    if args.block == "session-blocker" and args.operation in ("decide", "open"):
        unknown = sorted({t.lower() for t in args.types or []} - set(BLOCKED_TYPES))
        if unknown:
            raise InvalidArguments(f"--type must be one of {', '.join(BLOCKED_TYPES)}: {', '.join(unknown)}")
        if args.any_type and args.types:
            raise InvalidArguments("--any-type and --type exclude each other")
        if bool(args.bot.strip()) != bool(args.head.strip()):
            raise InvalidArguments("--bot and --head go together")
        if args.operation == "decide":
            return  # decides over comments it is given: no repository
    if args.block == "merge-gates":
        if not _SHA.match(args.head):
            raise InvalidArguments("--head must be a commit SHA")
        if args.operation == "decide":
            return  # decides over a gate line it is given: no repository
    if args.block == "marker" and args.operation in ("attempt", "po-login"):
        if args.operation == "attempt" and not _SHA.match(args.head):
            raise InvalidArguments("--head must be a commit SHA")
        return  # builds text or reads the environment: no repository
    if args.block == "marker" and args.operation == "decide":
        if not args.marker.strip():
            raise InvalidArguments("--marker must not be empty")
        return  # decides over comments it is given: no repository
    if args.block == "in-flight" and args.operation in ("fix-round", "hand-off", "gate"):
        return  # decides over facts it is given: no repository
    if args.block == "marker" and args.operation in ("merge-owner", "merge-owner-decide"):
        if (args.head or args.operation == "merge-owner-decide") and not _SHA.match(args.head):
            raise InvalidArguments("--head must be a commit SHA")
        if args.operation == "merge-owner-decide":
            return  # decides over comments it is given: no repository
    # State kept per repository, and the comment state, need the repository; the day files do not.
    repo_free = args.block == "state" and args.operation in ("read", "write") and args.name in (
        "usage-sessions", "usage-notified", "allowance-hold") and not args.repo
    if not repo_free and not _REPO.match(args.repo or ""):
        raise InvalidArguments("--repo must be <owner/repo>")
    if args.block == "trial":
        args.run = args.run or os.environ.get("GITHUB_RUN_ID") or "local"
        args.run_url = args.run_url or (f"{os.environ.get('GITHUB_SERVER_URL') or 'https://github.com'}/"
                                        f"{os.environ.get('GITHUB_REPOSITORY') or args.repo}/actions/runs/{args.run}")
        if not _ITEM.match(args.run):
            raise InvalidArguments("--run must be a word such as the run id")
        if not args.run_url.strip() or any(c.isspace() for c in args.run_url):
            raise InvalidArguments("--run-url must be one URL")
        return
    if args.block == "state":
        if args.operation in ("read", "write") and args.name not in FILE_NAMES:
            raise InvalidArguments(f"--name must be one of {', '.join(FILE_NAMES)}")
        if args.operation == "read-pending":
            if not _ITEM.match(args.item):
                raise InvalidArguments("--item must be a word such as merge-confirmation")
            if args.expected_head is not None and not _SHA_OR_DASH.match(args.expected_head):
                raise InvalidArguments("--expected-head must be a commit SHA")
        return
    if args.block == "codex-worker":
        _validate_worker(args)
        return
    if args.block == "failure-stop":
        if args.operation == "record":
            try:
                validate_record(args.issue, args.step, args.run_url)
            except InvalidRecord as exc:
                raise InvalidArguments(str(exc)) from None
        return
    if args.block == "marker":
        if args.operation == "write":
            try:
                marker_text(args.action, _fields(args))
            except InvalidMarker as exc:
                raise InvalidArguments(str(exc)) from None
        if args.operation == "holds" and not args.marker.strip():
            raise InvalidArguments("--marker must not be empty")
        return
    if args.operation == "comment":
        if (args.evidence_item is None) != (args.evidence_head is None):
            raise InvalidArguments("--evidence-item and --evidence-head go together")
        if args.evidence_item is not None and not _ITEM.match(args.evidence_item):
            raise InvalidArguments("--evidence-item must be a word such as merge-confirmation")
        if args.evidence_head is not None and not _SHA_OR_DASH.match(args.evidence_head):
            raise InvalidArguments("--evidence-head must be a commit SHA or -")
    if args.operation == "board-status" and not args.status.strip():
        raise InvalidArguments("--status must not be empty")
    if args.operation == "label" and not (args.add or args.remove or "").strip():
        raise InvalidArguments("the label name must not be empty")
    if args.operation == "unwritable-alert" and not (_ITEM.match(args.item) and _ITEM.match(args.ref)):
        raise InvalidArguments("--item and --ref must be words such as merge-confirmation-missing and pr12")
    if args.operation == "record-failure":
        if not _ITEM.match(args.item) or not _ITEM.match(args.ref):
            raise InvalidArguments("--item and --ref must be words such as merge-confirmation-missing and pr12")
        if not args.what.strip():
            raise InvalidArguments("--what must not be empty")
    if args.operation == "retry-pending":
        if not _ITEM.match(args.item) or not _ITEM.match(args.ref):
            raise InvalidArguments("--item and --ref must be words such as merge-owner and pr12")
        if args.expected_head is not None and not _SHA_OR_DASH.match(args.expected_head):
            raise InvalidArguments("--expected-head must be a commit SHA")


def _validate_worker(args: argparse.Namespace) -> None:
    from . import codex_worker  # imported only for this block: it loads review_policy

    if args.operation == "claim":
        args.owner = args.owner or os.environ.get("CODEX_WORKER_ID") or ""
        args.run = args.run or os.environ.get("CODEX_WORKER_RUN_ID") or None
        if not _ITEM.match(args.owner):
            raise InvalidArguments("--owner (or CODEX_WORKER_ID) must be a word that names this computer")
    if args.operation != "status" and args.run is not None and not _ITEM.match(args.run):
        raise InvalidArguments("--run (or CODEX_WORKER_RUN_ID) must be a word")
    if args.operation == "progress":
        prefix = codex_worker.branch_prefix(args.issue)
        if not _BRANCH.match(args.branch) or not args.branch.startswith(prefix) or len(args.branch) == len(prefix):
            raise InvalidArguments(f"--branch must be {prefix}<short-slug> (docs/WORKTREE-MODEL.md)")
        if not _FULL_SHA.match(args.head):
            raise InvalidArguments("--head must be the full 40-character commit SHA")
        args.head = args.head.lower()
    if args.operation == "finish":
        if args.result == "done" and not (args.head and _FULL_SHA.match(args.head)):
            raise InvalidArguments("--result done needs --head <sha>, the full SHA of the head that was handed off")
        if args.result == "wait" and not args.reason:
            raise InvalidArguments("--result wait needs --reason, for example usage-limit")
        if args.head is not None and not _FULL_SHA.match(args.head):
            raise InvalidArguments("--head must be the full 40-character commit SHA")
        if args.head is not None:
            args.head = args.head.lower()
        if args.reason is not None and not _ITEM.match(args.reason):
            raise InvalidArguments("--reason must be a word such as usage-limit")
        if args.until is not None:
            moment = codex_worker._time(args.until) if re.fullmatch(r"\S+", args.until) else None
            if moment is None or "T" not in args.until:
                raise InvalidArguments("--until must be an ISO 8601 time such as 2026-11-13T18:00:00Z")
            args.until = codex_worker._iso(moment)
    try:
        args.worker_config = codex_worker.Config.from_env()
    except codex_worker.InvalidConfig as exc:
        raise InvalidArguments(str(exc)) from None


def _operation_of(argv: Sequence[str]) -> str:
    return argv[1] if len(argv) > 1 and argv[0] in _BLOCKS else ""


def _block_of(argv: Sequence[str]) -> str:
    return argv[0] if argv and argv[0] in _BLOCKS[1:] else "write"


def _emit(result: Result) -> int:
    print(json.dumps(result.to_dict(), separators=(", ", ": ")))
    return result.exit_code


def _run_marker_decide(args: argparse.Namespace, settings: Settings) -> int:
    try:
        raw = sys.stdin.buffer.read() if args.input == "-" else Path(args.input).read_bytes()
        comments = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return _emit(Result("decide", "unreadable", error=f"read input: {exc}",
                            fields={"url": None, "created_at": None}, block="marker"))  # fmt: skip
    po_login = settings.po_login if args.po_login is None else args.po_login.strip()
    return _emit(decide_marker(comments, args.login, args.marker, po_login=po_login, cancel=args.cancel))


def _run_merge_owner_decide(args: argparse.Namespace) -> int:
    try:
        raw = sys.stdin.buffer.read() if args.input == "-" else Path(args.input).read_bytes()
        comments = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return _emit(Result("merge-owner-decide", "unreadable", error=f"read input: {exc}", block="marker",
                            fields={"head": args.head.lower(), "evidence": None, "url": None, "created_at": None}))  # fmt: skip
    return _emit(decide_merge_owner_result(comments, args.login, args.pr, args.head))


def _open_blocker_inputs(args: argparse.Namespace) -> dict[str, Any]:
    return {"types": None if args.any_type else tuple(t.lower() for t in args.types or BLOCKED_TYPES),
            "exclude_declarers": tuple(args.exclude_declarer), "bot": args.bot.strip(), "head": args.head.strip(),
            "refine_pass_at": args.refine_pass_at.strip()}  # fmt: skip


def _open_blocker_env(args: argparse.Namespace, settings: Settings) -> dict[str, str]:
    return {"DECISION_BLOCKER_PO_LOGIN": settings.po_login if args.po_login is None else args.po_login.strip()}


def _run_open_blocker_decide(args: argparse.Namespace, settings: Settings) -> int:
    facts = _Facts(None, _open_blocker_env(args, settings))  # type: ignore[arg-type]  # trust needs no gateway
    try:
        raw = sys.stdin.buffer.read() if args.input == "-" else Path(args.input).read_bytes()
        comments = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return _emit(Result("decide", "unreadable", error=f"read input: {exc}", fields={"outcome": "unreadable"},
                            block="session-blocker"))  # fmt: skip
    return _emit(decide_open_blocker_result(facts, comments, **_open_blocker_inputs(args)))


def _run_notify(args: argparse.Namespace) -> int:
    """The notification rule (#771) over comments on stdin; ``po-blocker`` and ``drain-due`` read no input."""

    if args.operation == "po-blocker":
        return _emit(notify.po_blocker_event(args.repo, args.issue, args.title, args.type, args.unblocked_when, args.state,
                                             args.cause, args.next_step))
    if args.operation == "drain-due":
        return _emit(notify.drain_due(args.dry_run))
    try:
        comments = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return _emit(Result(args.operation, "unreadable", error=f"read input: {exc}", block="notify"))
    if args.operation == "latest-blocker":
        return _emit(notify.latest_blocker_result(comments, args.po_login))
    return _emit(notify.decision_blocker_result(comments, args.mode, args.po_login))


def _run_notify_closure(args: argparse.Namespace, gateway: Gateway) -> int:
    """The closure notification rule (#772): the finished story's body is stdin, the board is read through the gateway."""

    try:
        body = sys.stdin.buffer.read().decode("utf-8")
        finished = [int(n) for n in args.finished.split()]
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return _emit(Result("closure", "unreadable", error=f"read input: {exc}", block="notify"))
    return _emit(notify.closure_result(gateway, args.repo, args.story, body, finished, args.dry_run))


def _merge_gates_result(operation: str, decision: dict[str, Any], error: str | None) -> Result:
    word = "unreadable" if decision["outcome"] == "unreadable" else "read"
    return Result(operation, word, error=error, fields=decision, block="merge-gates")


def _run_merge_gates(args: argparse.Namespace) -> int:
    if args.operation == "read":
        decision, error = read_merge_gates(args.repo, args.pr, args.head)
        return _emit(_merge_gates_result("read", decision, error))
    try:
        raw = sys.stdin.buffer.read() if args.input == "-" else Path(args.input).read_bytes()
        gate = parse_gate_line(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError) as exc:
        return _emit(_merge_gates_result("decide", decide_merge_gates(None, args.head), f"read input: {exc}"))
    error = None if gate is not None else "read input: no Merge gate: line"
    return _emit(_merge_gates_result("decide", decide_merge_gates(gate, args.head), error))


def _run_marker(args: argparse.Namespace, gateway: Gateway, settings: Settings) -> int:
    if args.operation == "whoami":
        return _emit(whoami(gateway))
    if args.operation == "merge-owner":
        return _emit(merge_owner_evidence(gateway, args.pr, args.head))
    if args.operation == "list":
        return _emit(list_markers(gateway, args.number, marker=args.marker, author=args.author))
    if args.operation == "holds":
        return _emit(marker_holds(gateway, args.number, args.marker, cancel=args.cancel, author=args.author,
                                  settings=settings))  # fmt: skip
    body = ""
    if args.body_file:
        try:
            body = Path(args.body_file).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            return _emit(Result("write", "failed", error=f"read body file: {exc}", fields={"attempts": 0}, block="marker"))
    return _emit(write_marker(gateway, args.number, args.action, _fields(args), body=body, once=args.once,
                              attempts=args.attempts, dry_run=args.dry_run, settings=settings))  # fmt: skip


def _run_no_feature_note(args: argparse.Namespace, gateway: Gateway, settings: Settings) -> int:
    """Note the ``no-feature`` stories of the scheduler's output (#616); exit 0, 1 a write failed, 3 unreadable."""

    try:
        raw = sys.stdin.buffer.read() if args.scheduler_file == "-" else Path(args.scheduler_file).read_bytes()
        decision = json.loads(raw.decode("utf-8"))
        skipped = decision.get("skipped") if isinstance(decision, dict) else None
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        skipped, error = None, f"read scheduler output: {exc}"
    else:
        error = "the scheduler output has no skipped list"
    if skipped is None:
        print(mask_tokens(f"[NO-FEATURE NOTE] unreadable: {error}"), file=sys.stderr)
        return EXIT_UNREADABLE
    result = no_feature_note.run(gateway, skipped, dry_run=args.dry_run, settings=settings)
    stories = result.fields["stories"]
    if args.json:
        for story in stories:
            print(json.dumps({k: v for k, v in story.items() if k != "error"}))
            if story.get("error"):
                print(mask_tokens(f"[NO-FEATURE NOTE] #{story['issue']}: {story['result']}: {story['error']}"), file=sys.stderr)
    else:
        for line in no_feature_note.human_lines(stories):
            print(mask_tokens(line))
    return result.exit_code


def _run_state(args: argparse.Namespace, gateway: Gateway) -> int:
    if args.operation == "read":
        return _emit(read_state(args.name, args.repo))
    if args.operation == "read-pending":
        return _emit(read_pending(gateway, args.number, args.item, expected_head=args.expected_head))
    try:
        text = Path(args.data_file).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return _emit(Result("write", "failed", error=f"read data file: {exc}", fields={"name": args.name}, block="state"))
    return _emit(write_state(args.name, args.repo, text, dry_run=args.dry_run))


def _run_scheduler(args: argparse.Namespace, gateway: Gateway) -> int:
    facts = None
    if args.facts_file:
        try:
            facts = json.loads(Path(args.facts_file).read_bytes().decode("utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            facts = {"result": "unreadable", "error": f"read facts file: {exc}"}
    return _emit(next_action(None if facts is not None else gateway, args.repo,
                             in_implementation=args.in_implementation, exclude=args.exclude, facts=facts,
                             in_flight=args.in_flight))  # fmt: skip


def _run_in_flight(args: argparse.Namespace, settings: Settings) -> int:
    try:
        raw = sys.stdin.buffer.read() if args.input == "-" else Path(args.input).read_bytes()
        rows = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return _emit(Result(args.operation, "unreadable", error=f"read input file: {exc}", block="in-flight"))
    if args.operation == "linked":
        return _emit(linked_prs(rows))
    if args.operation == "fix-round":
        po_login = settings.po_login if args.po_login is None else args.po_login.strip()
        return _emit(decide_fix_round_result(rows, dispatcher=args.dispatcher, bookkeeping=args.bookkeeping,
                                             po=po_login))  # fmt: skip
    if args.operation == "gate":
        return _emit(decide_resume_gate(rows, args.issue, executors=args.executors.split()))
    if args.operation == "hand-off":
        po_login = settings.po_login if args.po_login is None else args.po_login.strip()
        return _emit(decide_hand_off_result(rows, dispatcher=args.dispatcher, po=po_login))
    now = None
    if args.now:
        try:
            now = datetime.fromisoformat(args.now.replace("Z", "+00:00"))
        except ValueError as exc:
            return _emit(Result(args.operation, "unreadable", error=f"--now: {exc}", block="in-flight"))
    try:
        maximum = conflict_round.fix_round_max(args.fix_round_max)
    except conflict_round.InvalidMaximum as exc:
        return _emit(Result(args.operation, "unreadable", error=f"--fix-round-max: {exc}", block="in-flight"))
    return _emit(plan_in_flight(rows, dispatcher=args.dispatcher.strip(), bookkeeping=args.bookkeeping.strip(),
                                po=settings.po_login, continue_after_minutes=args.continue_after_minutes,
                                now=now, fix_round_max=maximum))  # fmt: skip


def _run_conflict_round(args: argparse.Namespace, settings: Settings) -> int:
    try:
        raw = sys.stdin.buffer.read() if args.input == "-" else Path(args.input).read_bytes()
        data = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        if args.operation == "outcome":
            data = None  # facts that cannot be read: the rule decides from none (not green)
        else:
            return _emit(Result(args.operation, "unreadable", error=f"read input: {exc}", block="conflict-round"))
    if args.operation == "decide":
        po_login = settings.po_login if args.po_login is None else args.po_login.strip()
        return _emit(conflict_round.decide(data, dispatcher=args.dispatcher, bookkeeping=args.bookkeeping,
                                           po=po_login))  # fmt: skip
    if args.operation == "outcome":
        return _emit(conflict_round.outcome(data, args.session_rc))
    if args.operation == "pytest":
        return _emit(conflict_round.pytest(data, args.head))
    return _emit(conflict_round.limit(data, args.max))


def _run_worker(args: argparse.Namespace, gateway: Gateway, settings: Settings) -> int:
    from . import codex_worker

    config = args.worker_config
    if args.operation == "claim":
        gate = codex_worker.command_gate(os.environ.get("CODEX_WORKER_ELIGIBILITY_COMMAND"))
        return _emit(codex_worker.claim(gateway, args.repo, owner=args.owner, run=args.run, eligibility=gate,
                                        config=config, settings=settings, dry_run=args.dry_run))  # fmt: skip
    if args.operation == "progress":
        return _emit(codex_worker.record_progress(gateway, args.repo, args.issue, args.attempt, args.run,
                                                  branch=args.branch, head=args.head, pr=args.pr, config=config,
                                                  settings=settings, dry_run=args.dry_run))  # fmt: skip
    if args.operation == "finish":
        reason = args.reason or "handoff"
        return _emit(codex_worker.finish(gateway, args.repo, args.issue, args.attempt, args.run, result=args.result,
                                         reason=reason, head=args.head, until=args.until, config=config,
                                         settings=settings, dry_run=args.dry_run))  # fmt: skip
    return _emit(codex_worker.status(gateway, args.repo, config=config))


def main(argv: Sequence[str], *, gateway_factory: GatewayFactory | None = None, settings: Settings | None = None) -> int:
    """Run ``hpw dispatcher <argv...>``; returns the exit code.

    An unexpected exception is emitted as one ``result: failed`` JSON line with a
    non-empty, token-masked ``error`` and exit code 1 (issue #540), so a caller never
    sees a failure with no cause. ``SystemExit`` (argparse) passes through.
    """

    argv = list(argv)
    try:
        return _main(argv, gateway_factory=gateway_factory, settings=settings)
    except Exception as exc:  # noqa: BLE001 - the catch-all of the issue
        detail = str(exc).strip()
        error = f"unexpected {type(exc).__name__}: {detail}" if detail else f"unexpected {type(exc).__name__}"
        print(json.dumps({"ok": False, "block": _block_of(argv), "operation": _operation_of(argv),
                          "result": "failed", "error": mask_tokens(error)}))  # fmt: skip
        return 1


def _main(argv: list[str], *, gateway_factory: GatewayFactory | None = None, settings: Settings | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
        _validate(args)
    except InvalidArguments as exc:
        print(json.dumps({"ok": False, "block": _block_of(argv), "operation": _operation_of(argv), "result": "invalid",
                          "error": mask_tokens(f"arguments: {exc}")}))  # fmt: skip
        return EXIT_INVALID

    if args.block == "catch-all":
        return _run_catch_all_numbers()
    if args.block == "rate-limit":
        return _run_rate_limit(args, gateway_factory or (lambda repo: GhGateway(repo)))
    if args.block == "admission":
        return _run_admission(args)
    if (args.block, args.operation) == ("usage-gate", "limit-stop"):
        return _run_limit_stop(args)
    if args.block == "notify" and args.operation != "closure":
        return _run_notify(args)
    if args.block == "marker" and args.operation == "attempt":
        return _emit(Result("attempt", "read", fields={"marker": attempt_marker(args.kind, args.pr, args.head)},
                            block="marker"))  # fmt: skip
    if args.block == "marker" and args.operation == "po-login":
        return _emit(Result("po-login", "read", fields={"login": (settings or Settings.from_env()).po_login},
                            block="marker"))  # fmt: skip
    if args.block == "marker" and args.operation == "decide":
        return _run_marker_decide(args, settings or Settings.from_env())
    if args.block == "marker" and args.operation == "merge-owner-decide":
        return _run_merge_owner_decide(args)
    if args.block == "session-blocker" and args.operation == "decide":
        return _run_open_blocker_decide(args, settings or Settings.from_env())
    if args.block == "session-blocker" and args.operation == "declare":
        return _emit(blocker_declaration_result(
            args.kind, args.issue, args.title, args.declared_by, type_=args.type, step=args.step, marker=args.marker,
            reason=args.reason, unblocked_when=args.unblocked_when, state=args.state,
            next_step=(args.ns_command, args.ns_number, args.ns_where, args.ns_then), draft_pr=args.draft_pr,
            executor=args.executor))
    if args.block == "session-blocker" and args.operation == "outcome":
        try:
            facts = json.loads(sys.stdin.read())
        except ValueError:
            facts = None  # unreadable: the rule reports it, and the shim fails closed
        return _emit(post_implement_outcome_result(facts))
    if args.block == "in-flight" and args.operation in ("fix-round", "hand-off", "gate"):
        return _run_in_flight(args, settings or Settings.from_env())  # no gateway: no repository
    if args.block == "conflict-round":
        return _run_conflict_round(args, settings or Settings.from_env())  # decides over facts it is given
    if args.block == "merge-gates":
        return _run_merge_gates(args)  # evaluates through scripts/merge-gate-summary, not the gateway

    factory = gateway_factory or (lambda repo: GhGateway(repo))
    gateway = factory(args.repo or "")
    settings = settings or Settings.from_env()
    if args.block in ("facts", "scheduler", "status", "failure-stop"):
        enable = getattr(gateway, "enable_read_cache", None)  # only GhGateway; fakes read from memory
        if enable is not None:
            enable()

    if args.block == "merge-step":
        if args.operation == "merge":
            return _emit(merge_step.read_merge(gateway, args.pr, args.merge_rc, issue=args.issue, head=args.head,
                                               files=merge_step.files_line(args.files_from), log_prefix=args.log_prefix))  # fmt: skip
        if args.operation == "owner":
            return _emit(merge_step.read_owner(args.issue, args.pr, args.head, args.cause))
        return _emit(merge_step.read_confirmation(gateway, args.pr, args.issue, args.retry_rc, settings=settings,
                                                  log_prefix=args.log_prefix))  # fmt: skip
    if args.block == "usage-gate":
        return _run_usage_gate(args, gateway)
    if args.block == "cleanup-retry":
        if args.operation == "outcome":
            return _emit(cleanup_retry.read_outcome(gateway, args.issue, args.label_rc))
        if args.operation == "list":
            return _emit(cleanup_retry.read_list(gateway))
        return _emit(cleanup_retry.read_retry(args.retry_rc))
    if args.block == "marker":
        return _run_marker(args, gateway, settings)
    if args.block == "trial":
        return _emit(trial.record_start(gateway, args.repo, args.story, args.round, args.run, args.run_url,
                                        turns=args.turns, wallclock=args.wallclock, allowance=args.allowance,
                                        dry_run=args.dry_run, attempts=args.attempts, settings=settings))  # fmt: skip
    if args.block == "no-feature-note":
        return _run_no_feature_note(args, gateway, settings)
    if args.block == "notify":
        return _run_notify_closure(args, gateway)
    if args.block == "state":
        return _run_state(args, gateway)
    if args.block == "board":
        return _emit(board_check.check(gateway, args.repo))
    if args.block == "facts":
        return _emit(read_facts(gateway, args.repo, epic=args.epic))
    if args.block == "scheduler":
        return _run_scheduler(args, gateway)
    if args.block == "in-flight":
        return _run_in_flight(args, settings)
    if args.block == "session-blocker" and args.operation == "open":
        return _emit(read_open_blocker(gateway, args.issue, env=_open_blocker_env(args, settings),
                                       **_open_blocker_inputs(args)))  # fmt: skip
    if args.block == "session-blocker":
        return _emit(read_session_blocker(gateway, args.issue, pr=args.pr))
    if args.block == "codex-worker":
        return _run_worker(args, gateway, settings)
    if args.block == "failure-stop":
        if args.operation == "check":
            return _emit(failure_stop_check(gateway, dry_run=args.dry_run, settings=settings))
        return _emit(failure_stop_record(gateway, args.issue, args.step, args.run_url, dry_run=args.dry_run,
                                         settings=settings, repo=args.repo))  # fmt: skip
    if args.block == "status":
        if args.operation == "sync":
            return _emit(sync_board(gateway, args.repo, epic=args.epic, attempts=args.attempts, dry_run=args.dry_run,
                                    settings=settings))  # fmt: skip
        return _emit(read_status(gateway, args.repo, epic=args.epic))

    if args.operation == "comment":
        try:
            body = Path(args.body_file).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            return _emit(Result("comment", "failed", error=f"read body file: {exc}", fields={"attempts": 0}))
        if not body.strip():
            print(json.dumps({"ok": False, "block": "write", "operation": "comment", "result": "invalid",
                              "error": "arguments: the body file is empty"}))  # fmt: skip
            return EXIT_INVALID
        return _emit(write_comment(
            gateway, args.number, body, attempts=args.attempts, evidence_item=args.evidence_item,
            evidence_head=args.evidence_head, dry_run=args.dry_run, settings=settings,
        ))  # fmt: skip
    if args.operation == "board-status":
        return _emit(write_board_status(gateway, args.issue, args.status, attempts=args.attempts,
                                        dry_run=args.dry_run, settings=settings))  # fmt: skip
    if args.operation == "label":
        name = args.add if args.add is not None else args.remove
        return _emit(write_label(gateway, args.number, name, add=args.add is not None, attempts=args.attempts,
                                 dry_run=args.dry_run, settings=settings))  # fmt: skip
    if args.operation == "unwritable-alert":
        return _emit(unwritable_alert(args.story, args.title, args.item, args.ref, args.target, args.since, args.kind,
                                      args.text, args.repo))  # fmt: skip
    if args.operation == "record-failure":
        return _emit(record_failure(gateway, args.story, args.item, args.ref, args.what, dry_run=args.dry_run,
                                    settings=settings))  # fmt: skip
    return _emit(retry_pending(gateway, args.target, args.item, args.ref, args.story,
                               expected_head=args.expected_head, dry_run=args.dry_run, settings=settings))  # fmt: skip


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main(sys.argv[1:]))
