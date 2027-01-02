"""Content assertions on .claude/commands/refine-story.md: mapping, follow-ups and catch-all issue rules."""

import re
from pathlib import Path
import pytest


ROOT = Path(__file__).resolve().parents[1]


def read(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


def section(text: str, heading: str, next_heading: str) -> str:
    start = text.index(heading)
    return text[start : text.index(next_heading, start)]


def test_refine_story_requires_mapping_in_standard_and_body_format() -> None:
    command = read(".claude/commands/refine-story.md")

    standard = section(command, "## Refinement Standard", "## Epic and Feature Requirements Mapping")
    assert "- Epic and Feature Requirements Mapping" in standard

    body_format = section(command, "## Issue Body Format", "## Final Reply Format")
    assert "## Epic and Feature Requirements Mapping" in body_format
    assert body_format.index("## Acceptance Criteria") < body_format.index(
        "## Epic and Feature Requirements Mapping"
    ) < body_format.index("## Command Surface")
    assert "Not in this story:" in body_format

    assert "each as exactly one of" in command
    assert "reference the criterion's number" in command
    assert "an entry under `Not in this story` with a reason" in command


def test_refine_story_requires_linked_follow_up_for_deferred_requirement() -> None:
    command = read(".claude/commands/refine-story.md")

    assert "deferred to #N" in command
    assert "A deferred requirement that an existing issue delivers links it" in command
    assert "hpw catch-all-issue create" in command
    assert "must be linked before the story moves to `Ready for implementation`" in command


@pytest.mark.parametrize("name", ["implement", "review", "refine-story", "refine-task", "refine-bug"])
def test_each_catch_all_creation_instruction_explains_the_kind_and_fallback(name: str) -> None:
    text = read(f".claude/commands/{name}.md")
    instructions = [line for line in text.splitlines() if "hpw catch-all-issue create" in line]
    assert instructions
    for instruction in instructions:
        assert "`--kind bug` for a defect" in instruction
        assert "`--kind task` for technical work that needs no user story" in instruction
        assert "tests, documentation or dependency updates" in instruction
        assert "the default story otherwise or when unclear" in instruction
        assert "the same lines and the chosen `type:` label" in instruction


def test_refine_story_requires_split_decision() -> None:
    command = read(".claude/commands/refine-story.md")

    assert "when the story adds a new script, a workflow step and docs together" in command
    assert "record a `Split decision:` line in `## Decisions`" in command
    assert "Split decision:" in section(command, "## Issue Body Format", "## Final Reply Format")


def test_refine_story_requires_cross_cutting_statements_in_story() -> None:
    command = read(".claude/commands/refine-story.md")

    assert (
        "time bounds, delivery guarantees and similar statements an executor needs "
        "must be copied into the story's Scope or Acceptance Criteria"
    ) in command


def test_refinement_pipeline_describes_the_same_rules() -> None:
    documentation = read("docs/REFINEMENT-PIPELINE.md")

    assert "## Epic and Feature Requirements Mapping" in documentation
    assert "`deferred to #N`" in documentation
    assert "must link an existing follow-up issue before the story moves to `Ready for implementation`" in documentation
    assert "records a `Split decision:` line in `## Decisions`" in documentation
    assert (
        "Time bounds, delivery guarantees and similar statements an executor needs "
        "must be copied into the story's Scope or Acceptance Criteria"
    ) in documentation


def test_refine_story_sources_epic_scope_from_spec_and_traces_every_ac() -> None:
    command = read(".claude/commands/refine-story.md")
    documentation = read("docs/REFINEMENT-PIPELINE.md")

    assert "Use the Epic issue body only as a legacy fallback when the Epic has no spec" in command
    assert "every acceptance criterion of the story must appear in the mapping" in command
    assert "name the Feature criterion it serves" in command
    assert "adds scope and is not allowed" in command
    assert "only as a legacy fallback when no spec exists" in documentation
    assert "names the Feature criterion it serves (ADR-009)" in documentation


# --- catch-all sort (#551) ---------------------------------------------------------

def _command(name: str) -> str:
    return (Path(__file__).resolve().parents[1] / ".claude" / "commands" / name).read_text(encoding="utf-8")


def test_catch_all_sort_command_carries_the_sort_rules() -> None:
    text = _command("catch-all-sort.md")
    assert "#$ARGUMENTS" in text
    assert "## Catch-all sort" in text
    step = text.split("## Catch-all sort", 1)[1].split("\n## ", 1)[0]
    assert "CATCH_ALL_FEATURE" in step and "src/headless_pr_workflow/catch_all.py" in step
    assert step.index("**Moved:**") < step.index("**Maintenance:**") < step.index("**Decided by a merged spec:**") < step.index("**Decision:**")
    assert "Moved adds no criterion" in step and "Keep `Found under:` and `Origin:`" in step
    assert "open Feature" in step and "open Epic with a merged spec" in step
    assert "Rewrite `Parent epic:`, `Feature group:` and the spec record" in step
    assert "without the PO" in step and "exactly one `prio:` and one `executor:` label" in step
    assert "`Type: decision` Blocked Declaration" in step and "body and its criteria stay unchanged" in step
    assert "### Catch-all sort — YYYY-MM-DD" in step
    for line in ("Catch-all sort: moved to #<feature> (F<k>.<m>)", "Catch-all sort: maintenance M<n>",
                 "Catch-all sort: decision M<n>", "decision general-line"):
        assert line in step
    assert "Catch-all sort: decided by spec <path> → <provision>" in step
    assert "M8 or M11" in step and "`M8`, `M11`" in step and "the allowed seven" in step
    assert "Decision-document PR: PO merge (ADR-011 item 5)" in step
    assert "Refinement continues as a story, task or bug of that Feature" in step
    assert "no `F<k>.<m>` criteria (not refined yet)" in step and "never a target" in step
    assert "starts no breakdown of the Feature" in step
    assert "Covering spec section: `specs/<epic>-<slug>/spec.md` → <section>" in step
    assert "Catch-all sort: moved to #<feature> (covering spec section)" in step
    pipeline = (Path(__file__).resolve().parent.parent / "docs" / "REFINEMENT-PIPELINE.md").read_text(encoding="utf-8")
    assert "Covering spec section: `specs/<epic>-<slug>/spec.md` → <section>" in pipeline
    assert "Catch-all sort: moved to #<feature> (covering spec section)" in pipeline
    assert "(a Moved issue skips)" not in pipeline
    assert "`type:story`, `type:task` or `type:bug`" in text
    assert "writes nothing and stops" in text


def test_catch_all_sort_command_writes_only_the_outcome() -> None:
    text = _command("catch-all-sort.md")
    writes = text.split("## Writes", 1)[1].split("\n## ", 1)[0]
    assert "`### Catch-all sort — YYYY-MM-DD` entry under `## Decisions`" in writes
    assert "`Parent epic:`, `Feature group:` and the spec record" in writes
    assert "`Type: decision` Blocked Declaration" in writes and "`hpw next-step render`" in writes
    assert "one Session Summary comment: `Command: catch-all-sort`" in writes
    assert "`Issue / PR: #<n>`" in writes and "`Catch-all sort: …` line" in writes and "`Next action:`" in writes
    assert "no other body section, no label and no `scripts/refine-check` gate, and refines nothing" in writes
    assert "Command: catch-all-sort" in text.split("## Session Summary", 1)[1]


def _decision_outcome() -> str:
    step = _command("catch-all-sort.md").split("## Catch-all sort", 1)[1].split("\n## ", 1)[0]
    return step.split("4. **Decision:**", 1)[1].split("Record the outcome where code can read it:", 1)[0]


def test_catch_all_sort_decision_offers_the_homes_in_order() -> None:
    text = _decision_outcome()
    options = [
        "- a) an existing open Epic with a merged spec, never the catch-all Epic:",
        "- b) a new Epic: a working title and a goal paragraph of at most five sentences;",
        "- c) close the issue as not planned.",
    ]
    positions = [text.index(option) for option in options]
    assert positions == sorted(positions)
    assert "an open `type:epic` issue other than the catch-all Epic (`CATCH_ALL_EPIC` in `src/headless_pr_workflow/catch_all.py`) whose merged spec passes `scripts/spec-check`" in text
    assert "a proposed Feature title and 1–3 draft Feature criteria, each one testable sentence with no `F<k>.<m>` id" in text
    assert "So a blocker has 3 options." in text and not re.search(r"\bd\)", text)
    assert "No option names spec #530 as a home." in text
    assert "`Recommendation:` names exactly one letter." in text
    assert "`docs/PROJECT-STATUS.md` → Declaration format (2–4 options, one line each in `Options:`)" in text
    assert "The issue body and its criteria stay unchanged." in text


def test_catch_all_sort_decision_renders_a_next_step_per_option() -> None:
    text = _decision_outcome()
    rule = "Every option's `Next step <letter>:` line is made by `hpw next-step render`"
    assert rule in text and "never by hand" in text.split(rule, 1)[1].split("\n", 1)[0]
    steps = text.split("**Next steps.**", 1)[1]
    assert '- a) `--command /spec --number <epic> --where "Claude Code or Codex"`' in steps
    assert "- b) `--command '/spec \"<working title>\"' --number <n> --where \"Claude Code or Codex\"`" in steps
    assert "then the PO replies `Home: #<epic>` with `/unblock` on #<n>" in steps
    assert '- c) `--command /unblock --number <n> --where "a reply on GitHub"`' in steps and not re.search(r"\bd\)", steps)
    assert "`<n>` is the catch-all issue's number." in steps


def test_catch_all_sort_decision_states_the_pick_and_recommendation_rules() -> None:
    text = _decision_outcome()
    pick = text.split("**How the proposed Epic is picked.**", 1)[1].split("\n\n", 1)[0]
    assert "the Epic named in `Found under:` when the finding is in that spec's area" in pick
    assert "names the most of the finding's files, commands or docs, lowest number on a tie" in pick
    assert "option a) is still listed with the closest Epic, and b) is recommended" in pick
    rec = text.split("**How the recommendation is chosen.**", 1)[1].split("\n\n", 1)[0]
    assert rec.startswith(" a) when the picked Epic's spec names the finding's area") and rec.index("Otherwise b).") > 0
    assert not re.search(r"\bd\)", rec)
    assert "c) when the finding no longer reproduces on `main` or another issue already covers it" in rec
    drafts = text.split("**Draft criteria and goal paragraph.**", 1)[1].split("\n\n", 1)[0]
    assert "only from the issue's `Reason`/Goal, its `Origin:` link and the picked spec's Goal" in drafts
    assert "a block after the declaration's fields, headed `Proposals (not scope):`" in drafts
    assert "only the PO's `/spec` session makes them scope" in drafts and "(ADR-009 item 4)" in drafts


def test_pipeline_doc_describes_the_catch_all_decision_options() -> None:
    doc = (Path(__file__).resolve().parents[1] / "docs" / "REFINEMENT-PIPELINE.md").read_text(encoding="utf-8")
    sort = doc.split("### Catch-all sort", 1)[1].split("\n### ", 1)[0]
    assert "The Decision declaration offers homes for the finding, in this order: a) an existing open Epic" in sort
    assert sort.index("b) a new Epic") < sort.index("c) closing the issue as not planned, so a blocker has 3 options")
    assert not re.search(r"\bd\)|\bDecision d\b", sort)
    assert "never #530" in sort and "`Recommendation:` names exactly one letter" in sort
    assert '`/spec "<working title>" <n>` in `Claude Code or Codex`' in sort


@pytest.mark.parametrize("name", ["refine-story.md", "refine-bug.md", "refine-task.md"])
def test_refine_commands_point_to_the_catch_all_sort_command(name: str) -> None:
    text = _command(name)
    step = text.split("## Catch-all sort", 1)[1].split("\n## ", 1)[0]
    assert ".claude/commands/catch-all-sort.md" in step
    assert "CATCH_ALL_FEATURE" in step and "src/headless_pr_workflow/catch_all.py" in step
    assert "continue from the latest entry" in step and "do not sort again" in step
    assert "When there is no entry" in step and "sort with the rules of `catch-all-sort.md`" in step
    assert "**Moved:**" not in step and "Moved adds no criterion" not in step
    assert text.index("## Catch-all sort") < text.index("## Core Instructions")


def test_pipeline_doc_names_the_catch_all_sort_and_check() -> None:
    doc = (Path(__file__).resolve().parents[1] / "docs" / "REFINEMENT-PIPELINE.md").read_text(encoding="utf-8")
    sched = (Path(__file__).resolve().parents[1] / "docs" / "commands" / "dispatcher-scheduler.md").read_text(encoding="utf-8")
    assert "### Catch-all sort" in doc and "`catch_all_sort`" in doc
    assert "Catch-all issues" in sched and "catch_all_sort" in sched
    assert "(not `/refine-task`)" not in doc
    assert "`/catch-all-sort <n>`" in doc.split("### Catch-all sort", 1)[1]
    assert "The scheduler needs no change" not in doc and "ordinary step-6 refinement candidate" not in doc
    assert "docs/commands/dispatcher-scheduler.md" in doc.split("### Catch-all sort", 1)[1]
    assert "`/refine-task`" in sched.split("Catch-all issues", 1)[1]
    for text in (doc.split("### Catch-all sort", 1)[1], sched):
        assert "Moved, Maintenance, Decided by a merged spec" in text or "Moved**" in text
    section = doc.split("### Catch-all sort", 1)[1]
    assert "**Decided by a merged spec**" in section and "M11" in section
    assert "`Deciding provision:`" in section and "`Part:`" in section


def _sort_texts() -> dict[str, str]:
    root = Path(__file__).resolve().parents[1]
    command = _command("catch-all-sort.md")
    pipeline = (root / "docs" / "REFINEMENT-PIPELINE.md").read_text(encoding="utf-8").split("### Catch-all sort", 1)[1].split("\n### ", 1)[0]
    return {"catch-all-sort.md": command.split("## Catch-all sort", 1)[1].split("\n## Applies to", 1)[0], "REFINEMENT-PIPELINE.md": pipeline}


@pytest.mark.parametrize("name", ["catch-all-sort.md", "REFINEMENT-PIPELINE.md"])
def test_sort_texts_name_decided_by_a_merged_spec_with_no_po_reply(name: str) -> None:
    # Issue #1166 AC 1, AC 4 and AC 6: outcome 3 is Decided by a merged spec, on pinned evidence, with no PO one-off.
    text = _sort_texts()[name]
    assert text.index("**Moved") < text.index("**Maintenance") < text.index("**Decided by a merged spec") < text.index("**Decision")
    assert "not allowed maintenance" in text and "whose every part a current criterion or decision of a merged Epic spec requires" in text
    assert "Deciding provision: [`specs/<n>-<slug>/spec.md`](https://github.com/<owner>/<repo>/blob/<40-hex commit>/specs/<n>-<slug>/spec.md) at `<commit>` → <provision>" in text
    assert "`E<n>` or `Decisions \"<decision heading>\"`" in text
    assert "Part: <part of the finding> — <provision>: <how it requires this part>" in text
    assert "F1.4 of the catch-all Feature" in text and "Decision-document PR: PO merge (ADR-011 item 5)" in text
    assert "Catch-all sort: decided by spec <path> → <provision>" in text
    assert "a partial match" in text and "a change not merged yet" in text and "a decision superseded before refinement" in text
    assert "a part no provision requires" in text and "ends in Decision" in text
    for gone in ("one-off", "One-off", "PO one-off:", "Deciding spec:", "issuecomment", "DECISION_BLOCKER_PO_LOGIN"):
        assert gone not in text, gone
    assert not re.search(r"\bDecision d\b|\bd\)", text)
    assert "The check reads no comment and no PO reply." in text
    assert "`missing`" in text or "`missing: …`" in text


def test_scheduler_names_the_new_sort_outcome() -> None:
    sched = read("docs/commands/dispatcher-scheduler.md")
    assert "Moved, Maintenance, Decided by a merged spec or Decision" in sched and "PO one-off" not in sched


@pytest.mark.parametrize("name", ["refine-story.md", "refine-bug.md", "refine-task.md"])
def test_refine_commands_recheck_the_cited_provisions(name: str) -> None:
    # Issue #1166 AC 5: the three refine commands reread each cited provision on main and sort again on any change.
    step = _command(name).split("## Catch-all sort", 1)[1].split("\n## ", 1)[0]
    assert "When that latest entry is Decided by a merged spec (it has `Deciding provision:` lines), reread each cited provision in the current `main` spec before any issue body write" in step
    assert "when a provision changed, was removed or superseded, or no longer requires a part, sort again with `.claude/commands/catch-all-sort.md` and never refine on the old entry" in step
    assert "PO one-off" not in step and "PO reply" not in step
    paragraphs = {_command(n).split("## Catch-all sort", 1)[1].split("\n## ", 1)[0] for n in ("refine-story.md", "refine-bug.md", "refine-task.md")}
    assert len(paragraphs) == 1


@pytest.mark.parametrize("name", ("refine-story", "refine-bug", "refine-task"))
def test_refine_commands_state_the_size_gate(name: str) -> None:
    command = read(f".claude/commands/{name}.md")

    assert "## Files affected" in command
    assert "More than 10 distinct paths, or more than 5 distinct `tests/` paths" in command
    assert "Split decision: keep together because <reason>" in command
    assert "at least `executor:claude-code-sonnet`" in command
    assert "at most 3 listed paths" in command
    assert "taking the stronger minimum" in command


def test_lens_and_pipeline_state_the_same_thresholds() -> None:
    lens = read(".claude/commands/refinement-lenses/token-economics.md")
    pipeline = read("docs/REFINEMENT-PIPELINE.md")

    assert "more than 10 distinct files, or more than 5 distinct `tests/` files" in lens
    assert "at most 3 listed files" in lens
    assert "stronger minimum" in lens
    for text in (pipeline,):
        assert "more than 10 distinct paths or more than 5 distinct `tests/` paths" in text
        assert "more than 3 listed paths" in text
        assert "stronger minimum" in text
        for check_id in ("files_affected", "size_split", "haiku_limit"):
            assert check_id in text


@pytest.mark.parametrize("name", ("refine-story", "refine-bug", "refine-task"))
def test_refine_commands_state_the_orchestration_executor_rule(name: str) -> None:
    command = read(f".claude/commands/{name}.md")

    assert "`flow:orchestration` or `cp:critical-path`" in command
    assert "exactly the label `executor:claude-code-opus`" in command
    assert "`orchestration_executor`" in command
    assert "taking the stronger minimum" in command
    assert "#367" not in command


def test_pipeline_and_lens_state_the_orchestration_executor_rule() -> None:
    pipeline = read("docs/REFINEMENT-PIPELINE.md")
    lens = read(".claude/commands/refinement-lenses/token-economics.md")

    assert "`orchestration_executor`" in pipeline
    assert "exactly `executor:claude-code-opus`" in pipeline
    assert "#367" not in pipeline
    assert "`orchestration_executor`" in lens and "`executor:claude-code-opus`" in lens


@pytest.mark.parametrize("name", ("refine-story", "refine-bug", "refine-task"))
def test_refine_commands_classify_before_choosing_the_executor(name: str) -> None:
    command = read(f".claude/commands/{name}.md")

    body_format = section(command, "## Issue Body Format", "## Goal")
    assert "Workflow orchestration: <yes|no> — <reason>\nCritical path: <yes|no> — <reason>\n" in body_format
    assert "Critical path: yes/no" not in command
    assert "`workflow_classification`" in command
    assert "assess two questions independently" in command
    assert "a `no` for one never decides the other" in command
    assert '`flow:orchestration` ("Coordinates workflow state or next action")' in command
    assert '`cp:critical-path` ("On the critical path to safe merge automation")' in command
    assert "The `Critical path:` line is that label classification and nothing else" in command
    assert "never in `Critical path:`" in command
    assert "a missing label is not a negative classification" in command
    assert "#791" not in command
    # Classification, then labels, then the executor.
    order = [command.index(text) for text in (
        "- Workflow classification (", "- Labels follow the classification:", "- Orchestration rule (")]
    assert order == sorted(order)

    labels = section(command, "## Label Handling", "## Dependency Handling")
    assert "Set `flow:orchestration` and `cp:critical-path` from the `Workflow orchestration:` and `Critical path:` lines" in labels
    assert "never read a missing label as a `no`" in labels


def test_pipeline_adapters_and_lens_state_the_classification_contract() -> None:
    pipeline = read("docs/REFINEMENT-PIPELINE.md")
    adapters = read("docs/ADAPTERS.md")
    lens = read(".claude/commands/refinement-lenses/token-economics.md")

    for text in (pipeline, adapters):
        assert "`workflow_classification`" in text
        assert "`Workflow orchestration: <yes|no> — <reason>`" in text
        assert "`Critical path: <yes|no> — <reason>`" in text
        assert "in either direction" in text
        assert "not rechecked" in text or "never rechecks" in text
    assert "then it sets the trigger labels to match, and only then chooses the executor" in pipeline
    assert "The `Critical path:` line means the label classification only" in pipeline
    assert "it never rechecks or relabels issues refined before it merged" in pipeline
    assert "`orchestration_executor` stays label-based" in pipeline
    assert "### Workflow classification decides the trigger labels before the executor" in adapters
    assert "`workflow_classification`" in lens and "do not read a missing label as a negative classification" in lens


def test_catch_all_sort_resume_of_an_answered_home_blocker() -> None:
    # Issue #1010 (F14.4, F14.5): the resume records the answer, names the next step per option and moves the issue.
    resume = section(_command("catch-all-sort.md"), "## Resume of an answered home blocker", "## Applies to")
    record = resume.split("**Record the answer.**", 1)[1].split("\n- **", 1)[0]
    assert "recorded under `## Decisions` as a decision entry" in record
    assert all(part in record for part in ("YYYY-MM-DD", "link to the PO's reply", "**Chosen:**", "**Rejected:**"))
    assert "No answer is written as a scope change of spec #530" in record
    steps = resume.split("**Next action per option.**", 1)[1].split("\n- **", 1)[0]
    assert "made by `hpw next-step render`, never by hand" in steps and 'never reads "Needs PO decision"' in steps
    a, b, c = (steps.split(f"`Decision {x}`:", 1)[1].split("\n", 1)[0] for x in "abc")
    assert "`Decision d`" not in resume
    assert '`--command /spec --number <epic> --where "Claude Code or Codex"' in a
    assert '`--command "review and merge the spec PR" --number <pr> --where "a reply on GitHub"' in a
    assert "`--command '/spec \"<working title>\"' --number <n>" in b and "`Home: #<epic>` with `/unblock`" in b
    assert "while that Epic's spec PR is open, the review and merge of the spec PR" in b
    assert "closes the issue as not planned" in c and "Session Summary" in c
    move = resume.split("**Move after the home spec merges.**", 1)[1]
    assert "has merged since the answer" in move and "record is `current`" in move and "sorts the issue Moved" in move
    assert "rewrites `Parent epic:`, `Feature group:` and the spec record, keeps `Found under:` and `Origin:`" in move
    assert "``Covering spec section:" in move and "`Answered blocker: <https link to the Blocked Declaration>`" in move
    assert "#911" in move and "`home-epic-not-refined #<epic>`" in move


def test_scheduler_and_facts_docs_describe_the_home_epic_hold() -> None:
    scheduler, facts = read("docs/commands/dispatcher-scheduler.md"), read("docs/commands/dispatcher-facts.md")
    assert "| `home-epic-not-refined #<n>` |" in scheduler and "`waits_for_spec.spec_epic`" in scheduler
    assert "`spec_epic` (issue #1010)" in facts
    assert "Resume of an answered home blocker" in read("docs/REFINEMENT-PIPELINE.md")


FINDS_AND_MAY_REQUIRE = (
    "`scripts/refine-check` finds the test files that import or run a changed file, directly or through a `tests/` helper, "
    "and fails when the `Run-only test files: <N>` line is missing, repeated or differs from their number; it may also require a test file that only names a changed file outside the two "
    "ordinary cases below (an allowed false alarm, no review blocker)"
)


@pytest.mark.parametrize("name", ("refine-story", "refine-bug", "refine-task"))
def test_refine_commands_list_the_test_files_that_run_the_change(name: str) -> None:
    command = read(f".claude/commands/{name}.md")

    assert "lists the files the story edits; the line `Run-only test files: <N>`" in command
    assert "directly or through a fake" in command
    assert "Only the listed paths count toward the 10-file and 5-test-file limits" in command
    assert "count toward the 3-file Haiku limit only" in command
    assert "at most 3 listed paths plus the run-only number" in command
    assert "(runs `<changed path>`)" not in command
    assert "`run_only_tests`" in command
    assert FINDS_AND_MAY_REQUIRE in command
    for removed in ("finds only test files that import a changed module", "list by hand", "lists by hand", "until #1097 merges"):
        assert removed not in command
    assert "`read_text`, `read_bytes` or `open` (this list is complete)" in command


def test_pipeline_and_lens_list_the_test_files_that_run_the_change() -> None:
    pipeline = read("docs/REFINEMENT-PIPELINE.md")
    lens = read(".claude/commands/refinement-lenses/token-economics.md")

    assert FINDS_AND_MAY_REQUIRE in lens
    for text in (pipeline, lens):
        assert "lists the files the story edits; the line `Run-only test files: <N>`" in text
        assert "directly or through a fake" in text
        assert "(runs `<changed path>`)" not in text
    assert "count toward the 3-file Haiku limit only" in pipeline
    assert "`run_only_tests`" in pipeline
    assert FINDS_AND_MAY_REQUIRE in pipeline
    for text in (pipeline, lens):
        for removed in ("finds only test files that import a changed module", "list by hand", "lists by hand", "until #1097 merges"):
            assert removed not in text
    assert "`read_text`, `read_bytes` or `open` (this list is complete)" in pipeline
    assert "The 10 and 5 limits count the list; the 3-file Haiku limit counts the list plus that number" in lens
