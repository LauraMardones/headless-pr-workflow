"""`hpw trial timeline`: rebuild a trial story's timeline and classify each action (issue #814).

Read-only. Every action from the story's ready point to the deletion of the PR's
head branch gets one of two values, `automatic` or `PO action`, with its basis.
The classification never rests on an account name: a user-account action is
`automatic` only when durable job evidence proves it (a bookkeeping marker with
a verified `Run:` line, or a `[THREAD RESOLVED]` line in a bookkeeping run log).
Everything else, including an unreadable actor, is a `PO action` (fail closed).
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from .codex_review_bookkeeping import MARKER_PREFIX
from .dispatcher.trial import _START
from .github.pr_context import LinkedIssue, PullRequestContext, ReviewSummary, TimelineEvent
from .review_policy import evaluate_codex_review, evaluate_separate_session_review

AUTOMATIC = "automatic"
PO_ACTION = "PO action"
BOOKKEEPING_WORKFLOW = ".github/workflows/codex-review-bookkeeping.yml"
DISPATCHER_WORKFLOW = ".github/workflows/dispatcher.yml"
TRIAL_ISSUE = 160
# How far before a merge or cleanup event a dispatcher run holding it may have been created (runs last hours, not days).
RUN_LOOKBACK = timedelta(days=1)
# Not the literal summary line: it would register this module as a next-action producer.
READY_POINT = re.compile(r"Next\s+action\s*:\s*Ready\s+for\s+impl")

_RUN_LINE = re.compile(r"^Run: (\S+)\s*$", re.MULTILINE)
_RUN_ID = re.compile(r"/actions/runs/(\d+)")
_RESULT = re.compile(r"^Result: (\w+)", re.MULTILINE)
_LOG_TIME = re.compile(r"(\d{4}-\d\d-\d\dT[\d:.]+Z)")
_SESSION_LINE = re.compile(r"\[SESSION\] /implement #(\d+) [^\n]*apiKeySource none[^\n]*")

THREADS_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $after: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $after) {
        nodes { id isResolved resolvedBy { login __typename } }
        pageInfo { hasNextPage endCursor }
      }
    }
  }
}
"""

Gh = Callable[[list[str]], Any]
GhText = Callable[[list[str]], str]


class TimelineError(RuntimeError):
    """A required GitHub read failed (exit 2) or the story has nothing to build from (exit 1)."""

    def __init__(self, message: str, *, exit_code: int = 2) -> None:
        super().__init__(message)
        self.exit_code = exit_code


@dataclass(frozen=True)
class Reader:
    """GitHub reads only: `gh` JSON output and `gh run view --log` text, both injected."""

    repo: str
    gh: Gh
    gh_text: GhText

    def api(self, endpoint: str, *, paginate: bool = False) -> Any:
        args = ["api", *(["--paginate"] if paginate else []), endpoint]
        return self.gh(args)

    def items(self, endpoint: str, key: str) -> list[Any]:
        """Every item of a paged list endpoint (`{"<key>": [...]}` per page), read across all pages."""
        pages = self.gh(["api", "--paginate", "--slurp", endpoint]) or []
        return [item for page in pages for item in (page or {}).get(key) or []]

    def graphql(self, query: str, **variables: Any) -> Any:
        if re.match(r"\s*mutation\b", query):
            raise ValueError("hpw trial timeline makes no GitHub write")
        args = ["api", "graphql", "-f", f"query={query}"]
        for key, value in variables.items():
            args += ["-F" if isinstance(value, int) else "-f", f"{key}={value}"]
        return self.gh(args)

    def log(self, run_id: str, *, attempt: int | None = None) -> str:
        args = ["run", "view", str(run_id), "--repo", self.repo, "--log"]
        return self.gh_text(args + (["--attempt", str(attempt)] if attempt else []))


def _time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _actor_of(event: dict[str, Any]) -> dict[str, Any] | None:
    actor = event.get("actor") or event.get("user") or event.get("author")
    return actor if isinstance(actor, dict) and actor.get("login") else None


def _event_time(event: dict[str, Any]) -> str | None:
    return event.get("created_at") or event.get("submitted_at")


def _run_window(run: dict[str, Any]) -> tuple[datetime | None, datetime | None]:
    """A run's start and end. The start is its creation: a re-run moves `run_started_at` to the latest attempt."""
    starts = [t for t in (_time(run.get("created_at")), _time(run.get("run_started_at"))) if t]
    return (min(starts) if starts else None), _time(run.get("updated_at"))


class _Runs:
    """Verifies bookkeeping runs and reads their logs, each at most once."""

    def __init__(self, reader: Reader) -> None:
        self.reader = reader
        self._runs: dict[str, dict[str, Any] | None] = {}
        self._logs: dict[str, str | None] = {}

    def run(self, run_id: str) -> dict[str, Any] | None:
        if run_id not in self._runs:
            try:
                self._runs[run_id] = self.reader.api(f"repos/{self.reader.repo}/actions/runs/{run_id}")
            except Exception:  # noqa: BLE001 - an unreadable run is "not verified", never a crash
                self._runs[run_id] = None
        return self._runs[run_id]

    def log(self, run_id: str) -> str | None:
        """The log of every attempt of the run: `gh run view --log` alone shows only the latest attempt."""
        if run_id not in self._logs:
            run = self.run(run_id)
            try:
                attempts = int((run or {}).get("run_attempt") or 1)
            except (TypeError, ValueError):
                attempts = 1
            try:
                if attempts > 1:
                    self._logs[run_id] = "\n".join(self.reader.log(run_id, attempt=k) for k in range(1, attempts + 1))
                else:
                    self._logs[run_id] = self.reader.log(run_id)
            except Exception:  # noqa: BLE001
                self._logs[run_id] = None
        return self._logs[run_id]

    def verified(self, url: str, at: datetime | None) -> str | None:
        """The run URL when the run is of this repository's bookkeeping workflow and its window holds `at`."""

        match = _RUN_ID.search(url)
        run = self.run(match.group(1)) if match else None
        if not run or at is None:
            return None
        if ((run.get("repository") or {}).get("full_name") or "").lower() != self.reader.repo.lower():
            return None
        if str(run.get("path") or "").split("@", 1)[0] != BOOKKEEPING_WORKFLOW:
            return None
        start, end = _run_window(run)
        if start is None or end is None or not start <= at <= end:
            return None
        return str(run.get("html_url") or url)


def classify_text_event(event: dict[str, Any], runs: _Runs) -> tuple[str, str]:
    actor = _actor_of(event)
    if actor is None:
        return PO_ACTION, "actor unreadable"
    if actor.get("type") == "Bot":
        return AUTOMATIC, "app bot"
    body = str(event.get("body") or "")
    if MARKER_PREFIX not in body:
        return PO_ACTION, "no job evidence"
    run_line = _RUN_LINE.search(body)
    if not run_line:
        return PO_ACTION, "bookkeeping marker without a Run line"
    url = runs.verified(run_line.group(1), _time(_event_time(event)))
    if url is None:
        return PO_ACTION, "bookkeeping marker whose run could not be verified"
    return AUTOMATIC, f"bookkeeping marker with verified run {url}"


def _event_kind(event: dict[str, Any]) -> str | None:
    kind = event.get("event")
    if kind in {"commented", "reviewed", "ready_for_review", "convert_to_draft", "merged", "head_ref_deleted", "closed", "reopened"}:
        return kind
    if kind in {"labeled", "unlabeled"}:
        return f"{kind} {((event.get('label') or {}).get('name') or '')}".strip()
    return None


def _log_resolutions(runs: _Runs, run_ids: list[str]) -> dict[str, tuple[str, str]]:
    """thread id -> (time, run url) from `[THREAD RESOLVED]` lines in the given bookkeeping run logs."""

    found: dict[str, tuple[str, str]] = {}
    for run_id in run_ids:
        text = runs.log(run_id)
        for line in (text or "").splitlines():
            match = re.search(r"\[THREAD RESOLVED\] thread=(\S+) pr=\d+ head=\S+ run=(\S+)", line)
            if match:
                stamp = _LOG_TIME.search(line)
                found.setdefault(match.group(1), (stamp.group(1) if stamp else "unknown", match.group(2)))
    return found


def _not_found(cause: str) -> dict[str, Any]:
    return {"found": False, "cause": cause}


def _find_pr(reader: Reader, issue: int, events: list[dict[str, Any]]) -> dict[str, Any]:
    candidates: list[int] = []
    for event in events:
        source = (event.get("source") or {}).get("issue") or {}
        if event.get("event") == "cross-referenced" and source.get("pull_request") and source.get("number"):
            candidates.append(int(source["number"]))
    merged: list[dict[str, Any]] = []
    for number in dict.fromkeys(candidates):
        pull = reader.api(f"repos/{reader.repo}/pulls/{number}")
        closes = re.search(
            rf"\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?):?\s+(?:{re.escape(reader.repo)})?#{issue}\b",
            str(pull.get("body") or ""), re.IGNORECASE,
        )  # fmt: skip
        if pull.get("merged_at") and closes:
            merged.append(pull)
    if not merged:
        raise TimelineError(f"issue #{issue} has no merged PR that closes it", exit_code=1)
    return max(merged, key=lambda pull: str(pull["merged_at"]))


def _threads(reader: Reader, owner: str, name: str, number: int) -> list[dict[str, Any]]:
    """Every review thread of the PR, read page by page with the GraphQL cursor."""
    nodes: list[dict[str, Any]] = []
    after: str | None = None
    while True:
        cursor = {"after": after} if after else {}
        data = reader.graphql(THREADS_QUERY, owner=owner, name=name, number=number, **cursor) or {}
        page = (((data.get("data") or {}).get("repository") or {}).get("pullRequest") or {}).get("reviewThreads") or {}
        nodes += page.get("nodes") or []
        info = page.get("pageInfo") or {}
        if not info.get("hasNextPage") or not info.get("endCursor") or info.get("endCursor") == after:
            return nodes
        after = info["endCursor"]


def build_timeline(issue: int, *, repo: str, gh: Gh, gh_text: GhText) -> dict[str, Any]:
    reader = Reader(repo, gh, gh_text)
    runs = _Runs(reader)
    try:
        return _build(issue, reader, runs)
    except TimelineError:
        raise
    except Exception as error:  # noqa: BLE001 - a failed required read must not print a partial timeline
        raise TimelineError(f"a required GitHub read failed: {error}") from error


def _build(issue: int, reader: Reader, runs: _Runs) -> dict[str, Any]:
    repo = reader.repo
    story = reader.api(f"repos/{repo}/issues/{issue}")
    labels = [label.get("name") for label in story.get("labels") or []]
    if story.get("pull_request") or "type:story" not in labels:
        raise TimelineError(f"#{issue} is not a story", exit_code=1)
    issue_events = reader.api(f"repos/{repo}/issues/{issue}/timeline", paginate=True) or []
    pull = _find_pr(reader, issue, issue_events)
    number = int(pull["number"])
    pr_events = reader.api(f"repos/{repo}/issues/{number}/timeline", paginate=True) or []
    reviews = reader.api(f"repos/{repo}/pulls/{number}/reviews", paginate=True) or []
    owner, name = repo.split("/", 1)
    threads = _threads(reader, owner, name, number)
    trial_comments = reader.api(f"repos/{repo}/issues/{TRIAL_ISSUE}/comments", paginate=True) or []

    ready = next(
        (e for e in issue_events if e.get("event") == "commented" and READY_POINT.search(str(e.get("body") or ""))), None
    )
    ready_time = _time(_event_time(ready)) if ready else None
    deleted = next((e for e in pr_events if e.get("event") == "head_ref_deleted"), None)
    end_time = _time(_event_time(deleted)) if deleted else None

    raw: list[dict[str, Any]] = [dict(e) for e in issue_events]
    raw += [dict(e) for e in pr_events]
    raw.append({"event": "opened", "actor": pull.get("user"), "created_at": pull.get("created_at"), "html_url": pull.get("html_url")})
    seen_reviews = {e.get("id") for e in pr_events if e.get("event") == "reviewed"}
    raw += [dict(r, event="reviewed") for r in reviews if r.get("id") not in seen_reviews]

    actions: list[dict[str, Any]] = []
    for event in raw:
        kind = "PR opened" if event.get("event") == "opened" else _event_kind(event)
        stamp = _event_time(event)
        moment = _time(stamp)
        if kind is None or moment is None or (ready_time and moment < ready_time) or (end_time and moment > end_time):
            continue
        klass, basis = classify_text_event(event, runs)
        actor = _actor_of(event)
        actions.append({
            "time": stamp, "actor": (actor or {}).get("login") or "unknown", "actor_type": (actor or {}).get("type") or "unknown",
            "kind": kind, "url": event.get("html_url") or event.get("url"), "classification": klass, "basis": basis,
        })  # fmt: skip

    resolved = [t for t in threads if t.get("isResolved")]
    if resolved:
        opened = _time(pull.get("created_at"))
        # Runs created up to the branch deletion: a resolution logged after the merge still falls in the timeline.
        closed = end_time or _time(pull["merged_at"])
        window = {
            "created": f"{opened.strftime('%Y-%m-%dT%H:%M:%SZ')}..{closed.strftime('%Y-%m-%dT%H:%M:%SZ')}" if opened and closed else ""
        }
        listing = reader.items(
            f"repos/{repo}/actions/workflows/{BOOKKEEPING_WORKFLOW.rsplit('/', 1)[-1]}/runs?per_page=100&created={window['created']}",
            "workflow_runs",
        )
        logged = _log_resolutions(runs, [str(r["id"]) for r in listing])
        for thread in resolved:
            by = thread.get("resolvedBy") or {}
            login = by.get("login")
            entry = logged.get(thread.get("id") or "")
            if not login:
                klass, basis = PO_ACTION, "actor unreadable"
            elif by.get("__typename") == "Bot":
                klass, basis = AUTOMATIC, "app bot"
            elif entry:
                klass, basis = AUTOMATIC, f"thread resolution logged in run {entry[1]}"
            else:
                klass, basis = PO_ACTION, "no job evidence"
            actions.append({
                "time": entry[0] if entry else "unknown", "actor": login or "unknown", "actor_type": by.get("__typename") or "unknown",
                "kind": f"review thread resolved {thread.get('id')}", "url": None, "classification": klass, "basis": basis,
            })  # fmt: skip

    actions.sort(key=lambda a: (_time(a["time"]) is None, _time(a["time"]) or datetime.max.replace(tzinfo=timezone.utc), a["kind"]))
    head = pull["head"]["sha"]
    start_record = _trial_record(trial_comments, issue)

    return {
        "issue": issue, "pr": number, "repo": repo,
        "ready_point": {"found": True, "time": ready.get("created_at"), "url": ready.get("html_url")} if ready
        else _not_found("the story has no ready-point Session Summary; the timeline starts at its first event"),
        "trial_period": _period(start_record, deleted),
        "actions": actions,
        "merged_head": {"found": True, "sha": head},
        "independent_review": _review(reviews, pr_events, head, pull, LinkedIssue(issue, repo, tuple(labels))),
        "required_checks": _checks(reader, head, (pull.get("base") or {}).get("ref") or "main"),
        "session_start": _session_start(runs, start_record, issue),
        "merge_run": _window_run(reader, pull.get("merged_at"), "merge"),
        "cleanup_run": _window_run(reader, _event_time(deleted) if deleted else None, "cleanup"),
        "trial_record": start_record or _not_found(f"no trial-start record for story #{issue} on #{TRIAL_ISSUE}"),
        "po_action_count": sum(1 for a in actions if a["classification"] == PO_ACTION),
    }  # fmt: skip


def _trial_record(comments: list[dict[str, Any]], story: int) -> dict[str, Any] | None:
    starts = []
    for comment in comments:
        text = str(comment.get("body") or "")
        match = _START.search(text)
        if match and int(match.group(3)) == story:
            trial, seq, _, round_, run = match.groups()
            result = _RESULT.search(text)
            starts.append({
                "found": True, "trial_id": trial, "sequence": int(seq), "round": round_, "run": run,
                "result": (result.group(1) if result else "unknown"), "time": comment.get("created_at"), "url": comment.get("html_url"),
            })  # fmt: skip
    return min(starts, key=lambda s: str(s["time"])) if starts else None


def _period(record: dict[str, Any] | None, deleted: dict[str, Any] | None) -> dict[str, Any]:
    return {
        "start": record["time"] if record else None,
        "end": _event_time(deleted) if deleted else None,
        "trial_id": record["trial_id"] if record else None,
        "sequence": record["sequence"] if record else None,
        "result": record["result"] if record else None,
    }


def _review(
    reviews: list[dict[str, Any]], pr_events: list[dict[str, Any]], head: str, pull: dict[str, Any], story: LinkedIssue
) -> dict[str, Any]:
    """The independent review on the merged head, by the documented paths (docs/MERGE-POLICY.md).

    Path 1: a clean Codex result accepted by the merge policy's own evaluation
    (`evaluate_codex_review`): it names the head, no commit follows it, and no
    newer Codex review or findings comment supersedes it.
    Path 2: a separate-session `COMMENTED` review on the head with the required phrases and a reviewing provider other than the story's implementer.
    Also an `APPROVED` review on the head by an account other than the PR author.
    """
    author = ((pull.get("user") or {}).get("login") or "").lower()
    found: list[dict[str, Any]] = []
    codex = _codex_accepted(reviews, pr_events, head, pull, story)
    if codex:
        found.append(codex)
    for review in reviews:
        login = (review.get("user") or {}).get("login") or ""
        if review.get("commit_id") != head:
            continue
        state = review.get("state")
        summary = ReviewSummary(author=login, state=state, submitted_at=review.get("submitted_at"), commit_oid=head, body=review.get("body"))
        # Only a formal approval needs another account; path 2 independence is the reviewing provider, judged by the policy.
        approved = state == "APPROVED" and login.lower() != author
        if approved or (state == "COMMENTED" and _separate_session_accepted(summary, head, story, pull)):
            found.append({"reviewer": login, "state": state, "time": review.get("submitted_at"), "url": review.get("html_url")})
    if found:
        return {"found": True, **max(found, key=lambda r: str(r["time"]))}
    return _not_found(f"no approval, clean Codex comment or separate-session review on head {head}")


def _policy_context(
    head: str, story: LinkedIssue, pull: dict[str, Any], *, reviews: tuple[ReviewSummary, ...] = (),
    timeline: tuple[TimelineEvent, ...] = (), commit_oids: tuple[str, ...] = (),
) -> PullRequestContext:
    """A merged PR's review evidence in the shape the merge policy's evaluators read."""
    return PullRequestContext(
        number=int(pull["number"]), title="", state="MERGED", url="", base_ref_name="", base_ref_oid=None,
        head_ref_name="", head_ref_oid=head, head_repository=None, head_repository_owner=None,
        is_cross_repository=False, is_draft=False, merge_state_status=None, mergeable=None, review_decision=None,
        changed_files=None, additions=None, deletions=None, labels=(), latest_reviews=reviews, review_requests=(),
        status_checks=(), raw={}, timeline=timeline, commit_oids=commit_oids, linked_issues=(story,),
        review_evidence_error=None,
    )  # fmt: skip


def _separate_session_accepted(review: ReviewSummary, head: str, story: LinkedIssue, pull: dict[str, Any]) -> bool:
    """The merge policy's own evaluation: phrases, a valid reviewer provider, and not the implementer's provider."""
    return evaluate_separate_session_review(_policy_context(head, story, pull, reviews=(review,))).status == "accepted"


def _policy_event(event: dict[str, Any]) -> tuple[str | None, TimelineEvent] | None:
    """One REST timeline item as the policy's `TimelineEvent`, with its time; None for kinds the policy ignores."""
    kind = event.get("event")
    actor = _actor_of(event) or {}
    if kind == "committed":
        sha = event.get("sha")
        return ((event.get("committer") or {}).get("date"), TimelineEvent(kind="commit", oid=sha)) if sha else None
    if kind == "head_ref_force_pushed":
        return (event.get("created_at"), TimelineEvent(kind="force-push", oid=event.get("commit_id"), created_at=event.get("created_at")))
    if kind == "commented":
        return (event.get("created_at"), TimelineEvent(
            kind="comment", author=actor.get("login"), author_type=actor.get("type"), body=event.get("body"),
            created_at=event.get("created_at"), url=event.get("html_url"),
        ))  # fmt: skip
    if kind == "reviewed":
        return (event.get("submitted_at"), TimelineEvent(
            kind="review", oid=event.get("commit_id"), author=actor.get("login"), author_type=actor.get("type"),
            body=event.get("body"), state=str(event.get("state") or "").upper() or None,
            created_at=event.get("submitted_at"), url=event.get("html_url"),
        ))  # fmt: skip
    return None


def _codex_accepted(
    reviews: list[dict[str, Any]], pr_events: list[dict[str, Any]], head: str, pull: dict[str, Any], story: LinkedIssue
) -> dict[str, Any] | None:
    """The clean Codex result the merge policy accepts for the head, or None.

    The PR timeline keeps GitHub's order; a review missing from it is placed after
    the last item that is not later than its submission, so a newer Codex findings
    review still supersedes an earlier clean comment.
    """
    items = [item for item in (_policy_event(e) for e in pr_events) if item]
    listed = {e.get("id") for e in pr_events if e.get("event") == "reviewed"}
    for review in sorted((r for r in reviews if r.get("id") not in listed), key=lambda r: str(r.get("submitted_at") or "")):
        item = _policy_event(dict(review, event="reviewed"))
        moment = _time(item[0]) if item else None
        if not item or moment is None:
            continue
        position = len(items)
        while position and (_time(items[position - 1][0]) is None or _time(items[position - 1][0]) > moment):
            position -= 1
        items.insert(position, item)
    timeline = tuple(event for _, event in items)
    oids = tuple(dict.fromkeys(e.oid for e in timeline if e.kind in {"commit", "force-push"} and e.oid)) + (head,)
    result = evaluate_codex_review(_policy_context(head, story, pull, timeline=timeline, commit_oids=oids))
    if result.status != "accepted":
        return None
    comment = next((e for e in timeline if e.kind == "comment" and e.url == result.comment_url), None)
    return {
        "reviewer": comment.author if comment else None, "state": "clean Codex comment",
        "time": comment.created_at if comment else None, "url": result.comment_url,
    }  # fmt: skip


def _checks(reader: Reader, head: str, base: str) -> dict[str, Any]:
    try:
        protection = reader.api(f"repos/{reader.repo}/branches/{base}/protection/required_status_checks") or {}
        required = [c["context"] for c in protection.get("checks") or []] or list(protection.get("contexts") or [])
    except Exception as error:  # noqa: BLE001
        return _not_found(f"required checks unreadable: {error}")
    if not required:
        return _not_found(f"branch {base} has no required checks")
    try:
        listing = reader.items(f"repos/{reader.repo}/commits/{head}/check-runs?per_page=100", "check_runs")
        statuses = reader.items(f"repos/{reader.repo}/commits/{head}/status?per_page=100", "statuses")
    except Exception as error:  # noqa: BLE001
        return _not_found(f"check runs on {head} unreadable: {error}")
    # A required context may be a commit status; a check run of the same name wins. Of several
    # runs of one check (a re-run), the latest counts, whatever order GitHub lists them in.
    results = {s.get("context"): s.get("state") for s in statuses}
    latest: dict[str, str] = {}
    for run in listing:
        name, started = run.get("name"), str(run.get("started_at") or run.get("completed_at") or "")
        if name is not None and started >= latest.get(name, ""):
            latest[name] = started
            results[name] = run.get("conclusion") or run.get("status")
    return {"found": True, "head": head, "checks": [{"name": n, "result": results.get(n, "not found")} for n in required]}


def _session_start(runs: _Runs, record: dict[str, Any] | None, issue: int) -> dict[str, Any]:
    if record is None:
        return _not_found("the story has no trial-start record")
    run_id = str(record["run"])
    url = f"https://github.com/{runs.reader.repo}/actions/runs/{run_id}"
    text = runs.log(run_id)
    if text is None:
        return _not_found(f"the log of run {url} is unreadable or expired")
    line = next((m for m in _SESSION_LINE.finditer(text) if m.group(1) == str(issue)), None)
    if not line:
        return _not_found(f"run {url} has no `[SESSION] /implement #{issue} … apiKeySource none` line")
    return {"found": True, "run": url, "line": line.group(0).strip()}


def _window_run(reader: Reader, at: str | None, what: str) -> dict[str, Any]:
    moment = _time(at)
    if moment is None:
        return _not_found(f"the {what} event time is unknown")
    # A run that holds the event was created before it, possibly on an earlier UTC day.
    since = (moment - RUN_LOOKBACK).strftime("%Y-%m-%dT%H:%M:%SZ")
    until = moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        listing = reader.items(
            f"repos/{reader.repo}/actions/workflows/{DISPATCHER_WORKFLOW.rsplit('/', 1)[-1]}/runs?per_page=100&created={since}..{until}",
            "workflow_runs",
        )
    except Exception as error:  # noqa: BLE001
        return _not_found(f"dispatcher runs unreadable: {error}")
    for run in listing:
        start, end = _run_window(run)
        if start and end and start <= moment <= end:
            return {"found": True, "run": run.get("html_url"), "start": run.get("run_started_at"), "end": run.get("updated_at")}
    return _not_found(f"no dispatcher run's window holds the {what} event at {at}")


def format_timeline(report: dict[str, Any]) -> str:
    lines = [f"Story #{report['issue']} (PR #{report['pr']}, {report['repo']})", ""]
    ready = report["ready_point"]
    lines.append(f"Ready point: {ready['time']}" if ready["found"] else f"Ready point: not found ({ready['cause']})")
    for a in report["actions"]:
        lines.append(f"{a['time']}  {a['actor']}  {a['kind']}  {a['classification']}  {a['basis']}")
    lines.append("")

    def section(title: str, value: dict[str, Any], detail: str = "") -> None:
        lines.append(f"{title}: {detail}" if value.get("found") else f"{title}: not found ({value.get('cause')})")

    head = report["merged_head"]
    section("Merged head", head, head.get("sha", ""))
    review = report["independent_review"]
    section("Independent review", review, f"{review.get('reviewer')} {review.get('state')} {review.get('time')} {review.get('url')}")
    checks = report["required_checks"]
    section("Required checks", checks, ", ".join(f"{c['name']}={c['result']}" for c in checks.get("checks", [])))
    start = report["session_start"]
    section("Session start", start, f"{start.get('run')} — {start.get('line')}")
    for key, title in (("merge_run", "Merge run"), ("cleanup_run", "Cleanup run")):
        section(title, report[key], str(report[key].get("run")))
    record = report["trial_record"]
    section("Trial record", record, f"{record.get('trial_id')} seq {record.get('sequence')} {record.get('result')} {record.get('url')}")
    period = report["trial_period"]
    lines.append(f"Trial period: {period['start'] or 'not found'} .. {period['end'] or 'not found'}")
    lines.append(f"PO actions: {report['po_action_count']}")
    return "\n".join(lines)


def run_timeline(issue: int, *, repo: str, gh: Gh, gh_text: GhText, as_json: bool, out: Callable[[str], None] = print) -> int:
    """Print the timeline; exit 0 built, 1 nothing to build from, 2 a required read failed."""

    try:
        report = build_timeline(issue, repo=repo, gh=gh, gh_text=gh_text)
    except TimelineError as error:
        print(f"trial timeline: {error}", file=sys.stderr)
        return error.exit_code
    out(json.dumps(report, indent=2) if as_json else format_timeline(report))
    return 0
