"""Facts reader: the files-affected parser, the Epic's own refinement and parity with refine-check.

Split from tests/test_dispatcher_facts_block.py (issue #945); the fake gateway, fixtures and
body helpers stay defined there and are imported by name.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import sys

import pytest

from headless_pr_workflow.dispatcher.facts import (
    SPEC_LINE,
    files_affected,
    hard_dependencies,
    parse_sections,
    unnumbered_dependencies,
)
from tests.test_dispatcher_facts_block import (  # noqa: F401  (gw and _po are fixtures)
    BLOCKER,
    ROOT,
    UNNUMBERED,
    _po,
    facts_of,
    gw,
    run,
    story,
    story_body,
    summary,
)

# ── files affected and the Epic's own refinement (issue #473, AC 13) ─────────


def test_files_affected_for_features_and_stories(gw, capsys):
    body = story_body() + "\n## Files affected\n\n- `src/a.py`\n- tests/b.py (new)\n  - `docs/c.md` (update)\n\n## Notes\n- x\n"
    story(gw, 30, body=body)
    story(gw, 31)
    gw.add_issue(20, ["type:feature"], story_body().replace("Feature group:", "X:") + "\n## Files affected\n\nnone\n")
    _, out, _ = run(capsys, gw)
    assert facts_of(out, 30)["files_affected"] == ["src/a.py", "tests/b.py", "docs/c.md"]
    assert facts_of(out, 31)["files_affected"] is None  # no section
    assert facts_of(out, 20)["files_affected"] == []  # a section with no items


def test_epic_refinement_and_decision_blocker(gw, capsys):
    gw.add_issue(11, ["type:epic"], "")
    gw.add_issue(12, ["type:epic"], "")
    gw.comment(10, summary("fail: spec_record", command="refine-epic"))
    gw.comment(10, BLOCKER)
    gw.comment(11, summary())
    gw.comment(11, BLOCKER, login="stranger")
    gw.comment(12, BLOCKER)
    gw.comment(12, "/unblock")
    _, out, _ = run(capsys, gw)
    epics = {e["number"]: e for e in out["epics"]}
    assert epics[10]["refinement"]["refine_check"] == "fail" and epics[10]["decision_blocker"]["state"] == "open"
    assert epics[11]["refinement"]["refine_check"] == "pass" and epics[11]["decision_blocker"]["state"] == "none"
    assert epics[12]["refinement"]["refine_check"] == "none" and epics[12]["decision_blocker"]["state"] == "unblocked"


def test_epic_comments_unreadable(gw, capsys):
    gw.fail.add("comments 10")
    rc, out, err = run(capsys, gw)
    epic = out["epics"][0]
    assert rc == 0 and epic["refinement"] is None and epic["decision_blocker"] is None
    assert epic["record"]["state"] == "current" and "[FACTS] epic #10 unreadable: read comments on #10" in err


FILES_BODIES = [
    "## Files affected\n\n- `a.py`\n- b.py (new, see #3)\n  - c/d.md\n* e.py\n-f.py\n- `g.py` (x) (y)\n- \n## Next\n- h.py\n",
    "## Files affected (estimate)\n- a.py\n### Sub\n- b.py\n",
    "## Goal\n- a.py\n",
    "## Files affected\n",
    "\r\n".join(["## Files affected", "", "- `a.py`  ", "- b.py\t(note)", "## End"]),
    "```\n## Files affected\n- a.py\n```\n- b.py\n",
]


@pytest.mark.parametrize("body", FILES_BODIES)
def test_files_affected_is_the_list_the_new_work_pre_flight_reads(body):
    """The one parser (issue #557): ``hpw dispatcher admission start`` reports the facts' own list."""
    from headless_pr_workflow.dispatcher.admission import check_start

    assert check_start(body, [], 1)["target_files"] == files_affected(body)


# ── parity with scripts/refine-check ──────────────────────────────────────────


@pytest.fixture(scope="module")
def refine_check():
    path = ROOT / "scripts" / "refine-check"
    loader = importlib.machinery.SourceFileLoader("refine_check_for_facts", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[loader.name] = module
    loader.exec_module(module)
    return module


BODIES = [
    story_body(),
    story_body(hard="- #40\n- #41 (note)\n  - #42"),
    story_body(hard="- #5\n- #30"),
    story_body(dependencies=False),
    story_body().replace("Hard depends on:", "**Hard depends on:**"),
    "## Dependencies\n\nSoft depends on:\n\n- #1\n",
    "## Dependencies\n\nHard depends on:\n- #7\nRevalidate after dependency closes: no\n- #8\n",
    "```\n## Dependencies\nHard depends on:\n- #9\n```\n",
    "Spec: [`specs/10-epic/spec.md`](https://x/y) at `abc1234` extra note\n",
    "Spec: [`specs/10-epic/spec.md`](https://x/y) at `xyz`\n",
    "Spec: specs/10-epic/spec.md\n",
    "\r\n".join(story_body().split("\n")),
    story_body(hard=UNNUMBERED),
    story_body(hard="- #5\n" + UNNUMBERED),
    story_body(hard="- none"),
    story_body(hard="- None open. Done."),
    story_body().replace("Hard depends on:\n\n- None.", "Hard depends on: the slask Epic"),
    story_body().replace("Hard depends on:", "**Hard depends on:** nothing numbered"),
    "## Dependencies\n\nHard depends on:\n- a thing\n  continued with #12\n- other\nSoft depends on:\n- x\n",
    "## Dependencies\n\nHard depends on:\n\n- #648 (closed), the last story of the series; it belongs to Feature #525\n",
    "## Dependencies\n\nHard depends on:\n- #10, #11\n- #12 and #13\n- Story #14 / #15\n- #16 (see #17)\n",
    "## Dependencies\n\nHard depends on: #10 (context #12)\n",
    "## Dependencies\n\nHard depends on:\n- a thing, continued with #12\n- none\n",
    "## Dependencies\n\nHard depends on:\n- #40\n - #41\n   - #42\n",
]


@pytest.mark.parametrize(
    ("deps", "expected"),
    [
        ("- #648 (closed), the last story of the series; it belongs to Feature #525", [648]),
        ("- #10, #11", [10, 11]),
        ("- #10 and #11", [10, 11]),
        ("- Story #10 / #11", [10, 11]),
        ("- #10 (see #12)", [10]),
        ("Hard depends on: #10 (context #12)", [10]),
    ],
)
def test_hard_dependencies_read_only_the_leading_run(deps, expected):
    body = "## Dependencies\n\n" + (deps if deps.startswith("Hard") else "Hard depends on:\n\n" + deps) + "\n"
    assert hard_dependencies(parse_sections(body), 1) == expected
    assert unnumbered_dependencies(parse_sections(body)) == []


def test_reference_only_after_prose_is_an_unnumbered_dependency():
    body = "## Dependencies\n\nHard depends on:\n- a thing, continued with #12\n- none\n"
    assert unnumbered_dependencies(parse_sections(body)) == ["a thing, continued with #12"]


@pytest.mark.parametrize("body", BODIES)
def test_parsers_agree_with_refine_check(refine_check, body):
    sections = refine_check.parse_sections(body)
    assert parse_sections(body) == sections
    mine = hard_dependencies(parse_sections(body), 30)
    expected = refine_check.hard_dependencies(sections, 30)
    assert (mine or []) == expected
    assert unnumbered_dependencies(parse_sections(body)) == refine_check.unnumbered_dependencies(sections)
    found = SPEC_LINE.search(body.replace("\r\n", "\n"))
    other = refine_check.SPEC_LINE.search(body.replace("\r\n", "\n"))
    assert (found.groups() if found else None) == (other.groups() if other else None)

