"""HPW's switch-on of the atlas check (issue #977): the config, its limits and the policy sentence.

Runs assert_atlas_complete on this repository inside the required pytest check.
Each folder F2 (#743) covers adds its include pattern to .hpw/atlas.json in the same PR.
"""

import json
from pathlib import Path

import pytest

from headless_pr_workflow.atlas import assert_atlas_complete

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
