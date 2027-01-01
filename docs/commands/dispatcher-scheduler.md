# Command: `hpw dispatcher scheduler next`

Chooses the dispatcher's next new-work action from the facts of [`hpw dispatcher facts read`](dispatcher-facts.md): which unsorted catch-all issue to sort, which Epic, Feature or story to refine next, or which ready story to start implementing. It never writes to GitHub and never reads the board (ADR-010: decisions come from facts; ADR-014: one building block, one JSON line). It returns one action per run; the dispatcher calls it again on the next run (ADR-012: one session at a time). Code: `src/headless_pr_workflow/dispatcher/scheduler.py`. In a dispatcher run, `hpw` runs from an export of the commit the run started on, whatever branch a session leaves checked out (#497, [DISPATCHER-CONFIG](../DISPATCHER-CONFIG.md)).

```
hpw dispatcher scheduler next --repo <owner/repo> [--facts-file <path>] [--in-implementation <n>[,<n>...]] [--in-flight <n>[,<n>...]] [--dry-run]
```

Python: `choose_next(facts, *, in_implementation, limits, exclude=(), in_flight=()) -> Decision` is the rule itself and gets no gateway; `next_action(gateway, repo, *, in_implementation, exclude=(), env=None, facts=None, in_flight=()) -> Result` loads the limits, reads the facts with `read_facts` unless they are given, and returns what the command prints.

- `--facts-file <path>`: use the JSON line printed by `hpw dispatcher facts read` instead of reading GitHub. A file that cannot be read or parsed, or whose `result` is not `read`, gives exit `3`.
- `--in-implementation`: the issue numbers of the stories in implementation, comma-separated; empty or absent means none. They count for the WIP limit and the file overlap. The dispatcher passes the stories with an open linked PR that is a draft, or whose current head has a fix round due (#475). A listed story is refined at step 2 only when stale or due a refinement after the PO's `/unblock` (see "Stories in implementation or in flight"). The list is trusted as given: the caller owns it.
- `--in-flight`: the issue numbers of every other story with work in flight, comma-separated; empty or absent means none. The dispatcher passes every other open Story, Task or Bug with an open linked PR, and every one with an open `dependency`, `external`, `conflict` or `resource` Blocked Declaration that no later PO `/unblock` line resolves (#475). A listed story is never an implementation candidate, is refined only when stale or when it is due a refinement after the PO's `/unblock` (step 2, see "Stories in implementation or in flight"), and is **not** counted for the WIP limit or the file overlap. A number in both lists counts as `--in-implementation`.
- `--dry-run` is accepted and changes nothing: the command has no write to skip.

Environment: `GH_TOKEN` (through `gh`, only without `--facts-file`), `DECISION_BLOCKER_PO_LOGIN` (passed to the facts reader), and the three limits `WIP_LIMIT_IMPLEMENTATION`, `READY_BUFFER_MIN`, `READY_BUFFER_MAX`, checked by the rules of `scripts/lib/limits.sh`: a whole number (`08` is 8), `WIP_LIMIT_IMPLEMENTATION` 1 or more, `READY_BUFFER_MIN` not above `READY_BUFFER_MAX`. A missing, empty or invalid value gives exit `3` before any GitHub read, and `error` names the variable and its value.

## Exit codes

| Code | Result | Meaning |
|---|---|---|
| `0` | `sort`, `refine` or `implement` | an action is chosen |
| `1` | `idle` | nothing to do (`action` is `null`) |
| `2` | `invalid` | invalid arguments |
| `3` | `unreadable` | the facts cannot be read or used, or a limit is invalid (`action` is `null`) |

## Output

One JSON line on stdout: `{"ok", "block": "scheduler", "operation": "next", "result", "action", "skipped", "notes", "counts", "limits", "error"}`.

- `action`: `null`, or `{"kind": "sort" | "refine" | "implement", "issue", "type" ("epic" | "feature" | "story" | "task" | "bug"), "epic", "step" (1–6), "reason"}`. Reason words: `unsorted` and `urgency-recheck` (the sort step), `scope-change`, `stale-record`, `unblocked`, `spec-merged` (a story in flight, see "Stories in implementation or in flight"), `new-spec`, `not-refined`, `ready`, and `dependency-of-waiting #<n>` for a refinement chosen through the dependency exception (see "Ready buffer").
- `skipped`: one `{"issue", "reason"}` per issue that could not be chosen for a reason below, sorted by issue number. An issue that could be chosen but loses to an earlier one is not listed.
- `notes`: `files-affected-missing #<n>` for each story whose `## Files affected` section is missing when the overlap check runs.
- `counts`: `{"ready", "waiting", "in_implementation"}`; `null` when the result is `unreadable`.
- `limits`: the three values used, or `null` when they are invalid.

Stderr: `[SCHEDULER] <sort|refine|implement> #<n> step=<k> reason=<word>` or `[SCHEDULER] idle` (or `[SCHEDULER] unreadable: <error>`), then one `[SCHEDULER] skip #<n> <reason>` line per skipped issue and one `[SCHEDULER] note <note>` line per note. Tokens are masked.

## Steps

The rule chooses the sort step and steps 2 to 6 of #460 → "Order of actions in a run". Work in flight (merge, fix and conflict rounds, review) stays with the dispatcher and runs first; the sort step comes after it and before step 2 (issue #999), and reports `step` 1. The lowest step with a candidate wins.

| Step | Candidates, in this order | `reason` |
|---|---|---|
| sort (`step` 1), after work in flight and before step 2 | each unsorted catch-all issue (see "Catch-all issues"), lowest issue number first; `kind` is `sort` | `unsorted` |
| sort (`step` 1), after the unsorted issues | each waiting catch-all issue whose facts carry `urgency_recheck` (see "Catch-all issues"), lowest issue number first; `kind` is `sort` | `urgency-recheck` |
| 2 — re-refinement and resume | a stale Epic (record `stale` or `invalid`); stale Features; stale stories in `--in-implementation` or `--in-flight`; any Epic, Feature or story resumed after `/unblock`, also a story in `--in-implementation` or `--in-flight`; a story in either list whose refinement after the `/unblock` waited for a spec that has merged since | `scope-change`, `stale-record`, `unblocked`, `spec-merged` |
| 3 — Epic refinement after a new spec | an Epic with spec `merged` and record `missing` | `new-spec` |
| 4 — Feature refinement | a Feature that is not refined and not stale, only when the ready buffer is open and no story is left to refine (see "Just-in-time Feature breakdown"); a Feature that holds an unrefined hard dependency of a waiting story also when the buffer is full or a story is left (see "Ready buffer") | `not-refined`, `dependency-of-waiting #<n>` |
| 5 — implementation start | a story whose facts say `ready`, in neither `--in-implementation` nor `--in-flight` | `ready` |
| 6 — story refinement for the ready buffer | stale stories, then stories never refined; with a full buffer only the unrefined hard dependencies of waiting stories (see "Ready buffer") | `stale-record`, `not-refined`, `dependency-of-waiting #<n>` |

Rules that hold before a step:

- **Just-in-time Feature breakdown.** A Feature that is not refined and not stale is a step-4 candidate only when the step-6 buffer condition holds (`ready < READY_BUFFER_MIN` and `ready + waiting < READY_BUFFER_MAX`) and no story is left to refine. A story is left to refine when it is an open Story, Task or Bug whose `Feature group:` Feature is refined and not stale, whose Epic has a merged spec and a `current` record, that is not refined (never refined, or stale), is in neither `--in-implementation` nor `--in-flight`, and whose refine gate is neither `open-decision-blocker` nor `last-refinement-failed` (a story resumed after `/unblock` counts as left). A story whose facts are unreadable counts as left unless its Epic is known to have no merged spec or no `current` record. The count runs across all Epics. A Feature held back is skipped with `buffer-full` (checked first) or `stories-left-to-refine #<n>` (`<n>` the lowest such story); the next run breaks it down once none is left. Steps 2 and 3 are not held back. A Feature that holds an unrefined hard dependency of a waiting story is not held back either (`dependency-of-waiting #<n>`, see "Ready buffer").
- **No merged spec.** Under an Epic with spec `missing` or `ambiguous` nothing is refined, not the Epic, its Features or its stories. `skipped` lists the Epic once as `no-merged-spec: <facts reason>`, which names `specs/<epic>-*/spec.md`. A ready story there can still be implemented.
- **Epic first.** While an Epic's record is not `current`, its Features and stories are not refined (`epic-not-refined`).
- **Feature first.** A story is refined only when its `Feature group:` Feature is refined and not stale (`feature-not-refined #<feature>`); a story with no `Feature group:` is not refined (`no-feature`).
- **Catch-all issues.** An open Story, Task or Bug under the catch-all Feature (`src/headless_pr_workflow/catch_all.py`) whose facts say `unsorted` (no `### Catch-all sort` entry under `## Decisions`, the entry the `catch_all_sort` check of `scripts/refine-check` reads, and no `Type: decision` Blocked Declaration, [dispatcher-facts.md](dispatcher-facts.md)) gets the sort step: `kind` `sort`, reason `unsorted`, lowest issue number first, ahead of every step 2–6 candidate, and the dispatcher runs one `/catch-all-sort <n>` session for it (issue #999). The ready buffer (`buffer-full`), the WIP limit (`wip-limit`), the Epic and Feature order, `epic-not-refined`, `feature-not-refined` and the issue's `executor:` label do not hold it. Only unreadable facts (`unreadable: <step>`), `--exclude` (`excluded`) and an open `dependency`, `external`, `resource` or `conflict` Blocked Declaration on the issue (`sort-held: open blocker`, released by the PO's `/unblock`) hold it. An unsorted issue is never a step-6 candidate, also while it is held. A sorted catch-all issue (a sort entry — Moved, Maintenance, Decided by a merged spec or Decision, [REFINEMENT-PIPELINE](../REFINEMENT-PIPELINE.md) → Catch-all sort — or a decision blocker) is refined at step 6 by `/refine-story`, `/refine-bug` or `/refine-task` like any story, before any Feature breakdown: until it is refined it holds a breakdown back (`stories-left-to-refine #<n>`). `codex_queue` never returns `sort`; the Actions scheduler sorts an `executor:codex` issue too.
- **Urgency re-check** (issue #1173). A catch-all issue whose open sort blocker waits for the weekly list (`Delivery: weekly list`) and whose facts carry `urgency_recheck` (a trusted comment newer than the blocker and its latest urgency record, [dispatcher-facts.md](dispatcher-facts.md)) gets the sort step again: `kind` `sort`, `step` 1, reason `urgency-recheck`, after the unsorted issues and lowest issue number first, ahead of every step 2–6 candidate; the dispatcher runs one `/catch-all-sort <n>` session, which writes one `## Placement escalation` or `Urgency check: routine` comment (`.claude/commands/catch-all-sort.md` → Urgency re-check). It is held by the holds of an unsorted issue (`unreadable: <step>`, `excluded`, `sort-held: open blocker`) and by nothing else: not the ready buffer, the WIP limit or `open-decision-blocker`. A waiting issue with `urgency_recheck` `null` is never a sort candidate; `open-decision-blocker` stays its refine gate.
- **A moved issue waits under its Feature** (issue #1023). A story that a sort moved after its refinement has the facts reason `sorted-after-refinement` and is not refined and not ready ([dispatcher-facts.md](dispatcher-facts.md)), so it is never a step-5 start candidate. While its new Feature is not refined, or is stale, it is skipped with `feature-not-refined #<feature>`; once the Feature is refined and not stale, it is a step-6 `refine` candidate with reason `not-refined`. The scheduler adds no step for it.
- **Decision blocker.** An issue with an open decision blocker is not refined (`open-decision-blocker`). This holds for a catch-all sort blocker in either `Delivery:` form (issue #1172): a recorded question awaiting the weekly placement list (`Delivery: weekly list`), or one announced at once (`Delivery: immediate — …`), counts as sorted (not `unsorted`), gets no `sort` step and is not refined until it is lifted; the weekly one queues no `decision_blocker` event, because the list delivers it. An issue whose blocker the PO answered with `/unblock`, and whose latest refine Session Summary is older than `unblocked_at`, is resumed at step 2, also when the buffer is full, also when it is in `--in-implementation` or `--in-flight`, and also when the answered blocker is a review-finding waiver blocker.
- **Each refinement is started once.** An issue whose latest refine Session Summary is later than its Epic's `spec.committed_at` and later than any `unblocked_at`, and does not report `pass`, is not refined again (`last-refinement-failed`) until a new spec commit, an `/unblock`, or the merge of the spec its summary waits for (issue #872). That spec is `refinement.waits_for_spec` of the facts: the Epic after `/spec` or the spec PR named in the summary's `Next action:` line, whichever Epic owns it; its `merged_at` later than the summary lifts the gate. A spec or PR that has not merged since, a summary that names no spec, and a spec or PR that cannot be read leave the gate as it is. A refinement that runs and fails again writes a newer summary, so the gate holds again until the next such merge or `/unblock`. For an issue under the catch-all Feature (`CATCH_ALL_FEATURE`) whose waited-for spec has merged, the lift waits for the home Epic (issue #1010): while the waited-for spec's Epic (`waits_for_spec.spec_epic`, never the catch-all Epic) is absent from the facts or its record is not `current`, the issue is skipped with `home-epic-not-refined #<epic>`, also when it is in flight, and does not count as left to refine; once the record is `current` the resume of the answered home blocker runs (`.claude/commands/catch-all-sort.md` → Resume of an answered home blocker). The hold does not apply outside the catch-all Feature, nor while the waited-for spec has not merged (that stays `last-refinement-failed`); it reads facts only and starts no session.
- **Stories in implementation or in flight.** A story in `--in-implementation` or `--in-flight` is refined only at step 2: when it is stale (`stale-record`), or when `refine_after_unblock_gate` (issue #824) finds it due a refinement after the PO's `/unblock`. That function reads only the facts entry (`refined`, `reasons`, `decision_blocker.state`) and compares no times: an entry that is not refined, whose decision blocker is `unblocked` and whose reasons carry `summary-before-unblock` is refined with `unblocked`; one whose reasons carry `no-passing-summary` instead (the refinement after the `/unblock` did not pass) is skipped with `last-refinement-failed` until the spec its summary waits for merges, in any Epic, and is then refined with `spec-merged`. An entry that `facts read` counts as refined although an `/unblock` follows its last refinement (spec #519's exemption) is not chosen. Until a refinement after the `/unblock` passes, the resume pass starts no fix round, conflict round, `/review` or `/merge` for it (`refine-after-unblock`, [DISPATCHER-REVIEW-LOOP](../DISPATCHER-REVIEW-LOOP.md) → Stale spec record). Any other state of such a story is work in flight for step 1. It is never an implementation candidate.

## Order within a step

1. The Epic's `prio:` label: `P0` before `P1` before `P2`, no label last.
2. The earlier spec merge (`spec.committed_at`); an Epic with no merged spec comes after every Epic with one.
3. The issue's own `prio:` label, the same way.
4. The Feature's criterion prefix (`F1` before `F2` before `F10`); a story uses its Feature's prefix; none last.
5. The lower issue number.

## Ready buffer

`counts.ready` is the stories (Story, Task, Bug, across all Epics) that are ready and in neither `--in-implementation` nor `--in-flight`; `counts.waiting` is those refined but not ready and in neither list. Step 6 runs only when `ready < READY_BUFFER_MIN` and `ready + waiting < READY_BUFFER_MAX`; otherwise each step-6 candidate is skipped with `buffer-full`.

Waiting stories count toward the buffer, but only the unrefined hard dependencies of waiting stories can take it above `READY_BUFFER_MAX` (issue #703, spec #306 → E4). A waiting story's `dependencies` items with state `open` that are an open Story, Task or Bug are not skipped with `buffer-full`: such a dependency is a step-6 candidate with its usual group and sort key and the reason `dependency-of-waiting #<n>`, where `<n>` is the lowest waiting story that names it. When its Feature is not refined and not stale, that Feature is a step-4 candidate even when the buffer is full or a story is left to refine, with the same reason; the dependency itself stays `feature-not-refined #<feature>` until a later run. A refined dependency that waits is itself a waiting story, so the rule repeats through it. Every other gate stays (`no-merged-spec`, `epic-not-refined`, `open-decision-blocker`, `last-refinement-failed`, `unreadable:`, `codex-assigned`, `excluded`, the in-flight rules). Hard dependencies on a Feature or an Epic are not refined by the exception. With an open buffer such a dependency keeps its usual reason. `counts` does not change.

## WIP limit and file overlap

A story starts only while the stories in `--in-implementation` are fewer than `WIP_LIMIT_IMPLEMENTATION` (the stories in `--in-flight` do not count) (otherwise each candidate is skipped with `wip-limit`), and only when none of its `files_affected` is in the `files_affected` of a story in implementation (otherwise `file-overlap #<n> <path>`, and the next candidate is tried). A missing `## Files affected` section on either side means no overlap check for that pair, as in the dispatcher's WIP pre-flight today, and adds the note `files-affected-missing #<n>`.

## Skip reasons

| Reason | Meaning |
|---|---|
| `no-merged-spec: <facts reason>` | the Epic has no merged spec, so nothing under it is refined |
| `epic-not-refined` | the issue's Epic record is not `current` |
| `feature-not-refined #<n>` | the story's Feature is not refined, or is stale, or is not an open Feature |
| `no-feature` | the story has no `Feature group:`; the poll also posts one note on the issue, once per issue, marker `action=no-feature-note` (see [DISPATCHER-CONFIG.md](../DISPATCHER-CONFIG.md#scheduler-new-work-from-github-facts)) |
| `open-decision-blocker` | the issue waits for the PO's answer |
| `last-refinement-failed` | the latest refinement after the newest spec commit, any `/unblock` and the merge of the spec its summary waits for (`waits_for_spec`) did not pass |
| `home-epic-not-refined #<n>` | the catch-all issue's waited-for spec of Epic `#<n>` has merged, but `#<n>` is not in the facts or its record is not `current` (issue #1010) |
| `buffer-full` | the ready buffer does not allow story refinement or a Feature breakdown, and the issue is not, or does not hold, an unrefined hard dependency of a waiting story (chosen with `dependency-of-waiting #<n>`, see "Ready buffer") |
| `stories-left-to-refine #<n>` | the Feature is not broken down while story `#<n>` (the lowest) is left to refine |
| `sort-held: open blocker` | the unsorted catch-all issue has an open Blocked Declaration of a type other than `decision`; the PO's `/unblock` releases it |
| `wip-limit` | `WIP_LIMIT_IMPLEMENTATION` stories are in implementation |
| `file-overlap #<n> <path>` | the story shares `<path>` with story `#<n>` in implementation |
| `unreadable: <facts reason>` | the facts could not read the issue (an Epic whose comments failed shows `unreadable: comments`) |
