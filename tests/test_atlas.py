"""Tests for the atlas module on temporary git repositories built in tmp_path.

One named test per acceptance criterion of issue #976, plus the gap kinds.
The only read of HPW's own tree is docs/ADAPTERS.md (AC 8).
"""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

from headless_pr_workflow import atlas

REPO = Path(__file__).resolve().parents[1]
GOOD_PY = '"""Does a thing.\n\nMore detail.\n"""\n\nX = 1\n'


def git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "-q")
    return tmp_path


def write(root, rel, text, config=None):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def setup(root, files, config=None, add=True):
    cfg = {"include": ["*"], "system_map": None}
    cfg.update(config or {})
    write(root, ".hpw/atlas.json", json.dumps(cfg))
    for rel, text in files.items():
        write(root, rel, text)
    if add:
        git(root, "add", "-A")


def run(root, command, *extra):
    return subprocess.run(
        [sys.executable, "-m", "headless_pr_workflow.atlas", command, "--root", str(root), *extra],
        capture_output=True, text=True, cwd=REPO,
    )


def kinds(root):
    gaps, _, _ = atlas.check(root, atlas.load_config(root))
    return sorted(g.kind for g in gaps)


def generated_repo(root, files=None, config=None):
    setup(root, files or {"src/a.py": GOOD_PY}, config)
    assert run(root, "generate").returncode == 0
    git(root, "add", "-A")


def test_python_description_rules(repo):
    setup(repo, {
        "a.py": "X = 1\n",
        "b.py": '"""1\n2\n3\n4\n5\n6"""\n',
        "c.py": 'import os\n"""late"""\n',
        "d.py": '"""one line"""\n',
        "e.py": '"""1\n2\n3\n4\n5"""\n',
    })
    gaps, _, _ = atlas.check(repo, atlas.load_config(repo))
    bad = sorted(g.file for g in gaps if g.kind == "no-description")
    assert bad == ["a.py", "b.py", "c.py"]
    assert run(repo, "check").returncode == 1


def test_shell_description_rules(repo):
    setup(repo, {
        "a.sh": "#!/bin/bash\nset -e\n",
        "b.sh": "#!/bin/bash\n# 1\n# 2\n# 3\n# 4\n# 5\n# 6\nset -e\n",
        "c.sh": "#!/bin/bash\n# one\nset -e\n",
        "d.sh": "# 1\n# 2\n# 3\n# 4\n# 5\n\nset -e\n",
    })
    gaps, _, _ = atlas.check(repo, atlas.load_config(repo))
    assert sorted(g.file for g in gaps if g.kind == "no-description") == ["a.sh", "b.sh"]


def test_map_mismatch_gap_kinds(repo):
    generated_repo(repo, {"src/a.py": GOOD_PY, "src/b.py": GOOD_PY})
    assert kinds(repo) == []
    m = repo / "src/ATLAS.md"
    text = m.read_text()
    m.write_text(text.replace("- [`b.py`](b.py) — Does a thing. (6 lines)\n", ""))
    assert kinds(repo) == ["missing-entry"]
    m.write_text(text.replace("Does a thing.", "Old", 1))
    assert kinds(repo) == ["stale-line"]
    m.write_text(text.replace("`b.py`](b.py)", "`z.py`](z.py)"))
    assert sorted(kinds(repo)) == ["missing-entry", "stale-entry"]


def test_missing_map_gap(repo):
    setup(repo, {"src/a.py": GOOD_PY})
    assert kinds(repo) == ["missing-map"]


def test_system_map_gaps_and_null(repo):
    generated_repo(repo, config={"system_map": "ATLAS.md"})
    assert kinds(repo) == ["no-system-map"]
    write(repo, "ATLAS.md", "# System\n")
    git(repo, "add", "-A")
    assert kinds(repo) == ["unlinked-map"]
    write(repo, "ATLAS.md", "# System\n[src](src/ATLAS.md)\n")
    git(repo, "add", "-A")
    assert kinds(repo) == []


def test_system_map_null_gives_no_gap(repo):
    generated_repo(repo)
    assert kinds(repo) == []


def test_broken_link_gap(repo):
    generated_repo(repo)
    m = repo / "src/ATLAS.md"
    m.write_text(m.read_text() + "\nSee [gone](../docs/gone.md).\n")
    assert kinds(repo) == ["broken-link"]


def test_correct_change_passes_and_line_count_change_passes(repo):
    generated_repo(repo)
    write(repo, "src/b.py", '"""New file."""\n')
    git(repo, "add", "-A")
    assert run(repo, "check").returncode == 1
    assert run(repo, "generate").returncode == 0
    git(repo, "add", "-A")
    assert run(repo, "check").returncode == 0
    write(repo, "src/a.py", GOOD_PY + "Y = 2\nZ = 3\n")
    assert run(repo, "check").returncode == 0


def test_unreadable_input_exits_2(tmp_path):
    setup(tmp_path, {"a.py": GOOD_PY}, add=False)  # not a git work tree
    for command in ("check", "generate", "report"):
        assert run(tmp_path, command).returncode == 2
    with pytest.raises(AssertionError):
        atlas.assert_atlas_complete(tmp_path)


def test_missing_and_invalid_config_exit_2(repo):
    write(repo, "a.py", GOOD_PY)
    assert run(repo, "check").returncode == 2
    write(repo, ".hpw/atlas.json", "{not json")
    assert run(repo, "report").returncode == 2
    with pytest.raises(AssertionError):
        atlas.assert_atlas_complete(repo)


def test_generator_keeps_hand_written_text_and_is_idempotent(repo):
    generated_repo(repo, {"src/b.py": GOOD_PY, "src/a.py": GOOD_PY})
    m = repo / "src/ATLAS.md"
    text = m.read_text()
    assert text.index("`a.py`") < text.index("`b.py`")
    hand = "# Mine\n\n- [notes](notes.md) hand-written\n\n" + text.split("\n\n", 1)[1] + "\ntail\r\n"
    m.write_bytes(hand.encode())
    before = m.read_bytes()
    assert run(repo, "generate").returncode == 0
    assert m.read_bytes() == before
    write(repo, "src/c.py", GOOD_PY)
    git(repo, "add", "-A")
    run(repo, "generate")
    after = m.read_bytes()
    assert after.startswith(b"# Mine\n\n- [notes](notes.md) hand-written") and after.endswith(b"tail\r\n")
    assert b"`c.py`" in after
    assert not (repo / "ATLAS.md").exists()


def test_generator_never_writes_system_map(repo):
    generated_repo(repo, config={"system_map": "ATLAS.md"})
    assert not (repo / "ATLAS.md").exists()


def test_module_loads_by_path_and_is_stdlib_only():
    path = REPO / "src/headless_pr_workflow/atlas.py"
    source = path.read_text()
    assert "headless_pr_workflow" not in source.replace("python -m headless_pr_workflow.atlas", "")
    spec = importlib.util.spec_from_file_location("atlas_by_path", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["atlas_by_path"] = module
    spec.loader.exec_module(module)
    assert callable(module.assert_atlas_complete)


def test_other_layout_repository(repo):
    config = {
        "include": ["app/*", "bin/*", "web/*"],
        "map_name": "INDEX.md",
        "system_map": "docs/MAP.md",
        "comment_styles": {"*.ts": "//"},
    }
    setup(repo, {
        "app/main.ts": "// Entry point.\nconsole.log(1);\n",
        "bin/deploy": "#!/usr/bin/env bash\n# Deploys.\nset -e\n",
        "web/index.html": "<html></html>\n",
    }, config)
    assert run(repo, "generate").returncode == 0
    assert (repo / "app/INDEX.md").exists() and (repo / "bin/INDEX.md").exists()
    assert not (repo / "web/INDEX.md").exists()
    write(repo, "docs/MAP.md", "[a](../app/INDEX.md) [b](../bin/INDEX.md)\n")
    git(repo, "add", "-A")
    assert run(repo, "check").returncode == 0
    out = run(repo, "report").stdout
    assert "2 counted files, 2 folder maps, 0 gaps" in out


def test_entry_point_exit_codes(repo):
    setup(repo, {"a.py": "X = 1\n"})
    assert run(repo, "check").returncode == 1
    assert run(repo, "generate").returncode == 0
    assert run(repo, "report", "--config", str(repo / ".hpw/atlas.json")).returncode == 0
    with pytest.raises(AssertionError, match="no-description"):
        atlas.assert_atlas_complete(repo)


def test_report_lists_gaps_and_exits_zero(repo):
    setup(repo, {"src/a.py": "X = 1\n"})
    result = run(repo, "report")
    assert result.returncode == 0
    assert "no-description: src/a.py (map src/ATLAS.md)" in result.stdout
    assert "missing-map" in result.stdout
    assert result.stdout.strip().splitlines()[-1] == "1 counted files, 0 folder maps, 2 gaps"


def test_report_with_no_gap_prints_zero(repo):
    generated_repo(repo)
    assert run(repo, "report").stdout.strip().splitlines()[-1].endswith("0 gaps")


def test_adapter_documented():
    text = (REPO / "docs/ADAPTERS.md").read_text()
    section = text.split("### Atlas adapter", 1)[1].split("\n## ", 1)[0]
    assert ".hpw/atlas.json" in section
    assert "python -m headless_pr_workflow.atlas" in section
    assert "assert_atlas_complete" in section
    for field in ("Adapter name", "Adapter type", "Inputs", "Commands", "Core gate", "Gate it adds", "blocking"):
        assert field in section


def test_atlas_files_describe_themselves():
    for rel in ("src/headless_pr_workflow/atlas.py", "tests/test_atlas.py"):
        description, problem = atlas._python_description((REPO / rel).read_bytes())
        assert description, f"{rel}: {problem}"
