"""`run_only_tests` of refine-check: test files that import or run a changed file must be listed (#738, #1097, Epic #418 E9).

Fixtures are literal test-source strings, except the real-test-files test, which reads the repository's `tests/`.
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


def evaluate(paths, sources, declared=(0,)):
    """The rule with a declared number; by default 0, so a found unlisted test file fails (#1235)."""
    return rule["evaluate"](paths, sources, list(declared))


IMPORTER = "from headless_pr_workflow.dispatcher import facts\n\ndef test_x():\n    assert facts\n"
PKG = "src/headless_pr_workflow"
FACTS, WORKER, SCRIPT = f"{PKG}/dispatcher/facts.py", f"{PKG}/dispatcher/codex_worker.py", "scripts/refine-check"
DISPATCHER_MAIN, CLI_MAIN = f"{PKG}/dispatcher/__main__.py", f"{PKG}/cli/__main__.py"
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
    assert evaluate([FACTS, "tests/test_a.py"], {"tests/test_a.py": IMPORTER}) == ("pass", "0 run-only test files, as declared")
    names = (f'from pathlib import Path\n\nTEXT = "from headless_pr_workflow.dispatcher import facts"\n\n'
             f'def test_x():\n    assert "x" in Path("{FACTS}").read_text()\n')
    assert evaluate([FACTS], {"tests/test_a.py": names})[0] == "pass"


def test_a_listed_tests_path_is_never_a_changed_file():
    assert evaluate(["tests/test_a.py"], {"tests/test_a.py": IMPORTER, "tests/test_b.py": "import test_a\n"})[0] == "pass"


MERGE = "scripts/dispatcher-merge.sh"
SHIM = f"{PKG}/refine_run_only_tests.py"


def missing(changed, sources):
    status, detail = evaluate([changed], sources)
    return status == "fail" and f"tests/test_a.py runs {changed}" in detail


@pytest.mark.parametrize("text", [
    'import subprocess\nsubprocess.run(["scripts/refine-check"])\n',
    'import subprocess\nsubprocess.run([str(ROOT / "scripts" / "refine-check"), "x"])\n',
    'import subprocess\nsubprocess.run(["bash", "-c", "scripts/refine-check --issue 1"])\n',
    'def test_x(h):\n    h.run("refine-check", "--pr", "1")\n',
])
def test_a_test_that_runs_a_changed_script_must_be_listed(text):
    assert missing(SCRIPT, {"tests/test_a.py": text})
    assert evaluate([SCRIPT, "tests/test_a.py"], {"tests/test_a.py": text})[0] == "pass"


def test_a_shell_test_that_runs_a_changed_script_must_be_listed():
    for line in ("bash scripts/dispatcher-merge.sh --pr 1", "source scripts/dispatcher-merge.sh", 'out=$(scripts/dispatcher-merge.sh)'):
        assert evaluate([MERGE], {"tests/test_a.sh": line + "\n"})[0] == "fail"


@pytest.mark.parametrize("text", [
    'import runpy\nrunpy.run_path("src/headless_pr_workflow/refine_run_only_tests.py")\n',
    'from importlib.machinery import SourceFileLoader\nSourceFileLoader("m", "src/headless_pr_workflow/refine_run_only_tests.py")\n',
    'import subprocess\nsubprocess.run(["python", "-m", "headless_pr_workflow.refine_run_only_tests"])\n',
    'import importlib\nimportlib.import_module("headless_pr_workflow.refine_run_only_tests")\n',
    'import subprocess\nPath("shim.py").write_text("import refine_run_only_tests")\nsubprocess.run(["python", "shim.py", "src/headless_pr_workflow/refine_run_only_tests.py"])\n',
])
def test_a_test_that_runs_or_loads_a_changed_module_must_be_listed(text):
    assert missing(SHIM, {"tests/test_a.py": text})


def test_a_test_reaches_a_changed_script_through_a_fake_it_imports():
    sources = {"tests/fakes.py": 'import subprocess\n\ndef go():\n    subprocess.run(["scripts/refine-check"])\n',
               "tests/test_a.py": "from tests.fakes import go\n"}
    detail = evaluate([SCRIPT], sources)[1]
    assert "tests/test_a.py runs scripts/refine-check" in detail and "tests/fakes.py runs scripts/refine-check" in detail
    assert evaluate([SCRIPT, "tests/test_a.py", "tests/fakes.py"], sources)[0] == "pass"


def test_the_two_ordinary_cases_pass():
    text_only = f'DOC = "run {SCRIPT} to check"\n\ndef test_x():\n    assert DOC\n'
    reads = ('from pathlib import Path\n\ndef test_x():\n    assert "x" in Path("scripts/refine-check").read_text()\n'
             '    assert Path("scripts/refine-check").read_bytes()\n    open("scripts/refine-check").close()\n')
    shell_reads = "grep -q set scripts/refine-check\ncat scripts/refine-check\n# bash scripts/refine-check\n"
    for name, text in (("tests/test_a.py", text_only), ("tests/test_b.py", reads), ("tests/test_c.sh", shell_reads)):
        assert evaluate([SCRIPT], {name: text}) == ("pass", "0 run-only test files, as declared")


def test_a_sh_file_name_in_text_or_a_read_is_not_a_run():
    sh = "scripts/dispatcher-merge.sh"
    cases = (f'DOC = "{sh}"\n\ndef test_x():\n    assert DOC\n',
             f'from pathlib import Path\n\ndef test_x():\n    assert Path("{sh}").read_text()\n',
             f'def test_x():\n    assert "{sh}" in open("docs/a.md").read()\n')
    for text in cases:
        assert evaluate([sh], {"tests/test_a.py": text}) == ("pass", "0 run-only test files, as declared")
    assert evaluate([sh], {"tests/test_a.py": f'import subprocess\nsubprocess.run(["bash", "{sh}"])\n'})[0] == "fail"


def test_a_changed_file_only_named_in_a_test_that_runs_something_else_is_an_allowed_false_alarm():
    # documents the bound (E9): this is required although it never runs the script; it is no blocker if the rule changes
    text = f'import subprocess\nsubprocess.run(["git", "status"])\nNAME = "{SCRIPT}"\n'
    assert evaluate([SCRIPT], {"tests/test_a.py": text})[0] == "fail"


def test_the_import_half_ignores_a_changed_test_or_doc_path():
    runs = 'import subprocess\nsubprocess.run(["docs/x.md", "tests/test_b.py"])\n'
    assert evaluate(["docs/x.md", "tests/test_b.py"], {"tests/test_a.py": runs})[0] == "pass"


# --- other ways to run a changed file (#1127) --------------------------------------

MADE_UP = "src/made_up_pkg/sub/__main__.py"


@pytest.mark.parametrize("text", [
    'import subprocess\n\ndef test_x():\n    subprocess.run(["python", "-m", "made_up_pkg.sub"])\n',
    'import subprocess\n\ndef test_x():\n    subprocess.run(\n        ["python", "-m",\n         "made_up_pkg.sub"])\n',
    'CMD = "python3 -m made_up_pkg.sub --flag"\n',
    "def test_x():\n    run(f'{PY} -m made_up_pkg.sub')\n",
])
def test_python_dash_m_package_runs_its_main_for_any_package(text):
    status, detail = evaluate([MADE_UP], {"tests/test_a.py": text})
    assert status == "fail" and f"tests/test_a.py runs {MADE_UP}" in detail


def test_a_shell_test_that_runs_dash_m_package_must_list_it_and_a_run_through_a_fake_counts():
    sh = "python3 -m made_up_pkg.sub\n"
    assert evaluate([MADE_UP], {"tests/test_a.sh": sh})[0] == "fail"
    sources = {"tests/fakes.py": 'import subprocess\nsubprocess.run(["python", "-m", "made_up_pkg.sub"])\n',
               "tests/test_b.py": "from tests.fakes import x\n"}
    assert "tests/test_b.py" in rule["run_only_tests"]([MADE_UP], sources)


@pytest.mark.parametrize("text", [
    'import subprocess\nsubprocess.run(["python", "-m", "made_up_pkg.sub.module"])\n',
    'import subprocess\nsubprocess.run(["python", "-m", "made_up_pkg.sub_other"])\n',
    'from made_up_pkg.sub import facts\n\ndef test_x():\n    assert facts\n',
    'import subprocess\nsubprocess.run(["python", "-m", "made_up_pkg"])\n',
])
def test_only_the_package_itself_counts_as_a_run_of_its_main(text):
    assert evaluate([MADE_UP], {"tests/test_a.py": text})[0] == "pass"


def test_a_printf_line_that_writes_a_script_path_is_a_run_but_grep_cat_and_comments_are_not():
    printf = "printf 'BIN=%q\\n' \"$DIR/scripts/hpw\" > runner.sh\nbash runner.sh\n"
    assert evaluate(["scripts/hpw"], {"tests/test_a.sh": printf})[0] == "fail"
    for line in ('grep -q x scripts/hpw', 'cat scripts/hpw', '# scripts/hpw runs here'):
        assert evaluate(["scripts/hpw"], {"tests/test_a.sh": line + "\n"})[0] == "pass"


def test_the_app_token_folder_variable_counts_as_running_the_gh_wrapper_but_a_own_fake_does_not():
    gh = "scripts/lib/app-token-bin/gh"
    uses = 'import subprocess\nsubprocess.run(["bash", "-c", "PATH=$APP_TOKEN_BIN:$PATH gh api x"])\n'
    assert evaluate([gh], {"tests/test_a.py": uses})[0] == "fail"
    own = 'import subprocess\nsubprocess.run(["bash", "-c", "gh api x"])\nFAKE = "#!/bin/sh\\necho gh\\n"\n'
    assert evaluate([gh], {"tests/test_a.py": own})[0] == "pass"


# --- the repository's real test files (AC 6) ---------------------------------------

def real_sources():
    files = sorted(f for f in (ROOT / "tests").rglob("*") if f.is_file() and f.suffix in (".py", ".sh"))
    return {f.relative_to(ROOT).as_posix(): f.read_text(encoding="utf-8", errors="replace") for f in files}


@pytest.mark.parametrize("changed, test", [
    (MERGE, "tests/test_dispatcher_merge_script.py"),  # h.run("dispatcher-merge.sh", ...), named in the reviews of PR #1068
    (MERGE, "tests/test_dispatcher_parity_review_loop.py"),  # through a fake
    (SCRIPT, "tests/test_dispatcher_catch_all_sort.py"),  # a subprocess call
    (SHIM, "tests/test_refine_run_only_tests.py"),  # runpy.run_path
    (WORKER, "tests/test_codex_worker.py"),  # an import
    (WORKER, "tests/test_codex_review_fix_cycle.py"),  # the #712 case, through a fake
    (DISPATCHER_MAIN, "tests/test_dispatcher_admission.py"),  # "-m", "headless_pr_workflow.dispatcher"
    (DISPATCHER_MAIN, "tests/test_dispatcher_conflict_round_rule.py"),
    (DISPATCHER_MAIN, "tests/test_dispatcher_poll_pagination.sh"),  # a shell test
    (DISPATCHER_MAIN, "tests/test_catch_all.py"),  # only through tests/dispatcher_fakes.py
    (CLI_MAIN, "tests/test_dispatcher_in_flight_facts.py"),
    (CLI_MAIN, "tests/test_next_action.py"),  # an accepted false alarm: it fakes subprocess.run
    (CLI_MAIN, "tests/test_catch_all.py"),  # only through tests/dispatcher_fakes.py
    ("scripts/hpw", "tests/test_dispatcher_invoke_resume.sh"),  # printf writes the path into a runner script
    ("scripts/lib/app-token-bin/gh", "tests/test_dispatcher_app_token.py"),  # $APP_TOKEN_BIN first on PATH
])
def test_known_real_test_files_that_import_or_run_a_changed_file_are_found(changed, test):
    sources = real_sources()
    assert test in sources
    found = rule["run_only_tests"]([changed], sources)
    assert test in found and found[test] == changed
    status, detail = evaluate([changed], sources)
    assert status == "fail" and f"{test} runs {changed}" in detail


@pytest.mark.parametrize("words", ["bash scripts/made_up_tool", "sh scripts/made_up_tool", "python -m pytest scripts/made_up_tool"])
@pytest.mark.parametrize("form", ["assert {q} in text", "assert text.startswith({q})", "assert re.search({q}, text)", "assert text == {q}"])
def test_a_test_that_only_compares_or_searches_a_command_text_is_not_a_run(words, form):
    body = form.format(q=repr(words))
    text = f"import re\n\ndef test_x(text):\n    {body}\n"
    assert evaluate(["scripts/made_up_tool"], {"tests/test_a.py": text}) == ("pass", "0 run-only test files, as declared")


@pytest.mark.parametrize("text", [
    'import subprocess\n\ndef test_x():\n    subprocess.run(["scripts/made_up_tool"])\n',
    'def test_x(h):\n    h.run("made_up_tool")\n',
    'def test_x(run):\n    run(["bash", "scripts/made_up_tool"])\n',
    'def test_x(run):\n    run(["sh", "scripts/made_up_tool"])\n',
    'def test_x(run):\n    run(["python", "-m", "scripts/made_up_tool"])\n',
    'def test_x(run, text):\n    assert "bash scripts/made_up_tool" in text\n    run("bash scripts/made_up_tool")\n',
])
def test_a_real_run_beside_or_without_a_compared_text_is_still_found(text):
    assert evaluate(["scripts/made_up_tool"], {"tests/test_a.py": text})[0] == "fail"


def test_a_real_run_through_an_imported_helper_is_still_found_when_the_test_only_compares_text():
    sources = {"tests/helper.py": 'import subprocess\n\ndef go():\n    subprocess.run(["bash", "scripts/made_up_tool"])\n',
               "tests/test_a.py": 'from tests.helper import go\n\ndef test_x(t):\n    assert "bash scripts/made_up_tool" in t\n'}
    assert "tests/test_a.py runs scripts/made_up_tool" in evaluate(["scripts/made_up_tool"], sources)[1]


@pytest.mark.parametrize("changed, test", [
    ("scripts/hpw", "tests/test_codex_review_bookkeeping_workflow.py"),
    ("scripts/hpw", "tests/test_issue_parent_note_workflow.py"),
    *[("scripts/dispatcher-workflow-step.sh", f"tests/{n}.py") for n in (
        "test_board_writer_docs", "test_issue_parent_note_workflow", "test_dispatcher_workflow_checkout",
        "test_dispatcher_workflow_allowance")],
    *[(c, "tests/test_token_saving_command_docs.py") for c in (
        "scripts/refine-check", "scripts/merge-gate-summary", "scripts/ac-summary.sh", "scripts/session-summary.sh",
        "scripts/dispatcher-change-check.sh")],
])
def test_real_test_files_that_only_hold_a_command_as_text_are_not_required(changed, test):
    sources = real_sources()
    assert test in sources and test not in rule["run_only_tests"]([changed], sources)


# --- wiring and counting through run_checks ----------------------------------------

def run(mod, files, sources, labels=("type:story", "prio:P2", "executor:claude-code-sonnet"), run_only=0, **kw):
    return Env(mod, make_issue(mod, files=tuple(files), labels=labels, run_only=run_only, **kw), test_sources=sources).run()


def test_run_checks_fails_with_the_missing_file_and_skips_without_an_inventory(mod):
    checks = run(mod, ["`" + FACTS + "`"], {"tests/test_a.py": IMPORTER})
    assert checks["run_only_tests"].status == "fail" and "tests/test_a.py" in checks["run_only_tests"].detail
    assert "run_only_tests" in failing(checks)
    skipped = run(mod, [], {"tests/test_a.py": IMPORTER})
    assert skipped["run_only_tests"].status == "skip"
    assert run(mod, ["`" + FACTS + "`", "`tests/test_a.py`"], {"tests/test_a.py": IMPORTER})["run_only_tests"].status == "pass"


def test_the_712_inventory_fixture_names_the_three_missing_test_files(mod):
    files = [WORKER] + [f"{PKG}/m{i}.py" for i in range(5)] + [f"tests/test_{i}.py" for i in range(4)]
    sources = {f"tests/test_{n}.py": "" for n in range(4)}
    sources |= {f"tests/{name}.py": "from headless_pr_workflow.dispatcher import codex_worker\n" for name in THREE_712}
    check = run(mod, [f"`{f}`" for f in files], sources)["run_only_tests"]
    assert check.status == "fail" and all(f"tests/{name}.py runs {WORKER}" in check.detail for name in THREE_712)


def test_run_only_test_files_count_toward_the_haiku_limit_only(mod):
    changed = f"{PKG}/zz.py"
    files = [f"`{changed}`"] + [f"`docs/d{i}.md`" for i in range(9)]
    sources = {f"tests/test_{i}.py": "from headless_pr_workflow import zz\n" for i in range(6)}
    checks = run(mod, files, sources, run_only=6)
    assert checks["run_only_tests"].status == "pass" and checks["size_split"].status == "pass"
    haiku = run(mod, files[:3], sources, labels=("type:story", "prio:P2", "executor:claude-code-haiku"), run_only=6)
    assert haiku["haiku_limit"].status == "fail" and "3 files plus 6 run-only test files exceed" in haiku["haiku_limit"].detail


def test_the_declared_number_must_be_one_line_equal_to_the_found_count(mod):
    files = [f"`{FACTS}`"]
    sources = {"tests/test_a.py": IMPORTER}
    assert run(mod, files, sources, run_only=1)["run_only_tests"].detail == "1 run-only test files, as declared"
    wrong = run(mod, files, sources, run_only=0)["run_only_tests"]
    assert wrong.status == "fail" and wrong.detail == f"declared 0, found 1: tests/test_a.py runs {FACTS}"
    zero = run(mod, files, {"tests/test_a.py": "import json\n"}, run_only=0)["run_only_tests"]
    assert (zero.status, zero.detail) == ("pass", "0 run-only test files, as declared")


def test_a_missing_or_repeated_line_fails_and_the_line_is_not_read_as_a_path(mod):
    body = "## Files affected\n\n- `src/zz.py`\n\nRun-only test files: 2\n"
    entries, bad = mod.inventory_paths(mod.parse_sections(body))
    assert not bad and [p for p, _ in entries] == ["src/zz.py"]
    assert evaluate([FACTS], {"tests/test_a.py": IMPORTER}, [])[1] == f"missing 'Run-only test files: <N>' line; found 1: tests/test_a.py runs {FACTS}"
    assert "repeated (2 times); found 1" in evaluate([FACTS], {"tests/test_a.py": IMPORTER}, [1, 1])[1]
    assert rule["declared_numbers"]("- `a`\n\nRun-only test files: 3\nRun-only test files: 4\nrun-only test files: x\n") == [3, 4]


def test_the_run_only_entry_form_is_read_as_the_same_path_by_refine_check_and_facts(mod):
    from headless_pr_workflow.dispatcher.facts import files_affected
    body = "## Files affected\n\n- `src/zz.py`\n- `tests/test_a.py` (runs `src/zz.py`)\n"
    entries, bad = mod.inventory_paths(mod.parse_sections(body))
    assert not bad and [p for p, _ in entries] == files_affected(body) == ["src/zz.py", "tests/test_a.py"]
