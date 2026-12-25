"""HPW's switch-on of the atlas check (issue #977): the config, its limits and the policy sentence.

Runs assert_atlas_complete on this repository inside the required pytest check.
Each folder F2 (#743) covers adds its include pattern to .hpw/atlas.json in the same PR.
"""

import json
import posixpath
import re
import subprocess
from pathlib import Path

import pytest

from headless_pr_workflow.atlas import CountedFile, assert_atlas_complete, counted_files, load_config

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / ".hpw" / "atlas.json"
HPW_FILE_SET = ("src/", "scripts/", "tests/")
POLICY_SENTENCE = (
    "The `pytest` check includes the atlas check over the folders named in `.hpw/atlas.json`."
)


def validate_config(config):
    """Raise ValueError when the config leaves the HPW file set or stops excluding fixtures."""
    for pattern in config.get("include", []):
        if not pattern.startswith(HPW_FILE_SET):
            raise ValueError(f"include pattern outside the HPW file set: {pattern}")
    if "tests/fixtures/*" not in config.get("exclude", []):
        raise ValueError("tests/fixtures/* must stay excluded")


def test_atlas_complete_on_repository():
    assert_atlas_complete(ROOT)


def test_hpw_config_is_valid():
    validate_config(json.loads(CONFIG.read_text(encoding="utf-8")))


def test_system_map_null_only_while_root_atlas_missing():
    config = json.loads(CONFIG.read_text(encoding="utf-8"))
    if (ROOT / "ATLAS.md").exists():
        assert config.get("system_map") is not None
    else:
        assert config.get("system_map") is None


def test_include_pattern_outside_file_set_fails():
    with pytest.raises(ValueError, match="outside the HPW file set"):
        validate_config({"include": ["docs/*"], "exclude": ["tests/fixtures/*"]})


def test_fixtures_not_excluded_fails():
    with pytest.raises(ValueError, match="stay excluded"):
        validate_config({"include": ["src/*"], "exclude": []})


def test_valid_config_passes():
    validate_config({"include": ["src/a/*", "scripts/*", "tests/*"], "exclude": ["tests/fixtures/*"]})


def test_merge_policy_names_the_atlas_check():
    text = (ROOT / "docs" / "MERGE-POLICY.md").read_text(encoding="utf-8")
    assert POLICY_SENTENCE in text


AREA_LINKS = (
    "src/headless_pr_workflow/ATLAS.md",
    "src/headless_pr_workflow/dispatcher/ATLAS.md",
    "src/headless_pr_workflow/cli/ATLAS.md",
    "src/headless_pr_workflow/github/ATLAS.md",
    "scripts/ATLAS.md",
    "scripts/lib/ATLAS.md",
    "tests/ATLAS.md",
    "docs/ATLAS.md",
    ".github/workflows",
    ".claude/commands",
    "specs",
    "examples",
    ".hpw",
    "AGENTS.md",
    "pyproject.toml",
    "conftest.py",
)
MAX_SYSTEM_MAP_LINES = 80
LINK_RE = re.compile(r"\]\(([^)#\s]+)")


def system_map_problems(text, links=AREA_LINKS):
    problems = []
    if len(text.splitlines()) > MAX_SYSTEM_MAP_LINES:
        problems.append(f"more than {MAX_SYSTEM_MAP_LINES} lines")
    targets = set(LINK_RE.findall(text))
    problems += [f"no link to {link}" for link in links if link not in targets]
    return problems


def docs_map_problems(root, text):
    """Top-level docs/ files and subfolders the map does not link, and links that do not resolve."""
    problems = []
    targets = set(LINK_RE.findall(text))
    tracked = subprocess.run(
        ["git", "ls-files", "docs"], cwd=root, capture_output=True, text=True, check=True
    ).stdout.split()
    top = {p[len("docs/"):].split("/")[0] + ("/" if "/" in p[len("docs/"):] else "") for p in tracked}
    for name in sorted(top - {"ATLAS.md"}):
        if name not in targets and name.rstrip("/") not in targets:
            problems.append(f"no link to {name}")
    tracked_set = set(subprocess.run(
        ["git", "ls-files"], cwd=root, capture_output=True, text=True, check=True
    ).stdout.split())
    for target in sorted(targets):
        if target.startswith("http"):
            continue
        path = posixpath.normpath(posixpath.join("docs", target))
        if path not in tracked_set and not any(t.startswith(path + "/") for t in tracked_set):
            problems.append(f"link to untracked path {target}")
    return problems


def test_root_system_map_within_limit_and_links_every_area():
    text = (ROOT / "ATLAS.md").read_text(encoding="utf-8")
    assert system_map_problems(text) == []


def test_system_map_over_80_lines_fails():
    text = "\n".join(f"[{a}]({a})" for a in AREA_LINKS) + "\n" * 80
    assert "more than 80 lines" in system_map_problems(text)


def test_system_map_missing_area_link_fails():
    text = "\n".join(f"[{a}]({a})" for a in AREA_LINKS if a != "specs")
    assert system_map_problems(text) == ["no link to specs"]


def test_docs_map_links_every_top_level_entry_and_resolves():
    text = (ROOT / "docs" / "ATLAS.md").read_text(encoding="utf-8")
    assert docs_map_problems(ROOT, text) == []


def _docs_repo(tmp_path, files):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    for name in files:
        (tmp_path / "docs").mkdir(exist_ok=True)
        (tmp_path / "docs" / name).write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)


def test_docs_map_unlisted_file_fails(tmp_path):
    _docs_repo(tmp_path, ["A.md", "B.md"])
    assert docs_map_problems(tmp_path, "[A](A.md)") == ["no link to B.md"]


def test_docs_map_link_to_untracked_path_fails(tmp_path):
    _docs_repo(tmp_path, ["A.md"])
    assert docs_map_problems(tmp_path, "[A](A.md) [Z](Z.md)") == ["link to untracked path Z.md"]


EXCEPTION = "scripts/dispatcher-invoke.sh"  # Epic #519 owns the file; F2.1 stays unmet for it


def name_only_files(files, exception=EXCEPTION):
    """Counted files whose first description line is only the file's name or path."""
    return sorted(
        f.path for f in files
        if f.description and f.line.strip("`").strip() in (f.path, f.name) and f.path != exception
    )


def stale_exception(files, exception=EXCEPTION):
    """True when the exception file no longer has a name-only first line."""
    return not any(
        f.path == exception and f.description and f.line.strip("`").strip() in (f.path, f.name)
        for f in files
    )


def _file(path, line):
    return CountedFile(path, "#", (line,), "", 10)


def test_no_counted_file_has_a_name_only_first_line():
    files = counted_files(ROOT, load_config(ROOT))
    assert name_only_files(files) == []
    assert not stale_exception(files)


def test_bare_name_first_line_fails():
    assert name_only_files([_file("scripts/a.sh", "a.sh")]) == ["scripts/a.sh"]


def test_full_path_first_line_fails():
    assert name_only_files([_file("scripts/a.sh", "scripts/a.sh")]) == ["scripts/a.sh"]


def test_descriptive_first_line_passes():
    assert name_only_files([_file("scripts/a.sh", "Does a thing.")]) == []


def test_exception_file_may_be_name_only():
    files = [_file(EXCEPTION, EXCEPTION)]
    assert name_only_files(files) == []
    assert not stale_exception(files)


def test_exception_no_longer_needed_fails():
    assert stale_exception([_file(EXCEPTION, "Dispatches sessions.")])


LIB_LINKS = {
    "scripts/lib/ATLAS.md": (
        "docs/DISPATCHER-DECISIONS.md",
        "docs/DISPATCHER-REVIEW-LOOP.md",
        "docs/DISPATCHER-CONFIG.md",
    ),
    "scripts/lib/app-token-bin/ATLAS.md": ("docs/DISPATCHER-CONFIG.md",),
}


def missing_detail_links(map_rel, text, expected):
    folder = posixpath.dirname(map_rel)
    targets = {posixpath.normpath(posixpath.join(folder, t)) for t in LINK_RE.findall(text)}
    return [e for e in expected if e not in targets]


@pytest.mark.parametrize("map_rel", sorted(LIB_LINKS))
def test_lib_maps_link_their_detailed_maps(map_rel):
    text = (ROOT / map_rel).read_text(encoding="utf-8")
    assert missing_detail_links(map_rel, text, LIB_LINKS[map_rel]) == []


def test_lib_map_without_detail_link_fails():
    text = "[config](../../docs/DISPATCHER-CONFIG.md)"
    assert missing_detail_links("scripts/lib/ATLAS.md", text, LIB_LINKS["scripts/lib/ATLAS.md"]) == [
        "docs/DISPATCHER-DECISIONS.md",
        "docs/DISPATCHER-REVIEW-LOOP.md",
    ]
