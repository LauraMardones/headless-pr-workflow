"""`run_only_tests` of refine-check: test files that import or run a changed file must be listed (#738, Epic #418 E9).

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
RUNS_SCRIPT = ('import subprocess\nfrom pathlib import Path\nROOT = Path(__file__).parent.parent\n\n'
               'def test_x():\n    subprocess.run([str(ROOT / "scripts" / "refine-check")])\n')
FACTS, SCRIPT = "src/headless_pr_workflow/dispatcher/facts.py", "scripts/refine-check"


def test_a_test_that_imports_a_changed_module_must_be_listed():
    status, detail = evaluate([FACTS], {"tests/test_a.py": IMPORTER})
    assert status == "fail" and f"tests/test_a.py runs {FACTS}" in detail
    assert evaluate([FACTS], {"tests/test_a.py": "import json\n"})[0] == "pass"


@pytest.mark.parametrize("text", [
    "import headless_pr_workflow.dispatcher.facts as f\n",
    "from headless_pr_workflow.dispatcher.facts import files_affected\n",
    "import runpy\nrunpy.run_path('src/headless_pr_workflow/dispatcher/facts.py')\n",
    "import importlib.util\nspec = importlib.util.spec_from_file_location('f', ROOT / 'src' / 'headless_pr_workflow' / 'dispatcher' / 'facts.py')\n",
])
def test_import_and_load_by_path_forms_reach_the_module(text):
    assert evaluate([FACTS], {"tests/test_a.py": text})[0] == "fail"


@pytest.mark.parametrize("text", [
    'import subprocess\nsubprocess.run(["scripts/refine-check"])\n',
    RUNS_SCRIPT,
    'import runpy\nrunpy.run_path(str(SCRIPTS / "refine-check"))\n',
    'from importlib.machinery import SourceFileLoader\nSourceFileLoader("m", "scripts/refine-check").load_module()\n',
])
def test_a_test_that_runs_a_changed_script_must_be_listed(text):
    status, detail = evaluate([SCRIPT], {"tests/test_a.py": text})
    assert status == "fail" and f"tests/test_a.py runs {SCRIPT}" in detail


def test_a_shell_test_that_runs_a_script_must_be_listed_but_one_that_reads_it_need_not():
    status, detail = evaluate([SCRIPT], {"tests/test_a.sh": 'bash "$ROOT/scripts/refine-check" --issue 1\n'})
    assert status == "fail" and f"tests/test_a.sh runs {SCRIPT}" in detail
    assert evaluate([SCRIPT], {"tests/test_a.sh": 'grep -c x "$ROOT/scripts/refine-check"\n[ -x scripts/refine-check ]\n'})[0] == "pass"


def test_the_712_shape_a_test_reaches_the_worker_through_a_fake_gateway():
    worker = "scripts/codex-worker"
    fakes = ("import subprocess\nWORKER = 'scripts/codex-worker'\n\n"
             "def run_gateway():\n    subprocess.run([WORKER])\n")
    sources = {"tests/dispatcher_fakes.py": fakes}
    for name in ("test_codex_reserve", "test_codex_review_fix_cycle", "test_dispatcher_parity_in_flight"):
        sources[f"tests/{name}.py"] = "from tests.dispatcher_fakes import run_gateway\n\ndef test_x():\n    run_gateway()\n"
    status, detail = evaluate([worker], sources)
    assert status == "fail"
    for name in ("test_codex_reserve", "test_codex_review_fix_cycle", "test_dispatcher_parity_in_flight", "dispatcher_fakes"):
        assert f"tests/{name}.py runs {worker}" in detail


def test_a_chain_of_two_tests_imports_is_followed_but_src_imports_are_not():
    sources = {
        "tests/helper_a.py": IMPORTER,
        "tests/helper_b.py": "from tests.helper_a import test_x\n",
        "tests/test_top.py": "import helper_b\n",
    }
    detail = evaluate([FACTS], sources)[1]
    assert "tests/test_top.py runs" in detail and "tests/helper_b.py runs" in detail
    # a test importing a src module that itself imports the changed module is not required
    other = {"tests/test_a.py": "from headless_pr_workflow import other\n"}
    assert evaluate([FACTS], other)[0] == "pass"


def test_listed_run_only_tests_pass_and_naming_or_reading_a_changed_file_passes():
    status, detail = evaluate([FACTS, "tests/test_a.py"], {"tests/test_a.py": IMPORTER})
    assert (status, detail) == ("pass", "1 run-only test files listed")
    reads = ('from pathlib import Path\n\ndef test_x():\n'
             '    assert "x" in Path("scripts/refine-check").read_text()\n    assert "src/headless_pr_workflow/dispatcher/facts.py"\n')
    assert evaluate([FACTS, SCRIPT], {"tests/test_a.py": reads})[0] == "pass"


def test_a_path_that_is_only_read_does_not_count_because_of_an_unrelated_call_in_the_same_function():
    unrelated = ('import subprocess\nfrom pathlib import Path\n\ndef test_x():\n'
                 '    text = Path("scripts/refine-check").read_text()\n    subprocess.run(["echo", text])\n')
    assert evaluate([SCRIPT], {"tests/test_a.py": unrelated})[0] == "pass"
    fake = ('import subprocess\n\ndef test_x(tmp_path):\n    fake = tmp_path / "worker.sh"\n'
            '    note = "scripts/refine-check"\n    subprocess.run([str(fake)])\n')
    assert evaluate([SCRIPT], {"tests/test_a.py": fake})[0] == "pass"


def test_a_variable_of_another_function_is_a_different_binding():
    leak = ('import subprocess\nfrom pathlib import Path\n\ndef test_read():\n'
            '    script = Path("scripts/refine-check")\n    script.read_text()\n\n'
            'def test_run():\n    script = "echo"\n    subprocess.run([script])\n')
    assert evaluate([SCRIPT], {"tests/test_a.py": leak})[0] == "pass"
    outer = ('import subprocess\n\nSCRIPT = "scripts/refine-check"\n\ndef test_run():\n'
             '    subprocess.run([SCRIPT])\n')
    assert evaluate([SCRIPT], {"tests/test_a.py": outer})[0] == "fail"


def test_a_path_that_reaches_an_executing_call_through_a_variable_or_parameter_counts():
    via_name = ('import subprocess\n\nSCRIPT = "scripts/refine-check"\n\ndef test_x():\n'
                '    cmd = ["bash", SCRIPT]\n    subprocess.run(cmd)\n')
    assert evaluate([SCRIPT], {"tests/test_a.py": via_name})[0] == "fail"
    param = ('import subprocess\nimport pytest\n\n@pytest.mark.parametrize("script", ["scripts/refine-check"])\n'
             'def test_x(script):\n    subprocess.run([script])\n')
    assert evaluate([SCRIPT], {"tests/test_a.py": param})[0] == "fail"


def _parametrized(decorator, body="subprocess.run([command])"):
    return f"import subprocess\nimport pytest\n\n@pytest.mark.parametrize({decorator})\ndef test_x(command, expected):\n    {body}\n"


@pytest.mark.parametrize("status, text", [
    ("pass", _parametrized('"command, expected", [("echo", "scripts/refine-check")]')),
    ("fail", _parametrized('"command, expected", [("scripts/refine-check", "echo")]')),
    ("pass", _parametrized('("command", "expected"), [pytest.param("echo", "scripts/refine-check", id="a")]')),
    ("fail", _parametrized('["command", "expected"], [pytest.param("scripts/refine-check", 0, id="a")]')),
    ("pass", _parametrized('argnames="command, expected", argvalues=[("echo", "scripts/refine-check")]')),
    ("pass", _parametrized('"command", [pytest.param("echo", id="scripts/refine-check")]')),
    ("pass", _parametrized('"expected", ["scripts/refine-check"]')),
    ("fail", 'CASES = ["scripts/refine-check"]\n' + _parametrized('"command", CASES')),
    ("pass", 'import subprocess\ncommand, expected = "echo", "scripts/refine-check"\nsubprocess.run([command])\n'),
    ("fail", 'import subprocess\ncommand, expected = "scripts/refine-check", "echo"\nsubprocess.run([command])\n'),
    ("fail", 'import subprocess\nimport pytest\n\n@pytest.fixture(params=["scripts/refine-check"])\ndef fx(request):\n    subprocess.run([request.param])\n'),
])
def test_a_path_is_bound_only_to_the_argument_or_name_in_its_own_position(status, text):
    assert evaluate([SCRIPT], {"tests/test_a.py": text})[0] == status


def test_a_listed_tests_path_is_never_a_changed_file():
    assert evaluate(["tests/test_a.py"], {"tests/test_a.py": IMPORTER, "tests/test_b.py": "import test_a\n"})[0] == "pass"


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
    files = ["scripts/dispatcher-codex-worker.sh"] + [f"src/headless_pr_workflow/m{i}.py" for i in range(5)] \
        + [f"tests/test_{i}.py" for i in range(4)]
    helper = "def run_worker():\n    import subprocess\n    subprocess.run(['scripts/dispatcher-codex-worker.sh'])\n"
    sources = {"tests/fakes.py": helper, **{f"tests/test_{n}.py": "" for n in range(4)}}
    sources.update({f"tests/test_codex_{n}.py": "from tests.fakes import run_worker\n" for n in ("reserve", "cycle", "parity")})
    checks = run(mod, [f"`{f}`" for f in files], sources)
    detail = checks["run_only_tests"].detail
    assert checks["run_only_tests"].status == "fail"
    for n in ("reserve", "cycle", "parity"):
        assert f"tests/test_codex_{n}.py runs scripts/dispatcher-codex-worker.sh" in detail


def test_listed_run_only_tests_count_toward_size_split_and_haiku_limit(mod):
    keep = "Split decision: keep together because one change"
    files = ["`scripts/zz-a`"] + [f"`tests/test_{i}.py` (runs `scripts/zz-a`)" for i in range(6)] + [f"`docs/d{i}.md`" for i in range(5)]
    sources = {f"tests/test_{i}.py": 'import subprocess\nsubprocess.run(["scripts/zz-a"])\n' for i in range(6)}
    checks = run(mod, files, sources)
    assert checks["run_only_tests"].status == "pass"
    assert checks["size_split"].status == "fail" and "12 files exceed 10" in checks["size_split"].detail and "6 test files exceed 5" in checks["size_split"].detail
    haiku = run(mod, ["`scripts/zz-a`"] + files[1:4], sources, labels=("type:story", "prio:P2", "executor:claude-code-haiku"))
    assert haiku["haiku_limit"].status == "fail" and "4 files exceed the Haiku limit of 3" in haiku["haiku_limit"].detail


def test_the_run_only_entry_form_is_read_as_the_same_path_by_refine_check_and_facts(mod):
    from headless_pr_workflow.dispatcher.facts import files_affected
    body = "## Files affected\n\n- `scripts/zz-a`\n- `tests/test_a.py` (runs `scripts/zz-a`)\n"
    entries, bad = mod.inventory_paths(mod.parse_sections(body))
    assert not bad and [p for p, _ in entries] == files_affected(body) == ["scripts/zz-a", "tests/test_a.py"]


HARNESS = ('import subprocess\nfrom pathlib import Path\nREPO_ROOT = Path(__file__).parent.parent\n\nclass H:\n'
           '    def run(self, script, *args):\n        return subprocess.run(["bash", (REPO_ROOT / "scripts" / script).as_posix(), *args])\n')
HARNESS_USER = 'from tests.phase_script_fakes import H\n\ndef test_x():\n    H().run("dispatcher-merge.sh", "1")\n'


def test_a_script_passed_by_name_to_a_harness_that_runs_scripts_must_be_listed():
    sources = {"tests/phase_script_fakes.py": HARNESS, "tests/test_m.py": HARNESS_USER}
    status, detail = evaluate(["scripts/dispatcher-merge.sh"], sources)
    assert status == "fail" and "tests/test_m.py runs scripts/dispatcher-merge.sh" in detail
    assert evaluate(["scripts/dispatcher-merge.sh", "tests/test_m.py", "tests/phase_script_fakes.py"], sources)[0] == "pass"
    # a name passed to a call with no harness behind it is not an execution
    assert evaluate(["scripts/dispatcher-merge.sh"], {"tests/test_m.py": HARNESS_USER.replace("from tests.phase_script_fakes import H", "H = print")})[0] == "pass"


def test_a_shell_path_assignment_or_read_through_a_variable_or_substitution_is_not_a_run():
    reads = 'SCRIPT="scripts/refine-check"\ngrep x "$SCRIPT"\nf="$REPO/scripts/refine-check"\nn=$(grep -c y "$f")\nbody=$(sed -n 1p scripts/refine-check)\n'
    assert evaluate([SCRIPT], {"tests/test_r.sh": reads})[0] == "pass"
    runs = 'SCRIPT="scripts/refine-check"\nbash "$SCRIPT" --issue 1\n'
    assert evaluate([SCRIPT], {"tests/test_r.sh": runs})[0] == "fail"


def test_a_shell_function_that_only_greps_the_script_through_a_local_variable_is_not_a_run():
    reads = ('check() {\n    local f="$REPO_ROOT/scripts/refine-check" n=0\n    n=$(grep -c x "$f")\n'
             '    while read -r l; do n=1; done < <(grep -n y "$f")\n}\n')
    assert evaluate([SCRIPT], {"tests/test_r.sh": reads})[0] == "pass"


ENTRY = "src/headless_pr_workflow/dispatcher/__main__.py"
CLI = "src/headless_pr_workflow/cli.py"


@pytest.mark.parametrize("name, changed, text", [
    ("test_a.py", ENTRY, 'import subprocess\nsubprocess.run(["python", "-m", "headless_pr_workflow.dispatcher", "x"])\n'),
    ("test_a.py", CLI, 'import subprocess, sys\ncmd = [sys.executable, "-m", "headless_pr_workflow.cli"]\nsubprocess.run(cmd)\n'),
    ("test_a.py", CLI, 'import subprocess\nsubprocess.run("python -m headless_pr_workflow.cli x", shell=True)\n'),
    ("test_a.py", ENTRY, 'def fake(path, py):\n    path.write_text(f\'exec "{py}" -m headless_pr_workflow.dispatcher "$@"\\n\')\n'),
    ("test_a.sh", ENTRY, 'PYTHONPATH="$ROOT/src" exec "$PYTHON" -m headless_pr_workflow.dispatcher "$@"\n'),
    ("test_a.sh", SCRIPT, 'MODE=x OTHER="a b" bash "$ROOT/scripts/refine-check"\n'),
])
def test_a_module_run_with_dash_m_or_after_an_env_prefix_must_be_listed(name, changed, text):
    status, detail = evaluate([changed], {f"tests/{name}": text})
    assert status == "fail" and f"tests/{name} runs {changed}" in detail


def test_naming_a_dash_m_command_or_running_another_module_is_not_a_run():
    names = 'def test_x(text):\n    assert "python -m headless_pr_workflow.cli" in text\n'
    other = 'import subprocess\nsubprocess.run(["python", "-m", "headless_pr_workflow.atlas"])\n'
    assert evaluate([CLI], {"tests/test_a.py": names, "tests/test_b.py": other})[0] == "pass"


@pytest.mark.parametrize("status, name, text", [
    ("pass", "test_a.py", 'import subprocess\nsubprocess.run(["cat", "scripts/refine-check"])\n'),
    ("pass", "test_a.py", 'import subprocess\nsubprocess.run(["git", "ls-files", "-s", "scripts/refine-check"], check=True)\n'),
    ("pass", "test_a.py", 'import subprocess\ncmd = ["/bin/grep", "x", "scripts/refine-check"]\nsubprocess.run(cmd)\n'),
    ("pass", "test_a.py", 'import subprocess\nsubprocess.run("cat scripts/refine-check", shell=True)\n'),
    ("pass", "test_a.py", 'import subprocess\nsubprocess.run(["bash", "-n", "scripts/refine-check"])\n'),
    ("pass", "test_a.sh", 'bash -n "$ROOT/scripts/refine-check"\n'),
    ("fail", "test_a.py", 'import subprocess\nTEXT = ". \\"$REPO/scripts/refine-check\\"\\nmain\\n"\nsubprocess.run(["bash", "-c", TEXT])\n'),
    ("pass", "test_a.py", 'def test_x():\n    run("## Scope\\n- delete a rule in scripts/refine-check")\n'),
    ("fail", "test_a.py", 'import subprocess\nsubprocess.run(["scripts/refine-check", "-n"])\n'),
    ("fail", "test_a.py", 'import subprocess\nsubprocess.run(["bash", "-c", \'source "$1"\', "_", "scripts/refine-check"])\n'),
    ("fail", "test_a.sh", 'local f="$ROOT/scripts/refine-check" n=0\nbash "$f"\n'),
])
def test_an_operand_of_a_command_that_only_reads_is_not_a_run(status, name, text):
    assert evaluate([SCRIPT], {f"tests/{name}": text})[0] == status
