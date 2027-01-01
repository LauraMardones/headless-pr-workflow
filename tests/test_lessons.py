"""Tests for scripts/lessons and the lessons reading rule (issue #863)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "lessons"

README = """# Lessons

Topic tags: refine, implement, review

## Index

{index}

## Promoted

{promoted}
"""

LESSON = """# {title}

Tags: {tags}
Seen in: {seen}
Source: somewhere

## Lesson

x

## Why

y

## How to apply

z
"""


def run(*args: str, root: Path | None = None):
    cmd = [sys.executable, str(SCRIPT), *args]
    if root is not None:
        cmd += ["--root", str(root)]
    return subprocess.run(cmd, capture_output=True, text=True)


def make(tmp_path: Path, lessons: dict[str, str], index: list[str] | None = None, promoted: str = "None.") -> Path:
    d = tmp_path / "docs" / "lessons"
    d.mkdir(parents=True)
    for name, text in lessons.items():
        (d / name).write_text(text, encoding="utf-8")
    names = index if index is not None else list(lessons)
    idx = "\n".join(f"- [`{n}`]({n}) — T — Tags: x" for n in names)
    (d / "README.md").write_text(README.format(index=idx, promoted=promoted), encoding="utf-8")
    return tmp_path


def good(tags="workflow, implement", seen="#1", title="T"):
    return LESSON.format(title=title, tags=tags, seen=seen)


def test_check_passes_on_valid_folder(tmp_path):
    root = make(tmp_path, {"a.md": good()})
    assert run("check", root=root).returncode == 0


@pytest.mark.parametrize(
    "text,reason",
    [
        (good().replace("Tags: workflow, implement\n", ""), "Tags"),
        (good().replace("Seen in: #1\n", ""), "Seen in"),
        (good().replace("Source: somewhere\n", ""), "Source"),
        (good().replace("## Why", "## Other"), "## Why"),
        (good().replace("## Lesson", "## Other"), "## Lesson"),
        (good().replace("## How to apply", "## Other"), "## How to apply"),
        (good(tags="implement"), "kind tag"),
        (good(tags="workflow, product, implement"), "kind tag"),
        (good(tags="workflow, bogus"), "bogus"),
        (good(tags="workflow, lens-nothing"), "lens-nothing"),
        (good(seen="#1, #2"), "promote"),
    ],
)
def test_check_fails_each_lesson_problem(tmp_path, text, reason):
    root = make(tmp_path, {"a.md": text})
    r = run("check", root=root)
    assert r.returncode == 1
    assert "a.md" in r.stdout and reason in r.stdout


def test_lens_tag_accepted_when_lens_exists(tmp_path):
    root = make(tmp_path, {"a.md": good(tags="workflow, lens-foo")})
    lens = root / ".claude/commands/refinement-lenses"
    lens.mkdir(parents=True)
    (lens / "foo.md").write_text("x")
    assert run("check", root=root).returncode == 0


def test_check_fails_index_missing_and_extra(tmp_path):
    root = make(tmp_path, {"a.md": good()}, index=["ghost.md"])
    r = run("check", root=root)
    assert r.returncode == 1
    assert "index misses a.md" in r.stdout
    assert "ghost.md" in r.stdout


def test_check_promoted_entries(tmp_path):
    ok = "- `old.md` — promoted 2026-01-01 to `tests/x.py` (test) — https://example/pr/1"
    root = make(tmp_path, {"a.md": good()}, promoted=ok)
    (root / "tests").mkdir()
    (root / "tests/x.py").write_text("")
    assert run("check", root=root).returncode == 0
    bad_path = make(tmp_path / "b", {"a.md": good()}, promoted=ok)
    r = run("check", root=bad_path)
    assert r.returncode == 1 and "tests/x.py" in r.stdout
    still = ok.replace("old.md", "a.md")
    r = run("check", root=make(tmp_path / "c", {"a.md": good()}, promoted=still))
    assert r.returncode == 1 and "still exists" in r.stdout


def test_check_exit_2_when_unreadable(tmp_path):
    assert run("check", root=tmp_path).returncode == 2


def test_match_variants(tmp_path):
    root = make(
        tmp_path,
        {
            "a.md": good(tags="workflow, implement"),
            "b.md": good(tags="product, refine, implement"),
            "c.md": good(tags="workflow, review"),
        },
    )
    r = run("match", "--tag", "implement", root=root)
    assert r.returncode == 0 and r.stdout.split() == ["docs/lessons/a.md", "docs/lessons/b.md"]
    r = run("match", "--tag", "refine", "--tag", "review", root=root)
    assert r.stdout.split() == ["docs/lessons/b.md", "docs/lessons/c.md"]
    r = run("match", "--tag", "implement", "--kind", "product", root=root)
    assert r.stdout.split() == ["docs/lessons/b.md"]
    r = run("match", "--tag", "implement", "--kind", "workflow", root=root)
    assert r.stdout.split() == ["docs/lessons/a.md"]


def test_match_no_match_exits_zero_and_empty(tmp_path):
    root = make(tmp_path, {"a.md": good(tags="workflow, implement")})
    r = run("match", "--tag", "review", root=root)
    assert r.returncode == 0 and r.stdout == ""


def test_match_errors_exit_2(tmp_path):
    root = make(tmp_path, {"a.md": good()})
    assert run("match", "--tag", "nope", root=root).returncode == 2
    assert run("match", root=root).returncode == 2
    bad = make(tmp_path / "b", {"a.md": "no tags here\n"})
    r = run("match", "--tag", "implement", root=bad)
    assert r.returncode == 2 and "a.md" in r.stderr


def test_real_folder_checks_and_matches():
    assert run("check").returncode == 0
    assert run("match", "--tag", "implement").stdout.split() == [
        "docs/lessons/combined-check-hides-the-cause.md",
        "docs/lessons/credential-switch-covers-inheriting-scripts.md",
        "docs/lessons/local-tests-focused-files.md",
        "docs/lessons/next-step-names-an-accepted-command.md",
        "docs/lessons/partial-read-is-not-empty.md",
        "docs/lessons/reread-state-before-takeover.md",
        "docs/lessons/shell-size-ceiling-before-push.md",
        "docs/lessons/status-from-live-source.md",
        "docs/lessons/test-fakes-match-live-facts.md",
        "docs/lessons/timeout-stops-the-process-tree.md",
    ]
    assert run("match", "--tag", "refine").stdout.split() == [
        "docs/lessons/decision-states-across-the-workflow.md",
        "docs/lessons/guard-settings-need-a-trusted-base.md",
        "docs/lessons/status-from-live-source.md",
    ]
    assert run("match", "--tag", "verify-closure").stdout.split() == [
        "docs/lessons/check-parent-before-counting.md",
        "docs/lessons/status-from-live-source.md",
    ]
    assert run("match", "--tag", "spec").stdout.split() == ["docs/lessons/run-the-real-chain-early.md"]
    assert run("match", "--tag", "lens-pre-mortem").stdout.split() == [
        "docs/lessons/guard-settings-need-a-trusted-base.md",
        "docs/lessons/run-the-real-chain-early.md",
    ]


def test_real_readme_states_the_lessons_folder_rules():
    readme = (REPO / "docs/lessons/README.md").read_text(encoding="utf-8")
    _, heading, remaining = readme.partition("\n## Rules\n")
    assert heading, "The lessons README must have a Rules section"
    rules, _, _ = remaining.partition("\n## ")
    rules = " ".join(rules.split())

    assert "The Tech Lead owns this folder" in rules
    assert "The PO approves each lesson by merging its PR" in rules
    assert "A workflow lesson may change `AGENTS.md` and command files in the same PR" in rules
    assert "A lesson that recurs in a second Epic is promoted" in rules
    assert "adds a test, a lens question or a rule that replaces it, deletes the lesson file" in rules


def test_commands_carry_the_lessons_rule():
    refine = (REPO / ".claude/commands/refine.md").read_text(encoding="utf-8")
    impl = (REPO / ".claude/commands/implement.md").read_text(encoding="utf-8")
    assert "scripts/lessons match --tag refine" in refine
    assert "read each listed file and no other lesson file" in refine
    assert "Checks run: refine-check — <pass | fail: <check-ids> | unreadable>; lessons — " in refine
    assert "scripts/lessons match --tag implement" in impl
    assert "read each listed file and no other lesson file" in impl
    assert "lessons — <comma-separated paths | none matched | unreadable: <reason>>" in impl
