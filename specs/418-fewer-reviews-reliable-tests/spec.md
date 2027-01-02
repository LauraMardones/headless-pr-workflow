# Epic #418: Fewer review rounds and reliable tests

**Epic issue:** #418
**Milestone:** M6 Autonomous Execution

## Goal

A story costs less to deliver. Today the PO's subscription allowance and time go to work that ships nothing:

- review and fix rounds that find the same kinds of failure one at a time (about 67 Codex P1 findings in 10 of the 20 PRs #309–#355, analysis of 2026-10-15);
- implementation sessions that end at the turn limit (#315: about 90 % of its cost);
- stories too large for one session, or given too weak an executor: refinement checks what kind of files a story changes, not how many, and picks the executor by kind of work only (#545: #478 changed more than 50 files and its first session failed; #479 got `executor:claude-code-haiku` for a document that tests read word for word);
- a size count that misses the tests a change breaks: the size rule counts only the files a story edits, so #712 passed it with 10 files and 4 test files, then three other test files that run the changed worker broke (25 CI failures), two sessions ended at the turn limit and the story was split (#738);
- a test result that cannot be trusted: local Windows runs fail for reasons unrelated to the change, and the shell tests in `tests/*.sh` never run in CI, so a broken test merged green after #390;
- process text that asks for a local test run that agents no longer make: `/implement` and `AGENTS.md` → Running Tests require focused tests before the push and a `--deviation` when they are skipped, so every implementation handoff carries a deviation line that only says the text is out of date (#799).

A reviewer can miss a failed outcome when it shares a verdict with one that passed. In [the original E4 of #306](https://github.com/LauraMardones/headless-pr-workflow/blob/d6c65adc2719928f4cad4050dc3255c10b9e2493/specs/306-spec-merge-to-ready-stories/spec.md#acceptance-criteria), the scheduler could refill the buffer correctly and still admit an unrefined story. Reviewers need to know what proves each result before work starts (#1146, #1147).

For whom: the PO, whose allowance is the binding resource. Why now: Epic #160 closes on its proof, and this work left it on 2026-11-01. It is not pulled until it has an Epic.

## Scope

In:

- A repeatable measure of review and fix rounds per PR, from GitHub data (#369).
- A rule that gives orchestration and critical-path stories a stronger implementer, with its cost trade-off recorded (#367).
- Shared, tested dispatcher building blocks for verified GitHub writes, markers and saved state, and an ADR on where dispatcher logic lives (#368).
- The cause of implementation sessions that end at the turn limit, and a fix for the main cause (#401).
- During a dispatcher-started `/implement` session, the session itself is told its current turn count and limit, and at the hand-off point it is told to stop new work, push and hand off (#1059).
- After the hand-off point, an `/implement` session whose code is done and pushed finishes the closing steps itself, up to a later limit: it does the self-review, resolves a conflict with `main`, reads CI, fixes test failures in its own change, marks the PR Ready for review, requests the review and posts the Session Summary. It starts no new work (#1235).
- A trustworthy test suite: the local Windows run is green, and every `tests/*.sh` file runs in CI under a required check (#415 with #384, #398, #412).
- A closure check (`/verify-closure`) takes its full-suite test result from CI for the verified commit, instead of running the full suite on the PO's machine. CI also runs on every push to `main`, so that commit has a run (#415 with #421).
- A size rule in `/refine-story`, `/refine-bug` and `/refine-task`, enforced by `scripts/refine-check`: an issue that is too large for one session is split, or keeps a recorded reason and at least `executor:claude-code-sonnet`; `executor:claude-code-haiku` only for small changes that no test reads word for word (#545).
- `/implement` and `AGENTS.md` → Running Tests take the focused test evidence from the required CI `pytest` run on the exact PR head. A local focused run is allowed but never required, and a skipped local run is no `--deviation`. Every local-test step of `/implement` changes: before the final push, in a conflict round and after a red CI run (#799).
- `scripts/refine-check` finds the test files that import or run a file the story changes (#738 for test files that import a changed module, #1097 for test files that run a changed file). The story gives them as a number, not as a list. They count toward the 3-file Haiku limit, but not toward the 10-file and 5-test-file limits, which count only the files the story edits (#1235).
- A rule for a story, bug or task that is small enough: one result that can be checked on its own, the file and function to change, an existing test to start from, and at most about 45 expected turns. One that is too large is split (#1235).
- The `[SESSION]` line of the run log counts the turns of the whole session, not only its last part.
- One new Feature for #1146 and #1147. During specification and refinement, apply the rules to new or changed Epic, Feature, Story, Task and Bug criteria, including scope changes. Keep the Definition of Ready, templates and command guidance consistent with these rules.

Out:

- Reviewing the backlog (#1148) or applying the rules to unchanged criteria.
- WSJF ordering and allowance cost per issue (#400, #399): Epic #306.
- The refinement and `/implement` contract changes from the same analysis (#364, #365, #366, #416): Epic #272. The exceptions are the size rule (#545) and the rules for writing criteria (#1146, #1147).
- Re-checking issues refined before the size rule merges, such as #479. A wrong label on such an issue is corrected as its own issue. The same holds for the run-only test count (#738) and the rule for a small enough story (E17, E18).
- Changing the dispatcher's file overlap check. Run-only test files are no longer listed in `## Files affected`, so they no longer count as overlap.
- Requiring a test file that only names a changed file or reads its text, except the false alarms E9 allows. The Haiku limit's word-for-word check stays as it is.
- Recording session duration or outcome per executor tier. The limits come from #401's survey.
- Changing the reviewer or the review policy.
- New dispatcher behaviour, except the turn-count message of #1059 and the closing steps after the hand-off point (#1235).
- Automatically continuing a handed-off story in a new session. It still waits for the PO's `/unblock`.
- Raising `AGENT_MAX_TURNS`.
- Splitting existing stories because of this change. #1216, #1220 and #1226 continue with `/unblock`; #1221 and #1231 stay as they are.
- Changing the session guards (reserve, allowance probe, sessions per day).
- WSL support, and changing `-n auto` in CI or `-n 4` locally.
- Changing the test command CI runs. Adding the push trigger on `main` (#421) is in scope.
- Dashboards or scheduled reports of the measure.

## Acceptance Criteria

- **E1:** The PO can see, for the last N merged PRs, how many review requests, Codex reviews, P1 findings and fix commits each PR needed, without manual work.
  - **Verified by:** the report for PRs #309–#355 is compared with the manual analysis of 2026-10-15; each recorded figure matches, or the difference is documented with its cause, or as not reproducible from GitHub data.
- **E2:** Orchestration and critical-path stories need fewer review and fix rounds: for the first 5 such stories delivered after #367 and #368, the median number of fix rounds per PR is at most half the median for the same kind of stories in PRs #309–#355.
  - **Verified by:** the E1 report on those 5 PRs, compared with the E1 report on the baseline PRs.
- **E3:** Fewer implementation sessions end at the turn limit: in the 4 weeks after #1059 is merged, no story has more than one implementation session that ends with `error_max_turns`.
  - **Verified by:** the `[SESSION]` lines in the dispatcher runs over those 4 weeks.
- **E4:** On the PO's Windows machine, `python -m pytest` and `python -m pytest -n 4` finish with no failures and no setup errors. Each test that is skipped on Windows states why. Two runs started at the same time never delete each other's temp files.
  - **Verified by:** the PO runs both commands at closure, and the regression test from #384 passes.
- **E5:** Every test file, including each `tests/*.sh`, runs in CI on every PR under a check that blocks merge. A new `tests/*.sh` file runs with no workflow change.
  - **Verified by:** a deliberately failing shell test turns the required check red.

- **E6:** A closure check runs no full test suite on the PO's machine. It takes the full-suite result from the CI `pytest` run for the exact verified `main` commit, and it does not pass when that run is missing, unfinished or failed. Criterion-specific local checks, such as E4's, stay.
  - **Verified by:** a `/verify-closure` summary after #421 shows the CI row with run URL and commit SHA, and the tests for a missing, unfinished, failed and wrong-commit run pass.

- **E7:** A story, bug or task that is too large for one session is split before it is implemented, or it carries a recorded reason and a stronger executor. Refinement cannot report `Refined` for an issue that edits more than 10 files, or more than 5 test files, unless the issue is split or has a `Split decision: keep together because …` line and at least `executor:claude-code-sonnet`. `executor:claude-code-haiku` is accepted only for an issue that changes at most 3 files, none of which a test reads word for word.
  - **Verified by:** the `scripts/refine-check` tests pass for each case: over 10 files, over 5 test files, kept together with a reason and Sonnet, kept together without a reason, kept together on Haiku, Haiku on more than 3 files, and Haiku on a file a test reads word for word. In addition, the first 5 stories, bugs or tasks refined after the change follow the rule.

- **E8:** An implementation handoff takes its focused test evidence from CI. `/implement` and `AGENTS.md` → Running Tests name the required CI `pytest` run for the exact PR head as the focused test evidence. The handoff names the selected test files with a reason for each, and cites that run's result, run URL and head SHA. A local focused run is allowed but never required, and a skipped local run is no `--deviation`. A missing, failed, pending or wrong-SHA CI run still blocks Ready for review, as today.
  - **Verified by:** command-text tests pin this rule in `.claude/commands/implement.md` and `AGENTS.md` → Running Tests, for every local-test step of `/implement` (before the final push, in a conflict round and after a red CI run). In addition, the first 5 `/implement` handoffs after the change cite the CI run and carry no `--deviation` line for a skipped local run.

- **E9:** A story, bug or task shows how many test files run its change. Refinement cannot report `Refined` when the number of run-only test files (test files that import or run a file the issue changes, and that the issue does not edit) is missing or differs from the number `scripts/refine-check` finds. The issue gives the number, not a list. Run-only test files count toward the 3-file Haiku limit of E7, but not toward its 10-file and 5-test-file limits. A test file that only names a changed file, or reads its text, is not required in the two ordinary cases: the path is only text in a test file that starts no program and loads no file, or the test reads the file with one of Python's ordinary read calls. The ordinary read calls are exactly `read_text`, `read_bytes` and `open`; this list is complete. In any other case the check may require such a test file; that false alarm is allowed. Every test file that is in the repository when #1097 merges and that imports or runs a changed file is found.
  - **Verified by:** the `scripts/refine-check` tests pass for each case: a number that leaves out a test file that imports a changed module, one that runs a changed script, and one that runs a changed module through its own fake (the #712 case); a missing number; the right number; run-only test files that do not bring the count over 10 files or 5 test files; run-only test files that bring the count over the Haiku limit of 3; a test file that starts no program, loads no file and only has a changed file's path as text, and a test file that only reads a changed file with Python's ordinary read calls. A test also runs the check against the repository's real test files and shows that known test files that run a changed file are found, including the ones the reviews of PR #1068 named. In addition, the first 5 stories, bugs or tasks refined after the change follow the rule.

- **E10:** A reviewer can record a separate verdict for each independently verifiable outcome, even when one run supplies the evidence.
  - **Verified by:** Compare the original #306 E4 linked in Goal with a split example. Replay a run that refills the buffer correctly but admits an unrefined story. The two criteria must show pass for refill and fail for admission.

- **E11:** Several inputs to one rule can share a criterion, including the rule's preconditions and genuine exceptions.
  - **Verified by:** Apply the guidance to a single buffer rule with different queue sizes and the exception for hard dependencies. Check that the example keeps one criterion for the rule.

- **E12:** A split preserves traceability through existing criterion IDs and parent links.
  - **Verified by:** Compare the IDs and mappings in a fixed Epic, Feature and implementation example before and after a split. Trace each child to the intended outcome. Check for lost or reused IDs and dangling references.

- **E13:** Before work starts, a reviewer can tell from each criterion what to set up, what counts as a pass and where to find the evidence.
  - **Verified by:** Use the templates and guidance at each level to inspect three worked examples. Look for a repeatable scheduler test with an expected ready set, a board update within two minutes measured from the source event to the visible change in a dated event history, and a product choice with a recorded PO judgment. Each example must identify all three parts of its evidence plan.

- **E14:** A criterion whose required event never occurs remains unverified unless its plan names equivalent evidence in advance and that evidence proves the outcome.
  - **Verified by:** Replay the same missing event with a documented equivalent result and without it. Only the first case can pass. A substitute proposed after the event was missed cannot establish a pass.

- **E15:** A missing or blank verification line blocks a new or changed criterion. This check leaves unchanged criteria alone.
  - **Verified by:** Run repeatable cases through `scripts/spec-check` for Epics and `scripts/refine-check` for Features, Stories, Tasks and Bugs. For each level, omit the line, leave it empty or whitespace-only, then supply text. Expect rejection only for the missing or blank line on a new or changed criterion. Include an untouched neighbour without a line.

- **E16:** Few Opus stories stop as too large for one session: of the first 20 stories with `executor:claude-code-opus` whose first `/implement` starts after the closing-steps change is merged, at most 2 stop as "too large for one session".
  - **Verified by:** the start records on #160 with `round=first`, in start order after the merge time, give the 20 stories; the executor label on each story shows that it is an Opus story. They are counted when all 20 are merged or closed. At most 2 of the 20 carry the `hpw:story-too-large` marker, whichever session of the story set it. Until all 20 are merged or closed, E16 is unverified.

- **E17:** A story, bug or task has one result that can be checked on its own. One with several independent results is split before it is implemented. A written reason does not replace the split. When it cannot be split, refinement asks the PO with a decision blocker.
  - **Verified by:** Replay #1216 as it was refined on 2027-01-02 through the new guidance. Its AC3 asks for three things: nothing is started twice, a skipped story repeats no pass, and every gate still applies. It passes when the replay splits the story and a written reason does not let it through. In addition, each of the first 10 stories, bugs or tasks refined after the change has one result; the evidence is their issue bodies.

- **E18:** A refined story, bug or task tells the session where to start: the file and function to change, an existing test to start from, and the expected number of turns. Refinement cannot report `Refined` when one of the three is missing or when more than 45 turns are expected.
  - **Verified by:** the `scripts/refine-check` tests pass for each case: all three present with at most 45 turns, each of the three missing, and more than 45 turns with and without a written reason.

- **E19:** Small stories finish in one short session: of the first 10 stories, bugs or tasks refined under E17 and E18, at least 8 finish in their first `/implement` session in at most 45 turns.
  - **Verified by:** the order of refinement gives the 10 issues. For each, the `[SESSION]` line of its first `/implement` session shows at most 45 turns, and that session's handoff says `Next: review`. They are counted when all 10 have had their first session; until then E19 is unverified. The comparison is 7 of 14 sessions with at most 45 turns, from 2026-12-31 to 2027-01-02.

- **E20:** The `[SESSION]` line shows the turns of the whole session.
  - **Verified by:** a test replays a session that reports more than one result, as the session for #1226 did on 2027-01-02, when the line showed 2 turns and the log over 70. The line shows the turns of the whole session.

## Decisions

### One Epic for all five issues — 2026-11-01 (PO)

**Chosen:** One Epic for #368, #367, #369, #415 and #401, with the shared goal "a story costs less to deliver".
**Rejected:** Two Epics, one for review rounds and one for tests — two spec sessions and two closures for a small amount of work.
**Rejected:** One Epic without #401 — the turn-limit waste is the biggest single cost seen.

### #401 covers the cause and the fix — 2026-11-01 (PO)

**Chosen:** The Epic closes only when the main cause of sessions ending at the turn limit is fixed.
**Rejected:** The cause only — an investigation alone saves no allowance.

### E2's bar is half the baseline — 2026-11-01 (PO)

**Chosen:** The median number of fix rounds per PR for the first 5 orchestration and critical-path stories after #367 and #368 is at most half the baseline median.
**Rejected:** A fixed cap of 2 fix rounds per PR.
**Rejected:** No bar, only before and after figures.

### E3's bar is at most one turn-limit session per story over 4 weeks — 2026-11-01 (PO)

**Chosen:** In the 4 weeks after the fix is merged, no story has more than one implementation session that ends with `error_max_turns`.
**Rejected:** Fewer than 10 % of implementation sessions end at the turn limit.
**Rejected:** "The main cause no longer occurs", with no figure.

### Closure checks use the CI test result (E6) — 2026-11-01 (PO)

**Chosen:** Add #421 to this Epic under Feature #415, with its own criterion E6. It serves the same goal: a story costs less to deliver, and the PO's machine is not blocked for tens of minutes per closure check. It needs #412 first, which is already here.
**Rejected:** Epic #272 — on 2026-11-01 the PO decided #272 takes no new work.
**Rejected:** A new Epic — a full spec session and a closure for one small story.
**Rejected:** Park it in Backlog — every closure check keeps blocking the PO's machine.
**Note:** A new E6, rather than a wider E5, is the Analyst's proposal: E5 is about which tests CI runs, and a separate criterion keeps each one verifiable on its own. The PO approves it by merging this spec PR.

### The size rule belongs to this Epic — 2026-11-15 (PO)

**Chosen:** Add the size rule from #545 to this Epic. It serves the goal "a story costs less to deliver": a story too large for one session wastes allowance, as #401's survey showed. The Scope → Out line on Epic #272 stays for #364, #365, #366 and #416; the size rule is the one exception. This carries out #545 → Decisions → "Size gate and executor-by-size rule: route to a spec" (2026-11-15).
**Rejected:** Epic #272 — on 2026-11-01 the PO decided #272 takes no new work (#272 → Decisions → "Finish line").
**Rejected:** A new Epic — a full spec session and a closure for one rule.

### The size rule has its own criterion E7 — 2026-11-15 (PO)

**Chosen:** A new criterion E7, verifiable on its own. E3 is measured as before.
**Rejected:** Make the rule part of E3 — the rule could then not be checked separately, and E3 measures the turn limit, not refinement.

### File limit and test-file limit — 2026-11-15 (PO)

**Chosen:** A split, or a recorded reason with at least `executor:claude-code-sonnet`, is required when `## Files affected` lists more than 10 files or more than 5 test files. Basis: the stories that hit the turn limit changed 11–29 files, and #401 suggests a split above about 10. The test-file limit catches large test rewrites such as #478's.
**Rejected:** More than 15 files — #409 (11 files) would not have been caught.
**Rejected:** More than 8 files — more splits and more sessions than the evidence calls for.
**Rejected:** A test-file limit of 3 — stricter than the evidence calls for.
**Rejected:** No separate test-file limit — a story with few production files and many rewritten tests would pass.

### Haiku only for small changes no test reads word for word — 2026-11-15 (PO)

**Chosen:** `executor:claude-code-haiku` only when the issue changes at most 3 files and no test reads any of them word for word. Otherwise at least `executor:claude-code-sonnet`.
**Rejected:** Only the ban on files that tests read word for word, with no size limit.
**Rejected:** Haiku for anything under the 10-file limit, whether or not tests read the files.

### The rule covers stories, bugs and tasks — 2026-11-15 (PO)

**Chosen:** `/refine-story`, `/refine-bug` and `/refine-task` all apply the rule. All three already share the `Split decision:` check, and all three issue types go to `/implement`.
**Rejected:** Only `/refine-story` — large bugs and tasks would not be caught.

### Only refinements after the change — 2026-11-15 (PO)

**Chosen:** The rule applies to refinements made after it merges. Issues refined earlier, such as #479, are not re-checked in this Epic.
**Rejected:** Review every open refined issue against the rule — more work in this Epic for issues that are corrected one by one anyway.

### `scripts/refine-check` enforces the rule — 2026-11-15 (PO)

**Chosen:** `scripts/refine-check` fails when the rule is broken, so refinement cannot report `Refined`, as it already does for incomplete refinement (#343).
**Rejected:** Text in the refine commands only — a model can miss the rule, as happened with #479.

### E7 is verified by tests and 5 real refinements — 2026-11-15 (PO)

**Chosen:** The `scripts/refine-check` tests pass for each case, and the first 5 stories, bugs or tasks refined after the change follow the rule.
**Rejected:** Tests only — no evidence from real use.

### No new measure of session duration per tier — 2026-11-15 (PO)

**Chosen:** Do not record session duration or outcome per executor tier. The limits come from #401's survey, and the `[SESSION]` lines already exist.
**Rejected:** Record them in this Epic — more work, and close to the "no dashboards or scheduled reports" line in Scope → Out.

### The CI test-evidence rule belongs to this Epic — 2026-12-08 (PO)

**Chosen:** Add the rule from #799 to this Epic: the CI `pytest` run counts as the focused test evidence, and a skipped local run is no `--deviation`. The PO chose option a on #799 ([reply](https://github.com/LauraMardones/headless-pr-workflow/issues/799#issuecomment-7515723674) to the [blocker](https://github.com/LauraMardones/headless-pr-workflow/issues/799#issuecomment-7515637546)) and confirmed it in this session. It serves the goal "a story costs less to deliver", and the finding was found under this Epic.
**Rejected:** A maintenance class in spec #530 for process text that a recorded PO decision already settles (option b) — it relaxes the catch-all general line for every such finding.
**Rejected:** Leave the process text as it is (option c) — every handoff keeps a deviation line that reports nothing.

### The CI test-evidence rule has its own criterion E8 — 2026-12-08 (PO)

**Chosen:** A new criterion E8, verifiable on its own.
**Rejected:** Widen E6 — E6 is about closure checks, E8 about the `/implement` handoff; one criterion would mix the two.

### No local focused run is required — 2026-12-08 (PO)

**Chosen:** The required CI `pytest` run for the exact PR head is the focused test evidence in every environment. A local focused run stays allowed when it is useful, but it is never required, and a skipped local run is no `--deviation`.
**Rejected:** Required on the Linux runner only, skipped without a deviation on Windows — two rules for one step, depending on where the session runs.
**Rejected:** Forbid local runs on Windows — not chosen; the single rule leaves a local run optional everywhere.
**Note:** The Analyst raised a trade-off in this session: on the Linux runner a focused local run is fast and can catch a red test before the push, so dropping it may add a CI round to some stories. The PO chose the single rule.

### E8 is verified by tests and 5 real handoffs — 2026-12-08 (PO)

**Chosen:** Command-text tests pin the rule in `/implement` and `AGENTS.md`, and the first 5 `/implement` handoffs after the change cite the CI run and carry no deviation line for a skipped local run.
**Rejected:** Tests only — no evidence from real use.

### The rule changes `/implement` and `AGENTS.md` only — 2026-12-08 (PO)

**Chosen:** Every local-test step of `.claude/commands/implement.md` (before the final push, in a conflict round and after a red CI run) and `AGENTS.md` → Running Tests. A search of `.claude/commands` on `main` found no other command that asks for a local test run.
**Rejected:** Also change how refinement writes `Test Expectations` in stories — more text to change, and `/implement` decides how it uses them.

### The run-only test count belongs to this Epic — 2026-12-05 (PO)

**Chosen:** `## Files affected` also lists the test files that import or run a file the story changes, and they count toward the size limits of E7. The PO chose option a on #738 ([reply](https://github.com/LauraMardones/headless-pr-workflow/issues/738#issuecomment-7439717351) to the Blocked Declaration of 2026-12-05). Evidence: #712 listed 10 files and 4 test files and passed the size rule; three other test files ran the changed Codex worker through their own fake gateway and broke (25 CI failures on PR #728), two `/implement` sessions ended at the turn limit, and the story was split (#736). Reconfirmed by the PO on 2026-12-09.
**Rejected:** Keep the rule as is (option b) — `## Files affected` lists only the files a story edits, #738 is closed as not planned, and the refiner judges indirect test impact under `## Risks / Blockers`.

### `scripts/refine-check` finds the run-only test files — 2026-12-09 (PO)

**Chosen:** `scripts/refine-check` searches the test sources for test files that import or run a file the story changes, and it fails when one of them is missing from `## Files affected`. It already reads every test source for the Haiku check.
**Rejected:** The refine commands tell the refiner to list them and `scripts/refine-check` only counts what is listed — a model can miss the rule, as with #479 and #712 (same reason as Decisions → "`scripts/refine-check` enforces the rule").

### Only tests that import or run a changed file count — 2026-12-09 (PO)

**Chosen:** A test file counts when it imports a changed module or runs a changed script, directly or through a fake. A test that only names a changed file, or reads its text, is not required by this rule. Its word-for-word read still matters for the Haiku limit, as today.
**Rejected:** Every test source that names the path or file name — simple and strict, but on 2026-12-09 58 test files name `scripts/dispatcher-invoke.sh` and 17 name `.claude/commands/implement.md`, so nearly every story that changes them would need a keep-together reason and a list of 50 or more lines.

### Run-only test files count toward the Haiku limit — 2026-12-09 (PO)

**Chosen:** `executor:claude-code-haiku` is accepted only when `## Files affected`, run-only test files included, lists at most 3 files. A small change that many tests run is not a small change.
**Rejected:** Count run-only test files toward the 10-file and 5-test-file limits only, as #738's option a names them — a change that many tests run could still go to Haiku.

### The dispatcher's file overlap check stays as it is — 2026-12-09 (PO)

**Chosen:** Run-only test files are listed in `## Files affected` like any other file, and the dispatcher's file overlap check reads them unchanged. Two stories that run the same test file do not run at the same time.
**Rejected:** Mark run-only lines and let the overlap check skip them — more work runs in parallel, but it changes dispatcher admission code (Scope → Out: "New dispatcher behaviour").
**Note:** The Analyst showed that 58 test files name `scripts/dispatcher-invoke.sh`, so two stories that change dispatcher code will rarely run at the same time. The PO kept this choice after seeing it. #712's breakage was a change that broke another file's tests.

### The run-only test count has its own criterion E9 — 2026-12-09 (PO)

**Chosen:** A new criterion E9, verified on its own by `scripts/refine-check` tests for each case and by the first 5 stories, bugs or tasks refined after the change. E7 and its evidence stay as they are.
**Rejected:** Widen E7 — E7's text and **Verified by:** line would change, and its 5-refinement count (Feature #564) would start again.

### Only refinements after the run-only test count merges — 2026-12-09 (PO)

**Chosen:** The count applies to refinements made after it merges, as the size rule did (Decisions → "Only refinements after the change"). Issues refined earlier are not re-checked.
**Rejected:** Re-check every open refined story, bug and task — more work in this Epic for issues that are corrected one by one anyway.

### E1 accepts documented differences from the manual analysis — 2026-12-26 (PO)

Scope change of E1's **Verified by** only. The criterion E1 is unchanged. `/verify-closure 487` on 2026-12-26 found that the report cannot match the manual analysis exactly: #353 merged after the analysis, and #355 has 12 P1 findings in GitHub data where the analysis said 13.

**Chosen:** Each recorded figure matches, or the difference is documented with its cause, or as not reproducible from GitHub data.
**Rejected:** Keep the exact match — no code change can meet it, because no per-PR table of the analysis was kept.

### A running `/implement` session is told its turn count — 2026-12-27 (PO)

Scope change. `/verify-closure 488` on 2026-12-26 failed on E3's evidence: #681 had two `/implement` sessions that ended with `error_max_turns` within 4 weeks of #490's merge (#1059). The hand-off rule of #490 is given only once, at the start of the session.

**Chosen:** Put the turn-count message of #1059 in Scope → In, as the one exception to "New dispatcher behaviour" in Scope → Out. This is option a of the [Blocked Declaration on #1059](https://github.com/LauraMardones/headless-pr-workflow/issues/1059#issuecomment-8117035871). The session guards stay out of scope.
**Rejected:** Read #1059 as the fix already in scope, with no spec change — the Out line and E3's window are both written in this spec.
**Rejected:** Do not build it — E3 stays failed.

### E3's 4 weeks start when #1059 merges — 2026-12-27 (PO)

This replaces the start of the window in "E3's bar is at most one turn-limit session per story over 4 weeks" (2026-11-01). The bar and the evidence stay: at most one session per story that ends with `error_max_turns`, read from the `[SESSION]` lines.

**Chosen:** The 4 weeks start when #1059 is merged.
**Rejected:** Keep the window after #490's merge — it has ended, and it failed.

### E9 allows false alarms outside the two ordinary cases — 2026-12-28 (PO)

Scope change. This narrows "Only tests that import or run a changed file count" (2026-12-09), which allowed no false alarm. A false alarm is when the check requires a test file that only names or reads a changed file. Codex reviewed PR #1068 six times and reported eight findings about whether a test runs a path or only names or reads it. Each fix was followed by a new finding, so that half moved to #1097.

**Chosen:** Option a of #1097. The check may require a test file that only names or reads a changed file in an unusual way. The cost is one extra line in `## Files affected`. Two ordinary cases must never give a false alarm, and tests pin them: the path is only text in a test file that starts no program and loads no file, or the test reads the file with one of Python's ordinary read calls. E9 lists those calls exactly: `read_text`, `read_bytes` and `open`. Every other false alarm, such as a file read with any other call, is allowed and is no blocker in review.
**Rejected:** Keep E9 as it is (option b of #1097) — the detection must be right for every test, and more review rounds like those of PR #1068 are expected.
**Rejected:** Allow every false alarm — nearly every test that names a file could be required, which the PO rejected on 2026-12-09.

### "Only text" means a test file that runs nothing — 2026-12-28 (PO)

**Chosen:** The first ordinary case covers only a test file that starts no program and loads no file. When the test file runs anything at all, a false alarm for a path in its text is allowed.
**Rejected:** Forbid the false alarm in every test file, also one that runs something else — fewer extra lines, but the review can get stuck on the same kind of finding as in PR #1068.

### Test files in the repository must be found; a new way to run a file is a later bug — 2026-12-28 (PO)

**Chosen:** Every test file that is in the repository when #1097 merges and that runs a changed file must be found. A test written later that runs a file in a way the check does not know is its own bug. It blocks neither #1097 nor E9.
**Rejected:** The check must also find ways to run a file that no test in the repository uses — a review can always invent one more example, as in PR #1068.

### E9 is also verified against the real test files — 2026-12-28 (PO)

**Chosen:** A `scripts/refine-check` test runs the check against the repository's real test files, besides the made-up examples. This is the mitigation the PO confirmed in the pre-mortem.
**Rejected:** Made-up examples only — in PR #1068 they passed while real test files were missed, such as `tests/test_dispatcher_merge_script.py`.

### One Feature for separate verdicts and evidence — 2026-12-31 (PO)

**Chosen:** Put #1146 and #1147 in one new Feature under #418. A reviewer needs a separate verdict for each outcome that can pass or fail independently and a way to know in advance what proves it. This confirms [the answer on #1146](https://github.com/LauraMardones/headless-pr-workflow/issues/1146#issuecomment-8259692834).
**Rejected:** A separate Epic for #1146 or putting #1147 in the learning loop (#617). Both rules apply when the same criterion is written. The review of open issues (#1148) stays separate.

### The fix-round stop stays outside this Epic — 2026-12-31 (PO)

**Chosen:** Leave #1083 for a separate Epic later. The turn-count message in #1059 remains the only exception for new dispatcher behaviour.
**Rejected:** Adding a Tech Lead session and another fix round here. That would change what the dispatcher does at the limit and make this Epic wait for that change.

### When to split a criterion — 2026-12-31 (PO)

**Chosen:** Extend the exception in “The size rule belongs to this Epic” only to writing new or changed criteria at all five levels. Split outcomes that can pass or fail independently. Keep preconditions and genuine exceptions with their rule. Several inputs can test one rule. Preserve existing IDs and valid parent links.
**Rejected:** Applying the rule at only some levels leaves the same ambiguity elsewhere. Splitting every input would duplicate a single verdict.

### Evidence before work starts — 2026-12-31 (PO)

**Chosen:** For each criterion, state the setup, observable pass condition and evidence source in advance. If a required event might never happen, state what to do in that case. Only equivalent evidence specified in advance can substitute for the event. Without evidence the criterion remains unverified.
**Rejected:** Always waiting for the event even when an agreed substitute proves the same outcome, or treating the absence of an event as proof of success.

### A mechanical check for an evidence line — 2026-12-31 (PO)

**Chosen:** For new or changed criteria, `scripts/spec-check` and `scripts/refine-check` reject a missing or blank verification line at their respective levels. The author and reviewer judge whether the evidence is adequate and the outcomes independent.
**Rejected:** Relying on manual inspection for missing lines or asking a text check to judge meaning.

### Proof of the rules at closure — 2026-12-31 (PO)

**Chosen:** Verify E10–E15 with fixed examples and repeatable tests across the five levels. Use the historical version of #306 E4 because the current spec already separates those outcomes.
**Rejected:** Making closure wait for new issues or a rare live event to demonstrate how criteria are written.

### Exercise the checks early — 2026-12-31 (PO)

**Chosen:** Try a mix of changed and untouched criteria through the real checks early and have a reviewer assess a non-empty but uninformative line.
**Rejected:** Relying on isolated examples of well-formed criteria alone.

### A session with finished code does the closing steps after the hand-off point — 2027-01-02 (PO)

Scope change, from the findings in #1235. Basis: of the 27 Opus stories whose first `/implement` started after #1059 merged, 8 stopped as too large for one session (#1118, #1123, #1124, #1171, #1172, #1216, #1220, #1226); of the 27 Sonnet stories, none did. In all 8 the code was largely done. Four waited only for CI and the closing steps, and four also had a test failure left. All stopped at turn 70–75 of 110.

**Chosen:** A session that reaches the hand-off point (73 of 110) starts no new work. When its code is done and pushed, the same session does the closing steps: the self-review, resolving a conflict with `main`, reading CI, fixing test failures in its own change, marking the PR Ready for review, requesting the review and posting the Session Summary. This holds up to a later limit, about turn 95–100 at 110. When the code is not done, the session hands off as today and waits for the PO's `/unblock`. There is no automatic continuation in a new session. This is a second exception to "New dispatcher behaviour" in Scope → Out. It replaces the sentence "The turn-count message in #1059 remains the only exception for new dispatcher behaviour" in "The fix-round stop stays outside this Epic" (2026-12-31); the rest of that decision stays.
**Rejected:** Hand off when the PR conflicts with `main` — GitHub starts no CI run for a conflicting PR, so finished stories would still stop.
**Rejected:** Raise `AGENT_MAX_TURNS` to 150.
**Rejected:** Make the size rule stricter instead.

### The size rule stays until the closing steps are measured — 2027-01-02 (PO)

**Chosen:** E7 and E9 do not change until E16 is measured.
**Rejected:** Count only the files a story edits.
**Rejected:** Do not accept a reason above the limit.

### At most 2 of the first 20 Opus stories stop as too large (E16) — 2027-01-02 (PO)

**Chosen:** A new criterion beside E3. The sources are the `hpw:story-too-large` marker on the story and the start records on #160. A stop counts whichever session of the story set the marker, and the count is made when all 20 stories are merged or closed. If the target is missed, the size rule is taken up again, and the Epic stays open until the PO has decided on it. E3 and its window to 2027-01-24 do not change.
**Rejected:** Change E3.
**Rejected:** No new criterion.
**Rejected:** Count only a stop in the story's first session — faster, but it misses later stops.
**Rejected:** Let the Epic close on a missed target and take up the size rule in its own issue.

### What a small enough story is — 2027-01-02 (PO)

Scope change. This replaces "The size rule stays until the closing steps are measured" (2027-01-02). The cost of a session follows its turns, not its files: in 14 sessions from 2026-12-31 to 2027-01-02, 23 turns read 1.4 million tokens, 44 turns 3.8 million and 75 turns 9.2 million. #1101 and #1216 both changed 10 files and read 2.0 and 8.4 million.

**Chosen:** Four points. The story has one result that can be checked on its own. It says where to change: file and function. It names an existing test to start from. It is expected to take at most about 45 turns. The first point weighs most: #1216 already named functions and test helpers and still took 70 turns, because it held several results.
**Rejected:** Wait for E16 before changing the size rule — large stories keep costing meanwhile. The PO accepts that E16 then cannot show which of the two changes helped.

### Only edited files count toward the file limits — 2027-01-02 (PO)

This replaces "The run-only test count belongs to this Epic" (2026-12-05, 2026-12-09) for the 10-file and 5-test-file limits and for the list in `## Files affected`, and "The dispatcher's file overlap check stays as it is" (2026-12-09) for the listing of run-only test files. "Run-only test files count toward the Haiku limit" (2026-12-09) stays.

**Chosen:** The 10-file and 5-test-file limits count only the files a story edits. Test files that only run the change are given as a number. Two stories that run the same test file can then be worked on at the same time; the PO accepts this.
**Rejected:** Count as today — nearly every dispatcher change looks too large (#1216 listed 128 files, 120 of them run-only), so the written reason becomes a routine.

### A story that is too large is split — 2027-01-02 (PO)

**Chosen:** A story with several independent results, or with more than 45 expected turns, must be split. When it cannot be split, the PO gets a decision blocker. The written reason of E7 stays only for the file limits: a story that edits more than 10 files but has one result, such as a rename in many places, can still be kept together with a reason.
**Rejected:** A written reason is enough, as today — #1216 passed on one.

### At least 8 of the first 10 small stories finish in one short session (E19) — 2027-01-02 (PO)

**Chosen:** At least 8 of the first 10 stories refined under the rule finish in their first session in at most 45 turns.
**Rejected:** At least 6 of 10.

### The `[SESSION]` line is corrected here — 2027-01-02 (PO)

**Chosen:** Correct the line in this Epic. E19 reads turns from it, and for #1226 it showed 2 turns when the log had over 70.
**Rejected:** Leave the line as it is — the turns would be counted wrong.

## Checked Against

- #160 → Decisions → "Work that no Epic criterion needs gets its own Epic" (2026-11-01) — no conflict. This spec carries out its Option A.
- #415 → Decisions → "Parent Epic" (2026-11-01, chose #160) — replaced by the PO's later decision in #160 on the same day. #415's F1–F3 now serve E4, and F4–F5 serve E5. Refinement re-traces them.
- ADR-008, ADR-010, ADR-011 — no conflict. The spec is in the repo, no board status is set, and the PO merges the spec PR.
- ADR-009 — the existing criteria in #367, #368, #369, #401 and #415 were written before this spec. Refinement traces each one to E1–E5 or drops it.
- ADR-006, ADR-007 — no conflict. The reviewer and the approval gate stay the same (Scope → Out).
- ADR-012 and `docs/ADAPTERS.md` — a stronger implementer (#367) uses more of the subscription allowance; #367 records that trade-off. The dispatcher already supports `executor:claude-code-opus`. Adding a new tier, such as Fable, would be a new decision.
- `docs/MERGE-POLICY.md` and `docs/required-check-policy.json` — `pytest` is the only required check on `main`. If E5 changes the required checks, the same story updates both files.
- AGENTS.md → Running Tests — no conflict. E4 removes the list of known Windows failures.
- Epic #272 — holds #364, #365, #366 and #416 from the same analysis. No conflict. The E2 measure shows the combined effect of both Epics.
- Epic #272 → Decisions → "Finish line" (2026-11-01) — `/verify-closure` work started there, but #272 takes no new work. E6 lives here instead. No conflict.
- E4 and E6 — no conflict. E6 removes only the full local run from every closure check; E4's own **Verified by:** still asks the PO to run both commands on Windows when this Epic closes.
- Epic #306 — holds #399 and #400. Out of scope here.
- #545 → Decisions → "Size gate and executor-by-size rule: route to a spec" (2026-11-15) — carried out here. The PO's decision named Epic #418 / Feature #488 or Epic #272 / Feature #416; this spec chooses #418. #545 is re-refined under this Epic after this spec merges.
- Scope → Out line on Epic #272 (2026-11-01) — conflict: the size rule is a refinement contract change. Resolved by Decisions → "The size rule belongs to this Epic"; the line stays for #364, #365, #366 and #416.
- #401 → Finding (F4.1) — no conflict. The main cause is a session with no checkpoint before the limit; #490 fixes it in the `/implement` prompt. Story size is listed there as another cause ("files touched > ~10 → split"). E7 addresses that cause and does not change #490.
- `.claude/commands/refine-story.md`, `refine-bug.md`, `refine-task.md` and `docs/REFINEMENT-PIPELINE.md` — today a `Split decision:` is required only when an issue adds a new script, a workflow step and docs together. E7 adds the size condition; the existing condition stays. The same story updates the pipeline document.
- `.claude/commands/refinement-lenses/token-economics.md` → Executor model tier alignment — conflict: the Haiku tier covers documentation, config and boilerplate at any size. Replaced by Decisions → "Haiku only for small changes no test reads word for word"; the lens is updated to match.
- `scripts/refine-check` and Feature #343 (Epic #272) — #343 delivered the check. E7 adds a new check to it; #343's own checks do not change. No conflict with #272's finish line, because the new check is work in this Epic.
- #367 (executor rule for orchestration and critical-path stories) — both rules set a minimum executor tier. No conflict; how they combine is delegated below, and neither may lower the other's minimum.
- `docs/ADAPTERS.md` → Cross-Provider Review Pairing — every Claude tier, Haiku included, is reviewed by Codex Cloud. No conflict; the size rule changes only which tier implements.
- ADR-009 — no conflict. Refinement still decides how to split; E7 only requires a split or a recorded reason.
- #799 → Decisions → "Scope change for the test-evidence rule" (2026-12-08) — carried out here. #799 moves from the catch-all Feature #538 (Epic #530) to the Feature that holds E8 after this spec merges.
- `AGENTS.md` → Running Tests and `.claude/commands/implement.md` step 16 — conflict: they ask for focused local tests before the push and a `--deviation` for any unrun check. Resolved by Decisions → "No local focused run is required"; both texts are updated. The earlier line "AGENTS.md → Running Tests — no conflict" above was about E4 and still holds for it.
- The PO's decision of 2026-11-14 that agents run no pytest or shell tests locally on Windows (as #799 cites it, with #478 as the source) — not recorded in an ADR or a spec. E8 brings the process text in line with it; E8 makes local runs optional everywhere, not forbidden.
- E4 — no conflict. E4's **Verified by:** still asks the PO to run both commands on Windows when this Epic closes; E8 changes only what an `/implement` handoff must show.
- E6 and `.claude/commands/verify-closure.md` — no conflict. E6 covers closure checks, E8 covers the `/implement` handoff; both read the same required `pytest` check.
- Scope → Out "Changing the test command CI runs" — no conflict. E8 reads the existing required check and changes nothing in CI.
- `.claude/commands/implement.md` step 16 (green `pytest` on the exact head before Ready for review) and `docs/MERGE-POLICY.md` — no conflict. E8 keeps that gate unchanged.
- E2 and the Epic goal (fewer fix rounds) — a possible tension: without a local run, a red test is found one CI round later. Accepted by the PO (Decisions → "No local focused run is required", Note).
- ADR-009 item 7 — after this spec merges, the Tech Lead compares it with the commit each open Feature was refined against and re-refines the affected ones.
- #738 → Blocked Declaration and the PO's `Decision a` (2026-12-05) — carried out here. #738 moves from the catch-all Feature #538 (Epic #530) to the Feature that holds E9 after this spec merges.
- Decisions → "File limit and test-file limit" and "Haiku only for small changes no test reads word for word" (2026-11-15) — no reversal. The limits (10, 5, 3) stay; E9 changes what `## Files affected` must list, so the same limits now see the run-only test files. The Haiku limit becomes stricter, as the PO chose (Decisions → "Run-only test files count toward the Haiku limit").
- E7 and Feature #564 — no conflict. E7's **Verified by:** cases and its 5-refinement check stay; E9 has its own cases and its own 5 refinements.
- `scripts/refine-check` (`files_affected`, `size_split`, `haiku_limit`) — E9 adds a check for missing run-only test files; the existing checks keep their limits.
- `docs/REFINEMENT-PIPELINE.md` → Size gate and executor by size, and `.claude/commands/refine-story.md`, `refine-bug.md`, `refine-task.md` — they say `## Files affected` lists the files a story changes. The same work updates them to also list run-only test files.
- Scope → Out "New dispatcher behaviour", `docs/DISPATCHER-CONFIG.md` → File overlap and `docs/PROJECT-STATUS.md` → Files affected — no conflict. The overlap check and its code stay as they are; more listed files mean more overlaps, which the PO accepted (Decisions → "The dispatcher's file overlap check stays as it is", Note).
- #401 → Finding (F4.1) — no conflict. Story size is one cause of turn-limit sessions; E9 makes the size count closer to the real size, as #712 showed.
- E8 — no conflict. E8 asks the handoff to name the selected test files; a run-only list in `## Files affected` helps that choice and changes nothing in E8.
- ADR-009 — no conflict. Refinement still decides how to split; E9 only changes what is counted.

- 2026-12-26 (E1 evidence) — `docs/REVIEW-ROUNDS.md` → "Baseline run: #309–#355" and PR #610: no conflict. They record the report's figures and the differences from the manual analysis.
- 2026-12-26 (E1 evidence) — Feature #487, F3.4: the PO approved the matching change of F3.4 in the same session, recorded in #487 → Decisions → "F3.4 uses the reproducible figures".
- 2026-12-26 (E1 evidence) — E2 and Decisions → "E2's bar is half the baseline": no conflict. The baseline figures and the fix-round definition are unchanged.
- 2026-12-26 (E1 evidence) — ADR-008 item 5: the change comes as a spec PR. ADR-009 item 7: after the merge, the Tech Lead re-refines the open Features the change affects.
- 2026-12-27 (turn count) — Scope → Out "New dispatcher behaviour": conflict with #1059. Resolved by Decisions → "A running `/implement` session is told its turn count".
- 2026-12-27 (turn count) — Scope → Out "Changing the session guards": no conflict. The reserve, the allowance probe and the sessions per day stay the same.
- 2026-12-27 (turn count) — spec #160 → E13 and ADR-012 → "Session turn limit amendment" (#808): no conflict. The limit, its cap and the hand-off point at about two thirds stay the same; #1059 only tells the session where it is. A story that is handed off still waits for the PO's `/unblock`.
- 2026-12-27 (turn count) — `scripts/dispatcher-invoke.sh` and #717: no conflict. The dispatcher already counts turns while a session runs, but writes them only to the job log.
- 2026-12-27 (turn count) — Epic #519 → E4 (`shell_size_gate`): no conflict. The counted dispatcher shell files may not grow, so #1059 follows that rule at refinement.
- 2026-12-27 (turn count) — Feature #488, F4.2 and F4.3: they name #490 and its window. The Tech Lead re-refines #488 after this spec merges (ADR-009 item 7).

- 2026-12-28 (run detection) — Decisions → "Only tests that import or run a changed file count" (2026-12-09) and Scope → Out: conflict with a check that sometimes requires a test file that only names a changed file. Resolved by Decisions → "E9 allows false alarms outside the two ordinary cases".
- 2026-12-28 (run detection) — #738 and PR #1068 (merged as `b6d3d5d`): no conflict. The import half in `src/headless_pr_workflow/refine_run_only_tests.py` stays as it is.
- 2026-12-28 (run detection) — Feature #879, F7.1 and F7.3, and Story #1018: conflict. They say that a test which only names or reads a changed file is not required, with no exception. The Tech Lead re-refines them after this spec merges (ADR-009 item 7).
- 2026-12-28 (run detection) — E7 and the Haiku limit: no conflict. The limits stay the same. A false alarm adds a file to the count, which the PO accepts (Pre-mortem → "Run detection").
- 2026-12-28 (run detection) — `docs/REFINEMENT-PIPELINE.md` → Size gate and executor by size: no conflict. It does not describe the run-only check yet; #1018 adds that text.
- 2026-12-28 (run detection) — `AGENTS.md` → Review Guidelines: no conflict. A finding is a `Blocker` when it breaks the acceptance criteria. An allowed false alarm does not break E9.
- 2026-12-28 (run detection) — ADR-008 item 5: the change comes as a spec PR.
- 2026-12-31 — #418, “The size rule belongs to this Epic” conflicted with changing refinement. “When to split a criterion” adds the narrow exception above. The existing delegation on Feature grouping is subject to the one Feature chosen for #1146 and #1147.
- 2026-12-31 — ADR-008 through ADR-011, `docs/ROLES.md`, `docs/REFINEMENT-PIPELINE.md` and `specs/README.md`. The PO decides scope by merging the spec. Refinement still maps child criteria to their parents. Board, approval and closure rules stay in force.
- 2026-12-31 — `docs/DISPATCHER-CONFIG.md` and `scripts/dispatcher-invoke.sh`. The extra session in #1083 conflicts with Scope → Out and stays outside this Epic. E3 and #488 F4.3 keep the same measure and window, from 2026-12-27 15:08 UTC to 2027-01-24 15:08 UTC. No session is excluded. Epic verification also needs the new Feature to pass.

- 2027-01-02 (closing steps) — Scope → In, the turn-count message of #1059: conflict. `scripts/lib/turn-count-hook.sh` tells every session to push and hand off at the hand-off point, also when its code is done. Resolved by Decisions → "A session with finished code does the closing steps after the hand-off point"; the message and `.claude/commands/implement.md` step 14 are updated in the same work.
- 2027-01-02 (closing steps) — Scope → Out "New dispatcher behaviour" and Decisions → "The fix-round stop stays outside this Epic" (2026-12-31): conflict, because #1059 was the only exception. Resolved by the same decision. #1083 stays outside this Epic.
- 2027-01-02 (closing steps) — spec #160 → E13 and ADR-012 → "Session turn limit amendment": no conflict. The limit, its cap of 150 and the hand-off point at two thirds stay, and the session still starts no new work after that point. A story that is handed off still waits for the PO's `/unblock`.
- 2027-01-02 (closing steps) — #730 and spec #733 → E7: no conflict. A hand-off, at the hand-off point or at the later limit, is still recorded as a story too large for one session. A story that finishes its closing steps is not handed off and gets no marker.
- 2027-01-02 (closing steps) — E3 and Feature #488 → F4.3: no conflict. The measure and the window to 2027-01-24 stay. Longer sessions come closer to the turn limit that E3 counts.
- 2027-01-02 (closing steps) — `docs/NORMAL-FLOW-TRIAL.md`: no conflict. The start record names the story and the round but not the executor, so E16 reads the executor from the story's label. The records are still written on #160 after it closed on 2026-12-29.
- 2027-01-02 (closing steps) — #1235 and its Blocked Declaration: the proposed draft criteria (count only edited files, compare with the hand-off point, accept no bare reason) are not taken into scope. See Decisions → "The size rule stays until the closing steps are measured".
- 2027-01-02 (closing steps) — ADR-008 item 5: the change comes as a spec PR. ADR-009 item 7: after the merge, the Tech Lead re-refines the open Features the change affects, #488 among them.
- 2027-01-02 (small stories) — E7, E9 and Decisions of 2026-12-05 and 2026-12-09 on run-only test files: conflict. Resolved by Decisions → "Only edited files count toward the file limits"; E7 and E9 are changed in place. The detection of run-only test files in E9 stays.
- 2027-01-02 (small stories) — E16: no conflict. Its count and target stay. It now measures both changes together.
- 2027-01-02 (small stories) — E3 reads the same `[SESSION]` lines. The correction (E20) changes the turn count in the line. The Tech Lead checks whether a session that ended with `error_max_turns` can be hidden by a later result in the same log.
- 2027-01-02 (small stories) — `scripts/refine-check`, `.claude/commands/refine-story.md`, `refine-bug.md`, `refine-task.md` and `docs/REFINEMENT-PIPELINE.md` → Size gate and executor by size: conflict. They list run-only test files and accept a written reason. They are updated in the same work.
- 2027-01-02 (small stories) — `docs/NORMAL-FLOW-TRIAL.md` → `session-fit`: no conflict. The `Session fit:` line compares with the turn limit; the expected number of turns is stricter.
- 2027-01-02 (small stories) — spec #733 → E5 and the `Size plan:` lines: no conflict. A file that the story does not edit is no longer listed, so it needs no such line. Large files stay with #733 and #519.
- 2027-01-02 (small stories) — spec #735 (code atlas): no conflict. The atlas names the right file. Its E4 showed no saving in reading, so E18 adds the function and the test.
- 2027-01-02 (small stories) — ADR-009: no conflict. Refinement still decides how to split. A story that cannot be split is a product question and goes to the PO as a decision blocker.
- 2027-01-02 (small stories) — E10 to E15 and PR #1217: no conflict. They concern how a criterion is written; E17 concerns how many results a story holds.

## Delegated to the Tech Lead

- How to split the work into Features and Stories, and whether #367, #369 and #401 get a Feature.
- The executor rule in #367: which existing tier, and for which labels.
- The technical approach in #368, including the ADR on bash or Python.
- How the shell tests run in CI (#412).
- The exact definition of a "fix round" in the E1 report, as long as the baseline and the later measure use the same definition.
- Which fix #401 chooses for the main cause, within Scope → Out (the guards stay the same).
- The order of the work, within Dependencies.
- Which Feature holds the size rule (#488, or a new Feature) and how #545 is sliced.
- How `scripts/refine-check` counts files and test files in `## Files affected`, and how it finds that a test reads a file word for word, as long as each case in E7's **Verified by:** has a test.
- How the size rule and the #367 executor rule combine, as long as neither lowers the other's minimum tier.
- Which Feature holds E8 (#415, or a new Feature) and how #799 is sliced.
- How the command-text tests pin E8's rule, as long as each local-test step named in E8's **Verified by:** has a test.
- Which Feature holds E9 (#564, or a new Feature) and how #738 is sliced.
- How `scripts/refine-check` finds that a test file imports or runs a changed file, including through a fake, as long as each case in E9's **Verified by:** has a test. This includes which real test files the test against the repository names.
- How the turn-count message of #1059 works: the mechanism (a Claude Code hook or something else), the exact message, and whether the count may run slightly ahead of the real turn count. The count may never run behind it.
- The exact later limit for the closing steps (about turn 95–100 at 110), and how the session decides that its code is done.
- How the four points of a small enough story are written in the issue, how the expected number of turns is estimated, and how `scripts/refine-check` reads them.
- Where the story gives the number of run-only test files, as long as the dispatcher's file overlap check reads `## Files affected` unchanged.
- How the `[SESSION]` line counts a session with more than one result.

## Dependencies

- Hard: #368 starts only after the Lane 1 work in Epic #160 (#339, #409, #406) is merged, because all of them change `scripts/dispatcher-invoke.sh`.
- Nothing else. #384's PR #388 is already in merge. The size rule (#545) needs no other issue first. The CI test-evidence rule (#799) needs no open issue first. The run-only test count (#738) needs no open issue first; it builds on the size rule, whose story #545 is closed. The turn-count message (#1059) needs no open issue first; it builds on #490, #717 and #808, which are closed. The run detection (#1097) builds on #738, which is closed.

## Pre-mortem

### E1 evidence — 2026-12-26

- **Risk:** "Not reproducible" becomes an easy way out for any difference. **Mitigation:** The wording covers only this one comparison with the analysis of 2026-10-15, and each difference must be documented.

Lessons read: none matched

### Turn-count message — 2026-12-27

Assume #1059 is built, but E3 fails anyway or proves nothing.

- **Risk:** The cause is wrong. That sessions lose count is inferred, not proven. **Mitigation:** The run log shows when the hand-off message was sent, so a new failure shows whether it was ignored.
- **Risk:** The message never reaches the session while it runs. **Mitigation:** Refinement tests this before it chooses the mechanism.
- **Risk:** The turn limit was raised on 2026-12-07 and may alone keep E3 green. **Accepted:** E3 measures the result, not the reason.
- **Risk:** A fault in the counter stops a session's work. **Mitigation:** A counter failure never stops the session and is visible in the run log.

Lessons read: none matched

### Run detection — 2026-12-28

Assume #1097 is built, but it fails anyway.

- **Risk:** The review gets stuck again on new examples. **Mitigation:** E9 says exactly which errors block: a false alarm in one of the two ordinary cases, or a missed test file that is in the repository when #1097 merges.
- **Risk:** The review argues about which read calls are ordinary. **Mitigation:** E9 lists them exactly (`read_text`, `read_bytes`, `open`). A false alarm for anything outside the list is allowed and does not stop a review.
- **Risk:** The review argues about when a path is only text. **Mitigation:** The case covers only a test file that starts no program and loads no file (Decisions → "'Only text' means a test file that runs nothing").
- **Risk:** The check passes its made-up examples but misses a real test file. **Mitigation:** A test runs the check against the repository's real test files (Decisions → "E9 is also verified against the real test files").
- **Risk:** False alarms make a story look too large. **Accepted:** The story can be kept together with a written reason and at least `executor:claude-code-sonnet` (`Split decision: keep together because …`).

Lessons read: `docs/lessons/run-the-real-chain-early.md`

### Separate verdicts and evidence — 2026-12-31

- **Risk:** A small edit blocks an entire spec or issue because older criteria lack evidence lines. **Mitigation:** Early on, run the mixed example from E15 through both real checks. Edit one criterion and leave its neighbour untouched. This uses the existing runtime and account.
- **Risk:** A line saying “tested” passes the text check and a reviewer accepts it as proof. **Mitigation:** Have the reviewer explain which setup, expected result and source are missing in that example. The mechanical check cannot make that judgment.

Lessons read: `docs/lessons/run-the-real-chain-early.md`

### Closing steps after the hand-off point — 2027-01-02

Assume the closing steps are built, but stories still stop or the change does harm. The PO agreed to each line.

- **Risk:** A session says its code is done when it is not. **Mitigation:** The Tech Lead sets a clear test for "code is done", and the run log shows what the session chose.
- **Risk:** Test failures use up the turns, the session reaches the turn limit and E3 fails. **Mitigation:** The later limit is fixed. At that limit the session pushes and hands off.
- **Risk:** The change works in tests but not in a real session. **Mitigation:** One real story goes through the whole chain early.
- **Risk:** The 20 stories are easier than the earlier ones, so E16 passes for the wrong reason. **Accepted:** E16 measures the result, not the cause.

Lessons read: `docs/lessons/run-the-real-chain-early.md`

### Small enough stories — 2027-01-02

Assume the rule is built, but stories are still large or the change does harm. The PO agreed to each line.

- **Risk:** Refinement writes "45 turns" out of habit, as with the written reasons today. **Mitigation:** E19 compares with the real result. The expected and the real number of turns are shown side by side for its 10 stories.
- **Risk:** There are many small stories, and each costs its own review and merge. **Mitigation:** At closure, the number of stories and the tokens read per Feature are compared with earlier Features. There is no separate limit.
- **Risk:** A story is split so that one half is worthless alone. **Mitigation:** Each part has its own result that can be checked. Otherwise the PO gets a decision blocker (E17).
- **Risk:** A change breaks a test file that the story no longer lists, as in #712. **Mitigation:** The story shows the number of such test files (E9), and CI runs every test before merge.
- **Risk:** The rule works on examples but not on real stories. **Mitigation:** The first 3 real stories are checked before the rest are refined with the rule.

Lessons read: `docs/lessons/run-the-real-chain-early.md`

## Open Questions

None.
