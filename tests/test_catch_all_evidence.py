"""Evidence rule of the catch-all sort (#1165, Epic #530 E2): parse, pass, missing, unreadable and stale cases.

Fixtures are real text quoted from `specs/160-*/spec.md` E8 and `specs/530-standing-slask-epic/spec.md`, stored as strings
because the spec files change. Readers are fakes; no test opens a file of the specs or the network.
"""

from __future__ import annotations

import ast
import runpy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MODULE = ROOT / "src/headless_pr_workflow/catch_all_evidence.py"
evaluate = runpy.run_path(str(MODULE))["evaluate"]

REPO = "LauraMardones/headless-pr-workflow"
PINNED160 = "e71baaa5ae45fd4cd43f945ca2bcc60210662f33"
PINNED530 = "0ba1fe7af49f4dc5da005dd13ef49e6ad8508f77"
MAIN = "59ba7e9" + "0" * 33
P160 = "specs/160-autonomous-story-execution/spec.md"
P530 = "specs/530-standing-slask-epic/spec.md"

E8 = "- **E8:** After repeated failed sessions, the dispatcher starts no new session and sends the PO one Slack message that names the failed sessions, their stories and links to their runs. It starts again only after a PO action, and never on its own, also not when its saved state is lost. The PO can change how many failures stop it without a code change. A session stopped by a provider usage limit does not count as a failure.\n  - **Verified by:** provoked failed sessions up to the threshold, after which the next poll starts no session and the PO receives exactly one message with the sessions, stories and run links; a further poll with the dispatcher's saved state removed still starts no session; the PO's action, after which the next poll starts a session; and changing the threshold without a code change and seeing the new value take effect."
E9_NEXT = "- **E9:** When the PO has merged a PR that changes decision documents, its story reaches `Done` and is cleaned up with no further blocker and no further PO action.\n  - **Verified by:** a story whose PR changes a decision document and is merged by the PO in GitHub; its issue and PR timelines show no blocker and no PO comment or `/unblock` between the PO's merge and the deletion of its branch."
E2 = "- **E2:** Apart from allowed maintenance (M1–M11), a finding can be refined under #538 without a PO reply only when the entire outcome follows from a current merged spec. The PO can trace every part to its authority on the issue. Uncertain cases wait for the PO.\n  - **Verified by:** At the delivering Feature's closure, show an allowed maintenance case and a case like #1107 or #1145 traced to #160 E8 with a pinned link and reasons. Show that a partial match, an unmerged change (as before #1114 merged for #1115) and a decision superseded before refinement cannot proceed on that basis. Show passing tests for `catch_all_sort` accepting current, complete evidence without a reply and refusing missing, unreadable or stale evidence."
ONE_OFF = '### A PO one-off for a finding whose content a merged spec decides (E2) — 2026-12-06\n\nScope change. It answers the second decision blocker on #787 with option a (the PO\'s reply `Decision a`, 2026-12-06). Earlier the same day, the PO\'s first `Decision a` on #787 approved it as a one-off under the catch-all Feature. This entry also records the PO\'s choices in this session: how wide the outcome is, how its criteria trace, and how the check confirms the approval. It adds a fourth outcome to the sort. "Allowed maintenance and where the line goes — 2026-11-13", M1–M11 and the general line are unchanged. No earlier decision is reversed.\n\nProblem (#787): spec #518 decides the content of an ADR-012 amendment (its decisions A–D). It says that the amendment\'s own PO-merged PR is tracked in #787, but it gives the amendment no Feature criterion. So #787 is a catch-all issue. M9 keeps an ADR change out of allowed maintenance, so the sort can only end in a decision blocker. `scripts/refine-check` fails `catch_all_sort` for anything but an allowed class. The PO approved #787, but no rule lets its refinement record that approval and pass.\n\n**Chosen:**\n- A fourth sort outcome, **PO one-off**, for a catch-all finding that is not allowed maintenance and whose content a merged Epic spec already decides. The PO approves each one with a `Decision` reply on the issue. The finding is then refined under the catch-all Feature, with no spec change.\n- The sort entry names the merged spec and the decisions that decide the content, and links the PO\'s reply.\n- `scripts/refine-check` reads the linked comment. It passes `catch_all_sort` only when the comment is on the same issue, the PO\'s account wrote it, and it starts with `Decision`. When the comment cannot be read, the check fails.\n- E2 names the one-off. The one-off\'s criteria serve an F1 criterion of the catch-all Feature, and that criterion serves E2 (ADR-009 item 3), so no ADR changes. The catch-all Feature #538 is re-refined.\n- M9 stays as written: an ADR or a spec never changes as allowed maintenance. A one-off that changes an ADR or an Epic spec is a PO merge and carries the E7 record.\n\n**Rejected:**\n- A one-off for any finding the PO approves — new behaviour would enter through a reply on a blocker, not through a spec PR (ADR-008 item 5, ADR-009 item 5).\n- An exception for #787 alone — the next decision document that a merged spec decides would need another scope change of this spec.\n- The one-off\'s criteria trace to the deciding spec\'s decisions, with an ADR-009 amendment — it needs a separate ADR PR, and #787 would wait for it too.\n- The check passes on a link in the sort entry alone — a session could write the entry without a real reply from the PO.\n- Move the ADR-012 amendment to a Feature criterion of Epic #518 (option b in both blockers on #787) — it needs a spec PR for #518 and makes the refinement of #522 and #524 stale (ADR-009 item 7).\n- A maintenance class for an ADR change that a merged spec names (#787\'s first blocker, option c) — it relaxes M9 for every Epic, with no PO approval per issue.'
SUPERSEDING = '### Evidence for a finding already decided by a merged spec (E2) — 2026-12-31\n\n**Chosen:** This replaces the per-issue PO approval and linked reply requirement in “A PO one-off for a finding whose content a merged spec decides (E2) — 2026-12-06”. For any issue type the Tech Lead must show on the issue why the whole finding follows from a current merged criterion or decision. Pin the spec version, name the exact provision and justify each part. Recheck before refinement. If any part remains uncertain, the PO decides. The #538 → E2 trace, maintenance boundary and E7 still apply.\n\n**Rejected:** Requiring a separate reply for settled work repeats the product decision. Limiting evidence to Decisions would exclude explicit criteria such as E8. Limiting this to bugs would exclude tasks such as #1115 after #1114 merged.'


def spec160(e8: str = E8) -> str:
    return f"# Spec\n\n## Acceptance Criteria\n\n{e8}\n{E9_NEXT}\n\n## Decisions\n\n### Other — 2026-01-01\n\nx\n"


def spec530(*, e2: str = E2, entries: tuple[str, ...] = (ONE_OFF,)) -> str:
    return f"# Spec\n\n## Acceptance Criteria\n\n{e2}\n- **E3:** other\n\n## Decisions\n\n" + "\n\n".join(entries) + "\n\n## Checked Against\n\n### x\n"


class Readers:
    def __init__(self, texts=None, main=MAIN, reachable=True, fail=None):
        self.texts, self._main, self._reachable, self.fail, self.calls = texts or {}, main, reachable, fail, []

    def main_commit(self, repo):
        self.calls.append("main_commit")
        if self.fail == "main_commit":
            raise RuntimeError("no main")
        return self._main

    def spec_text(self, repo, path, ref):
        self.calls.append(f"spec_text {ref}")
        if self.fail == f"spec_text {'main' if ref == self._main else 'pinned'}":
            raise RuntimeError("no text")
        return self.texts[(path, ref)]

    def reachable(self, repo, pinned, main):
        self.calls.append("reachable")
        if self.fail == "reachable":
            raise RuntimeError("no compare")
        return self._reachable


def link(path=P160, sha=PINNED160, repo=REPO, at=None):
    return f"https://github.com/{repo}/blob/{sha}/{path}", at or sha


def prov_line(provision, path=P160, sha=PINNED160, repo=REPO, at=None, url_path=None):
    url, at = link(url_path or path, sha, repo, at)
    return f"Deciding provision: [`{path}`]({url}) at `{at}` → {provision}"


PART = "Part: the stop after failed sessions — E8: E8 names the stop and the PO action"
ENTRY = "### Catch-all sort — 2026-12-31\n\nOutcome: Decided by a merged spec\n" + prov_line("E8") + "\n" + PART + "\n"


def readers160(**kw):
    return Readers({(P160, PINNED160): spec160(), (P160, MAIN): spec160()}, **kw)


def ok(status_detail, word):
    status, detail = status_detail
    assert status == "fail" and word in detail, detail
    return detail


def test_current_evidence_passes_and_names_provision_and_main():
    readers = readers160()
    status, detail = evaluate(ENTRY, REPO, readers)
    assert status == "pass"
    assert P160 in detail and "E8" in detail and MAIN in detail


def test_several_provisions_and_a_title_with_colon_and_dash_parse():
    title = "A PO one-off for a finding whose content a merged spec decides (E2) — 2026-12-06"
    quoted = f'Decisions "{title}"'
    entry = (
        "### Catch-all sort — 2026-12-31\n"
        + prov_line("E8") + "\n"
        + prov_line(quoted, path=P530, sha=PINNED530) + "\n"
        + PART + "\n"
        + f"Part: the one-off — {quoted}: it is the decision: a one-off — with a reason\n"
    )
    readers = Readers({
        (P160, PINNED160): spec160(), (P160, MAIN): spec160(),
        (P530, PINNED530): spec530(), (P530, MAIN): spec530(),
    })
    status, detail = evaluate(entry, REPO, readers)
    assert status == "pass", detail
    assert "E8" in detail and quoted in detail and MAIN in detail


def entry_with(*lines):
    return "### Catch-all sort — 2026-12-31\n" + "\n".join(lines) + "\n"


@pytest.mark.parametrize("case, entry, word", [
    ("no provision line", entry_with(PART), "Deciding provision"),
    ("no part line", entry_with(prov_line("E8")), "Part:"),
    ("part with no reason", entry_with(prov_line("E8"), "Part: the stop — E8:"), "no reason"),
    ("part with no colon", entry_with(prov_line("E8"), "Part: the stop — E8"), "no reason"),
    ("part naming no cited provision", entry_with(prov_line("E8"), "Part: the stop — E9: because"), "names no cited provision"),
    ("other repository", entry_with(prov_line("E8", repo="Other/repo"), PART), "Other/repo"),
    ("short commit", entry_with(prov_line("E8", sha="e71baaa"), PART), "40 lowercase hex"),
    ("non-commit ref", entry_with(prov_line("E8", sha="main"), PART), "40 lowercase hex"),
    ("upper case commit", entry_with(prov_line("E8", sha=PINNED160.upper()), PART), "40 lowercase hex"),
    ("at commit differs", entry_with(prov_line("E8", at=PINNED530), PART), "differs"),
    ("path is not a spec", entry_with(prov_line("E8", path="docs/x.md"), PART), "specs/<n>-<slug>/spec.md"),
    ("link path differs from shown path", entry_with(prov_line("E8", url_path=P530), PART), "specs/<n>-<slug>/spec.md"),
    ("only a PO one-off line", entry_with("PO one-off: [reply](https://github.com/x/y/issues/1#issuecomment-1)"), "Deciding provision"),
])
def test_missing_evidence_fails_and_reads_nothing(case, entry, word):
    readers = readers160()
    ok(evaluate(entry, REPO, readers), "missing")
    status, detail = evaluate(entry, REPO, readers)
    assert word in detail, detail
    assert readers.calls == []


@pytest.mark.parametrize("failing, word", [
    ("main_commit", "main_commit"),
    ("spec_text pinned", "spec_text"),
    ("spec_text main", "spec_text"),
    ("reachable", "reachable"),
])
def test_a_reader_that_raises_is_an_unreadable_fail(failing, word):
    status, detail = evaluate(ENTRY, REPO, readers160(fail=failing))
    assert status == "fail" and detail.startswith("unreadable") and word in detail, detail


def test_unreachable_pinned_commit_is_stale():
    detail = ok(evaluate(ENTRY, REPO, readers160(reachable=False)), "stale")
    assert "E8" in detail and "not reachable" in detail


def test_provision_absent_at_main_is_stale():
    readers = Readers({(P160, PINNED160): spec160(), (P160, MAIN): spec160(e8="- **E7:** gone")})
    detail = ok(evaluate(ENTRY, REPO, readers), "stale")
    assert "absent at main" in detail and "E8" in detail


def test_provision_absent_at_pinned_commit_is_stale():
    readers = Readers({(P160, PINNED160): spec160(e8="- **E7:** gone"), (P160, MAIN): spec160()})
    detail = ok(evaluate(ENTRY, REPO, readers), "stale")
    assert "absent at the pinned commit" in detail


def test_changed_text_at_main_is_stale():
    entry = entry_with(prov_line("E2", path=P530, sha=PINNED530), "Part: the rule — E2: it is E2")
    changed = E2.replace("a current merged spec", "a merged spec or a PO reply")
    assert changed != E2
    readers = Readers({(P530, PINNED530): spec530(), (P530, MAIN): spec530(e2=changed)})
    detail = ok(evaluate(entry, REPO, readers), "stale")
    assert "differs" in detail and "E2" in detail


def test_trailing_whitespace_and_other_provisions_do_not_make_text_stale():
    padded = E2.replace("\n", "   \n") + "   "
    entry = entry_with(prov_line("E2", path=P530, sha=PINNED530), "Part: the rule — E2: it is E2")
    readers = Readers({(P530, PINNED530): spec530(), (P530, MAIN): spec530(e2=padded).replace("other", "changed")})
    assert evaluate(entry, REPO, readers)[0] == "pass"


TITLE = "A PO one-off for a finding whose content a merged spec decides (E2) — 2026-12-06"
DECISION_ENTRY = entry_with(
    prov_line(f'Decisions "{TITLE}"', path=P530, sha=PINNED530),
    f'Part: the one-off — Decisions "{TITLE}": it decides the content',
)


def test_decision_replaced_by_a_later_entry_is_stale():
    assert "replaces" in SUPERSEDING and TITLE in SUPERSEDING
    readers = Readers({
        (P530, PINNED530): spec530(),
        (P530, MAIN): spec530(entries=(SUPERSEDING, ONE_OFF)),
    })
    detail = ok(evaluate(DECISION_ENTRY, REPO, readers), "stale")
    assert "Evidence for a finding already decided by a merged spec (E2)" in detail and TITLE in detail


def test_decision_that_is_only_quoted_is_not_stale():
    quoting = f"### Mentions it — 2026-12-31\n\nThe entry “{TITLE}” is read here and stays as it is.\n"
    readers = Readers({(P530, PINNED530): spec530(), (P530, MAIN): spec530(entries=(quoting, ONE_OFF))})
    assert evaluate(DECISION_ENTRY, REPO, readers)[0] == "pass"


def test_every_failure_is_named():
    entry = entry_with(prov_line("E8"), prov_line("E2", path=P530, sha=PINNED530), PART, "Part: rule — E2: reason")
    readers = Readers({
        (P160, PINNED160): spec160(), (P160, MAIN): spec160(e8="- **E7:** gone"),
        (P530, PINNED530): spec530(), (P530, MAIN): spec530(e2="- **E1:** gone"),
    })
    _, detail = evaluate(entry, REPO, readers)
    assert detail.count("absent at main") == 2 and "E8" in detail and "E2" in detail


def test_module_imports_only_the_standard_library():
    tree = ast.parse(MODULE.read_text())
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            names.add((node.module or "").split(".")[0])
    assert names <= set(sys.stdlib_module_names), names
    text = MODULE.read_text()
    assert "open(" not in text and "subprocess" not in text
