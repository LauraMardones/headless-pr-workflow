"""The ``hpw dispatcher`` argument checks that run after parsing and raise ``InvalidArguments``."""

from __future__ import annotations

import argparse
import os
import re

from .failure_stop import InvalidRecord, validate_record
from .marker import InvalidMarker, marker_text
from .session_blocker import BLOCKED_TYPES
from .state import FILE_NAMES
from .cli_common import _BLOCKS, _BRANCH, _FULL_SHA, InvalidArguments, _ITEM, _REPO, _SHA, _SHA_OR_DASH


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
            "| hpw dispatcher marker write|holds|decide|po-unblock|merge-owner|merge-owner-decide|list|whoami ... "
            "| hpw dispatcher state read|write|lock|read-pending ... "
            "| hpw dispatcher facts read ... "
            "| hpw dispatcher scheduler next ... "
            "| hpw dispatcher status read|sync ... "
            "| hpw dispatcher in-flight plan|linked|fix-round|hand-off|gate ... "
            "| hpw dispatcher session-blocker read|decide|open|outcome|declare ... "
            "| hpw dispatcher merge-gates decide|read ... "
            "| hpw dispatcher merge-step merge|confirmation|owner|decision-documents ... "
            "| hpw dispatcher cleanup-retry outcome|list|retry ... "
            "| hpw dispatcher usage-gate allowance|usage-limit|pause ... "
            "| hpw dispatcher conflict-round decide|outcome|pytest|fix-round-max|mergeability ... "
            "| hpw dispatcher codex-worker claim|progress|finish|status ... "
            "| hpw dispatcher catch-all numbers "
            "| hpw dispatcher failure-stop check|record ... "
            "| hpw dispatcher notify decision-blocker|latest-blocker|po-blocker|closure|drain-due ... "
            "| hpw dispatcher board check ... "
            "| hpw dispatcher rate-limit report --step <step> [--detail <text>] "
            "| hpw dispatcher session-slot take|release|status [--lane long|short] [--kind <kind>] [--number <n>] [--json] "
            "| hpw dispatcher admission limits|type|executor|stories|start ... "
            "| hpw dispatcher trial record ... "
            "| hpw dispatcher catch-all-age --repo <owner/repo> [--dry-run] [--json] "
            "| hpw dispatcher no-feature-note --repo <owner/repo> [--scheduler-file <file>|-] [--dry-run] [--json] "
            "| hpw dispatcher missing-parent-note --repo <owner/repo> --issue <n> [--dry-run] [--json]")
    if args.block == "rate-limit":
        if not args.step.strip():
            raise InvalidArguments("--step must not be empty")
        return  # reads the error text on stdin and GET /rate_limit: no repository
    if args.block in ("catch-all", "admission", "conflict-round", "session-slot") or (args.block, args.operation) in (
            ("session-blocker", "outcome"), ("session-blocker", "declare"), ("usage-gate", "limit-stop"),
            ("merge-step", "decision-documents")) or (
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
    if args.block == "marker" and args.operation == "po-unblock":
        if not args.since.strip():
            raise InvalidArguments("--since must not be empty")
        return  # decides over comments it is given: no repository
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
    repo_free = args.block == "state" and args.operation in ("read", "write", "lock") and args.name in (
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
        if args.operation in ("read", "write", "lock") and args.name not in FILE_NAMES:
            raise InvalidArguments(f"--name must be one of {', '.join(FILE_NAMES)}")
        if args.operation == "lock":
            if args.command[:1] == ["--"]:
                args.command = args.command[1:]
            if not args.command:
                raise InvalidArguments("lock needs a command after --")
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
