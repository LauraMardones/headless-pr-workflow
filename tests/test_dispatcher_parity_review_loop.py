"""Parity baseline for the review-loop, fix-round and marker rules (issue #582, Epic #519, Feature #525).

Each rule of this group in the ``docs/DISPATCHER-DECISIONS.md`` inventory has more than one
implementation. For every case below, one set of GitHub facts (the story's comments, the PR, its
conversation comments, its ``pytest`` check runs, the executor labels) goes through each copy of
the rule, as its entry point calls it, and the decision of each copy is recorded in ``CASES``.

Shell copies run for real in bash (``scripts/lib/*.sh`` sourced, ``scripts/dispatcher-invoke.sh``
functions extracted), and the marker shims run the real ``hpw dispatcher marker`` block, against a
fake ``gh`` executable on ``PATH`` that serves the facts and fails a read the case names. Python
copies get a fake gateway whose failing reads raise ``GatewayError``. The harness follows the
conventions of ``tests/test_dispatcher_parity_in_flight.py`` (#571).

``DIVERGENCES`` lists every case where the copies decide differently, with the resolution class of
the #525 divergence decision (``contract``, ``read defect`` or ``PO decision``). A case whose copies
agree must not be in it, and a divergent case must be. Nothing here changes a decision.

No rule of this group reads the open-PR list: each takes the linked PR that ``linked_pr_lookup``
found, whose paging (more than 100 open PRs) the #571 baseline records. Here the PR's own reads
fail instead: its detail, its comments, its check runs.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable

import pytest

from headless_pr_workflow.dispatcher.gateway import GatewayError
from headless_pr_workflow.dispatcher.in_flight import fix_round, plan_in_flight
from headless_pr_workflow.dispatcher.marker import decide_holds, marker_holds, merge_owner_evidence
from headless_pr_workflow.dispatcher.admission import executable_stories, review_path
from headless_pr_workflow.dispatcher.session_blocker import no_push_round_expected, post_implement_outcome, read_session_blocker
from headless_pr_workflow.review_policy import CODEX_REVIEW_TRIGGER_PHRASE
from tests.dispatcher_fakes import BASH, REPO_ROOT, needs_tools
from tests.script_tools import windows_env
from tests.test_dispatcher_parity_in_flight import MERGE_GATE, RESOLUTION_CLASSES

pytestmark = [
    needs_tools,
    pytest.mark.skipif(sys.platform == "win32",
                       reason="the real hpw runs gh through Python subprocess, which cannot start the bash gh fake"),
]  # fmt: skip

REPO = "owner/repo"
STORY = 500
PR = 900
HEAD = "a" * 40
OLD = "b" * 40
BOT, BK, PO, OTHER, MEMBER = "hpw-bot", "hpw-bookkeeping", "po-login", "someone-else", "member-login"
T_FIND, T_EARLY, T0, T1, T2 = (f"2026-11-10T{h}:00:00Z" for h in ("08", "09", "10", "11", "12"))
INVOKE_TEXT = (REPO_ROOT / "scripts" / "dispatcher-invoke.sh").read_text(encoding="utf-8")
POLL_TEXT = (REPO_ROOT / "scripts" / "dispatcher-poll.sh").read_text(encoding="utf-8")
LIB = REPO_ROOT / "scripts" / "lib"
ENV = {"DISPATCHER_LOGIN": BOT, "CODEX_BOOKKEEPING_LOGIN": BK, "DECISION_BLOCKER_PO_LOGIN": PO}


# ── Facts ────────────────────────────────────────────────────────────────────


def marker(text: str) -> str:
    return f"<!-- hpw:dispatcher {text} -->"


def findings(head: str = HEAD) -> str:
    return f"<!-- hpw:codex-review-bookkeeping action=move-in-implementation head={head} -->"


ATTEMPT = marker(f"action=fix-round-attempt pr={PR} head={HEAD}")
PENDING = marker(f"action=hand-off-pending pr={PR} head={HEAD}")
PENDING_OLD = marker(f"action=hand-off-pending pr={PR} head={OLD}")
DONE = marker(f"action=hand-off-done pr={PR}")
OWNER = marker(f"action=merge-owner pr={PR} head={HEAD}")
OWNER_PENDING = marker(f"action=evidence-pending item=merge-owner head={HEAD} ref={PR}")
MERGE_ATTEMPT = marker(f"action=merge-attempt pr={PR} head={HEAD}")
CONFLICT_ATTEMPT = marker(f"action=conflict-round-attempt pr={PR} head={HEAD}")


def comment(author: str, body: str, at: str = T0, association: str = "NONE", user_type: str = "User") -> dict[str, Any]:
    return {"user": {"login": author, "type": user_type}, "author_association": association, "body": body,
            "created_at": at, "html_url": f"https://github.com/{REPO}/issues/{STORY}#c-{at}"}  # fmt: skip


def unblock(at: str) -> dict[str, Any]:
    return comment(PO, "/unblock", at, association="OWNER")


def run(conclusion: str | None, at: str = T0, name: str = "pytest") -> dict[str, Any]:
    return {"name": name, "status": "completed" if conclusion else "in_progress", "conclusion": conclusion,
            "started_at": at}  # fmt: skip


def facts(*, story: list | None = None, prc: list | None = None, mergeable: bool | None = True,
          checks: list | None = None, labels: tuple[str, ...] = ("claude-code-opus",), gates_pass: bool = False,
          fail: tuple[str, ...] = (), draft: bool = False, head_before: str = "") -> dict[str, Any]:  # fmt: skip
    """``fail`` names the reads that fail: ``story`` and ``prc`` (comments), ``pr`` (detail), ``checks``, ``list``
    (the open-PR list the linked PR comes from; the story's PR is in it unless ``linked`` is false, see ``no_pr``).
    ``head_before`` is the head the /implement session started on (the hand-off's first argument)."""

    state = {True: "clean", False: "dirty", None: "unknown"}[mergeable]
    return {"story": story or [], "prc": prc or [], "checks": checks or [], "labels": labels, "gates_pass": gates_pass,
            "head_before": head_before,
            "pr": {"number": PR, "state": "open", "draft": draft, "body": f"Closes #{STORY}", "head": {"sha": HEAD}, "mergeable": mergeable,
                   "mergeable_state": state}, "fail": set(fail)}  # fmt: skip


class FakeGateway:
    """The reads ``marker_holds`` uses; a failing read raises ``GatewayError``."""

    def __init__(self, f: dict[str, Any]) -> None:
        self.f = f

    def viewer_login(self) -> str:
        return BOT

    def list_comments(self, number: int) -> list[dict[str, Any]]:
        key = "story" if number == STORY else "prc"
        if key in self.f["fail"]:
            raise GatewayError(f"read comments of #{number}", "HTTP 502")
        return list(self.f[key])


# ── Running the shell copies ─────────────────────────────────────────────────

FAKE_GH = f"""#!/usr/bin/env bash
path=""
for a in "$@"; do [[ "$a" == repos/* || "$a" == user ]] && path="$a"; done
case "$path" in
    user) echo '{{"login": "{BOT}"}}' ;;
    */issues/{STORY}/comments*) [[ -f "$FACTS/fail-story" ]] && exit 1; cat "$FACTS/story.json" ;;
    */issues/{PR}/comments*) [[ -f "$FACTS/fail-prc" ]] && exit 1; cat "$FACTS/prc.json" ;;
    */pulls\\?state=open*) [[ -f "$FACTS/fail-list" ]] && exit 1; cat "$FACTS/list.json" ;;
    */pulls/{PR}) [[ -f "$FACTS/fail-pr" ]] && exit 1; cat "$FACTS/pr.json" ;;
    */check-runs*) [[ -f "$FACTS/fail-checks" ]] && exit 1; cat "$FACTS/checks.json" ;;
    *) echo "fake gh: unsupported $*" >&2; exit 1 ;;
esac
"""

INVOKE_FUNCTIONS = (
    "dispatcher_marker", "marker_block", "resolve_dispatcher_login", "marker_holds", "bot_comments_json",
    "marker_list_json", "bookkeeping_fix_marker_init", "bookkeeping_login", "fix_round_facts",
    "fix_round_attempt_marker", "hand_off_pending_marker",
    "hand_off_pending_facts", "hand_off_done_marker", "complete_pending_hand_off", "merge_owner_marker",
    "head_merge_owner_evidence", "build_attempt_marker", "merge_attempt_marker", "conflict_round_outcome", "conflict_round_state",
    "conflict_round_attempt_marker", "is_review_loop_story", "admission_executor", "hand_off_to_codex_review_loop",
    "find_linked_pr_json", "pr_conflicts_with_main", "inflight_get_check_runs", "no_push_round_facts", "latest_decision_blocker_json",
)  # fmt: skip


def _function(name: str) -> str:
    # A function body spans lines, or sits on one line (``name() { ...; }``, #778).
    match = re.search(rf"^{name}\(\) \{{(?: [^\n]*\}}\n|\n.*?^\}}\n)", INVOKE_TEXT, re.MULTILINE | re.DOTALL)
    assert match, f"{name} not found in scripts/dispatcher-invoke.sh"
    return match.group(0)


def _poll_mergeability_filter() -> str:
    """The poll's filter that skips a PR whose mergeability GitHub has not computed."""

    match = re.search(r"jq -e '(\.mergeable != null[^']*)'", POLL_TEXT)
    assert match, "the poll's mergeability filter was not found in scripts/dispatcher-poll.sh"
    return match.group(1)


def bash(tmp: Path, f: dict[str, Any], body: str) -> tuple[int, str]:
    """Run ``body`` in bash after writing the facts to files under ``tmp``; ``(exit code, stdout)``."""

    tmp.mkdir(parents=True, exist_ok=True)
    for name in ("story", "prc", "pr"):
        (tmp / f"{name}.json").write_text(json.dumps(f[name]), encoding="utf-8")
    (tmp / "checks.json").write_text(json.dumps({"total_count": len(f["checks"]), "check_runs": f["checks"]}),
                                     encoding="utf-8")  # fmt: skip
    (tmp / "list.json").write_text(json.dumps([] if f.get("no_pr") else [f["pr"]]), encoding="utf-8")
    for name in ("story", "prc", "pr", "checks", "list"):
        if name in f["fail"]:
            (tmp / f"fail-{name}").write_text("", encoding="utf-8")
    bin_dir = tmp / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH, encoding="utf-8", newline="\n")
    gh.chmod(0o755)
    hpw = tmp / "hpw"
    real = (f'"{Path(sys.executable).as_posix()}" '
            "-c 'import sys; from headless_pr_workflow.cli import main; sys.exit(main())' \"$@\"")
    # The facts the hand-off shim passes to the one outcome rule are kept in outcome-in.json (#709).
    hpw.write_text("#!/usr/bin/env bash\n"
                   f'export PYTHONPATH="{(REPO_ROOT / "src").as_posix()}"\n'
                   'if [[ "$1 $2 $3" == "dispatcher session-blocker outcome" ]]; then\n'
                   f'    tee "$FACTS/outcome-in.json" | {real}; exit "${{PIPESTATUS[1]}}"\nfi\n'
                   f"exec {real}\n", encoding="utf-8", newline="\n")  # fmt: skip
    hpw.chmod(0o755)
    labels = " ".join(f'"{label}"' for label in f["labels"])
    script = "\n".join([
        "set -uo pipefail", f'export FACTS="{tmp.as_posix()}"', f'export PATH="{bin_dir.as_posix()}:$PATH"',
        f'REPO="{REPO}"', f'HPW_BIN="{hpw.as_posix()}"', f'DISPATCHER_LOGIN="{BOT}"',
        f'CODEX_BOOKKEEPING_LOGIN="{BK}"', 'LOG_PREFIX=""',
        f'export DECISION_BLOCKER_PO_LOGIN="{PO}"',  # set for every dispatcher job by .github/workflows/dispatcher.yml
        "DRY_RUN=false", f'ISSUE_NUMBER={STORY}', 'TARGET_TITLE="Story"', 'DECLARED_BY=dispatcher',
        'LAST_ACTION=""', 'DISPATCH_HANDLED=false',
        "RESUME_SESSIONS=0", 'NON_EXECUTABLE_ISSUES=""', 'post_comment() { echo "posted"; }',
        'push_stopped_session_commits() { SESSION_PUSH_STATE=""; SESSION_PUSH_PUSHED=0; }',  # the push of a draft's commits (#813) has its own tests
        f"LABELS=({labels})",
        f'source "{(LIB / "review-routing.sh").as_posix()}"', f'source "{(LIB / "conflict-round.sh").as_posix()}"',
        f'source "{(LIB / "in-flight.sh").as_posix()}"',  # inflight_linked, which find_linked_pr_json calls (#556)
        *(_function(name) for name in INVOKE_FUNCTIONS), "bookkeeping_fix_marker_init",
        # The story's executor labels and review path, from the one rule as load_story_context reads them (#709).
        "admission_executor \"$(printf 'executor:%s ' \"${LABELS[@]}\")\" || true", body])  # fmt: skip
    proc = subprocess.run([BASH, "-c", script], capture_output=True, text=True, env=windows_env(), timeout=120,
                          check=False)  # fmt: skip
    return proc.returncode, proc.stdout.strip()


def plan(f: dict[str, Any]) -> dict[str, Any]:
    """``plan_in_flight`` (poll and resume) for the story's row, with the comments it could read."""

    row = {"number": STORY, "title": "Story", "executors": list(f["labels"]), "review_loop": True,
           "pr": {"number": PR, "draft": False, "head": HEAD}, "merged": False, "gates_pass": f["gates_pass"],
           "story_comments": None if "story" in f["fail"] else f["story"],
           "pr_comments": None if "prc" in f["fail"] else f["prc"]}  # fmt: skip
    return plan_in_flight([row], dispatcher=BOT, bookkeeping=BK, po=PO)


def step(f: dict[str, Any]) -> str:
    result = plan(f)
    return next((name for name in ("merge", "fix_round", "hand_off", "review") if result[name]), "none")


def resume_rule(tmp: Path, f: dict[str, Any]) -> str:
    """``conflict_round_state`` as ``check_review_loop_pr`` (resume) calls it: the rule's word, or ``unreadable``."""

    rc, out = bash(tmp, f, f"conflict_round_state {STORY} {PR}")
    return out.split()[0] if rc == 0 and out else "unreadable"


def poll_rule(tmp: Path, f: dict[str, Any], steps: tuple[str, ...] = ("review", "merge", "fix_round")) -> str:
    """The poll's review-loop branch: a row in ``steps``, a mergeability filter, then ``conflict_round_rule``.

    Since #683 the poll applies the rule to review-step, merge-step and fix-round rows (``CONFLICT_DUE``);
    ``OWNER_MISSING_DUE`` still lists review-step rows only (``steps=("review",)``)."""

    if step(f) not in steps:
        return "not checked"
    if "pr" in f["fail"] or "story" in f["fail"] or "prc" in f["fail"]:
        return "unreadable"
    rc, _ = bash(tmp / "filter", f, f"jq -e '{_poll_mergeability_filter()}' \"$FACTS/pr.json\" >/dev/null")
    if rc:
        return "skipped (mergeability unknown)"
    rc, out = bash(tmp / "rule", f, 'cat "$FACTS/pr.json" "$FACTS/story.json" "$FACTS/prc.json" '
                                    f'| conflict_round_rule "{BOT}" "{BK}" "{PO}"')  # fmt: skip
    return out if rc == 0 and out else "unreadable"


def holds(f: dict[str, Any], number: int, text: str, cancel: str = "") -> str:
    return marker_holds(FakeGateway(f), number, text, cancel=cancel, env=ENV).result


# ── Rule decisions ───────────────────────────────────────────────────────────


def resume_fix_round_facts(tmp: Path, f: dict[str, Any]) -> dict[str, Any] | None:
    """The resume pass's fix round and hand-off check: the ``fix_round_facts`` shim, or ``None`` (unreadable)."""

    rc, out = bash(tmp, f, f'fix_round_facts {STORY} {PR} {HEAD} && printf "%s" "$FIX_ROUND_JSON"')
    return json.loads(out) if rc == 0 else None


def conflict_rule_start(tmp: Path, f: dict[str, Any]) -> bool | None:
    """Whether ``conflict_round_rule`` (the shim of ``conflict_round.decide_conflict_round``, #683) starts a fix
    round from the poll's three values: its word is ``fix-round-due``; ``None`` when it decides nothing."""

    if "pr" in f["fail"] or "story" in f["fail"] or "prc" in f["fail"]:
        return None  # the poll and conflict_round_state read nothing more and decide nothing
    rc, out = bash(tmp, f, 'cat "$FACTS/pr.json" "$FACTS/story.json" "$FACTS/prc.json" '
                           f'| conflict_round_rule "{BOT}" "{BK}" "{PO}"')  # fmt: skip
    return out == "fix-round-due" if rc == 0 and out else None


def python_fix_round(f: dict[str, Any]) -> dict[str, Any] | None:
    """``in_flight.decide_fix_round`` through ``hpw dispatcher in-flight fix-round``'s adapter, or ``None``."""

    data = {"pr": f["pr"], "story_comments": None if "story" in f["fail"] else f["story"],
            "pr_comments": None if "prc" in f["fail"] else f["prc"]}  # fmt: skip
    result = fix_round(data, dispatcher=BOT, bookkeeping=BK, po=PO)
    return result.fields if result.result == "read" else None


def fix_round_due_decisions(f: dict[str, Any], tmp: Path) -> dict[str, str]:
    """Whether a fix round is due on the head: ``due``, ``not due`` or ``unreadable``.

    Since #652 every entry calls the one rule, ``in_flight.decide_fix_round``: the poll and the resume pass
    through ``plan_in_flight`` (a row it does not put in ``fix_round`` goes to the review step, where the
    conflict rule decides it), the resume pass's fix round and hand-off check through the ``fix_round_facts``
    shim. Since #683 ``conflict_round_rule`` is a shim of ``conflict_round.decide_conflict_round``, which calls
    ``decide_fix_round`` itself and reads only ``start`` (``fix_round_attempt_once_per_head``).
    """

    def word(fields: dict[str, Any] | None) -> str:
        return "unreadable" if fields is None else ("due" if fields["due"] else "not due")

    poll = "due" if step(f) == "fix_round" else ("unreadable" if poll_rule(tmp / "poll", f) == "unreadable"
                                                 else "not due")  # fmt: skip
    return {
        "in_flight.py:decide_fix_round (plan_in_flight + review step, poll and resume)": poll,
        "dispatcher-invoke.sh:fix_round_facts (resume_fix_round, hand-off check)": word(resume_fix_round_facts(tmp / "invoke", f)),
    }  # fmt: skip


def fix_round_attempt_once_per_head_decisions(f: dict[str, Any], tmp: Path) -> dict[str, str]:
    """With findings on the head: ``round`` (no attempt holds) or ``no round`` (tried, or the facts unreadable)."""

    def word(fields: dict[str, Any] | None) -> str:
        return "round" if fields is not None and fields["start"] else "no round"

    return {
        "in_flight.py:decide_fix_round": word(python_fix_round(f)),
        "dispatcher-invoke.sh:fix_round_facts (resume_fix_round)": word(resume_fix_round_facts(tmp / "invoke", f)),
        "conflict-round.sh:conflict_round_rule (resume)": "round" if resume_rule(tmp / "rule", f) == "fix-round-due" else "no round",
    }  # fmt: skip


def fix_round_max_decisions(f: dict[str, Any], tmp: Path) -> dict[str, str]:
    """``fix round`` or ``blocked`` (above ``CODEX_FIX_ROUND_MAX``, unset: the rule's default) for a head with
    findings, or ``none``. Since #683 both entries ask the one rule, ``conflict_round.decide_fix_round_limit``:
    the resume pass's fix round through ``hpw dispatcher conflict-round fix-round-max`` on its fix-round facts,
    the plan (poll and resume) through ``over_max`` on its ``fix_round`` entry."""

    rc, out = bash(tmp, f, f'fix_round_facts {STORY} {PR} {HEAD} && jq -e .due <<< "$FIX_ROUND_JSON" >/dev/null && '
                           '"$HPW_BIN" dispatcher conflict-round fix-round-max --max "" <<< "$FIX_ROUND_JSON"')
    invoke = "none" if rc != 0 else ("blocked" if json.loads(out)["over"] else "fix round")
    entry = next(iter(plan(f)["fix_round"]), None)
    return {
        "conflict_round.py:decide_fix_round_limit (resume_fix_round)": invoke,
        "in_flight.py:plan_in_flight": "none" if entry is None else ("blocked" if entry["over_max"] else "fix round"),
    }


NO_PUSH_BLOCKER = {"created_at": T_FIND, "unblocked": True, "unblocked_at": T_EARLY}  # the PO's /unblock at T_EARLY


def no_push_round_expected_decisions(f: dict[str, Any], tmp: Path) -> dict[str, str]:
    """Whether the PR's one comment after the PO's ``/unblock`` (``T_EARLY``) counts as a fresh review request in the
    post-waiver round: ``request`` (the round may push nothing) or ``none`` (the missing-request blocker).

    The shim ``no_push_round_facts`` reads the markers and the PR comments with the latest decision blocker planted,
    and its inputs go through the one outcome rule as the hand-off passes them."""

    body = (f"latest_decision_blocker_json() {{ echo '{json.dumps(NO_PUSH_BLOCKER)}'; }}\n"
            f'printf \'{{"pr":{{"number":{PR},"draft":false,"head":"{HEAD}"}},"head_before":"{HEAD}","due":true,'
            f'"no_push":%s}}\' "$(no_push_round_facts "" {PR})" | "$HPW_BIN" dispatcher session-blocker outcome')
    rc, out = bash(tmp, f, body)
    shim = json.loads(out).get("outcome") if rc == 0 else "unreadable"
    prc = None if "prc" in f["fail"] else f["prc"]
    python = no_push_round_expected(NO_PUSH_BLOCKER, "", [], prc)
    return {"session_blocker.py:no_push_round_expected": "request" if python["expected"] else "none",
            "dispatcher-invoke.sh:no_push_round_facts (hand-off)": "request" if shim == "hand_off" else "none"}  # fmt: skip


def poll_hand_off(f: dict[str, Any]) -> str:
    """The poll path (``plan_in_flight``, poll and resume): ``pending`` when the story is in ``hand_off``."""

    return "pending" if step(f) == "hand_off" else "none"


def resume_hand_off(tmp: Path, f: dict[str, Any]) -> str:
    """The resume path (``complete_pending_hand_off``, from ``resume_pending_hand_off`` and ``resume_fix_round``)."""

    _, out = bash(tmp, f, f"complete_pending_hand_off {STORY} {PR} false")
    return "pending" if "posted" in out else "none"


def hand_off_pending_decisions(f: dict[str, Any], tmp: Path) -> dict[str, str]:
    """Whether a pending hand-off on the ready PR is completed: ``pending`` or ``none``.

    Since #648 every entry calls the one rule, ``in_flight.hand_off_pending``: the poll and the resume
    pass through ``plan_in_flight``, ``complete_pending_hand_off`` through the ``hand_off_pending_facts``
    shim and ``hpw dispatcher in-flight hand-off``.
    """

    rc, out = bash(tmp / "shim", f, f'hand_off_pending_facts {STORY} {PR} && jq -r .pending <<< "$HAND_OFF_JSON"')
    return {
        HAND_OFF[0]: poll_hand_off(f),
        HAND_OFF[1]: "pending" if rc == 0 and out == "true" else "none",
        HAND_OFF[2]: resume_hand_off(tmp / "complete", f),
    }  # fmt: skip


def merge_owner_evidence_decisions(f: dict[str, Any], tmp: Path) -> dict[str, str]:
    """Whether the clean head has merge-owner evidence: ``owned``, ``not owned`` or ``unreadable``.

    Since #651 every entry calls the one rule, ``marker.decide_merge_owner``: the merge script and the
    resume pass's merge step through ``hpw dispatcher marker merge-owner``, the poll and the resume pass's
    conflict rule through ``hpw dispatcher marker merge-owner-decide``.
    """

    rc_merge, _ = bash(tmp / "merge", f, f'"$HPW_BIN" dispatcher marker merge-owner --repo "$REPO" --pr {PR} '
                                         f'--head {HEAD} >/dev/null')  # fmt: skip
    rc_head, _ = bash(tmp / "head", f, f"head_merge_owner_evidence {PR} {HEAD}")
    by_rc = {0: "owned", 1: "not owned"}
    python = merge_owner_evidence(FakeGateway(f), PR, HEAD, env=ENV).result

    def word(w: str) -> str:
        return {"clean": "owned", "ownerless": "not owned", "ownerless-reported": "not owned"}.get(w, w)

    return {
        "marker.py:decide_merge_owner": {"holds": "owned", "absent": "not owned"}.get(python, "unreadable"),
        "dispatcher-merge.sh:evidence_rc (marker merge-owner)": by_rc.get(rc_merge, "unreadable"),
        "conflict-round.sh:conflict_merge_owner (resume)": word(resume_rule(tmp / "rule", f)),
        "dispatcher-invoke.sh:head_merge_owner_evidence (resume, merge step)": by_rc.get(rc_head, "unreadable"),
        "dispatcher-poll.sh:OWNER_MISSING_DUE": word(poll_rule(tmp / "poll", f, ("review",))),
    }  # fmt: skip


def attempt_once_per_head_decisions(f: dict[str, Any], tmp: Path) -> dict[str, str]:
    """Whether a /merge session may start on the head: ``attempt`` or ``no attempt`` (held, or unreadable)."""

    rc, _ = bash(tmp, f, f'marker_holds {STORY} "$(merge_attempt_marker {PR} {HEAD})" 0')
    owner = holds(f, STORY, MERGE_ATTEMPT)
    return {"marker.py:marker_holds": "attempt" if owner in ("absent", "unblocked", "cancelled") else "no attempt",
            "dispatcher-invoke.sh:merge_attempt_marker": "no attempt" if rc == 0 else "attempt"}  # fmt: skip


def marker_holds_decisions(f: dict[str, Any], tmp: Path) -> dict[str, str]:
    """Entry equivalence (issue #628): whether a conflict round may start on the conflicting head, decided by the
    one marker-holds rule as each entry point reaches it: ``start`` (the attempt marker does not hold) or
    ``no start`` (it holds, or the comments cannot be read)."""

    rc, _ = bash(tmp / "shim", f, f'marker_holds {STORY} "$(conflict_round_attempt_marker {PR} {HEAD})" 0')
    try:
        python = decide_holds(FakeGateway(f).list_comments(STORY), BOT, CONFLICT_ATTEMPT, po_login=PO)[0]
    except GatewayError:
        python = "unreadable"
    return {
        "marker.py:decide_holds": "start" if python in ("absent", "unblocked") else "no start",
        "dispatcher-poll.sh:conflict_round_rule (marker decide)": "start" if poll_rule(tmp / "poll", f) == "owed" else "no start",
        "dispatcher-invoke.sh:conflict_round_state (resume, marker decide)": "start" if resume_rule(tmp / "rule", f) == "owed" else "no start",
        "dispatcher-invoke.sh:marker_holds (resume shim, marker holds)": "no start" if rc == 0 else "start",
    }  # fmt: skip


def conflict_round_owed_decisions(f: dict[str, Any], tmp: Path) -> dict[str, str]:
    """What each entry point does about a conflicting PR: ``owed``, ``nothing``, ``unreadable`` or ``not checked``."""

    def word(w: str) -> str:
        return w if w in ("owed", "unreadable", "not checked") else "nothing"

    return {CONFLICT[0]: word(resume_rule(tmp / "rule", f)),
            "dispatcher-poll.sh:CONFLICT_DUE": word(poll_rule(tmp / "poll", f))}  # fmt: skip


def pytest_check_green_decisions(f: dict[str, Any], tmp: Path) -> dict[str, str]:
    """Whether the head's checks let the PR go on: ``green`` or ``not green``.

    Since #683 the conflict round asks the one rule (``conflict_round.pytest_green``, on ``checks_value``, the
    gate's own evaluation) through ``conflict_round_outcome``: ``hand-off`` is green, ``not-green`` is not."""

    _, outcome = bash(tmp, f, f"conflict_round_outcome 0 {PR} {HEAD}")
    if "checks" in f["fail"]:
        gate = "unreadable"  # merge-gate-summary's own error path: checks=fail
    else:
        bucket = {"success": "success", "failure": "failure", None: "pending"}
        latest = {r["name"]: r for r in sorted(f["checks"], key=lambda r: r["started_at"])}  # one entry per check name
        context = SimpleNamespace(status_checks=[SimpleNamespace(name=r["name"], bucket=bucket[r["conclusion"]])
                                                 for r in latest.values()])  # fmt: skip
        required = SimpleNamespace(names=("pytest",), status="available")
        gate = MERGE_GATE._checks_value(context, required, MERGE_GATE.REQUIRED_POLICY_VALUE)
    return {"merge-gate-summary:_checks_value": "green" if gate == "pass" else "not green",
            "conflict_round.py:pytest_green (dispatcher-invoke.sh:conflict_round_outcome)":
                "green" if outcome == "hand-off" else "not green"}  # fmt: skip


def review_path_routing_decisions(f: dict[str, Any], tmp: Path) -> dict[str, str]:
    """The review path for the story's executor labels: ``session``, ``loop`` or ``none``."""

    _, poll = bash(tmp / "poll", f, 'review_path_of "${LABELS[@]}"')
    _, invoke = bash(tmp / "invoke", f, "if is_review_loop_story; then echo loop\n"
                                        'elif [[ "$STORY_EXECUTOR_LABEL_COUNT" -eq 1 && -n "$STORY_REVIEW_EXECUTOR" ]]; '
                                        "then echo session; else echo none; fi")  # fmt: skip
    return {"admission.py:review_path": review_path(list(f["labels"]))["path"],
            "review-routing.sh:review_path_of (poll)": poll,
            "dispatcher-invoke.sh:admission_executor + is_review_loop_story (new work, resume)": invoke}


OUTCOME_WORDS = {"open_blocker": "declaration kept", "finding": "finding", "draft_conflict": "conflict blocker",
                 "draft_pending": "draft pending", "waits_for_po": "waits for PO", "hand_off": "hand-off"}  # every other outcome posts the blocker


def post_implement_outcome_decisions(f: dict[str, Any], tmp: Path) -> dict[str, str]:
    """What /implement's end does: ``declaration kept`` (the story's own open Blocked Declaration stays the record),
    ``blocker`` (the dispatcher declares one), ``conflict blocker``, ``waits for PO`` or ``hand-off``.

    The shim ``hand_off_to_codex_review_loop`` reads the facts and acts on the one rule's answer; the Python rule
    decides over the same facts, kept from the shim's call (#709)."""

    # post_failed_session_blocker (#503) takes the same arguments and posts through the same blocker.
    body = ('post_mid_cycle_blocker() { if [[ "${5:-}" == *"conflicts with main"* ]]; then echo "BLOCKER conflict"; '
            'else echo "BLOCKER generic"; fi; }\n'
            'post_failed_session_blocker() { post_mid_cycle_blocker "$@"; }\n'
            f'hand_off_to_codex_review_loop "{f["head_before"]}" "" 2>&1')
    rc, out = bash(tmp, f, "( " + body + " )")
    shell = ("declaration kept" if "open Blocked Declaration" in out else "finding" if "finding recorded in" in out else "conflict blocker" if "BLOCKER conflict" in out
             else "blocker" if "BLOCKER" in out else "draft pending" if "waits for pytest on head" in out else "waits for PO" if "waiting for the PO" in out
             else "hand-off" if "handed to the Codex review loop" in out else f"none ({rc})")
    facts_in = json.loads((tmp / "outcome-in.json").read_text(encoding="utf-8"))
    python = OUTCOME_WORDS.get(post_implement_outcome(facts_in)["outcome"], "blocker")
    return {"session_blocker.py:post_implement_outcome": python,
            "dispatcher-invoke.sh:hand_off_to_codex_review_loop (shim)": shell}


DECIDE: dict[str, Callable[[dict[str, Any], Path], dict[str, str]]] = {
    "fix_round_due": fix_round_due_decisions,
    "fix_round_attempt_once_per_head": fix_round_attempt_once_per_head_decisions,
    "fix_round_max": fix_round_max_decisions,
    "no_push_round_expected": no_push_round_expected_decisions,
    "hand_off_pending": hand_off_pending_decisions,
    "merge_owner_evidence": merge_owner_evidence_decisions,
    "attempt_once_per_head": attempt_once_per_head_decisions,
    "marker_holds": marker_holds_decisions,
    "conflict_round_owed": conflict_round_owed_decisions,
    "pytest_check_green": pytest_check_green_decisions,
    "review_path_routing": review_path_routing_decisions,
    "post_implement_outcome": post_implement_outcome_decisions,
}


# ── Cases and the recorded baseline ──────────────────────────────────────────


def same(copies: tuple[str, ...] | list[str], decision: str) -> dict[str, str]:
    return dict.fromkeys(copies, decision)


FOUND = [comment(BK, findings(), T_FIND)]
DUE = ("in_flight.py:decide_fix_round (plan_in_flight + review step, poll and resume)",
       "dispatcher-invoke.sh:fix_round_facts (resume_fix_round, hand-off check)")
TRIED = ("in_flight.py:decide_fix_round", "dispatcher-invoke.sh:fix_round_facts (resume_fix_round)",
         "conflict-round.sh:conflict_round_rule (resume)")
MAX = ("conflict_round.py:decide_fix_round_limit (resume_fix_round)", "in_flight.py:plan_in_flight")
REQUEST = ("session_blocker.py:no_push_round_expected", "dispatcher-invoke.sh:no_push_round_facts (hand-off)")
HAND_OFF = ("in_flight.py:hand_off_pending (plan_in_flight, poll and resume)",
            "dispatcher-invoke.sh:hand_off_pending_facts (in-flight hand-off)",
            "dispatcher-invoke.sh:complete_pending_hand_off (resume_pending_hand_off, resume_fix_round)")  # fmt: skip
OWNERSHIP = ("marker.py:decide_merge_owner", "dispatcher-merge.sh:evidence_rc (marker merge-owner)",
             "conflict-round.sh:conflict_merge_owner (resume)",
             "dispatcher-invoke.sh:head_merge_owner_evidence (resume, merge step)",
             "dispatcher-poll.sh:OWNER_MISSING_DUE")  # fmt: skip
ATTEMPT_COPIES = ("marker.py:marker_holds", "dispatcher-invoke.sh:merge_attempt_marker")
HOLDS = ("marker.py:decide_holds", "dispatcher-poll.sh:conflict_round_rule (marker decide)",
         "dispatcher-invoke.sh:conflict_round_state (resume, marker decide)",
         "dispatcher-invoke.sh:marker_holds (resume shim, marker holds)")  # fmt: skip
CONFLICT = ("conflict_round.py:decide_conflict_round (conflict-round.sh:conflict_round_rule, "
            "dispatcher-invoke.sh:check_review_loop_pr)",
            "dispatcher-poll.sh:CONFLICT_DUE")
GREEN = ("merge-gate-summary:_checks_value", "conflict_round.py:pytest_green (dispatcher-invoke.sh:conflict_round_outcome)")
ROUTING = ("admission.py:review_path", "review-routing.sh:review_path_of (poll)",
           "dispatcher-invoke.sh:admission_executor + is_review_loop_story (new work, resume)")
PHRASE = CODEX_REVIEW_TRIGGER_PHRASE
OUTCOME = ("session_blocker.py:post_implement_outcome", "dispatcher-invoke.sh:hand_off_to_codex_review_loop (shim)")


def declaration(by: str, kind: str = "dependency", at: str = T0, author: str = PO, association: str = "OWNER") -> dict[str, Any]:
    body = f"## Blocked Declaration\nType: {kind}\nDeclared by: {by}\nBlocks: #{STORY}\n"
    return comment(author, body, at, association=association)


def finding(at: str) -> dict[str, Any]:
    return comment(PO, f"## Session Summary\nCommand: implement\nIssue/PR: #{STORY}\nNext: finding", at, association="OWNER")


def no_pr(**kw: Any) -> dict[str, Any]:
    return {**facts(**kw), "no_pr": True}


def heads(count: int) -> list[dict[str, Any]]:
    """Findings markers on ``count`` heads, the current head last."""

    return [comment(BK, findings(f"{i:x}" * 40), T_FIND) for i in range(1, count)] + FOUND


CASES: dict[str, dict[str, tuple[dict[str, Any], dict[str, str]]]] = {
    "fix_round_due": {
        "findings-on-head": (facts(prc=FOUND), same(DUE, "due")),
        "findings-on-older-head": (facts(prc=[comment(BK, findings(OLD), T_FIND)]), same(DUE, "not due")),
        "findings-by-another-account": (facts(prc=[comment(OTHER, findings(), T_FIND)]), same(DUE, "not due")),
        # Divergence (4) of #556, option A: a tried round stays due (its WIP place in fix_round), and the
        # conflict rule reads start, which is false: fix_round_attempt_once_per_head "attempt" has no round.
        "findings-then-attempt": (facts(prc=FOUND, story=[comment(BOT, ATTEMPT, T0)]), same(DUE, "due")),
        "pr-comments-unreadable": (facts(prc=FOUND, fail=("prc",)), same(DUE, "unreadable")),
        "story-comments-unreadable": (facts(prc=FOUND, fail=("story",)), same(DUE, "unreadable")),
    },
    "fix_round_attempt_once_per_head": {
        "no-attempt": (facts(prc=FOUND), same(TRIED, "round")),
        "attempt": (facts(prc=FOUND, story=[comment(BOT, ATTEMPT, T0)]), same(TRIED, "no round")),
        "attempt-then-po-unblock": (facts(prc=FOUND, story=[comment(BOT, ATTEMPT, T0), unblock(T1)]), same(TRIED, "round")),
        "attempt-then-newer-findings": (facts(prc=[comment(BK, findings(), T1)], story=[comment(BOT, ATTEMPT, T0)]),
                                        same(TRIED, "round")),
        "attempt-by-another-account": (facts(prc=FOUND, story=[comment(OTHER, ATTEMPT, T0)]), same(TRIED, "round")),
        "newest-attempt-listed-first": (
            facts(prc=FOUND, story=[comment(BOT, ATTEMPT, T1), unblock(T0), comment(BOT, ATTEMPT, T_EARLY)]),
            same(TRIED, "no round")),
        "story-comments-unreadable": (facts(prc=FOUND, story=[comment(BOT, ATTEMPT, T0)], fail=("story",)),
                                      same(TRIED, "no round")),
    },
    "fix_round_max": {
        "third-round": (facts(prc=heads(3)), same(MAX, "fix round")),
        "fourth-round": (facts(prc=heads(4)), same(MAX, "blocked")),
        "pr-comments-unreadable": (facts(prc=heads(4), fail=("prc",)), same(MAX, "none")),
    },
    "no_push_round_expected": {
        "phrase": (facts(prc=[comment(MEMBER, PHRASE, T0)]), same(REQUEST, "request")),
        "phrase-upper-case-after-blank-line": (facts(prc=[comment(MEMBER, f"\n  {PHRASE.upper()}  \nthanks", T0)]),
                                               same(REQUEST, "request")),
        "phrase-with-crlf": (facts(prc=[comment(MEMBER, f"{PHRASE}\r\nthanks", T0)]), same(REQUEST, "request")),
        "phrase-on-second-line": (facts(prc=[comment(MEMBER, f"Please\n{PHRASE}", T0)]), same(REQUEST, "none")),
        "phrase-with-more-text": (facts(prc=[comment(MEMBER, f"{PHRASE} again", T0)]), same(REQUEST, "none")),
        "phrase-by-a-bot": (facts(prc=[comment("ci[bot]", PHRASE, T0, user_type="Bot")]), same(REQUEST, "none")),
        "pr-comments-unreadable": (facts(prc=[comment(MEMBER, PHRASE, T0)], fail=("prc",)), same(REQUEST, "none")),
    },
    "hand_off_pending": {
        "pending": (facts(story=[comment(BOT, PENDING, T0)]), same(HAND_OFF, "pending")),
        "pending-then-done": (facts(story=[comment(BOT, PENDING, T0), comment(BOT, DONE, T1)]), same(HAND_OFF, "none")),
        "pending-then-po-unblock": (facts(story=[comment(BOT, PENDING, T0), unblock(T1)]), same(HAND_OFF, "none")),
        "pending-by-another-account": (facts(story=[comment(OTHER, PENDING, T0)]), same(HAND_OFF, "none")),
        # Resolved by #648: matched by PR, not by head (#478), at every entry.
        "pending-for-older-head": (facts(story=[comment(BOT, PENDING_OLD, T0)]), same(HAND_OFF, "pending")),
        "newest-pending-listed-first": (
            facts(story=[comment(BOT, PENDING, T1), comment(BOT, DONE, T0), comment(BOT, PENDING, T_EARLY)]),
            same(HAND_OFF, "pending")),
        "story-comments-unreadable": (facts(story=[comment(BOT, PENDING, T0)], fail=("story",)), same(HAND_OFF, "none")),
    },
    "merge_owner_evidence": {
        "marker-on-head": (facts(prc=[comment(BOT, OWNER, T0)]), same(OWNERSHIP, "owned")),
        "no-marker": (facts(), same(OWNERSHIP, "not owned")),
        "marker-by-another-account": (facts(prc=[comment(OTHER, OWNER, T0)]), same(OWNERSHIP, "not owned")),
        "evidence-pending-copy": (facts(prc=[comment(BOT, OWNER_PENDING, T0)]), same(OWNERSHIP, "owned")),
        "evidence-pending-copy-for-older-head": (facts(prc=[comment(BOT, OWNER_PENDING.replace(HEAD, OLD), T0)]),
                                                 same(OWNERSHIP, "not owned")),
        "marker-then-po-unblock": (facts(prc=[comment(BOT, OWNER, T0), unblock(T1)]), same(OWNERSHIP, "owned")),
        "pr-comments-unreadable": (facts(prc=[comment(BOT, OWNER, T0)], fail=("prc",)), same(OWNERSHIP, "unreadable")),
        "mergeability-unknown": (facts(prc=[comment(BOT, OWNER, T0)], mergeable=None),
                                 {**same(OWNERSHIP, "owned"), OWNERSHIP[2]: "unknown",
                                  OWNERSHIP[4]: "skipped (mergeability unknown)"}),
    },
    "attempt_once_per_head": {
        "no-attempt": (facts(), same(ATTEMPT_COPIES, "attempt")),
        "attempt-on-head": (facts(story=[comment(BOT, MERGE_ATTEMPT, T0)]), same(ATTEMPT_COPIES, "no attempt")),
        "attempt-then-po-unblock": (facts(story=[comment(BOT, MERGE_ATTEMPT, T0), unblock(T1)]),
                                    same(ATTEMPT_COPIES, "attempt")),
        "attempt-by-another-account": (facts(story=[comment(OTHER, MERGE_ATTEMPT, T0)]), same(ATTEMPT_COPIES, "attempt")),
        "story-comments-unreadable": (facts(story=[comment(BOT, MERGE_ATTEMPT, T0)], fail=("story",)),
                                      same(ATTEMPT_COPIES, "no attempt")),
    },
    "marker_holds": {
        "no-marker": (facts(mergeable=False), same(HOLDS, "start")),
        "marker": (facts(mergeable=False, story=[comment(BOT, CONFLICT_ATTEMPT, T0)]), same(HOLDS, "no start")),
        "marker-then-po-unblock": (facts(mergeable=False, story=[comment(BOT, CONFLICT_ATTEMPT, T0), unblock(T1)]),
                                   same(HOLDS, "start")),
        "po-unblock-then-marker": (facts(mergeable=False, story=[unblock(T0), comment(BOT, CONFLICT_ATTEMPT, T1)]),
                                   same(HOLDS, "no start")),
        "marker-by-another-account": (facts(mergeable=False, story=[comment(OTHER, CONFLICT_ATTEMPT, T0)]),
                                      same(HOLDS, "start")),
        "marker-for-older-head": (facts(mergeable=False, story=[comment(BOT, CONFLICT_ATTEMPT.replace(HEAD, OLD), T0)]),
                                  same(HOLDS, "start")),
        "newest-marker-listed-first": (
            facts(mergeable=False, story=[comment(BOT, CONFLICT_ATTEMPT, T1), unblock(T0),
                                          comment(BOT, CONFLICT_ATTEMPT, T_EARLY)]),
            same(HOLDS, "no start")),
        "oldest-marker-listed-first": (
            facts(mergeable=False, story=[comment(BOT, CONFLICT_ATTEMPT, T_EARLY), unblock(T1),
                                          comment(BOT, CONFLICT_ATTEMPT, T0)]),
            same(HOLDS, "start")),
        "story-comments-unreadable": (facts(mergeable=False, story=[comment(BOT, CONFLICT_ATTEMPT, T0)],
                                            fail=("story",)), same(HOLDS, "no start")),
    },
    "conflict_round_owed": {
        "conflicting": (facts(mergeable=False), same(CONFLICT, "owed")),
        "conflicting-tried": (facts(mergeable=False, story=[comment(BOT, CONFLICT_ATTEMPT, T0)]), same(CONFLICT, "nothing")),
        "conflicting-blocked": (facts(mergeable=False, story=[comment(PO, "## Blocked Declaration\nType: dependency\n", T0)]),
                                same(CONFLICT, "nothing")),
        "mergeability-unknown": (facts(mergeable=None), same(CONFLICT, "nothing")),
        "conflicting-in-merge-step": (facts(mergeable=False, gates_pass=True), same(CONFLICT, "owed")),
        "conflicting-with-findings": (facts(mergeable=False, prc=FOUND), same(CONFLICT, "nothing")),
        "pr-unreadable": (facts(mergeable=False, fail=("pr",)), same(CONFLICT, "unreadable")),
        "story-comments-unreadable": (facts(mergeable=False, fail=("story",)), same(CONFLICT, "unreadable")),
    },
    "pytest_check_green": {
        "success": (facts(checks=[run("success")]), same(GREEN, "green")),
        "failure": (facts(checks=[run("failure")]), same(GREEN, "not green")),
        "pending": (facts(checks=[run(None)]), same(GREEN, "not green")),
        "absent": (facts(), same(GREEN, "not green")),
        "rerun-green-after-failure": (facts(checks=[run("failure", T0), run("success", T1)]), same(GREEN, "green")),
        "other-check-failing": (facts(checks=[run("success"), run("failure", name="lint")]), same(GREEN, "green")),
        "check-runs-unreadable": (facts(checks=[run("success")], fail=("checks",)), same(GREEN, "not green")),
    },
    "review_path_routing": {
        "claude-opus": (facts(labels=("claude-code-opus",)), same(ROUTING, "loop")),
        "claude-haiku": (facts(labels=("claude-code-haiku",)), same(ROUTING, "loop")),
        "codex": (facts(labels=("codex",)), same(ROUTING, "session")),
        "two-executors": (facts(labels=("codex", "claude-code-opus")), same(ROUTING, "none")),
        "unknown-executor": (facts(labels=("someone",)), same(ROUTING, "none")),
    },
    "post_implement_outcome": {
        "no-pr-no-blocker": (no_pr(), same(OUTCOME, "blocker")),
        "no-pr-session-declaration": (no_pr(story=[declaration("claude-code-session")]), same(OUTCOME, "declaration kept")),
        "no-pr-person-declaration": (no_pr(story=[declaration("someone", "decision", author=MEMBER, association="MEMBER")]),
                                     same(OUTCOME, "declaration kept")),
        "no-pr-session-declaration-then-po-unblock": (no_pr(story=[declaration("claude-code-session"), unblock(T1)]),
                                                      same(OUTCOME, "blocker")),
        "no-pr-finding": (no_pr(story=[finding(T0)]), same(OUTCOME, "finding")),
        "no-pr-finding-then-po-unblock": (no_pr(story=[finding(T0), unblock(T1)]), same(OUTCOME, "blocker")),
        "no-pr-finding-and-session-declaration": (no_pr(story=[finding(T0), declaration("claude-code-session")]),
                                                  same(OUTCOME, "declaration kept")),
        "no-pr-dispatcher-declaration": (no_pr(story=[declaration("dispatcher", "external")]), same(OUTCOME, "blocker")),
        "no-pr-story-comments-unreadable": (no_pr(story=[declaration("claude-code-session")], fail=("story",)),
                                            same(OUTCOME, "blocker")),
        "pr-list-unreadable": (no_pr(story=[declaration("claude-code-session")], fail=("list",)),
                                same(OUTCOME, "declaration kept")),
        "draft-pr": (facts(draft=True), same(OUTCOME, "blocker")),
        "draft-pr-conflicting": (facts(draft=True, mergeable=False), same(OUTCOME, "conflict blocker")),
        "draft-pr-mergeability-unknown": (facts(draft=True, mergeable=None), same(OUTCOME, "blocker")),
        "draft-pr-unreadable": (facts(draft=True, fail=("pr",)), same(OUTCOME, "blocker")),
        "draft-pr-pytest-pending": (facts(draft=True, checks=[run(None)]), same(OUTCOME, "draft pending")),  # #841
        "draft-pr-pytest-red": (facts(draft=True, checks=[run("failure")]), same(OUTCOME, "blocker")),
        "draft-pr-pytest-checks-unreadable": (facts(draft=True, checks=[run(None)], fail=("checks",)), same(OUTCOME, "blocker")),
        "draft-pr-pytest-pending-conflicting": (facts(draft=True, mergeable=False, checks=[run(None)]),
                                                same(OUTCOME, "conflict blocker")),
        "ready-pr": (facts(), same(OUTCOME, "hand-off")),
        "ready-pr-with-session-declaration": (facts(story=[declaration("claude-code-session")]), same(OUTCOME, "hand-off")),
        "round-pushed-nothing": (facts(prc=FOUND, head_before=HEAD), same(OUTCOME, "blocker")),
        "round-pushed-a-commit": (facts(prc=FOUND, head_before=OLD), same(OUTCOME, "hand-off")),
        "round-pushed-nothing-waiting-for-po": (
            facts(prc=FOUND, head_before=HEAD, story=[declaration("claude-code-session", "decision")]),
            same(OUTCOME, "waits for PO")),
        "round-pushed-nothing-pr-comments-unreadable": (facts(prc=FOUND, head_before=HEAD, fail=("prc",)),
                                                        same(OUTCOME, "hand-off")),
    },
}  # fmt: skip

# Every case whose copies decide differently, with its resolution class under the #525 divergence decision.
DIVERGENCES: dict[tuple[str, str], tuple[str, str]] = {
    ("merge_owner_evidence", "mergeability-unknown"): (
        "contract", "The conflict rule decides nothing while mergeability is unknown (issue #449), and the poll skips "
                    "the PR; ownership itself is evidence on the head: the consolidated rule reads it apart from "
                    "mergeability."),
}

# Divergences that a consolidation story resolved: the copies now agree on the case, so it is no longer a
# divergence. Each case names its #525 class and how it was resolved (issue #628, AC 3).
RESOLVED: dict[tuple[str, str], tuple[str, str]] = {
    ("fix_round_due", "findings-then-attempt"): (
        "PO decision", "Resolved by #652 under the PO decision of 2026-11-16 on #556 (option A), case (4): a tried "
                       "round keeps its WIP place in fix_round (due), and the conflict rule reads the same due/attempted "
                       "outputs of in_flight.py decide_fix_round, the one rule every entry calls."),
    ("fix_round_due", "pr-comments-unreadable"): (
        "read defect", "Resolved by #652: every entry skips the story this run; the review step of plan_in_flight asks "
                       "the conflict rule, which fails closed, and the resume pass's fix round reads it as unreadable."),
    ("fix_round_attempt_once_per_head", "newest-attempt-listed-first"): (
        "contract", "Resolved by #628: marker_holds (#262/#293) holds the newest own marker by created_at, not the "
                    "last in list order; marker.py decide_holds is the one rule, and conflict_round_rule calls it."),
    ("hand_off_pending", "pending-for-older-head"): (
        "contract", "Resolved by #648: a pending hand-off is matched by PR, not by head (issue #478); resume_fix_round "
                    "no longer matches the full marker with the head and asks in_flight.py hand_off_pending, the one "
                    "rule, through complete_pending_hand_off."),
    ("hand_off_pending", "newest-pending-listed-first"): (
        "contract", "Resolved by #628: as newest-attempt-listed-first; the marker_holds shim now takes the newest "
                    "pending marker by created_at, as hand_off_pending does."),
    ("merge_owner_evidence", "evidence-pending-copy"): (
        "PO decision", "Resolved by #651 under the PO decision of 2026-11-16 on #556 (option A), case (5): the "
                       "evidence-pending copy (#348) is merge-owner evidence; marker.py decide_merge_owner is the one "
                       "rule, and the merge script and the resume pass's merge step now accept it too."),
    ("merge_owner_evidence", "marker-then-po-unblock"): (
        "PO decision", "Resolved by #651 under the PO decision of 2026-11-16 on #556 (option A), case (6): a PO "
                       "/unblock does not void merge-owner evidence; dispatcher-merge.sh no longer uses marker holds."),
    ("merge_owner_evidence", "pr-comments-unreadable"): (
        "read defect", "Resolved by #651: the resume pass's merge step no longer counts a failed read as owned; it "
                       "runs no /merge this run, as the other entries fail closed."),
    ("fix_round_max", "fourth-round"): (
        "contract", "Resolved by #683: conflict_round.py decide_fix_round_limit is the one rule; the resume pass's fix "
                    "round asks it through hpw dispatcher conflict-round fix-round-max, and plan_in_flight applies it "
                    "as over_max on the fix_round entry, so both entries decide blocked."),
    ("conflict_round_owed", "conflicting-in-merge-step"): (
        "contract", "Resolved by #683: the poll applies the one rule (conflict_round.py decide_conflict_round) to "
                    "merge-step and fix-round rows too, as the resume pass does, so both entries owe the round."),
    ("conflict_round_owed", "conflicting-with-findings"): (
        "contract", "Resolved by #683, as conflicting-in-merge-step, for a fix-round row: the rule gives fix-round-due "
                    "at both entries, so neither owes a conflict round."),
}

REQUIRED_KINDS = {
    "unreadable facts": [("conflict_round_owed", "pr-unreadable"), ("pytest_check_green", "check-runs-unreadable"),
                         ("fix_round_due", "pr-comments-unreadable"), ("fix_round_max", "pr-comments-unreadable"),
                         ("post_implement_outcome", "draft-pr-unreadable"), ("post_implement_outcome", "pr-list-unreadable")],
    "failed marker read": [("fix_round_attempt_once_per_head", "story-comments-unreadable"),
                           ("hand_off_pending", "story-comments-unreadable"),
                           ("attempt_once_per_head", "story-comments-unreadable"),
                           ("marker_holds", "story-comments-unreadable"),
                           ("merge_owner_evidence", "pr-comments-unreadable"),
                           ("no_push_round_expected", "pr-comments-unreadable"),
                           ("post_implement_outcome", "no-pr-story-comments-unreadable")],
    "unknown mergeability": [("conflict_round_owed", "mergeability-unknown"),
                             ("merge_owner_evidence", "mergeability-unknown"),
                             ("post_implement_outcome", "draft-pr-mergeability-unknown")],
}  # fmt: skip

# Inventory rules of this group not in CASES yet, with the follow-up that records them.
DEFERRED: set[str] = set()

ALL_CASES = [(rule, case) for rule, cases in CASES.items() for case in cases]


@pytest.mark.parametrize(("rule", "case"), ALL_CASES, ids=[f"{r}-{c}" for r, c in ALL_CASES])
def test_ac1_each_copy_decides_as_recorded(rule, case, tmp_path):
    f, baseline = CASES[rule][case]

    decisions = DECIDE[rule](f, tmp_path)

    assert decisions == baseline


@pytest.mark.parametrize(("rule", "case"), ALL_CASES, ids=[f"{r}-{c}" for r, c in ALL_CASES])
def test_ac2_a_case_is_listed_as_a_divergence_exactly_when_its_copies_differ(rule, case):
    decisions = set(CASES[rule][case][1].values())
    assert (len(decisions) > 1) == ((rule, case) in DIVERGENCES)


def test_ac2_each_divergence_has_a_resolution_class_and_a_known_case():
    for (rule, case), (kind, resolution) in DIVERGENCES.items():
        assert case in CASES[rule], (rule, case)
        assert kind in RESOLUTION_CLASSES and resolution, (rule, case)


def test_ac3_each_resolved_divergence_names_its_case_and_now_agrees():
    for (rule, case), (kind, resolution) in RESOLVED.items():
        assert (rule, case) not in DIVERGENCES and kind in RESOLUTION_CLASSES and resolution, (rule, case)
        assert len(set(CASES[rule][case][1].values())) == 1, (rule, case)


def test_ac1_the_cases_cover_read_errors_and_unknown_mergeability():
    for kind, cases in REQUIRED_KINDS.items():
        for rule, case in cases:
            assert case in CASES[rule], (kind, rule, case)


def test_ac1_each_rule_of_the_group_is_recorded_or_deferred():
    group = {"merge_owner_evidence", "hand_off_pending", "fix_round_due", "fix_round_attempt_once_per_head",
             "fix_round_max", "attempt_once_per_head", "conflict_round_owed", "pytest_check_green",
             "no_push_round_expected", "post_implement_outcome", "review_path_routing", "marker_holds"}  # fmt: skip
    assert set(CASES) | DEFERRED == group and not set(CASES) & DEFERRED


def test_ac1_every_implementation_file_of_the_inventory_row_is_a_recorded_copy():
    doc = (REPO_ROOT / "docs" / "DISPATCHER-DECISIONS.md").read_text(encoding="utf-8")
    for rule, cases in CASES.items():
        row = next(line for line in doc.splitlines() if line.startswith(f"| `{rule}` |"))
        files = {Path(p).name for p in re.findall(r"`((?:scripts|src)/[^`]+)`", row.split(" | ")[2])}
        copies = {m for _, baseline in cases.values() for name in baseline
                  for m in re.findall(r"([\w.-]+):", name)}  # fmt: skip
        assert files <= copies, (rule, files - copies)


def test_doc_links_each_rule_to_its_fixtures_and_lists_each_divergence():
    doc = (REPO_ROOT / "docs" / "DISPATCHER-DECISIONS.md").read_text(encoding="utf-8")
    section = doc.split("## Parity baseline", 1)[1]
    assert "tests/test_dispatcher_parity_review_loop.py" in section
    for rule in [*CASES, *DEFERRED]:
        assert f"`{rule}`" in section, rule
    for (rule, case), (kind, _) in DIVERGENCES.items():
        assert re.search(rf"`{rule}`[^\n]*`{case}`[^\n]*{kind}", section), (rule, case)


# ── Entry equivalence of the one fix-round rule (issue #652, AC 2) ────────────
# The same facts go through the poll path and the resume path. Each path reads due, attempted and start
# from the one rule: the poll through plan_in_flight (due) and the fields conflict_round_rule reads, the
# resume pass through the fix_round_facts shim of resume_fix_round. A path changed to decide differently
# (a copy of its own, another marker or another account) fails here.

EQUIVALENCE: dict[str, tuple[dict[str, Any], tuple[bool, bool, bool]]] = {
    "findings-on-head": (facts(prc=FOUND), (True, False, True)),
    "no-findings": (facts(), (False, False, False)),
    "findings-on-older-head": (facts(prc=[comment(BK, findings(OLD), T_FIND)]), (False, False, False)),
    "findings-by-another-account": (facts(prc=[comment(OTHER, findings(), T_FIND)]), (False, False, False)),
    # Divergence (4) of #556, option A (PO decision of 2026-11-16): due, attempted, no round.
    "findings-then-attempt": (facts(prc=FOUND, story=[comment(BOT, ATTEMPT, T0)]), (True, True, False)),
    "attempt-then-po-unblock": (facts(prc=FOUND, story=[comment(BOT, ATTEMPT, T0), unblock(T1)]), (True, False, True)),
    "attempt-then-newer-findings": (facts(prc=[comment(BK, findings(), T1)], story=[comment(BOT, ATTEMPT, T0)]),
                                    (True, False, True)),
    "attempt-by-another-account": (facts(prc=FOUND, story=[comment(OTHER, ATTEMPT, T0)]), (True, False, True)),
    "newest-attempt-listed-first": (
        facts(prc=FOUND, story=[comment(BOT, ATTEMPT, T1), unblock(T0), comment(BOT, ATTEMPT, T_EARLY)]),
        (True, True, False)),
}  # fmt: skip


def poll_path(f: dict[str, Any], tmp: Path) -> tuple[bool, bool, bool]:
    """Due from ``plan_in_flight``; start from ``conflict_round_rule``, whose rule (#683) calls ``decide_fix_round``
    in Python and reads only ``start``, so ``attempted`` comes from that call of the one rule."""

    start = conflict_rule_start(tmp, f)
    fields = python_fix_round(f)
    assert start is not None and fields is not None
    return step(f) == "fix_round", fields["attempted"], start


def resume_path(f: dict[str, Any], tmp: Path) -> tuple[bool, bool, bool]:
    fields = resume_fix_round_facts(tmp, f)
    assert fields is not None
    return fields["due"], fields["attempted"], fields["start"]


@pytest.mark.parametrize("case", sorted(EQUIVALENCE))
def test_652_poll_and_resume_decide_the_fix_round_alike(case, tmp_path):
    f, expected = EQUIVALENCE[case]

    poll, resume = poll_path(f, tmp_path / "poll"), resume_path(f, tmp_path / "resume")

    assert poll == resume == expected, case
    python = python_fix_round(f)
    assert python is not None and (python["due"], python["attempted"], python["start"]) == expected
    # The conflict rule's word follows start on both entries (poll and conflict_round_state).
    word = resume_rule(tmp_path / "rule", f)
    assert (word == "fix-round-due") == expected[2], (case, word)
    rc, out = bash(tmp_path / "poll-rule", f, 'cat "$FACTS/pr.json" "$FACTS/story.json" "$FACTS/prc.json" '
                                              f'| conflict_round_rule "{BOT}" "{BK}" "{PO}"')  # fmt: skip
    assert rc == 0 and out == word


@pytest.mark.parametrize("fail", ["story", "prc"])
def test_652_unreadable_comments_start_no_round_on_either_entry(fail, tmp_path):
    f = facts(prc=FOUND, fail=(fail,))

    assert resume_fix_round_facts(tmp_path / "resume", f) is None
    assert resume_rule(tmp_path / "rule", f) == "unreadable"
    assert poll_rule(tmp_path / "poll", f) == "unreadable"  # the review step's conflict rule fails closed
    assert step(f) == "review" and plan(f)["in_implementation"] == []


def test_652_findings_then_attempt_keeps_the_wip_place():
    """The PO decision of 2026-11-16 on #556, case (4): the tried round stays in fix_round."""

    f, _ = EQUIVALENCE["findings-then-attempt"]
    result = plan(f)
    assert [e["number"] for e in result["fix_round"]] == [STORY] and result["in_implementation"] == [STORY]


def test_652_each_entry_calls_the_one_rule():
    # Since #683 conflict-round.sh is a shim of conflict_round.py, whose rule calls decide_fix_round itself.
    conflict_round = (LIB / "conflict-round.sh").read_text(encoding="utf-8")
    assert "dispatcher conflict-round decide" in conflict_round
    assert "move-in-implementation" not in conflict_round and "fix-round-attempt" not in conflict_round
    rule = (REPO_ROOT / "src" / "headless_pr_workflow" / "dispatcher" / "conflict_round.py").read_text(encoding="utf-8")
    decide = rule.split("def decide_conflict_round(", 1)[1].split("\ndef ", 1)[0]
    assert "decide_fix_round(" in decide and "move-in-implementation" not in rule
    shim = _function("fix_round_facts")
    assert '"$HPW_BIN" dispatcher in-flight fix-round' in shim
    for gone in ("fix_round_due", "fix_round_heads", "head_in_list", "fix_round_attempt_superseded"):
        assert not re.search(rf"^{gone}\(\)", INVOKE_TEXT, re.MULTILINE), gone
        assert not re.search(rf"\b{gone}\b", INVOKE_TEXT), gone
    resume = re.search(r"^resume_fix_round\(\) \{\n.*?^\}\n", INVOKE_TEXT, re.MULTILINE | re.DOTALL).group(0)
    hand_off = _function("hand_off_to_codex_review_loop")
    # Since #775 the fix-round step's branch is the plan's (fix_round_branch): only the hand-off check reads the shim.
    assert "fix_round_facts " not in resume and "fix_round_facts " in hand_off
    in_flight = (REPO_ROOT / "src" / "headless_pr_workflow" / "dispatcher" / "in_flight.py").read_text(encoding="utf-8")
    plan_source = in_flight.split("def plan_in_flight(", 1)[1].split("\ndef ", 1)[0]
    assert "decide_fix_round(" in plan_source and "findings_on_head" not in in_flight


# ── Entry equivalence of the conflict-round rule and the fix-round maximum (issue #683, AC 3) ──
# The same PR facts go through the poll path (plan_in_flight, then conflict_round_rule for review, merge and
# fix-round rows) and the resume pass (conflict_round_state; resume_fix_round's fix-round-max call). Both ask
# conflict_round.py. An entry changed to decide differently (the pre-#683 poll, another maximum) fails here.


def _nothing(word: str) -> str:
    return word if word in ("owed", "unreadable") else "nothing"


@pytest.mark.parametrize("case", sorted(CASES["conflict_round_owed"]))
def test_683_poll_and_resume_decide_the_conflict_round_alike(case, tmp_path):
    f, _ = CASES["conflict_round_owed"][case]

    poll, resume = poll_rule(tmp_path / "poll", f), resume_rule(tmp_path / "rule", f)

    assert _nothing(poll) == _nothing(resume), (case, poll, resume)


@pytest.mark.parametrize(("count", "expected"), [(1, "fix round"), (3, "fix round"), (4, "blocked")])
def test_683_poll_and_resume_decide_the_fix_round_limit_alike(count, expected, tmp_path):
    decisions = fix_round_max_decisions(facts(prc=heads(count)), tmp_path)

    assert set(decisions.values()) == {expected}, decisions


def test_683_an_entry_that_decides_differently_fails_the_equivalence(tmp_path):
    f, _ = CASES["conflict_round_owed"]["conflicting-in-merge-step"]
    # The pre-#683 poll checked review-step rows only: it would not owe the round the resume pass owes.
    assert _nothing(poll_rule(tmp_path / "old-poll", f, ("review",))) != _nothing(resume_rule(tmp_path / "rule", f))
    # A plan with another maximum than the resume pass's fix round decides the fourth round differently.
    row_plan = plan_in_flight([{"number": STORY, "title": "Story", "executors": ["claude-code-opus"], "review_loop": True,
                                "pr": {"number": PR, "draft": False, "head": HEAD}, "merged": False, "gates_pass": False,
                                "story_comments": [], "pr_comments": heads(4)}],
                              dispatcher=BOT, bookkeeping=BK, po=PO, fix_round_max=4)  # fmt: skip
    assert row_plan["fix_round"][0]["over_max"] is False
    assert fix_round_max_decisions(facts(prc=heads(4)), tmp_path / "max")[MAX[0]] == "blocked"


# ── Entry equivalence of the one pending hand-off rule (issue #648, AC 2) ─────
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
