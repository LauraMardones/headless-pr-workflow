"""File-size module (issue #919, Feature #739): ratchet, warning, report, adapter doc."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

from headless_pr_workflow import file_size
from headless_pr_workflow.file_size import FileSizeWarning, assert_within_limits

REPO_ROOT = Path(__file__).resolve().parent.parent
MODULE_PATH = REPO_ROOT / "src" / "headless_pr_workflow" / "file_size.py"


def lines(n: int) -> str:
    return "x\n" * n


def make_repo(tmp_path: Path, files: dict[str, str | bytes], over_limit: dict[str, int] | None = None,
              include=("*.py",), exclude=()) -> Path:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    for name, body in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body if isinstance(body, bytes) else body.encode())
    config = {"include": list(include), "exclude": list(exclude), "over_limit": over_limit or {}}
    (tmp_path / ".hpw").mkdir()
    (tmp_path / ".hpw" / "file-size.json").write_text(json.dumps(config))
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    return tmp_path


def run_cli(root: Path, command: str, *extra: str):
    return subprocess.run(
        [sys.executable, "-m", "headless_pr_workflow.file_size", command, "--root", str(root), *extra],
        capture_output=True, text=True,
    )


def test_ac1_new_file_over_limit_fails(tmp_path):
    root = make_repo(tmp_path, {"big.py": lines(1001)})
    proc = run_cli(root, "check")
    assert proc.returncode == 1 and "big.py" in proc.stdout


def test_ac1_recorded_file_that_grew_fails(tmp_path):
    root = make_repo(tmp_path, {"big.py": lines(1101)}, {"big.py": 1100})
    proc = run_cli(root, "check")
    assert proc.returncode == 1 and "big.py" in proc.stdout and "grew" in proc.stdout


def test_ac2_move_out_with_lowered_record_passes(tmp_path):
    root = make_repo(tmp_path, {"big.py": lines(1050), "new.py": lines(60)}, {"big.py": 1050})
    assert run_cli(root, "check").returncode == 0


def test_ac2_move_out_with_removed_entry_passes(tmp_path):
    root = make_repo(tmp_path, {"big.py": lines(900), "new.py": lines(300)})
    assert run_cli(root, "check").returncode == 0


def test_ac3_fewer_lines_than_record_names_lower(tmp_path):
    root = make_repo(tmp_path, {"big.py": lines(1050)}, {"big.py": 1100})
    proc = run_cli(root, "check")
    assert proc.returncode == 1 and "lower the record to 1050" in proc.stdout


def test_ac3_entry_at_or_under_limit_names_remove(tmp_path):
    root = make_repo(tmp_path, {"big.py": lines(1000)}, {"big.py": 1000})
    proc = run_cli(root, "check")
    assert proc.returncode == 1 and "remove the entry" in proc.stdout


def test_ac3_entry_for_uncounted_file_names_remove(tmp_path):
    root = make_repo(tmp_path, {"a.py": lines(3)}, {"gone.py": 1200})
    proc = run_cli(root, "check")
    assert proc.returncode == 1 and "gone.py" in proc.stdout and "remove the entry" in proc.stdout


def test_ac4_missing_config_exits_2(tmp_path):
    root = make_repo(tmp_path, {"a.py": lines(3)})
    (root / ".hpw" / "file-size.json").unlink()
    assert run_cli(root, "check").returncode == 2
    assert run_cli(root, "report").returncode == 2
    with pytest.raises(AssertionError):
        assert_within_limits(root)


def test_ac4_invalid_config_exits_2(tmp_path):
    root = make_repo(tmp_path, {"a.py": lines(3)})
    (root / ".hpw" / "file-size.json").write_text("{not json")
    assert run_cli(root, "check").returncode == 2
    with pytest.raises(AssertionError):
        assert_within_limits(root)


def test_ac4_not_a_git_work_tree_exits_2(tmp_path):
    (tmp_path / ".hpw").mkdir()
    (tmp_path / ".hpw" / "file-size.json").write_text(json.dumps({"include": ["*.py"]}))
    (tmp_path / "a.py").write_text(lines(2000))
    assert run_cli(tmp_path, "check").returncode == 2
    assert run_cli(tmp_path, "report").returncode == 2
    with pytest.raises(AssertionError):
        assert_within_limits(tmp_path)


def test_ac5_warning_over_500_and_pass(tmp_path):
    root = make_repo(tmp_path, {"mid.py": lines(501), "edge.py": lines(500)})
    proc = run_cli(root, "check")
    assert proc.returncode == 0
    assert "mid.py" in proc.stdout and "501" in proc.stdout
    assert "edge.py" not in proc.stdout
    with pytest.warns(FileSizeWarning, match="mid.py") as record:
        assert_within_limits(root)
    assert len(record) == 1


def test_ac5_exactly_500_gives_no_warning(tmp_path):
    root = make_repo(tmp_path, {"edge.py": lines(500)})
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert_within_limits(root)


def test_ac6_job_summary_table(tmp_path, monkeypatch):
    root = make_repo(tmp_path / "repo", {"mid.py": lines(600)})
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    with pytest.warns(FileSizeWarning):
        assert_within_limits(root)
    text = summary.read_text()
    assert "mid.py" in text and "600" in text and "|" in text


def test_ac6_no_summary_without_variable(tmp_path, monkeypatch):
    root = make_repo(tmp_path / "repo", {"mid.py": lines(600)})
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    with pytest.warns(FileSizeWarning):
        assert_within_limits(root)
    assert not list(tmp_path.glob("*.md"))


def test_ac7_loads_by_path_and_imports_nothing_from_package():
    spec = importlib.util.spec_from_file_location("file_size_by_path", MODULE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.WARN_LIMIT == 500 and module.STOP_LIMIT == 1000
    source = MODULE_PATH.read_text()
    assert "headless_pr_workflow" not in source.replace("python -m headless_pr_workflow.file_size", "")
    assert "scripts/" not in source and "docs/" not in source


def test_ac7_other_layout_skips_lockfile_and_binary(tmp_path):
    root = make_repo(
        tmp_path,
        {
            "src/app.ts": lines(1200),
            "web/index.html": lines(600),
            "package-lock.json": lines(5000),
            "web/blob.html": b"\0" + b"x\n" * 3000,
            "vendor/skip.ts": lines(5000),
        },
        {"src/app.ts": 1200},
        include=("src/*.ts", "web/*.html", "vendor/*.ts", "*.json"),
        exclude=("vendor/*",),
    )
    check = run_cli(root, "check")
    assert check.returncode == 0, check.stdout
    out = run_cli(root, "report").stdout
    assert "src/app.ts" in out and "web/index.html" in out
    assert "package-lock.json" not in out and "blob.html" not in out and "skip.ts" not in out


def test_ac8_entry_point_exit_codes_and_config_flag(tmp_path):
    root = make_repo(tmp_path / "repo", {"a.py": lines(3)})
    other = tmp_path / "other.json"
    other.write_text(json.dumps({"include": ["*.py"], "over_limit": {"a.py": 1500}}))
    assert run_cli(root, "check").returncode == 0
    assert run_cli(root, "check", "--config", str(other)).returncode == 1
    assert run_cli(root, "check", "--config", str(tmp_path / "nope.json")).returncode == 2
    assert_within_limits(root)


def test_ac9_adapter_documented():
    text = (REPO_ROOT / "docs" / "ADAPTERS.md").read_text()
    assert "### File-size adapter" in text
    assert ".hpw/file-size.json" in text
    assert "python -m headless_pr_workflow.file_size check" in text
    assert "Type: `repo`" in text and "Gate it adds" in text
    assert file_size.DEFAULT_CONFIG.as_posix() == ".hpw/file-size.json"


def test_ac10_report_lists_both_tiers_and_exits_0(tmp_path):
    root = make_repo(tmp_path, {"huge.py": lines(1200), "mid.py": lines(700), "small.py": lines(10)})
    assert run_cli(root, "check").returncode == 1
    proc = run_cli(root, "report")
    assert proc.returncode == 0
    over_stop, over_warn = proc.stdout.split("Files over 500 lines")
    assert "1200 huge.py" in over_stop and "mid.py" not in over_stop
    assert "1200 huge.py" in over_warn and "700 mid.py" in over_warn and "small.py" not in proc.stdout
    assert over_warn.index("huge.py") < over_warn.index("mid.py")
