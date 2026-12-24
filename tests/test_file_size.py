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


@pytest.fixture(autouse=True)
def _no_ci_base(request, monkeypatch):
    """CI sets HPW_FILE_SIZE_BASE for the real repository; a temporary repository has no such base."""
    if "tmp_path" in request.fixturenames:
        monkeypatch.delenv(file_size.BASE_ENV, raising=False)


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


# --- base version (issue #929, F1.8) ---------------------------------------------------

def commit_base(root: Path) -> None:
    git = ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t"]
    subprocess.run([*git, "commit", "-q", "-m", "base"], check=True)


def write_config(root: Path, over_limit: dict[str, int], include=("*.py",), exclude=()) -> None:
    config = {"include": list(include), "exclude": list(exclude), "over_limit": over_limit}
    (root / ".hpw" / "file-size.json").write_text(json.dumps(config))


def base_repo(tmp_path, files, over_limit):
    root = make_repo(tmp_path, files, over_limit)
    commit_base(root)
    return root


def stage(root: Path) -> None:
    subprocess.run(["git", "-C", str(root), "add", "-A"], check=True)


def test_f18_raised_record_with_grown_file_fails(tmp_path):
    root = base_repo(tmp_path, {"big.py": lines(1100)}, {"big.py": 1100})
    (root / "big.py").write_text(lines(1150))
    write_config(root, {"big.py": 1150})
    stage(root)
    assert run_cli(root, "check").returncode == 0  # the old check passes: the defect
    proc = run_cli(root, "check", "--base", "HEAD")
    assert proc.returncode == 1 and "big.py" in proc.stdout and "restore the record to 1100" in proc.stdout


def test_f18_new_record_entry_fails(tmp_path):
    root = base_repo(tmp_path, {"a.py": lines(10)}, {})
    (root / "new.py").write_text(lines(1200))
    write_config(root, {"new.py": 1200})
    stage(root)
    proc = run_cli(root, "check", "--base", "HEAD")
    assert proc.returncode == 1 and "new.py" in proc.stdout and "not in the base record" in proc.stdout


def test_f18_loosened_exclude_fails(tmp_path):
    root = base_repo(tmp_path, {"big.py": lines(1100)}, {"big.py": 1100})
    write_config(root, {}, exclude=("big.py",))
    stage(root)
    proc = run_cli(root, "check", "--base", "HEAD")
    assert proc.returncode == 1 and "big.py" in proc.stdout and "revert the pattern change" in proc.stdout


def test_f18_narrowed_include_fails(tmp_path):
    root = base_repo(tmp_path, {"big.py": lines(1100)}, {"big.py": 1100})
    write_config(root, {}, include=("*.sh",))
    stage(root)
    assert run_cli(root, "check", "--base", "HEAD").returncode == 1


def test_f18_pure_rename_passes(tmp_path):
    root = base_repo(tmp_path, {"big.py": lines(1100)}, {"big.py": 1100})
    subprocess.run(["git", "-C", str(root), "mv", "big.py", "moved.py"], check=True)
    write_config(root, {"moved.py": 1100})
    stage(root)
    assert run_cli(root, "check", "--base", "HEAD").returncode == 0


def test_f18_rename_that_grows_fails(tmp_path):
    root = base_repo(tmp_path, {"big.py": lines(1100)}, {"big.py": 1100})
    subprocess.run(["git", "-C", str(root), "mv", "big.py", "moved.py"], check=True)
    (root / "moved.py").write_text(lines(1101))
    write_config(root, {"moved.py": 1101})
    stage(root)
    assert run_cli(root, "check", "--base", "HEAD").returncode == 1


def test_f18_deleted_file_allowance_does_not_transfer_to_existing_file(tmp_path):
    root = base_repo(tmp_path, {"old.py": lines(1100), "existing.py": lines(10)}, {"old.py": 1100})
    subprocess.run(["git", "-C", str(root), "rm", "-q", "old.py"], check=True)
    (root / "existing.py").write_text(lines(1050))
    write_config(root, {"existing.py": 1050})
    stage(root)
    assert run_cli(root, "check", "--base", "HEAD").returncode == 1


def test_f18_record_lowered_on_main_passes(tmp_path):
    root = base_repo(tmp_path, {"big.py": lines(1100)}, {"big.py": 1100})
    (root / "big.py").write_text(lines(1050))
    write_config(root, {"big.py": 1050})
    stage(root)
    commit_base(root)  # main lowered the record; the tested merge carries it
    assert run_cli(root, "check", "--base", "HEAD^").returncode == 0
    assert run_cli(root, "check", "--base", "HEAD").returncode == 0


def test_f18_unreadable_base_exits_2(tmp_path):
    root = base_repo(tmp_path, {"a.py": lines(10)}, {})
    assert run_cli(root, "check", "--base", "no-such-ref").returncode == 2
    subprocess.run(["git", "-C", str(root), "rm", "-q", "-r", "--cached", ".hpw"], check=True)
    commit_base(root)
    assert run_cli(root, "check", "--base", "HEAD").returncode == 2  # config absent at base


def test_f18_no_base_behaves_as_before(tmp_path, monkeypatch):
    monkeypatch.delenv(file_size.BASE_ENV, raising=False)
    root = base_repo(tmp_path, {"big.py": lines(1100)}, {"big.py": 1100})
    (root / "big.py").write_text(lines(1150))
    write_config(root, {"big.py": 1150})
    stage(root)
    assert run_cli(root, "check").returncode == 0
    assert_within_limits(root)


def test_f18_env_variable_and_base_flag(tmp_path, monkeypatch):
    root = base_repo(tmp_path, {"big.py": lines(1100)}, {"big.py": 1100})
    (root / "big.py").write_text(lines(1150))
    write_config(root, {"big.py": 1150})
    stage(root)
    monkeypatch.setenv(file_size.BASE_ENV, "HEAD")
    assert run_cli(root, "check").returncode == 1
    with pytest.raises(AssertionError, match="restore the record"):
        assert_within_limits(root)
    monkeypatch.setenv(file_size.BASE_ENV, "no-such-ref")  # --base wins over the variable
    assert run_cli(root, "check", "--base", "HEAD").returncode == 1
    assert run_cli(root, "check").returncode == 2
    with pytest.raises(AssertionError, match="file-size:"):
        assert_within_limits(root)


def test_f18_summary_names_base_commit(tmp_path, monkeypatch):
    root = base_repo(tmp_path, {"a.py": lines(10)}, {})
    sha = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    assert run_cli(root, "check", "--base", "HEAD").returncode == 0
    assert sha in summary.read_text()
