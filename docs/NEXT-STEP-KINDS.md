# Next-Step Comment Kinds

This is the inventory of every comment kind that asks the PO to act (Epic #566, issue #605). A comment kind is in scope when the flow waits for the PO. Each kind names the PO's next step in three parts: the command with its issue or PR number, where to run it, and what happens afterwards. The text comes from one shared source, `hpw next-step render` (`src/headless_pr_workflow/next_step.py`); a Blocked Declaration carries it in the `Next step:` field of `docs/PROJECT-STATUS.md` → Declaration format.

`tests/test_next_step_kinds_check.py` (the E4 check) reads this file. It fails when:

- a producer found in the repository by one of the markers below is not listed here, as a kind or as not in scope;
- a listed producer file does not exist;
- a `converted` kind's example lacks one of the three parts, read by the shared parser;
- a listed producer of a `converted` kind does not show its next step (see Per-producer check): for a command file, the part of the file that describes the kind's comment lacks it, and the failure is `producer <path> → <part> of kind <name> lacks <missing>`; for a script, module or forwarding producer, the file lacks it, and the failure is `producer <path> of kind <name> lacks <part>`; one failure per missing part, where `<missing>` and `<part>` are `the command`, `the number`, `the place` or `what happens afterwards`;
- a command-file producer of a `converted` kind names no part (`producer <path> of kind <name> names no part`), or its name matches no part of the file (`producer <path> → <part> of kind <name> matches no part of the file`) or more than one (`producer <path> → <part> of kind <name> matches <count> parts of the file`);
- a kind is not marked as concerning an issue or PR (`yes`) or none (`no`) in the Concerns column, or a kind marked `yes` has a next step without a number;
- a `pending` kind is not named in the check's pending list, or the pending list names a kind that is not `pending` here.

A story that converts a producer changes its status to `converted`, replaces the example with a rendered next step, and removes the kind from the check's pending list.

## Next-step text

The shared source writes one line in one of three forms, chosen by the place:

- a session command: ``Next step: run `/spec 418` in Claude Code or Codex; then the PO merges the spec PR and the next `/refine 545` continues.``
- a reply on GitHub: ``Next step: reply `/unblock` on #605 on GitHub; then the dispatcher resumes the story on its next run.``
- a session command with a quoted working title, for the catch-all sort's new-Epic option (issue #1009): ``Next step b: run `/spec "Standing review of flaky tests" 1012` in Claude Code or Codex; then the PO replies Home: #<epic> with /unblock on #1012.`` It still names the catch-all issue's number. `hpw next-step render --command '/spec "<working title>"'` accepts one quoted title after the command name; a missing title, unbalanced quotes or a backtick in the title is rejected with an error that names the working title.

- a terminal command, for a notification that concerns no issue or PR (issue #890): ``Next step: run `gh run list --limit 5` in a terminal; then the PO sees whether the trigger runs.`` This is the only line without a number: `hpw next-step render` accepts it without `--number` and only with the place `a terminal`, and `--json` then reports no number.

The place is `Claude Code`, `Codex`, `Claude Code or Codex`, `a reply on GitHub`, or `a terminal`. A reply is not run in a session, so it is not joined with a session place. A `Type: decision` declaration writes one `Next step <letter>:` line per option. The text never contains the Codex review trigger phrase (ADR-006); it names the command that posts it.

## Per-producer check

The example of a kind is text the check reads, not what a producer writes, so the check also reads every listed producer file of every `converted` kind (issue #1093). Each file is read once per run. The file type decides how it shows its next step:

- a command file (`.claude/commands/*.md`) is checked per comment (issue #1095). One command file can describe several comments, so its next step is read only in the part of the file that describes the kind's comment. The Producer column names that part after the path: `` `<path>` → <part> ``, where the name runs to the next backticked path or the end of the cell, because a title may hold a comma. A part is a heading, by its title, or a list item, by its leading label: the item's bold opening text without the colon or, with no bold text, the text before the first ` (` or `:`. The name is compared with the whole title or label, never as a substring, and must match exactly one part of the file. A heading part ends at the next heading of the same or a higher level; a list-item part ends at the next item at the same or a lower indentation, or at the next heading. A line inside a fenced code block is never a part and never ends one. The part holds a `hpw next-step render` call (or the flags after `rendered with`) on one line. A part of the next step is present when some call inside the named part carries it: `--command` with the example's command or a `<...>` placeholder; `--number` with any value (a kind marked `yes` only); `--where` with the example's place or a `<...>` placeholder; `--then` with any value. A call elsewhere in the file does not count, and neither does a pointer to another file, such as `.claude/commands/refine.md`. Several kinds name the same part when one text describes all their comments, as the three refine Session Summary kinds do;
- a script or module (`scripts/*.sh`, `src/**/*.py`) calls the shared source: `hpw next-step render`, `next_step.render` or an import of `next_step`. `render` refuses a call without a part, so the call is the evidence, and a file without it lacks all four parts;
- a forwarding producer only passes on a line its caller rendered, so it shows its next step by the field named for it: `scripts/slack-notify.sh` by `next_step`, `scripts/session-summary.sh` by `--next-step`.

`refine-decision-summary` lists seven command files (`refine.md`, `refine-epic.md`, `refine-feature.md`, `refine-story.md`, `refine-task.md`, `refine-bug.md` and `catch-all-sort.md`); each is read on its own, by its named part. `tests/fixtures/catch-all-sort-7f2bd16.md` is `catch-all-sort.md` before its call was written (#1063); the check must fail on it, read by its `Session Summary` part.

## Markers

The check finds producers by these markers. It scans `scripts/`, `src/` and `.claude/commands/`:

- `blocker`: a string literal that starts a comment with `## Blocked Declaration` in `scripts/` or `src/` (the heading after a quote, followed by an escaped or real line end), or a command file in `.claude/commands/` that mentions `Blocked Declaration` or `Blocked Status Protocol`. Readers that only test for the heading do not match.
- `next-action`: a line containing `Next action:`.
- `slack:<event>`: an event of the `case` in `scripts/slack-notify.sh`.
- `closure-request`: a line containing `Reply with exactly "yes"`, the `/verify-closure` request for the PO's confirmation.

A producer written in another way is not found. When you add one, add its marker here and in the check.

## Kinds

The Concerns column is `yes` when the kind concerns an issue or PR, so its next step carries a number, and `no` when it concerns none (issue #890). The E4 check fails on a `yes` kind whose converted example has no number, and on a row with another value.

| Kind | Marker | Producer | Feature | Concerns | Status | Example |
|---|---|---|---|---|---|---|
| dispatcher-conflict-blocker | blocker | `scripts/dispatcher-invoke.sh`, `src/headless_pr_workflow/dispatcher/session_blocker.py` | #589 | yes | converted | ``Next step: run `/implement 606` in Claude Code or Codex; then the story starts once the stated condition holds.`` |
| dispatcher-mid-cycle-blocker | blocker | `scripts/dispatcher-invoke.sh`, `src/headless_pr_workflow/dispatcher/session_blocker.py` | #589 | yes | converted | ``Next step: run `/implement 606` in Claude Code or Codex; then the PO replies /unblock on #606 and the dispatcher resumes the story.`` |
| dispatcher-draft-continue-blocker | blocker | `scripts/dispatcher-invoke.sh`, `src/headless_pr_workflow/dispatcher/session_blocker.py` | #589 | yes | converted | ``Next step: reply `/unblock` on #880 on GitHub; then the dispatcher continues /implement 880 on draft PR #902 on its next run.`` |
| dispatcher-fix-round-max-blocker | blocker | `scripts/dispatcher-invoke.sh`, `src/headless_pr_workflow/dispatcher/session_blocker.py` | #589 | yes | converted | ``Next step: run `/implement 606` in Claude Code or Codex; then the PO replies /unblock on #606 and the dispatcher continues (or raises CODEX_FIX_ROUND_MAX first).`` |
| dispatcher-merge-owner-blocker | blocker | `scripts/dispatcher-invoke.sh`, `src/headless_pr_workflow/dispatcher/session_blocker.py` | #589 | yes | converted | ``Next step: run `/merge 900` in Claude Code or Codex; then the PO runs /cleanup 900 (Merge Takeover).`` |
| bookkeeping-resource-blocker | blocker | `src/headless_pr_workflow/codex_review_bookkeeping.py` | #589 | yes | converted | ``Next step: reply `/unblock` on #607 on GitHub; then the job acts on the next Codex result for the story once the cause named under Unblocked when is gone.`` |
| bookkeeping-external-blocker | blocker | `src/headless_pr_workflow/codex_review_bookkeeping.py` | #589 | yes | converted | ``Next step: reply `/unblock` on #607 on GitHub; then the job acts on the next Codex result for the story once the cause named under Unblocked when is gone.`` |
| codex-worker-fix-round-blocker | blocker | `src/headless_pr_workflow/dispatcher/codex_worker.py` | #589 | yes | converted | ``Next step: reply `/unblock` on #607 on GitHub; then the worker may start the next fix round once CODEX_FIX_ROUND_MAX is raised, or the new head gets its /review once the findings are fixed on the PR branch.`` |
| refine-decision-blocker | blocker | `.claude/commands/refine.md` → Decision blockers, `.claude/commands/refine-epic.md` → Open Questions Format, `.claude/commands/refine-feature.md` → Open Questions Format, `.claude/commands/refine-story.md` → Open Questions Format, `.claude/commands/refine-task.md` → Open Questions Format, `.claude/commands/refine-bug.md` → Open Questions Format, `.claude/commands/catch-all-sort.md` → Catch-all sort | #589 | yes | converted | ``Next step b: run `/spec "Standing review of flaky tests" 1012` in Claude Code or Codex; then the PO replies Home: #<epic> with /unblock on #1012.`` |
| implement-decision-blocker | blocker | `.claude/commands/implement.md` → Next steps | #589 | yes | converted | ``Next step a: reply `/unblock` on #608 on GitHub; then the dispatcher resumes /implement 608 with the answer.`` |
| implement-conflict-blocker | blocker | `.claude/commands/implement.md` → Next steps | #589 | yes | converted | ``Next step: reply `/unblock` on #608 on GitHub; then the dispatcher resumes /implement 608 once the WIP slot or the files are free.`` |
| implement-other-blocker | blocker | `.claude/commands/implement.md` → Next steps | #589 | yes | converted | ``Next step: reply `/unblock` on #608 on GitHub; then the dispatcher resumes /implement 608 once the prerequisite is done.`` |
| implement-waiver-blocker | blocker | `.claude/commands/implement.md` → Waiver blocker | #589 | yes | converted | ``Next step b: run `/implement 608` in Claude Code or Codex; then the findings are fixed in this story after /unblock with B chosen.`` |
| review-decision-blocker | blocker | `.claude/commands/review.md` → Next steps | #589 | yes | converted | ``Next step a: reply `/unblock` on #620 on GitHub; then the dispatcher resumes /review 620 with the answer.`` |
| review-waiver-blocker | blocker | `.claude/commands/review.md` → Waiver blocker | #589 | yes | converted | ``Next step b: run `/implement 620` in Claude Code or Codex; then the findings are fixed in this story after /unblock with B chosen.`` |
| slack-po-blocker | slack:po_blocker | `scripts/slack-notify.sh` | #589 | yes | converted | ``Next step: run `/implement 606` in Claude Code or Codex; then the story starts once the stated condition holds.`` |
| slack-decision-blocker | slack:decision_blocker | `scripts/slack-notify.sh` | #589 | yes | converted | ``Next step a: reply `/unblock` on #608 on GitHub; then the dispatcher resumes the story with the answer.`` |
| slack-failure-stop | slack:failure_stop | `scripts/slack-notify.sh` | #560 | yes | converted | ``Next step: reply `/unblock` on #503 on GitHub; then the dispatcher starts sessions again on its next run.`` |
| refine-decision-summary | next-action | `.claude/commands/refine.md` → PO next step, `.claude/commands/refine-epic.md` → Outcome, `.claude/commands/refine-feature.md` → Outcome, `.claude/commands/refine-story.md` → Outcome, `.claude/commands/refine-task.md` → Outcome, `.claude/commands/refine-bug.md` → Outcome, `.claude/commands/catch-all-sort.md` → Session Summary, `src/headless_pr_workflow/catch_all_m1.py` | #590 | yes | converted | Next step: reply `/unblock` on #545 on GitHub; then the dispatcher's next run starts `/refine 545`. |
| refine-scope-answer-summary | next-action | `.claude/commands/refine.md` → PO next step, `.claude/commands/refine-epic.md` → Outcome, `.claude/commands/refine-feature.md` → Outcome, `.claude/commands/refine-story.md` → Outcome, `.claude/commands/refine-task.md` → Outcome, `.claude/commands/refine-bug.md` → Outcome | #590 | yes | converted | Next step: run `/spec 418` in Claude Code or Codex; then the PO merges the spec PR and the next `/refine 545` resumes. |
| refine-spec-pr-open-summary | next-action | `.claude/commands/refine.md` → PO next step, `.claude/commands/refine-epic.md` → Outcome, `.claude/commands/refine-feature.md` → Outcome, `.claude/commands/refine-story.md` → Outcome, `.claude/commands/refine-task.md` → Outcome, `.claude/commands/refine-bug.md` → Outcome | #590 | yes | converted | Next step: reply `review and merge the spec PR` on #640 on GitHub; then the next `/refine 545` resumes. |
| implement-session-summary | next-action | `scripts/session-summary.sh` | #590 | yes | converted | Next step: reply `/unblock` on #608 on GitHub; then the dispatcher resumes /implement 608 with Decision A. |
| review-session-summary | next-action | `scripts/session-summary.sh` | #590 | yes | converted | Next step: reply `/unblock` on #620 on GitHub; then the dispatcher resumes /review 620 with Decision A. |
| verify-closure-request | closure-request | `.claude/commands/verify-closure.md` → 9. Post the single successful summary, then stop | #591 | yes | converted | ``Next step a: reply `yes` on #891 on GitHub; then run /verify-closure 891 again in Claude Code or Codex to close the issue.`` |
| slack-evidence-unwritable | slack:evidence_unwritable | `scripts/slack-notify.sh` | #591 | yes | converted | ``Next step: reply `/unblock` on #899 on GitHub; then once the write works the dispatcher's next run posts the merge confirmation on #900 and the alert stops.`` |
| slack-feature-closure-confirmation | slack:feature_closure_confirmation | `scripts/slack-notify.sh` | #591 | yes | converted | ``Next step: run `/verify-closure 891` in Claude Code or Codex; then the PO replies yes on GitHub once the technical summary appears and runs /verify-closure 891 again to close the issue; no sends it back for rework and leaves it open.`` |
| slack-epic-closure-approval | slack:epic_closure_approval | `scripts/slack-notify.sh` | #591 | yes | converted | ``Next step: run `/verify-closure 566` in Claude Code or Codex; then the PO replies yes on GitHub once the technical summary appears and runs /verify-closure 566 again to close the issue; no sends it back for rework and leaves it open.`` |
| slack-catch-all-wait | slack:catch_all_wait | `scripts/slack-notify.sh` | #912 | yes | converted | ``Next step: reply `/unblock` on #823 on GitHub; then the dispatcher's next run starts /refine 823.`` |
| slack-placement-list | slack:placement_list | `scripts/slack-notify.sh` | #1162 | yes | converted | ``Next step: reply `#<n>: Decision <letter>` on #538 on GitHub; then the dispatcher's next cycle posts a Placement answer on each issue you named.`` |
| slack-catch-all-overdue | slack:catch_all_overdue | `scripts/slack-notify.sh` | #912 | yes | converted | ``Next step: reply `#<n>: Decision <letter>` on #538 on GitHub; then the dispatcher's next cycle posts a Placement answer on each issue you named.`` |
| slack-placement-list-missed | slack:placement_list_missed | `scripts/slack-notify.sh` | #912 | yes | converted | ``Next step: reply `/unblock` on #971 on GitHub; then the dispatcher's next run starts /refine 971.`` |
| slack-merge-hold-reminder | slack:merge_hold_reminder | `scripts/slack-notify.sh` | #1202 | no | converted | ``Next step: run `gh issue edit 1202 --repo LauraMardones/headless-pr-workflow --remove-label merge-hold` in a terminal; then the dispatcher's next merge pass merges the held PR.`` |
| slack-dispatch-trigger-stopped | slack:dispatch_trigger_stopped | `scripts/slack-notify.sh` | #591 | no | converted | ``Next step: run `gh run list --workflow dispatcher.yml --branch main --event workflow_dispatch --limit 5` in a terminal; then you see whether the trigger runs; if not, fix the GitHub setting or token named in the link and the alert clears once a newer dispatched run exists.`` |

## Not in scope

These producers match a marker, but the flow does not wait for the PO.

| Marker | Producer | Reason |
|---|---|---|
| next-action | `scripts/pr-context` | terminal output of a session tool, not a GitHub comment (Feature #590 → Out of scope) |
| next-action | `src/headless_pr_workflow/cli/__init__.py` | terminal output of `hpw next-action`, not a GitHub comment (Feature #590 → Out of scope) |
| next-action | `.claude/commands/cleanup.md` | a cleanup Session Summary hands no step to the PO (Feature #590 → Decisions) |
| slack:usage_limit_reached | `scripts/slack-notify.sh` | the dispatcher resumes by itself at 00:00 UTC; nothing waits for the PO |
| next-action | `.claude/commands/refine.md`, `.claude/commands/refine-epic.md`, `.claude/commands/refine-feature.md`, `.claude/commands/refine-story.md`, `.claude/commands/refine-task.md`, `.claude/commands/refine-bug.md`, `.claude/commands/catch-all-sort.md` | `Next action: Ready for implementation` and `Next action: Refined; blocked by #X` of a refine Session Summary: the next step is the flow's, not the PO's (issue #612) |
| next-action | `.claude/commands/merge.md` | a merge Session Summary hands no step to the PO: `scripts/session-summary.sh` rejects `--next-step` for `merge` (issue #613) |
| next-action | `scripts/dispatcher-merge.sh`, `scripts/dispatcher-cleanup.sh`, `src/headless_pr_workflow/codex_review_bookkeeping.py` | the merge, cleanup and bookkeeping move Session Summaries call `scripts/session-summary.sh` without `--next-step`: the flow does not wait for the PO (issue #613) |
| next-action | `src/headless_pr_workflow/dispatcher/facts.py` | a reader, not a producer: the facts read the spec a failed refine Session Summary's `Next action:` line waits for, to lift the `last-refinement-failed` gate when it merges; it writes no comment (issue #872) |
| slack:dispatcher_error | `scripts/slack-notify.sh` | the dispatcher reports its own error; no command of the PO's follows from the message (Feature #591 → Decisions "Which Slack kinds wait for the PO", issue #890) |
| slack:red_flow_health | `scripts/slack-notify.sh` | a health signal for the PO's information; the flow does not wait for the PO (Feature #591 → Decisions "Which Slack kinds wait for the PO", issue #890) |
