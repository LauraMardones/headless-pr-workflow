"""A resolved unchanged-code thread leaves a second blocker holding the merge (issue #1207, spec #504 E1)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from dataclasses import replace
from importlib.machinery import SourceFileLoader
from types import ModuleType
from typing import Any

import pytest

from headless_pr_workflow import catch_all_issue, catch_all_thread
from headless_pr_workflow.github import RequiredStatusChecks
from tests.dispatcher_fakes import REPO_ROOT
from tests.github_scenarios import build_check, scenario_current_approval
from tests.test_catch_all_thread_resolve import HEAD, PR, REPO, THREAD, FakeGh, result_json, run

BLOCKER = "PRRT_blocker"
SCRIPT = REPO_ROOT / "scripts" / "merge-gate-summary"


class TwoThreadGh(FakeGh):
    """`FakeGh` plus a second, real blocker thread; the mutation resolves the thread its `threadId` names."""

    def __init__(self) -> None:
        super().__init__(REPO_ROOT)
        self.blocker: dict[str, Any] = {
            "id": BLOCKER,
            "isResolved": False,
            "comments": {"nodes": [{"url": f"https://github.com/{REPO}/pull/{PR}#discussion_r3", "body": "Blocker: AC 1 is not met."}]},
        }
        self.mutated: list[str] = []

    def __call__(self, argv: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        if any("resolveReviewThread" in arg for arg in argv):
            thread_id = next(arg.removeprefix("threadId=") for arg in argv if arg.startswith("threadId="))
            self.mutated.append(thread_id)
            if thread_id == BLOCKER:
                self.blocker["isResolved"] = True
        return super().__call__(argv, **kwargs)


@pytest.fixture
def gh(monkeypatch: pytest.MonkeyPatch) -> TwoThreadGh:
    fake = TwoThreadGh()
    monkeypatch.setattr(catch_all_issue.subprocess, "run", fake)
    return fake


@pytest.fixture
def gate() -> ModuleType:
    loader = SourceFileLoader("merge_gate_summary", str(SCRIPT))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def gate_run(
    monkeypatch: pytest.MonkeyPatch, gate: ModuleType, capsys: pytest.CaptureFixture[str], *threads: dict[str, Any]
) -> tuple[int, str]:
    """The real gate on the simulated threads: only its GitHub reads are faked, and no PO waiver exists."""

    context = replace(
        scenario_current_approval(head_sha=HEAD, number=PR),
        status_checks=(build_check(name="pytest", bucket="success"),),
    )
    raw = tuple(
        {
            "id": t["id"],
            "isResolved": t["isResolved"],
            "isOutdated": False,
            "comments": {"totalCount": len(t["comments"]["nodes"]), "nodes": t["comments"]["nodes"]},
        }
        for t in threads
    )
    monkeypatch.setattr(gate, "fetch_pr_context", lambda target, repo=None: context)
    monkeypatch.setattr(gate, "fetch_repo_default_branch", lambda repo=None: "main")
    monkeypatch.setattr(
        gate,
        "fetch_required_status_check_context",
        lambda repo, branch: RequiredStatusChecks(names=("pytest",), status="configured"),
    )
    monkeypatch.setattr(gate, "fetch_review_threads_for_context", lambda context, repo=None: raw)
    code = gate.main(["--pr", str(PR), "--repo", REPO])
    return code, capsys.readouterr().out


def gate_line(threads: str) -> str:
    return (
        "Merge gate: policy=pass(present_required), checks=pass, "
        f"approval=formal, threads={threads}, mergeable=yes, head={HEAD[:7]}\n"
    )


def test_resolving_the_finding_thread_leaves_the_second_thread_unresolved(
    gh: TwoThreadGh, capsys: pytest.CaptureFixture[str]
) -> None:
    assert gh.thread["isResolved"] is False
    assert gh.blocker["isResolved"] is False
    reply = catch_all_thread.reply_lines(gh.issue["number"])
    assert any(reply in c["body"] for c in gh.thread["comments"]["nodes"])
    assert not any(catch_all_thread.CLASSIFICATION_LINE in c["body"] for c in gh.blocker["comments"]["nodes"])

    assert run("--json") == 0

    assert result_json(capsys)["checks"]["catch-all-issue"] == "pass"
    assert gh.mutated == [THREAD]
    assert gh.thread["isResolved"] is True
    assert gh.blocker["isResolved"] is False


def test_the_finding_alone_holds_the_pr_only_until_its_thread_is_resolved(
    gh: TwoThreadGh, gate: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert gate_run(monkeypatch, gate, capsys, gh.thread) == (1, gate_line("fail(1)"))

    assert run() == 0
    capsys.readouterr()

    assert gate_run(monkeypatch, gate, capsys, gh.thread) == (0, gate_line("none"))


def test_the_second_blocker_still_prevents_merge_after_the_resolution(
    gh: TwoThreadGh, gate: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run() == 0
    capsys.readouterr()

    assert gate_run(monkeypatch, gate, capsys, gh.thread, gh.blocker) == (1, gate_line("fail(1)"))
