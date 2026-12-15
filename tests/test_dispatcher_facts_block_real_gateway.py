"""Facts reader: the real gateway's read calls against a Python stand-in for ``gh``.

Split from tests/test_dispatcher_facts_block.py (issue #945); the autouse environment setup
stays defined there and is imported by name.
"""

from __future__ import annotations

import json
import sys

import pytest

from headless_pr_workflow.dispatcher.gateway import GatewayError, GhGateway
from tests.test_dispatcher_facts_block import _po  # noqa: F401  (autouse fixture)


FAKE_GH = r'''
import json, os, sys
args = sys.argv[1:]
with open(os.environ["FAKE_GH_LOG"], "a") as log:
    log.write(json.dumps(args) + "\n")
url = next((a for a in args if a.startswith("repos/")), "")
mode = os.environ.get("FAKE_GH_MODE", "ok")
def fail(text):
    print(text, file=sys.stderr)
    sys.exit(1)
if mode == "fail":
    fail("gh: HTTP 500")
if "/issues?state=open" in url:
    print(json.dumps([{"number": 1}, {"number": 2, "pull_request": {}}]) + json.dumps([{"number": 3}]))
elif url.endswith("/issues/5"):
    print(json.dumps({"state": "closed"}))
elif url.endswith("/issues/6"):
    print(json.dumps({"state": "weird"}))
elif "/contents/specs" in url:
    print(json.dumps([{"name": "10-epic", "type": "dir"}]) if mode != "garbage" else "not json")
elif "/contents/nothing" in url:
    fail("gh: Not Found (HTTP 404)")
elif "/commits?path=specs/10-epic/spec.md" in url:
    print(json.dumps([{"sha": "abc", "commit": {"committer": {"date": "2026-11-01T00:00:00Z"}}}]))
elif "/commits?path=specs/none" in url:
    print("[]")
elif "/compare/abc...def" in url:
    print(json.dumps({"status": "ahead"}))
elif "/compare/" in url:
    fail("gh: Not Found (HTTP 404)")
else:
    fail("gh: Not Found (HTTP 404)")
'''


@pytest.fixture
def real(tmp_path, monkeypatch):
    script = tmp_path / "gh.py"
    script.write_text(FAKE_GH, encoding="utf-8")
    log = tmp_path / "log"
    monkeypatch.setenv("FAKE_GH_LOG", str(log))
    monkeypatch.delenv("FAKE_GH_MODE", raising=False)
    gateway = GhGateway("o/r", gh_command=(sys.executable, str(script)))
    return gateway, lambda: [json.loads(line) for line in log.read_text().splitlines()]


def test_real_gateway_read_calls(real):
    gateway, calls = real
    assert [i["number"] for i in gateway.list_open_issues()] == [1, 3]  # the pull request is left out, both pages read
    assert gateway.issue_state(5) == "closed"
    assert gateway.list_dir("specs") == [{"name": "10-epic", "type": "dir"}]
    assert gateway.newest_commit("specs/10-epic/spec.md") == {"sha": "abc", "date": "2026-11-01T00:00:00Z"}
    assert gateway.newest_commit("specs/none/spec.md") is None
    assert gateway.compare_commits("abc", "def") == "ahead"
    assert calls() == [
        ["api", "--paginate", "repos/o/r/issues?state=open&per_page=100"],
        ["api", "repos/o/r/issues/5"],
        ["api", "repos/o/r/contents/specs?ref=main"],
        ["api", "repos/o/r/commits?path=specs/10-epic/spec.md&sha=main&per_page=1"],
        ["api", "repos/o/r/commits?path=specs/none/spec.md&sha=main&per_page=1"],
        ["api", "repos/o/r/compare/abc...def"],
    ]
    assert all("-X" not in c and "--input" not in c for c in calls())  # reads only


def test_real_gateway_errors_name_the_step(real, monkeypatch):
    gateway, _ = real
    with pytest.raises(GatewayError) as error:
        gateway.compare_commits("abc", "zzz")
    assert error.value.step == "compare abc with zzz" and error.value.not_found
    with pytest.raises(GatewayError) as error:
        gateway.list_dir("nothing")
    assert error.value.not_found
    with pytest.raises(GatewayError, match="could not be parsed"):
        gateway.issue_state(6)
    monkeypatch.setenv("FAKE_GH_MODE", "garbage")
    with pytest.raises(GatewayError, match="could not be parsed"):
        gateway.list_dir("specs")
    monkeypatch.setenv("FAKE_GH_MODE", "fail")
    for call in (gateway.list_open_issues, lambda: gateway.issue_state(5), lambda: gateway.newest_commit("x"),
                 lambda: gateway.compare_commits("a", "b")):  # fmt: skip
        with pytest.raises(GatewayError, match="HTTP 500"):
            call()
