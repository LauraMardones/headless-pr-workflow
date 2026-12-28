"""`run_only_tests` of refine-check: test files that import a changed module must be listed (#738, Epic #418 E9).

Fixtures are literal test-source strings, so no repository file is read.
"""

from __future__ import annotations

import runpy
from pathlib import Path

import pytest

from tests.test_refine_check import (
    Env, failing, make_issue,
    _no_po_override,  # noqa: F401  (autouse fixture, registered here as in the original)
    mod,  # noqa: F401
)

ROOT = Path(__file__).resolve().parent.parent
rule = runpy.run_path(str(ROOT / "src/headless_pr_workflow/refine_run_only_tests.py"))
evaluate = rule["evaluate"]

IMPORTER = "from headless_pr_workflow.dispatcher import facts\n\ndef test_x():\n    assert facts\n"
PKG = "src/headless_pr_workflow"
FACTS, WORKER, SCRIPT = f"{PKG}/dispatcher/facts.py", f"{PKG}/dispatcher/codex_worker.py", "scripts/refine-check"
THREE_712 = ("test_codex_reserve", "test_codex_review_fix_cycle", "test_dispatcher_parity_in_flight")


def test_a_test_that_imports_a_changed_module_must_be_listed():
    status, detail = evaluate([FACTS], {"tests/test_a.py": IMPORTER})
    assert status == "fail" and f"tests/test_a.py runs {FACTS}" in detail
    assert evaluate([FACTS], {"tests/test_a.py": "import json\n"})[0] == "pass"


@pytest.mark.parametrize("changed, text", [
    (FACTS, "import headless_pr_workflow.dispatcher.facts as f\n"),
    (FACTS, "from headless_pr_workflow.dispatcher.facts import files_affected\n"),
    (FACTS, "from headless_pr_workflow.dispatcher import (\n    gateway,\n    facts as f,\n)\n"),
    (FACTS, "def test_x():\n    from headless_pr_workflow.dispatcher import facts\n"),
    (f"{PKG}/dispatcher/__init__.py", "from headless_pr_workflow import dispatcher\n"),
    (f"{PKG}/dispatcher/__init__.py", "from headless_pr_workflow.dispatcher.facts import files_affected\n"),
])
def test_every_import_form_reaches_the_module(changed, text):
    assert evaluate([changed], {"tests/test_a.py": text})[0] == "fail"


def test_the_712_shape_a_test_reaches_the_worker_through_a_fake_gateway():
    sources = {"tests/dispatcher_fakes.py": "from headless_pr_workflow.dispatcher import codex_worker\n"}
    sources |= {f"tests/{name}.py": "from tests.dispatcher_fakes import run_gateway\n" for name in THREE_712}
    status, detail = evaluate([WORKER], sources)
    assert status == "fail"
    for name in (*THREE_712, "dispatcher_fakes"):
        assert f"tests/{name}.py runs {WORKER}" in detail


def test_a_chain_of_two_tests_imports_is_followed_but_src_imports_are_not():
    sources = {
        "tests/helper_a.py": IMPORTER,
        "tests/helper_b.py": "from .helper_a import test_x\n",
        "tests/test_top.py": "import helper_b\n",
    }
    detail = evaluate([FACTS], sources)[1]
    assert "tests/test_top.py runs" in detail and "tests/helper_b.py runs" in detail
    # a test importing a src module that itself imports the changed module is not required
    assert evaluate([FACTS], {"tests/test_a.py": "from headless_pr_workflow import other\n"})[0] == "pass"
    # two tests/ modules that import each other end the walk
    cycle = {"tests/test_a.py": "import test_b\n", "tests/test_b.py": "import test_a\n" + IMPORTER}
    assert evaluate([FACTS, *cycle], cycle)[0] == "pass" and evaluate([FACTS], cycle)[0] == "fail"


def test_listed_run_only_tests_pass_and_naming_or_reading_a_changed_file_passes():
    assert evaluate([FACTS, "tests/test_a.py"], {"tests/test_a.py": IMPORTER}) == ("pass", "1 run-only test files listed")
    names = (f'from pathlib import Path\n\nTEXT = "from headless_pr_workflow.dispatcher import facts"\n\n'
             f'def test_x():\n    assert "x" in Path("{FACTS}").read_text()\n')
    assert evaluate([FACTS], {"tests/test_a.py": names})[0] == "pass"


def test_a_listed_tests_path_is_never_a_changed_file():
    assert evaluate(["tests/test_a.py"], {"tests/test_a.py": IMPORTER, "tests/test_b.py": "import test_a\n"})[0] == "pass"


def test_a_test_that_only_runs_a_changed_script_is_not_found_by_this_check():
    runs = 'import subprocess\nsubprocess.run(["scripts/refine-check"])\n'
    assert evaluate([SCRIPT], {"tests/test_a.py": runs, "tests/test_a.sh": "bash scripts/refine-check\n"})[0] == "pass"


# --- wiring and counting through run_checks ----------------------------------------

def run(mod, files, sources, labels=("type:story", "prio:P2", "executor:claude-code-sonnet"), **kw):
    return Env(mod, make_issue(mod, files=tuple(files), labels=labels, **kw), test_sources=sources).run()


def test_run_checks_fails_with_the_missing_file_and_skips_without_an_inventory(mod):
    checks = run(mod, ["`" + FACTS + "`"], {"tests/test_a.py": IMPORTER})
    assert checks["run_only_tests"].status == "fail" and "tests/test_a.py" in checks["run_only_tests"].detail
    assert "run_only_tests" in failing(checks)
    skipped = run(mod, [], {"tests/test_a.py": IMPORTER})
    assert skipped["run_only_tests"].status == "skip"
    assert run(mod, ["`" + FACTS + "`", "`tests/test_a.py` (runs `" + FACTS + "`)"], {"tests/test_a.py": IMPORTER})["run_only_tests"].status == "pass"


def test_the_712_inventory_fixture_names_the_three_missing_test_files(mod):
    files = [WORKER] + [f"{PKG}/m{i}.py" for i in range(5)] + [f"tests/test_{i}.py" for i in range(4)]
    sources = {f"tests/test_{n}.py": "" for n in range(4)}
    sources |= {f"tests/{name}.py": "from headless_pr_workflow.dispatcher import codex_worker\n" for name in THREE_712}
    check = run(mod, [f"`{f}`" for f in files], sources)["run_only_tests"]
    assert check.status == "fail" and all(f"tests/{name}.py runs {WORKER}" in check.detail for name in THREE_712)


def test_listed_run_only_tests_count_toward_size_split_and_haiku_limit(mod):
    changed = f"{PKG}/zz.py"
    files = [f"`{changed}`"] + [f"`tests/test_{i}.py` (runs `{changed}`)" for i in range(6)] + [f"`docs/d{i}.md`" for i in range(5)]
    sources = {f"tests/test_{i}.py": "from headless_pr_workflow import zz\n" for i in range(6)}
    checks = run(mod, files, sources)
    assert checks["run_only_tests"].status == "pass"
    assert checks["size_split"].status == "fail" and "12 files exceed 10" in checks["size_split"].detail and "6 test files exceed 5" in checks["size_split"].detail
    haiku = run(mod, files[:4], sources, labels=("type:story", "prio:P2", "executor:claude-code-haiku"))
    assert haiku["haiku_limit"].status == "fail" and "4 files exceed the Haiku limit of 3" in haiku["haiku_limit"].detail


def test_the_run_only_entry_form_is_read_as_the_same_path_by_refine_check_and_facts(mod):
    from headless_pr_workflow.dispatcher.facts import files_affected
    body = "## Files affected\n\n- `src/zz.py`\n- `tests/test_a.py` (runs `src/zz.py`)\n"
    entries, bad = mod.inventory_paths(mod.parse_sections(body))
    assert not bad and [p for p, _ in entries] == files_affected(body) == ["src/zz.py", "tests/test_a.py"]
