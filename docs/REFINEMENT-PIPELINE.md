# Refinement Pipeline

## Token-saving conventions

Use the repository helper scripts for stable, repeated workflow fields instead of reconstructing those fields in freeform prose. In particular, implementation, review, and merge handoffs use `scripts/session-summary.sh`; merge decisions retain the separate one-line output from `scripts/merge-gate-summary`; and self-review may use focused helpers such as `scripts/ac-summary.sh` and `scripts/dispatcher-change-check.sh`.

Reserve prose for information that the generated fields cannot safely replace: blockers, deviations, residual risk, and decisions. Do not repeat the PR body, implementation summary, or AC/DoD coverage after a generated Session Summary. Helper output is generate-only; the acting executor remains responsible for posting it through the approved GitHub operation transport.

Applicable handoffs must never omit the issue and/or PR number, the relevant fresh head SHA, checks, blockers, or next action. Compactness must not remove approval evidence, unresolved-thread results, merge-policy gates, or any other phase-specific safety requirement. A merge helper's `Merge gate:` line is separate evidence and must not be inserted as an unsupported field inside the generated Session Summary block.

This document defines the normative strategy for issue refinement in HPW-based AI-assisted development. It covers pipeline shape, buffer targets, the usage-feedback loop, parent-linking requirements, and escalation triggers.

---

## Refinement completeness gate

`scripts/refine-check --issue <n> [--repo <owner/repo>] [--json]` is the last step of every refinement (`.claude/commands/refine.md` and the five `refine-*.md` files). It writes and reads no board status. It reads the issue, the repository label list and the open hard dependencies live, and reports one line per check: `type_label`, `executor_label` (story, task and bug only, the dispatcher's executable types), `prio_label`, `hard_dependencies` (an entry names its dependencies in its leading run: `#<n>` references at the start of the entry, optionally after one kind word, joined by `,`, `/`, `&`, `+` or `and`; a later `#<n>` is context, and an entry without a leading reference fails as an entry without an issue number; an open hard dependency passes and is named in the detail, because it blocks implementation, not refinement; fails for a story, task or bug whose `## Dependencies` has no `Hard depends on` entry, where `None.` counts), `required_sections` (per type, non-empty), `open_questions` (on every run: `None.`, no `### ` question), `parent_refs` (on every run, except for an Epic), `spec_record` (the body's `Spec:` line names `specs/<epic>-*/spec.md` for the issue's Epic, the file exists at the recorded commit, and that commit is the newest commit on `main` that changed the spec file or descends from it (compare status `identical` or `ahead`, the rule of the facts reader's spec record); `behind` or `diverged` fails and names both commits, also when no criterion changed, and a failed read gives exit `2`) and `feature_criteria` (`type:feature` only: a `Criterion prefix: F<k>` line, and every Success Criteria item written `**F<k>.<m>** (serves E<n>, …)`) `epic_children_have_feature` (`type:epic`: every open Story, Task and Bug with `Parent epic: #<epic>` has a `Feature group:` naming a `type:feature` issue whose `Parent epic:` is this Epic, open or closed, and issues closed as not planned are not counted; `type:feature`: every `#<n>` under `## Seed Stories` has `Feature group:` naming this Feature; other types skip; an unreadable issue list gives exit `2`) and `catch_all_sort` (see "Catch-all sort" below).

Exit `0`: every applicable check passes. Exit `1`: a check fails and is named. Exit `2`: something could not be read, or the arguments are invalid; never a pass. Only exit `0` permits reporting `Refined` or `Ready for implementation`. After a non-zero exit the refine session lists the failing checks as blockers and reports no `Next action: Ready for implementation`. The refine Session Summary carries the result in `Checks run:`. The script is not an `hpw` command, so `docs/PR-AUTOMATION-MAP.md` does not list it.

## Size gate and executor by size

`/refine-story`, `/refine-bug` and `/refine-task` require a `## Files affected` section of individual repository-relative paths (no directories or globs). `## Files affected` lists the files the story edits; the line `Run-only test files: <N>` below the list (one line, not a list item) gives the number of test files that import a changed module or run a changed script, directly or through a fake (a `tests/` helper the test imports), and that the list does not name. Only the listed paths count toward the 10-file and 5-test-file limits; the run-only test files count toward the 3-file Haiku limit only. `run_only_tests` fails a refinement when the line is missing, repeated or differs from that number: `scripts/refine-check` finds the test files that import or run a changed file, directly or through a `tests/` helper, and fails when the `Run-only test files: <N>` line is missing, repeated or differs from their number; it may also require a test file that only names a changed file outside the two ordinary cases below (an allowed false alarm, no review blocker). A test that only names a changed file or reads its text is not required in two ordinary cases: the path is only text in a test file that starts no program and loads no file, or the test reads the file with `read_text`, `read_bytes` or `open` (this list is complete). `scripts/refine-check` reports `files_affected` (the list is present and usable), `size_split` (more than 10 distinct paths or more than 5 distinct `tests/` paths fails unless the body records `Split decision: keep together because <reason>` and the executor is at least `executor:claude-code-sonnet`), `file_size_plan` (counts the lines of each listed counted file from `file_size.py` and `.hpw/file-size.json`; a file over the warning limit needs a `Size plan: <path> ...` line in `## Scope` in one of three forms: `adds <N> lines` (lines plus N stay at or under the stop limit), `split by this story into <path>[, <path>...]` (each created path listed under `## Files affected`) or `split first in #<n>` (`#<n>` under `Hard depends on:`); a file over the stop limit passes by a split, or by a fourth form, `adds 0 lines because <reason>` (the reason is judged at refinement and in review; a larger rewrite inside the file needs a split even when it adds no lines); it skips when `.hpw/file-size.json` is absent) and `haiku_limit` (`executor:claude-code-haiku` fails for more than 3 listed paths plus the run-only number, a path declared as read verbatim, or a path or basename referenced by a test source, which is treated conservatively as a word-for-word read). `orchestration_executor` applies the orchestration rule: a story, task or bug labelled `flow:orchestration` or `cp:critical-path` passes only with exactly `executor:claude-code-opus`, and it skips otherwise (including Epics and Features); it is independent of the size checks, so an issue must pass both, the stronger minimum wins and neither lowers the other. The rule does not recheck issues refined before it merged.

When `## Files affected` lists a counted dispatcher shell file, `shell_size_gate` requires a line in Scope or Definition of Done containing `counted dispatcher shell files do not grow`, or a line starting with `Shell lines removed:` that describes what is removed and names at least one listed counted file. Both forms are case-insensitive and may be list items. The check skips for Epics and Features, unusable inventories and inventories without a counted file.

Workflow classification comes first. Story, task and bug refinement assesses workflow orchestration and critical-path status independently and writes each as one header line, `Workflow orchestration: <yes|no> — <reason>` and `Critical path: <yes|no> — <reason>`; then it sets the trigger labels to match, and only then chooses the executor. `Workflow orchestration:` is the label `flow:orchestration` ("Coordinates workflow state or next action") and `Critical path:` is the label `cp:critical-path` ("On the critical path to safe merge automation"); the two are independent, so a `no` on one never decides the other. The `Critical path:` line means the label classification only; lane- or Epic-specific dependency ordering goes under `Parallel lane:` or `## Dependencies`. `scripts/refine-check` reports `workflow_classification`: it fails a story, task or bug with a missing or duplicate line (a repeat with the same value still fails), a value other than yes or no, a missing reason, or a line that disagrees with its label in either direction (`yes` without the label, `no` with it), and it skips Epics and Features. `orchestration_executor` stays label-based, so a positive classification with its label still needs exactly Opus there, and a missing label fails in `workflow_classification` even with Opus. Adoption boundary: the check runs in `/refine` runs only, including re-refinements; it never rechecks or relabels issues refined before it merged.

`scripts/refine-check` also reports `decision_document_pr` for a story, task or bug, for Epic specs and ADRs only: the path rule of `/merge` (`DECISION_DOCUMENT` in `src/headless_pr_workflow/dispatcher/merge_step.py`, which `scripts/dispatcher-merge.sh` asks through `hpw dispatcher merge-step decision-documents`, #1125) without its `docs/lessons/` alternative, so a path under `specs/<number>-<slug>/` or a `docs/decisions/ADR-*.md` file. `docs/lessons/` is the intended exception: `/merge` also leaves a PR that changes `docs/lessons/` to the PO (#862), and the check does not cover it. It fails when `## Files affected` lists a decision document and `## Decisions` has no `Decision-document PR: PO merge` line (a `Decision-document PR: separate PR` line does not satisfy it, because the path is still in the issue's scope); it passes when the PO-merge line is present or no decision document is listed; it skips for an Epic, a Feature, an unknown type, or an issue whose `## Files affected` is unusable (`files_affected` already fails). `/refine-story`, `/refine-task` and `/refine-bug` write either the PO-merge line, or the separate-PR line with the path left out of `## Files affected` and the issue or PR named under `## Dependencies`. The dispatcher and `/merge` are unchanged: a refused `/merge` still ends in the blocker it posts today. The check applies at the next refinement of an issue, not to issues refined before it merged.

## Normative Strategy: Rolling, Just-in-Time Refinement

Rolling, just-in-time refinement is the required strategy. Story refinement is always just-in-time against the ready buffer; there is no big-bang refinement, in which all stories of an Epic or Feature are refined before implementation begins. A small Epic simply has all its stories in the buffer at once (ADR-009; Epic #306 → Decisions "No big-bang refinement").

The scheduler breaks a Feature into stories only when the ready buffer needs refilling and no story from an earlier breakdown is left to refine (`docs/commands/dispatcher-scheduler.md` → Just-in-time Feature breakdown).

**Why rolling refinement:**

- The bottleneck is refinement quality and human review bandwidth, not implementation speed.
- Usage feedback from early implementations contains product signal that cannot be anticipated upfront. Refining ahead of that signal produces stale, over-specified requirements.
- Rolling refinement keeps the ready buffer small and fresh, reducing the cost of changing direction.

---

## Buffer Target: 3–5 Issues Refined and Ready

At any point, 3–5 issues should be in the **Ready for implementation** status ahead of the current implementation front.

The range is set by the repository variables `READY_BUFFER_MIN` (currently 3) and `READY_BUFFER_MAX` (currently 5); see [WIP and queue limits](DISPATCHER-CONFIG.md#wip-and-queue-limits). The numbers in this section state the current policy; the variables are what the scripts read.

**Why not fewer than 3:**

- A buffer of 0–2 creates pipeline stalls: if refinement is slow or a decision blocker is open, implementation blocks waiting for ready work.

**Why not more than 5:**

- A buffer larger than 5 increases the risk of refining against stale product understanding. Usage feedback from recent implementations may invalidate over-refined issues before they are pulled.
- Large buffers create a hidden backlog of in-flight refinement work that is difficult to prune without waste.
- Refined stories that wait for a hard dependency count toward the buffer. The one exception: an unrefined hard dependency of a waiting story is refined even when the buffer is full, so a waiting story never waits for good. Only those dependencies can take the buffer above `READY_BUFFER_MAX`; the scheduler gives them the reason `dependency-of-waiting #<n>` (see [dispatcher-scheduler](commands/dispatcher-scheduler.md#ready-buffer)).

The buffer is changed through the repository variables, not through a project decision.

---

## Usage-Feedback Loop

Usage findings from recently implemented stories are first-class inputs to the next refinements. They must be checked before each refinement session.

### When to check

Before beginning refinement on the next issue in a Feature or Epic, check for PO usage findings on recently implemented issues under the same Feature or Epic.

### What to look for

- GitHub comments posted by the PO on issues or PRs closed or merged within the last 14 days under the same Feature or Epic.
- Comments that identify a behavior gap, a misaligned assumption, or a product direction change.

The 14-day lookback window is the default. The PO may adjust this as a documented project decision.

### How to incorporate findings

The Tech Lead classifies each usage finding (`.claude/commands/refine.md` → Step 0):

- A finding that affects scope or an acceptance criterion becomes a `Type: decision` Blocked Declaration on the issue being refined; the affected criterion stays unchanged until the PO answers.
- Any other finding is noted under the issue's `## Decisions` and refinement continues.

A finding is never incorporated into the refinement directly: one that changes scope is a product decision, and only the PO makes it. Usage findings posted by the PO carry the same weight as review blockers.

---

## Pipeline Shape

The flow, from the merged spec to feedback:

```
/spec                    ← the Analyst and the PO write the spec
  │
  ▼
spec PR merged by the PO ← the merge is the PO's approval of the spec
  │
  ▼
spec check               ← scripts/spec-check; a failure is a decision blocker
  │
  ▼
/refine-epic             ← Feature slices, parent links set
  │
  ▼
/refine-feature          ← Feature criteria, Story / Task / Bug seeds
  │
  ▼
/refine-story /
/refine-task /
/refine-bug              ← acceptance criteria, scope, files affected, mapping to Feature criteria
  │
  ▼
Ready for implementation ← buffer maintained at 3–5 issues
  │
  ▼
/implement               ← executor pulls from buffer
  │
  ▼
/review                  ← separate review session
  │
  ▼
/merge                   ← merge owner merges approved SHA
  │
  ▼
usage findings           ← the PO tests the delivery and posts GitHub comments
  │
  ▼
next refinement          ← findings feed into it (see Usage-Feedback Loop)
```

Refinement starts only from a merged spec (`.claude/commands/refine.md` → Tech Lead rules). An Epic without one is not refined.

### `/refine-story`, `/refine-task` and `/refine-bug`: Epic and Feature Requirements Mapping

`/refine-story`, `/refine-task` and `/refine-bug` write a `## Epic and Feature Requirements Mapping` section into every refined Story, Task and Bug; `scripts/refine-check` fails `required_sections` for all three types when it is missing or empty. The refiner reads the parent Epic's merged spec (the approved scope, ADR-008; the Epic issue body only as a legacy fallback when no spec exists) and the parent Feature's body, and lists each requirement that applies to the issue as exactly one of: an acceptance criterion (by number), or an entry under `Not in this story` (`Not in this task`, `Not in this bug`) with a reason — `deferred to #N` or `not applicable`. A deferred requirement must link an existing follow-up issue before the story moves to `Ready for implementation`; the refiner creates it, or raises a `Type: decision` Blocked Declaration when it cannot. Time bounds, delivery guarantees and similar statements an executor needs must be copied into the story's Scope or Acceptance Criteria, not only referenced. When a story adds a new script, a workflow step and docs together, the refiner records a `Split decision:` line in `## Decisions`. Every acceptance criterion of the story appears in the mapping as `AC <n> serves F<k>.<m>` and names the Feature criterion it serves (ADR-009); a criterion without a Feature parent is not allowed. The mapping points to requirements; it does not restate the Epic spec.

### Catch-all sort

`/catch-all-sort <n>` (`.claude/commands/catch-all-sort.md`) sorts an issue whose `Feature group:` is the catch-all Feature (`CATCH_ALL_FEATURE` in `src/headless_pr_workflow/catch_all.py`) into exactly one outcome before any issue body write, in this order: **Moved** (the finding fits a criterion `F<k>.<m>` of an open, refined Feature under an open Epic with a merged spec, or an open Feature with no criteria under an open Epic whose merged spec passes `scripts/spec-check` and covers the finding, never a closed Feature or Epic; the issue then waits under that Feature and no breakdown is started; the entry for such a target carries one line ``Covering spec section: `specs/<epic>-<slug>/spec.md` → <section>``, with the target Epic's spec and a `##` or `###` heading of it, and adds no criterion; `Parent epic:`, `Feature group:` and the spec record are rewritten, `Found under:` and `Origin:` are kept, no criterion is added), **Maintenance** (class M1, M2, M3, M4, M6, M8 or M11 of spec #530; refined without the PO), **Decided by a merged spec** (a finding of any type, not allowed maintenance, whose every part a current criterion or decision of a merged Epic spec requires; refined under the catch-all Feature with no PO reply, on pinned evidence; a finding with any part left uncertain, such as a partial match, a change not merged yet, a decision superseded before refinement or a part no provision requires, gets no such entry and ends in Decision) or **Decision** (anything else; a `Type: decision` Blocked Declaration naming the M class or the failed part of the general line, body unchanged). The Decision declaration offers homes for the finding, in this order: a) an existing open Epic with a merged spec that passes `scripts/spec-check`, never #530, with a proposed Feature title and 1–3 draft Feature criteria; b) a new Epic with a working title and a goal paragraph of at most five sentences; c) closing the issue as not planned, so a blocker has 3 options. `Recommendation:` names exactly one letter: a) when the picked Epic's spec names the finding's area, otherwise b); c) when the finding no longer reproduces on `main` or another issue covers it. The draft criteria and the goal paragraph are proposals that only the PO's `/spec` session makes scope (ADR-009 item 4), in a block after the declaration's fields. Each option's `Next step <letter>:` line comes from `hpw next-step render`: a) `/spec <epic>` and b) `/spec "<working title>" <n>` in `Claude Code or Codex`, c) the `/unblock` reply on the issue. The Decision declaration carries exactly one `Delivery:` line, after the `Effect on Epic:` block and before `Declared by: claude-code (/catch-all-sort)`: `Delivery: weekly list` or `Delivery: immediate — <security | data-loss | outage | work-in-progress>: <one-sentence reason>`; `immediate` only when the finding, read from the issue's `Reason`/Goal and `Origin:` link, states one of four conditions (`security` an active security risk, `data-loss` a risk of data loss, `outage` an outage, `work-in-progress` work in progress that cannot safely continue without the PO's decision), with the condition and the fact that shows it, and a doubt is `weekly list`. A `weekly list` question waits for the weekly placement list on #538 (the catch-all Feature), queues no `decision_blocker` event and does not @mention the PO, and the sort's `Next action:` is `Needs PO decision — <next step>` with the step of `hpw next-step render --command "#<n>: Decision <letter>" --number <CATCH_ALL_FEATURE> --where "a reply on GitHub" --then "the dispatcher applies the choice and the next run resumes"`; an `immediate` one is announced at once with the `/unblock` next step. In either form the body stays unchanged and no sort entry is written. Moved, Maintenance and Decided by a merged spec write a `### Catch-all sort — YYYY-MM-DD` entry under `## Decisions`; a Decided-by-a-merged-spec entry carries one or more lines ``Deciding provision: [`specs/<n>-<slug>/spec.md`](https://github.com/<owner>/<repo>/blob/<40-hex commit>/specs/<n>-<slug>/spec.md) at `<commit>` → <provision>`` (a full 40-hex commit of `main`; `<provision>` is `E<n>` or `Decisions "<decision heading>"`) and one line `Part: <part of the finding> — <provision>: <how it requires this part>` for each part, its criteria serve F1.4 of the catch-all Feature, and a change to an ADR or an Epic spec also carries the `Decision-document PR: PO merge (ADR-011 item 5)` line (E7); the sort Session Summary (`Command: catch-all-sort`) carries `Catch-all sort: moved to #<feature> (F<k>.<m>)`, `Catch-all sort: moved to #<feature> (covering spec section)`, `Catch-all sort: maintenance M<n>`, `Catch-all sort: decided by spec <path> → <provision>` or `Catch-all sort: decision M<n>`. `scripts/refine-check` reports `catch_all_sort`: `skip` for an issue with no `Feature group:` or outside the catch-all Feature with no sort entry, `fail` when `## Decisions` has no sort entry or the latest entry names no class token, a class outside M1, M2, M3, M4, M6, M8, M11, or more than one class, otherwise `pass`. For an issue outside the catch-all Feature with a sort entry (a Moved issue) the latest entry is judged, never skipped: the check reads the target Feature named by the issue's own `Feature group:` line; a target with `F<k>.<m>` criteria passes when the entry names one of them or carries a valid `Covering spec section:` line, a target with no criteria passes only with a valid `Covering spec section:` line, and an unreadable Feature or spec fails with the reason; a section line is valid when its path equals the path of the issue's `Spec:` record and the section text before the first ` → ` equals a `##` or `###` heading of that spec at the recorded commit. For a latest entry with a `Deciding provision:` or `Part:` line (or a line of the earlier reply-based form, which fails as missing evidence), class tokens are not judged: the evidence rule of `src/headless_pr_workflow/catch_all_evidence.py` judges it against the `main` commit read at run time (`gh api repos/<repo>/commits/main`), the spec text at the pinned commit and on `main`, and whether the pinned commit is reachable from `main` (`gh api repos/<repo>/compare/<pinned>...<main>`, status `ahead` or `identical`). It passes (`evidence current: <path> <provision>[, ...]; compared against main <commit>`) only when every cited provision is pinned in this repository, its text is unchanged on `main`, no later `Decisions` entry replaces or supersedes it, and every `Part:` line names a cited provision with a reason; otherwise it fails with `missing: …`, `unreadable: …` or `stale: …`, and a failed read is a fail, never exit `2`. The check reads no comment and no PO reply. `/refine-story`, `/refine-bug` and `/refine-task` continue from the latest sort entry and sort with the same rules only when there is none (a manual `/refine`, or the answer to a sort decision blocker); continuing from a latest Decided-by-a-merged-spec entry, they first reread each cited provision in the current `main` spec and sort again, never refining on the old entry, when a provision changed, was removed or superseded, or no longer requires a part. The scheduler step that starts the sort is described in `docs/commands/dispatcher-scheduler.md`. After Moved, a closed-Epic M1 decision is made only through `hpw catch-all-m1 <facts-file> [--date YYYY-MM-DD] [--repo-root <path>] [--json]` (`src/headless_pr_workflow/catch_all_m1.py`) and its output is applied as returned: the Tech Lead interprets the spec text and supplies comparable facts in a JSON file, and a file with an unknown or verdict-carrying field (a class, entry, blocker, outcome, next action or a flag such as "restores only") is refused with exit `2` and no proposed effects. The command reads the spec at the pinned commit from the local git object store and the Epic's state, and returns `m1` only when the Epic is closed, the pin is readable and reachable from `main`, the criterion wording equals the spec's at the pin, a required behaviour was observed otherwise under a covered condition, every requested behaviour restores a breached required behaviour as the criterion requires it (the general line), and no changed path falls under M9; otherwise it returns `decision` with one reason per failed check, a PO decision request with the rendered `Next step <letter>:` lines, no sort entry and `Next action: Needs PO decision — <next step>`. It writes nothing to GitHub; an open-Epic or non-M1 finding follows the unchanged rules. After `/unblock` on a Decision blocker of the sort, the resume of the answered home blocker (`catch-all-sort.md` → Resume of an answered home blocker) records the answer under `## Decisions` as a decision entry (date, link, chosen and rejected options), never as a scope change of spec #530, and its `Next action:` is the PO's next step for the chosen option, rendered by `hpw next-step render`: a) `/spec <epic>`, or the review and merge of that Epic's open spec PR; b) `/spec "<working title>"` until the PO replies `Home: #<epic>` with `/unblock`, then as a); c) the issue is closed as not planned and the Session Summary says so. Once the home Epic's spec has merged and its record is `current`, the resume sorts the issue Moved to that Epic's covering Feature, with an entry naming the covering spec section and the answered blocker; until then the scheduler holds it with `home-epic-not-refined #<epic>`.

Urgency re-check (issue #1173): when the issue's open sort blocker has `Delivery: weekly list` and a trusted comment is newer than it and than the latest urgency record (the `urgency_recheck` fact of `hpw dispatcher facts read`; a `## Placement escalation`, `## Placement answer`, list, acknowledgement or `Urgency check: routine` comment, a `## Session Summary` and a comment of only `Decision <letter>` and `/unblock` lines never count), the scheduler starts `/catch-all-sort <n>` with the reason `urgency-recheck` and the session runs its re-check mode (`catch-all-sort.md` → Urgency re-check). It reads the counting comments only for urgency against the four conditions of the `Delivery:` line (`security`, `data-loss`, `outage`, `work-in-progress`); a doubt is routine. It writes exactly one comment: `## Placement escalation` with a line `Delivery: immediate — <security | data-loss | outage | work-in-progress>: <reason>`, which makes the blocker's `decision_blocker` event due at once and takes the issue out of every later weekly list, or a comment with the line `Urgency check: routine — <reason>`, after which the question keeps waiting with no event. It writes no body change, no sort entry, no label and no Session Summary, and refines nothing.

### Epic coverage check

`scripts/criteria-check --epic <n> [--repo <owner/repo>] [--ref <git-ref>] [--json]` reads the Epic's merged `specs/<n>-*/spec.md` (Epic criteria `E<n>`), the Feature criteria of each child `type:feature` issue (`**F<k>.<m>** (serves E<n>, …)`) and the Story, Task and Bug criteria of each child issue with their `AC <n> serves F<k>.<m>` mapping lines. It reports every Epic criterion no Feature criterion covers and every criterion that names no parent or an unknown one. Closed issues created before 2026-11-07 with no criterion ids are skipped (ADR-019): a closed child Feature with no `Criterion prefix: F<k>` line, or a closed child Story, Task or Bug with no `AC <n> serves F<k>.<m>` phrase, created before that date, gives no finding and serves no Epic criterion, and the output lists it as `skip: #<n> - created before 2026-11-07 (<createdAt>), no criterion ids`. Open issues, newer issues and issues that carry criterion ids are checked in full. The `**F<k>.<m>**` ids of a skipped Feature's Success Criteria stay known parents for its stories, so an old story that carries ids is checked against them (#759, Decision A). The Epic body's coverage table (the `Epic criterion` table with a `Delivered by` column) traces an Epic criterion that only such skipped issues delivered: when no Feature criterion covers it and its row names at least one skipped issue, the coverage line reads `E<n>: traced by the coverage table of #<epic>: …`. A named issue that is still open gives `coverage-table-issue-open`, and one that is not a child of the Epic gives `coverage-table-issue-not-child`. An uncovered Epic criterion whose **Verified by:** line contains "the PO" (whole words, any case), and that the coverage table does not trace, is listed as `E<n>: PO check - no Feature criterion serves it; the PO verifies it at closure` and is no finding; `--json` marks it `"po_check": true`. Exit `0`: no finding. Exit `1`: one or more findings. Exit `2`: a read failed, the spec is missing or ambiguous, a closed child issue's creation date cannot be read, or the arguments are invalid; never a pass. The refine commands do not run it; `/verify-closure` does.

---

## Criteria-writing rules and the `verification_line` check

`docs/CRITERIA-WRITING.md` holds two rules for every criterion at every level (Epic, Feature, Story, Task, Bug): write a separate criterion for each outcome that can pass or fail on its own, and write an evidence plan for each new or changed criterion before work starts, on a nested `**Verified by:**` line (`Setup: …; Pass: …; Evidence: …`). The `verification_line` check of `scripts/spec-check` and `scripts/refine-check` (#1192) fails a new or changed criterion that has no non-blank `**Verified by:**` line, and leaves an unchanged criterion alone; it judges only that the line is present, not what it says. The refine commands and `/spec` point to the guide and show the line form.

## Parent-Linking Requirement

`/refine-epic` and `/refine-feature` must set the GitHub parent link on all sub-issues they create. This is a normative pipeline requirement, not an optional convention.

**Why:** GitHub's native sub-issue relationship is the mechanism that allows the usage-feedback loop to scope its lookback correctly. Without parent links, the pipeline cannot reliably find related usage findings when refining the next issue under the same Feature or Epic.

Implementation of this requirement in the `/refine-epic` and `/refine-feature` commands is tracked separately from this document.

---

## Escalation Triggers

The following conditions need a decision from the PO. The Tech Lead does not resolve them and asks nothing in the session. Each action is a `Type: decision` Blocked Declaration on the issue being refined, in the [Blocked Status Protocol](PROJECT-STATUS.md#blocked-status-protocol) format, posted after the search for an existing answer in `docs/`, the ADRs and the parent `## Decisions`.

| Condition | Action |
|---|---|
| A PO usage finding contradicts an existing acceptance criterion on an open story | Stop. Post a `Type: decision` Blocked Declaration on the issue being refined naming the conflict. |
| Refinement of a story would change the scope of a story already in implementation | Stop. Post a `Type: decision` Blocked Declaration on the issue being refined naming the overlap; update neither story. |
| A dependency decision required for refinement has not been made and cannot be deferred | Stop. Post a `Type: decision` Blocked Declaration on the issue being refined naming the open decision. |
| The ready buffer drops to zero and no issue can be refined without an unresolved dependency | Stop. Post a `Type: decision` Blocked Declaration on the issue being refined naming the pipeline stall. |
| A usage finding indicates a product direction change that affects multiple open issues | Stop. Post a `Type: decision` Blocked Declaration on the issue being refined; refine nothing further under the affected Feature or Epic until the PO answers. |
| An acceptance criterion cannot be determined without product, legal, or release judgment | Stop. Post a `Type: decision` Blocked Declaration on the issue being refined naming the criterion. |
