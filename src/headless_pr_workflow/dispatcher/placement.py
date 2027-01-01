"""The weekly placement list and the PO's one reply: a pure rule over injected comments (issue #1170, Feature #1162)."""

# It decides, from GitHub comments alone, which catch-all findings wait for the weekly list, whether the list is due, what it
# says, and which choices a PO reply on the catch-all Feature's issue applies. It reads no file and no network, runs no program and reads no clock
# ("now" is an argument); it has no caller yet, #1171 wires it. Nothing here writes: it returns texts.
#
# Inputs, all in the GitHub REST comment shape (``user.login``, ``user.type``, ``author_association``, ``created_at``,
# ``html_url``, ``id``, ``body``):
#   issues        records ``{number, title, state, html_url, body, comments}`` of the issues to consider;
#   placement     the comments of the catch-all Feature's issue (``CATCH_ALL_FEATURE``), where lists, replies and acknowledgements live;
#   po_login      the PO's account (``po_login_of`` reads ``DECISION_BLOCKER_PO_LOGIN``); an empty login matches none;
#   trusted       extra trusted logins, on top of the trust of ``facts._Facts.trusted`` (PO, owner/member/collaborator, bots).
#
# A sort blocker is the open-blocker rule's answer (``session_blocker.decide_open_blocker``, never a second reading) when the
# newest open ``decision`` declaration was written by the catch-all sort: its ``Declared by:`` names the catch-all sort, or
# it has no ``Declared by:`` line (the older sort blockers) and is no ``/implement`` or ``/refine`` declaration.
#
# Write order for the caller (#1171): the ``## Placement answer`` comments first, the acknowledgement last. A reply whose
# acknowledgement marker is present is complete and yields no text; every other text is omitted only when its own marker is
# among the supplied comments, so a failed write is returned again at the next check.

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping

from ..catch_all import CATCH_ALL_FEATURE
from .facts import DEFAULT_PO_LOGIN, _Facts
from .session_blocker import decide_open_blocker, read_declaration

LIST_MARKER_PREFIX = "hpw:placement-list"
ACK_MARKER_PREFIX = "hpw:placement-ack"
ANSWER_MARKER_PREFIX = "hpw:placement-answer"
ESCALATION_HEADING = "## Placement escalation"
ANSWER_HEADING = "## Placement answer"
DUE_WEEKDAY = 0  # Monday
DUE_HOUR = 6  # UTC
PO_LOGIN_VARIABLE = "DECISION_BLOCKER_PO_LOGIN"

_LIST_MARKER = re.compile(rf"\A[ \t]*<!-- {LIST_MARKER_PREFIX} week=(\d{{4}}-W\d{{2}}) issues=([\d,]*) -->", re.I)
_ACK_MARKER = re.compile(rf"<!-- {ACK_MARKER_PREFIX} reply=(\d+) -->")
_ANSWER_MARKER = re.compile(rf"<!-- {ANSWER_MARKER_PREFIX} reply=(\d+) issue=(\d+) -->")
_FEATURE_GROUP = re.compile(r"^[ \t]*Feature group:\s*#(\d+)\b", re.I | re.M)
_DELIVERY = re.compile(r"^[ \t]*Delivery:[ \t]*(.+?)[ \t]*$", re.M)
_IMMEDIATE = re.compile(r"^[ \t]*Delivery:[ \t]*immediate\b", re.I | re.M)
_QUESTION = re.compile(r"^[ \t]*Question:.*$", re.M)
_RECOMMENDATION = re.compile(r"^[ \t]*Recommendation:.*$", re.M)
_OPTIONS_HEADER = re.compile(r"^[ \t]*Options:[ \t]*(.*)$", re.M)
_OPTION_LINE = re.compile(r"^[ \t]*[a-z]\)[ \t].*$", re.I)
_NEXT_STEP = re.compile(r"^[ \t]*Next step ([a-z]):.*$", re.M)
_DECLARED_BY_SORT = re.compile(r"catch-all[ -]sort", re.I)
_OTHER_DECLARER = re.compile(r"/implement\b|/refine\b", re.I)
_CHOICE = re.compile(r"\A#(\d+): Decision ([a-z])\Z", re.I)
_ROUTINE = re.compile(r"^[ \t]*Urgency check:[ \t]*routine\b", re.I | re.M)
_ESCALATION = re.compile(rf"^{re.escape(ESCALATION_HEADING)}\b", re.M)
_PO_ANSWER_LINE = re.compile(r"\A(?:Decision [a-z]|/unblock)\Z", re.I)


def po_login_of(env: Mapping[str, str]) -> str:
    """The PO's account from ``DECISION_BLOCKER_PO_LOGIN``, ``DEFAULT_PO_LOGIN`` when it is unset or blank."""

    return (env.get(PO_LOGIN_VARIABLE) or "").strip() or DEFAULT_PO_LOGIN


def parse_time(text: Any) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _at(comment: Mapping[str, Any]) -> str:
    return str(comment.get("created_at") or "")


def _login(comment: Mapping[str, Any]) -> str:
    return str((comment.get("user") or {}).get("login") or "")


class _Trust(_Facts):
    """The trust of ``_Facts.trusted`` plus extra logins, with the PO login as given (an empty login matches none)."""

    def __init__(self, po_login: str, trusted: Iterable[str]) -> None:
        super().__init__(None, {PO_LOGIN_VARIABLE: po_login or DEFAULT_PO_LOGIN})  # type: ignore[arg-type]  # no gateway is read
        self.po_login = po_login
        self._extra = frozenset(t for t in trusted if t)

    def trusted(self, comment: dict[str, Any]) -> bool:
        return super().trusted(comment) or _login(comment) in self._extra


# ── ISO week and due ─────────────────────────────────────────────────────────


def _utc(now: datetime) -> datetime:
    return now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)


def iso_week(now: datetime) -> str:
    """The ISO week of ``now`` in UTC as ``YYYY-Www`` (2026-12-28 is 2026-W53, 2027-01-04 is 2027-W01)."""

    year, week, _ = _utc(now).isocalendar()
    return f"{year}-W{week:02d}"


def week_due_at(now: datetime) -> datetime:
    """Monday 06:00 UTC of the ISO week of ``now``."""

    moment = _utc(now)
    monday = moment.date() - timedelta(days=moment.isoweekday() - 1 - DUE_WEEKDAY)
    return datetime(monday.year, monday.month, monday.day, DUE_HOUR, tzinfo=timezone.utc)


# ── waiting rows ─────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Row:
    """One waiting issue: its open sort blocker and the lines the list copies from it verbatim."""

    issue: int
    title: str
    url: str
    blocker_url: str
    blocker_at: str
    question: str
    options: tuple[str, ...]
    recommendation: str
    next_steps: dict[str, str] = field(default_factory=dict)  # lower-case letter -> the whole ``Next step <letter>:`` line


def _is_sort_blocker(body: str) -> bool:
    declared = read_declaration(body)
    if declared is None or declared["type"] != "decision":
        return False
    by = declared["declared_by"]
    if by is None:
        return True
    return bool(_DECLARED_BY_SORT.search(by)) and not _OTHER_DECLARER.search(by)


def _blocker_lines(body: str) -> tuple[str, tuple[str, ...], str, dict[str, str]]:
    question = _QUESTION.search(body)
    recommendation = _RECOMMENDATION.search(body)
    options: list[str] = []
    header = _OPTIONS_HEADER.search(body)
    if header:
        if header.group(1).strip():
            options.append(f"Options: {header.group(1).strip()}")
        for line in body[header.end():].lstrip("\n").split("\n"):
            if not _OPTION_LINE.match(line):
                break
            options.append(line.strip())
    steps = {m.group(1).lower(): m.group(0).strip() for m in _NEXT_STEP.finditer(body)}
    return (question.group(0).strip() if question else "", tuple(options),
            recommendation.group(0).strip() if recommendation else "", steps)  # fmt: skip


def _is_weekly(body: str) -> bool:
    delivery = _DELIVERY.search(body)
    return delivery is None or delivery.group(1).strip().lower().startswith("weekly list")


def is_weekly_sort_blocker(body: str) -> bool:
    """A catch-all sort blocker (``_is_sort_blocker``) whose ``Delivery:`` line says ``weekly list`` (issue #1172, F18.2).

    The notification rule's reading: a sort blocker with no ``Delivery:`` line, or with any other value, is not weekly
    here, so it stays immediate, while the listing rule (``_is_weekly``) also lists a blocker with no line. Trust is the
    caller's check.
    """

    delivery = _DELIVERY.search(body)
    return delivery is not None and delivery.group(1).strip().lower().startswith("weekly list") and _is_sort_blocker(body)


def _escalation(comments: list[dict[str, Any]], trust: _Facts, since: str) -> dict[str, Any] | None:
    """The oldest trusted ``## Placement escalation`` with a ``Delivery: immediate`` line created after ``since``."""

    found = [c for c in comments if trust.trusted(c) and _at(c) > since and _ESCALATION.search(str(c.get("body") or ""))
             and _IMMEDIATE.search(str(c.get("body") or ""))]  # fmt: skip
    return min(found, key=_at) if found else None


def _escalated(comments: list[dict[str, Any]], trust: _Facts, since: str) -> bool:
    return _escalation(comments, trust, since) is not None


def _weekly_blocker(comments: list[dict[str, Any]], trust: _Facts) -> dict[str, Any] | None:
    """The open decision blocker (``decide_open_blocker``) when it is a sort blocker for the weekly list, or ``None``."""

    found = decide_open_blocker(trust, comments, types=("decision",))
    if found is None:
        return None
    chosen = [c for c in comments if c.get("html_url") == found["url"] and _at(c) == found["created_at"]]
    body = str(chosen[-1].get("body") or "") if chosen else ""
    return chosen[-1] if chosen and _is_sort_blocker(body) and _is_weekly(body) else None


def _row_of(issue: Mapping[str, Any], trust: _Facts, *, before: str = "") -> Row | None:
    """The issue's waiting row, read from its comments created before ``before`` (all of them when empty), or ``None``."""

    if str(issue.get("state") or "open").lower() != "open":
        return None
    feature = _FEATURE_GROUP.search(str(issue.get("body") or ""))
    if not feature or int(feature.group(1)) != CATCH_ALL_FEATURE:
        return None
    comments = [c for c in issue.get("comments") or [] if isinstance(c, dict) and (not before or _at(c) < before)]
    blocker = _weekly_blocker(comments, trust)
    if blocker is None or _escalated(comments, trust, _at(blocker)):
        return None
    question, options, recommendation, steps = _blocker_lines(str(blocker.get("body") or ""))
    return Row(issue=int(issue["number"]), title=str(issue.get("title") or ""), url=str(issue.get("html_url") or ""),
               blocker_url=str(blocker.get("html_url") or ""), blocker_at=_at(blocker), question=question, options=options,
               recommendation=recommendation, next_steps=steps)  # fmt: skip


def waiting_rows(issues: Iterable[Mapping[str, Any]], *, po_login: str, trusted: Iterable[str] = ()) -> list[Row]:
    """The open issues under the catch-all Feature whose newest open decision blocker is a sort blocker for the weekly list.

    Oldest blocker first, ties by issue number. Excluded: a closed issue, an issue of another Feature, a lifted blocker, a
    blocker that is no sort blocker, ``Delivery: immediate`` and a trusted ``## Placement escalation`` comment after the
    blocker with a ``Delivery: immediate`` line.
    """

    trust = _Trust(po_login, trusted)
    rows = [row for issue in issues if (row := _row_of(issue, trust)) is not None]
    return sorted(rows, key=lambda r: (parse_time(r.blocker_at) or datetime.min.replace(tzinfo=timezone.utc), r.issue))


# ── urgency re-check (issue #1173, F18.3) ───────────────────────────────────


def _placement_record(body: str) -> bool:
    """The automation's own placement texts and summaries, which never ask for a re-check."""

    return bool(_ESCALATION.search(body) or ANSWER_HEADING in body or _ANSWER_MARKER.search(body) or _LIST_MARKER.match(body)
                or _ACK_MARKER.search(body) or _ROUTINE.search(body) or "## Session Summary" in body)  # fmt: skip


def _po_answer(body: str) -> bool:
    lines = [line.strip() for line in body.replace("\r\n", "\n").split("\n") if line.strip()]
    return bool(lines) and all(_PO_ANSWER_LINE.match(line) for line in lines)


def urgency_recheck(issue: Mapping[str, Any], *, po_login: str, trusted: Iterable[str] = ()) -> dict[str, str] | None:
    """The waiting row's newest counting comment as ``{comment, created_at}``, or ``None`` (the ``urgency_recheck`` fact).

    Only a waiting row (``_row_of``: open, under the catch-all Feature, an open weekly sort blocker, no escalation) has
    one. A counting comment is trusted, created after the blocker and after the latest urgency record (an ``Urgency
    check: routine`` comment; an escalation ends the wait), and is no placement record, Session Summary or PO answer.
    """

    trust = _Trust(po_login, trusted)
    if _row_of(issue, trust) is None:
        return None
    comments = [c for c in issue.get("comments") or [] if isinstance(c, dict)]
    blocker = _weekly_blocker(comments, trust)
    since = _at(blocker) if blocker is not None else ""
    records = [_at(c) for c in comments if trust.trusted(c) and _at(c) > since and _ROUTINE.search(str(c.get("body") or ""))]
    since = max([since, *records])
    counting = [c for c in comments if trust.trusted(c) and _at(c) > since and not _placement_record(str(c.get("body") or ""))
                and not _po_answer(str(c.get("body") or ""))]  # fmt: skip
    if not counting:
        return None
    newest = max(counting, key=_at)
    return {"comment": str(newest.get("html_url") or ""), "created_at": _at(newest)}


def escalation_due(comments: Iterable[Mapping[str, Any]], *, po_login: str, trusted: Iterable[str] = ()) -> dict[str, Any] | None:
    """``{blocker, escalation}`` when the open weekly sort blocker has a trusted escalation after it, or ``None``.

    The ``decision_blocker`` exception of ``notify.py`` (#1173): a lifted blocker, a routine record and an escalation by
    another account or before the blocker give ``None``. ``escalation`` is the oldest one, so the event's ``since`` holds.
    """

    trust = _Trust(po_login, trusted)
    comments = [dict(c) for c in comments if isinstance(c, Mapping)]
    blocker = _weekly_blocker(comments, trust)
    if blocker is None:
        return None
    found = _escalation(comments, trust, _at(blocker))
    return {"blocker": blocker, "escalation": found} if found is not None else None


# ── list comments and due ────────────────────────────────────────────────────


def list_comments(placement: Iterable[Mapping[str, Any]], *, po_login: str, trusted: Iterable[str] = ()) -> list[dict[str, Any]]:
    """The trusted list comments of the Feature's issue as ``{week, issues, created_at, comment}``, oldest first."""

    trust = _Trust(po_login, trusted)
    found = []
    for comment in placement:
        match = _LIST_MARKER.match(str(comment.get("body") or ""))
        if match and trust.trusted(dict(comment)):
            issues = tuple(int(n) for n in match.group(2).split(",") if n)
            found.append({"week": match.group(1), "issues": issues, "created_at": _at(comment), "comment": comment})
    return sorted(found, key=lambda item: item["created_at"])


def first_delivery(issue: int, comments: Iterable[Mapping[str, Any]], placement: Iterable[Mapping[str, Any]], *,
                   po_login: str, trusted: Iterable[str] = ()) -> dict[str, Any] | None:  # fmt: skip
    """When the issue's open decision blocker first reached the PO (issue #1179, Feature #1163 → F19.1), or ``None``.

    ``None`` when the issue has no open decision blocker. Otherwise ``{via, at, url, week?, blocker_at, blocker_url}``:
    ``blocker`` for a blocker that is no weekly sort blocker (``is_weekly_sort_blocker``: ``Delivery: immediate``, no
    ``Delivery:`` line, or no sort blocker); for a weekly one the first trusted list comment created at or after the
    blocker that names the issue (``list``, with its ``week``), or an escalation before any such list (``escalation``);
    ``none`` with an empty ``at`` and ``url`` while neither exists. A later list never moves ``at``.
    """

    trust = _Trust(po_login, trusted)
    comments = [dict(c) for c in comments if isinstance(c, Mapping)]
    found = decide_open_blocker(trust, comments, types=("decision",))
    if found is None:
        return None
    chosen = [c for c in comments if c.get("html_url") == found["url"] and _at(c) == found["created_at"]]
    blocker = chosen[-1] if chosen else {"html_url": found["url"], "created_at": found["created_at"], "body": ""}
    at, url = _at(blocker), str(blocker.get("html_url") or "")
    out: dict[str, Any] = {"via": "blocker", "at": at, "url": url, "blocker_at": at, "blocker_url": url}
    if not is_weekly_sort_blocker(str(blocker.get("body") or "")):
        return out
    listed = [item for item in list_comments(placement, po_login=po_login, trusted=trusted)
              if item["created_at"] >= at and issue in item["issues"]]  # fmt: skip
    escalation = _escalation(comments, trust, at)
    if listed and (escalation is None or listed[0]["created_at"] <= _at(escalation)):
        first = listed[0]
        return {**out, "via": "list", "at": first["created_at"], "url": str(first["comment"].get("html_url") or ""),
                "week": first["week"]}  # fmt: skip
    if escalation is not None:
        return {**out, "via": "escalation", "at": _at(escalation), "url": str(escalation.get("html_url") or "")}
    return {**out, "via": "none", "at": "", "url": ""}


def is_due(now: datetime, rows: list[Row], lists: list[dict[str, Any]]) -> dict[str, Any]:
    """``{due, week, at, reason}``: due at the first check on or after Monday 06:00 UTC of an ISO week with a waiting row
    and no list comment for that week; a week whose post failed has no list comment, so it is due again at the next check."""

    week, at = iso_week(now), week_due_at(now)
    if _utc(now) < at:
        reason = f"before Monday 06:00 UTC of {week}"
    elif not rows:
        reason = f"no waiting row in {week}"
    elif any(item["week"] == week for item in lists):
        reason = f"the list for {week} exists"
    else:
        return {"due": True, "week": week, "at": at.isoformat(), "reason": f"{len(rows)} waiting, no list for {week}"}
    return {"due": False, "week": week, "at": at.isoformat(), "reason": reason}


def _first_listed(issue: int, lists: list[dict[str, Any]]) -> str:
    for item in lists:  # oldest first
        if issue in item["issues"]:
            moment = parse_time(item["created_at"])
            return moment.astimezone(timezone.utc).date().isoformat() if moment else item["created_at"]
    return ""


REPLY_INSTRUCTIONS = (
    "Reply on this issue with one line `#<n>: Decision <letter>` per issue, for example `#1146: Decision a`. "
    "A row you do not name keeps waiting. No blanket approval applies: \"all\" and \"as recommended\" are not read."
)


def list_text(week: str, rows: list[Row], lists: list[dict[str, Any]]) -> str:
    """The list comment for the Feature's issue: marker first, one row per waiting issue (oldest blocker first), then the reply instructions."""

    numbers = ",".join(str(n) for n in sorted(r.issue for r in rows))
    parts = [f"<!-- {LIST_MARKER_PREFIX} week={week} issues={numbers} -->", f"## Placement questions, week {week}"]
    for row in rows:
        block = [f"### #{row.issue} [{row.title}]({row.url})"]
        first = _first_listed(row.issue, lists)
        if first:
            block.append(f"First listed: {first}")
        block.append(f"Blocker: {row.blocker_url}")
        block += [line for line in (row.question,) if line]
        if row.options:
            block += ["Options:"] + [line for line in row.options if not line.startswith("Options:")]
        block += [line for line in (row.recommendation,) if line]
        block += [row.next_steps[letter] for letter in sorted(row.next_steps)]
        parts.append("\n".join(block))
    parts.append(REPLY_INSTRUCTIONS)
    return "\n\n".join(parts) + "\n"


# ── replies ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Reply:
    """One PO reply read once: the choices it applies, the lines that stay pending with their reason, and the record texts."""

    comment_id: int
    url: str
    login: str
    applied: list[dict[str, Any]] = field(default_factory=list)  # {issue, letter, line}
    pending: list[dict[str, Any]] = field(default_factory=list)  # {issue (int | None), line, reason}
    ack: str = ""
    answers: dict[int, str] = field(default_factory=dict)  # issue -> ``## Placement answer`` text


def _delivered(lists: list[dict[str, Any]], row: Row, reply_at: str) -> bool:
    """A list created before the reply named the issue after its blocker existed."""

    return any(item["created_at"] < reply_at and row.issue in item["issues"] and row.blocker_at <= item["created_at"] for item in lists)


def _read_lines(body: str) -> list[tuple[int | None, str, str]]:
    """``(issue, letter, line)`` per non-blank line; ``issue`` is ``None`` for a line that is not a choice line."""

    lines = []
    for raw in body.replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if not line:
            continue
        match = _CHOICE.match(line)
        lines.append((int(match.group(1)), match.group(2).lower(), line) if match else (None, "", line))
    return lines


def _answer_text(reply_id: int, url: str, login: str, issue: int, line: str, letter: str) -> str:
    return (f"<!-- {ANSWER_MARKER_PREFIX} reply={reply_id} issue={issue} -->\n{ANSWER_HEADING}\n\n"
            f"Reply: {url}\nAnswered by: @{login}\nQuoted line: `{line}`\nDecision {letter}\n")  # fmt: skip


def _ack_text(reply_id: int, url: str, applied: list[dict[str, Any]], pending: list[dict[str, Any]]) -> str:
    out = [f"<!-- {ACK_MARKER_PREFIX} reply={reply_id} -->", f"Read the reply {url} once."]
    if applied:
        out.append("Applied:\n" + "\n".join(f"- #{a['issue']}: Decision {a['letter']}" for a in applied))
    if pending:
        out.append("Pending, nothing applied:\n" + "\n".join(
            f"- {'#' + str(p['issue']) if p['issue'] is not None else '`' + p['line'] + '`'}: {p['reason']}" for p in pending))
    out.append("A row this reply does not name keeps waiting.")
    return "\n\n".join(out) + "\n"


def read_replies(issues: Iterable[Mapping[str, Any]], placement: Iterable[Mapping[str, Any]], *, po_login: str,
                 trusted: Iterable[str] = ()) -> list[Reply]:  # fmt: skip
    """Each PO reply on the Feature's issue created after a list comment, read once, oldest first; replies that yield no text are left out.

    A line ``#<n>: Decision <letter>`` applies when ``#<n>`` was a waiting row of a delivered list at the reply (the issue's
    comments before the reply are read with the one open-blocker rule), the reply names one distinct letter for it, and the
    blocker has a ``Next step <letter>:`` line. Every other line is pending with its reason. A comment of another account is
    no reply. A reply whose acknowledgement marker is among ``placement`` is complete and yields no text; every other text
    is left out when its own marker is there.
    """

    placement = [c for c in placement if isinstance(c, Mapping)]
    trust = _Trust(po_login, trusted)
    lists = list_comments(placement, po_login=po_login, trusted=trusted)
    written = [c for c in placement if trust.trusted(dict(c))]  # a marker counts as a completed write only from a trusted account
    acked = {int(m.group(1)) for c in written for m in [_ACK_MARKER.search(str(c.get("body") or ""))] if m}
    answered = {(int(m.group(1)), int(m.group(2))) for c in written for m in [_ANSWER_MARKER.search(str(c.get("body") or ""))] if m}
    by_number = {int(i["number"]): i for i in issues}
    replies: list[Reply] = []
    for comment in sorted(placement, key=_at):
        if not po_login or _login(comment) != po_login or not any(item["created_at"] < _at(comment) for item in lists):
            continue
        body = str(comment.get("body") or "")
        if _LIST_MARKER.match(body) or _ACK_MARKER.search(body) or _ANSWER_MARKER.search(body):
            continue  # the dispatcher's own text under the PO's account is no reply
        reply_id, url = int(comment.get("id") or 0), str(comment.get("html_url") or "")
        if reply_id in acked:
            continue
        letters: dict[int, dict[str, str]] = {}
        pending: list[dict[str, Any]] = []
        for issue, letter, line in _read_lines(body):
            if issue is None:
                pending.append({"issue": None, "line": line, "reason": "not a `#<n>: Decision <letter>` line; nothing applies"})
            else:
                letters.setdefault(issue, {}).setdefault(letter, line)
        applied: list[dict[str, Any]] = []
        for number in sorted(letters):
            chosen = letters[number]
            record = by_number.get(number)
            row = _row_of(record, trust, before=_at(comment)) if record is not None else None
            if row is None or not _delivered(lists, row, _at(comment)):
                pending.append({"issue": number, "line": next(iter(chosen.values())),
                                "reason": "not a waiting row of a delivered list"})  # fmt: skip
            elif len(chosen) > 1:
                pending.append({"issue": number, "line": " / ".join(chosen.values()),
                                "reason": f"more than one letter for one issue ({', '.join(sorted(chosen))})"})  # fmt: skip
            else:
                letter, line = next(iter(chosen.items()))
                if letter not in row.next_steps:
                    pending.append({"issue": number, "line": line, "reason": f"unknown letter `{letter}`: the blocker has no `Next step {letter}:` line"})
                else:
                    applied.append({"issue": number, "letter": letter, "line": line})
        if not applied and not pending:
            continue
        login = _login(comment)
        answers = {a["issue"]: _answer_text(reply_id, url, login, a["issue"], a["line"], a["letter"]) for a in applied
                   if (reply_id, a["issue"]) not in answered}  # fmt: skip
        replies.append(Reply(comment_id=reply_id, url=url, login=login, applied=applied, pending=pending,
                             ack=_ack_text(reply_id, url, applied, pending), answers=answers))  # fmt: skip
    return replies


def plan(now: datetime, issues: Iterable[Mapping[str, Any]], placement: Iterable[Mapping[str, Any]], *, po_login: str,
         trusted: Iterable[str] = ()) -> dict[str, Any]:  # fmt: skip
    """The whole rule over one read: ``{rows, due, list (text or ""), replies}``; the caller writes the texts (#1171)."""

    issues, placement = list(issues), list(placement)
    rows = waiting_rows(issues, po_login=po_login, trusted=trusted)
    lists = list_comments(placement, po_login=po_login, trusted=trusted)
    due = is_due(now, rows, lists)
    return {"rows": rows, "due": due, "list": list_text(due["week"], rows, lists) if due["due"] else "",
            "replies": read_replies(issues, placement, po_login=po_login, trusted=trusted)}  # fmt: skip
