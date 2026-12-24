"""Enforce HPW's file-size limits in the required pytest check."""

import inspect
import json
import subprocess
import warnings
from pathlib import Path

import pytest

from headless_pr_workflow.file_size import FileSizeWarning, assert_within_limits
from tests.test_file_size import _no_ci_base, lines, make_repo  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / ".hpw/file-size.json"


def test_hpw_file_set():
    config = json.loads(CONFIG.read_text())
    assert config["include"] == ["*"]
    assert config["exclude"] == [
        "tests/fixtures/*", "*.json", "LICENSE", ".gitignore", ".gitattributes", ".env.example",
    ]
    assert isinstance(config["over_limit"], dict)


def test_repository_ratchet_and_warnings():
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", FileSizeWarning)
        assert_within_limits(ROOT)

    for warning in caught:
        warnings.warn(warning.message)
    messages = {str(w.message) for w in caught if w.category is FileSizeWarning}
    for path, count in json.loads(CONFIG.read_text())["over_limit"].items():
        assert any(msg.startswith(f"{path}: {count} lines ") for msg in messages)


def test_repository_ratchet_has_one_id():
    scan = test_repository_ratchet_and_warnings
    assert inspect.isfunction(scan)
    assert not inspect.signature(scan).parameters
    assert all(mark.name != "parametrize" for mark in getattr(scan, "pytestmark", []))


@pytest.mark.filterwarnings("ignore::headless_pr_workflow.file_size.FileSizeWarning")
def test_hpw_rejects_new_oversized_crossing_and_growth(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    config = json.loads(CONFIG.read_text())
    record = config["over_limit"]
    files = {path: lines(count) for path, count in record.items()}
    files["boundary.py"] = lines(1000)
    root = make_repo(tmp_path, files, **config)
    assert_within_limits(root)

    new = root / "new.py"
    new.write_text(lines(1001))
    subprocess.run(["git", "add", "new.py"], cwd=root, check=True)
    with pytest.raises(AssertionError, match="new.py: 1001 lines"):
        assert_within_limits(root)
    new.write_text("")

    boundary = root / "boundary.py"
    boundary.write_text(lines(1001))
    with pytest.raises(AssertionError, match="boundary.py: 1001 lines"):
        assert_within_limits(root)
    boundary.write_text(lines(1000))

    if record:
        path, count = next(iter(record.items()))
        (root / path).write_text(lines(count + 1))
        with pytest.raises(AssertionError, match="grew past its record"):
            assert_within_limits(root)


def test_required_check_documents_ratchet():
    policy = (ROOT / "docs/MERGE-POLICY.md").read_text(encoding="utf-8")
    gate = policy.split("### Required-check gate\n", 1)[1].split("\n#", 1)[0]
    assert "The required `pytest` check includes the file-size ratchet configured in `.hpw/file-size.json`" in gate


def test_workflow_gives_pull_requests_a_base_version():
    text = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
    part = text.split("  pytest-part:", 1)[1].split("\n  pytest:", 1)[0]
    assert "fetch-depth: 2" in part
    assert "HPW_FILE_SIZE_BASE: ${{ github.event_name == 'pull_request' && 'HEAD^1' || '' }}" in part
    assert text.count("HPW_FILE_SIZE_BASE") == 1
