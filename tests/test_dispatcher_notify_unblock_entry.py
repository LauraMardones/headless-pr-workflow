"""The alert retry asks the one PO ``/unblock`` rule (issue #1121)."""

# ``scripts/dispatcher-notify-retry.sh`` (``scan_job_blockers`` and ``resolved``) runs with the real
# ``scripts/hpw`` and a fake ``gh``; the comment cases of #1119 AC 2 must get the answer of
# ``write._po_unblocked_after`` in both functions. A failed read or a failed command drops no event.

from __future__ import annotations

import json
import subprocess

import pytest

from headless_pr_workflow.dispatcher.write import DEFAULT_PO_LOGIN, _po_unblocked_after
from tests.dispatcher_fakes import REPO_ROOT
from tests.test_dispatcher_job_blocker_scan import STORY, T0, T1, T2, Scan, c, needs_tools, unknown_format

HPW = REPO_ROOT / "scripts" / "hpw"
PO = DEFAULT_PO_LOGIN
CASES = {
    "standalone-line": [c("Go ahead.\n/unblock", at=T2)],
    "padded-line": [c("  /unblock  ", at=T2)],
    "in-a-sentence": [c("Please /unblock this.", at=T2)],
    "upper-case": [c("/UNBLOCK", at=T2)],
    "by-a-member": [c("/unblock", login="member-login", at=T2, author_association="MEMBER")],
    "before-the-declaration": [c("/unblock", at=T0)],
    "none": [],
}


class RealHpw(Scan):
    """The scan harness with the real ``scripts/hpw`` instead of the state-only fake."""

    def __init__(self, tmp_path):
        super().__init__(tmp_path)
        hpw = tmp_path / "scripts" / "hpw"
        hpw.write_text(f'#!/usr/bin/env bash\nexec "{HPW.as_posix()}" "$@"\n', newline="\n")
        hpw.chmod(0o755)

    def break_unblock(self):
        hpw = self.root / "scripts" / "hpw"
        hpw.write_text(f'#!/usr/bin/env bash\n[[ "$*" == *po-unblock* ]] && exit 3\nexec "{HPW.as_posix()}" "$@"\n',
                       newline="\n")


@pytest.fixture
def s(tmp_path, monkeypatch):
    monkeypatch.delenv("HPW_BIN", raising=False)
    return RealHpw(tmp_path)


def lifted(extra):
    return _po_unblocked_after([c(unknown_format(), at=T1), *extra], PO, T1)


def hpw(*args, stdin):
    return subprocess.run([str(HPW), "dispatcher", "marker", "po-unblock", *args], input=stdin, capture_output=True,
                          text=True, timeout=60)


# ── AC 1: the command ────────────────────────────────────────────────────────

@needs_tools
def test_ac1_command_answers_holds_with_the_first_unblock_time():
    comments = [c("/unblock", at=T2), c("/unblock", at="2026-11-08T11:30:00Z"), c("/unblock", at=T0)]
    proc = hpw("--since", T1, "--po-login", PO, "--input", "-", stdin=json.dumps(comments))
    out = json.loads(proc.stdout)
    assert proc.returncode == 0 and out["result"] == "holds" and out["unblocked_at"] == "2026-11-08T11:30:00Z"


@needs_tools
def test_ac1_command_answers_not_holds_unreadable_and_invalid():
    proc = hpw("--since", T1, "--po-login", PO, stdin="[]")
    assert proc.returncode == 1 and json.loads(proc.stdout)["result"] == "not-holds"
    assert json.loads(proc.stdout)["unblocked_at"] is None
    for bad in ("not json", '{"a": 1}', "[1]"):
        proc = hpw("--since", T1, "--input", "-", stdin=bad)
        assert proc.returncode == 3 and json.loads(proc.stdout)["result"] == "unreadable"
    assert hpw("--since", " ", stdin="[]").returncode == 2
    assert hpw(stdin="[]").returncode == 2


# ── AC 2 ─────────────────────────────────────────────────────────────────────

def test_ac2_script_has_no_pattern_for_the_unblock_line():
    text = (REPO_ROOT / "scripts" / "dispatcher-notify-retry.sh").read_text(encoding="utf-8")
    assert "unblock\\s" not in text and "po-unblock" in text


# ── AC 5: both functions answer as the Python rule ───────────────────────────

@needs_tools
@pytest.mark.parametrize("name", CASES)
def test_ac5_scan_job_blockers_answers_as_the_rule(s, name):
    s.comments(STORY, [c(unknown_format(), at=T1), *CASES[name]])
    assert s.scan().returncode == 0
    assert (len(s.state) == 0) is lifted(CASES[name]), name


@needs_tools
@pytest.mark.parametrize("name", CASES)
def test_ac5_resolved_answers_as_the_rule(s, name):
    s.comments(STORY, [c(unknown_format(), at=T1)])
    assert s.scan().returncode == 0 and len(s.state) == 1
    s.comments(STORY, [c(unknown_format(), at=T1), *CASES[name]])
    assert s.run().returncode == 0
    assert (len(s.state) == 0) is lifted(CASES[name]), name


# ── AC 4: a failed read or command drops no event ────────────────────────────

@needs_tools
def test_ac4_resolved_keeps_the_event_when_the_comments_cannot_be_read(s):
    s.comments(STORY, [c(unknown_format(), at=T1)])
    assert s.scan().returncode == 0
    s.comments(STORY, [c(unknown_format(), at=T1), c("/unblock", at=T2)])
    s.flag(f"comments_fail_{STORY}")
    assert s.run().returncode == 0 and len(s.state) == 1


@needs_tools
def test_ac4_resolved_keeps_the_event_when_the_command_fails(s):
    s.comments(STORY, [c(unknown_format(), at=T1)])
    assert s.scan().returncode == 0
    s.comments(STORY, [c(unknown_format(), at=T1), c("/unblock", at=T2)])
    s.break_unblock()
    assert s.run().returncode == 0 and len(s.state) == 1


@needs_tools
def test_ac4_scan_warns_and_goes_on_with_the_next_story_when_the_command_fails(s):
    s.set_prs([STORY, STORY + 1])
    s.comments(STORY, [c(unknown_format(), at=T1), c("/unblock", at=T2)])
    s.comments(STORY + 1, [c(unknown_format(STORY + 1), at=T1)])
    s.break_unblock()
    proc = s.scan()
    assert proc.returncode == 0
    assert f"cannot decide whether the PO answered #{STORY};" in proc.stderr
    assert f"cannot decide whether the PO answered #{STORY + 1};" in proc.stderr
    assert s.state == []  # the command fails for both stories: each is skipped, none registered
