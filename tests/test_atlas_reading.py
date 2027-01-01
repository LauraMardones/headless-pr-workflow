"""Tests of the E4 reading count over saved dispatcher job logs (#992, Epic #735).

Cover the session and line parsing, the counting rules, the real session-tool-lines.jq
format, the text and JSON output, and the before group recorded in docs/ATLAS-READING.md.
"""

import json
import re
import shutil
import statistics
import subprocess
from pathlib import Path

import pytest

from headless_pr_workflow import atlas, atlas_reading

ROOT = Path(__file__).resolve().parent.parent
FIXTURE = ROOT / "tests" / "fixtures" / "atlas_reading" / "dispatcher-job.log"
RUNNER_ROOT = "/home/runner/work/headless-pr-workflow/headless-pr-workflow/"
PREFIX = "dispatch\tUNKNOWN STEP\t2026-12-14T08:00:00.0000000Z "
CONFIG = atlas.load_config(ROOT)


def parse(lines, run="1"):
    text = "\n".join(PREFIX + line for line in lines)
    return atlas_reading.parse_log(text, run, CONFIG)


def session(*turns, issue=7):
    lines = [f"Starting Claude Code (sonnet) for /implement #{issue}; at most 110 turns"]
    lines += [f"[turn {i}/110] {turn}" for i, turn in enumerate(turns, 1)]
    lines.append(f"[SESSION] /implement #{issue} on sonnet: success")
    return lines


def edit(path, tool="Edit"):
    return f'{tool}: {{"replace_all":false,"file_path":"{path}","old_string":"a"}}'


def count_of(*turns):
    (result,) = parse(session(*turns))
    return result


def test_ac1_fixture_log_reports_exactly_the_implement_sessions():
    sessions = atlas_reading.parse_log(FIXTURE.read_text(encoding="utf-8"), "run1", CONFIG)
    assert [s.issue for s in sessions] == [101, 102]


def test_ac1_actions_timestamp_prefix_is_stripped():
    plain = [ln.split("Z ", 1)[1] for ln in FIXTURE.read_text(encoding="utf-8").splitlines()]
    bare = atlas_reading.parse_log("\n".join(plain), "r", CONFIG)
    assert [(s.issue, s.count) for s in bare] == [(101, 5), (102, None)]


def test_ac2_read_tools_and_bash_grep_count():
    result = count_of(
        'Read: {"file_path":"a"}',
        'Grep: {"pattern":"x"}',
        'Glob: {"pattern":"*.py"}',
        "Bash: grep -n x file",
        edit("src/headless_pr_workflow/x.py"),
    )
    assert result.count == 4


@pytest.mark.parametrize(
    "command",
    ["cat f", "head f", "tail f", "sed -n 1,5p f", "rg x", "find . -name x", "ls docs", "git grep x", "git show HEAD"],
)
def test_ac2_bash_read_commands_count(command):
    assert count_of(f"Bash: {command}", edit("src/headless_pr_workflow/x.py")).count == 1


@pytest.mark.parametrize("command", ["git status", "gh pr view 1", "python -m pytest", "sed -i s/a/b/ f", "sed -ni 1p f"])
def test_ac2_other_bash_lines_do_not_count(command):
    assert count_of(f"Bash: {command}", edit("src/headless_pr_workflow/x.py")).count == 0


BASH_CODE_WRITES = [
    "cat > src/headless_pr_workflow/x.py <<'E' print(1) E",
    "cat >> tests/test_x.py <<'E' def test(): pass E",
    "echo x | tee scripts/x.sh",
    "sed -i s/a/b/ src/headless_pr_workflow/x.py",
    "sed -n 1p f; sed -i 's/a/b/' scripts/x.sh",
    "python3 - <<'E' p='src/a.py'; open(p,'w').write('x') E",
    "python3 -c \"Path('tests/test_x.py').write_text('x')\"",
    "git apply src/headless_pr_workflow/x.patch.py",
    "cat > " + RUNNER_ROOT + "src/headless_pr_workflow/x.py <<'E' x E",
]


CUT_PYTHON = "python3 - <<'E' p='tests/test_x.py' s=open(p).read() " + "s=s.replace('a','b') " * 8


def test_ac2_a_leading_cd_to_the_repository_root_does_not_hide_a_read():
    assert count_of("Bash: cd /r; sed -n 1,5p f", "Bash: cd /r && grep x f", "Bash: cd /r; git status", edit("src/a.py")).count == 2


def test_ac2_bash_python_script_cut_before_its_write_is_the_first_code_edit():
    assert len(CUT_PYTHON) >= 190
    assert count_of("Bash: cat f", f"Bash: {CUT_PYTHON}", "Bash: cat g").count == 1
    short = "python3 - <<'E' p='tests/test_x.py' s=open(p).read() E"
    assert count_of("Bash: cat f", f"Bash: {short}", "Bash: cat g").count is None


@pytest.mark.parametrize("command", BASH_CODE_WRITES)
def test_ac2_bash_write_to_a_counted_file_is_the_first_code_edit(command):
    result = count_of("Bash: cat f", f"Bash: {command}", "Bash: cat g")
    assert result.count == 1


@pytest.mark.parametrize(
    "command",
    [
        "cat > docs/X.md <<'E' x E",
        "cat > /tmp/fix.py <<'E' x E",
        "cat > tests/fixtures/atlas_reading/x.py <<'E' x E",
        "cat src/headless_pr_workflow/x.py > /tmp/copy.txt",
        "python3 x.py 2>&1 > /dev/null",
        "sed -i s/a/b/ docs/X.md",
        "python3 -c \"print(open('src/a.py').read())\"",
    ],
)
def test_ac2_bash_write_elsewhere_is_not_a_code_edit(command):
    result = count_of("Bash: cat f", f"Bash: {command}", "Bash: cat g")
    assert result.count is None and result.reason == atlas_reading.NO_CODE_EDIT


def test_ac2_edit_tool_line_is_still_a_code_edit_after_other_bash_lines():
    result = count_of("Bash: git commit -qm x", "Bash: cat f", edit("src/headless_pr_workflow/x.py"))
    assert result.count == 1


def test_ac2_lines_after_the_first_code_edit_do_not_count():
    result = count_of(edit("tests/test_x.py"), 'Read: {"file_path":"a"}', "Bash: grep x f")
    assert result.count == 0


def test_ac2_edit_of_a_docs_file_is_not_the_first_code_edit():
    result = count_of('Read: {"file_path":"a"}', edit(RUNNER_ROOT + "docs/X.md"), "Bash: cat f", edit(RUNNER_ROOT + "src/headless_pr_workflow/x.py"))
    assert result.count == 2


@pytest.mark.parametrize("tool", ["Edit", "Write", "MultiEdit", "NotebookEdit"])
def test_ac2_every_edit_tool_is_a_code_edit(tool):
    assert count_of("Bash: cat f", edit("scripts/x.sh", tool)).count == 1


def test_ac2_a_fixture_path_or_a_non_code_suffix_is_not_a_code_edit():
    result = count_of(edit("tests/fixtures/x.py"), edit("src/headless_pr_workflow/x.md"))
    assert result.count is None


def test_ac2_absolute_path_under_the_repository_root_is_relativised():
    result = count_of("Bash: cat f", edit(RUNNER_ROOT + "src/headless_pr_workflow/x.py"))
    assert result.count == 1


def test_ac2_input_cut_at_200_characters_still_gives_the_file_path():
    line = edit(RUNNER_ROOT + "src/headless_pr_workflow/x.py")
    cut = "Edit: " + ('{"replace_all":false,"file_path":"%ssrc/headless_pr_workflow/x.py","old_string":"' % RUNNER_ROOT + "z" * 300)[:200]
    assert len(cut) > 190 and '"file_path"' in cut and line
    assert count_of("Bash: cat f", cut).count == 1


def test_ac2_input_cut_inside_the_file_path_is_taken_up_to_the_cut():
    cut = 'Edit: {"file_path":"%ssrc/headless_pr_workflow/atlas_rea' % RUNNER_ROOT
    assert count_of("Bash: cat f", cut).count == 1
    cut_docs = 'Edit: {"file_path":"%sdocs/ATLAS-REA' % RUNNER_ROOT
    assert count_of("Bash: cat f", cut_docs).count is None


def test_ac2_session_without_a_code_edit_is_excluded():
    result = count_of('Read: {"file_path":"a"}', edit("docs/X.md"))
    assert (result.count, result.reason) == (None, "no code edit")


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq is not installed")
def test_ac3_lines_made_by_the_real_session_tool_lines_jq_are_counted():
    def message(mid, name, tool_input):
        block = {"type": "tool_use", "name": name, "input": tool_input}
        return json.dumps({"type": "assistant", "message": {"id": mid, "content": [block]}})

    root = RUNNER_ROOT
    stream = "\n".join([
        message("m1", "Read", {"file_path": root + "ATLAS.md"}),
        message("m2", "Bash", {"command": "grep -rn atlas src"}),
        message("m3", "Bash", {"command": "git status"}),
        message("m4", "Edit", {"file_path": root + "docs/X.md", "old_string": "a", "new_string": "b"}),
        message("m5", "Edit", {"file_path": root + "src/headless_pr_workflow/x.py", "old_string": "a" * 300, "new_string": "b"}),
        message("m6", "Read", {"file_path": root + "after.py"}),
    ])
    out = subprocess.run(
        ["jq", "-nrR", "--unbuffered", "--arg", "tok", "SECRET", "--arg", "max", "110", "-f", str(ROOT / "scripts" / "lib" / "session-tool-lines.jq")],
        input=stream, capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    assert len(out) == 6
    (result,) = parse(session_lines_from(out))
    assert result.count == 2


def session_lines_from(tool_lines):
    return ["Starting Claude Code (sonnet) for /implement #9; at most 110 turns", *tool_lines, "[SESSION] /implement #9 on sonnet: success"]


def run_tool(*args):
    return subprocess.run(
        ["python", "-m", "headless_pr_workflow.atlas_reading", "--root", str(ROOT), *map(str, args)],
        capture_output=True, text=True, cwd=ROOT, env={**__import__("os").environ, "PYTHONPATH": str(ROOT / "src")},
    )


def test_ac4_text_output_lists_sessions_count_and_median():
    result = run_tool(FIXTURE)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == [
        "#101 run dispatcher-job 5",
        "#102 run dispatcher-job excluded: no code edit",
        "counted sessions: 1",
        "median: 5",
    ]


def test_ac4_json_output_has_the_same_facts():
    data = json.loads(run_tool(FIXTURE, "--json").stdout)
    assert data["counted"] == 1 and data["median"] == 5
    assert data["sessions"][1] == {"issue": 102, "run": "dispatcher-job", "count": None, "excluded": "no code edit"}


def test_ac4_median_of_an_even_number_is_the_mean_of_the_two_middle_values():
    assert atlas_reading.median([1, 2, 4, 9]) == 3
    assert atlas_reading.median([5, 1, 3]) == 3
    assert atlas_reading.median([]) is None


def test_ac4_unreadable_log_exits_2_with_the_file_name():
    result = run_tool(ROOT / "tests" / "fixtures" / "atlas_reading" / "missing.log")
    assert result.returncode == 2
    assert "missing.log" in result.stderr


RECORD = ROOT / "docs" / "ATLAS-READING.md"
ROW = re.compile(r"^\| \[(\d+)\]\(https://github\.com/[^)]*/actions/runs/\d+\) \| #(\d+) \| (\d+) \|$", re.M)


def test_ac5_before_group_has_10_counted_rows_and_the_recorded_median():
    text = RECORD.read_text(encoding="utf-8")
    counts = [int(m.group(3)) for m in ROW.finditer(text)]
    assert len(counts) >= 10
    recorded = re.search(r"^Median: (\d+(?:\.\d+)?)$", text, re.M)
    assert recorded and float(recorded.group(1)) == statistics.median(counts)


def test_ac5_system_map_lists_the_record():
    assert "(ATLAS-READING.md)" in (ROOT / "docs" / "ATLAS.md").read_text(encoding="utf-8")
