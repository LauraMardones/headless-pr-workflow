"""refine-check `spec_record` tests: the recorded commit is the newest spec commit on `main` or descends from it (#1184).

The `gh` call is stubbed, so the real commit and comparison readers run.
"""

from __future__ import annotations

import json

import pytest

from tests.test_refine_check import (
    REPO, make_issue, spec_line, with_body,
    _no_po_override,  # noqa: F401  (autouse fixture)
    mod,  # noqa: F401
)


PATH = "specs/530-standing-slask-epic/spec.md"
NEWEST = "e8b005de84f492df1f3df8a7d289aa869131369f"
OLD = "0ba1fe7"
COMMITS_URL = f"repos/{REPO}/commits?path={PATH}&sha=main&per_page=1"


def run(mod, monkeypatch, capsys, *, commit=OLD, status="behind", commits=None, comparison=None):
    """Exit code, `spec_record` (None when unreadable), full output and the `gh api` URLs; an exception as answer is raised."""
    issue = make_issue(mod, spec=spec_line(PATH, commit))
    issue = with_body(mod, issue, issue.body.replace("Parent epic: #10 Epic", "Parent epic: #530 Epic"))
    monkeypatch.setattr(mod, "read_issue", lambda repo, n: issue if n == 5 else mod.Issue(n, "t", "", (), "CLOSED"))
    monkeypatch.setattr(mod, "read_repo_labels", lambda repo: {"executor:claude-code-sonnet"})
    monkeypatch.setattr(mod, "spec_exists", lambda repo, path, ref: True)
    monkeypatch.setattr(mod, "read_test_sources", lambda: {})
    answers = {
        COMMITS_URL: json.dumps([{"sha": NEWEST, "commit": {"message": "spec"}}]) if commits is None else commits,
        f"repos/{REPO}/compare/{NEWEST}...{commit}": json.dumps({"status": status}) if comparison is None else comparison,
    }
    urls = []

    def gh(args, what):
        assert args[0] == "api"
        urls.append(args[1])
        answer = answers[args[1]]
        if isinstance(answer, Exception):
            raise mod.ReadError(f"{what}: {answer}")
        return answer

    monkeypatch.setattr(mod, "_gh", gh)
    code = mod.main(["--issue", "5", "--repo", REPO, "--json"])
    data = json.loads(capsys.readouterr().out)
    check = {c["id"]: c for c in data["checks"]}.get("spec_record")
    return code, check, data, urls


def test_the_1174_case_fails(mod, monkeypatch, capsys):
    """An older record whose file exists at that commit, with no other fault, passed before #1184."""
    code, check, data, _ = run(mod, monkeypatch, capsys)
    assert code == 1
    assert [c["id"] for c in data["checks"] if c["status"] == "fail"] == ["spec_record"]
    assert check["status"] == "fail"


@pytest.mark.parametrize("status", ["behind", "diverged"])
@pytest.mark.parametrize("commit", [OLD, OLD + "a" * 33])
def test_an_old_record_fails_and_names_both_commits(mod, monkeypatch, capsys, status, commit):
    code, check, _, _ = run(mod, monkeypatch, capsys, commit=commit, status=status)
    assert (code, check["status"]) == (1, "fail")
    assert commit in check["detail"] and NEWEST in check["detail"]
    assert "move the 'Spec:' line" in check["detail"]


@pytest.mark.parametrize("status, commit", [
    ("identical", NEWEST[:7]), ("identical", NEWEST), ("ahead", "5934733"), ("ahead", "5934733" + "b" * 33),
])
def test_a_current_record_passes(mod, monkeypatch, capsys, status, commit):
    code, check, _, urls = run(mod, monkeypatch, capsys, commit=commit, status=status)
    assert (code, check["status"], check["detail"]) == (0, "pass", f"{PATH} at {commit}")
    assert urls == [COMMITS_URL, f"repos/{REPO}/compare/{NEWEST}...{commit}"]


@pytest.mark.parametrize("case", [
    {"commits": OSError("HTTP 502")},
    {"commits": "not json"},
    {"commits": "[]"},
    {"commits": "{}"},
    {"commits": '[{"sha": null}]'},
    {"comparison": OSError("HTTP 404")},
    {"comparison": "not json"},
    {"comparison": "{}"},
    {"status": "sideways"},
])
def test_an_unreadable_commit_or_comparison_is_exit_2(mod, monkeypatch, capsys, case):
    code, check, data, _ = run(mod, monkeypatch, capsys, **case)
    assert (code, data["verdict"], check) == (2, "unreadable", None)
    assert data["reason"]
