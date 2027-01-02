"""The ``hpw dispatcher`` block runners that ``cli.main`` calls: each reads its input,
runs one block operation and prints its one JSON line.
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from .admission import check_start, classify_executable_type, executable_stories, executor_labels, review_path
from .facts import _Facts
from .gateway import Gateway, decide_merge_gates, mask_tokens, parse_gate_line, read_merge_gates
from .in_flight import fix_round as decide_fix_round_result
from .in_flight import gate as decide_resume_gate
from .in_flight import hand_off as decide_hand_off_result
from .in_flight import linked as linked_prs
from .in_flight import plan as plan_in_flight
from .in_flight import repeat_pass as decide_repeat_pass
from . import catch_all_age, missing_parent_note, no_feature_note, notify
from . import conflict_round, merge_step, placement_step, session_slots, usage_gate
from .marker import decide_marker, decide_po_unblock, decide_merge_owner_result, list_markers, marker_holds, merge_owner_evidence, whoami, write_marker
from .rate_limit import report as report_rate_limit
from .scheduler import InvalidLimits, load_limits, next_action
from .session_blocker import BLOCKED_TYPES, decide_open_blocker_result
from .state import lock_state, read_pending, read_state, write_state
from .write import EXIT_INVALID, EXIT_UNREADABLE, Result, Settings
from .cli_common import _emit, GatewayFactory
from .cli_validate import _fields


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


def _run_marker_decide(args: argparse.Namespace, settings: Settings) -> int:
    try:
        raw = sys.stdin.buffer.read() if args.input == "-" else Path(args.input).read_bytes()
        comments = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return _emit(Result("decide", "unreadable", error=f"read input: {exc}",
                            fields={"url": None, "created_at": None}, block="marker"))  # fmt: skip
    po_login = settings.po_login if args.po_login is None else args.po_login.strip()
    return _emit(decide_marker(comments, args.login, args.marker, po_login=po_login, cancel=args.cancel))


def _run_po_unblock(args: argparse.Namespace, settings: Settings) -> int:
    try:
        raw = sys.stdin.buffer.read() if args.input == "-" else Path(args.input).read_bytes()
        comments = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        return _emit(Result("po-unblock", "unreadable", error=f"read input: {exc}",
                            fields={"unblocked_at": None}, block="marker"))  # fmt: skip
    po_login = settings.po_login if args.po_login is None else args.po_login.strip()
    return _emit(decide_po_unblock(comments, po_login=po_login, since=args.since))


def _run_decision_documents(args: argparse.Namespace) -> int:
    try:
        raw = sys.stdin.buffer.read() if args.input == "-" else Path(args.input).read_bytes()
    except OSError as exc:
        return _emit(Result("decision-documents", "unreadable", error=f"read input: {exc}", fields={"files": None},
                            block="merge-step"))  # fmt: skip
    return _emit(merge_step.read_decision_documents(raw))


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


def _run_catch_all_age(args: argparse.Namespace, gateway: Gateway) -> int:
    """Print the catch-all age block (#1013), with ``--queue`` also the placement step (#1171); exit 0 also when a read fails.

    The placement step runs first, so a list it posts counts as delivered in this run's block (#1179, AC 4).
    """

    if args.queue:
        try:  # #1171: the weekly placement list and the PO's reply; its failure never changes the exit
            placement_step.run(gateway, args.repo, dry_run=args.dry_run)
        except Exception as exc:  # noqa: BLE001
            print(mask_tokens(f"{placement_step.HEADER} Error: {exc}"), file=sys.stderr)
    outcome = catch_all_age.run(gateway, args.repo)
    if args.json:
        print(mask_tokens(json.dumps(catch_all_age.json_line(outcome))))
    else:
        for line in catch_all_age.human_lines(outcome):
            print(mask_tokens(line))
    if args.queue:
        catch_all_age.queue(outcome, args.repo, dry_run=args.dry_run)  # #1014: exit 0 whatever a registration does
    return 0


def _run_missing_parent_note(args: argparse.Namespace, gateway: Gateway, settings: Settings) -> int:
    """Comment on one issue that lacks a placement line (#699); exit 0, 1 the write failed, 3 unreadable."""

    result = missing_parent_note.run(gateway, args.issue, dry_run=args.dry_run, settings=settings)
    story = result.fields["story"]
    if args.json:
        print(json.dumps({k: v for k, v in story.items() if k != "error"}))
        if story.get("error"):
            print(mask_tokens(missing_parent_note.human_line(story)), file=sys.stderr)
    else:
        print(mask_tokens(missing_parent_note.human_line(story)))
    return result.exit_code


def _run_state(args: argparse.Namespace, gateway: Gateway) -> int:
    if args.operation == "read":
        return _emit(read_state(args.name, args.repo))
    if args.operation == "lock":
        return lock_state(args.name, args.repo, args.command)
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


def _run_in_flight(args: argparse.Namespace, settings: Settings, gateway: Gateway | None = None) -> int:
    if args.operation == "repeat-pass":  # no input: the two facts are flags (#1216)
        return _emit(decide_repeat_pass(args.end, dry_run=args.dry_run == "true",
                                        scheduled=args.scheduled == "true"))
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
                                now=now, fix_round_max=maximum, gateway=gateway))  # fmt: skip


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
    if args.operation == "mergeability":
        return _emit(conflict_round.mergeability(data))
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


def _run_session_slot(args: argparse.Namespace) -> int:
    """``session-slot take|release|status`` (#1230): the refusal or error line on stderr; JSON on stdout with ``--json``."""

    pid = args.pid or os.getppid()
    try:
        if args.operation == "take":
            result = session_slots.take(args.kind, args.number, pid, os.environ, lane=args.lane)
        elif args.operation == "release":
            result = session_slots.release(args.lane, pid, os.environ, kind=args.kind)
        else:
            result = session_slots.status(os.environ)
    except Exception as exc:  # noqa: BLE001 - exit 1 means a refusal, so an unexpected failure is exit 2
        result = session_slots.SlotResult(args.operation, "unreadable", kind=getattr(args, "kind", ""),
                                          number=getattr(args, "number", 0), error=f"unexpected {type(exc).__name__}: {exc}")
    if args.json:
        print(json.dumps(result.to_dict(), separators=(", ", ": ")))
    elif args.operation == "status":
        for slot in result.held:
            print(f"[SESSION SLOT] {slot.get('lane')} lane: {slot.get('kind')} #{slot.get('number')} (pid {slot.get('pid')})")
    if result.line():
        print(result.line(), file=sys.stderr)
    return result.exit_code
