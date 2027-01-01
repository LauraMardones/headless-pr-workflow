"""Status rule: ``hpw dispatcher status read`` (issue #258, ADR-010, ADR-014)."""

# Derives exactly one board status for every open issue with a known type
# (``admission.issue_type``: its one ``type:`` label, else its native type,
# issue #1086), and counts each Feature's and Epic's closed and remaining implementation
# issues, from GitHub facts alone. ``derive_status`` and ``count_progress`` are
# pure: they get no gateway, use no model and write nothing. ``read_status``
# collects the facts with read calls only: the facts of ``read_facts`` (#283) plus
# linked PRs and their merge gates, spec PRs, other Blocked Declarations and
# closed issues.
#
# Result words and exit codes: ``read`` (0), ``unreadable`` (3: the open-issue
# list, the open-PR list or the facts could not be read). A fact that cannot be
# read for one item gives that item the status ``unknown`` with the reason; the
# rule never guesses one.

from __future__ import annotations

import os
import re
from typing import Any, Mapping

from . import admission
from .facts import KNOWN_TYPES, STORY_TYPES, _FEATURE_GROUP, _PARENT_EPIC, _Facts, _labels, linked_pr, read_facts
from .gateway import Gateway, GatewayError
from .scheduler import _refine_gate
from .session_blocker import decide_open_blocker
from .write import Result, log

BLOCK = "status"
OPERATION = "read"

STATUSES = ("No spec", "In specification", "Refinement failed", "Not refined", "Blocked", "Refined", "Ready to implement",
            "In implementation", "In review", "Mergeable", "In progress", "Done")  # fmt: skip
UNKNOWN = "unknown"

_BLOCKED_TYPES = ("dependency", "external", "conflict", "resource")


def _decided(status: str, fact: str) -> tuple[str, str]:
    return status, fact


def derive_status(facts: Mapping[str, Any]) -> tuple[str, str]:
    """``(status, fact)`` for one item. Pure: the same facts give the same result.

    Keys of ``facts``: ``type`` (``epic``, ``feature``, ``story``, ``task``, ``bug`` or ``None``), ``state``
    (``open`` or ``closed``), ``unreadable`` (a reason, or ``None``), ``blocked``, ``refined``, ``ready``,
    ``stale`` (the facts' stale spec record flag), ``parent_open_epic`` (the item has an open parent Epic; always true for an Epic), ``spec_merged`` and
    ``spec_pr`` (for the item's Epic: spec merged on main; an open PR adds or changes the spec), ``refinement_failed``
    (the scheduler's ``last-refinement-failed`` fact, #476), and ``prs`` (open linked PRs, each
    ``{"number", "draft", "gates_pass"}``).

    The step of the linked PR (merge, review or a draft) is the answer of ``in_flight.plan_in_flight``
    for the first of ``prs`` (issue #708); this function only names the status for it.
    """

    kind = facts.get("type")
    if kind not in KNOWN_TYPES:
        return UNKNOWN, "no known type: label"
    if facts.get("state") == "closed":
        return _decided("Done", "the issue is closed")
    if facts.get("unreadable"):
        return UNKNOWN, str(facts["unreadable"])
    if facts.get("blocked"):
        return _decided("Blocked", "an open Blocked Declaration without resolution")

    implementation = kind in STORY_TYPES
    prs = list(facts.get("prs") or []) if implementation else []
    refined = bool(facts.get("refined"))
    spec_merged = bool(facts.get("spec_merged"))
    parented = bool(facts.get("parent_open_epic"))
    # An issue outside any open Epic has no spec to wait for; an open PR still shows its own status (gap 2).
    own_pr = not parented and bool(prs)
    # A stale spec record (the facts' ``stale`` flag, the one the in-flight gate reads) keeps the open PR's status on
    # the board while no session starts until re-refinement (E8, #698).
    stale_pr = parented and spec_merged and not refined and bool(facts.get("stale")) and bool(prs)
    own_pr = own_pr or stale_pr

    if facts.get("spec_pr") and (kind == "epic" or (not refined and not spec_merged)):
        return _decided("In specification", "an open PR adds or changes the Epic's spec")
    if not refined and not own_pr:
        if not parented:
            return _decided("No spec", "the issue has no open parent Epic and no open linked PR")
        if not spec_merged:
            return _decided("No spec", "the Epic has no merged spec and no open spec PR, and the issue is not refined")
    if facts.get("refinement_failed"):
        return _decided("Refinement failed", "the latest refine Session Summary after the current spec commit "
                                             "reports refine-check fail or unreadable, with no /unblock after it")
    if not refined and not own_pr:
        return _decided("Not refined", "the Epic's spec is merged and the issue has no refinement for the current spec")

    if not implementation:
        return _decided("In progress", "refined and not closed")
    if prs:
        number, step = prs[0]["number"], _pr_step(prs[0])
        note = "; the spec record is stale, so no session starts until it is re-refined" if stale_pr else ""
        if step == "merge":
            return _decided("Mergeable", f"the merge gates pass on the current head of PR #{number}{note}")
        if step == "review":
            return _decided("In review", f"PR #{number} is not draft and its merge gates do not all pass{note}")
        return _decided("In implementation", f"PR #{number} is open in draft{note}")
    if facts.get("ready"):
        return _decided("Ready to implement", "refined, every hard dependency closed, no open linked PR")
    return _decided("Refined", "refined and a hard dependency is open, unresolved or unreadable")


def _pr_step(pr: Mapping[str, Any]) -> str:
    """``merge``, ``review`` or ``draft``: the step ``in_flight.plan_in_flight`` puts a story with ``pr`` in.

    The board reads no marker, so the plan gets no login: no fix round, hand-off or continue step.
    """

    from .in_flight import plan_in_flight  # in_flight imports this module (other_blocker_open)

    number = int(pr["number"])
    row = {"number": number, "pr": {"number": number, "draft": bool(pr.get("draft")), "head": ""},
           "gates_pass": bool(pr.get("gates_pass"))}  # fmt: skip
    plan = plan_in_flight([row], dispatcher="", bookkeeping="", po="")
    return next((step for step in ("merge", "review") if plan[step]), "draft")


def count_progress(items: list[Mapping[str, Any]]) -> dict[str, dict[int, dict[str, int]]]:
    """Closed and total implementation issues per Feature, and Features and implementation issues per Epic.

    ``items``: ``{"number", "type", "state", "epic", "feature"}`` for every issue, open and closed. A closed
    issue counts as closed whatever its close reason. Pure.
    """

    features: dict[int, dict[str, int]] = {}
    epics: dict[int, dict[str, int]] = {}
    for item in items:
        if item.get("type") == "feature":
            features.setdefault(int(item["number"]), {"closed": 0, "total": 0})
        elif item.get("type") == "epic":
            epics.setdefault(int(item["number"]), {"features_closed": 0, "features_total": 0, "issues_closed": 0,
                                                   "issues_total": 0})  # fmt: skip
    for item in items:
        closed = item.get("state") == "closed"
        kind = item.get("type")
        epic = item.get("epic")
        if kind in STORY_TYPES:
            feature = item.get("feature")
            if feature in features:
                features[feature]["total"] += 1
                features[feature]["closed"] += closed
            if epic in epics:
                epics[epic]["issues_total"] += 1
                epics[epic]["issues_closed"] += closed
        elif kind == "feature" and epic in epics:
            epics[epic]["features_total"] += 1
            epics[epic]["features_closed"] += closed
    return {"epics": epics, "features": features}


def _kind(issue: Mapping[str, Any]) -> str | None:
    return admission.issue_type(_labels(dict(issue)), admission.native_type(issue))


def other_blocker_open(facts: _Facts, comments: list[dict[str, Any]], *, po_unblock: bool = False) -> bool:
    """An open Blocked Declaration of type dependency, external, conflict or resource (see the command page).

    A thin shim (issue #649): the one open-blocker rule, ``session_blocker.decide_open_blocker``, decides
    with these four types; a later trusted ``Unblocked`` comment lifts it, and a later standalone PO
    ``/unblock`` line only when the caller passes ``po_unblock=True`` (#578).
    """

    return decide_open_blocker(facts, comments, types=_BLOCKED_TYPES, po_unblock=po_unblock) is not None


def _epic_refined(entry: Mapping[str, Any]) -> bool:
    refinement, blocker, record = entry.get("refinement"), entry.get("decision_blocker"), entry.get("record") or {}
    if refinement is None or blocker is None:
        return False
    if entry["spec"]["state"] == "merged" and record.get("state") != "current":
        return False
    if refinement["refine_check"] != "pass" or blocker["state"] == "open":
        return False
    return not (blocker["state"] == "unblocked" and str(refinement["created_at"] or "") <= blocker["unblocked_at"])


def _refinement_failed(entry: Mapping[str, Any], spec: Mapping[str, Any]) -> bool:
    """The scheduler's ``last-refinement-failed`` gate, with the Epic's spec merged (the rule is the scheduler's).

    The gate also reads ``refinement.waits_for_spec``, so the merge of the spec a summary waits for lifts both (#872).
    """

    return spec.get("state") == "merged" and _refine_gate(dict(entry), dict(spec)) == "last-refinement-failed"


def read_status(gateway: Gateway, repo: str, *, epic: int | None = None, env: Mapping[str, str] | None = None) -> Result:
    """Derive the status of every open typed issue (or of one Epic and the issues under it) and the progress counts."""

    env = os.environ if env is None else env
    try:
        return _read(gateway, epic, env)
    except GatewayError as exc:
        log(f"[STATUS] unreadable: {exc}")
        return Result(OPERATION, "unreadable", error=str(exc), fields={"items": [], "progress": None}, block=BLOCK)


def _read(gateway: Gateway, only_epic: int | None, env: Mapping[str, str]) -> Result:
    facts_result = read_facts(gateway, "", epic=only_epic, env=env)
    if facts_result.result != "read":
        raise GatewayError("read facts", facts_result.error or "the facts could not be read")
    epics = {int(e["number"]): e for e in facts_result.fields["epics"]}
    entries = facts_result.fields["issues"]
    open_issues = {int(i["number"]): i for i in gateway.list_open_issues() if isinstance(i.get("number"), int)}
    prs = [p for p in gateway.list_open_prs() if isinstance(p.get("number"), int)]
    helper = _Facts(gateway, env)

    spec_pr: dict[int, bool | None] = {}
    if epics:
        touched: list[list[str]] | None = []
        for pr in prs:
            try:
                touched.append(gateway.pr_files(int(pr["number"])))
            except GatewayError:
                touched = None
                break
        for number in epics:
            pattern = re.compile(rf"^specs/{number}-[^/]+/spec\.md$")
            spec_pr[number] = None if touched is None else any(pattern.match(f) for files in touched for f in files)

    gates: dict[tuple[int, str], bool] = {}

    def log_gate_failure(number: int, head: str) -> None:
        # The line of the read just made: no second read, which would spend the rate limit behind a wait.
        line = gateway.merge_gate_line(number, head)
        if not line:
            return
        unavailable = [f"{name}=warn(unavailable)" for name in ("checks", "threads") if f"{name}=warn(unavailable)" in line]
        if unavailable:
            log(f"[STATUS] merge gates of PR #{number} at {head} unreadable: {unavailable[0]}; {line}")
        else:
            log(f"[STATUS] merge gates of PR #{number} at {head} do not pass: {line}")

    def gates_pass(pr: Mapping[str, Any]) -> bool:
        head = str((pr.get("head") or {}).get("sha") or "")
        key = (int(pr["number"]), head)
        if key not in gates:
            try:
                gates[key] = gateway.merge_gates_pass(key[0], head)
            except GatewayError as exc:
                log(f"[STATUS] merge gates of PR #{key[0]} at {head} unreadable: {exc.step}: {exc.reason}")
                gates[key] = False
            else:
                if not gates[key]:
                    log_gate_failure(key[0], head)
        return gates[key]

    def linked(number: int) -> list[dict[str, Any]]:
        # The linked-PR rule (facts.linked_pr): of two open linked PRs the first counts, as on every entry point.
        pr = linked_pr(prs, number)
        if pr is None:
            return []
        draft = bool(pr.get("draft"))
        return [{"number": int(pr["number"]), "draft": draft, "gates_pass": False if draft else gates_pass(pr)}]

    def blocked_and_reason(number: int, decision: Mapping[str, Any] | None, *, read_own: bool) -> tuple[bool, str | None]:
        """Whether the item has an open blocker, or why that cannot be told. ``read_own``: the facts skipped its comments."""

        if decision is None and not read_own:
            return False, "decision blocker unreadable"
        try:
            comments = gateway.list_comments(number)
        except GatewayError as exc:
            return False, exc.step
        decision = helper.decision_blocker(comments) if decision is None else decision
        return decision["state"] == "open" or other_blocker_open(helper, comments, po_unblock=True), None

    items: list[dict[str, Any]] = []
    for number, entry in epics.items():
        kind = "epic"
        blocked, reason = blocked_and_reason(number, entry.get("decision_blocker"), read_own=False)
        record = entry.get("record") or {}
        unreadable = reason or (str(record.get("reason") or "unreadable: spec record") if record.get("state") == "unreadable" else None)
        unreadable = unreadable or (f"unreadable: spec PRs of #{number}" if spec_pr[number] is None else None)
        items.append(_item(number, kind, {
            "type": kind, "state": "open", "unreadable": unreadable, "blocked": blocked,
            "refined": _epic_refined(entry), "parent_open_epic": True, "spec_merged": entry["spec"]["state"] == "merged",
            "spec_pr": bool(spec_pr[number]), "prs": [],
            "refinement_failed": _refinement_failed({**entry, "type": "epic"}, entry["spec"])}))  # fmt: skip
    for entry in entries:
        number, kind = int(entry["number"]), entry["type"]
        parent = entry.get("epic")
        in_epic = parent in epics
        unreadable = None
        for reason in entry["reasons"]:
            if reason.startswith("unreadable"):
                unreadable = reason
        blocked = False
        if unreadable is None:
            blocked, unreadable = blocked_and_reason(number, entry.get("decision_blocker"), read_own=True)
        if unreadable is None and in_epic and spec_pr[parent] is None:
            unreadable = f"unreadable: spec PRs of #{parent}"
        items.append(_item(number, kind, {
            "type": kind, "state": "open", "unreadable": unreadable, "blocked": blocked,
            "refined": bool(entry["refined"]), "ready": bool(entry["ready"]), "parent_open_epic": in_epic,
            "stale": bool(entry.get("stale")), "spec_merged": in_epic and epics[parent]["spec"]["state"] == "merged",
            "spec_pr": bool(in_epic and spec_pr[parent]), "prs": linked(number) if unreadable is None else [],
            "refinement_failed": in_epic and _refinement_failed(entry, epics[parent]["spec"])}))  # fmt: skip

    for item in sorted(items, key=lambda i: i["number"]):
        log(f"[STATUS] #{item['number']} {item['type']} {item['status']}: {item['fact']}")
    items.sort(key=lambda i: i["number"])

    progress: Any
    try:
        progress = _progress(gateway, open_issues, epics, only_epic)
    except GatewayError as exc:
        log(f"[STATUS] progress unreadable: {exc}")
        progress = None
    return Result(OPERATION, "read", fields={"items": items, "progress": progress}, block=BLOCK)


def _item(number: int, kind: str, facts: dict[str, Any]) -> dict[str, Any]:
    status, fact = derive_status(facts)
    return {"number": number, "type": kind, "status": status, "fact": fact}


def _progress(gateway: Gateway, open_issues: dict[int, dict[str, Any]], epics: dict[int, dict[str, Any]],
              only_epic: int | None) -> dict[str, Any]:  # fmt: skip
    rows = []
    for state, issues in (("open", open_issues.values()), ("closed", gateway.list_closed_issues())):
        for issue in issues:
            kind = _kind(issue)
            if kind is None or not isinstance(issue.get("number"), int):
                continue
            body = str(issue.get("body") or "")
            parent = _PARENT_EPIC.search(body)
            group = _FEATURE_GROUP.search(body)
            number = int(issue["number"])
            epic = number if kind == "epic" else int(parent.group(1)) if parent else None
            rows.append({"number": number, "type": kind, "state": state, "epic": epic,
                         "feature": int(group.group(1)) if group and kind in STORY_TYPES else None})  # fmt: skip
    if only_epic is not None:
        rows = [r for r in rows if r["epic"] == only_epic]
    counts = count_progress(rows)
    wanted = set(epics) | {r["number"] for r in rows if r["type"] == "epic" and r["state"] == "open"}
    return {"epics": {str(n): c for n, c in sorted(counts["epics"].items()) if n in wanted},
            "features": {str(n): c for n, c in sorted(counts["features"].items())}}  # fmt: skip
