"""The one gateway between the dispatcher building blocks and GitHub (ADR-014 → Decision → 2)."""

# Every call runs ``gh`` through ``subprocess`` with the token ``gh`` already uses
# (``GH_TOKEN``). No other HTTP client. A board read or write (``board_item``,
# ``list_board_items``, ``set_board_status``) runs with ``PROJECT_TOKEN`` from
# ``HPW_BOARD_TOKEN`` when it is set (issue #666, ADR-017): in the dispatch job
# ``GH_TOKEN`` is the App's token, which cannot see the user-owned board. A failed call raises ``GatewayError`` with
# the step and ``gh``'s last stderr line; the token never appears in it.

from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
import urllib.parse
from dataclasses import dataclass, field
from typing import Any, Protocol, Sequence

TOKEN_ENV_NAMES = ("GH_TOKEN", "GITHUB_TOKEN")
BOARD_TOKEN_ENV = "HPW_BOARD_TOKEN"
READ_STORE_ENV = "HPW_READ_STORE_DIR"

BOARD_QUERY = """query($owner: String!, $repo: String!, $number: Int!) {
  repository(owner: $owner, name: $repo) {
    projectsV2(first: 1) {
      nodes {
        id
        fields(first: 30) {
          nodes { ... on ProjectV2SingleSelectField { id name options { id name } } }
        }
      }
    }
    issue(number: $number) {
      projectItems(first: 20) {
        nodes {
          id
          project { id }
          fieldValueByName(name: "Status") { ... on ProjectV2ItemFieldSingleSelectValue { name } }
        }
      }
    }
  }
}"""

BOARD_ITEMS_QUERY = """query($owner: String!, $repo: String!, $cursor: String) {
  repository(owner: $owner, name: $repo) {
    projectsV2(first: 1) {
      nodes {
        id
        fields(first: 30) {
          nodes { ... on ProjectV2SingleSelectField { id name options { id name } } }
        }
        items(first: 100, after: $cursor) {
          pageInfo { hasNextPage endCursor }
          nodes {
            id
            content { __typename ... on Issue { number state body repository { nameWithOwner } labels(first: 50) { nodes { name } } } }
            fieldValueByName(name: "Status") { ... on ProjectV2ItemFieldSingleSelectValue { name } }
          }
        }
      }
    }
  }
}"""

BOARD_ITEMS_MAX_PAGES = 50

STATUS_MUTATION = """mutation($projectId: ID!, $itemId: ID!, $fieldId: ID!, $optionId: String!) {
  updateProjectV2ItemFieldValue(input: {
    projectId: $projectId, itemId: $itemId, fieldId: $fieldId,
    value: { singleSelectOptionId: $optionId }
  }) { projectV2Item { id } }
}"""


def _board_env() -> dict[str, str]:
    """The environment of a board call (ADR-017): ``GH_TOKEN`` is ``PROJECT_TOKEN`` when ``HPW_BOARD_TOKEN`` holds it.

    ``HPW_BOARD_CALL=1`` tells the App token shim (``scripts/lib/app-token-bin/gh``) to keep
    that token instead of putting the App's in its place.
    """

    env = {**os.environ, "HPW_BOARD_CALL": "1"}
    board = (env.get(BOARD_TOKEN_ENV) or "").strip()
    if board:
        env["GH_TOKEN"] = board
    return env


class GatewayError(Exception):
    """A GitHub call that failed or returned something unusable."""

    def __init__(self, step: str, reason: str, *, not_found: bool = False) -> None:
        super().__init__(f"{step}: {reason}")
        self.step = step
        self.reason = reason
        self.not_found = not_found


class BoardMissingError(GatewayError):
    """The repository has no Projects v2 board the token can see."""


class BoardPageCapError(GatewayError):
    """The board has more pages of items than ``BOARD_ITEMS_MAX_PAGES``."""


def mask_tokens(text: str, env: dict[str, str] | None = None) -> str:
    """Replace every token value of the environment in ``text`` with ``***``."""

    env = os.environ if env is None else env
    for name in TOKEN_ENV_NAMES:
        value = env.get(name) or ""
        if len(value) >= 4:
            text = text.replace(value, "***")
    return text


@dataclass(frozen=True)
class BoardItem:
    """An issue's item on the repository's first Projects v2 board, read fresh."""

    project_id: str
    field_id: str
    options: dict[str, str] = field(default_factory=dict)
    item_id: str | None = None
    status: str | None = None


@dataclass(frozen=True)
class BoardCard:
    """One item of the board. ``number`` is ``None`` for an item that is not an issue (a draft or a pull request)."""

    item_id: str
    number: int | None = None
    state: str | None = None  # "open" or "closed" for an issue
    labels: tuple[str, ...] = ()
    status: str | None = None
    body: str = ""  # the issue's body, for the closure rule (#772)


@dataclass(frozen=True)
class BoardSnapshot:
    """Every item of the repository's first Projects v2 board and the Status options (issue #476)."""

    options: dict[str, str] = field(default_factory=dict)
    cards: list[BoardCard] = field(default_factory=list)


class Gateway(Protocol):
    """What Block 1 needs from GitHub. ``GhGateway`` is the real one; tests use a fake."""

    def viewer_login(self) -> str: ...

    def list_comments(self, number: int) -> list[dict[str, Any]]: ...

    def post_comment(self, number: int, body: str) -> dict[str, Any]: ...

    def board_item(self, issue: int) -> BoardItem: ...

    def set_board_status(self, item: BoardItem, option_id: str) -> None: ...

    def issue_labels(self, number: int) -> list[str]: ...

    def add_label(self, number: int, name: str) -> None: ...

    def remove_label(self, number: int, name: str) -> None: ...

    def create_label(self, name: str, color: str, description: str) -> None: ...

    # Read operations of the facts reader (``facts.py``, issue #283).

    def list_open_issues(self) -> list[dict[str, Any]]: ...

    def issue_state(self, number: int) -> str: ...

    def repo_variable(self, name: str) -> str | None: ...

    def list_dir(self, path: str) -> list[dict[str, Any]]: ...

    def newest_commit(self, path: str) -> dict[str, str] | None: ...

    def compare_commits(self, base: str, head: str) -> str: ...

    # Read operations of the status rule (``status.py``, issue #258).

    def list_open_prs(self) -> list[dict[str, Any]]: ...

    def pr_files(self, number: int) -> list[str]: ...

    def list_closed_issues(self) -> list[dict[str, Any]]: ...

    def issues_with_label(self, label: str) -> list[dict[str, Any]]: ...

    def list_issues_closed_since(self, since: str) -> list[dict[str, Any]]: ...

    def merge_gates_pass(self, number: int, head: str) -> bool: ...

    def merge_gate_line(self, number: int, head: str) -> str | None: ...

    # Board sync (``board_sync.py``, issue #476).

    def list_board_items(self) -> BoardSnapshot: ...

    def issue_body(self, number: int) -> str: ...

    def issue_native_type(self, number: int) -> str: ...

    def issue_title(self, number: int) -> str: ...

    def edit_issue_body(self, number: int, body: str) -> None: ...

    # Local Codex worker (``codex_worker.py``, issue #528).

    def pull_request(self, number: int) -> dict[str, Any]: ...

    def matching_branches(self, prefix: str) -> dict[str, str]: ...

    def pr_reviews(self, number: int) -> list[dict[str, Any]]: ...

    def pr_draft_events(self, number: int) -> list[dict[str, Any]]: ...

    def issue_label_events(self, number: int) -> list[dict[str, Any]]: ...

    def check_runs(self, sha: str) -> dict[str, Any]: ...


def parse_json_stream(text: str) -> list[Any]:
    """The JSON values in ``text``, one after another (``gh api --paginate`` prints one per page)."""

    decoder = json.JSONDecoder()
    values: list[Any] = []
    index = 0
    while True:
        while index < len(text) and text[index].isspace():
            index += 1
        if index >= len(text):
            return values
        value, index = decoder.raw_decode(text, index)
        values.append(value)


def _missing_scope(detail: str) -> str | None:
    """The bookkeeping job's missing-scope message; imported only on a failed call (it is a heavy import)."""

    from ..codex_review_bookkeeping import missing_scope_message

    return missing_scope_message(detail)


_MERGE_GATE: Any = None


def _merge_gate_module() -> Any:
    """``scripts/merge-gate-summary`` loaded as a module: the one copy of the merge-gate evaluation."""

    global _MERGE_GATE
    if _MERGE_GATE is None:
        from importlib import util
        from importlib.machinery import SourceFileLoader
        from pathlib import Path

        script = Path(__file__).resolve().parents[3] / "scripts" / "merge-gate-summary"
        if not script.is_file():
            raise GatewayError("evaluate merge gates", f"{script} not found")
        loader = SourceFileLoader("hpw_merge_gate_summary", str(script))
        spec = util.spec_from_loader(loader.name, loader)
        if spec is None:
            raise GatewayError("evaluate merge gates", "scripts/merge-gate-summary could not be loaded")
        module = util.module_from_spec(spec)
        sys.modules[spec.name] = module  # its dataclass needs the module registered while it runs
        try:
            loader.exec_module(module)
        except BaseException:
            sys.modules.pop(spec.name, None)
            raise
        _MERGE_GATE = module
    return _MERGE_GATE


# ── the one merge-gate rule (issue #629) ─────────────────────────────────────

_GATE_LINE = re.compile(r"Merge gate: policy=(?P<policy>[^,]*), checks=(?P<checks>[^,]*), approval=(?P<approval>[^,]*), "
                        r"threads=(?P<threads>[^,]*), mergeable=(?P<mergeable>[^,]*), head=(?P<head>\S*)\s*")
_GATE_POLICY = re.compile(r"pass\([A-Za-z_]+\)")
_GATE_HEAD = re.compile(r"[0-9a-fA-F]{7}")
GATE_CHECKS = ("pass", "absent-ok")
GATE_APPROVALS = ("formal", "codex-review", "separate-session")
GATE_FIELDS = ("policy", "checks", "approval", "threads", "mergeable", "head")


def parse_gate_line(text: str) -> dict[str, str] | None:
    """The fields of the first ``Merge gate:`` line of scripts/merge-gate-summary's output, or ``None``.

    Only the first such line counts, as in ``inflight_gates_pass``: a malformed one is ``None``, not a later line.
    """

    first = next((row for row in (text or "").splitlines() if row.startswith("Merge gate:")), None)
    match = _GATE_LINE.fullmatch(first) if first is not None else None
    return match.groupdict() if match else None


def decide_merge_gates(gate: Any, head: str) -> dict[str, Any]:
    """The one rule "merge gates pass" (issue #629), over the gates scripts/merge-gate-summary read.

    ``gate`` is a ``GateResult``, a mapping with the same six fields, or ``None`` when the gates could not be
    read. ``outcome`` is ``pass`` when policy, checks, approval, threads and head pass for ``head`` (the PR's
    current head; a gate line for another head is not a pass), whatever the mergeability; ``fail`` when one
    of them does not; ``unreadable`` when ``gate`` is ``None``. ``mergeable`` is the gate's value as read.

    Divergence (3) of #556 → Decisions (2026-11-16): ``merge_step`` (in-flight routing) is the ``pass``
    outcome, so a conflicting or unknown PR stays in the merge step for the conflict rule; ``board_mergeable``
    also needs ``mergeable=yes``. An unreadable gate or mergeability fails closed: no merge step for an
    unreadable gate, and no Mergeable card unless mergeability reads ``yes``. Pure: no gateway, no write.
    """

    if gate is None:
        return {"outcome": "unreadable", "mergeable": None, "gate_head": None, "merge_step": False,
                "board_mergeable": False}  # fmt: skip
    values = {name: str((gate.get(name) if isinstance(gate, dict) else getattr(gate, name, "")) or "")
              for name in GATE_FIELDS}  # fmt: skip
    head = (head or "").strip().lower()
    gate_head = values["head"].lower()
    passed = (bool(_GATE_POLICY.fullmatch(values["policy"])) and values["checks"] in GATE_CHECKS
              and values["approval"] in GATE_APPROVALS and values["threads"] == "none"
              and bool(_GATE_HEAD.fullmatch(gate_head)) and bool(head) and head.startswith(gate_head))  # fmt: skip
    return {"outcome": "pass" if passed else "fail", "mergeable": values["mergeable"], "gate_head": gate_head or None,
            "merge_step": passed, "board_mergeable": passed and values["mergeable"] == "yes"}  # fmt: skip


def _evaluate_gate(repo: str, number: int) -> tuple[Any, str]:
    """scripts/merge-gate-summary's ``GateResult`` for PR ``number``, or ``None`` and the masked reason it is unreadable."""

    try:
        return _merge_gate_module().evaluate(number, repo), ""
    except Exception as exc:  # GHCommandError, ValueError, an unloadable script: all mean "not readable"
        text = str(exc).strip()
        return None, mask_tokens(text.splitlines()[-1][:300] if text else type(exc).__name__)


def read_merge_gates(repo: str, number: int, head: str) -> tuple[dict[str, Any], str | None]:
    """``decide_merge_gates`` over the gates of PR ``number`` read now; the error is set when they are unreadable."""

    gate, reason = _evaluate_gate(repo, number)
    if gate is None:
        return decide_merge_gates(None, head), f"evaluate merge gates of PR #{number}: {reason}"
    return decide_merge_gates(gate, head), None


class GhGateway:
    """``Gateway`` backed by the authenticated ``gh`` CLI.

    ``gh_command`` is the command prefix that runs ``gh``. Tests on Windows pass
    ``("bash", "<fake gh>")``, because Python cannot start a bash script directly there.
    """

    def __init__(self, repo: str, *, gh_command: Sequence[str] = ("gh",)) -> None:
        owner, _, name = repo.partition("/")
        self.repo = repo
        self.owner = owner
        self.name = name
        self.gh_command = tuple(gh_command)
        self._login: str | None = None
        self._cache: dict[tuple[str, int | str | None], list[dict[str, Any]]] | None = None
        self._gate_lines: dict[tuple[int, str], str] = {}

    def enable_read_cache(self) -> None:
        """Remember the list reads of this instance (one command invocation); a write drops them."""

        self._cache = {}

    def _cached(self, key: tuple[str, int | str | None], read: Any) -> list[dict[str, Any]]:
        # A failed read raises out of ``read`` before anything is stored, so the next call asks again.
        if self._cache is None:
            return read()
        if key not in self._cache:
            self._cache[key] = read()
        return copy.deepcopy(self._cache[key])

    def _drop_cache(self) -> None:
        if self._cache is not None:
            self._cache.clear()

    # ── reads ────────────────────────────────────────────────────────────────

    def viewer_login(self) -> str:
        if self._login is None:
            login = (os.environ.get("DISPATCHER_LOGIN") or "").strip()
            if not login:
                payload = self._json("resolve dispatcher login", ["api", "user"])
                login = str(payload.get("login") or "") if isinstance(payload, dict) else ""
            if not login:
                raise GatewayError("resolve dispatcher login", "the login behind GH_TOKEN could not be read")
            self._login = login
        return self._login

    def list_comments(self, number: int) -> list[dict[str, Any]]:
        return self._cached(("comments", number), lambda: self._list_comments(number))

    def _list_comments(self, number: int) -> list[dict[str, Any]]:
        step = f"read comments on #{number}"
        url = f"repos/{self.repo}/issues/{number}/comments?per_page=100"
        stored = self._read_stored(step, url, "comments")
        if stored is not None:
            return stored
        return self._pages(step, self._run(step, ["api", "--paginate", url]), what="comments")

    def rate_limit_reset(self) -> int | None:
        """The epoch second the core rate limit resets (``GET /rate_limit`` does not count against it), else ``None``."""

        return self.rate_limit_core()[1]

    def rate_limit_core(self) -> tuple[int | None, int | None]:
        """The core quota's ``(remaining, reset epoch)`` from one ``GET /rate_limit``; ``None`` for a figure that cannot be read."""

        try:
            core = json.loads(self._run("read rate limit", ["api", "rate_limit"]))["resources"]["core"]
            remaining, reset = core.get("remaining"), core.get("reset")
        except (GatewayError, ValueError, KeyError, TypeError, AttributeError):
            return None, None
        return (remaining if type(remaining) is int else None), (reset if type(reset) is int else None)

    def list_open_issues(self) -> list[dict[str, Any]]:
        return self._cached(("open_issues", None), self._list_open_issues)

    def _list_open_issues(self) -> list[dict[str, Any]]:
        """Every open issue of the repository; pull requests (which the issues API also lists) are left out."""

        step = "read open issues"
        url = f"repos/{self.repo}/issues?state=open&per_page=100"
        items = self._read_stored(step, url, "a list")
        if items is None:
            items = self._pages(step, self._run(step, ["api", "--paginate", url]))
        return [item for item in items if "pull_request" not in item]

    def issue_state(self, number: int) -> str:
        step = f"read state of #{number}"
        payload = self._json(step, ["api", f"repos/{self.repo}/issues/{number}"])
        state = payload.get("state") if isinstance(payload, dict) else None
        if state not in ("open", "closed"):
            raise GatewayError(step, "GitHub returned an issue that could not be parsed")
        return str(state)

    def repo_variable(self, name: str) -> str | None:
        """The value of the repository Actions variable ``name``, or ``None`` when it does not exist (#1221)."""

        step = f"read repository variable {name}"
        try:
            payload = self._json(step, ["api", f"repos/{self.repo}/actions/variables/{name}"])
        except GatewayError as exc:
            if exc.not_found:
                return None
            raise
        value = payload.get("value") if isinstance(payload, dict) else None
        if not isinstance(value, str):
            raise GatewayError(step, "GitHub returned a variable that could not be parsed")
        return value

    def list_dir(self, path: str) -> list[dict[str, Any]]:
        """The entries of a folder on ``main``; raises with ``not_found`` when the folder does not exist."""

        step = f"list {path} on main"
        payload = self._json(step, ["api", f"repos/{self.repo}/contents/{path}?ref=main"])
        if not isinstance(payload, list):
            raise GatewayError(step, "GitHub returned a folder listing that could not be parsed")
        return [item for item in payload if isinstance(item, dict)]

    def newest_commit(self, path: str) -> dict[str, str] | None:
        """``{"sha", "date"}`` of the newest commit on ``main`` that changed ``path``; ``None`` when none did."""

        step = f"read newest commit of {path}"
        payload = self._json(step, ["api", f"repos/{self.repo}/commits?path={path}&sha=main&per_page=1"])
        if not isinstance(payload, list):
            raise GatewayError(step, "GitHub returned commits that could not be parsed")
        if not payload:
            return None
        commit = payload[0] if isinstance(payload[0], dict) else {}
        sha = commit.get("sha")
        date = ((commit.get("commit") or {}).get("committer") or {}).get("date")
        if not sha or not date:
            raise GatewayError(step, "GitHub returned a commit that could not be parsed")
        return {"sha": str(sha), "date": str(date)}

    def compare_commits(self, base: str, head: str) -> str:
        """GitHub's compare status of ``head`` against ``base``; raises with ``not_found`` for an unknown commit."""

        step = f"compare {base} with {head}"
        payload = self._json(step, ["api", f"repos/{self.repo}/compare/{base}...{head}"])
        status = payload.get("status") if isinstance(payload, dict) else None
        if status not in ("identical", "ahead", "behind", "diverged"):
            raise GatewayError(step, "GitHub returned a comparison that could not be parsed")
        return str(status)

    def list_open_prs(self) -> list[dict[str, Any]]:
        return self._cached(("open_prs", None), self._list_open_prs)

    def _list_open_prs(self) -> list[dict[str, Any]]:
        """Every open pull request (all pages), as the pulls API returns it."""

        step = "read open pull requests"
        url = f"repos/{self.repo}/pulls?state=open&per_page=100"
        stored = self._read_stored(step, url, "pull requests")
        if stored is not None:
            return stored
        return self._pages(step, self._run(step, ["api", "--paginate", url]), what="pull requests")

    def pr_files(self, number: int) -> list[str]:
        """The paths a pull request changes."""

        step = f"read files of PR #{number}"
        output = self._run(step, ["api", "--paginate", f"repos/{self.repo}/pulls/{number}/files?per_page=100"])
        return [str(item["filename"]) for item in self._pages(step, output, what="files") if item.get("filename")]

    def list_closed_issues(self) -> list[dict[str, Any]]:
        return self._cached(("closed_issues", None), self._list_closed_issues)

    def _list_closed_issues(self) -> list[dict[str, Any]]:
        """Every closed issue of the repository; pull requests are left out."""

        step = "read closed issues"
        output = self._run(step, ["api", "--paginate", f"repos/{self.repo}/issues?state=closed&per_page=100"])
        return [item for item in self._pages(step, output) if "pull_request" not in item]

    def issues_with_label(self, label: str) -> list[dict[str, Any]]:
        """Every issue of the repository, open or closed, that carries ``label``; pull requests are left out."""

        step = f"read the issues labelled {label}"
        query = urllib.parse.quote(label, safe="")
        output = self._run(step, ["api", "--paginate", f"repos/{self.repo}/issues?state=all&labels={query}&per_page=100"])
        return [item for item in self._pages(step, output) if "pull_request" not in item]

    def list_issues_closed_since(self, since: str) -> list[dict[str, Any]]:
        return self._cached(("closed_since", since), lambda: self._list_issues_closed_since(since))

    def _list_issues_closed_since(self, since: str) -> list[dict[str, Any]]:
        """Closed issues updated at or after ``since`` (an ISO time), one request in the usual case; pull requests are left out."""

        step = "read recently closed issues"
        output = self._run(step, ["api", "--paginate", f"repos/{self.repo}/issues?state=closed&since={since}&per_page=100"])
        return [item for item in self._pages(step, output) if "pull_request" not in item]

    def merge_gates_pass(self, number: int, head: str) -> bool:
        """Whether the board shows PR ``number`` at ``head`` as Mergeable, by the one merge-gate rule (issue #650).

        A thin shim over ``decide_merge_gates``: its ``board_mergeable`` (every gate passes, mergeability included).
        Raises ``GatewayError`` when the gates cannot be read. A result for another head than ``head`` is not a pass.
        """

        gate, reason = _evaluate_gate(self.repo, number)
        if gate is None:
            raise GatewayError(f"evaluate merge gates of PR #{number}", reason)
        self._gate_lines[(number, head)] = gate.line()
        return bool(decide_merge_gates(gate, head)["board_mergeable"])

    def merge_gate_line(self, number: int, head: str) -> str | None:
        """The ``Merge gate:`` line of the read ``merge_gates_pass`` made for ``(number, head)``; ``None`` when it made none. No new read."""

        return self._gate_lines.get((number, head))

    def board_item(self, issue: int) -> BoardItem:
        step = "read board"
        payload = self._json(
            step,
            ["api", "graphql", "-f", f"query={BOARD_QUERY}", "-f", f"owner={self.owner}",
             "-f", f"repo={self.name}", "-F", f"number={issue}"], board=True,
        )  # fmt: skip
        if not isinstance(payload, dict):
            raise GatewayError(step, "GitHub returned a board that could not be parsed")
        if payload.get("errors"):
            messages = "; ".join(str(e.get("message")) for e in payload["errors"] if isinstance(e, dict))
            raise GatewayError(step, f"GraphQL returned errors ({messages[:300]}); the token needs the 'project' and 'repo' scopes")
        repository = (payload.get("data") or {}).get("repository") or {}
        projects = ((repository.get("projectsV2") or {}).get("nodes")) or []
        if not projects or not isinstance(projects[0], dict) or not projects[0].get("id"):
            raise GatewayError(step, f"no Projects v2 board is visible on {self.repo}; the token needs the 'project' scope")
        project = projects[0]
        status_field = next(
            (f for f in ((project.get("fields") or {}).get("nodes") or []) if isinstance(f, dict) and f.get("name") == "Status"),
            None,
        )
        if status_field is None or not status_field.get("id"):
            raise GatewayError(step, "the board has no Status field")
        options = {
            str(o["name"]): str(o["id"])
            for o in status_field.get("options") or []
            if isinstance(o, dict) and o.get("name") and o.get("id")
        }
        items = (((repository.get("issue") or {}).get("projectItems") or {}).get("nodes")) or []
        item = next(
            (i for i in items if isinstance(i, dict) and ((i.get("project") or {}).get("id") == project["id"])),
            None,
        )
        if item is None:
            return BoardItem(project_id=project["id"], field_id=status_field["id"], options=options)
        status = (item.get("fieldValueByName") or {}).get("name")
        return BoardItem(
            project_id=project["id"], field_id=status_field["id"], options=options,
            item_id=item.get("id"), status=status,
        )  # fmt: skip

    def list_board_items(self) -> BoardSnapshot:
        """Every item of the first Projects v2 board (all pages) and its Status options."""

        step = "read board items"
        options: dict[str, str] = {}
        cards: list[BoardCard] = []
        cursor: str | None = None
        for _ in range(BOARD_ITEMS_MAX_PAGES):
            args = ["api", "graphql", "-f", f"query={BOARD_ITEMS_QUERY}", "-f", f"owner={self.owner}",
                    "-f", f"repo={self.name}"]  # fmt: skip
            if cursor:
                args += ["-f", f"cursor={cursor}"]
            payload = self._json(step, args, board=True)
            if not isinstance(payload, dict):
                raise GatewayError(step, "GitHub returned a board that could not be parsed")
            if payload.get("errors"):
                messages = "; ".join(str(e.get("message")) for e in payload["errors"] if isinstance(e, dict))
                raise GatewayError(step, f"GraphQL returned errors ({messages[:300]}); the token needs the 'project' and 'repo' scopes")
            repository = (payload.get("data") or {}).get("repository") or {}
            projects = ((repository.get("projectsV2") or {}).get("nodes")) or []
            if not projects or not isinstance(projects[0], dict) or not projects[0].get("id"):
                raise BoardMissingError(step, f"no Projects v2 board is visible on {self.repo}; the token needs the 'project' scope")
            project = projects[0]
            status_field = next((f for f in ((project.get("fields") or {}).get("nodes") or [])
                                 if isinstance(f, dict) and f.get("name") == "Status"), None)  # fmt: skip
            if status_field is None:
                raise GatewayError(step, "the board has no Status field")
            options = {str(o["name"]): str(o["id"]) for o in status_field.get("options") or []
                       if isinstance(o, dict) and o.get("name") and o.get("id")}  # fmt: skip
            page = project.get("items") or {}
            for node in page.get("nodes") or []:
                if not isinstance(node, dict) or not node.get("id"):
                    continue
                content = node.get("content") or {}
                is_issue = content.get("__typename") == "Issue" and isinstance(content.get("number"), int)
                if is_issue and ((content.get("repository") or {}).get("nameWithOwner") or "").lower() != self.repo.lower():
                    is_issue = False  # a card of another repository on a shared board: never match it by number
                labels = tuple(str(label.get("name")) for label in ((content.get("labels") or {}).get("nodes") or [])
                               if isinstance(label, dict) and label.get("name"))  # fmt: skip
                cards.append(BoardCard(
                    item_id=str(node["id"]), number=content["number"] if is_issue else None,
                    state=str(content.get("state") or "").lower() or None if is_issue else None, labels=labels,
                    status=(node.get("fieldValueByName") or {}).get("name"),
                    body=str(content.get("body") or "") if is_issue else "",
                ))  # fmt: skip
            info = page.get("pageInfo") or {}
            if not info.get("hasNextPage"):
                return BoardSnapshot(options=options, cards=cards)
            cursor = info.get("endCursor")
            if not cursor:
                raise GatewayError(step, "GitHub returned a board page without a cursor")
        raise BoardPageCapError(step, f"the board has more than {BOARD_ITEMS_MAX_PAGES} pages of items")

    def issue_body(self, number: int) -> str:
        step = f"read body of #{number}"
        payload = self._json(step, ["api", f"repos/{self.repo}/issues/{number}"])
        if not isinstance(payload, dict):
            raise GatewayError(step, "GitHub returned an issue that could not be parsed")
        return str(payload.get("body") or "")

    def issue_native_type(self, number: int) -> str:
        """The name of the native GitHub issue type of one issue, ``""`` when it has none (issue #1087)."""

        step = f"read native type of #{number}"
        payload = self._json(step, ["api", f"repos/{self.repo}/issues/{number}"])
        if not isinstance(payload, dict):
            raise GatewayError(step, "GitHub returned an issue that could not be parsed")
        from .admission import native_type  # admission imports facts, which imports this module

        return native_type(payload)

    def issue_title(self, number: int) -> str:
        step = f"read title of #{number}"
        payload = self._json(step, ["api", f"repos/{self.repo}/issues/{number}"])
        if not isinstance(payload, dict):
            raise GatewayError(step, "GitHub returned an issue that could not be parsed")
        return str(payload.get("title") or "")

    def pull_request(self, number: int) -> dict[str, Any]:
        """The pulls API object of PR ``number``; raises with ``not_found`` for an unknown PR."""

        step = f"read PR #{number}"
        payload = self._json(step, ["api", f"repos/{self.repo}/pulls/{number}"])
        if not isinstance(payload, dict) or not isinstance(payload.get("head"), dict):
            raise GatewayError(step, "GitHub returned a pull request that could not be parsed")
        return payload

    def pr_reviews(self, number: int) -> list[dict[str, Any]]:
        """Every submitted review of PR ``number`` (all pages), as the reviews API returns it."""

        step = f"read reviews of PR #{number}"
        output = self._run(step, ["api", "--paginate", f"repos/{self.repo}/pulls/{number}/reviews?per_page=100"])
        return self._pages(step, output, what="reviews")

    def pr_draft_events(self, number: int) -> list[dict[str, Any]]:
        """The ``ready_for_review`` and ``convert_to_draft`` events of PR ``number`` (all pages, issue #823).

        Each as ``{"event", "created_at"}``, in the order of the issue events API.
        """

        step = f"read draft events of PR #{number}"
        output = self._run(step, ["api", "--paginate", f"repos/{self.repo}/issues/{number}/events?per_page=100"])
        return [
            {"event": event["event"], "created_at": str(event.get("created_at") or "")}
            for event in self._pages(step, output, what="issue events")
            if event.get("event") in ("ready_for_review", "convert_to_draft")
        ]

    def issue_label_events(self, number: int) -> list[dict[str, Any]]:
        """The ``labeled`` and ``unlabeled`` events of issue ``number`` (all pages; the merge hold, issue #1225).

        Each as ``{"event", "label", "created_at"}`` with ``label`` the label's name, in the order of the issue events
        API (oldest first).
        """

        step = f"read label events of #{number}"
        output = self._run(step, ["api", "--paginate", f"repos/{self.repo}/issues/{number}/events?per_page=100"])
        return [
            {"event": event["event"], "label": str((event.get("label") or {}).get("name") or ""),
             "created_at": str(event.get("created_at") or "")}
            for event in self._pages(step, output, what="issue events")
            if event.get("event") in ("labeled", "unlabeled")
        ]

    def check_runs(self, sha: str) -> dict[str, Any]:
        """The check-runs document of commit ``sha`` (``{"check_runs": [...]}``, the first 100 runs)."""

        step = f"read check runs of {sha[:7]}"
        payload = self._json(step, ["api", f"repos/{self.repo}/commits/{sha}/check-runs?per_page=100"])
        if not isinstance(payload, dict) or not isinstance(payload.get("check_runs"), list):
            raise GatewayError(step, "GitHub returned check runs that could not be parsed")
        return payload

    def matching_branches(self, prefix: str) -> dict[str, str]:
        """``{branch: head sha}`` of every branch whose name starts with ``prefix``."""

        step = f"read branches {prefix}*"
        output = self._run(step, ["api", "--paginate", f"repos/{self.repo}/git/matching-refs/heads/{prefix}"])
        branches: dict[str, str] = {}
        for ref in self._pages(step, output, what="branches"):
            name = str(ref.get("ref") or "").removeprefix("refs/heads/")
            sha = (ref.get("object") or {}).get("sha")
            if not name or not sha:
                raise GatewayError(step, "GitHub returned a branch that could not be parsed")
            branches[name] = str(sha)
        return branches

    def issue_labels(self, number: int) -> list[str]:
        payload = self._json(f"read labels of #{number}", ["api", f"repos/{self.repo}/issues/{number}"])
        if not isinstance(payload, dict):
            raise GatewayError(f"read labels of #{number}", "GitHub returned an issue that could not be parsed")
        return [str(label.get("name")) for label in payload.get("labels") or [] if isinstance(label, dict)]

    # ── writes ───────────────────────────────────────────────────────────────

    def post_comment(self, number: int, body: str) -> dict[str, Any]:
        self._drop_cache()
        step = f"write comment on #{number}"
        # The body goes on stdin as JSON: no command-line length limit and no quoting.
        output = self._run(
            step, ["api", f"repos/{self.repo}/issues/{number}/comments", "-X", "POST", "--input", "-"],
            stdin=json.dumps({"body": body}),
        )
        try:
            payload = json.loads(output) if output.strip() else {}
        except json.JSONDecodeError:
            payload = {}
        return payload if isinstance(payload, dict) else {}

    def set_board_status(self, item: BoardItem, option_id: str) -> None:
        self._drop_cache()
        payload = self._json(
            "write status",
            ["api", "graphql", "-f", f"query={STATUS_MUTATION}", "-f", f"projectId={item.project_id}",
             "-f", f"itemId={item.item_id}", "-f", f"fieldId={item.field_id}", "-f", f"optionId={option_id}"],
            board=True,
        )  # fmt: skip
        if isinstance(payload, dict) and payload.get("errors"):
            messages = "; ".join(str(e.get("message")) for e in payload["errors"] if isinstance(e, dict))
            raise GatewayError("write status", f"GraphQL returned errors ({messages[:300]})")

    def edit_issue_body(self, number: int, body: str) -> None:
        self._drop_cache()
        # The body goes on stdin as JSON: no command-line length limit and no quoting.
        self._run(f"write body of #{number}", ["api", f"repos/{self.repo}/issues/{number}", "-X", "PATCH", "--input", "-"],
                  stdin=json.dumps({"body": body}))  # fmt: skip

    def add_label(self, number: int, name: str) -> None:
        self._drop_cache()
        self._run(f"add label to #{number}", ["api", f"repos/{self.repo}/issues/{number}/labels", "-X", "POST", "-f", f"labels[]={name}"])

    def remove_label(self, number: int, name: str) -> None:
        self._drop_cache()
        encoded = name.replace("%", "%25").replace(":", "%3A").replace(" ", "%20").replace("/", "%2F")
        self._run(f"remove label from #{number}", ["api", f"repos/{self.repo}/issues/{number}/labels/{encoded}", "-X", "DELETE"])

    def create_label(self, name: str, color: str, description: str) -> None:
        self._drop_cache()
        args = ["api", f"repos/{self.repo}/labels", "-X", "POST", "-f", f"name={name}", "-f", f"color={color}"]
        if description:
            args += ["-f", f"description={description}"]
        self._run("create label", args)

    # ── plumbing ─────────────────────────────────────────────────────────────

    @staticmethod
    def _pages(step: str, output: str, *, what: str = "a list") -> list[dict[str, Any]]:
        try:
            pages = parse_json_stream(output)
        except json.JSONDecodeError:
            raise GatewayError(step, f"GitHub returned {what} that could not be parsed") from None
        items: list[dict[str, Any]] = []
        for page in pages:
            if not isinstance(page, list):
                raise GatewayError(step, f"GitHub returned {what} that could not be parsed")
            items.extend(item for item in page if isinstance(item, dict))
        return items

    def _read_stored(self, step: str, url: str, what: str) -> list[dict[str, Any]] | None:
        """A list read through the conditional-read store (issue #801); ``None`` when ``HPW_READ_STORE_DIR`` is unset.

        Each page is asked for with ``If-None-Match`` when an entry exists; ``gh`` exits ``1`` with status 304 on
        stdout for an unchanged page, which uses the stored body. The next page is read when the answer links to
        it or the page is full, so a page added behind a full unchanged page is never missed.
        """

        directory = (os.environ.get(READ_STORE_ENV) or "").strip()
        if not directory:
            return None
        from . import state  # imported here: state.py imports this module

        items: list[dict[str, Any]] = []
        page = 1
        while True:
            page_url = f"{url}&page={page}"
            entry = state.read_store_entry(directory, page_url)
            arguments = ["api", "-i"]
            if entry is not None:
                arguments += ["-H", f"If-None-Match: {entry['etag']}"]
            arguments.append(page_url)
            output = self._run(step, arguments, accept_not_modified=entry is not None)
            status, headers, text = _split_response(output)
            if status == 304 and entry is not None:
                body, has_next = entry["body"], entry["next"]
                state.touch_store_entry(directory, page_url)
            else:
                try:
                    payload = json.loads(text)
                except json.JSONDecodeError:
                    raise GatewayError(step, f"GitHub returned {what} that could not be parsed") from None
                if status != 200 or not isinstance(payload, list):
                    raise GatewayError(step, f"GitHub returned {what} that could not be parsed")
                body = [item for item in payload if isinstance(item, dict)]
                has_next = 'rel="next"' in headers.get("link", "")
                etag = headers.get("etag", "")
                if etag:
                    state.write_store_entry(directory, page_url, etag, has_next, body)
            items.extend(body)
            if not (has_next or len(body) >= 100):
                return items
            page += 1

    def _json(self, step: str, arguments: list[str], *, board: bool = False) -> Any:
        output = self._run(step, arguments, board=board)
        try:
            return json.loads(output)
        except json.JSONDecodeError:
            raise GatewayError(step, "GitHub returned a response that could not be parsed") from None

    @staticmethod
    def _count_call(arguments: list[str]) -> None:
        """Issue #661: one line per `gh` call in the file named by HPW_API_CALL_LOG (`api rate_limit` is free)."""
        path = os.environ.get("HPW_API_CALL_LOG")
        if not path or arguments[:2] == ["api", "rate_limit"]:
            return
        kind = "graphql" if arguments[:2] == ["api", "graphql"] else "rest"
        try:
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(kind + "\n")
        except OSError:
            pass  # a count that cannot be written never fails the call

    def _run(
        self, step: str, arguments: list[str], *, stdin: str | None = None, board: bool = False,
        accept_not_modified: bool = False,
    ) -> str:  # fmt: skip
        self._count_call(arguments)
        try:
            result = subprocess.run(
                [*self.gh_command, *arguments], input=stdin, capture_output=True, encoding="utf-8",
                errors="replace", check=False, env=_board_env() if board else None,
            )  # fmt: skip
        except FileNotFoundError:
            raise GatewayError(step, f"GitHub CLI executable not found: {self.gh_command[0]}") from None
        if result.returncode != 0:
            stderr = (result.stderr or "").strip()
            if accept_not_modified and _is_not_modified(result.stdout or "", stderr):
                return result.stdout or ""
            lines = stderr.splitlines()
            reason = _missing_scope(stderr) or (lines[-1] if lines else f"gh exited with code {result.returncode}")
            not_found = "404" in stderr or "Not Found" in stderr
            raise GatewayError(step, mask_tokens(reason[:300]), not_found=not_found)
        if accept_not_modified and _split_response(result.stdout or "")[0] == 304:
            raise GatewayError(step, "GitHub answered 304 with a success exit code")
        return result.stdout or ""


def _split_response(output: str) -> tuple[int, dict[str, str], str]:
    """The status code, lower-cased headers and body of a ``gh api -i`` answer (status 0 when unreadable)."""

    parts = re.split(r"\r?\n\r?\n", output, maxsplit=1)
    head, body = parts[0], parts[1] if len(parts) > 1 else ""
    lines = head.splitlines()
    match = re.match(r"HTTP/\S+\s+(\d{3})", lines[0]) if lines else None
    headers: dict[str, str] = {}
    for line in lines[1:]:
        name, _, value = line.partition(":")
        headers[name.strip().lower()] = value.strip()
    return (int(match.group(1)) if match else 0), headers, body


def _is_not_modified(stdout: str, stderr: str) -> bool:
    """``gh api`` exits 1 on a 304: status 304 on stdout and ``gh: HTTP 304`` on stderr."""

    return _split_response(stdout)[0] == 304 and "HTTP 304" in stderr
