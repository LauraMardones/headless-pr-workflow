"""refine-check tests for the catch-all sort, the Decided-by-a-merged-spec wiring (#1166) and M11 rule, and workflow classification with the
shell size gate (#551, #842, #791). Split from test_refine_check.py (#942).
"""

from __future__ import annotations

import json
from pathlib import Path
import pytest

from tests.test_refine_check import (
    OPUS, REPO, ROOT, Env, body, classification_lines, failing, make_issue, patch_reads, typed_issue, with_body,
    _no_po_override,  # noqa: F401  (autouse fixture, registered here as in the original)
    mod,  # noqa: F401
)


# --- catch_all_sort (#551) ---------------------------------------------------------

def catch_all_issue(mod, decisions, feature=538):
    text = body().replace("Feature group: #11 Feature", f"Feature group: #{feature} Feature")
    text += "\n## Decisions\n\n" + decisions + "\n"
    return mod.Issue(number=5, title="Story: x", body=text, labels=("type:story",), state="OPEN")


def sort_check(mod, issue):
    return mod.catch_all_sort_check(issue)


def test_catch_all_sort_fails_without_an_entry(mod):
    c = sort_check(mod, catch_all_issue(mod, "### Other - 2026-11-14\n**Chosen:** x"))
    assert (c.status, c.detail) == ("fail", "no sort entry")


def test_catch_all_sort_fails_for_a_disallowed_class(mod):
    c = sort_check(mod, catch_all_issue(mod, "### Catch-all sort \u2014 2026-11-14\nClass M5."))
    assert (c.status, c.detail) == ("fail", "class M5 is not allowed maintenance")


def test_catch_all_sort_fails_for_two_classes(mod):
    c = sort_check(mod, catch_all_issue(mod, "### Catch-all sort \u2014 2026-11-14\nM1 and M4."))
    assert (c.status, c.detail) == ("fail", "entry names more than one class")


def test_catch_all_sort_fails_for_no_class(mod):
    assert sort_check(mod, catch_all_issue(mod, "### Catch-all sort \u2014 2026-11-14\nFine.")).status == "fail"


def test_catch_all_sort_passes_for_a_valid_entry(mod):
    c = sort_check(mod, catch_all_issue(mod, "### Catch-all sort \u2014 2026-11-14\nM4 test fix."))
    assert c.status == "pass"


def test_catch_all_sort_latest_entry_wins(mod):
    old_bad = "### Catch-all sort \u2014 2026-11-13\nM5.\n\n### Catch-all sort \u2014 2026-11-14\nM4."
    assert sort_check(mod, catch_all_issue(mod, old_bad)).status == "pass"
    old_good = "### Catch-all sort \u2014 2026-11-13\nM4.\n\n### Catch-all sort \u2014 2026-11-14\nM5."
    assert sort_check(mod, catch_all_issue(mod, old_good)).status == "fail"


def test_catch_all_sort_entry_ends_at_the_next_heading(mod):
    text = "### Catch-all sort \u2014 2026-11-14\nM4.\n\n### Executor \u2014 2026-11-14\nM5 mentioned elsewhere."
    assert sort_check(mod, catch_all_issue(mod, text)).status == "pass"


def test_catch_all_sort_skips_other_features(mod):
    c = sort_check(mod, catch_all_issue(mod, "", feature=11))
    assert (c.status, c.detail) == ("skip", "no sort entry outside the catch-all")


def test_catch_all_sort_is_in_the_verdict_and_fails_the_exit_code(mod, monkeypatch, capsys):
    issue = catch_all_issue(mod, "### Catch-all sort \u2014 2026-11-14\nM5.")
    issue = mod.Issue(number=5, title=issue.title, body=issue.body, labels=("type:story", "prio:P2", "executor:x"), state="OPEN")
    monkeypatch.setattr(mod, "read_issue", lambda repo, n: issue)
    monkeypatch.setattr(mod, "read_repo_labels", lambda repo: {"executor:x"})
    monkeypatch.setattr(mod, "spec_exists", lambda repo, path, ref: True)
    monkeypatch.setattr(mod, "read_spec_current", lambda repo, path, commit: ("0" * 40, True))
    assert mod.main(["--issue", "5", "--repo", REPO]) == 1
    out = capsys.readouterr().out
    assert "catch_all_sort: fail" in out and "catch_all_sort" in out.splitlines()[0]


# --- Decided by a merged spec (#1166) and M11 (#842) --------------------------------
# Fixtures are quoted from specs/160-*/spec.md E8 and specs/530-standing-slask-epic/spec.md; the spec files change.

PINNED160 = "e71baaa5ae45fd4cd43f945ca2bcc60210662f33"
PINNED530 = "0ba1fe7af49f4dc5da005dd13ef49e6ad8508f77"
MAIN = "dd9ef49" + "0" * 33
P160 = "specs/160-autonomous-story-execution/spec.md"
P530 = "specs/530-standing-slask-epic/spec.md"
E8 = "- **E8:** After repeated failed sessions, the dispatcher starts no new session and sends the PO one Slack message that names the failed sessions, their stories and links to their runs. It starts again only after a PO action, and never on its own, also not when its saved state is lost. The PO can change how many failures stop it without a code change. A session stopped by a provider usage limit does not count as a failure."
ONE_OFF_TITLE = "A PO one-off for a finding whose content a merged spec decides (E2) — 2026-12-06"
ONE_OFF_DECISION = f"### {ONE_OFF_TITLE}\n\n**Chosen:**\n- A fourth sort outcome, **PO one-off**, for a catch-all finding that is not allowed maintenance and whose content a merged Epic spec already decides."
SUPERSEDING = "### Evidence for a finding already decided by a merged spec (E2) — 2026-12-31\n\n**Chosen:** This replaces the per-issue PO approval and linked reply requirement in “A PO one-off for a finding whose content a merged spec decides (E2) — 2026-12-06”."


def spec160(e8=E8):
    return f"# Spec\n\n## Acceptance Criteria\n\n{e8}\n- **E9:** other\n\n## Decisions\n\n### Other — 2026-01-01\n\nx\n"


def spec530(*entries):
    return "# Spec\n\n## Acceptance Criteria\n\n- **E2:** x\n\n## Decisions\n\n" + "\n\n".join(entries) + "\n"


class Readers:
    def __init__(self, texts=None, reachable=True, fail=None):
        self.texts, self._reachable, self.fail, self.calls = texts or {}, reachable, fail, []

    def main_commit(self, repo):
        self.calls.append("main_commit")
        if self.fail == "main_commit":
            raise RuntimeError("no main")
        return MAIN

    def spec_text(self, repo, path, ref):
        self.calls.append(f"spec_text {ref}")
        if self.fail == ("spec_text main" if ref == MAIN else "spec_text pinned"):
            raise RuntimeError("no text")
        return self.texts[(path, ref)]

    def reachable(self, repo, pinned, main):
        self.calls.append("reachable")
        if self.fail == "reachable":
            raise RuntimeError("no compare")
        return self._reachable


def readers160(main_text=None, **kw):
    return Readers({(P160, PINNED160): spec160(), (P160, MAIN): main_text or spec160()}, **kw)


def prov(provision="E8", path=P160, sha=PINNED160, repo=REPO):
    return f"Deciding provision: [`{path}`](https://github.com/{repo}/blob/{sha}/{path}) at `{sha}` → {provision}"


PART = "Part: no new session after repeated failures (#1145) — E8: E8 requires the stop and the PO action"


def spec_entry(*lines, date="2026-12-31"):
    return f"### Catch-all sort — {date}\nOutcome: Decided by a merged spec\n" + "\n".join(lines) + "\n"


def decided(mod, entry, readers):
    return mod.catch_all_sort_check(catch_all_issue(mod, entry), REPO, evidence_readers=readers)


def test_current_evidence_passes_with_no_comment_read(mod):
    readers = readers160()
    c = decided(mod, spec_entry(prov(), PART), readers)
    assert (c.status, c.detail) == ("pass", f"evidence current: {P160} E8; compared against main {MAIN}")
    assert "comment_reader" not in mod.catch_all_sort_check.__code__.co_varnames
    assert not any("comment" in call for call in readers.calls)


def test_run_checks_passes_the_readers_through(mod):
    issue = catch_all_issue(mod, spec_entry(prov(), PART))
    _, checks = mod.run_checks(issue, REPO, issue_reader=lambda r, n: mod.Issue(n, "t", "", (), "OPEN"), labels_reader=lambda r: set(),
                               spec_reader=lambda *a: True, spec_current_reader=lambda *a: ("0" * 40, True), test_reader=dict, list_reader=lambda r: [], evidence_readers=readers160())
    assert [c.status for c in checks if c.id == "catch_all_sort"] == ["pass"]


@pytest.mark.parametrize("case, entry, words", [
    ("no provision line", spec_entry(PART), ("missing", "Deciding provision")),
    ("no part line", spec_entry(prov()), ("missing", "Part:")),
    ("part with no reason", spec_entry(prov(), "Part: the stop — E8:"), ("missing", "no reason")),
    ("part naming no cited provision", spec_entry(prov(), "Part: the stop — E9: because"), ("missing", "names no cited provision")),
    ("link to another repository", spec_entry(prov(repo="Other/repo"), PART), ("missing", "Other/repo")),
    ("short commit", spec_entry(prov(sha="e71baaa"), PART), ("missing", "40 lowercase hex")),
    ("non-commit ref", spec_entry(prov(sha="main"), PART), ("missing", "40 lowercase hex")),
    ("path is not a spec", spec_entry(prov(path="docs/x.md"), PART), ("missing", "specs/<n>-<slug>/spec.md")),
])
def test_missing_evidence_fails(mod, case, entry, words):
    c = decided(mod, entry, readers160())
    assert c.status == "fail" and c.detail.startswith(words[0] + ":") and words[1] in c.detail, (case, c.detail)


def test_only_a_po_one_off_line_fails_as_missing_even_after_a_valid_entry_and_a_po_reply(mod):
    one_off = "### Catch-all sort — 2027-01-01\nPO one-off: https://github.com/" + REPO + "/issues/5#issuecomment-99\nDeciding spec: `" + P530 + "`\n"
    c = decided(mod, spec_entry(prov(), PART) + "\n" + one_off, readers160())
    assert c.status == "fail" and c.detail.startswith("missing:") and "Deciding provision" in c.detail
    # No comment reader exists, so a PO `Decision` reply on the issue cannot change the result.
    assert not hasattr(mod, "read_issue_comment")


def test_latest_entry_wins_over_an_earlier_evidence_entry(mod):
    text = spec_entry(PART, date="2026-12-30") + "\n" + spec_entry(prov(), PART)
    assert decided(mod, text, readers160()).status == "pass"
    text = spec_entry(prov(), PART, date="2026-12-30") + "\n### Catch-all sort — 2026-12-31\nM5.\n"
    assert decided(mod, text, readers160()).detail == "class M5 is not allowed maintenance"


@pytest.mark.parametrize("fail", ["main_commit", "spec_text pinned", "spec_text main", "reachable"])
def test_a_failing_reader_is_an_unreadable_fail(mod, fail):
    c = decided(mod, spec_entry(prov(), PART), readers160(fail=fail))
    assert c.status == "fail" and c.detail.startswith("unreadable:") and fail.split()[0] in c.detail


def test_a_failing_reader_never_exits_2_or_passes(mod, monkeypatch, capsys):
    issue = catch_all_issue(mod, spec_entry(prov(), PART))
    monkeypatch.setattr(mod, "read_issue", lambda repo, n: issue if n == 5 else mod.Issue(n, "t", "", (), "CLOSED"))
    monkeypatch.setattr(mod, "read_repo_labels", lambda repo: set())
    monkeypatch.setattr(mod, "spec_exists", lambda *a: True)
    monkeypatch.setattr(mod, "read_spec_current", lambda repo, path, commit: ("0" * 40, True))
    monkeypatch.setattr(mod, "_gh", lambda args, what: (_ for _ in ()).throw(mod.ReadError(f"{what}: HTTP 403")))
    assert mod.main(["--issue", "5", "--repo", REPO]) == 1
    assert "catch_all_sort: fail - unreadable: main_commit: main commit: HTTP 403" in capsys.readouterr().out


def test_a_commit_not_reachable_from_main_is_stale(mod):
    c = decided(mod, spec_entry(prov(), PART), readers160(reachable=False))
    assert c.status == "fail" and c.detail.startswith("stale:") and "not reachable from main" in c.detail


@pytest.mark.parametrize("main_text, word", [
    (spec160(e8="- **E7:** renumbered"), "absent at main"),
    (spec160(e8=E8.replace("one Slack message", "two Slack messages")), "text differs"),
])
def test_a_provision_absent_or_changed_on_main_is_stale(mod, main_text, word):
    c = decided(mod, spec_entry(prov(), PART), readers160(main_text=main_text))
    assert c.status == "fail" and c.detail.startswith("stale:") and word in c.detail


def test_a_superseded_decision_is_stale(mod):
    quoted = f'Decisions "{ONE_OFF_TITLE}"'
    readers = Readers({(P530, PINNED530): spec530(ONE_OFF_DECISION), (P530, MAIN): spec530(ONE_OFF_DECISION, SUPERSEDING)})
    c = decided(mod, spec_entry(prov(quoted, path=P530, sha=PINNED530), f"Part: the one-off — {quoted}: it decided it"), readers)
    assert c.status == "fail" and c.detail.startswith("stale:") and "superseded" in c.detail


def test_the_po_one_off_names_are_gone_from_the_script():
    text = (ROOT / "scripts/refine-check").read_text(encoding="utf-8")
    for name in ("one_off_check", "po_login", "read_issue_comment", "comment_reader", "DECISION_BLOCKER_PO_LOGIN"):
        assert name not in text, name


def fake_gh(mod, monkeypatch, payload):
    calls = []
    monkeypatch.setattr(mod, "_gh", lambda args, what: calls.append(args) or payload)
    return calls


def test_real_main_commit_reads_the_sha(mod, monkeypatch):
    # Shape of `gh api repos/<repo>/commits/main` (trimmed).
    calls = fake_gh(mod, monkeypatch, json.dumps({"sha": MAIN, "commit": {"message": "x"}, "parents": []}))
    assert mod.EvidenceReaders().main_commit(REPO) == MAIN
    assert calls == [["api", f"repos/{REPO}/commits/main"]]


@pytest.mark.parametrize("status, expected", [("ahead", True), ("identical", True), ("behind", False), ("diverged", False)])
def test_real_reachable_reads_the_compare_status(mod, monkeypatch, status, expected):
    # Shape of `gh api repos/<repo>/compare/<base>...<head>` (trimmed).
    payload = {"status": status, "ahead_by": 3, "behind_by": 0, "merge_base_commit": {"sha": PINNED160}, "commits": []}
    calls = fake_gh(mod, monkeypatch, json.dumps(payload))
    assert mod.EvidenceReaders().reachable(REPO, PINNED160, MAIN) is expected
    assert calls == [["api", f"repos/{REPO}/compare/{PINNED160}...{MAIN}"]]


def test_real_spec_text_is_read_spec_text(mod, monkeypatch):
    fake_gh(mod, monkeypatch, "# Spec\n")
    assert mod.EvidenceReaders().spec_text(REPO, P160, MAIN) == "# Spec\n"


@pytest.mark.parametrize("reader, payload", [
    ("main_commit", "not json"), ("main_commit", json.dumps([])), ("main_commit", json.dumps({"sha": "main"})),
    ("reachable", "not json"), ("reachable", json.dumps({"status": "weird"})),
])
def test_real_readers_raise_read_error_on_a_bad_payload(mod, monkeypatch, reader, payload):
    fake_gh(mod, monkeypatch, payload)
    args = (REPO,) if reader == "main_commit" else (REPO, PINNED160, MAIN)
    with pytest.raises(mod.ReadError):
        getattr(mod.EvidenceReaders(), reader)(*args)


@pytest.mark.parametrize("reader", ["main_commit", "spec_text", "reachable"])
def test_real_readers_raise_read_error_when_gh_fails(mod, monkeypatch, reader):
    def boom(args, what):
        raise mod.ReadError(f"{what}: HTTP 500")
    monkeypatch.setattr(mod, "_gh", boom)
    args = {"main_commit": (REPO,), "spec_text": (REPO, P160, MAIN), "reachable": (REPO, PINNED160, MAIN)}[reader]
    with pytest.raises(mod.ReadError):
        getattr(mod.EvidenceReaders(), reader)(*args)


def test_maintenance_m11_passes_and_m9_fails(mod):
    assert sort_check(mod, catch_all_issue(mod, "### Catch-all sort \u2014 2026-12-09\nM11 fix.")).status == "pass"
    assert sort_check(mod, catch_all_issue(mod, "### Catch-all sort \u2014 2026-12-09\nM9.")).status == "fail"


# --- workflow_classification (#791) --------------------------------------------------

SONNET = "executor:claude-code-sonnet"
FLOW, CP = "flow:orchestration", "cp:critical-path"


def class_run(mod, *, kind="story", triggers=(), executor=SONNET, classification):
    labels = (f"type:{kind}", "prio:P2", *triggers, executor)
    issue = make_issue(mod, labels=labels, title=f"{kind.capitalize()}: x", classification=classification)
    if kind != "story":
        header = issue.body.split("\n\n## ", 1)[0]
        typed = typed_issue(mod, kind, with_mapping=True)
        issue = with_body(mod, issue, header + "\n\n## " + typed.body.split("\n\n## ", 1)[1])
    return Env(mod, issue, repo_labels={executor}).run()


CASES = [
    ("orchestration only", ("yes", "no"), (FLOW,)),
    ("critical path only", ("no", "yes"), (CP,)),
    ("both positive", ("yes", "yes"), (FLOW, CP)),
]


@pytest.mark.parametrize("kind", ["story", "task", "bug"])
@pytest.mark.parametrize("case, classification, triggers", CASES)
def test_positive_classification_passes_on_opus_and_fails_on_sonnet(mod, kind, case, classification, triggers):
    opus = class_run(mod, kind=kind, triggers=triggers, executor=OPUS, classification=classification)
    assert failing(opus) == [], case
    assert opus["workflow_classification"].status == "pass"
    sonnet = class_run(mod, kind=kind, triggers=triggers, classification=classification)
    assert failing(sonnet) == ["orchestration_executor"], case
    assert sonnet["workflow_classification"].status == "pass"


@pytest.mark.parametrize("kind", ["story", "task", "bug"])
def test_both_negative_classification_permits_sonnet(mod, kind):
    checks = class_run(mod, kind=kind, classification=("no", "no"))
    assert failing(checks) == []
    assert checks["workflow_classification"].detail == "workflow orchestration no, critical path no; labels agree"


@pytest.mark.parametrize("kind", ["story", "task", "bug"])
def test_missing_classification_fails_for_executable_types(mod, kind):
    checks = class_run(mod, kind=kind, classification=None)
    assert failing(checks) == ["workflow_classification"]
    detail = checks["workflow_classification"].detail
    assert "no 'Workflow orchestration:" in detail and "no 'Critical path:" in detail


def test_one_missing_key_fails_naming_it(mod):
    checks = class_run(mod, classification=classification_lines()[:1])
    assert failing(checks) == ["workflow_classification"]
    assert "no 'Critical path:" in checks["workflow_classification"].detail
    assert "Workflow orchestration" not in checks["workflow_classification"].detail


@pytest.mark.parametrize("line, detail", [
    ("Critical path: maybe — unclear", "value 'maybe' is not yes or no"),
    ("Critical path: — a reason", "value '<empty>' is not yes or no"),
    ("Critical path:", "value '<empty>' is not yes or no"),
    ("Critical path: no", "'Critical path: no' has no reason"),
    ("Critical path: no —   ", "'Critical path: no' has no reason"),
    ("Critical path: no because it changes no gate", "'Critical path: no' has no reason"),
])
def test_malformed_classification_fails(mod, line, detail):
    checks = class_run(mod, classification=classification_lines()[:1] + [line])
    assert failing(checks) == ["workflow_classification"]
    assert detail in checks["workflow_classification"].detail


@pytest.mark.parametrize("line", [
    "Critical path: NO — changes no gate",
    "critical path: No - changes no gate",
    "Critical path: no—changes no gate",
])
def test_case_and_hyphen_forms_pass(mod, line):
    assert failing(class_run(mod, classification=classification_lines()[:1] + [line])) == []


@pytest.mark.parametrize("second", ["no", "yes"])
def test_duplicate_key_fails_even_with_the_same_value(mod, second):
    lines = classification_lines() + [f"Critical path: {second} — again"]
    checks = class_run(mod, classification=lines)
    assert failing(checks) == ["workflow_classification"]
    assert "'Critical path:' appears 2 times" in checks["workflow_classification"].detail


@pytest.mark.parametrize("classification, triggers, detail", [
    (("yes", "no"), (), "'Workflow orchestration: yes' without the flow:orchestration label"),
    (("no", "yes"), (), "'Critical path: yes' without the cp:critical-path label"),
    (("no", "no"), (FLOW,), "'Workflow orchestration: no' with the flow:orchestration label"),
    (("no", "no"), (CP,), "'Critical path: no' with the cp:critical-path label"),
])
def test_body_label_disagreement_fails_in_each_direction(mod, classification, triggers, detail):
    checks = class_run(mod, triggers=triggers, executor=OPUS, classification=classification)
    assert "workflow_classification" in failing(checks)
    assert detail in checks["workflow_classification"].detail


def test_issue_707_positive_declaration_missing_trigger_on_sonnet_fails(mod):
    """#707: 'Critical path: yes', no trigger label, Sonnet — the executor rule skips, this check fails."""
    checks = class_run(mod, classification=("no", "yes"))
    assert checks["orchestration_executor"].status == "skip"
    assert failing(checks) == ["workflow_classification"]


def test_issue_628_missing_classification_label_with_opus_fails(mod):
    """#628: 'Critical path: yes' without the label is caught even when the executor is Opus."""
    checks = class_run(mod, executor=OPUS, classification=("no", "yes"))
    assert failing(checks) == ["workflow_classification"]


def test_only_header_lines_count(mod):
    """A classification quoted under a heading is neither a declaration nor a duplicate."""
    issue = make_issue(mod, decision="Critical path: yes — quoted in a decision")
    assert failing(Env(mod, issue).run()) == []
    bare = make_issue(mod, classification=None, decision="Workflow orchestration: no — x\nCritical path: no — x")
    assert failing(Env(mod, bare).run()) == ["workflow_classification"]


@pytest.mark.parametrize("kind", ["epic", "feature"])
def test_classification_skips_for_epic_and_feature(mod, kind):
    issue = make_issue(mod, labels=(f"type:{kind}", "prio:P2", FLOW), title=f"{kind.capitalize()}: x", classification=None)
    check = Env(mod, issue).run()["workflow_classification"]
    assert (check.status, check.detail) == ("skip", "not applicable to this issue type")


def test_classification_failure_reaches_exit_code_text_and_json(mod, monkeypatch, capsys):
    issue = make_issue(mod, classification=("no", "yes"))
    patch_reads(mod, monkeypatch, issue)
    assert mod.main(["--issue", "5", "--repo", REPO]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "Refine check: #5 fail (1 of 13): workflow_classification"
    assert any(line.startswith("workflow_classification: fail - ") for line in lines)
    patch_reads(mod, monkeypatch, issue)
    assert mod.main(["--issue", "5", "--repo", REPO, "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert {c["id"]: c["status"] for c in data["checks"]}["workflow_classification"] == "fail"


@pytest.mark.parametrize("kind", ["story", "task", "bug"])
@pytest.mark.parametrize(("section", "statement"), [
    ("Scope", "- The COUNTED DISPATCHER SHELL FILES DO NOT GROW."),
    ("Definition of Done", "1. [x] shell lines REMOVED: remove the old branch in Scripts/Dispatcher-Invoke.sh."),
])
def test_shell_size_gate_accepts_a_plan(mod, kind, section, statement):
    text = f"## Files affected\n\n- `scripts/dispatcher-invoke.sh`\n\n## {section}\n\n{statement}"
    issue = mod.Issue(5, f"{kind}: x", text, (f"type:{kind}", "executor:claude-code-sonnet"), "OPEN")
    assert Env(mod, issue).run()["shell_size_gate"].status == "pass"


@pytest.mark.parametrize(("extra", "files", "kind", "status"), [
    ("## Technical Notes\ncounted dispatcher shell files do not grow", ("scripts/dispatcher-invoke.sh",), "story", "fail"),
    ("## Scope\n- Shell lines removed: delete stale rule in scripts/dispatcher-poll.sh", ("scripts/dispatcher-invoke.sh",), "story", "fail"),
    ("## Scope\n- Shell lines removed: delete stale rule in scripts/lib/unsourced.sh", ("scripts/dispatcher-invoke.sh", "scripts/lib/unsourced.sh"), "story", "fail"),
    ("## Scope\nShell lines removed: delete old rule in other/scripts/dispatcher-invoke.sh", ("scripts/dispatcher-invoke.sh",), "story", "fail"),
    ("## Scope\nShell lines removed: delete old rule in scripts/dispatcher-invoke.sh.bak", ("scripts/dispatcher-invoke.sh",), "story", "fail"),
    ("## Scope\nShell lines removed: `scripts/dispatcher-invoke.sh`", ("scripts/dispatcher-invoke.sh",), "story", "fail"),
    ("", ("scripts/dispatcher-invoke.sh", "scripts/*.sh"), "story", "skip"),
    ("", ("scripts/lib/unsourced.sh",), "story", "skip"),
    ("", ("scripts/dispatcher-invoke.sh",), "epic", "skip"),
    ("", ("scripts/dispatcher-invoke.sh",), "feature", "skip"),
])
def test_shell_size_gate_requires_a_plan_for_a_listed_counted_file(mod, extra, files, kind, status):
    text = "## Files affected\n\n" + "\n".join(f"- `{path}`" for path in files) + "\n\n" + extra
    issue = mod.Issue(5, f"{kind}: x", text, (f"type:{kind}", "executor:claude-code-sonnet"), "OPEN")
    checks = Env(mod, issue).run()
    assert checks["shell_size_gate"].status == status


@pytest.mark.parametrize("as_json", [False, True])
def test_shell_size_gate_failure_reaches_cli_output(mod, monkeypatch, capsys, as_json):
    path = "scripts/dispatcher-invoke.sh"
    patch_reads(mod, monkeypatch, make_issue(mod, files=(path,)))
    args = ["--issue", "5", "--repo", REPO] + (["--json"] if as_json else [])
    assert mod.main(args) == 1
    output = capsys.readouterr().out
    if as_json:
        result = json.loads(output)
        assert result["exit_code"] == 1
        check = next(check for check in result["checks"] if check["id"] == "shell_size_gate")
        assert check["status"] == "fail"
        detail = check["detail"]
    else:
        detail = next(line for line in output.splitlines() if line.startswith("shell_size_gate: fail - "))
    assert path in detail
    assert "counted dispatcher shell files do not grow" in detail
    assert "Shell lines removed:" in detail


def test_shell_size_gate_and_ci_discover_a_new_transitive_library(mod, monkeypatch, tmp_path):
    from headless_pr_workflow.dispatcher import shell_size
    from tests import test_dispatcher_shell_size as ci

    assert ci.counted_files is shell_size.counted_files

    scripts = tmp_path / "scripts"
    lib = scripts / "lib"
    lib.mkdir(parents=True)
    (scripts / "dispatcher-poll.sh").write_text('source "$SCRIPT_DIR/lib/direct.sh"\n', encoding="utf-8")
    direct = lib / "direct.sh"
    direct.write_text("", encoding="utf-8")
    (lib / "new.sh").write_text("echo x\n" * 503, encoding="utf-8")
    monkeypatch.setattr(mod, "DISPATCHER_SCRIPTS", scripts)

    def check(path):
        return Env(mod, make_issue(mod, files=(path,))).run()["shell_size_gate"].status

    assert check("scripts/dispatcher-poll.sh") == "fail"
    assert check("scripts/lib/direct.sh") == "fail"
    assert check("scripts/lib/new.sh") == "skip"
    assert ci.size_violations(scripts) == []

    direct.write_text('. "${SCRIPT_DIR}/lib/new.sh"\n', encoding="utf-8")
    assert check("scripts/lib/new.sh") == "fail"
    assert ci.size_violations(scripts) == [
        "scripts/lib/new.sh has 503 lines, above the limit of 502 for a counted shell file other than dispatcher-invoke.sh"
    ]


@pytest.mark.parametrize("path", [
    ".claude/commands/refine-story.md",
    ".claude/commands/refine-task.md",
    ".claude/commands/refine-bug.md",
    "docs/REFINEMENT-PIPELINE.md",
])
def test_refinement_docs_state_both_shell_size_gate_forms(path):
    text = (ROOT / path).read_text(encoding="utf-8")
    for term in ("shell_size_gate", "counted dispatcher shell files do not grow", "Shell lines removed:"):
        assert term in text


def test_shell_size_gate_loads_the_shared_discovery_module(mod, monkeypatch, tmp_path):
    module = tmp_path / "shell_size.py"
    module.write_text(
        'def counted_files(scripts):\n    return [scripts / "lib" / "from-shared-rule.sh"]\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(mod, "SHELL_SIZE_MODULE", module)
    issue = make_issue(mod, files=("scripts/lib/from-shared-rule.sh",))
    assert Env(mod, issue).run()["shell_size_gate"].status == "fail"


def test_shell_size_gate_unreadable_module_exits_2(mod, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(mod, "SHELL_SIZE_MODULE", tmp_path / "missing.py")
    patch_reads(mod, monkeypatch, make_issue(mod, files=("scripts/dispatcher-invoke.sh",)))
    assert mod.main(["--issue", "5", "--repo", REPO]) == 2
    assert "dispatcher shell files:" in capsys.readouterr().out


# --- catch_all_sort: a Moved issue outside the catch-all Feature (#1022) ----------------

SPEC_PATH_1022 = "specs/530-standing-slask-epic/spec.md"
SPEC_TEXT = "# Spec\n\n## Scope\n\n### Decisions\n\nbody\n"


def moved_issue(mod, entry, feature=911):
    text = body().replace("Feature group: #11 Feature", f"Feature group: #{feature} Feature")
    text = text.replace("Spec:", "Spec:", 1)
    text += "\n## Decisions\n\n" + entry + "\n"
    return mod.Issue(number=5, title="Story: x", body=text, labels=("type:story",), state="OPEN")


def feature_issue(mod, criteria):
    items = "".join(f"- **F{k}** (serves E1) - text\n" for k in criteria)
    return mod.Issue(number=911, title="Feature: x", body="## Success Criteria\n\n" + items, labels=("type:feature",), state="OPEN")


def moved(mod, entry, criteria=(), spec_text=SPEC_TEXT, feature_reader=None):
    issue = moved_issue(mod, entry)
    record = mod.SPEC_LINE.search(issue.body)
    assert record, "fixture body needs a Spec: record"

    def read_feature(repo, number):
        if feature_reader:
            return feature_reader(repo, number)
        return feature_issue(mod, criteria)

    def read_text(repo, path, ref):
        if isinstance(spec_text, Exception):
            raise spec_text
        return spec_text

    return mod.catch_all_sort_check(issue, REPO, issue_reader=read_feature, spec_text_reader=read_text), record.group(1)


def sort_entry(*lines):
    return "### Catch-all sort — 2026-12-23\n" + "\n".join(lines) + "\n"


def cover(path, section="Scope"):
    return f"Covering spec section: `{path}` → {section}"


def test_moved_unrefined_target_passes_with_a_valid_section_line(mod):
    path = mod.SPEC_LINE.search(moved_issue(mod, "").body).group(1)
    c, _ = moved(mod, sort_entry("Moved to #911.", cover(path, "Decisions → \"x\"")))
    assert c.status == "pass" and "covering spec section Decisions" in c.detail


def test_moved_unrefined_target_fails_without_the_section_line(mod):
    c, _ = moved(mod, sort_entry("Moved to #911."))
    assert c.status == "fail" and "has no criteria" in c.detail


def test_moved_unrefined_target_fails_for_an_entry_that_names_only_a_criterion(mod):
    c, _ = moved(mod, sort_entry("Moved to #911 (F1.1)."))
    assert c.status == "fail"


def test_moved_fails_for_a_wrong_spec_path(mod):
    c, _ = moved(mod, sort_entry(cover("specs/999-other/spec.md")))
    assert c.status == "fail" and "not the recorded" in c.detail


def test_moved_fails_for_a_heading_the_spec_lacks(mod):
    path = mod.SPEC_LINE.search(moved_issue(mod, "").body).group(1)
    c, _ = moved(mod, sort_entry(cover(path, "Nowhere")))
    assert c.status == "fail" and "is not a ## or ###" in c.detail


def test_moved_target_with_criteria_passes_with_a_criterion_or_a_section(mod):
    path = mod.SPEC_LINE.search(moved_issue(mod, "").body).group(1)
    assert moved(mod, sort_entry("Moved (F1.2)."), criteria=("1.1", "1.2"))[0].status == "pass"
    assert moved(mod, sort_entry(cover(path)), criteria=("1.1",))[0].status == "pass"


def test_moved_target_with_criteria_fails_with_neither(mod):
    for entry in (sort_entry("Moved."), sort_entry("Moved (F1.9).")):
        c, _ = moved(mod, entry, criteria=("1.1", "1.2"))
        assert c.status == "fail" and "names none of them" in c.detail


def test_moved_fails_when_the_feature_or_spec_cannot_be_read(mod):
    def broken(repo, number):
        raise mod.ReadError("boom")
    path = mod.SPEC_LINE.search(moved_issue(mod, "").body).group(1)
    c, _ = moved(mod, sort_entry(cover(path)), feature_reader=broken)
    assert c.status == "fail" and "could not be read" in c.detail
    c, _ = moved(mod, sort_entry(cover(path)), spec_text=mod.ReadError("gone"))
    assert c.status == "fail" and "could not be read" in c.detail


def test_moved_without_an_entry_still_skips_and_the_latest_entry_wins(mod):
    path = mod.SPEC_LINE.search(moved_issue(mod, "").body).group(1)
    c, _ = moved(mod, "Some text.")
    assert c.status == "skip"
    entries = sort_entry(cover(path)) + sort_entry("Moved to #911.")
    assert moved(mod, entries)[0].status == "fail"
