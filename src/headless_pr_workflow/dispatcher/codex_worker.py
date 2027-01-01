"""Local Codex worker: ``hpw dispatcher codex-worker`` (#528, ADR-012 → Codex Plus and WSL 2 amendments, ADR-014)."""

# The scheduled WSL 2 launcher ``scripts/codex-run.sh`` (#788) on the PO's computer runs
# ``scripts/codex-worker.sh claim`` outside the Codex sandbox. The worker reads the ``executor:codex`` queue
# from the board, claims one item with a marker comment (Block 2, written through
# Block 1) and prints the invocation the launcher's ``codex exec`` session follows (#523). The
# session records its pushed branch and head with ``progress`` and ends its
# attempt with ``finish``. GitHub holds every fact; the worker keeps no local
# state, so any later run on any computer reads the same answer.
#
# Markers (own account only, ``<!-- hpw:dispatcher action=<action> ... -->``):
#
# - ``codex-claim issue= attempt= owner= run= command= pr= branch= head= [fix=]``: the claim; the claim with
#   the lowest comment id of an attempt owns it. ``fix`` names the reviewed head of a fix round (#536).
# - ``codex-progress issue= attempt= run= pr= branch= head=``: what the owning session pushed.
# - ``codex-renew issue= attempt= run=``: a replay renews the lease before its session starts; it carries no resume facts.
# - ``codex-end issue= attempt= run= result=done|wait reason= head= until= by=``: the attempt is over; ``by`` names
#   the run that recorded an interruption, which counts only when the lease had run out by GitHub's timestamps.
# - ``codex-wait issue= attempt= reason=``: the item waits before that attempt could be claimed.
# - ``fix-round-max pr=``: the ``Type: resource`` blocker posted once when a PR is above the fix-round maximum; the
#   dispatcher's Codex Cloud review loop posts the same marker.
# - ``merge-owner pr= head=`` (on the PR, #886): the merge-owner evidence ``decide_merge_owner`` reads, posted once for
#   exactly the head an ``implement`` attempt's ``codex-end result=done`` names: by ``finish`` at the hand-off, and by
#   the catch-up at the start of ``claim`` when the PR's current head is that head and has no evidence yet. A head
#   anyone else pushed names no ``done`` record and gets no marker.
#
# Fix rounds (#536): an ``implement`` claim whose PR's current head has a blocking review from someone other than
# Codex (``CHANGES_REQUESTED``, or a review Session Summary with blockers and ``Next: implementation``) is a fix
# round on that PR, branch and head. Rounds are counted per PR, one for each reviewed head with blockers; above
# ``CODEX_FIX_ROUND_MAX`` (default ``3``) the worker starts nothing and posts the blocker. Codex Cloud findings
# markers are never counted here. The board keeps a reviewed, non-draft PR In review, so an In review card is work in
# flight when its PR's current head is this account's handed-off head with a blocking review, or when this account's
# latest attempt is a fix round that has not handed off (#894).
#
# Result words and exit codes: ``claimed``, ``continued``, ``written``, ``already``, ``read``,
# ``dry-run`` (0); ``idle``, ``waiting``, ``lost``, ``ended``, ``refused``, ``not-owner``,
# ``failed`` (1); ``unreadable`` (3).

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping

from ..blocker_facts import read_facts as read_blocker_facts
from ..next_step import GITHUB_REPLY, render as render_next_step
from ..review_policy import CODEX_BOT_LOGIN, CODEX_EXECUTOR_LABEL
from .admission import classify_executable_type, executable_stories, executor_labels
from .facts import closes_issue, linked_pr
from .gateway import Gateway, GatewayError
from .marker import (Unreadable, decide_merge_owner, dispatcher_marker, marker_text, resolve_login, resolve_logins,
                     write_marker)
from .write import (EXIT_NO, EXIT_OK, EXIT_UNREADABLE, Result, Settings, _author, _by, log, logins_of,  # noqa: F401
                    trusted_logins)
from .codex_worker_queue import (blocking_heads, blocking_review, _codex_card, _codex_issues, continue_after_minutes,
                                 _in_flight_issues, in_flight_lists, _new_work_card, _own_marks, _plan_pr, _queue,
                                 read_queue, _review_fix_round, scheduler_new_work, work_in_flight)  # noqa: F401
from .codex_worker_state import (API_KEY_NAMES, Attempt, BLOCK, branch_prefix, COMMAND_FILES, COMMANDS, Config,
                                 CONTINUE_STATUS, DEFAULT_FIX_ROUND_MAX, DEFAULT_LEASE_MINUTES, DEFAULT_RETRY_MINUTES,
                                 derive_state, Eligibility, ELIGIBILITY_TIMEOUT, _end_counts, _EXIT_BY_RESULT,
                                 _FULL_SHA, InvalidConfig, _iso, IssueState, Mark, _MARK, NewWork, parse_marks, Reason,
                                 REVIEW_STATUS, _SUMMARY_BLOCKERS, _SUMMARY_COMMAND, _SUMMARY_NEXT, _time,
                                 TRUSTED_ASSOCIATIONS, _valid, _WORD, WorkerResult)  # noqa: F401


class Waiting(Exception):
    """The item cannot be resumed safely; ``str(exc)`` is the reason word."""


@dataclass(frozen=True)
class Resume:
    pr: int | None = None
    branch: str | None = None
    head: str | None = None

    def fields(self) -> list[tuple[str, str]]:
        return [("pr", str(self.pr) if self.pr else "-"), ("branch", self.branch or "-"), ("head", self.head or "-")]

    def to_dict(self) -> dict[str, Any] | None:
        if not (self.pr or self.branch):
            return None
        return {"pr": self.pr, "branch": self.branch, "head": self.head}


def resolve_resume(gateway: Gateway, issue: int, recorded: dict[str, str] | None) -> Resume:
    """The PR, branch and current remote head to continue from; raises ``Waiting`` or ``GatewayError``."""

    prefix = branch_prefix(issue)
    recorded = {k: v for k, v in (recorded or {}).items() if v and v != "-"}
    branches = gateway.matching_branches(prefix)
    branch = recorded.get("branch")
    if branch:
        if branch not in branches:
            raise Waiting("branch-missing")
    elif len(branches) > 1:
        raise Waiting("ambiguous-branch")
    elif branches:
        branch = next(iter(branches))
    open_prs = gateway.list_open_prs()
    if any(not str((p.get("head") or {}).get("ref") or "").startswith(prefix) and closes_issue(str(p.get("body") or ""), issue)
           for p in open_prs):  # fmt: skip
        raise Waiting("foreign-pr")
    if not branch:
        if recorded.get("pr"):
            raise Waiting("branch-missing")
        return Resume()
    head = branches[branch]
    old = recorded.get("head")
    if old and recorded.get("branch") == branch and old.lower() != head.lower():
        try:
            status = gateway.compare_commits(old, head)
        except GatewayError as exc:
            if exc.not_found:
                raise Waiting("head-diverged") from None
            raise
        if status not in ("ahead", "identical"):  # identical: the same commit spelled another way
            raise Waiting("head-diverged")
    pr: int | None = None
    if recorded.get("pr"):
        try:
            data = gateway.pull_request(int(recorded["pr"]))
        except GatewayError as exc:
            if exc.not_found:
                raise Waiting("pr-missing") from None
            raise
        if data.get("state") != "open":
            raise Waiting("pr-closed")
        if (data.get("head") or {}).get("ref") != branch:
            raise Waiting("pr-branch-mismatch")
        pr = int(recorded["pr"])
    else:
        matches = [p for p in open_prs if (p.get("head") or {}).get("ref") == branch]
        if len(matches) > 1:
            raise Waiting("ambiguous-pr")
        if matches:
            pr = int(matches[0]["number"])
    return Resume(pr, branch, head)


# ── fix rounds (#536) ─────────────────────────────────────────────────────────


@dataclass(frozen=True)
class FixRound:
    round: int
    maximum: int
    pr: int
    reviewed_head: str

    def to_dict(self) -> dict[str, Any]:
        return {"round": self.round, "max": self.maximum, "pr": self.pr, "reviewed_head": self.reviewed_head}


def fix_round_for(gateway: Gateway, pr: int | None, head: str | None, config: Config,
                  settings: Settings, env: Mapping[str, str] | None = None) -> FixRound | None:  # fmt: skip
    """The fix round on ``head`` of ``pr``, or ``None`` when no blocking review names that head; raises ``GatewayError``."""

    if not (pr and head):
        return None
    heads = blocking_heads(gateway, pr, settings.po_login, env)
    if head.lower() not in heads:
        return None
    return FixRound(heads.index(head.lower()) + 1, config.fix_round_max, pr, head.lower())


def _blocker_facts(gateway: Gateway, issue: int) -> tuple[str, str, str]:
    """The issue's Feature, Epic and Found under; a read that fails gives ``unknown`` and never stops the blocker (#1110)."""

    try:
        facts = read_blocker_facts(gateway, issue)
    except Exception:  # noqa: BLE001 - the blocker is posted with `unknown`
        return ("unknown",) * 3
    return facts.feature, facts.epic, facts.found_under


def fix_round_blocker(issue: int, pr: int, head: str, maximum: int, facts: tuple[str, str, str] = ("unknown",) * 3) -> str:
    """The ``Type: resource`` Blocked Declaration in the format of ``docs/PROJECT-STATUS.md``."""

    next_step = render_next_step(
        "/unblock", issue, GITHUB_REPLY,
        "the worker may start the next fix round once CODEX_FIX_ROUND_MAX is raised, or the new head gets its /review "
        "once the findings are fixed on the PR branch")  # fmt: skip
    return ("## Blocked Declaration\n"
            "Type: resource\n"
            "Declared by: codex-worker\n"
            f"Blocks: #{issue}\n"
            f"Feature: {facts[0]}\nEpic: {facts[1]}\nFound under: {facts[2]}\n"
            f"Unblocked when: the findings on PR #{pr} are fixed on the PR branch, or CODEX_FIX_ROUND_MAX is raised, "
            "and the PO posts /unblock\n"
            f"{next_step}\n"
            "Owner: PO (@LauraMardones)\n"
            f"State of in-progress work: PR #{pr} has had {maximum} automatic fix rounds and the Claude review still "
            f"has blockers on head {head[:7]}; branch and commits intact; the item is not moved to Claude")  # fmt: skip


# ── eligibility hook (#524) ───────────────────────────────────────────────────


def command_gate(command: str | None, *, timeout: float = ELIGIBILITY_TIMEOUT) -> Eligibility:
    """The eligibility hook: ``<command> --repo <r> --issue <n> --command <c>``.

    Exit 0 is eligible; exit 1 is not (an optional JSON ``{"reason": "<word>"}`` on stdout names why);
    any other exit, a timeout or a command that cannot start is ``eligibility-unreadable``.
    No command configured is ``eligibility-unconfigured``. Every answer but exit 0 starts nothing.
    """

    def gate(repo: str, issue: int, cmd: str) -> tuple[bool, str]:
        if not (command or "").strip():
            return False, "eligibility-unconfigured"
        try:
            argv = shlex.split(command or "")
            proc = subprocess.run([*argv, "--repo", repo, "--issue", str(issue), "--command", cmd],
                                  capture_output=True, encoding="utf-8", errors="replace", timeout=timeout,
                                  check=False)  # fmt: skip
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return False, "eligibility-unreadable"
        if proc.returncode == 0:
            return True, "eligible"
        if proc.returncode != 1:
            return False, "eligibility-unreadable"
        try:
            answer = json.loads((proc.stdout or "").strip().splitlines()[0]) or {}
            reason, detail = str(answer.get("reason") or ""), str(answer.get("detail") or "")
        except (ValueError, IndexError, AttributeError):
            reason, detail = "", ""
        refusal = Reason(reason if _WORD.match(reason) else "ineligible")
        # One plain line: the text lands in an issue comment next to the marker.
        refusal.detail = " ".join(re.sub(r"[<>`]", "", detail).split())[:300]
        return False, refusal

    return gate


# ── operations ────────────────────────────────────────────────────────────────


def _api_key_names(env: Mapping[str, str]) -> list[str]:
    return [name for name in API_KEY_NAMES if (env.get(name) or "").strip()]


def invocation(repo: str, issue: int, attempt: int, owner: str, run: str, command: str, resume: Resume,
               fix: FixRound | None = None) -> dict[str, Any]:  # fmt: skip
    """The #523 contract: what the session runs, and the two calls that record its progress and its end.

    ``fix_round`` is set for a fix round (#536): the session follows ``implement.md``'s fix-round rules with the
    review's findings on ``resume``'s PR and branch, and opens no second PR or branch.
    """

    base = f"scripts/codex-worker.sh {{op}} --repo {repo} --issue {issue} --attempt {attempt} --run {run}"
    return {
        "fix_round": fix.to_dict() if fix else None,
        "repo": repo, "issue": issue, "attempt": attempt, "owner": owner, "run": run, "command": command,
        "command_file": COMMAND_FILES[command], "branch_prefix": branch_prefix(issue), "resume": resume.to_dict(),
        "progress": base.format(op="progress") + " --branch <branch> --head <full-sha> [--pr <n>]",
        "finish": base.format(op="finish") + " --result done --head <full-sha> | --result wait --reason <word> [--until <iso>]",
    }  # fmt: skip


def _wait(gateway: Gateway, issue: int, attempt: int, reason: str, settings: Settings, env: Mapping[str, str],
          dry_run: bool, *, claimed: bool = False) -> str:  # fmt: skip
    """Post the item's waiting evidence once per attempt and reason; returns Block 1's result word."""

    where = f"to start its claimed attempt {attempt}" if claimed else f"before attempt {attempt}"
    detail = getattr(reason, "detail", "")
    text = (f"Codex worker: #{issue} waits {where} ({reason}{': ' + detail if detail else ''}). "
            "A later scheduled run retries it; the item is not moved to Claude.")  # fmt: skip
    outcome = write_marker(gateway, issue, "codex-wait", [("issue", str(issue)), ("attempt", str(attempt)),
                                                          ("reason", reason)],
                           body=text, once=True, dry_run=dry_run, settings=settings, env=env)  # fmt: skip
    if outcome.result not in ("written", "already", "dry-run"):
        log(f"[CODEX WORKER] #{issue}: waiting evidence ({reason}) not written: {outcome.error}")
    return outcome.result


def _end_fields(issue: int, attempt: int, run: str, result: str, reason: str, head: str | None,
                until: str | None, by: str | None = None) -> list[tuple[str, str]]:  # fmt: skip
    fields = [("issue", str(issue)), ("attempt", str(attempt)), ("run", run), ("result", result), ("reason", reason),
              ("head", head or "-")]  # fmt: skip
    if until:
        fields.append(("until", until))
    if by:
        fields.append(("by", by))
    return fields


# ── merge-owner evidence (#886) ───────────────────────────────────────────────


def _same_head(named: str | None, current: str) -> bool:
    """Whether the ``done`` record's ``named`` head is ``current``, a PR's full head SHA (any case, abbreviated)."""

    named = (named or "").strip().lower()
    return len(named) >= 7 and _FULL_SHA.match(current) is not None and current.startswith(named)


def _latest_done_head(issue: int, marks: list[Mark], *, now: datetime, config: Config) -> str | None:
    """The head of this account's latest attempt when its counted end is ``result=done`` of an ``implement`` attempt.

    The end is the one ``derive_state`` counts (the attempt's first counted end; an owner's ``done`` that landed after
    another run's interruption ends nothing), so a hand-off ``finish`` rejected as ``not-owner`` names no head, and
    neither does an older attempt's ``done`` once a newer attempt is claimed. Malformed markers or a foreign run's
    record give ``None`` (fail closed). A refinement hand-off names no PR head.
    """

    st = derive_state(issue, marks, now=now, config=config)
    return st.done_head if st.done_command == "implement" else None


def _post_merge_owner(gateway: Gateway, issue: int, pr: int, head: str, *, login: str, settings: Settings | None,
                      env: Mapping[str, str], dry_run: bool) -> dict[str, Any]:  # fmt: skip
    """Post ``action=merge-owner pr=<pr> head=<head>`` on PR ``pr`` once; returns the ``merge_owner`` entry.

    Existing evidence for the head (the marker or its evidence-pending copy, ``decide_merge_owner``) posts nothing.
    """

    entry: dict[str, Any] = {"issue": issue, "pr": pr, "head": head}
    try:
        comments = gateway.list_comments(pr)
    except GatewayError as exc:
        return {"result": "failed", **entry, "error": f"read PR #{pr} comments: {exc}"}
    if decide_merge_owner(comments, login, pr, head)[0] == "holds":
        return {"result": "already", **entry}
    outcome = write_marker(gateway, pr, "merge-owner", [("pr", str(pr)), ("head", head)],
                           body=f"Codex worker: merge owner of PR #{pr} at `{head[:7]}`, the head the Codex session "
                                f"for #{issue} handed off.",
                           once=True, dry_run=dry_run, settings=settings, env=env)  # fmt: skip
    if outcome.result in ("written", "already", "dry-run"):
        return {"result": outcome.result, **entry}
    log(f"[CODEX WORKER] #{issue}: merge-owner marker on PR #{pr} not written: {outcome.error}")
    return {"result": "failed", **entry, "error": outcome.error}


def merge_owner_catch_up(gateway: Gateway, login: str, cards: list[Any], *, settings: Settings | None = None,
                         env: Mapping[str, str] | None = None, dry_run: bool = False, now: datetime | None = None,
                         config: Config | None = None) -> list[dict[str, Any]]:  # fmt: skip
    """Post the merge-owner marker a hand-off could not write (#886): one entry per handed-off PR head.

    For each open PR linked to an ``executor:codex`` issue on the board, the marker is posted only when this account's
    latest attempt ended with a counted ``codex-end result=done`` of an ``implement`` attempt that names exactly the
    PR's current head; a head anyone else pushed names no such record and gets nothing. A read that fails is a
    ``failed`` entry; it never stops a claim.
    """

    env = os.environ if env is None else env
    now = now or datetime.now(timezone.utc)
    config = config or Config()
    issues = _codex_issues(cards)
    try:
        open_prs = gateway.list_open_prs() if issues else []
    except GatewayError as exc:
        return [{"result": "failed", "error": f"catch-up: {exc}"}]
    entries: list[dict[str, Any]] = []
    for issue in issues:
        pr = linked_pr(open_prs, issue)
        if pr is None:
            continue
        head = str((pr.get("head") or {}).get("sha") or "").strip().lower()
        try:
            done = _latest_done_head(issue, _own_marks(gateway, issue, login), now=now, config=config)
        except GatewayError as exc:
            entries.append({"result": "failed", "issue": issue, "pr": int(pr["number"]), "error": f"catch-up: {exc}"})
            continue
        if _same_head(done, head):
            entries.append(_post_merge_owner(gateway, issue, int(pr["number"]), head, login=login, settings=settings,
                                             env=env, dry_run=dry_run))  # fmt: skip
    return entries


def _hand_off_merge_owner(gateway: Gateway, issue: int, attempt: Attempt, head: str | None, *,
                          settings: Settings | None, env: Mapping[str, str], dry_run: bool) -> dict[str, Any]:  # fmt: skip
    """The ``merge_owner`` entry of a ``done`` hand-off: the marker for the head the end names, on the attempt's PR.

    The PR is the one the attempt recorded (its newest progress record, else its claim), else the issue's linked PR.
    """

    if attempt.command != "implement":
        return {"result": "skipped", "reason": "refine-attempt"}
    if not (head or "").strip():
        return {"result": "skipped", "reason": "no-head"}
    recorded = next((m.get("pr") for m in (*reversed(attempt.progress), attempt.claim) if m.get("pr")), None)
    try:
        login = resolve_logins(gateway, "dispatcher", env)
        data = gateway.pull_request(int(recorded)) if recorded else linked_pr(gateway.list_open_prs(), issue)
    except GatewayError as exc:
        if exc.not_found:
            return {"result": "skipped", "reason": "pr-missing", "pr": int(recorded or 0) or None}
        return {"result": "failed", "error": f"read PR: {exc}"}
    except (Unreadable, ValueError) as exc:
        return {"result": "failed", "error": f"read PR: {exc}"}
    if data is None:
        log(f"[CODEX WORKER] #{issue}: no PR recorded or linked; no merge-owner marker for `{head}`")
        return {"result": "skipped", "reason": "no-pr"}
    pr = int(data["number"])
    if data.get("state") != "open":
        return {"result": "skipped", "reason": "pr-not-open", "pr": pr}
    current = str((data.get("head") or {}).get("sha") or "").strip().lower()
    named = head.strip().lower()
    full = current if _same_head(named, current) else named
    if not _FULL_SHA.match(full):
        return {"result": "skipped", "reason": "head-not-full-sha", "pr": pr}
    return _post_merge_owner(gateway, issue, pr, full, login=login, settings=settings, env=env, dry_run=dry_run)


def claim(
    gateway: Gateway, repo: str, *, owner: str, run: str | None = None, eligibility: Eligibility,
    now: Callable[[], datetime] | None = None, config: Config | None = None, settings: Settings | None = None,
    env: Mapping[str, str] | None = None, dry_run: bool = False, new_work: NewWork | None = None,
) -> WorkerResult:
    """Claim at most one queued item and return its invocation (exit 0), or start nothing.

    ``new_work`` defaults to ``scheduler_new_work``: the scheduler decides the new work and its order (#712).
    The merge-owner catch-up (#886) runs after the first reads, before any claim; its entries are the result's
    ``merge_owner`` field and never change the result word.
    """

    env = os.environ if env is None else env
    new_work = new_work or scheduler_new_work(gateway, repo, env)
    config = config or Config()
    settings = settings or Settings.from_env(env)
    named = bool(run)  # only a named run can be a replay: a fresh name has no claims anywhere
    run = run or uuid.uuid4().hex[:12]

    keys = _api_key_names(env)
    if keys:
        # A metered key could bill the session (ADR-012); the subscription path never needs one.
        return WorkerResult("claim", "refused", error=f"check environment: {', '.join(keys)} is set; unset it",
                            fields={"owner": owner, "run": run, "reason": "api-key-set"})  # fmt: skip
    caught: list[dict[str, Any]] = []
    result = _claim(gateway, repo, owner=owner, run=run, named=named, eligibility=eligibility, now=now, config=config,
                    settings=settings, env=env, dry_run=dry_run, new_work=new_work, caught=caught)  # fmt: skip
    result.fields["merge_owner"] = caught
    return result


def _claim(
    gateway: Gateway, repo: str, *, owner: str, run: str, named: bool, eligibility: Eligibility,
    now: Callable[[], datetime] | None, config: Config, settings: Settings, env: Mapping[str, str], dry_run: bool,
    new_work: NewWork, caught: list[dict[str, Any]],
) -> WorkerResult:
    clock = now or (lambda: datetime.now(timezone.utc))
    base: dict[str, Any] = {"owner": owner, "run": run}
    try:
        login = resolve_logins(gateway, "dispatcher", env)
        cards = gateway.list_board_items().cards
        caught.extend(merge_owner_catch_up(gateway, login, cards, settings=settings, env=env, dry_run=dry_run,
                                           now=clock(), config=config))  # fmt: skip
        queue = _queue(cards, new_work(), _in_flight_issues(gateway, cards, login, settings.po_login, env))
        # A named run also reads every other executor:codex issue: its claimed item may have left the queue (for
        # example to In review, or closed), and a replay must find that claim rather than claim a second item.
        numbers = _codex_issues(cards) if named else [item["issue"] for item in queue]
        numbers = sorted(set(numbers) | {item["issue"] for item in queue})
        states = {n: derive_state(n, _own_marks(gateway, n, login), now=clock(), config=config) for n in numbers}
    except (GatewayError, Unreadable) as exc:
        return WorkerResult("claim", "unreadable", error=str(exc), fields=base)

    # A replayed run continues the attempt it already claimed, and claims nothing new. Its newest claim on any
    # issue names the item (comment ids grow across the repository).
    queued = {item["issue"]: item for item in queue}
    own = [(m.order, n) for n, st in states.items() for m in st.marks
           if m.action == "claim" and m.fields.get("run") == run]  # fmt: skip
    candidates = queue
    replaying = False
    if own:
        issue_no = max(own)[1]
        st = states[issue_no]
        mine = [m for m in st.marks if m.action == "claim" and m.fields.get("run") == run]
        if st.state == "conflict":
            return WorkerResult("claim", "lost", fields={**base, "issue": issue_no, "reason": st.reason})
        number = int(mine[-1].fields["attempt"])
        fields = {**base, "issue": issue_no, "attempt": number}
        current = st.attempt
        item = queued.get(issue_no)
        if current is None or current.number != number or current.run != run:
            return WorkerResult("claim", "lost", fields={**fields, "reason": "another-run-owns-the-attempt"})
        if current.end is not None:
            return WorkerResult("claim", "ended", fields={**fields, "reason": current.end.get("reason")})
        if item is None:
            # The item left the queue while the attempt is open: nothing starts, and no other item is claimed.
            return WorkerResult("claim", "waiting", fields={**fields, "skipped": [{"issue": issue_no,
                                                                                  "reason": "not-queued"}]})  # fmt: skip
        if st.state == "expired":
            # The lease ran out, so a new run may already treat the attempt as interrupted: the replay takes the
            # claim rule's recovery path for this item only and starts only on a newly won attempt.
            candidates, replaying = [item], True
        else:
            # A replay starts the session too, so it re-reads the remote resume facts and asks the hook again, as
            # a new claim does; a refusal keeps the claim.
            try:
                resume = resolve_resume(gateway, issue_no, st.recorded)
                # A replayed fix round keeps the round its claim named, even after its session pushed a new head.
                fix = fix_round_for(gateway, resume.pr, current.claim.get("fix"), config, settings, env)
                eligible, reason = True, ""
            except Waiting as exc:
                eligible, reason = False, str(exc)
            except GatewayError as exc:
                return WorkerResult("claim", "unreadable", error=str(exc), fields=fields)
            if eligible:
                eligible, reason = eligibility(repo, issue_no, current.command)
            if not eligible:
                skipped = [{"issue": issue_no, "reason": reason,
                            "evidence": _wait(gateway, issue_no, number, reason, settings, env, dry_run,
                                              claimed=True)}]  # fmt: skip
                return WorkerResult("claim", "waiting", fields={**fields, "skipped": skipped})
            # Time passes during the reads and the hook, so the lease read at the start no longer decides. The replay
            # renews the lease on GitHub and starts only when the read-back shows it still owns the open attempt:
            # GitHub's order decides against any interruption, as it does for a claim (no local clock in the answer).
            call = invocation(repo, issue_no, number, owner, run, current.command, resume, fix)
            renewed = write_marker(
                gateway, issue_no, "codex-renew", [("issue", str(issue_no)), ("attempt", str(number)), ("run", run)],
                body=f"Codex worker: run `{run}` resumes its claimed attempt {number} on #{issue_no}.",
                dry_run=dry_run, settings=settings, env=env,
            )  # fmt: skip
            if renewed.result == "dry-run":
                return WorkerResult("claim", "dry-run", fields={**fields, "invocation": call})
            if renewed.result != "written":
                return WorkerResult("claim", "failed", error=f"renew claim: {renewed.error}", fields=fields)
            try:
                after = derive_state(issue_no, _own_marks(gateway, issue_no, login), now=clock(), config=config)
            except GatewayError as exc:
                return WorkerResult("claim", "unreadable", error=f"read back renewal: {exc}", fields=fields)
            held = after.attempt
            if after.state == "conflict" or held is None or held.number != number or held.run != run:
                return WorkerResult("claim", "lost", fields={**fields, "reason": after.reason or
                                                             "another-run-owns-the-attempt"})  # fmt: skip
            if held.end is not None:
                # An interruption or an end landed before the renewal: the attempt is over and nothing starts.
                return WorkerResult("claim", "lost", fields={**fields, "reason": held.end.get("reason") or "ended"})
            return WorkerResult("claim", "continued", fields={**fields, "invocation": call})

    skipped: list[dict[str, Any]] = []
    for item in candidates:
        issue, st = item["issue"], states[item["issue"]]
        entry: dict[str, Any] | None = None
        recovered = False
        # The rules run on what GitHub shows. After this run records an interruption they run once more on the
        # read-back, because any other write may have landed between the first read and the interruption: the owner's
        # progress (the interruption does not count), its own end (its until or its handed-off head applies), or
        # another run's recovery (that run's attempt holds). Only this run's own counted interruption skips the wait.
        for _pass in range(2):
            if st.state in ("held", "conflict"):
                entry = {"issue": issue, "reason": st.reason or st.state}
                if st.state == "conflict":
                    entry["evidence"] = _wait(gateway, issue, st.next_attempt, "conflicting-claim", settings, env,
                                              dry_run)  # fmt: skip
                break
            if st.state == "expired":
                assert st.attempt is not None
                if recovered:
                    entry = {"issue": issue, "reason": "claimed"}
                    break
                recovered = True
                number_k = st.attempt.number
                # Not ``once``: an interruption that an owner record voided must not block a later, valid one.
                ended = write_marker(
                    gateway, issue, "codex-end",
                    _end_fields(issue, number_k, st.attempt.run, "wait", "interrupted", None, None, by=run),
                    body=(f"Codex worker: attempt {number_k} on #{issue} (run `{st.attempt.run}`) recorded no "
                          f"progress for {int(config.lease.total_seconds() // 60)} minutes; run `{run}` treats it as "
                          "interrupted."),
                    dry_run=dry_run, settings=settings, env=env,
                )  # fmt: skip
                if ended.result not in ("written", "dry-run"):
                    return WorkerResult("claim", "failed", error=f"record interruption: {ended.error}",
                                        fields={**base, "issue": issue, "skipped": skipped})  # fmt: skip
                if ended.result == "dry-run":
                    break
                try:
                    after = derive_state(issue, _own_marks(gateway, issue, login), now=clock(), config=config)
                except GatewayError as exc:
                    return WorkerResult("claim", "unreadable", error=f"read back interruption: {exc}",
                                        fields={**base, "issue": issue, "skipped": skipped})  # fmt: skip
                current = after.attempt
                same = after.state != "conflict" and current is not None and current.number == number_k
                if same and current.end is None:
                    entry = {"issue": issue, "reason": "lease-held"}
                    break
                st = after
                if same and current.end.get("by") == run and current.end.get("reason") == "interrupted":
                    break  # this run's own interruption counted: continue at once, with no retry wait
                continue
            if st.not_before is not None and clock() < st.not_before:
                entry = {"issue": issue, "reason": "retry-later", "not_before": _iso(st.not_before)}
            break
        if entry is not None:
            skipped.append(entry)
            continue
        try:
            resume = resolve_resume(gateway, issue, st.recorded)
        except Waiting as exc:
            skipped.append({"issue": issue, "reason": str(exc),
                            "evidence": _wait(gateway, issue, st.next_attempt, str(exc), settings, env, dry_run)})
            continue
        except GatewayError as exc:
            return WorkerResult("claim", "unreadable", error=str(exc), fields={**base, "skipped": skipped})
        # A blocking review on the current head of the PR makes the implementation a fix round on it (#536).
        # A fix round that did not hand off (interrupted, or ended with a wait) keeps the round its claim named, even
        # after its session pushed a new head, so the recovery claim stays a fix round until it hands off (#894).
        fix: FixRound | None = None
        prior = st.attempt
        carried = (prior.claim.get("fix") if prior is not None and prior.command == "implement"
                   and (prior.end is None or prior.end.fields["result"] != "done") else None)  # fmt: skip
        if item["command"] == "implement":
            try:
                fix = fix_round_for(gateway, resume.pr, resume.head, config, settings, env)
                if fix is None and carried:
                    fix = fix_round_for(gateway, resume.pr, carried, config, settings, env)
            except GatewayError as exc:
                return WorkerResult("claim", "unreadable", error=str(exc), fields={**base, "skipped": skipped})
        # Only an implementation handoff suppresses: a finished refinement neither blocks the first implementation
        # nor a later re-refinement, because its branch head does not move when the spec changes. A blocking review
        # of the handed-off head lifts it once: a fix round that ended on the head it was to fix is not run again.
        handed_off = (st.done_head and st.done_command == "implement" == item["command"] and resume.head
                      and resume.head.lower() == st.done_head.lower())  # fmt: skip
        if handed_off and (fix is None or (st.done_fix or "").lower() == fix.reviewed_head):
            skipped.append({"issue": issue, "reason": "handed-off-on-head" if fix is None else "fix-round-tried-on-head"})
            continue
        if fix is not None and fix.round > fix.maximum:
            # Above the bound nothing starts and the item waits for the PO; it is not moved to Claude.
            assert resume.pr is not None
            facts = _blocker_facts(gateway, issue)
            posted = write_marker(gateway, issue, "fix-round-max", [("pr", str(resume.pr))],
                                  body=fix_round_blocker(issue, resume.pr, fix.reviewed_head, fix.maximum,
                                                         facts),
                                  once=True, dry_run=dry_run, settings=settings, env=env)  # fmt: skip
            if posted.result not in ("written", "already", "dry-run"):
                log(f"[CODEX WORKER] #{issue}: fix-round blocker not written: {posted.error}")
            skipped.append({"issue": issue, "reason": "fix-round-max", "round": fix.round, "max": fix.maximum,
                            "evidence": posted.result})  # fmt: skip
            continue

        eligible, reason = eligibility(repo, issue, item["command"])
        if not eligible:
            # The reserve is shared, so no other item may start either.
            skipped.append({"issue": issue, "reason": reason,
                            "evidence": _wait(gateway, issue, st.next_attempt, reason, settings, env, dry_run)})
            return WorkerResult("claim", "waiting", fields={**base, "skipped": skipped})

        number = st.next_attempt
        fields = [("issue", str(issue)), ("attempt", str(number)), ("owner", owner), ("run", run),
                  ("command", item["command"]), *resume.fields()]  # fmt: skip
        text = f"Codex worker `{owner}` claims #{issue} for `/{item['command']}`, attempt {number} (run `{run}`)."
        if resume.to_dict():
            text += f" It resumes branch `{resume.branch}` at `{resume.head}`" + (f" on PR #{resume.pr}." if resume.pr else ".")
        if fix is not None:
            fields.append(("fix", fix.reviewed_head))
            text += f" Fix round {fix.round} of {fix.maximum} for the blocking review of `{fix.reviewed_head[:7]}`."
        call = invocation(repo, issue, number, owner, run, item["command"], resume, fix)
        written = write_marker(gateway, issue, "codex-claim", fields, body=text, dry_run=dry_run, settings=settings,
                               env=env)  # fmt: skip
        if written.result == "dry-run":
            return WorkerResult("claim", "dry-run", fields={**base, "issue": issue, "attempt": number,
                                                            "invocation": call, "skipped": skipped})  # fmt: skip
        if written.result != "written":
            return WorkerResult("claim", "failed", error=f"write claim: {written.error}",
                                fields={**base, "issue": issue, "attempt": number, "skipped": skipped})  # fmt: skip
        # The claim is posted; only the read-back decides who owns the attempt.
        try:
            after = derive_state(issue, _own_marks(gateway, issue, login), now=clock(), config=config)
        except GatewayError as exc:
            return WorkerResult("claim", "unreadable", error=f"read back claim: {exc}",
                                fields={**base, "issue": issue, "attempt": number, "skipped": skipped})  # fmt: skip
        fields_out = {**base, "issue": issue, "attempt": number, "skipped": skipped}
        # The winner decides, not the lease: a local clock ahead of GitHub's must not lose a won claim.
        won = after.attempt is not None and after.attempt.number == number and after.attempt.run == run
        if after.state in ("held", "expired") and won and after.attempt.end is None:
            return WorkerResult("claim", "claimed", fields={**fields_out, "invocation": call})
        return WorkerResult("claim", "lost", fields={**fields_out, "reason": after.reason or "another-run-owns-the-attempt"})

    if replaying and skipped and skipped[-1]["reason"] == "claimed":
        # Another run recovered the replay's expired attempt first and holds the next one.
        return WorkerResult("claim", "lost", fields={**base, "issue": skipped[-1]["issue"],
                                                     "reason": "another-run-owns-the-attempt", "skipped": skipped})
    return WorkerResult("claim", "waiting" if skipped else "idle", fields={**base, "skipped": skipped})


def _owned(gateway: Gateway, issue: int, attempt: int, run: str, env: Mapping[str, str], now: datetime,
           config: Config) -> tuple[IssueState, bool]:  # fmt: skip
    login = resolve_logins(gateway, "dispatcher", env)
    st = derive_state(issue, _own_marks(gateway, issue, login), now=now, config=config)
    current = st.attempt
    owns = st.state != "conflict" and current is not None and current.number == attempt and current.run == run
    return st, owns


def _still_owned(gateway: Gateway, op: str, issue: int, attempt: int, run: str, env: Mapping[str, str], now: datetime,
                 config: Config, base: dict[str, Any], *, end_marker: str | None = None) -> WorkerResult | None:  # fmt: skip
    """Re-read after a written record: ``None`` while the run still owns the attempt, else the result to report.

    A run that recovered the attempt between this call's read and its write wins when its interruption landed first
    (the claim rule decides by comment order), so the session must stop rather than trust its own write.
    """

    try:
        st, owns = _owned(gateway, issue, attempt, run, env, now, config)
    except (GatewayError, Unreadable) as exc:
        return WorkerResult(op, "unreadable", error=f"read back: {exc}", fields=base)
    end = st.attempt.end if st.attempt else None
    held = owns and (end is None if end_marker is None else end is not None and end_marker in end.body)
    if held:
        return None
    return WorkerResult(op, "not-owner", error="check owner: the attempt ended or moved to another run before this "
                        "record landed; stop the session", fields=base)  # fmt: skip


def record_progress(
    gateway: Gateway, repo: str, issue: int, attempt: int, run: str, *, branch: str, head: str, pr: int | None = None,
    now: Callable[[], datetime] | None = None, config: Config | None = None, settings: Settings | None = None,
    env: Mapping[str, str] | None = None, dry_run: bool = False, new_work: NewWork | None = None,
) -> WorkerResult:
    """Record the owning session's pushed branch and head; a replay of the same record writes nothing."""

    env = os.environ if env is None else env
    clock = now or (lambda: datetime.now(timezone.utc))
    config = config or Config()
    base: dict[str, Any] = {"issue": issue, "attempt": attempt, "run": run}
    try:
        st, owns = _owned(gateway, issue, attempt, run, env, clock(), config)
    except (GatewayError, Unreadable) as exc:
        return WorkerResult("progress", "unreadable", error=str(exc), fields=base)
    if not owns or (st.attempt and st.attempt.end is not None):
        return WorkerResult("progress", "not-owner", error="check owner: this run does not hold an open claim on the attempt",
                            fields=base)  # fmt: skip
    claimed = st.attempt.claim if st.attempt else None
    if claimed is not None and claimed.get("fix") and (branch != claimed.get("branch") or str(pr or "") != claimed.get("pr")):
        # A fix round continues the claimed PR and branch; a second PR or branch is never recorded (#536).
        return WorkerResult("progress", "refused", error=f"check fix round: record branch {claimed.get('branch')} and "
                            f"PR #{claimed.get('pr')}, the ones the fix round claimed", fields={**base, "reason": "fix-round-target"})  # fmt: skip
    fields = [("issue", str(issue)), ("attempt", str(attempt)), ("run", run), ("pr", str(pr) if pr else "-"),
              ("branch", branch), ("head", head)]  # fmt: skip
    outcome = write_marker(gateway, issue, "codex-progress", fields,
                           body=f"Codex worker: attempt {attempt} on #{issue} pushed `{branch}` at `{head}`.",
                           once=True, dry_run=dry_run, settings=settings, env=env)  # fmt: skip
    if outcome.result in ("written", "already"):
        lost = _still_owned(gateway, "progress", issue, attempt, run, env, clock(), config, base)
        if lost:
            return lost
    return WorkerResult("progress", outcome.result, error=outcome.error, fields={**base, **outcome.fields})


def finish(
    gateway: Gateway, repo: str, issue: int, attempt: int, run: str, *, result: str, reason: str,
    head: str | None = None, until: str | None = None, now: Callable[[], datetime] | None = None,
    config: Config | None = None, settings: Settings | None = None, env: Mapping[str, str] | None = None,
    dry_run: bool = False,
) -> WorkerResult:
    """End the attempt: ``done`` after the hand-off, ``wait`` (for example ``usage-limit``) to retry later."""

    env = os.environ if env is None else env
    base: dict[str, Any] = {"issue": issue, "attempt": attempt, "run": run, "end": result}
    fields = _end_fields(issue, attempt, run, result, reason, head, until)
    marker = dispatcher_marker(marker_text("codex-end", fields))
    clock = now or (lambda: datetime.now(timezone.utc))
    config = config or Config()
    try:
        st, owns = _owned(gateway, issue, attempt, run, env, clock(), config)
    except (GatewayError, Unreadable) as exc:
        return WorkerResult("finish", "unreadable", error=str(exc), fields=base)
    if owns and st.attempt and st.attempt.end is not None:
        if marker in st.attempt.end.body:
            # A replay still repairs a marker the first call could not write; ``once`` never posts a second one.
            return WorkerResult("finish", "already", fields={**base, "merge_owner": _merge_owner_of(
                gateway, issue, st.attempt, result, head, settings=settings, env=env, dry_run=dry_run)})
        owns = False
    if not owns:
        return WorkerResult("finish", "not-owner", error="check owner: this run does not hold an open claim on the attempt",
                            fields=base)  # fmt: skip
    text = (f"Codex worker: attempt {attempt} on #{issue} handed off at `{head}`." if result == "done" else
            f"Codex worker: attempt {attempt} on #{issue} stopped ({reason}); a later scheduled run resumes it. "
            "The item is not moved to Claude.")  # fmt: skip
    outcome = write_marker(gateway, issue, "codex-end", fields, body=text, once=True, dry_run=dry_run,
                           settings=settings, env=env)  # fmt: skip
    if outcome.result in ("written", "already"):
        # Only the end that counts hands the attempt off; one that landed after an interruption does not.
        lost = _still_owned(gateway, "finish", issue, attempt, run, env, clock(), config, base, end_marker=marker)
        if lost:
            return lost
    owner = {"result": "skipped", "reason": "not-handed-off"}
    if outcome.result in ("written", "already", "dry-run") and st.attempt is not None:
        # A failed marker write never undoes the end: the result word stays, and the next claim's catch-up repairs it.
        owner = _merge_owner_of(gateway, issue, st.attempt, result, head, settings=settings, env=env, dry_run=dry_run)
    return WorkerResult("finish", outcome.result, error=outcome.error,
                        fields={**base, **outcome.fields, "merge_owner": owner})


def _merge_owner_of(gateway: Gateway, issue: int, attempt: Attempt, result: str, head: str | None, *,
                    settings: Settings | None, env: Mapping[str, str], dry_run: bool) -> dict[str, Any]:  # fmt: skip
    if result != "done":
        return {"result": "skipped", "reason": "not-done"}
    return _hand_off_merge_owner(gateway, issue, attempt, head, settings=settings, env=env, dry_run=dry_run)


def status(
    gateway: Gateway, repo: str, *, now: Callable[[], datetime] | None = None, config: Config | None = None,
    env: Mapping[str, str] | None = None, new_work: NewWork | None = None,
) -> WorkerResult:
    """Read-only: the queue and each item's claim state, from GitHub alone."""

    env = os.environ if env is None else env
    clock = now or (lambda: datetime.now(timezone.utc))
    try:
        login = resolve_logins(gateway, "dispatcher", env)
        items = [{**item, **derive_state(item["issue"], _own_marks(gateway, item["issue"], login), now=clock(),
                                         config=config or Config()).to_dict()}
                 for item in read_queue(gateway, new_work or scheduler_new_work(gateway, repo, env), login,
                                        Settings.from_env(env).po_login, env)]  # fmt: skip
    except (GatewayError, Unreadable) as exc:
        return WorkerResult("status", "unreadable", error=str(exc), fields={"items": []})
    return WorkerResult("status", "read", fields={"items": items})
