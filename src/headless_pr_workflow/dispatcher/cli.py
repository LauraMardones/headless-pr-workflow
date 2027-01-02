"""``hpw dispatcher <block> <operation> ...`` (ADR-014 → Decision → 2)."""

# Prints exactly one JSON object on one line to stdout, on success and on
# failure. Exit codes: ``0`` yes, ``1`` no, ``2`` invalid arguments, ``3``
# (``marker``, ``state``, ``facts``, ``scheduler``, ``status``, ``in-flight``, ``session-blocker``, ``merge-gates``, ``merge-step``, ``cleanup-retry``, ``usage-gate``, ``conflict-round``, ``codex-worker``, ``failure-stop`` and ``notify``) unreadable, ``1`` for ``trial record`` a record that could not be written, ``4`` (``write retry-pending`` and ``record-failure`` only) retrying
# stopped until the PO's ``/unblock``. ``rate-limit report`` (issue #812) is the exception: it prints one
# ``[RATE LIMIT]`` line (not JSON) and exits ``0`` for a GitHub-quota failure, else prints nothing and exits ``1``.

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

from ..blocker_facts import read_facts as read_blocker_facts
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
from . import cleanup_retry, conflict_round, merge_hold, merge_step, short_lane, trial, usage_gate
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
from .cli_common import (_block_of, _BLOCKS, _BRANCH, _emit, _FULL_SHA, GatewayFactory, InvalidArguments, _issue_list, _ITEM, _operation_of, _Parser,
                         _positive, _REPO, _SHA, _SHA_OR_DASH)
from .cli_parser import build_parser
from .cli_run import (_merge_gates_result, _open_blocker_env, _open_blocker_inputs, _run_admission, _run_catch_all_age, _run_catch_all_numbers, _run_conflict_round,
                      _run_decision_documents,
                      _run_in_flight, _run_limit_stop, _run_marker, _run_marker_decide, _run_po_unblock, _run_merge_gates, _run_merge_owner_decide,
                      _run_missing_parent_note, _run_no_feature_note,
                      _run_notify, _run_notify_closure, _run_open_blocker_decide, _run_rate_limit, _run_scheduler, _run_state,
                      _run_usage_gate, _run_worker)
from .cli_validate import _fields, _validate, _validate_worker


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


def _declare_facts(args: Any, gateway_factory: GatewayFactory | None) -> tuple[str, str, str]:
    """The Feature, Epic and Found under a declared blocker shows; ``unknown`` without ``--repo`` or when the read fails (#1110)."""

    unknown = ("unknown",) * 3
    if not args.repo:
        return unknown
    try:
        facts = read_blocker_facts((gateway_factory or (lambda repo: GhGateway(repo)))(args.repo), args.issue)
    except Exception:  # noqa: BLE001 - a failed read never stops the comment
        return unknown
    return facts.feature, facts.epic, facts.found_under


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
    if args.block == "marker" and args.operation == "po-unblock":
        return _run_po_unblock(args, settings or Settings.from_env())
    if args.block == "marker" and args.operation == "merge-owner-decide":
        return _run_merge_owner_decide(args)
    if args.block == "session-blocker" and args.operation == "decide":
        return _run_open_blocker_decide(args, settings or Settings.from_env())
    if args.block == "session-blocker" and args.operation == "declare":
        return _emit(blocker_declaration_result(
            args.kind, args.issue, args.title, args.declared_by, type_=args.type, step=args.step, marker=args.marker,
            reason=args.reason, unblocked_when=args.unblocked_when, state=args.state,
            next_step=(args.ns_command, args.ns_number, args.ns_where, args.ns_then), draft_pr=args.draft_pr,
            executor=args.executor, facts=_declare_facts(args, gateway_factory)))
    if args.block == "session-blocker" and args.operation == "outcome":
        try:
            facts = json.loads(sys.stdin.read())
        except ValueError:
            facts = None  # unreadable: the rule reports it, and the shim fails closed
        return _emit(post_implement_outcome_result(facts))
    if args.block == "in-flight" and args.operation in ("fix-round", "hand-off", "gate", "repeat-pass"):
        return _run_in_flight(args, settings or Settings.from_env())  # no gateway: no repository
    if args.block == "conflict-round":
        return _run_conflict_round(args, settings or Settings.from_env())  # decides over facts it is given
    if (args.block, args.operation) == ("merge-step", "decision-documents"):
        return _run_decision_documents(args)  # decides over the paths it is given: no repository
    if args.block == "merge-gates":
        return _run_merge_gates(args)  # evaluates through scripts/merge-gate-summary, not the gateway

    factory = gateway_factory or (lambda repo: GhGateway(repo))
    gateway = factory(args.repo or "")
    settings = settings or Settings.from_env()
    if args.block in ("facts", "scheduler", "status", "failure-stop", "catch-all-age"):
        enable = getattr(gateway, "enable_read_cache", None)  # only GhGateway; fakes read from memory
        if enable is not None:
            enable()

    if args.block == "merge-step":
        if args.operation == "merge":
            return _emit(merge_step.read_merge(gateway, args.pr, args.merge_rc, issue=args.issue, head=args.head,
                                               files=merge_step.files_line(args.files_from), log_prefix=args.log_prefix,
                                               hold=merge_step.hold_line(args.files_from), repo=args.repo))  # fmt: skip
        if args.operation == "owner":
            return _emit(merge_step.read_owner(args.issue, args.pr, args.head, args.cause))
        if args.operation == "hold":
            return _emit(merge_hold.read_hold(gateway))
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
    if args.block == "catch-all-age":
        return _run_catch_all_age(args, gateway)
    if args.block == "missing-parent-note":
        return _run_missing_parent_note(args, gateway, settings)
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
        return _run_in_flight(args, settings, gateway)
    if args.block == "session-blocker" and args.operation == "open":
        return _emit(read_open_blocker(gateway, args.issue, env=_open_blocker_env(args, settings),
                                       **_open_blocker_inputs(args)))  # fmt: skip
    if args.block == "session-blocker":
        return _emit(read_session_blocker(gateway, args.issue, pr=args.pr))
    if args.block == "codex-worker":
        return _run_worker(args, gateway, settings)
    if args.block == "short-lane":
        return _run_short_lane(args, gateway, settings)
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


def _run_short_lane(args: Any, gateway: Any, settings: Settings) -> int:
    if args.operation == "rows":
        return _emit(short_lane.read_rows(sys.stdin.read()))
    if args.operation == "line":
        return _emit(Result("line", "read", fields={"line": short_lane.line(args.text, args.pr)}, block=short_lane.BLOCK))
    if args.operation == "stop":
        return short_lane.stop_lane(args.stop_file, args.pid)
    if args.operation == "run":
        return short_lane.run_lane(gateway, args.repo, args.stop_file, args.invoke, args.bash, settings=settings)
    try:
        row = json.loads(args.row) if args.row.strip() else None
    except ValueError:
        row = None
    result = short_lane.read_enabled(gateway, settings=settings, row=row if isinstance(row, dict) else None)
    if args.line:
        print(result.fields["line"])
        return result.exit_code
    return _emit(result)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main(sys.argv[1:]))
