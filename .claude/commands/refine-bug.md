Act as the Tech Lead (`docs/ROLES.md`) with GitHub access.

Refine the following GitHub bug issue until it meets the project's refinement standard.

Repository:
LauraMardones/headless-pr-workflow

Issue:
#$ARGUMENTS

Do not implement code.

Follow the `## Tech Lead rules` in `.claude/commands/refine.md`: spec lookup and check, no refinement without a merged spec, the spec record, decision blockers instead of questions to the PO, resume after `/unblock`, lens questions and usage findings. Follow them before any issue write. Ask the PO nothing in the session.

## Catch-all sort

The sort rules are in `.claude/commands/catch-all-sort.md`; they are not copied here. When the issue's `Feature group:` equals `CATCH_ALL_FEATURE` (`src/headless_pr_workflow/catch_all.py`) and its `## Decisions` already has a `### Catch-all sort — YYYY-MM-DD` entry, continue from the latest entry and do not sort again. When that latest entry is Decided by a merged spec (it has `Deciding provision:` lines), reread each cited provision in the current `main` spec before any issue body write; when a provision changed, was removed or superseded, or no longer requires a part, sort again with `.claude/commands/catch-all-sort.md` and never refine on the old entry (the `catch_all_sort` check of `scripts/refine-check` is the gate behind this). When there is no entry (a manual `/refine`, or the answer to a sort decision blocker after `/unblock`), sort with the rules of `catch-all-sort.md` before any issue body write. Otherwise skip this step. After Moved, a closed-Epic M1 decision is made only through `hpw catch-all-m1 <facts-file> --json` and its output is applied as returned (`.claude/commands/catch-all-sort.md` → Catch-all sort, outcome 2): the Tech Lead interprets the spec text and supplies the facts, never the result; an open-Epic or non-M1 finding follows the unchanged rules.

## Core Instructions

- Fetch the current GitHub issue title, body, labels, linked epic, task lists, dependencies, and relevant comments.
- Inspect relevant repository docs before changing the issue.
- Update the GitHub issue body directly with the refined bug report.
- Do not only return the refined report in chat.
- GitHub must remain the source of truth.
- Preserve useful existing issue content, but reorganize it into the project bug format.
- Do not discard prior decisions, constraints, dependencies, or context unless clearly obsolete.
- If something appears obsolete, move it to Notes instead of deleting it silently.
- If you do not have permission or tooling to update GitHub, stop and say exactly what is missing.

## Outcome

Refinement writes no board status and no status line in the issue body. The outcome is a fact in the Session Summary, as `Next action:`:

- `Next action: Ready for implementation`: the contract is clear, `refine-check` passed and no hard dependency is open.
- `Next action: Refined; blocked by #X`: the contract is clear and `refine-check` passed, but hard dependencies are still open.
- `Next action: Needs PO decision — <next step>`: a decision blocker is declared on the issue. `<next step>` is the step rendered by `hpw next-step render --command /unblock --number <n> --where "a reply on GitHub" --then "the dispatcher's next run starts `/refine <n>`"` without its leading `Next step: `: the PO replies on GitHub on the issue with `Decision <letter>` and a line `/unblock`.
- `Next action: <next step>`, with no "Needs PO decision", after the PO's answer when the next step is still the PO's, because the answer changes scope (ADR-009 item 5): with no spec PR open, the step rendered with `--command /spec --number <epic> --where "Claude Code or Codex" --then "the PO merges the spec PR and the next `/refine <n>` resumes"`; with the spec PR open, the step rendered with `--command "review and merge the spec PR" --number <pr> --where "a reply on GitHub" --then "the next `/refine <n>` resumes"`, the PO's review and merge of spec PR #<pr> on GitHub.

Never report `Ready for implementation` while hard dependencies are still unresolved.

## Refinement Standard

Refinement is complete when the issue has:

- clear Goal (what the fix must achieve)
- clear Defect Description with steps to reproduce, expected behavior, and actual behavior
- Severity and Impact assessment
- Environment information
- Scope of the fix
- Out of Scope
- testable Acceptance Criteria (the bug no longer reproduces + regression test exists). Criteria-writing rules (`docs/CRITERIA-WRITING.md`): write a separate criterion for each outcome that can pass or fail on its own; write an evidence plan for each new or changed criterion before work starts, on a nested `**Verified by:**` line in the form `Setup: …; Pass: …; Evidence: …`. A new or changed criterion without a non-blank line fails the `verification_line` check; an unchanged one is left alone. A scope change of a criterion after work started follows the normal path (`/spec` for an Epic criterion, ADR-009 item 5), not a silent edit. Form: `- [ ] **AC <n>** (serves F<k>.<m>) — text`, then a nested `  - **Verified by:** Setup: …; Pass: …; Evidence: …` line under `## Acceptance Criteria`.
- Epic and Feature Requirements Mapping (see the section of that name below)
- the spec record line and a `Feature group: #<n>` line
- Dependencies split into Hard depends on and Soft depends on
- Assumptions
- Risks / Blockers
- Open Questions, if any remain
- Technical Notes with relevant files, commands, or policy surfaces
- Test Expectations including regression test requirement
- Documentation Impact
- Definition of Done
- clear command surface if the bug affects the CLI
- clear JSON output, human-readable output, and exit-code behavior if it affects a command

## Epic and Feature Requirements Mapping

Every refined Bug carries a `## Epic and Feature Requirements Mapping` section, so the implementer builds and the reviewer judges the same scope.

- Read the parent Epic's merged `specs/<n>-*/spec.md` (success criteria, requirements) as the approved scope (ADR-008), and the parent Feature's issue body. Use the Epic issue body only as a legacy fallback when the Epic has no spec; never take requirements from it when a spec exists, because it is only an index.
- List each Epic or Feature requirement that applies to the bug, each as exactly one of:
  - covered by an acceptance criterion: reference the criterion's number (`AC 2`);
  - an entry under `Not in this bug` with a reason: `deferred to #N` when another issue will deliver it, or `not applicable` with the reason.
- Trace both ways (ADR-009): every acceptance criterion of the bug must appear in the mapping and name the Feature criterion it serves (`F1.1`); a bug criterion without a Feature parent, or mapped directly to an Epic criterion, adds scope and is not allowed. Epic criteria are reached through the Feature criteria.
- Point to the requirement in one line; do not restate the Epic spec in the bug.
- Record a deliberately uncovered Epic requirement under `Not in this bug`, so a reviewer does not rediscover it as a blocker.
- A deferred requirement that an existing issue delivers links it (`deferred to #N`). If none exists, the follow-up is a catch-all issue made with `hpw catch-all-issue create --repo <owner/repo> --found-under <epic number of this bug> --origin <https link to this bug> --title <text> --reason <text>` (`Found under:` the Epic of the bug being refined, `Origin:` linking it). Use `--kind bug` for a defect, `--kind task` for technical work that needs no user story (for example tests, documentation or dependency updates), and the default story otherwise or when unclear. Where `gh` is unavailable, the GitHub plugin creates the issue with the same lines and the chosen `type:` label, and the Session Summary says the helper could not run. If the catch-all issue cannot be made, raise a `Type: decision` Blocked Declaration. The follow-up must be linked before the bug moves to `Ready for implementation`.
- Cross-cutting check: time bounds, delivery guarantees and similar statements an executor needs must be copied into the bug's Scope or Acceptance Criteria, not only referenced in the mapping.
- Split check: when the bug adds a new script, a workflow step and docs together, record a `Split decision:` line in `## Decisions` (`Split decision: split into #A, #B` or `Split decision: keep together because ...`).
- Size gate (`scripts/refine-check` checks `files_affected`, `size_split`, `file_size_plan` and `haiku_limit`): write a `## Files affected` section listing individual repository-relative file paths, one per list item (no directories or globs). `## Files affected` lists the files the story edits; the line `Run-only test files: <N>` below the list (one line, not a list item) gives the number of test files that import a changed module or run a changed script, directly or through a fake (a `tests/` helper the test imports), and that the list does not name. Only the listed paths count toward the 10-file and 5-test-file limits; the run-only test files count toward the 3-file Haiku limit only. `scripts/refine-check` checks this with `run_only_tests`: `scripts/refine-check` finds the test files that import or run a changed file, directly or through a `tests/` helper, and fails when the `Run-only test files: <N>` line is missing, repeated or differs from their number; it may also require a test file that only names a changed file outside the two ordinary cases below (an allowed false alarm, no review blocker). A test that only names a changed file or reads its text is not required in two ordinary cases: the path is only text in a test file that starts no program and loads no file, or the test reads the file with `read_text`, `read_bytes` or `open` (this list is complete). More than 10 distinct paths, or more than 5 distinct `tests/` paths, requires a split, or a `Split decision: keep together because <reason>` line in `## Decisions` and at least `executor:claude-code-sonnet`. `executor:claude-code-haiku` is allowed only for at most 3 listed paths plus the run-only number, none read word for word by a test (a test that compares full file content or required literal text, or a path a test source references, counts; mark a declared verbatim read in the item, e.g. `` - `docs/X.md` (read verbatim by tests/test_x.py) ``). A listed counted file over the file-size warning limit (`src/headless_pr_workflow/file_size.py`, counted files from `.hpw/file-size.json`) needs a size plan, checked by `file_size_plan`: one line per file in `## Scope`, `Size plan: <path>` then exactly one of `adds <N> lines` (the file stays at or under the stop limit), `split by this story into <path>[, <path>...]` (each created path also listed under `## Files affected`) or `split first in #<n>` (`#<n>` under `Hard depends on:`); a file over the stop limit passes by a split, or by `Size plan: <path> adds 0 lines because <reason>`, where the reason says why the change is small enough not to need a split; the reason is judged at refinement and in review, and a larger rewrite inside the file needs a split even when it adds no lines.
- Dispatcher shell size: When `## Files affected` lists a counted dispatcher shell file, `shell_size_gate` requires a line in Scope or Definition of Done containing `counted dispatcher shell files do not grow`, or a line starting with `Shell lines removed:` that describes what is removed and names at least one listed counted file. Both forms are case-insensitive and may be list items.
- Decision-document PR (`scripts/refine-check` checks `decision_document_pr`): when `## Files affected` lists a decision document (a path under `specs/<number>-<slug>/` or a `docs/decisions/ADR-*.md` file), write the line `Decision-document PR: PO merge (ADR-011 item 5)` under `## Decisions`, because only the PO merges a PR that changes one. When the decision-document change goes in its own PR instead, leave its path out of `## Files affected`, write `Decision-document PR: separate PR — <issue or PR #n>` under `## Decisions` and name that issue or PR under `## Dependencies`.
- Session fit (the normal-flow trial's `session-fit` check, `docs/NORMAL-FLOW-TRIAL.md`): write one line `Session fit: <reason the scope and reading fit the configured budget>` under `## Technical Notes`, naming why the listed files and the reading fit the configured session bounds (`AGENT_MAX_TURNS`, `AGENT_MAX_WALLCLOCK_SECONDS`). Its `/implement` start is recorded on #160 as an exclusion (`no session-fit reason`) when the line is missing; the dispatcher still starts it, never skips it.
- Workflow classification (`scripts/refine-check` checks `workflow_classification`): before choosing the executor, assess two questions independently from the bug's scope and write each as one header line, `Workflow orchestration: <yes|no> — <reason>` and `Critical path: <yes|no> — <reason>`, each exactly once, the value `yes` or `no` and a short scope-based reason after the dash. Workflow orchestration means the label `flow:orchestration` ("Coordinates workflow state or next action"); critical path means the label `cp:critical-path` ("On the critical path to safe merge automation"). They are separate conditions: a `no` for one never decides the other. The `Critical path:` line is that label classification and nothing else; lane- or Epic-specific dependency ordering (what must merge first) goes under `Parallel lane:` or `## Dependencies`, never in `Critical path:`.
- Labels follow the classification: apply `flow:orchestration` when `Workflow orchestration: yes` and `cp:critical-path` when `Critical path: yes`, and remove either label when its line says `no`. `workflow_classification` fails a missing or duplicate line, a value other than yes or no, a missing reason, or a line that disagrees with its label in either direction; a missing label is not a negative classification. It does not run on Epics and Features, and issues refined before it merged are not rechecked; a re-refinement adds the two lines.
- Orchestration rule (`scripts/refine-check` checks `orchestration_executor`): then choose the executor from the labels. A story, task or bug labelled `flow:orchestration` or `cp:critical-path` (either label is enough, so a `yes` on either line) gets exactly the label `executor:claude-code-opus`; with both lines `no` the size gate and the other executor rules decide. Epics and Features carry no `executor:` label. It combines with the size gate by taking the stronger minimum; neither rule lowers the other.

## Open Questions Format

Questions for the PO are not written here for the PO to answer in the session. A product question becomes a `Type: decision` Blocked Declaration posted on the issue (`.claude/commands/refine.md` → Tech Lead rules → Decision blockers), after the search for an existing answer in `docs/PROJECT-STATUS.md`, `docs/decisions/ADR-*.md`, `docs/HEADLESS-PR-WORKFLOW.md`, other relevant `docs/*.md`, and the parent Epic's and Feature's `## Decisions` sections. If an existing answer is found, record and follow it instead of escalating. The affected acceptance criterion stays unchanged while the blocker is open. As in `.claude/commands/refine.md` → Tech Lead rules → Decision blockers, facts lines: for every Blocked Declaration you post, whatever its type, run `hpw blocker facts --repo <owner/repo> --issue <n>` (with `<n>` the issue the blocker is about; on a PR, the issue it blocks) and write its `Feature:`, `Epic:` and `Found under:` lines right after `Blocks:`; a fact printed as `unknown` or `none` is written as printed and the declaration is still posted. Effect on Epic: for a `Type: decision` declaration, write `Effect on Epic:` right after `Recommendation:`, with the Epic of the fourth line of the command's output and one `<letter>) <effect on the Epic's goal>; <effect on when the Epic can close>` line for every option letter of `Options`, in that order, also for an option that is not recommended. The effect goes into the blocker comment; it is not recorded in a Feature's or Epic's `## Decisions`.

Its next steps follow `docs/PROJECT-STATUS.md` → Declaration format: one `Next step <letter>:` line per option, in the order of `Options`, each made with `hpw next-step render --command <command> --number <n> --where <where> --then <outcome>`, never by hand; it names the command with its number, where to run it and what happens afterwards. An option that changes scope or an acceptance criterion names `/spec <epic number>` in `Claude Code or Codex`; any other option names the `/unblock` reply (a reply on GitHub), then the command the flow resumes with.

The `## Open Questions` section of the issue body lists the link to each blocker comment while the issue is blocked, and reads `None.` before it moves to `Ready for implementation` (`scripts/refine-check` fails `open_questions` otherwise).

## Decisions Format

When a decision blocker is answered by the PO's `/unblock` reply, or the Tech Lead settles a technical or delegated choice (label, executor, slicing, technical approach), record it under Decisions with the chosen option, rejected alternatives, date and comment link (when answered by the PO). Do not delete rejected options — they are part of the record. If a decision reverses a prior decision, add a new entry rather than editing the old one.

Each decision must be structured as:

```md
### [Decision title] — YYYY-MM-DD
**Chosen:** [Option name] — [brief reason in plain language]
**Rejected:** [Option name] — [brief reason why not]
```

## Label Handling

- Inspect existing repository labels first.
- Use only existing GitHub labels from the repository.
- Set `flow:orchestration` and `cp:critical-path` from the `Workflow orchestration:` and `Critical path:` lines (Workflow classification above), each on its own; never read a missing label as a `no`.
- Do not invent new labels.
- Apply existing labels for type (bug), priority, area, flow, and status when the correct label is clear.
- If the correct existing label is unclear, the Tech Lead chooses among the existing labels and records the choice under `## Decisions`; a choice that needs a product decision becomes a `Type: decision` Blocked Declaration.

## Dependency Handling

- Refinement may happen before hard dependencies are resolved.
- Hard dependencies block implementation, not necessarily refinement.
- If a dependency may change the command surface, output shape, or policy decision, state the assumption explicitly:
  `Dependency contract assumed: ...`
- If the story must be revalidated after a dependency closes, write:
  `Revalidate after dependency closes: yes`
- If a label, epic link or dependency is missing, the Tech Lead settles it and records it under `## Decisions`; a missing business decision becomes a `Type: decision` Blocked Declaration instead of a guess.

## Issue Body Format

Update the issue body to this structure:

```md
Parent epic: #{EPIC_NUMBER} {EPIC_TITLE}
Feature group: #{FEATURE_NUMBER} {FEATURE_TITLE}
Parallel lane: {LANE}
Workflow orchestration: <yes|no> — <reason>
Critical path: <yes|no> — <reason>
Severity: critical | high | medium | low
Spec: [`specs/{EPIC_NUMBER}-{slug}/spec.md`]({blob link at the commit}) at `{commit}`

## Goal

What the fix must achieve.

## Defect Description

**Steps to reproduce:**
1. ...
2. ...
3. ...

**Expected behavior:**
...

**Actual behavior:**
...

**Environment:**
- OS / platform: ...
- Version / commit: ...
- Relevant config or flags: ...

## Impact

Who and what is affected. Data loss, incorrect output, blocked workflow, etc.

## Scope

- What the fix covers.

## Out of Scope

- What should not change as part of this fix.

## Acceptance Criteria

- The defect no longer reproduces following the steps above.
- A regression test exists that would have caught this bug.
- ...

## Epic and Feature Requirements Mapping

- {Feature criterion or requirement, one line} → AC {n}
- AC {n} serves {Feature criterion, e.g. F1.1} (every AC is listed)

Not in this bug:

- {requirement} — deferred to #N: {reason}
- {requirement} — not applicable: {reason}

## Command Surface

If relevant:

- `hpw <command> <target> --repo <owner/repo>`
- flags:
  - `--json`
  - ...
- exit codes:
  - `0` when ...
  - non-zero when ...

## Output Contract

If relevant:

JSON output includes:

- ...

Human-readable output includes:

- ...

## Test Expectations

- Regression test that reproduces the original defect before the fix.
- ...

## Documentation Impact

- ...

## Dependencies

Hard depends on:

- #X ...

Soft depends on:

- #Y ...

## Dependency Contract Assumed

If relevant:

- ...

Revalidate after dependency closes: yes/no

## Assumptions

- ...

## Risks / Blockers

- ...

## Open Questions

- <link to each decision blocker comment, or `None.`>

## Decisions

...

## Files affected

- `path/to/file` (one individual repository-relative path per item)

## Technical Notes

- Relevant files:
  - `src/...`
  - `tests/...`
- Reuse existing helpers:
  - ...
- Avoid:
  - ...

## Definition of Done

- Bug no longer reproduces following the steps above.
- Regression test added and passing.
- No unintended side effects on related commands or output contracts.
- PR reviewed and merged.
- ...
```

## Refinement Completeness Gate (mandatory)

The last step of every refinement, is the deterministic check; the model is not the judge of its own completeness.

- Run `python3 scripts/refine-check --issue <n> --repo LauraMardones/headless-pr-workflow`. It re-reads the issue and checks the `type:`, `executor:` and `prio:` labels, open hard dependencies, the required body sections, open questions and parent references. It reads no board.
- Run it on every refinement, including a re-refinement of an issue that is already `Ready for implementation`.
- Only exit `0` permits reporting `Refined` or `Ready for implementation`. Exit `1` (a named check failed) or exit `2` (the issue, labels or dependencies could not be read) forbids it.
- On a non-zero exit: fix what can be fixed and re-run the check; if a failure remains, list the failing checks as blockers and do not report `Next action: Ready for implementation` or `Refined`.
- `executor:` label rule: a `type:story`, `type:task` or `type:bug` issue carries exactly one existing `executor:` label (`docs/PROJECT-STATUS.md`); a `type:epic` or `type:feature` issue needs none. Apply it before the check, choosing among the repository's existing labels.
- Any statement about labels in the reply or the Session Summary comes from the check output, not from memory or from the issue text.
- The Session Summary `Checks run:` line carries the result: `refine-check — pass`, or `refine-check — fail: <check-ids>` / `refine-check — unreadable`. `none` is not valid for a refinement that reports a status.

## Final Reply Format
After updating GitHub, reply only with:

- Issue URL
- Next action: Ready for implementation, Refined; blocked by #X, `Needs PO decision — <next step>`, or the PO's next step after an answer (`.claude/commands/refine.md` → Tech Lead rules → PO next step)
- Summary of what changed
- Labels changed
- Remaining hard dependencies
- Remaining Open Questions

