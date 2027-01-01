"""The missing-placement comment (issue #699, Feature #856 F4): ``hpw dispatcher missing-parent-note``.

Runs against the in-memory fake gateway of ``test_dispatcher_write_block`` with issue state and body added: no network, no ``gh``.
"""

from __future__ import annotations

import json

import pytest

from headless_pr_workflow.dispatcher import admission, cli, facts
from headless_pr_workflow.dispatcher.gateway import GatewayError
from headless_pr_workflow.dispatcher.missing_parent_note import MARKER, note_text
from headless_pr_workflow.dispatcher.no_feature_note import MARKER as NO_FEATURE_MARKER
from tests.test_dispatcher_write_block import BOT, FakeGateway, gw as _plain_gw, settings  # noqa: F401 - fixtures

REPO = "acme/example"
BOTH = "Parent epic: #1\nFeature group: #2\n"


class IssueGateway(FakeGateway):
    """The fake with the three issue reads the rule makes; ``read_failures`` makes the next reads raise."""

    def __init__(self) -> None:
        super().__init__()
        self.state: dict[int, str] = {}
        self.bodies: dict[int, str] = {}
        self.read_failures = 0
        self.native: dict[int, str] = {}
        self.native_failures = 0

    def issue_native_type(self, number: int) -> str:
        self.calls.append(f"native {number}")
        if self.native_failures:
            self.native_failures -= 1
            raise GatewayError(f"read native type of #{number}", "HTTP 500")
        return self.native.get(number, "")

    def issue_state(self, number: int) -> str:
        self.calls.append(f"state {number}")
        if self.read_failures:
            self.read_failures -= 1
            raise GatewayError(f"read state of #{number}", "HTTP 500")
        return self.state.get(number, "open")

    def issue_body(self, number: int) -> str:
        self.calls.append(f"body {number}")
        return self.bodies.get(number, "")


@pytest.fixture
def gw():
    return IssueGateway()


def issue(gw: IssueGateway, number: int, *, body: str, labels=("type:story",), state: str = "open") -> None:
    gw.bodies[number], gw.state[number], gw.labels[number] = body, state, set(labels)


def run_note(gw, settings, capsys, *extra: str, number: int = 7):
    code = cli.main(["missing-parent-note", "--repo", REPO, "--issue", str(number), *extra],
                    gateway_factory=lambda repo: gw, settings=settings)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.mark.parametrize("label", ["type:story", "type:task", "type:bug"])
@pytest.mark.parametrize("body, missing", [
    ("Feature group: #2\n", ["Parent epic:"]),
    ("Parent epic: #1\n", ["Feature group:"]),
    ("no lines\n", ["Parent epic:", "Feature group:"]),
])
def test_an_open_story_type_issue_with_a_missing_line_gets_one_comment(gw, settings, capsys, label, body, missing):
    issue(gw, 7, body=body, labels=(label,))
    code, out, _ = run_note(gw, settings, capsys, "--json")
    assert code == 0
    assert json.loads(out) == {"issue": 7, "result": "written", "missing": missing}
    assert gw.posts() == ["post 7"]
    comment = gw.comments[7][0]
    assert comment["user"]["login"] == BOT and comment["body"].rstrip().endswith(MARKER)


@pytest.mark.parametrize("labels, state, body, reason", [
    (("type:epic",), "open", "", "not-a-story-type"),
    (("type:feature",), "open", "", "not-a-story-type"),
    ((), "open", "", "not-a-story-type"),
    (("type:story",), "closed", "", "closed"),
    (("type:story",), "open", BOTH, "lines-present"),
])
def test_other_issues_get_no_comment(gw, settings, capsys, labels, state, body, reason):
    issue(gw, 7, body=body, labels=labels, state=state)
    code, out, _ = run_note(gw, settings, capsys, "--json")
    assert code == 0
    assert json.loads(out) == {"issue": 7, "result": "skipped", "missing": [], "reason": reason}
    assert gw.posts() == [] and not any(c.startswith("list") for c in gw.calls)


def test_the_rule_reuses_the_facts_reader_parsing():
    assert facts.missing_placement_lines("Parent epic: #1\n") == ["Feature group:"]
    assert facts.missing_placement_lines("  parent EPIC: #1\nFeature group: #x\n") == ["Feature group:"]
    assert not hasattr(facts, "story_type_label")


def test_the_text_names_each_missing_line_and_the_fix():
    parent = note_text(["Parent epic:"])
    assert "`Parent epic:` line" in parent and "Feature group:" not in parent.replace("`Feature group: #<n>`", "")
    assert "add `Parent epic: #<n>` naming the issue's open Epic" in parent
    feature = note_text(["Feature group:"])
    assert "`Feature group:` line" in feature and "add `Feature group: #<n>` naming a Feature of that Epic" in feature
    assert "Parent epic: #<n>" not in feature
    both = note_text(["Parent epic:", "Feature group:"])
    assert "`Parent epic:` and `Feature group:` lines" in both
    assert "add `Parent epic: #<n>`" in both and "add `Feature group: #<n>`" in both
    for text in (parent, feature, both):
        assert "hpw catch-all-issue create" in text and "`Found under:` and `Origin:`" in text
        assert "the scheduler skips it" in text or "the scheduler skips it until they are there" in text
        assert "changed nothing on the issue" in text
        assert text.rstrip().endswith(MARKER)


def test_the_marker_has_the_documented_format():
    assert MARKER == "<!-- hpw:dispatcher action=missing-parent-note -->"


def test_a_repeat_run_writes_nothing(gw, settings, capsys):
    issue(gw, 7, body="")
    for _ in range(3):
        code, out, _ = run_note(gw, settings, capsys, "--json")
        assert code == 0
    assert gw.posts() == ["post 7"]
    assert json.loads(out)["result"] == "already"


def test_the_no_feature_marker_stops_the_comment(gw, settings, capsys):
    issue(gw, 7, body="Parent epic: #1\n")
    gw.add(7, "note\n\n" + NO_FEATURE_MARKER)
    code, out, _ = run_note(gw, settings, capsys, "--json")
    assert code == 0 and json.loads(out)["result"] == "already" and gw.posts() == []


def test_a_marker_from_another_account_does_not_count(gw, settings, capsys):
    issue(gw, 7, body="")
    gw.add(7, MARKER, login="someone-else")
    gw.add(7, NO_FEATURE_MARKER, login="someone-else")
    code, out, _ = run_note(gw, settings, capsys, "--json")
    assert code == 0 and json.loads(out)["result"] == "written"


def test_unreadable_comments_write_nothing_and_exit_3(gw, settings, capsys):
    issue(gw, 7, body="")
    gw.list_failures = 1
    code, out, err = run_note(gw, settings, capsys, "--json")
    assert code == 3 and json.loads(out) == {"issue": 7, "result": "unreadable", "missing": ["Parent epic:", "Feature group:"]}
    assert gw.posts() == [] and "#7" in err
    code, out, _ = run_note(gw, settings, capsys, "--json")
    assert code == 0 and gw.posts() == ["post 7"]  # a later run tries again


def test_the_second_marker_read_failing_also_writes_nothing(gw, settings, capsys):
    issue(gw, 7, body="")
    gw.list_failures = 1
    code, _, _ = run_note(gw, settings, capsys, "--json")
    assert code == 3 and gw.posts() == []


def test_an_unreadable_issue_exits_3_and_writes_nothing(gw, settings, capsys):
    issue(gw, 7, body="")
    gw.read_failures = 1
    code, out, err = run_note(gw, settings, capsys, "--json")
    assert code == 3 and json.loads(out) == {"issue": 7, "result": "unreadable", "missing": []}
    assert gw.posts() == [] and "#7" in err


def test_a_failed_write_exits_1_and_a_later_run_tries_again(gw, settings, capsys):
    issue(gw, 7, body="")
    gw.post_modes = ["fail"] * 10
    code, out, err = run_note(gw, settings, capsys, "--json")
    assert code == 1 and json.loads(out)["result"] == "failed" and "failed" in err
    gw.post_modes = []
    code, out, _ = run_note(gw, settings, capsys, "--json")
    assert code == 0 and json.loads(out)["result"] == "written"


def test_dry_run_writes_nothing(gw, settings, capsys):
    issue(gw, 7, body="")
    code, out, _ = run_note(gw, settings, capsys, "--json", "--dry-run")
    assert code == 0 and json.loads(out)["result"] == "dry-run" and gw.posts() == []


def test_the_human_line(gw, settings, capsys):
    issue(gw, 7, body="")
    _, out, _ = run_note(gw, settings, capsys)
    assert out.strip() == "[MISSING-PARENT NOTE] #7: written"


def test_only_reads_and_one_comment_write_reach_the_gateway(gw, settings, capsys):
    issue(gw, 7, body="")
    run_note(gw, settings, capsys)
    kinds = {c.split()[0] for c in gw.calls}
    assert kinds <= {"state", "labels", "body", "list", "login", "post"}
    assert gw.posts() == ["post 7"]
    assert gw.bodies[7] == "" and gw.labels[7] == {"type:story"} and gw.statuses == {}


@pytest.mark.parametrize("args", [[], ["--repo", REPO], ["--issue", "7"], ["--repo", REPO, "--issue", "0"]])
def test_missing_or_bad_arguments_are_invalid(gw, settings, args):
    assert cli.main(["missing-parent-note", *args], gateway_factory=lambda repo: gw, settings=settings) == 2


@pytest.mark.parametrize("native", ["Story", "Task", "Bug"])
def test_an_issue_with_no_type_label_and_a_native_story_type_gets_one_comment(gw, settings, capsys, native):
    issue(gw, 7, body="", labels=("prio:P1",))
    gw.native[7] = native
    code, out, _ = run_note(gw, settings, capsys, "--json")
    assert code == 0 and json.loads(out)["result"] == "written"
    assert gw.posts() == ["post 7"] and "native 7" in gw.calls


@pytest.mark.parametrize("labels", [("type:story", "type:task"), ("type:task", "type:story"), ("type:bug", "type:epic"), ("type:epic", "type:bug")])
def test_more_than_one_type_label_gets_no_comment_and_no_native_read(gw, settings, capsys, labels):
    issue(gw, 7, body="", labels=labels)
    gw.native[7] = "Story"
    code, out, _ = run_note(gw, settings, capsys, "--json")
    assert code == 0 and json.loads(out)["reason"] == "not-a-story-type"
    assert gw.posts() == [] and not any(c.startswith("native") for c in gw.calls)


@pytest.mark.parametrize("native", ["", "Epic", "Feature"])
def test_no_type_label_and_no_story_native_type_gets_no_comment(gw, settings, capsys, native):
    issue(gw, 7, body="", labels=())
    gw.native[7] = native
    code, out, _ = run_note(gw, settings, capsys, "--json")
    assert code == 0 and json.loads(out)["reason"] == "not-a-story-type" and gw.posts() == []


def test_the_native_type_is_not_read_when_a_type_label_is_there(gw, settings, capsys):
    issue(gw, 7, body="", labels=("type:story",))
    run_note(gw, settings, capsys, "--json")
    assert not any(c.startswith("native") for c in gw.calls)


def test_a_failed_native_type_read_is_unreadable_and_writes_nothing(gw, settings, capsys):
    issue(gw, 7, body="", labels=())
    gw.native_failures = 1
    code, out, _ = run_note(gw, settings, capsys, "--json")
    assert code == 3 and json.loads(out)["result"] == "unreadable"
    assert gw.posts() == []


@pytest.mark.parametrize("answer, expected", [("story", "written"), (None, "skipped")])
def test_the_note_decides_from_the_one_type_rule(gw, settings, capsys, monkeypatch, answer, expected):
    seen = []
    monkeypatch.setattr(admission, "issue_type", lambda labels, native="": seen.append((list(labels), native)) or answer)
    issue(gw, 7, body="", labels=("type:epic",))  # the labels alone say Epic; the planted answer decides
    code, out, _ = run_note(gw, settings, capsys, "--json")
    assert seen and json.loads(out)["result"] == expected


def test_the_real_gateway_reads_the_native_type_from_a_gh_answer(monkeypatch):
    from headless_pr_workflow.dispatcher.gateway import GhGateway

    gateway = GhGateway("acme/example")
    for answer, expected in [({"type": {"name": "Task"}}, "Task"), ({"type": None}, ""), ({"title": "x"}, "")]:
        monkeypatch.setattr(GhGateway, "_json", lambda self, step, args, a=answer: a)
        assert gateway.issue_native_type(7) == expected
    monkeypatch.setattr(GhGateway, "_json", lambda self, step, args: [])
    with pytest.raises(GatewayError):
        gateway.issue_native_type(7)
