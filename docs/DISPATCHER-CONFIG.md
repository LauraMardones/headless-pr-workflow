# Dispatcher Configuration Reference

This document covers all configurable variables for the headless PR workflow dispatcher.

Two sections moved to their own files, each with its heading unchanged:

- [Codex review loop hand-off and resume](DISPATCHER-REVIEW-LOOP.md#codex-review-loop-hand-off-and-resume) — `docs/DISPATCHER-REVIEW-LOOP.md`
- [Local Codex worker](DISPATCHER-CODEX-WORKER.md#local-codex-worker) — `docs/DISPATCHER-CODEX-WORKER.md`

---

## Usage limit

The PO caps how many autonomous sessions the dispatcher starts per UTC day with one repository variable (issue #320, ADR-012). It replaces the four daily token caps (`BUDGET_DAILY_*`), the token estimates per story size and the `budget_cap_reached` notification.

| Variable | Valid values | Suggested first value |
|---|---|---|
| `USAGE_LIMIT_SESSIONS_PER_DAY` | A whole number of zero or more, in decimal digits only (`08` is eight). `0` means no session starts. | `10` |

**Change it** under **Settings → Secrets and variables → Actions → Variables** (`https://github.com/<owner>/<repo>/settings/variables/actions`). No code change is needed; the new value applies on the next poll that finds work.

**What counts.** Every model session the dispatcher starts counts once, when it starts: `/implement` (including a fix round), `/review` of a Codex-implemented story, and refinement sessions that use the same start function. `/merge` and `/cleanup` are script-only phases (issue #264): they start no model session, so they neither count nor can be stopped by the limit. One full cycle of a Codex-implemented story therefore uses 2 sessions (`/implement` and `/review`), and a Claude-implemented story uses 1 per `/implement` or fix round; size the limit with that in mind. A session that fails, times out or is stopped by a provider limit still counts, so a loop of failing restarts reaches the limit; the [failure stop](#failure-stop) ends such a loop sooner. The allowance probe (#317) does not count, and a start refused by the reserve does not count. Codex Cloud review (ADR-006) is not started by the dispatcher and does not count.

**Where.** `invoke_executor_command()` in `scripts/dispatcher-invoke.sh` checks the limit first and the allowance second, so no probe turn is spent when the limit already stops the session. `scripts/dispatcher-usage-limit.sh` holds the count (`check`, `record`, `status`, `notify-due`, `mark-notified`).

**UTC-day reset.** `.dispatcher-usage/sessions` holds `YYYY-MM-DD:<count>`; a file dated another day reads as 0, and the cache key `session-state-YYYY-MM-DD-<run id>` changes each UTC day. The entry also holds the allowance hold. A lost or evicted cache entry reads as a count of 0, so the limit can be exceeded after a cache loss. The workflow's "Save session state cache" step runs with `always()`, so a failed invoke step is still counted. Caches are scoped by ref, so only scheduled runs and manual runs on the default branch start sessions: a manual `workflow_dispatch` on any other ref runs `dispatcher-invoke.sh` with `--dry-run`, so it neither starts nor counts a session that the scheduled runs could not see.

**Log lines.**

```
[USAGE LIMIT] 3 of 10 sessions today — start
[USAGE LIMIT SKIP] #<N>: /<step> not started; 10 of 10 sessions today
[USAGE LIMIT ERROR] USAGE_LIMIT_SESSIONS_PER_DAY is not set or is not a whole number of zero or more (value: "<value>") — starting nothing
```

**When the limit stops a session** the story is left where a refusal by the reserve leaves it, the run exits `0` and starts no other session (it does not go on to the next story): before `/implement` nothing is written and the scheduler may choose the story again on a later run; before a fix round nothing is written either, unless the session pushed a new head: then the head is handed off at the pause ([Pause at a provider usage limit](#pause-at-a-provider-usage-limit)); before `/review` one comment starting `## Usage limit` names the step, `N of M sessions today` and the reset time (00:00 UTC), and is not posted again while it is the story's newest comment for that step. A later poll tries `/review` again once the usage limit and the allowance check allow it.

**Notification.** The first stop of a UTC day sets the invoke step output `usage_limit_reached=true`. The workflow step "Notify usage limit reached" runs in the same run, sends one `usage_limit_reached` Slack message (`sessions_today`, `limit`, `settings_url`: the count, the limit and a link to the variables page) and only then writes the day's marker. If the send fails, no marker is written and the next run tries again; a second stop on the same day after a successful send sends nothing. A full retry with a durable record is #295.

**Invalid value.** A missing, empty or invalid value (`abc`, `-1`, `7.5`, `10 `, `1e3`) starts no session. The run log has the `[USAGE LIMIT ERROR]` line, the job fails and no `dispatcher_error` Slack message is sent. Before `/implement` nothing is written; before `/review` the story gets a `## Usage limit` comment.

`--dry-run` neither counts nor notifies and logs `[DRY RUN] Would check usage limit before /<step>`.

---

## Failure stop

After a set number of failed sessions the dispatcher starts no new session and tells the PO once (issue #503, Epic #160 spec → E8). It starts again only after a PO action, also when its runner cache is lost. The usage limit above counts healthy sessions too; the failure stop counts only failed ones.

| Variable | Valid values | Suggested first value |
|---|---|---|
| `FAILED_SESSIONS_STOP_THRESHOLD` | A whole number of one or more, in decimal digits only. No default in code. | `3` |

**Change it** under **Settings → Secrets and variables → Actions → Variables**. The value is read on every run; no code change is needed. A missing, empty or invalid value (`abc`, `0`, `-1`, `2.5`, `3 `) starts no session. The run log has a `[FAILURE STOP ERROR]` line, the job fails and no `dispatcher_error` Slack message is sent.

**What counts as a failed session.** A model session the dispatcher started (`/implement` including a fix round, `/review`, `/refine`) that ends as a session error: a non-zero exit, no `result`, a `result` that is not a success, the wall-clock bound, a 401, or an `/implement` that exited `0` with no open linked PR and neither a blocker of its own nor a hand-off outcome (F1.3).

**What does not count.** A provider usage-limit stop, a session that ends in a decision or other blocker it declared itself (F1.1, F1.2; with no PR, and since #1052 also on a draft PR with no conflict and no turn-budget hand-off when the blocker is the session's open `Type: decision` declaration by `/implement <n>`, the outcome `draft_own_decision`, which posts no blocker and records no failed-session marker), a refused start (usage limit, allowance or reserve), `/merge` and `/cleanup` (script-only phases, no model session), and a session that succeeded.

**The window.** The stop trips when the threshold is reached within a rolling 24 hours. The failures need not follow each other. The window is a constant (`WINDOW_HOURS` in `src/headless_pr_workflow/dispatcher/failure_stop.py`), not a setting.

**The record.** Each failed session adds one hidden marker, `action=session-failed` with the issue, the step and the run URL, to the failure blocker comment the dispatcher posts on the story. The failure that reaches the threshold also adds `action=failure-stop`, and the issue gets the label `dispatcher:failure-stop` (see **The label** below). Both markers are read from comments of the dispatcher's own account (`hpw dispatcher failure-stop`, [Markers](#markers--hpw-dispatcher-marker)); a marker pasted by another author counts for nothing. The runner cache plays no part, so removing `.dispatcher-usage` and `.dispatcher-state` neither lifts a stop nor resets the count. A comment list that cannot be read starts no session in that run (fail closed).

**The stop.** While a `failure-stop` marker has no later standalone `/unblock` line by the PO on the same issue, open or closed, `invoke_executor_command()` starts no session, before the usage limit and the allowance probe, so a stopped dispatcher spends neither. The run also stops before the resume pass and before the scheduler is asked for work, and exits `0`.

**Restart.** The PO fixes the cause, then posts a standalone `/unblock` line on the issue whose comment carries the `failure-stop` marker. The next run starts sessions again, and failures before that `/unblock` do not count toward the next stop. The `/unblock` also resolves that story's own failure blocker; the other stories' failure blockers stay for the PO to clear one by one. A `/unblock` by anyone but the PO, or a line with other text, lifts nothing. Closing the issue does not end the stop: it holds until the PO's `/unblock`, however long ago the issue was closed (issues #1107, #1145). The `/unblock` keeps its effect after that issue closes, so the failures before it still do not count. A closed issue holds a stop only through its `failure-stop` marker: its own failures do not count.

**The label.** The label `dispatcher:failure-stop` finds the stop on an old closed issue. Each run lists the issues with the label, open or closed (one request), and reads their comments. The label is only an index: the marker and the PO's `/unblock` decide, so a label added by hand holds nothing. The dispatcher adds the label when it records the stop, and each check adds it to an issue whose stop holds without it. A check removes it 24 hours after the `/unblock` that lifted the stop, or when the issue has no `failure-stop` marker of the dispatcher's own account. Do not remove it by hand from a closed issue: that can end the stop. As a safety net for a label that is not written yet, each run also reads the issues closed in the last 7 days (`STOP_HOLD_DAYS`, one request); older closed issues without the label are not read. A failed label write or removal changes no decision: the log line names it and the next check tries again. If the label list, the closed-issue list or a comment list cannot be read, no session starts in that run (fail closed).

**Slack.** When the stop is recorded the dispatcher queues one `failure_stop` event (`threshold`, `window_hours`, `sessions` with story, step and run link, `settings_url`, `restart`) through `scripts/dispatcher-notify-retry.sh` (#295), so a failed delivery is tried again. A later run that finds the stop holding sends nothing.

**Log lines.**

```
[FAILURE STOP] clear: 1 of 3 failed sessions in the last 24 hours
[FAILURE STOP] recorded the failed /<step> for #<N>: 2 of 3 in the last 24 hours
[FAILURE STOP] stop recorded on #<N>: no new session starts until the PO posts a standalone /unblock line there
[FAILURE STOP] holds: 3 failed sessions reached the threshold 3 within 24 hours; no session starts. The PO restarts the dispatcher with a standalone /unblock line on #<N> (<url>)
[FAILURE STOP ERROR] FAILED_SESSIONS_STOP_THRESHOLD is not a whole number of one or more — starting nothing
[FAILURE STOP ERROR] the failure markers could not be read (<cause>) — starting nothing
```

`--dry-run` records, counts and sends nothing and logs `[DRY RUN] Would check failure stop before /<step>`.

---

## Merge hold

The PO holds the dispatcher's merges with a label, for example so that `main` stays unchanged from the technical check of
`/verify-closure` to the closure (Feature #1202, issue #1225). Only merges wait; reviews, fix rounds, cleanup of an
already merged story, refinement and new stories go on.

- **Set and remove.** Add the label `merge-hold` to any issue to set the hold; remove it to lift the hold. The
  recommended issue is the Feature or Epic being closed. The label is created once in the repository settings
  (Issues → Labels) if it does not exist yet; no command or script creates or writes it.
- **Reminder.** A hold that has been on for 4 hours while the merge step holds a ready PR sends the PO one `merge_hold_reminder` Slack message ([Slack Notifications](#slack-notifications), issue #1226); the hold stays on, and the reminder never writes the label.
- **How long it lasts.** The hold stays on while any issue of the repository, open or closed, carries the label.
  Closing the Feature or Epic does not end it, and the hold never ends by itself: the PO removes the label.
- **Where it shows.** On the issue as the label, and through GitHub's label filter (`label:merge-hold`, open and
  closed issues). In the run log, each held PR gets one line at each merge pass:
  `[MERGE HOLD] PR #<pr> held by #<issue> since <time>`. With several holding issues, the line names the one whose
  label has been on longest. When the labelled issues cannot be read, the line is
  `[MERGE HOLD] PR #<pr> held: the hold could not be read`; an unknown time is shown as `unknown`.
- **What it holds.** Only the dispatcher's merges: `scripts/dispatcher-merge.sh` reads the hold live, after the merge
  gate passes and right before `hpw merge-pr --execute` (`hpw dispatcher merge-step hold`, rule `merge_hold` in
  [DISPATCHER-DECISIONS.md](DISPATCHER-DECISIONS.md)). It exits 4 for a hold, or when the hold cannot be read, and
  merges, posts and marks nothing. The PO's own `/merge` is not held.
- **What happens to a held PR.** It gets no merge, no merge confirmation, no blocker, no failure count and no
  merge-attempt marker. It stays in the merge step and is tried again at each later merge pass. After the label is
  removed, the next merge pass merges it and settles its confirmation with no further PO action.
- **The board.** The board shows no new status (ADR-010): a held PR keeps the status it had.

## Short lane

While an `/implement` session runs, a short lane of the same run merges and cleans up PRs that are ready
(issue #1221, Feature #1201). It starts no model session. The rule is `short_lane.py`, reached as
`hpw dispatcher short-lane enabled|rows|line|run|stop`.

### Order of actions in a run

1. Before an `/implement` session starts (a first run, a fix round or a conflict round), `scripts/dispatcher-invoke.sh`
   starts `scripts/dispatcher-short-lane.sh` of the run's start copy in the background. The merge step and the
   resume pass before the session run as before.
2. While the session runs, the lane runs a pass every `SHORT_LANE_INTERVAL_SECONDS` (default 180). The first pass
   comes one interval after the start. A pass is `dispatcher-invoke.sh --repo <owner/repo> --short-lane-pass` of the
   start copy. It reads the work in flight, then runs only the plan's merge rows (`resume_in_merge_story`) and then
   its finish rows (`resume_finish_story`), in the plan's order. It uses the same scripts and rules as the resume
   pass (`scripts/dispatcher-merge.sh`, `scripts/dispatcher-cleanup.sh`, the merge gate with its fresh refresh). It
   runs no fix round, hand-off, review or conflict round.
3. When the session returns, the invoke script writes the lane's stop file. A pass already running finishes the merge
   or cleanup it has begun; no new pass starts. The invoke script waits for the lane to exit, at most
   `SHORT_LANE_STOP_SECONDS` (default 900), and only then goes on (hand-off, next story). After the bound it logs
   `[SHORT LANE] the lane is still running after <n>s; ...` and goes on. The next run's resume pass finds what is
   left, as after a cancelled run. The lane never outlives the job.

A merge the lane made or began is not merged again. The next pass and the resume pass after the session both read
the PR's merge-attempt marker at its head (`marker_holds`) and the merged PR. The lane and the resume pass never run
at the same time.

### Gates

- **Read live before each merge.** Before every pass, and again before each of its rows, the lane reads
  `DISPATCHER_SHORT_LANE` and `DISPATCHER_ENABLED` from GitHub
  (`gh api repos/<owner>/<repo>/actions/variables/<name>`), then the failure stop (`failure_stop.check`). The
  answer's `reason` is one of:
  - `on`: the lane runs the row;
  - `variable-false`: `DISPATCHER_SHORT_LANE` is `false`. No pass runs and the lane ends;
  - `variable-unreadable`: a variable could not be read. The lane merges nothing in that pass (fail closed);
  - `paused`: `DISPATCHER_ENABLED` is not `true`, the pause switch. A missing variable also pauses;
  - `failure-stop`: the failure stop holds, or its markers cannot be read.
- **On by default.** A missing `DISPATCHER_SHORT_LANE` means on. The PO switches the lane off by setting the
  repository variable `DISPATCHER_SHORT_LANE` to `false`. No file of the workspace can switch it on or off.
- **Token.** The lane reads the two variables with the App's installation token, which needs the repository
  permission **Variables: Read-only** (see "GitHub App — the account of the automation"); Actions: read does not
  cover it. Without that grant GitHub answers 403 and every pass is `variable-unreadable`, so the lane merges
  nothing (confirmed on 2027-01-02: the installation answered `Resource not accessible by integration`).
- **Start checks are unchanged.** The file-overlap, dependency, story-limit, reserve and daily-limit checks still
  refuse a story or session start in the run. The lane starts no story and no session, records no session start and
  does not count toward the daily limit.
- **Start copy.** The lane runs only files of the run's start copy (`DISPATCH_HPW_PIN_DIR`). A script of the
  workspace that the session changes is not run by the lane (lesson `guard-settings-need-a-trusted-base.md`).
- **Log.** Each line the lane adds to the run log starts with `[SHORT LANE]`. A line that concerns one PR names it:
  `[SHORT LANE] PR #<n>: <what it did or why it waited>`. The implementation session's lines are unchanged. The
  lane also writes its lines to `$RUNNER_TEMP/short-lane/<run id>.log`. The workflow step "Upload the short lane
  log" (`if: always()`) keeps that folder with the run as the artifact `short-lane-log`.
- **Settings.** `SHORT_LANE_INTERVAL_SECONDS` and `SHORT_LANE_STOP_SECONDS` come from the workflow's environment
  (repository variables of the same name; empty means the default), never from the workspace.

## WIP and queue limits

The PO sets every WIP and queue limit in repository variables (issue #358). No script holds a number or a default for them, so the dispatcher, the flow review and the docs cannot disagree.

| Variable | Valid values | Suggested value | Read by |
|---|---|---|---|
| `WIP_LIMIT_IMPLEMENTATION` | A whole number of one or more, in decimal digits only. The most stories with work in implementation (a fix round due or a draft PR a session is about to continue) at the same time. | `2` | the [scheduler](#scheduler-new-work-from-github-facts), `scripts/dispatcher-invoke.sh` (Step 5), `scripts/flow-review.sh` (violation, red and yellow status, `WIP count: N/<limit>`) |
| `READY_BUFFER_MIN` | A whole number of zero or more. The fewest ready stories the scheduler keeps. | `3` | the shared check; the [scheduler](#scheduler-new-work-from-github-facts) uses it for the ready buffer |
| `READY_BUFFER_MAX` | A whole number, `READY_BUFFER_MIN` or more. The most ready and waiting stories the scheduler keeps. Waiting stories count; only the unrefined hard dependencies of waiting stories can take the buffer above it (`dependency-of-waiting #<n>`). | `5` | the shared check; the [scheduler](#scheduler-new-work-from-github-facts) uses it for the ready buffer |

**Change them** under **Settings → Secrets and variables → Actions → Variables** (`https://github.com/<owner>/<repo>/settings/variables/actions`). No code change is needed; the new value applies on the next run. The workflow passes all three to the "Run dispatcher poll" step (the poll runs the scheduler and `flow-review.sh`) and the "Run dispatcher invoke" step (it runs the scheduler again).

**Board column limits are only visual.** A limit set on a column of the project board is read by nothing. The PO sets it by hand to match the variable.

**The shared check.** `load_limits` in `src/headless_pr_workflow/dispatcher/scheduler.py` is the one check of all three variables (issue #557). `scripts/lib/limits.sh` (`read_limits`) only runs it through `hpw dispatcher admission limits` and reads the result; `dispatcher-invoke.sh` and `flow-review.sh` source it, so a missing or invalid buffer value is found on the first run. The scheduler calls `load_limits` directly and reports `unreadable` for a bad value. Any script that reads a limit uses it instead of its own check.

**Log lines.**

```
Active WIP count: 2 (limit: 3)
FAIL: WIP limit reached (3 >= 3)
WIP count: 2/3
[LIMITS ERROR] <VARIABLE> is not set or is empty — starting nothing
[LIMITS ERROR] <VARIABLE> is not a whole number (value: "<value>") — starting nothing
[LIMITS ERROR] WIP_LIMIT_IMPLEMENTATION must be 1 or more (value: "<value>") — starting nothing
[LIMITS ERROR] READY_BUFFER_MIN (<min>) is greater than READY_BUFFER_MAX (<max>) — starting nothing
```

**Unset or invalid value.** There is no fallback to `2`, `3` or `5`. When any of the three is unset, empty or invalid (`abc`, `0` for the WIP limit, `-1`, `2.5`, or a minimum above the maximum), `dispatcher-invoke.sh` starts nothing before it reads the board: no board status is written, no blocker comment is posted and no `dispatcher_error` Slack message is sent; the job fails with the `[LIMITS ERROR]` line, like `[USAGE LIMIT ERROR]`. `flow-review.sh` prints the error to stderr, exits `2` and prints no report or status. `dispatcher-poll.sh` does not hide it: it exits `2`. The dispatcher therefore stops until the PO sets all three variables.

**When the WIP limit is reached** the dispatcher posts a conflict blocker whose "Unblocked when" line names the configured limit (`Fewer than <limit> stories have work in implementation …`). The pre-flight of `scripts/dispatcher-invoke.sh` (Steps 5 and 6, WIP limit and file overlap) passes the facts to `hpw dispatcher admission start`, which applies `wip_reached` and `overlapping_paths` from `dispatcher/admission.py`, the functions `scheduler.choose_next` calls too (issue #557); it counts the same stories as the scheduler's `--in-implementation` list, read fresh from pull request facts right before `/implement`; it reads no board status (issue #478), so a story merged, finished or handed off earlier in the same run no longer counts.

---

## Scheduler: new work from GitHub facts

The dispatcher starts new work from the scheduler's decision, never from a board status (issue #474, ADR-010, Feature #460). Moving a card starts nothing, and the scheduler's choice gets its session whatever its board status. The decision rule is `hpw dispatcher scheduler next` (issue #473); `scripts/dispatcher-poll.sh` and `scripts/dispatcher-invoke.sh` only call it, through `scripts/lib/scheduler.sh`, and act on its result.

```
scripts/hpw dispatcher scheduler next --repo <owner/repo> --in-implementation <n>[,<n>...] --in-flight <n>[,<n>...] [--exclude <n>[,<n>...]] [--dry-run]
```

**Codex-assigned stories.** The Actions scheduler never chooses story refinement for an `executor:codex` story, task or bug (`codex-assigned`, a `[SCHEDULER] skip` line): the [local Codex worker](DISPATCHER-CODEX-WORKER.md#local-codex-worker) refines it. Feature and Epic refinement stay here. A story, task or bug with more than one `executor:` label, in any order, is chosen by neither the Actions scheduler nor the Codex worker (`conflicting-executor-labels <labels>`, a `[SCHEDULER] skip` line; issue #712): it needs exactly one.

**Codex proof record.** The live proof of the Codex worker on stories #627 and #840, and #920 for the wait and resume (issue #543) is recorded in [issue-543-codex-proof.md](issue-543-codex-proof.md).

**Order of actions in a run** (#460 → Decisions "Order of actions in a run"). One model session at a time:

1. work in flight, found from pull request facts (the resume pass: the merge step, fix rounds, pending hand-offs, the review step, conflict rounds; see [Work in flight from PR facts](DISPATCHER-REVIEW-LOOP.md#work-in-flight-from-pr-facts));
2. then one scheduler decision for new work. The scheduler orders the rest: first the sort of an unsorted catch-all issue (issue #999), then re-refinement of stale issues (Epic first), Epic refinement after a new spec merge, Feature refinement, the start of a ready story's implementation, and story refinement for the ready buffer.
3. after a finished story (its `/implement` session ended and the story was handed off to the review loop), the run starts again from 1: the resume pass, in the same order, then one fresh scheduler decision (issue #1216). A PR that became ready to merge during the story's session is merged and cleaned up before the next story starts. The rule is `repeat_pass` in `src/headless_pr_workflow/dispatcher/in_flight.py` (`hpw dispatcher in-flight repeat-pass --repo <owner/repo> --end finished|skip|failed [--dry-run true|false] [--scheduled true|false]`): in a scheduled run (`--repo` only, as the workflow's invoke step starts it, and every story it chains to) `continue_with_next_new_work` restarts the run with no `--issue` when it answers `repeat_pass: true`, and asks the scheduler itself, with `--resume-pass-done`, when the answer is `false` or cannot be read. After a story the run skips without a session (non-executable, or an executor with no subscription mechanism) the run asks the scheduler with no pass; a failed story, a stop at the usage limit and a story with no review path end the run as before; a dry run prints the `exec` it would run and runs no second pass, and a run started by hand with `--issue <n>` keeps the old order for that story and every story it chains to (a scheduled run exports `DISPATCH_RUN_SCHEDULED=true`, which the chained `exec` carries).

The restart keeps what the run carries: the stories it started or skipped are not started again (`DISPATCH_RUN_STARTED_ISSUES`, `--non-executable-issues`, the scheduler's `--exclude`), the wall-clock guard counts from the same `DISPATCH_JOB_START_TS`, and every gate of the repeated pass (the usage limit, the allowance reserve, the failure stop, the resume gate and the per-head markers of `/review`, fix rounds and `/merge`) is read again, as at the start of a run. The pause switch is the workflow guard in front of the invoke step; the restart is an `exec` inside that step.

**When it is asked.** The poll asks to decide whether the invoke step runs. The invoke step (`dispatcher-invoke.sh --repo <owner/repo>`, no `--issue`) asks again right before it starts new work, after the work in flight, so the decision uses fresh facts. After a finished `/implement` cycle (the hand-off to the Codex review loop) the run takes the work in flight again and then asks the scheduler (item 3 above); after a story the run skips as non-executable it asks the scheduler with no pass. Either way the next story comes from a new scheduler call, not from the board.

**Acting on the result.**

| Result | What the dispatcher does |
|---|---|
| `sort #N` | One `/catch-all-sort #N` session ([Catch-all sort sessions](#catch-all-sort-sessions)); the run ends after it, with no chained session. |
| `refine #N` | One refinement session for `#N` through the `--refine` path ([Refinement sessions](#refinement-sessions)); the run ends after it, with no chained session. |
| `implement #N` | `/implement #N` with the usual cycle; the dispatcher writes no board status ([Board status](#board-status--the-only-writer)). A story this run already started or skipped is not started again: the run exits `0`. |
| `idle` | No new-work session. The run log has `[SCHEDULER] idle`. Exit code unchanged. |
| `unreadable` | No new-work session. The run log has `[SCHEDULER] unreadable: <error>`. Work in flight in the same run still runs, and the next run (five minutes later, ADR-013) asks again. Exit code unchanged. An output the dispatcher cannot read counts as `unreadable`. |

**The rules** (in the scheduler, issue #473):

- **Ready buffer.** Story refinement starts only while fewer than `READY_BUFFER_MIN` stories are ready and fewer than `READY_BUFFER_MAX` are ready or refined and waiting; otherwise the story is skipped with `buffer-full`. Waiting stories count toward the buffer, but an unrefined hard dependency of a waiting story (an open Story, Task or Bug), and its Feature when that is not refined, is refined even when the buffer is full, with the reason `dependency-of-waiting #<n>` (`<n>` the lowest waiting story that names it; issue #703). Only those dependencies can take the buffer above `READY_BUFFER_MAX`; every other refine gate stays ([dispatcher-scheduler](commands/dispatcher-scheduler.md#ready-buffer)).
- **WIP limit.** No implementation starts while the `--in-implementation` list has `WIP_LIMIT_IMPLEMENTATION` or more stories (`wip-limit`).
- **File overlap.** A ready story whose `## Files affected` names a file of a listed story is skipped (`file-overlap #<n> <path>`).
- **No-spec rule.** Nothing under an Epic with no merged spec is refined. The run log carries the scheduler's `[SCHEDULER] skip #<epic> no-merged-spec: <reason>` line; no comment is posted.
- Every skipped issue gets one `[SCHEDULER] skip #<n> <reason>` line on stderr. The poll and the invoke step pass these lines to the run log unchanged.

**`--in-implementation` and `--in-flight`.** The dispatcher passes two lists, found from pull request facts with no board status read (issue #475; see [Work in flight from PR facts](DISPATCHER-REVIEW-LOOP.md#work-in-flight-from-pr-facts)). `--in-implementation` lists the stories with a fix round due on the current head and the stories the [continue step](DISPATCHER-REVIEW-LOOP.md#continuing-a-draft-pr) lists (a session is about to work on them): they count for the WIP limit and the file overlap. A draft PR with no session at work (parked behind an open blocker, inside the wait, or with a `pytest` check that is not green) is not in this list (issue #578); the board still shows it as `In implementation`. `--in-flight` lists every other story with an open linked PR, a draft PR with no session at work too, and every story with an open non-decision blocker without a later `/unblock`: the scheduler never starts them and refines them only when stale, but does not count them for the WIP limit or the file overlap. So a story in review or in the merge step is never started again, and it no longer holds a WIP slot.

**`--exclude`.** The invoke step lists the stories this run already started or skipped (for example an `executor:codex` story, which the dispatcher does not start). The scheduler never chooses them (`excluded`) and, unlike `--in-implementation`, does not count them for the WIP limit or file overlap, so the next ready story is reached instead of the same one being chosen again.

**No stale rollback (issue #478).** The dispatcher no longer rolls a quiet story back on the board, and it no longer moves a card after the PO's `/unblock` line. Both were board writes only: the scheduler and the resume pass decide from pull request facts and comments, so a story with no linked PR is ready again whatever its card says, and a story with an open PR stays in the scheduler's lists. The board writer shows each story's status from the same facts.

**Gates, unchanged for both kinds.** The pause switch (`DISPATCHER_ENABLED` not `true`: the workflow guard skips the poll and the invoke step, so the scheduler is not called and no session starts), the [usage limit](#usage-limit), the [allowance reserve](#subscription-allowance-and-reserve) and one session at a time (the workflow's `concurrency` group).

**Poll output.** The poll's JSON has `next_issue` (the issue of a `sort`, `refine` or `implement` action, or `null`), `next_action` (the scheduler's `action` object: `kind`, `issue`, `type`, `epic`, `step`, `reason`; or `null`) and `scheduler_result` (`sort`, `refine`, `implement`, `idle` or `unreadable`). It no longer has `ready_for_implementation` or `ready_for_refinement`. When the work-in-flight read of the open pull requests or open issues fails because the GitHub rate limit is used up, the poll prints one `[RATE LIMIT] <step>: GitHub API rate limit used up; resets <UTC time | unknown>; next: <what happens next>` line (built by `hpw dispatcher rate-limit report` from the failed read's error text, see [GitHub quota stop](#github-quota-stop); the reset comes from `GET /rate_limit`, which does not count against the limit; `unknown` when that read fails too) before `Error: could not read the work in flight.`, and exits `1` as before; a failed read that is not a rate limit prints no such line (issue #660). The workflow's invoke-step condition is unchanged in meaning: the step runs when `next_issue` is set or `resumable` is true.

**The `no-feature` note (issue #616, F2.11).** A story the scheduler skips with `no-feature` (no `Feature group:` line) is shown to the Tech Lead on the issue, not only in the `[SCHEDULER] skip` run-log line. The poll hands the scheduler's output to `hpw dispatcher no-feature-note --repo <owner/repo> [--scheduler-file <file>|-] [--dry-run] [--json]`, which posts one comment on each such issue through the verified comment write (Block 1). The comment has the heading `## Not scheduled: no Feature group`, names the reason and the fix (add `Feature group: #<n>` naming a Feature of the story's Epic), and ends with the marker `<!-- hpw:dispatcher action=no-feature-note -->`.

- **Once per issue.** The note is written only when no comment of the dispatcher's own account carries the marker (Block 2, `marker list`). The marker is never written twice, also after the Tech Lead sets `Feature group:` and later removes it. Other skip reasons get no note.
- **Pause switch.** The poll runs only behind the `DISPATCHER_ENABLED` guard, so with `DISPATCHER_ENABLED` not `true` no note is written.
- **No Slack event, no session.** The note sends no Slack message and starts no session.
- **Failures never change the scheduler's choice.** Exit `0`: every skipped `no-feature` story has its note (written, already there, or dry-run), also when there is none. Exit `1`: a write failed. Exit `3`: the comments (or the scheduler output) could not be read; an unreadable marker is never treated as absent, so nothing is written. The poll logs a non-zero exit and goes on; a later run tries again.
- **Output.** With `--json`, one `{"issue": <n>, "result": "written" | "already" | "dry-run" | "failed" | "unreadable"}` line per story; otherwise `[NO-FEATURE NOTE] #<n>: written | already there | dry-run | failed: <cause>`.

**The missing-placement comment (issue #699, Feature #856 F4).** A Story, Task or Bug with no `Parent epic:` or no `Feature group:` line gets one comment when it is opened, so the issue is found before a scheduler run, not after. `.github/workflows/issue-parent-note.yml` runs on the `issues` events `opened` and `labeled` (a `labeled` event only for the label `type:story`, `type:task` or `type:bug`), with no schedule wait and no debounce, so the comment follows the event within two minutes. It runs `hpw dispatcher missing-parent-note --repo <owner/repo> --issue <n> [--dry-run] [--json]`, which reads the issue's current state, labels and body from GitHub (not the event payload) and comments exactly when the issue is open, is a Story, Task or Bug by the one issue-type rule (`issue_type` in `dispatcher/admission.py`: exactly one `type:` label, or with no `type:` label the native GitHub issue type, read only then; an issue with more than one `type:` label gets no comment), and the facts reader's parsing (`missing_placement_lines`, `dispatcher/facts.py`) finds no `Parent epic: #<n>` line, no `Feature group: #<n>` line, or neither. An Epic, a Feature, an issue with neither a type label nor a native Story, Task or Bug type, a closed issue and an issue with both lines get no comment.

- **The comment.** The heading is `## Not scheduled: missing placement`. It names each missing line and the fix (add `Parent epic: #<n>` naming the issue's open Epic, add `Feature group: #<n>` naming a Feature of that Epic, or, for a finding outside every Epic's scope, file it with `hpw catch-all-issue create`, which writes both lines with `Found under:` and `Origin:`), says that the scheduler skips the issue until the line is there and that the comment changed nothing on the issue. It ends with the marker `<!-- hpw:dispatcher action=missing-parent-note -->`, written through the verified comment write (Block 1).
- **Once per issue, with the `no-feature` note.** An issue gets at most one comment of the two notes. The comment is not written when a comment of the dispatcher's own account carries its marker or the `no-feature` note's marker (`action=no-feature-note`), and the `no-feature` note is not written when the new marker is held (a race of a few seconds between the two may write both, accepted). Runs for the same issue are serialised by a concurrency group per issue number without cancel, so the `opened` and `labeled` events of one `gh issue create` write one comment. The group is set on the job behind its `if`, so only runs for a qualifying event join it; a run for another label (`prio:P1`, an `executor:` label) is skipped and never replaces a waiting check. A newer qualifying run may replace a waiting one, which loses nothing because each run reads the issue's current state from GitHub.
- **Pause switch and token.** The workflow runs the guard of `scripts/dispatcher-workflow-step.sh guard`: with `DISPATCHER_ENABLED` not `true` it writes nothing. It writes with the hpw-automation App's installation token, never `PROJECT_TOKEN`; an issue opened with `GITHUB_TOKEN` starts no `issues` event, so the `no-feature` note stays its only report.
- **Report only.** It edits no issue body, label or board status, sends no Slack message and starts no session.
- **Failures.** Exit `0`: no comment due, or the comment written, already there, or dry-run. Exit `1`: the write failed. Exit `3`: the issue, its native type or its comments could not be read; an unreadable marker is never treated as absent, so nothing is written. The workflow run fails and shows it; a later event for the issue tries again.
- **Output.** With `--json`, one object: `issue`, `result` (`written`, `already`, `skipped`, `dry-run`, `failed` or `unreadable`), `missing` (the lines found missing, empty when `skipped`), and on `skipped` a `reason` (`closed`, `not-a-story-type`, `lines-present`); otherwise `[MISSING-PARENT NOTE] #<n>: <result>`.

**Retired.** The `ready_for_refinement` Slack notification and its `notified-refinement` saved state are gone (#460 → Decisions "No stored state is needed"). A leftover `notified-refinement` file in the Actions cache does no harm: nothing reads it, and it expires with the cache.

## Decision rules

The rules that decide the dispatcher's next step, each with its implementations, the entry points that use it, its tests and any suspected disagreement between copies, are listed in [DISPATCHER-DECISIONS.md](DISPATCHER-DECISIONS.md#decision-rules) (issue #555). `src/headless_pr_workflow/dispatcher/rules.py` records the same rules as data. Every rule has one implementation: the duplicate-rule guard's allowlist is empty, and `tests/test_dispatcher_rule_guard.py` fails when a rule gets a second one (issue #713).

Before a rule moves under Feature #526, the regression matrix of every dispatcher flow and the shell-size ceiling hold today's behaviour and the size of the dispatcher's shell code: see [DISPATCHER-DECISIONS.md → Orchestration matrix and shell size](DISPATCHER-DECISIONS.md#orchestration-matrix-and-shell-size) (issue #680).

## Bash and Python in the dispatcher

Final split at the end of Feature #526 (issue #686, ADR-014). No documented workflow contract changes.

- **Python decides.** Each rule of [DISPATCHER-DECISIONS.md](DISPATCHER-DECISIONS.md#decision-rules) except the two session-start values has its one implementation under `src/headless_pr_workflow/dispatcher/` and is reached through `hpw dispatcher <block> <operation>`: facts, scheduler, admission, in-flight plan, merge gates and merge step, fix and conflict rounds, hand-off, markers, saved state and GitHub writes.
- **The board is read through the gateway.** The start-of-run board check is `hpw dispatcher board check --repo <owner/repo>` (`dispatcher/board.py`, issue #779). It reads the board through `list_board_items`, every page, and reports `read` (exit 0), `missing` (1) or `unreadable` (3); a board with more pages than the gateway's cap passes with a warning. Bash keeps no copy of the board and no GraphQL reader of its own.
- **Bash keeps the control flow.** `scripts/dispatcher-invoke.sh` and the other `scripts/dispatcher-*.sh` files keep the step order, session starts (`EXECUTOR_MODEL`, `AGENT_MAX_TURNS`, `AGENT_MAX_WALLCLOCK_SECONDS`), Slack calls, exit codes and `DISPATCH_HANDLED`. The decision functions that remain there are shims over `hpw`.
- **Size.** `dispatcher-invoke.sh` has 2,881 lines (target at most 2,895) and the counted shell set 6,081 (target below 6,976); no other counted file passes 502. `tests/test_dispatcher_shell_size.py` holds these counts as ceilings that only go down.

## Board status — the only writer

The board is a display. One command writes its Status field: `hpw dispatcher status sync` (issue #476, `src/headless_pr_workflow/dispatcher/board_sync.py`). It derives each board item's status from GitHub facts, writes the items that differ and refreshes each Epic's progress section. It is the only writer of board status (issue #478): the dispatcher scripts, the Codex review bookkeeping job and the commands write none, and `tests/test_single_board_writer.py` fails when another tracked file under `scripts/`, `src/`, `.github/` or `.claude/` holds a Status write. Its mutation is in `src/headless_pr_workflow/dispatcher/gateway.py`, the one allowed place.

**When it runs.** `.github/workflows/dispatcher.yml` has a separate `board-status` job with the step "Write the board status". `.github/workflows/board-status.yml` runs the same step on events. Both run `bash scripts/dispatcher-workflow-step.sh status-sync`, which runs `hpw dispatcher status sync --repo <owner/repo>`:

- once per dispatcher run, after the `dispatch` job, with `needs: dispatch` and `if: ${{ !cancelled() && needs.dispatch.outputs.enabled == 'true' }}`;
- on PR opened, reopened, converted to draft, ready for review, synchronize and closed (merged or not); PR review submitted or dismissed; completion of the `tests` workflow (the required pytest check); issue opened, closed or reopened; and issue or PR comment created. Label changes, body edits and project events start no write;
- only when `DISPATCHER_ENABLED` is `true` (the guard step); a paused dispatcher writes no status. The writer itself does not read `DISPATCHER_ENABLED`;
- also when the poll found no work, when the invoke step was skipped and when it failed, so a card moved by hand is corrected on the next run. The `dispatch` job passes the guard and scope outputs to the writer job; no poll or invoke success condition gates it;
- with `--dry-run` unless `STATE_WRITER=true`: a run off the default branch only reports what it would write, like the poll;
- with `GH_TOKEN` set to `PROJECT_TOKEN` and a 10-minute timeout;
- in `board-status.yml`, only after its `debounce` job (issue #653): the job waits `DEBOUNCE_SECONDS` (20) and asks the Actions API, with `GITHUB_TOKEN` and `actions: read`, never `PROJECT_TOKEN`, whether a newer `Board status` run will write (an `issues`, `issue_comment` or `workflow_run` run, or a `pull_request_target` or `pull_request_review` run whose base is the default branch). If one exists, the writer job is skipped and the run ends as a success; if none exists or the answer cannot be read, the writer job runs.

**Thread-only changes (PO option A, #573).** GitHub supports review thread resolved or unresolved as webhooks, not Actions workflow triggers. The next per-run write corrects these changes; the direct two-minute bound does not apply to thread-only changes. The [PO decision](https://github.com/LauraMardones/headless-pr-workflow/issues/573#issuecomment-6958141308) selects this fallback instead of a webhook bridge. A local fake-transport replay does not establish hosted event-to-board latency. AC 2 requires actual event, workflow queue/start and verified board-write timestamps for a real or recorded story on the hosted path being evaluated. This evidence is required before the implementation handoff; E6 closure also verifies the bound and does not replace implementation acceptance.

**Event latency and serialization.** The board follows each supported event within two minutes, including while a dispatcher session runs: the 20-second debounce wait, queue time and one whole-board sync. Both writer jobs share `board-status-${{ github.repository }}` with `cancel-in-progress: false`. The dispatcher run keeps `dispatcher-${{ github.repository }}`; the event workflow has no dispatcher group. GitHub runs one writer at a time, keeps one pending write and replaces an older pending write; every write reads all facts when it starts. A burst of events therefore ends with one writing run: each older run skips its writer job (a success, not a cancellation) because the newest run reads after every older event. Events start no session and leave the five-minute dispatcher trigger unchanged. A queue or sync exceeding two minutes is a decision blocker, not permission for a second writer.

**Event delivery and trusted code.** Dispatcher sessions use the App's installation token (issue #666), including git authentication; unlike the built-in `GITHUB_TOKEN`, an App token starts workflows, so their supported PR, review, issue and comment mutations can start workflows. The board writer jobs keep `PROJECT_TOKEN`, so their viewer login is the `PROJECT_TOKEN` account and a marker or comment of the App's login gives the same board status as one of that account. The event writer uses `pull_request_target` for PR changes (including conflicting PRs) and checks out the PR's base branch for PR and review events; it never executes PR head code with `PROJECT_TOKEN`. The scope step uses that base ref too, so reviews targeting the default branch write, and other bases only dry-run. Issue, comment and `workflow_run` events use the default branch. `workflow_run: workflows: [tests], types: [completed]` delivers Actions-created check completions; `check_run` and `check_suite` do not. These triggers require the workflow on the default branch where GitHub specifies it; see [GitHub's event reference](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows) and [token event delivery](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow). The event write step depends on the same guard output (`if: ${{ !cancelled() && steps.guard.outputs.enabled == 'true' }}`), so the pause switch applies to both workflows.

**Exit codes.** The step passes the command's exit code on: `0` (`synced` or `dry-run`) passes; `1` (`failed`), `2` (invalid arguments) and `3` (`unreadable`) fail the step and turn the run red, and the later `!cancelled()` steps still run. Any other code fails the step with `1`. The step prints the command's one JSON line (stdout) and its `[SYNC]` log lines (stderr) unchanged, and no token. When the read failed because the GitHub rate limit is used up, `unreadable` is preceded by one `[RATE LIMIT] <step>: GitHub API rate limit used up; resets <UTC time | unknown>; next: the first poll after the reset retries; no PO action needed` line (issues #660, #812; built by the function behind `hpw dispatcher rate-limit report`, see [GitHub quota stop](#github-quota-stop)); the exit codes are unchanged. A missing Status option is reported per item by the writer (`missing_option`); the dispatcher does not check the options at startup.

**Bookkeeping run after `In review` (issue #727).** When the writer runs as the state writer and its JSON reports at least one correction to `In review` with `result` `written`, the step then starts one `codex-review-bookkeeping.yml` run (`gh workflow run`, no `pr_number`, so it covers every open, non-draft PR), once per step run. Both writer jobs run this step, so both start it. A `--dry-run` step, a sync with no written `In review` correction and a failed start change nothing else: a failed start prints one `::warning::` line (no token) and the exit code stays the writer's mapped code; the schedule still backs the job up.

**Status options.** The board's Status field holds exactly these options, in this order: No spec, In specification, Not refined, Blocked, Refinement failed, Refined, Ready to implement, In implementation, In review, Mergeable, In progress, Done. `PROJECT_TOKEN` writes item values only; a board admin edits the options in the project settings.

**Migration of the board options.** The board admin carries out four steps in order, in the project settings (the Status field's options). Adding an option keeps the values already on items; deleting one clears it on its items.

1. Before the PR of issue #478 is merged: add the options that do not exist yet (`No spec`, `In specification`, `Not refined`, `Refinement failed`, `Ready to implement`, `Mergeable`, `In progress`), keeping the old ones. `Blocked`, `Refined`, `In implementation`, `In review` and `Done` exist already; add any of them that is missing.
2. Merge the PR. The first run with `DISPATCHER_ENABLED=true` writes every item, because every old name differs from the derived one.
3. Check: `hpw dispatcher status sync --repo <owner/repo> --dry-run` lists no difference and no `missing_option`, and the board read-back shows no item on `Backlog`, `Ready for refinement`, `In refinement`, `Ready for implementation` or `In merge`.
4. Delete those five old options. Record the dry-run JSON line and the option list in the PR or the closure comment.

### GitHub quota stop

`hpw dispatcher rate-limit report --step <step> [--detail <text>]` (issue #812, spec #160 → E12) decides whether a failed GitHub call hit the API quota and, if so, names the cause, the reset time and what happens next. A caller pipes the failed call's error text (the `gh` stderr) to it on stdin, for example `… 2>&1 | hpw dispatcher rate-limit report --step "<step>" || true`. It needs no `--repo`, adds no retry, wait or sleep, and prints no token.

**Detection rule.** A failure is a quota failure when the error text names the rate limit (primary or secondary, `rate limit` in any case), or names HTTP 403 or 429 while `GET /rate_limit` shows `remaining` 0. `GET /rate_limit` does not count against the quota and is the only GitHub call the command makes. A 403 or 429 with `remaining` above 0, or with a quota that cannot be read, and any other failure (for example a `502`) is not a quota failure.

**Output and exit codes.** For a quota failure it prints exactly one line on stdout and exits `0`; otherwise it prints nothing and exits `1` (`2` for invalid arguments). It prints no JSON.

```text
[RATE LIMIT] <step>: GitHub API rate limit used up[ — <detail>]; resets <UTC time | unknown>; next: the first poll after the reset retries; no PO action needed
```

`--detail <text>` adds the text after the cause, so a caller can name the record it could not write. The reset time is the `core` reset of `GET /rate_limit`; `resets unknown` when that read fails. The `next:` text is the same for every step: the first poll after the reset retries, and no PO action is needed. The board sync's `[RATE LIMIT]` line is built by the same function. The provider usage limit (`[SESSION RATE LIMIT]`) is a different stop and is not reported here.

**Call sites (issue #838).** On a failed read, three reads of `scripts/dispatcher-invoke.sh` pass the failed call's error text to the command through `inflight_read` (`scripts/lib/in-flight.sh`), and the poll's work-in-flight read of the open pull requests and open issues does the same, so each prints the one `[RATE LIMIT]` line above on a quota error and none on another error such as a `502`:

| Read | `--step` |
|---|---|
| The invoke script's in-flight read (open pull requests, open issues; also the WIP pre-flight's work-in-flight read) | `read open pull requests`, `read open issues` |
| The invoke script's facts read (`hpw dispatcher facts read`, resume pass) | `read the facts` |
| The invoke script's WIP pre-flight read of another story in implementation | `WIP pre-flight read of #<n>` |
| The poll's work-in-flight read | `read open pull requests`, `read open issues` |

After a failed read the run ends as before: no session starts and no GitHub write is made. No retry, wait or sleep is added. The poll's read passes `curl`'s error text (`-sS`), which names the HTTP status but not the rate limit, so the poll's line needs `GET /rate_limit` to show `remaining` 0; when that read fails, the poll prints no `[RATE LIMIT]` line for a bare `403`.

**Call sites of the writes and the session stop (issue #839).** On a failed write or a session stop, each of these passes the failed call's error text to the same command and prints the one `[RATE LIMIT]` line above on a quota error and none on another error such as a `502`. The stop itself is unchanged; the line only names its cause:

| Call site | `--step` | Detail |
|---|---|---|
| The merge (`scripts/dispatcher-merge.sh`, every `/merge blocked` message) | `merge` | none |
| The cleanup (`scripts/dispatcher-cleanup.sh`, its failed steps) | `cleanup` | none |
| The comment write (`post_comment` in `scripts/dispatcher-invoke.sh`) | `comment write` | the target number and the first line of the comment body, for example `#500 ## Blocked Declaration` |
| A session that ends without a success (`[SESSION ERROR]`) and whose result or stderr names the quota | `/<command> #<n>` | none |

A session that stops on the quota still ends with its `[SESSION ERROR]` line, the same exit code and the same E8 failure count: the `[RATE LIMIT]` line is added, nothing is replaced. A provider usage limit is not a quota stop (`[SESSION RATE LIMIT]`, exit 75). No retry, wait or sleep is added. The provoked case is `tests/test_dispatcher_github_quota_stop.py`: a fake `gh` returns the quota error at each named step (the three reads, the merge, the cleanup and the comment write) in a throwaway copy, and the test checks the line, the reset time, no session or write after a failed read and the remote branch's commit before and after.

## API usage line — `[API USAGE]` (issue #661)

The last step of the `dispatch` and `board-status` jobs of `dispatcher.yml` and of the writing job of `board-status.yml` (`bash scripts/dispatcher-workflow-step.sh api-usage`, `if: always()`, so a failed or cancelled run still reports) prints one line to stderr:

`[API USAGE] workflow=<name> event=<event> job=<job> calls=<n> (rest=<r> graphql=<g>) remaining=<core remaining> resets=<UTC time, ISO 8601>`

`GhGateway._run` appends one line (`rest` or `graphql`; GraphQL when the arguments start with `api graphql`) to the file named by `HPW_API_CALL_LOG` for every `gh` call it starts, failed calls included; each job sets the variable to `/tmp/hpw-api-calls.log` (a job-level `env` cannot read `runner.temp`; the runner is a fresh machine per job). With the variable unset nothing is written. The `gh api rate_limit` call is not counted, and the step reads it once (it does not use the limit); when it cannot be read, or has no core figure, the line says `remaining=unknown resets=unknown`. A missing or empty call file gives `calls=0`. The step always exits `0`; it adds no wait, sleep or retry.

A 304 answer of the conditional-read store (see Saved state → Conditional-read store) is one `calls` here, as every `gh` call is, but GitHub does not count it against the limit, so it does not lower `remaining`.

What the line does not count: the `curl` reads of `scripts/dispatcher-poll.sh` and the calls a Claude or Codex session makes with its own tools. It counts the gateway's calls (facts, scheduler and board writer). `remaining` is a reading at the end of the job of a limit shared by all runs, not a per-run delta, so the gap between `calls` and the drop of `remaining` shows the uncounted calls. No exit code, flag or JSON field changes.

## Catch-all age block — `[CATCH-ALL AGE]` (issue #1013)

The retry step of `dispatcher.yml` (`scripts/dispatcher-workflow-step.sh retry`) runs `hpw dispatcher catch-all-age --repo <owner/repo>` once per enabled cycle, before the notification retry, and prints one block to the run log: each open catch-all issue (`Feature group:` is `CATCH_ALL_FEATURE`) that waits too long, oldest first. It reads GitHub facts only and writes nothing; its exit never fails the step. Command, kinds and thresholds: [docs/commands/dispatcher-catch-all-age.md](commands/dispatcher-catch-all-age.md).

With `--queue` the same run also runs the placement step (issue #1171, Feature #1162): it reads the open issues under `CATCH_ALL_FEATURE` with their comments, and the comments of that Feature's issue, once, calls `placement.plan` (#1170), and posts what the plan returns unchanged, by the automation account:

- when the list is due (the first enabled cycle on or after Monday 06:00 UTC of an ISO week with a waiting row and no list comment for that week), the list comment on the Feature's issue, then one `placement_list` event;
- for each PO reply there that is not acknowledged yet, one `## Placement answer` comment on each issue with an applied choice, then the acknowledgement on the Feature's issue.

The markers of #1170 make a reply read once; a run that stopped half way posts only the missing comments, and a list post that failed registers no event and is tried again by the next cycle. Every later cycle of the same ISO week registers the week's list comment again, so a registration that failed after the post is retried; the retry script's `register` is idempotent per key, so the week still has one event. A failed read, or a plan that cannot run, posts nothing and prints `[PLACEMENT] Error:`; under the step's `--dry-run` it prints what it would post. Its failure never changes the exit. The retry script's resolution read (`catch-all-age --json`, no `--queue`) never runs it. Code: `src/headless_pr_workflow/dispatcher/placement_step.py`.

## Executor Secrets — `CLAUDE_CODE_OAUTH_TOKEN`

The dispatcher needs credentials to start the sessions of the story cycle. There is exactly **one** required secret, not one per `executor:` tier:

| Secret | Type | Covers |
|---|---|---|
| `CLAUDE_CODE_OAUTH_TOKEN` | Repository secret | All three Claude tiers (`executor:claude-code-haiku`, `-sonnet`, `-opus`): every Claude session runs Claude Code signed in with the PO's subscription (issue #314, ADR-012). The same secret signs in the allowance probe; see [Subscription token](#subscription-token--claude_code_oauth_token). |

One subscription token serves every Claude tier — Haiku, Sonnet and Opus are model aliases chosen per session, not separate credentials (issue #252 removed the per-tier secrets). The [usage limit](#usage-limit) is one number for all sessions, not per tier.

No metered model-provider API key is used (issue #315 removed the OpenAI path, the last one). The metered Anthropic API key is no longer used. Since issue #314 it is not read by any script and not wired into the workflow; delete the repository secret and revoke the key at the provider (#308 → PO steps). Every `ANTHROPIC_*` variable is removed from the environment Claude Code runs in, so a metered key can never be used even if one is set again.

Provision the secret at:

`https://github.com/<owner>/<repo>/settings/secrets/actions`

The secret must also be explicitly wired into `.github/workflows/dispatcher.yml`'s "Run dispatcher invoke" step `env:` block as `CLAUDE_CODE_OAUTH_TOKEN: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}`; it is the only model-provider secret that step names. GitHub Actions never auto-injects a secret into a step's environment — it only becomes visible if the workflow file explicitly references it via `${{ secrets.NAME }}`. This wiring was missing entirely prior to issue #252, so no executor secret of any name ever reached the dispatcher regardless of what was configured in Settings.

**If a secret is absent**, `invoke_executor_command()` in `scripts/dispatcher-invoke.sh` fails closed with `Error: Secret '<name>' is not set in the environment.` before starting the session, and the dispatcher posts a mid-cycle blocker comment on the story issue. A `CLAUDE_CODE_OAUTH_TOKEN` that is empty after whitespace removal counts as absent.

### Executor invocation mechanism

`invoke_executor_command()` resolves the provider and model from the `EXECUTOR_PROVIDER` and `EXECUTOR_MODEL` tables in `scripts/dispatcher-invoke.sh` (data-driven, same pattern as `EXECUTOR_ROUTING`) and loads the task prompt: the `.claude/commands/<slash_command>.md` file with `$ARGUMENTS` substituted — the same instructions a manually-run command follows. Then it starts the session by provider:

| Provider | Executor labels | Session |
|---|---|---|
| `claude-code` | `claude-code-haiku`, `-sonnet`, `-opus` | Claude Code on the runner, on the subscription (ADR-012, issue #314) |

`invoke_executor_command()` knows one provider, `claude-code`. An executor label with no `EXECUTOR_PROVIDER` row (`executor:codex` has none) returns non-zero with `Error: No provider/model entry for executor '<label>' in EXECUTOR_PROVIDER/EXECUTOR_MODEL.` and starts nothing. The dispatcher does not start `/implement` for `executor:codex` (no subscription mechanism, ADR-012): see [Review path](#review-path-issues-263-and-293).

This covers every model session the dispatcher starts: `/implement` (also the fix-round `/implement` of the resume pass) and `/review` of a Codex-implemented PR (under `claude-code-opus`). `/merge` and `/cleanup` are **script-only phases** (issue #264): the dispatcher runs `scripts/dispatcher-merge.sh` and `scripts/dispatcher-cleanup.sh` and starts no session for them, in the Claude-tier cycle, and the resume pass in the merge step. They have no executor tier, no allowance check, no executor budget, and no wall-clock session bound. ADR-012's session-start mechanism does not cover them. The step-by-step map to `merge.md` and `cleanup.md` is in [DISPATCHER-MERGE-CLEANUP-MAP.md](DISPATCHER-MERGE-CLEANUP-MAP.md). Before it merges, `scripts/dispatcher-merge.sh` sends the PR's changed paths, one per line, to `hpw dispatcher merge-step decision-documents --input -` (issue #1125, rule `decision_documents` in [DISPATCHER-DECISIONS.md](DISPATCHER-DECISIONS.md#decision-rules)); its JSON `files` lists the decision documents and lessons among them, possibly none. It reads no GitHub data and writes nothing; it exits `0` with an answer, `2` on invalid arguments and `3` when the input cannot be read. A failed run or an answer the script cannot read blocks the merge (exit `1`, no merge); a non-empty `files` ends the script with exit `3` and the `Files:` line, as before.

#### Claude Code sessions

The session runs in the repository checkout with `GH_TOKEN` inherited, so `git`, `gh` and the repository scripts work as in a manual session. It uses the Claude Code version pinned in the workflow (see [Pinned Claude Code version](#pinned-claude-code-version)), the same install the allowance probe uses. The exact command line, with the task prompt on stdin:

```
claude -p --output-format stream-json --verbose --permission-mode bypassPermissions \
  --strict-mcp-config --model <alias> --max-turns "$AGENT_MAX_TURNS"
```

- **Model aliases.** `EXECUTOR_MODEL` names `haiku`, `sonnet` and `opus`. The pinned Claude Code version decides which model each alias means, so a model change is a deliberate version bump.
- **Git authentication (issue #337, #666).** The checkout keeps no credentials in git config and has the full history (`fetch-depth: 0`). The step "Configure git to authenticate through gh" runs `gh auth setup-git` with the App's token and points the credential helper to the App token shim, so git asks for a fresh token at each call: a session's plain `git push`, `git fetch` and `git merge` use the App's token, with no `extraheader` or `credential.helper` override and no `--unshallow`.
- **Git commit identity (issue #732).** The step "Set the git commit identity" runs `bash scripts/dispatcher-workflow-step.sh git-identity` once, before the invoke step, so git's global user name and email are the App's identity before any session starts. A session's commits carry `hpw-automation[bot] <359569321+hpw-automation[bot]@users.noreply.github.com>`, and a session sets no identity itself. The push token is unchanged: the git-auth step and the App token shim stay as they are.
- **Never `--bare`.** Bare mode ignores the OAuth token (ADR-012 → Candidate B).
- **Flags.** Checked on 2026-10-14 against Claude Code 2.1.295 and against the pinned 2.1.296: each flag above is accepted, and an unknown option is rejected. `--max-turns` is no longer listed in `claude --help` but is still accepted. No flag changed from the issue's command line. The AC19 proof run of #314 then ran two live sessions with these flags on the pinned 2.1.296, with the metered API secrets deleted: [run 38534590704](https://github.com/LauraMardones/headless-pr-workflow/actions/runs/38534590704) (2026-10-14), both `success` with `apiKeySource none`.
- **Token and environment.** `scripts/lib/claude-session.sh`, shared with the allowance probe, removes every whitespace character from `CLAUDE_CODE_OAUTH_TOKEN` and every variable whose name starts with `ANTHROPIC_` from Claude Code's environment.
- **Bounds.** `--max-turns` is `AGENT_MAX_TURNS`: the PO sets it as a repository variable (passed to the "Run dispatcher invoke" step), a whole number from 60 to 150. Unset or empty gives 60 with no log line; any other value (above 150, below 60, not a whole number) gives 60 and the run-log line `[SESSION BOUNDS] AGENT_MAX_TURNS '<value>' is not a whole number from 60 to 150; using 60` (the value with control characters stripped, cut to 40 characters). The hand-off point is two thirds of the limit, rounded down (60 gives 40, 110 gives 73, 150 gives 100); the start line is `Starting Claude Code (<alias>) for <label>; at most <limit> turns (hand-off at <handoff>) and <s>s`, and the `/implement` task prompt ends with `Session turn limit: <limit>; stop starting new work at turn <handoff>.`. A handed-off story still waits for the PO's `/unblock`. The session runs under `timeout` set to the time left of `AGENT_MAX_WALLCLOCK_SECONDS` since `DISPATCH_JOB_START_TS`. When no time is left, the session does not start.

- **Turn-count hook (#1059).** A dispatcher-started `/implement` session (no other session) gets `--settings <work>/turn-settings.json`, built by `claude_turn_hook_args` in `scripts/lib/claude-session.sh`; the repository's own `.claude/settings.json` is not changed. The file runs `scripts/lib/turn-count-hook.sh <AGENT_MAX_TURNS> <AGENT_TURN_HANDOFF> <work>` after every tool call (`PostToolUse` and `PostToolUseFailure`). The hook adds 1 to the count in `<work>/turn-count` and answers with `hookSpecificOutput.additionalContext`: before the hand-off point `Turn <n> of <limit>; hand-off at turn <handoff>.`, and from the hand-off point on every later call `Turn <n> of <limit>: hand-off point reached. Start no new work; push your branch and hand off with --next implementation as /implement step 14 describes.` The count is the number of hook calls, so it may run ahead of the `num_turns` that `--max-turns` enforces (several tool calls in one turn) and never runs behind it. The hook always exits 0 and never stops the session. `<work>/turn-hook.log` holds `[TURN HOOK] message sent at turn <n>` for each hand-off message and `[TURN HOOK] <reason>` for a failure (damaged count file, unreadable input); the dispatcher prints it to stderr after the session ends, next to the `[SESSION]` line. The limit, the hand-off point and the session guards do not change. Whether the model receives the context in a `claude -p` session is shown by the first dispatcher `/implement` run after #1059 (the `--verbose` stream).
- **Normal-flow trial record (issue #811).** Before each `/implement` session starts (Step E1, and each fix, continue or conflict round), after the session is counted, `invoke_executor_command` runs `hpw dispatcher trial record`. It posts one record on Epic #160 with the bounds in force (`AGENT_MAX_TURNS`, `AGENT_MAX_WALLCLOCK_SECONDS`), each eligibility check's result and evidence, and the run URL; the first record of a trial id comes after one rules record. It never changes which story starts. A record that cannot be written stops the start: the run log has `[TRIAL RECORD ERROR] the normal-flow trial record for /implement #<n> could not be written (the JSON result above names the cause) — starting no session` after the recorder's JSON result, which names the cause, and no session starts. The rules, the checks and the record format are in [NORMAL-FLOW-TRIAL.md](NORMAL-FLOW-TRIAL.md).
- **Tools.** `--permission-mode bypassPermissions` allows any command, as the API loop's `bash` tool did. Isolation comes from the fresh GitHub-hosted runner (ADR-012 → Consequences).

The stream-json output is written to a temporary file, parsed by message type (not line order) after the session ends, and deleted before the step returns. The step succeeds only when the stream has a `result` message with `subtype` `success` and `is_error` `false`, and Claude Code exited 0; the `result` text then goes to stdout. Every other outcome fails closed (non-zero return, then the existing mid-cycle blocker or decision-blocker path):

| Outcome | Log line (stderr) |
|---|---|
| Wall clock used up before the start | `[SESSION ERROR] /<command> #<n> not started: no time left of AGENT_MAX_WALLCLOCK_SECONDS ...` |
| `timeout` stopped the session | `[SESSION ERROR] /<command> #<n> stopped by the wall-clock bound ...` |
| Token rejected (`401`) | `[SESSION ERROR] /<command> #<n>: the subscription token was rejected (401). Run 'claude setup-token' again and save the CLAUDE_CODE_OAUTH_TOKEN secret with nothing before or after the token` |
| `init` reports an `apiKeySource` other than `none` (or none at all) | `[SESSION ERROR] apiKeySource=<value>; only the subscription token may be used` |
| A provider usage limit (`rate_limit`) | `[SESSION RATE LIMIT] /<command> #<n> stopped at a provider usage limit; resets <UTC time or unknown>` (exit code 75, a pause, not a failure: see [Pause at a provider usage limit](#pause-at-a-provider-usage-limit)) |
| Claude Code exits non-zero | `[SESSION ERROR] /<command> #<n>: Claude Code exited with code <rc>`, then the last five lines of its stderr |
| No `result` message | `[SESSION ERROR] /<command> #<n>: the stream has no result message` |
| `subtype` other than `success` (for example `error_max_turns`), or `is_error` `true` | `[SESSION ERROR] /<command> #<n>: result subtype <subtype>, is_error <bool>; not treating as success` |

While a session runs, the job log gets one line per tool call as the stream grows, and when the stream has a `result`, one summary line after the session:

```
[turn 12/60] Bash: git status
[SESSION] /implement #314 on opus: success, 11 turns, 45 s, apiKeySource none, input 120345 / output 8123 tokens
```

- A tool line is `[turn <n>/<AGENT_MAX_TURNS>] <tool>: <input>`. `<n>` is the number of assistant turns started so far (the distinct `message.id` values of the `assistant` events up to and including that one, the count the `[SESSION]` line reports as turns); two tool calls of one assistant message show the same `<n>`. `<input>` is the first 200 characters of the tool's input: the `command` for `Bash`, the input as JSON for other tools, line breaks replaced by spaces.
- A follower reads the stream while `claude` runs and is drained and stopped when it ends, also when `timeout` stops the session or `claude` exits non-zero. Every tool call is printed once; no after-session pass repeats it.
- `input` is the sum of `input_tokens`, `cache_creation_input_tokens` and `cache_read_input_tokens` from the result's `usage`; `output` is `output_tokens`.
- The token, the full stream and the `init` message (which carries account fields) are never printed. The token value is masked as `[redacted]` in the live tool lines, in the result text and in the stderr lines shown after a failed exit.

Under `--dry-run` a Claude-provider call logs `[DRY RUN] Would start Claude Code (<alias>) on the subscription for /<command> <target>` and starts nothing.

See [ADR-012](decisions/ADR-012-session-start-mechanism.md) for why sessions start this way: Claude Code on the GitHub Actions runner, signed in with the PO's subscription token, in place of the embedded API loop.

### Review path (issues #263 and #293)

How a story is reviewed is looked up from two tables in `scripts/dispatcher-invoke.sh` (alongside `EXECUTOR_ROUTING`), keyed by the story's `executor:` label. The script does not branch on an executor name anywhere else.

| `/implement` executor label | Review | Table |
|---|---|---|
| `claude-code-haiku` | Codex review loop (Codex Cloud, ADR-006) | `CODEX_REVIEW_LOOP_ROUTING` |
| `claude-code-sonnet` | Codex review loop (Codex Cloud, ADR-006) | `CODEX_REVIEW_LOOP_ROUTING` |
| `claude-code-opus` | Codex review loop (Codex Cloud, ADR-006) | `CODEX_REVIEW_LOOP_ROUTING` |
| `codex` | `/review` session under `claude-code-opus` | `REVIEW_EXECUTOR_ROUTING` |

- **Codex review loop.** The dispatcher starts no `/review` session. It hands the story over after `/implement` and resumes it on a later run; see [Codex review loop hand-off and resume](DISPATCHER-REVIEW-LOOP.md#codex-review-loop-hand-off-and-resume).
- **Paired session (resume entry).** `invoke_executor_command()` normally resolves the provider and model from the story's own `executor:` label. For the `/review` call of the review entry (see [Review of a Codex-implemented PR](DISPATCHER-REVIEW-LOOP.md#review-of-a-codex-implemented-pr)) the dispatcher passes a third argument that names the reviewing executor instead, so `/review` runs under a different provider than `/implement`. The session counts once toward the [usage limit](#usage-limit), whichever executor runs it.
- **Neither table.** An executor label with no row in either table gets a mid-cycle blocker after `/implement`.

The path is computed from the story's existing `executor:` label and is never written back to the issue. The label continues to mean "the `/implement` executor" only.

This is specific to the dispatcher's own invocation path. The manually-invoked `/review` command (`.claude/commands/review.md`, run by a human or an interactive session) reads neither table and its reviewer choice is unchanged.

Session tuning is overridable via environment variables (defaults shown), primarily for tests:

| Variable | Default | Meaning |
|---|---|---|
| `AGENT_MAX_TURNS` | `60` | Turns before failing closed: Claude Code's `--max-turns`; a repository variable, whole number 60 to 150, otherwise 60 with a `[SESSION BOUNDS]` line; the `/implement` hand-off is at two thirds, rounded down |
| `AGENT_MAX_WALLCLOCK_SECONDS` | `10800` (3h) | Total elapsed budget for the whole Actions job (shared across `/implement`/`/review` sessions and any chained stories via `DISPATCH_JOB_START_TS`; the script-only `/merge` and `/cleanup` start no session and are not bounded by it, not reset per call) — the enforced bound against GitHub Actions' 6h job ceiling (see ADR-003). A Claude Code session runs under `timeout` set to the time left. |
| `CLAUDE_BIN` | `claude` | The Claude Code binary, for the sessions and the allowance probe (test hook) |

---

## GitHub Token — `PROJECT_TOKEN`

`PROJECT_TOKEN` is the token of **every Projects v2 board read and write** (the poll's and the invoke step's board calls through the board-only variable `HPW_BOARD_TOKEN`, and the two board writer jobs), **of the PO's own sessions and of the Codex review bookkeeping job**, except that job's review-thread resolution, which takes the GitHub App's installation token (issue #893). Every other call of the `dispatch` job and its sessions uses the GitHub App's installation token ([GitHub App](#github-app--the-account-of-the-automation-adr-016)). The workflows (`.github/workflows/dispatcher.yml`, `.github/workflows/board-status.yml` and `.github/workflows/codex-review-bookkeeping.yml`) require a **repository secret named `PROJECT_TOKEN`** — not the built-in `GITHUB_TOKEN`. The built-in `GITHUB_TOKEN` does not receive the `project` permission for user-owned GitHub Projects v2 boards. With it, the `repository.projectsV2` GraphQL query returns an empty list, `scripts/dispatcher-poll.sh` exits with `Error: No GitHub Projects (v2) board linked to <repo>`, and no board status can be written.

Provision a **classic personal access token (PAT)** with the scopes below and store it as a repository secret (not a variable) named `PROJECT_TOKEN`:

`https://github.com/<owner>/<repo>/settings/secrets/actions`

This table is the only list of the token's scopes. Other documents and comments link here instead of repeating it.

| Scope | Reason |
|---|---|
| `repo` | Read and write access to repository contents, issues and pull requests: every `gh` read, comment, PR update and merge, and the `resolveReviewThread` mutation of a PO's own run of `hpw codex-review-bookkeeping`; the job's run takes the App's token for it (issue #893). |
| `project` | Read and write access to the Projects v2 board. The full scope is needed because the board writer (`hpw dispatcher status sync`) writes story status with `updateProjectV2ItemFieldValue`; read-only project access cannot move a board item. |
| `workflow` | GitHub refuses a merge or push from a classic PAT without this scope when the change touches a file under `.github/workflows/`. Dispatcher-started sessions run `gh` with this token. |
| `read:org` | Needed by the PR read of every `hpw` command (`fetch_pr_context()` in `src/headless_pr_workflow/github/pr_context.py`), including `hpw codex-review-bookkeeping` and `scripts/merge-gate-summary`. The read asks `gh pr view --json` for `reviewRequests`, and for that field `gh` requests a team's `name` and `slug` and its organisation's `login`. GitHub checks the token for this scope even when the PR has no team review request and the repository belongs to a user account. |

The two board writer jobs (`board-status.yml` and the `board-status` job of `dispatcher.yml`) and the Codex review bookkeeping job map the secret to `GH_TOKEN` (`GH_TOKEN: ${{ secrets.PROJECT_TOKEN }}`). The `dispatch` job maps it only to `HPW_BOARD_TOKEN` of the poll and invoke steps, where `board_gh` (`scripts/lib/app-token.sh`), `gateway.py` and the two board queries of `scripts/flow-review.sh` use it for board calls alone; its `GH_TOKEN` is the App's installation token (issue #666).

A dispatcher-started session does not use this token: its `git push` goes through `gh auth setup-git` (issue #337) and the App token credential helper, so the App's Contents and Workflows permissions cover the push. The scopes above serve the board calls, the PO's own sessions and the bookkeeping job.

The Codex review bookkeeping job resolves review threads (`resolveReviewThread`, see [Codex review loop](HEADLESS-PR-WORKFLOW.md#codex-review-loop)) with the GitHub App's installation token, not this token (issue #893): its workflow creates the token with `actions/create-github-app-token` before the bookkeeping step and hands it to that step alone as `HPW_THREAD_RESOLVE_TOKEN`, so GitHub records the App as the thread's resolver. The App's Pull requests: Read and write permission covers the mutation ([GitHub App](#github-app--the-account-of-the-automation-adr-016)); a refused call exits non-zero naming the App and that permission. If the token cannot be created, the run fails and the job never falls back to `PROJECT_TOKEN` for the resolution. A run without the variable (a PO's own run) resolves with its own `GH_TOKEN`; GitHub's GraphQL reference for the mutation names the classic `repo` scope (`public_repo` for a public repository), which the table already lists.

### Token of each step in a dispatcher-started session

The token of a dispatcher-started session is the **GitHub App's installation token** (issue #666): each `gh` call and `git push` asks the App token broker at call time, and `scripts/lib/claude-session.sh` removes `ANTHROPIC_*`, `APP_PRIVATE_KEY` and `HPW_BOARD_TOKEN`, so the session holds neither `PROJECT_TOKEN` nor the key (pinned by `tests/test_dispatcher_claude_session.py`). The three steps that need `gh` with GraphQL run under it (issue #318); the rows below record the token each step was proven with before the switch, and the merge gate under the App is proven on #666 (AC 9):

| Step | Token | Scope that matters | Evidence |
|---|---|---|---|
| `scripts/ac-summary.sh` | The App's installation token (proven with `PROJECT_TOKEN`) | Issues: read | [Dispatcher run 41206624527](https://github.com/LauraMardones/headless-pr-workflow/actions/runs/41206624527/job/124552899111#step:12:84): exit `2` (issue read, no checkbox list) in the `/implement #344` session |
| Review-thread resolution (`resolveReviewThread`) | The App's installation token (bookkeeping job, `HPW_THREAD_RESOLVE_TOKEN`, issue #893; proven with `PROJECT_TOKEN`) | Pull requests: Read and write | Bookkeeping job (Actions): [run 41342523068](https://github.com/LauraMardones/headless-pr-workflow/actions/runs/41342523068/job/124955357930#step:4:40) resolved a thread on PR #424 with `PROJECT_TOKEN`; the first run that resolves a thread with the App's token is linked here once one exists |
| `scripts/merge-gate-summary` | The App's installation token | Administration: read, Pull requests: read | [Dispatcher run 41350157331](https://github.com/LauraMardones/headless-pr-workflow/actions/runs/41350157331/job/124979233267#step:12:35): `Merge gate: … checks=pass` for PR #430 |

All three were proven on the runner in ordinary runs (issue #414); the evidence is on [#308](https://github.com/LauraMardones/headless-pr-workflow/issues/308#issuecomment-6584021065).

The merge gate reads `repos/<repo>/branches/main/protection`, which GitHub allows only with the App's "Administration: read" permission (or admin access for `PROJECT_TOKEN`). A token without it makes the gate report `checks=fail(required-unavailable)` and `/merge` stops. The built-in `GITHUB_TOKEN` of a job does not have it. Under the App's token the gate prints `checks=pass` (evidence on issue #666, AC 9); the gate is not weakened.

**Board status.** A session writes no board status (issue #477). The board writer step uses `PROJECT_TOKEN` and its `project` scope ([Board status](#board-status--the-only-writer)).

**If the secret is absent**, the `gh` CLI fails to authenticate, the workflow exits with an error on the first API call and no story is dispatched.

**If a scope is missing**, GitHub refuses the query that needs it. `hpw codex-review-bookkeeping` then exits non-zero and its error names the failed step, the missing scope and this section (see [Codex review loop](HEADLESS-PR-WORKFLOW.md#codex-review-loop) → Failure).

---

## GitHub App — the account of the automation (ADR-016)

Decided 2026-11-21 (spec #530, ADR-016, amended by ADR-017), delivered by issue #666: the `dispatch` job of `dispatcher.yml` and every session it starts run under their own GitHub App for every call that is not a board call, so they stop spending the 5000 API calls per hour of `PROJECT_TOKEN` that the PO's own sessions share (issue #626). **The App takes every non-board call**: the poll, the invoke step, the git-auth, trigger-check and retry steps, a session's `gh` calls and `git push`, the script-only `/merge` and `/cleanup`, and the merge gate's reads. **`PROJECT_TOKEN` takes every board read and write** (`list_board_items`, `board_item`, `set_board_status`, the board fetch of `dispatcher-invoke.sh`, the two board writer jobs), **the PO's own sessions and the Codex review bookkeeping job**, except that job's review-thread resolution: **the App's token takes the bookkeeping job's `resolveReviewThread`** (issue #893, `HPW_THREAD_RESOLVE_TOKEN`), so a thread the job resolves shows the App as its resolver. No Claude Code session holds `PROJECT_TOKEN` or the App's private key.

The App is `hpw-automation`, owned by and installed on the PO's account for this repository only, with no webhook. The PO stores its credential as three repository secrets (not variables):

| Secret | Holds |
|---|---|
| `APP_ID` | The App ID. The token broker mints its JWT from it. |
| `APP_CLIENT_ID` | The App's client ID (for example `Iv23...`), from the App's settings page. The `client-id` input of `actions/create-github-app-token` reads it; the action's `app-id` input is deprecated (issue #706). |
| `APP_PRIVATE_KEY` | The App's private key (the whole `.pem` text). An agent never reads or prints it. |

Repository permissions of the installation, as granted on 2026-11-21:

| Permission | Access | Reason |
|---|---|---|
| Contents | Read and write | Reads, commits and pushes, including a session's `git push`. |
| Pull requests | Read and write | PR reads, comments, updates and merges. |
| Issues | Read and write | Issue reads, comments and labels. |
| Workflows | Read and write | GitHub refuses a push that changes a file under `.github/workflows/` without it. |
| Administration | Read-only | The merge gate reads `repos/<repo>/branches/main/protection`, which needs admin access. The gate is not weakened. |
| Actions, Checks, Commit statuses | Read-only | The poll and the merge gate read workflow runs and check results. |
| Variables | Read-only | The short lane reads `DISPATCHER_SHORT_LANE` and `DISPATCHER_ENABLED` live (`repos/<repo>/actions/variables/<name>`, issue #1221). Actions: read does not cover this endpoint. Required since issue #1221; without it the lane fails closed and merges nothing. |
| Metadata | Read-only | Mandatory. |

Proof result (issue #664, runs 45903090636, 45941082064 and 45941549614): `board-read` and `board-write` were refused (`no Projects v2 board is visible on LauraMardones/headless-pr-workflow`); `branch-protection` and `review-requests` were ok. The scope change of 2026-11-27 therefore keeps the board on `PROJECT_TOKEN` (ADR-017, amending ADR-016 Decisions 1 and 3). The App's final permissions are the table above: repository access and Administration: read, **with no Projects permission** (the Projects grant of 2026-11-26 is not used). `reviewRequests`, as proven by #664, is read with the Pull requests permission.

**How the `dispatch` job holds the token (issue #666).** The step "Create the App installation token" (`actions/create-github-app-token`) makes the first token. An installation token expires after one hour but the job may run up to `AGENT_MAX_WALLCLOCK_SECONDS` (3 hours), so the step "Start the App token broker" (`scripts/lib/app_token.py serve`, started by `scripts/dispatcher-workflow-step.sh app-token`) keeps `APP_PRIVATE_KEY` (read from its stdin, never from an environment variable or a file) and hands out a token that is never older than 50 minutes. Every `gh` call and every `git push` asks the broker at call time: `scripts/lib/app-token-bin/gh` is put first on `PATH`, and `gh auth setup-git` is followed by a credential helper that points to it. The script-only `/merge` and `/cleanup` phases and each session get a fresh token at their start. The job-level `GH_TOKEN` is gone (a job-level `env:` cannot read step outputs); each step sets its own. When no token can be created or renewed, the step fails with a line that names the missing or refused credential and no session or phase starts. The installation token is masked in the log.

`PROJECT_TOKEN` reaches only the poll and invoke steps, as `HPW_BOARD_TOKEN`; `scripts/lib/claude-session.sh` removes `APP_PRIVATE_KEY`, `HPW_BOARD_TOKEN` and `DISPATCH_HPW_PIN_DIR` from every session as it removes `ANTHROPIC_*`. The `board-status` jobs keep `GH_TOKEN: ${{ secrets.PROJECT_TOKEN }}`. A session's own board read (`gh project item-list` in the parent-link step of `refine-feature.md` and `refine-epic.md`) is refused under the App's token and takes the documented graceful path (warn and continue).

**Residual limit.** The broker runs as the same OS user as the session, so a session that asks the broker could get a token; the tests check only a session's environment and the logs (F3.5).

**Identity.** `DISPATCHER_LOGIN` in the `dispatch` job is `hpw-automation[bot]` (an installation token cannot call `gh api user`); `CODEX_BOOKKEEPING_LOGIN` is the `PROJECT_TOKEN` account, unchanged by issue #893: the job's comments and markers stay on `PROJECT_TOKEN`, and only its thread resolutions are made by the App. A marker written by either account counts for the merge owner, the fix-round and conflict-round attempts and evidence-pending, so work in flight at the switch continues; a marker of a third account counts for none. The board writers (viewer login: the `PROJECT_TOKEN` account) read a marker or comment of the App's login the same way.

---

## GitHub writes — `hpw dispatcher write`

Every comment and label the dispatcher writes goes through one building block, `scripts/hpw dispatcher write` (ADR-014 → Block 1, issue #432; code in `src/headless_pr_workflow/dispatcher/`). It runs `gh` with the token above, writes, reads the result back from GitHub and retries. A write that is not confirmed by the read-back is a failure, never a success.

```
scripts/hpw dispatcher write comment      --repo <owner/repo> --number <n> --body-file <path> [--attempts <n>] [--evidence-item <item> --evidence-head <sha|->] [--dry-run]
scripts/hpw dispatcher write board-status --repo <owner/repo> --issue <n> --status "<name>" [--attempts <n>] [--dry-run]
scripts/hpw dispatcher write label        --repo <owner/repo> --number <n> (--add|--remove) <name> [--attempts <n>] [--dry-run]
scripts/hpw dispatcher write retry-pending --repo <owner/repo> --target <n> --item <item> --ref <ref> --story <n> [--expected-head <sha>] [--dry-run]
```

- **stdout:** one JSON line, on success and on failure: `ok`, `block`, `operation`, `result`, `error` (`"<step>: <reason>"` or `null`), and per operation `url`, `created_at`, `attempts`, or `before`/`after` and `sent` for a board status (`sent` is `true` when a status mutation was sent, so a failed write may still have changed the board).
- **Exit codes:** `0` `written`, `already` or `dry-run` (`retry-pending`: `none`, `posted`); `1` `pending`, `failed`, `missing` or `stale`; `4` `retry-pending` stopped until the PO's `/unblock` (`gave-up`); `2` invalid arguments. A write never exits `3`.
- **Bounds:** at most `--attempts` tries (default 3), `COMMENT_RETRY_DELAY` seconds apart (default 2). A comment is posted at most once per call: before a retry the block looks for an identical comment of the dispatcher's own account that was not there before the first try. The comment body is sent on stdin (`gh api --input -`), never on the command line.
- **Evidence:** with `--evidence-item`, a comment that still fails is left as the evidence-pending comment of issue #348 (up to 3 more tries) and the result is `pending`. `retry-pending` posts that text on a later run, counts a failed run on the story, and returns `gave-up` when `EVIDENCE_RETRY_MAX` (default 3) is reached; the bash caller then posts the give-up blocker.
- **The token** and request headers are never printed.

The bash functions callers use (`post_comment`, `evidence_retry`, `label_pending_cleanup`) are thin shims around the block in `scripts/dispatcher-invoke.sh`; `HPW_BIN` (default `scripts/hpw`) names the `hpw` to run, as in `dispatcher-merge.sh`. `dispatcher-merge.sh`, `dispatcher-cleanup.sh` and `dispatcher-notify-retry.sh` call the block directly. Each call is a separate process of the run's start commit, so a merged change to the block takes effect on the next run (see [The dispatcher script is read completely before any session starts](#the-dispatcher-script-is-read-completely-before-any-session-starts)).

`hpw` runs from the run's start commit (issue #497). A session leaves its story branch checked out, and `scripts/hpw` runs the `src/` of the checkout it sits in, so without a pin the scheduler calls after `/implement` would decide with the branch's older code. When `HPW_BIN` is unset, `scripts/dispatcher-invoke.sh` exports the whole tree of the checkout's `HEAD` (`git archive`; the trial record runs that copy's `scripts/refine-check`, which reads `src/` and `tests/` from the copy and the file sizes from the checkout (`DISPATCH_CHECKOUT_ROOT`, as `REFINE_CHECK_FILE_SIZE_ROOT`, since the copy has no `.git`), issues #811, #1084) into a temporary directory at the start of the run, logs `hpw is pinned to the run's start commit <sha>`, and uses that copy for every `hpw` call of the run, including `scripts/lib/scheduler.sh`. The run takes the rest of its code from the same copy (issue #1038): `SCRIPT_DIR` is the copy's `scripts/`, so the libraries `dispatcher-invoke.sh` sources and every script it starts (`dispatcher-merge.sh`, `dispatcher-cleanup.sh`, `slack-notify.sh`, `merge-gate-summary`, …) are the start commit's, `COMMANDS_DIR` is the copy's `.claude/commands`, so is each session's task prompt, and the restart for the next story runs the copy's `scripts/dispatcher-invoke.sh`. The directory name travels in `DISPATCH_HPW_PIN_DIR` and the checkout's root in `DISPATCH_CHECKOUT_ROOT`, so a restart keeps the same start commit while the session, the reads of its branch, head and dirty state and the push stay in the checkout; the started scripts keep their state there (`DISPATCHER_STATE_DIR`, `USAGE_LIMIT_STATE_DIR`, `ALLOWANCE_STATE_DIR`). The process that exits for good removes the copy. A session and the allowance probe receive none of these variables (`claude_scrubbed_exec` removes them, issues #723, #1038), so a dispatcher test a session runs cannot remove the run's copy or use its state. When the copy cannot be made the run exits 1 before any session starts and names the reason on stderr. The checkout, its branch and the story's files are not changed. The workflow's steps after the invoke step (`usage-limit-notify`, `cache-save-date`, `trigger-check`, `retry`, `api-usage`) run `scripts/dispatcher-workflow-step.sh` and the scripts it starts from a second copy of the start commit (issue #1032): the step "Copy the start commit's scripts" (`start-pin`) runs right after `Checkout`, exports `HEAD` into `$RUNNER_TEMP`, and writes `HPW_START_DIR` and `HPW_START_CHECKOUT` to `$GITHUB_ENV`; run from the copy, the step script points `DISPATCHER_STATE_DIR` and `USAGE_LIMIT_STATE_DIR` at the checkout, and the invoke step's sessions do not get them. If the copy cannot be made, the step exits 2 with the reason and the later steps run no script. Only the steps up to invoke and the first process of `dispatcher-invoke.sh` run from the checkout, which is then the start commit. A non-empty `HPW_BIN` (tests) is used as given.

**No board status write.** `scripts/dispatcher-invoke.sh` writes no board status (issue #478). The `write board-status` operation stays for the board writer's own building block; no dispatcher script calls it. A hand-off, fix round, merge, finish or review step reaches its end state by markers and PR facts.

**Change check.** `scripts/dispatcher-change-check.sh` has the check id `verified-write`: a `gh api` call with a write method, `-f body=` or `--input`, a GraphQL `mutation`, `gh issue|pr comment|edit|close|reopen|ready|merge|review`, `gh label`, or `curl` with a write method fails the check outside the shims above. It also checks the `scripts/lib/*.sh` files the dispatcher sources. Its exceptions are an allowlist of function name and check id in the script, one per "stays" row of ADR-014 → Decision → 7.

## Markers — `hpw dispatcher marker`

Every hidden dispatcher marker (`<!-- hpw:dispatcher action=<action> key=value ... -->`) is written and read through one building block, `scripts/hpw dispatcher marker` (ADR-014 → Block 2, issue #433). A marker counts only on a comment whose `user.login` is the account that should have written it, so a marker pasted by anyone else never stops a fix round, writes a board status or starts a merge.

```
scripts/hpw dispatcher marker write  --repo <owner/repo> --number <n> --action <action> [--field key=value ...] [--body-file <path>] [--once] [--attempts <n>] [--dry-run]
scripts/hpw dispatcher marker holds  --repo <owner/repo> --number <n> --marker <text-or-prefix> [--cancel <marker>] [--author dispatcher|bookkeeping]
scripts/hpw dispatcher marker decide --login <login> --marker <text-or-prefix> [--cancel <marker>] [--po-login <login>] [--input <file>|-]
scripts/hpw dispatcher marker list   --repo <owner/repo> --number <n> [--marker <m>] [--author dispatcher|bookkeeping]
scripts/hpw dispatcher marker whoami --repo <owner/repo>
```

- **Accounts:** resolved once per process. `dispatcher` is `DISPATCHER_LOGIN` or the login behind `GH_TOKEN`; `bookkeeping` is `CODEX_BOOKKEEPING_LOGIN` or the same login. `--author` defaults to `dispatcher`.
- **`holds`:** the newest own comment carrying the marker (a substring, so a prefix works), by `created_at` and not by list order, holds unless a later standalone `/unblock` line from `DECISION_BLOCKER_PO_LOGIN`, or a later own comment carrying `--cancel`, follows it. Result words: `holds` (exit `0`), `absent`, `unblocked`, `cancelled` (exit `1`), `unreadable` (exit `3`).
- **`decide`:** the same rule (`marker.decide_holds`, the one marker-holds implementation, issue #628) over comments the caller already read: one JSON array of all authors' comments on stdin (or `--input <file>`), the account's `--login`, and the PO login (`--po-login`, default `DECISION_BLOCKER_PO_LOGIN`). It reads nothing from GitHub, and gives the words and exit codes of `holds`; input that is not a JSON array of objects, or an empty `--login`, is `unreadable` (exit `3`). `conflict_round_rule` (`scripts/lib/conflict-round.sh`) decides its conflict-round and fix-round attempt markers with it, so the poll and the resume pass apply the same rule as the `marker_holds` shim. `marker po-unblock --since <time> [--po-login <login>] [--input <file>|-]` (issue #1121) is the PO `/unblock` rule alone (`write._po_unblocked_after`) over comments already read: `result` is `holds` (exit `0`, with `unblocked_at` the time of the first PO `/unblock` after `--since`), `not-holds` (exit `1`) or `unreadable` (exit `3`, input that is not a JSON array of objects); it reads no GitHub and writes nothing. `scripts/dispatcher-notify-retry.sh` asks it in `scan_job_blockers` and in `resolved`; a failed read or a failed command keeps the event (`resolved` is not resolved, the scan warns and skips that story).
- **`write`:** posts the marker (after the text of `--body-file`, when given) through the verified write above, read-back included. With `--once` it posts nothing and reports `already` when the same marker holds; when the markers cannot be read it posts nothing and reports `failed`. The marker text is unchanged, so markers already on GitHub stay valid.
- **`list`:** the own comments (`id`, `created_at`, `body`), optionally only those carrying `--marker`. **`whoami`:** `dispatcher`, `bookkeeping` and `trusted` (the logins whose dispatcher markers count, from `write.trusted_logins`); `resolve_dispatcher_login` takes `DISPATCHER_MARKER_LOGINS` from `trusted`, also when the workflow sets `DISPATCHER_LOGIN` (then no `gh api user` call, #1124). `pr_conflicts_with_main` and `pr_mergeability` take their word from `scripts/hpw dispatcher conflict-round mergeability --input -` (#1124): one PR as GitHub returns it gives `word` `conflicting` (`mergeable` false or `mergeable_state` dirty), `unknown` (`mergeable` null) or `clean`, exit `0`; input that is not a JSON object gives `unreadable` (exit `3`, no word), and invalid arguments exit `2`. It reads no GitHub data and writes nothing; a PR the shell function cannot read gives no word, as before.
- **Fail closed:** a login that cannot be resolved (`gh api user` fails or returns an empty login, and `DISPATCHER_LOGIN` is unset) or comments that cannot be read give `unreadable` (exit `3`); no comment from any author then matches. The bash shim `marker_holds <issue> <marker> <on-read-error> [<cancel>]` needs the caller's direction as a mandatory `0` (treat as held) or `1` (treat as absent): a caller that stops when the marker holds passes `0`, one that acts when it holds passes `1`, so a failed read starts no session, posts no second blocker, writes no board status and merges nothing.
- **Output:** one JSON line on stdout (`ok`, `block: "marker"`, `operation`, `result`, `error`, plus `url`/`created_at` for `holds` and `decide`, `comments` for `list`, `dispatcher`/`bookkeeping`/`trusted` for `whoami`); log lines on stderr; the token is never printed. Exit `2` is invalid arguments.

The bash functions callers use (`marker_holds`, `resolve_dispatcher_login`, `bookkeeping_login`, `bot_comments_json`, `marker_list_json`, `newest_own_comment_body`, the CLAIM/CONFIRM helpers of the decision-blocker resume) are thin shims in `scripts/dispatcher-invoke.sh`; `dispatcher-merge.sh` reads the owner marker with `holds`, `dispatcher-notify-retry.sh` reads the evidence with `list`, and `dispatcher-poll.sh` takes its login from `whoami`. The "already the newest comment" checks of the allowance, usage-limit and pause comments look at the newest comment of the dispatcher's own account.

**Change check.** `scripts/dispatcher-change-check.sh` has the check id `own-marker`: outside the shims above it flags a literal `hpw:dispatcher` or `hpw:codex-review-bookkeeping`, a `gh api user` or `/user` call, a jq filter on `.user.login`, and a match on `DECISION_BLOCKER_CLAIM_MARKER` or `DECISION_BLOCKER_RESUME_MARKER`. It covers `scripts/dispatcher-*.sh` and `scripts/lib/*.sh`. Its exceptions are an allowlist of function name and check id, one per "stays" row of ADR-014 → Decision → 7.

## Saved state — `hpw dispatcher state`

The state the dispatcher keeps between runs is read, checked and written through one building block, `scripts/hpw dispatcher state` (ADR-014 → Block 3, issue #434). A broken file is never used as if it were good and never overwrites good state, and a cancelled or re-run workflow does not lose state.

```
scripts/hpw dispatcher state read         --name <name> [--repo <owner/repo>]
scripts/hpw dispatcher state write        --name <name> --data-file <path> [--repo <owner/repo>] [--dry-run]
scripts/hpw dispatcher state read-pending --number <n> --item <item> [--expected-head <sha>] --repo <owner/repo>
scripts/hpw dispatcher state lock         --name <name> [--repo <owner/repo>] -- <command> [args...]
```

| Name | File (formats and paths unchanged) | Malformed or unreadable |
|---|---|---|
| `actionable-events` | `.dispatcher-state/<owner>/<repo>/actionable-events` (`DISPATCHER_STATE_DIR`) | the retry step sends nothing and leaves the file; a malformed *line* is dropped while valid lines are kept; a new event is delivered directly |
| `red-flow-notified` | `.dispatcher-state/<owner>/<repo>/red-flow-notified` (`DISPATCHER_STATE_DIR`; `sent` or `clear`) | `dispatcher-poll.sh` counts it as not sent and sends `red_flow_health` again; a failed write only logs a `[POLL] Warning:` and never stops the poll |
| `usage-sessions` | `.dispatcher-usage/sessions` (`YYYY-MM-DD:<count>`, `USAGE_LIMIT_STATE_DIR`) | **starts no session**: `[USAGE LIMIT ERROR]`, exit `2`. A file dated another day is the normal start of a new day: 0 sessions |
| `usage-notified` | `.dispatcher-usage/notified` (`YYYY-MM-DD`) | the notification is sent again |
| `allowance-hold` | `.dispatcher-allowance/hold.json` (`ALLOWANCE_STATE_DIR`) | the allowance check probes again |

- **`read`** never changes the file. Result words and exit codes: `ok`, `missing` (the name's empty value) exit `0`; `malformed`, `stale` (another day, for the two day files) exit `1`; `unreadable` (not a regular file, or it cannot be read) exit `3`. `read` prints `reason` (`not-a-file` or `read-failed`) for `unreadable`.
- **`write`** checks the data against the name's format, writes a temporary file, renames it into place and reads it back (`written`, exit `0`; `failed`, exit `1`, with one stderr line naming the file and the step). A path that is not a regular file, or a file that cannot be read, is moved aside to `<file>.unreadable` and never overwritten. A write stopped before the rename leaves the old file whole. `--dry-run` writes nothing and returns `dry-run`.
- **`read-pending`** finds the dispatcher's own evidence-pending comment through Block 2 and returns `none`, `ok` (with `payload`), `stale-head` (the payload was recorded for another head), `malformed` or `unreadable`. `write retry-pending` reads its payload through it.
- **Output:** one JSON line (`ok`, `block: "state"`, `operation`, `result`, `name`, `data` or `payload`, `error`); exit `2` is an unknown name or invalid arguments. The block adds no wait and no retry.
- The bash callers are thin shims: `load_state` and `save_state` in `dispatcher-notify-retry.sh`, `read_count`, `record`, `notify-due` and `mark-notified` in `dispatcher-usage-limit.sh`, and the hold in `dispatcher-allowance.sh`.

**One writer at a time (issue #1220).** Two processes of one dispatcher run (the short lane of #1221 beside a session) can read and write the same state at the same time; the lock makes every write and every read-modify-write one writer at a time.

- **`lock`** takes an exclusive advisory lock of the name (`fcntl.flock` on `<state file>.lock`, next to the state file), runs the command while holding it, releases it and exits with the command's exit code. The command inherits the lock descriptor, so the lock lasts until `lock` and its command have both ended: a killed `lock` process never frees the lock while its command can still write. Its stdout and stderr pass through unchanged. The five names and the `--repo` rule are those of `read` and `write`. No command, an unknown name or a missing `--repo` is exit `2`.
- **Bound:** a process waits at most `HPW_STATE_LOCK_WAIT_SECONDS` (whole seconds, default `120`; `0` means do not wait). When it cannot take the lock in that time, or cannot create or open the lock file, `lock` runs no command and writes no state. It writes one stderr line `[STATE] Error: cannot take the <name> state lock within <n> seconds`, prints one JSON line (`ok: false`, `operation: "lock"`, `result: "failed"`, `name`, `error`) and exits `4`. Exit codes `0`–`3` of `read`, `write` and `read-pending` keep their meaning.
- **Reentrant:** the command runs with `HPW_STATE_LOCKS_HELD` naming the held lock (`<name>@<owner/repo>` for the two per-repository names, `<name>` for the others). A `read`, `write` or `lock` of that name inside the command takes no second lock and never waits on itself. A lock of another name is taken as usual.
- **Every `write`** takes its name's lock, unless the caller holds it, around the temp file, rename and read-back. One that cannot take the lock is `failed` (exit `1`) with one `[STATE] Error: cannot write <name> state ...` line naming the lock, and it changes nothing. This covers the whole-value names `usage-notified`, `allowance-hold` and `red-flow-notified`. **`read`** takes no lock: the rename keeps every file whole.
- **Callers that hold the lock over a read-modify-write** re-run themselves under `lock` with the same arguments, guarded by `HPW_STATE_LOCKS_HELD`:

  | Caller | Held over | Lock not taken in the bound |
  |---|---|---|
  | `dispatcher-notify-retry.sh register` | load, de-duplicate by key, append, save | the event is delivered directly, as for a state that cannot be written: exit `0` on success, `[NOTIFY] Error: cannot record or deliver actionable event <key>` and exit `1` when that fails too |
  | `dispatcher-notify-retry.sh run` | the whole cycle: load, resolve, deliver, mark delivered or count a failed cycle, save | `[NOTIFY] Error:`, exit `1`, nothing sent (a failed save) |
  | `dispatcher-notify-retry.sh run --drain` | the same cycle | `[NOTIFY] Warning:`, exit `0`, nothing sent (an unreadable state) |
  | `dispatcher-usage-limit.sh record` | read the count, write count + 1 | `[USAGE LIMIT ERROR]`, exit `1`; `record_session_start` in `dispatcher-invoke.sh` starts no session |

  `--dry-run` takes no lock and writes nothing. `check`, `status`, `notify-due` and `mark-notified` keep their single read or single write (`mark-notified` is one locked `write`).
- **Platform:** `fcntl` exists only on POSIX. On Windows `state.py` still imports, and `lock` and the locked `write` run with no lock and no error (the dispatcher runs on Linux runners).

**Workflow rules** (`.github/workflows/dispatcher.yml`): every `actions/cache/save` key contains `${{ github.run_id }}-${{ github.run_attempt }}`, so a re-run never collides with the first attempt, and restores match by prefix, so the newest snapshot wins; every state save has `always()` in its `if:`, so it also runs after a failed or cancelled step; only the state writer (a scheduled run, or a run on the default branch) saves `.dispatcher-state`, and other refs run the poll, invoke, trigger-check and retry steps with `--dry-run`.

**Workflow steps are scripts.** Every `run:` in `dispatcher.yml` is one command: `bash scripts/dispatcher-workflow-step.sh <step>` (from `$HPW_START_DIR` for the steps after invoke, see the `hpw` pin above), or the pinned `npm install`. Like `dispatcher-invoke.sh`, the step script is one `{ ...; }; exit $?` group, so a session that changes it during the invoke step cannot change what that step runs. The step script holds the guard (`guard`), the state-writer rule (`scope`), the cache dates (`cache-date`, `cache-save-date`), `gh auth setup-git` (`git-auth`), the `--dry-run` and `--refine` choices (`poll`, `invoke`, `trigger-check`, `retry`, which scans the bookkeeping job's blockers before it delivers) and the usage-limit notification context (`usage-limit-notify`). The poll reports `next_issue`, `next_action`, `scheduler_result`, `evidence_pending` and `resumable` in its JSON; a failed read of the `evidence:pending` label counts as pending.

**Change check.** `scripts/dispatcher-change-check.sh` has the check id `saved-state`: outside the shims above it flags a redirect, `cp`, `mv`, `rm`, `cat`, `read <` or `mkdir` on a path under `.dispatcher-state`, `.dispatcher-usage` or `.dispatcher-allowance`, or on a variable named `*STATE_DIR`, `*STATE_FILE`, `HOLD_FILE`, `SESSIONS_FILE` or `NOTIFIED_FILE`. On `dispatcher.yml` it flags an `actions/cache/save` key without `github.run_attempt`, a cache save whose `if:` has no `always()`, and a `run:` step that calls `gh` directly.

### Conditional-read store (issue #801)

With `HPW_READ_STORE_DIR` set, `GhGateway` keeps the answers of `list_comments`, `list_open_issues` and `list_open_prs` between commands and runs. The `dispatch` job of `dispatcher.yml` sets it to `.dispatcher-state/read-store` under the workspace, so the existing cache restore and save steps carry it; the `board-status` job does not set it, and with the variable unset every read works as before and no file is written.

Each page of a list has one entry file (the request URL, the ETag, the next-page flag and the body, written through Block 3, `state.py`: temp file, rename, read-back). A read sends `If-None-Match` with the stored ETag; a 304 (`gh` exits `1` with status 304 on stdout) uses the stored body, a 200 replaces the entry. A page that holds 100 items is followed by a read of the next page, even when it answered 304. A missing, malformed, unreadable or other-URL entry is never used (the page is read without `If-None-Match`), and a store that cannot be written never fails a read. A failed read (not a 304) raises the same error as with the store off and changes no entry. An entry not used (a 200 or a 304) for 7 days is removed when the gateway writes the store. One writer at a time (issue #1220): each entry write uses its own temp name (`<entry>.json.<pid>.<random>.tmp`) and holds the lock file `<store dir>/.lock` around the temp write, rename, read-back and prune. It waits at most 5 seconds, because the store never fails a read. A write that cannot take the lock writes nothing, leaves no temp file and counts as a failed store write. The prune ignores the lock file. A 304 is one `calls` in `[API USAGE]` but does not lower GitHub's `remaining`.

## Slack Notifications

The dispatcher sends Slack notifications through `scripts/slack-notify.sh` for these events. There are no "story dispatched" or "closed" events: normal transitions are not notified.

| Event | Sent when | Retried |
|---|---|---|
| `decision_blocker` | a session left a `Type: decision` blocker, whether it failed or exited 0 (a first or fix-round `/implement`, or a `/review` of a Codex-implemented story, that leaves an Out of scope finding waiting for the PO's waiver) | yes |
| `po_blocker` | the dispatcher posted a blocker only the PO can resolve (issue #359): fix-round maximum, evidence retry given up, a failed or no-progress `/implement`, `/review` or `/merge`, or a PR that changes decision documents and waits for the PO's personal merge (issue #502, below); also every `Type: external` or `Type: resource` blocker the Codex review bookkeeping job posts (issue #393, found by the scan below) | yes |
| `failure_stop` | the failure that reaches `FAILED_SESSIONS_STOP_THRESHOLD` within 24 hours is recorded (issue #503, [Failure stop](#failure-stop)); a later run that finds the stop holding sends nothing | yes |
| `evidence_unwritable` | required merge or cleanup evidence has been missing for 15 minutes and the story's comments cannot be written, so #348's blocker cannot be posted (issue #372) | yes |
| `feature_closure_confirmation` | all stories of a Feature are Done, except the standing catch-all Feature (`catch_all.py`) | yes |
| `epic_closure_approval` | all Features of an Epic are Done, except the standing catch-all Epic (`catch_all.py`) | yes |
| `catch_all_wait` | a catch-all issue listed by `hpw dispatcher catch-all-age` as `unsorted`, `unanswered` or `waits-for-spec` first passes 5 days (more than 120 hours) in its wait (issue #1014, [command](commands/dispatcher-catch-all-age.md)); an `unanswered` placement question counts from its first delivery and is keyed by it (issue #1179); an unsent weekly row (`awaiting-delivery`, `missed-delivery`) queues none | yes, until the issue closes or the item leaves the list |
| `placement_list` | the placement step of `hpw dispatcher catch-all-age --queue` posted the week's list on the catch-all Feature's issue (issue #1171, [command](commands/dispatcher-catch-all-age.md)); fields `week`, `count`, `url`, `rows`, `instructions`, `next_step` | yes, until delivered; no rule resolves it, and the list comment on GitHub is the record |
| `catch_all_overdue` | the `unanswered` rows first delivered by one weekly placement list pass 5 days (more than 120 hours) since that list: one combined reminder per list instead of one `catch_all_wait` per row (issue #1180, [command](commands/dispatcher-catch-all-age.md)); fields `week`, `list_url`, `count`, `rows` (each `issue`, `title`, `url`, `days`, `since`), `next_step` (the `#<n>: Decision <letter>` reply on the catch-all Feature's issue) | yes, until no row of it is still `unanswered` in the age list |
| `placement_list_missed` | at least one weekly placement question is `missed-delivery` (no list within 168 hours of sorting): one warning per ISO week of the run, naming every missed row (issue #1180, [command](commands/dispatcher-catch-all-age.md)); fields `week`, `count`, `rows` (as above, `days` since sorting), `next_step` (the `/unblock` of the oldest missed row) | yes, until no row of it is still `missed-delivery` in the age list |
| `merge_hold_reminder` | the merge step held a ready PR under a [merge hold](#merge-hold) that has been on for at least 4 hours (issue #1226): one reminder per hold, keyed `merge_hold_reminder:<issue>:<since>`; fields `issue`, `issue_title`, `issue_url`, `since`, `hours`, `prs`, `next_step` (the terminal command `gh issue edit <issue> --repo <owner/repo> --remove-label merge-hold`, because only removing the label ends the hold) | yes, until the hold read no longer names that issue and `since` (the label is removed, also on a closed issue) |
| `red_flow_health` | the board turns Red (once per Red period, issue #596) | no queue: not recorded as sent after a failed delivery, so the next poll tries again while the board is Red; a change of the Red signal sends nothing and a long Red period gets no reminder |
| `budget_cap_reached` | every ready story is budget-blocked | no |
| `dispatcher_error` | the invoke run exited unexpectedly | no: the failing run is itself red |
| `dispatch_trigger_stopped` | the newest `workflow_dispatch` run of `dispatcher.yml` on `main` is more than 15 minutes old, or none exists (issue #339, [Dispatcher trigger](#dispatcher-trigger)) | yes, until a newer dispatched run exists |

`decision_blocker` is never sent for a trusted catch-all sort blocker with `Delivery: weekly list` (issue #1172): the weekly placement list (`placement_list`) delivers its question, and the issue counts as sorted and is not refined while the blocker is open.

**Retry of notifications that need PO action (issue #295).** `dispatcher-invoke.sh` queues `decision_blocker`, `po_blocker`, `evidence_unwritable`, `feature_closure_confirmation` and `epic_closure_approval`, and `scripts/dispatcher-trigger-check.sh` queues `dispatch_trigger_stopped` (issue #339; it is resolved when a newer dispatched run exists, uses issue `0` and never posts an issue comment, so a persistent delivery failure only turns the run red), in `$DISPATCHER_STATE_DIR/<owner>/<repo>/actionable-events` (restored and saved by the `actions/cache` steps of [Dispatcher state cache](#dispatcher-state-cache)). The workflow step **Retry actionable Slack notifications** first runs `scripts/dispatcher-notify-retry.sh scan-job-blockers` (issue #393) and then `scripts/dispatcher-notify-retry.sh run`. The scan registers one `po_blocker` event for the latest `Type: external` or `Type: resource` blocker that the `codex-review-bookkeeping` job posted on the story of each open non-draft PR (the `## Blocked Declaration` heading, the job's `Declared by:` line and its hidden marker with `action=blocker-external` or `action=blocker-resource`, read from the job's own constants) unless a later standalone `/unblock` line from the PO lifts it or the story is closed; the key uses the declaration's `created_at`, so a declaration is queued once and a later one is a new event. A failed read of a PR, story or its comments skips that story with a `[NOTIFY] Warning:` and never prevents `run`; under `--dry-run` it only logs `[DRY RUN] Would register actionable event`. The `run` half runs on every cycle, also when no story is ready or resumable, sends each undelivered event and records it as delivered only after `slack-notify.sh` exits 0. A delivered event is not sent again while it stays unresolved. An event stops being retried, even if it was never delivered, when it is resolved: a decision blocker or `po_blocker` by a `/unblock` line from the PO after the declaration or by closing the issue, `failure_stop` only by a standalone `/unblock` line from the PO after the stop comment, read from the issue's comments also when the issue is closed (a closed issue neither ends the stop nor drops its alert, issue #1107; comments that cannot be read keep the event), a closure event by closing the Feature or Epic, `evidence_unwritable` when the evidence is posted by the dispatcher's own account or #348's give-up blocker for the item is on the story (a closed story does not resolve it, because the cleanup case concerns a story that is already `Done`). A new decision blocker or `po_blocker` on the same issue is a new event (the key is the `created_at` of the declaration comment). `po_blocker` is queued by `post_blocker_once` and `post_mid_cycle_blocker` for every `Type: resource` or `Type: external` blocker the dispatcher posts; `Type: conflict` blockers (WIP limit, file overlap) clear on their own and send nothing. After a session that exits 0 the event is queued only while the blocker is open, that is, no later PO comment has a line that is exactly `/unblock` (the rule of `docs/PROJECT-STATUS.md`, Decision blockers); the state de-duplicates a re-run over the same declaration (issue #357). A trusted catch-all sort blocker with `Delivery: weekly list` queues no `decision_blocker` event, after a failed session or one that exited 0 (`hpw dispatcher notify decision-blocker` prints `event: null`, issue #1172): the weekly placement list on the catch-all Feature delivers it, and the issue still counts as sorted and is not refined while the blocker is open (`open-decision-blocker`). A sort blocker with `Delivery: immediate — …`, with no `Delivery:` line (posted before #1172) or with any other value, and every other decision blocker, queue the event as before; an event queued before #1172 is delivered as before. A blocker the dispatcher does not post again because its marker still holds queues no second event. Before `dispatcher-invoke.sh` chains to the next story, and after each story the resume pass handles (the merge step, fix rounds, pending hand-offs, the review step; issue #349), it makes one extra delivery attempt (`run --drain`), so an alert is not held back by the chained or later resumed sessions or by the `/implement` session that follows the resume pass; that attempt records a success but never counts a failure. If the state file cannot be written, `register` delivers the event synchronously instead and exits non-zero when that fails too, and the retry step ends the run red with an `[NOTIFY] Error:` line. A state file that exists as a regular file but cannot be read (issue #352) is never overwritten or removed, because the events in it stay recoverable: `run` sends nothing, leaves the file unchanged, writes an `[NOTIFY] Error:` line and exits 1; `run --drain` writes a `[NOTIFY] Warning:` line and exits 0; `register` delivers the event directly (exit 0 on success, 1 on failure) and writes no state file. Once the file is readable again the next `run` delivers what it holds. When `register` exits non-zero, `dispatcher-invoke.sh` carries on with its loop, writes an `Error:` line naming the event type and issue number, and exits 1 at its end, also across a chained `exec`; this is not reported as `dispatcher_error`. The steps after the invoke step (usage-limit notice, session-state save, retry, state save) still run. The `.dispatcher-state` cache is also saved when the job is cancelled, so an event queued during the invoke step survives; the save keeps its guards (enabled, successful poll, default-branch state writer). `catch_all_wait` is queued by the retry step's `hpw dispatcher catch-all-age --queue` (issue #1014), keyed `catch_all_wait:<issue>:<since>`, so a later run queues no second event and a new wait on the issue is a new event; it is dropped when the issue is closed or when the cycle's one `hpw dispatcher catch-all-age --json` read (made only while such an event exists) is `listed` or `none` and lists no item with that issue and `since`, and an `unreadable` answer or a failed command leaves it queued. `placement_list` is queued by the same run's placement step (issue #1171) with `--issue <CATCH_ALL_FEATURE> --since <ISO week>`, keyed `placement_list:<feature>:<week>`, once per week (every later cycle of the week registers the same key again, which adds no second record and retries a failed registration); no rule resolves it, so the state only de-duplicates the Slack send. The same `--queue` run queues `catch_all_overdue` (issue #1180) with `--issue <CATCH_ALL_FEATURE> --since <list week>`, keyed `catch_all_overdue:<feature>:<list week>`, once for the `unanswered` rows a list delivered first, so a later run, a later list naming the same rows or an answer to some rows adds no second event; and `placement_list_missed` with `--since <ISO week of the run>`, keyed `placement_list_missed:<feature>:<YYYY-Www>`, once per week while a row is `missed-delivery`, so a row still missed next week gets that week's event. Both are resolved in the `catch_all_wait` branch against the same one read: dropped when it is `listed` or `none` and lists none of the context's `rows` (by `issue` and `since`) and none of their issues is `unreadable`; an `unreadable` answer, a failed command or a context without rows leaves them queued. `merge_hold_reminder` is queued by `hpw dispatcher merge-step merge` for a `held` outcome whose hold has been on for 4 hours (issue #1226; a failed registration prints a `[NOTIFY] Warning:` and the outcome stays `held`) and is dropped, delivered or not, when the run's one `hpw dispatcher merge-step hold --json` read is `clear`, or `held` with no hold whose `issue` and `since` equal the record's; an `unreadable`, unparseable or failed read, or a hold on the issue with `since` `unknown`, keeps it, and a closed issue does not drop it because its label still holds.

**Bound and red run.** A failed delivery never aborts the dispatcher; the step exits 0 and retries on the next cycle. After 3 failed cycles in a row (about 15 minutes) the step exits 1, so the run ends red, and one comment is posted on the affected issue naming the event and the first failed attempt. Later failing cycles stay red but add no comment, and Slack still receives the message when it recovers. Missing state starts empty; in a malformed state file only the malformed lines are dropped and valid records are kept; a state file that exists but cannot be read is left unchanged and makes `run` red (see above). Under `--dry-run` nothing is sent, recorded or commented. A manual run on a non-default ref only reports what it would send; an event queued in such a run is not saved and is not delivered.

To enable notifications, add `SLACK_WEBHOOK_URL` as a **repository secret** (not a variable):

`https://github.com/<owner>/<repo>/settings/secrets/actions`

| Secret | Required value |
|---|---|
| `SLACK_WEBHOOK_URL` | Incoming webhook URL from your Slack app (format: `https://hooks.slack.com/services/...`) |

The dispatcher workflow passes this secret to the shell environment automatically — no changes to workflow files are needed beyond what is already wired.

**If the secret is absent or invalid**, `slack-notify.sh` exits with code 1 and a missing webhook never aborts the dispatch work. The non-retried notifications (`budget_cap_reached`, `dispatcher_error`) fail silently and the run continues normally. The retried actionable events stay queued: after 3 failed cycles in a row the **Retry actionable Slack notifications** step turns the run red and comments once on the affected issue, until the secret is fixed.

`.github/workflows/codex-review-bookkeeping.yml` also reads `SLACK_WEBHOOK_URL`, in its notify step only, to send a `dispatcher_error` message when a bookkeeping run fails (at most one a day while the failure lasts; see `HEADLESS-PR-WORKFLOW.md` → "Codex review loop"). A missing secret there is a warning, not a failure of its own.

For local development, copy `.env.example` to `.env` and set your webhook URL there. `.env` is listed in `.gitignore` and must not be committed.

### Dispatcher trigger

The decision is ADR-013: a hosted scheduler starts `dispatcher.yml` every five minutes through `workflow_dispatch` on `main`, with a fine-grained token of the PO limited to this repository and **Actions: Read and write**; the cron in the workflow is the backup. `scripts/dispatcher-trigger-check.sh` queues `dispatch_trigger_stopped` (issue #339) when the newest dispatched run is more than 15 minutes old or none exists.

The Slack message "Dispatcher trigger stopped" carries the PO's next step (issue #890), rendered by `hpw next-step render` in its number-less terminal form, because the event concerns no issue or PR: `Next step: run `gh run list --workflow dispatcher.yml --branch main --event workflow_dispatch --limit 5` in a terminal; then <what the result shows and when the alert clears>.` The message links here for the fix: check that the scheduler is running and that its token has not expired or lost the **Actions: Read and write** permission, then rotate the token or change the setting. When the next step cannot be rendered, the alert is still queued and the message names the check command only.

### Dispatcher state cache

GitHub-hosted runners are ephemeral, so `.github/workflows/dispatcher.yml` persists `.dispatcher-state/` (the `actionable-events` state above and `red-flow-notified`, which keeps `dispatcher-poll.sh` from repeating `red_flow_health` while the board stays Red) with `actions/cache`. The step names come from issue #257, when the cache held the retired refinement-notification state (issue #474):

1. **Restore refinement notification state** runs before **Run dispatcher poll** on every enabled run. Its `dispatcher-state-` prefix restores the most recently saved snapshot.
2. **Save poll notification state** and **Save refinement notification state** save it on every enabled default-branch run after a successful poll. Cache entries are immutable, so each save uses a unique key with `<run_id>-<run_attempt>`.
3. **Default branch only writes state.** Actions caches are scoped by ref, so **Resolve notification state scope** marks every scheduled run, and every manual run dispatched on the default branch, as the state writer. A manual `workflow_dispatch` on any other ref restores the default-branch snapshot and runs the poll, invoke, trigger-check and retry steps with `--dry-run`; the save steps are skipped.
4. A workflow-level `concurrency` group (`dispatcher-<owner>/<repo>`, `cancel-in-progress: false`) serializes scheduled and manual runs, so no two runs read the same snapshot and race to write it.
5. **The snapshot has one writer:** the `dispatch` job, under that unchanged concurrency group. Inside the job, processes that share the state files take the [state lock](#saved-state--hpw-dispatcher-state) (issue #1220). The lock files (`<state file>.lock`, `<store dir>/.lock`) live in the state directories the snapshot already carries. A restored lock file is harmless: an `flock` on a file nobody holds is taken at once.

**Interim mechanism:** this cache exists only because the dispatcher runs on ephemeral GitHub-hosted runners. #259 moves the dispatcher to persistent infrastructure, where local disk supersedes the cache steps.

---

## Executable Issue Types in the Invoke Loop

Only Stories, Tasks, and Bugs are executable units for `/implement`. Before executor-label routing, `scripts/dispatcher-invoke.sh` classifies every story the [scheduler](#scheduler-new-work-from-github-facts) chose for `/implement`, or `--issue` named (issue #256):

| Type metadata | Result |
|---|---|
| Exactly one `type:story`, `type:task`, or `type:bug` label | Executable |
| No `type:` label, native GitHub issue type `Story`, `Task`, or `Bug` | Executable (the native type is only a fallback) |
| `type:epic`, `type:feature`, any other `type:` label, more than one `type:` label, another native type, or no type at all | Non-executable |

Type is never inferred from the title or from an `executor:` label. A non-executable candidate is not treated as fatal. The dispatcher:

- writes one warning to stderr naming the issue and its detected, missing, or unsupported type
- excludes the item from reselection for the rest of the run
- continues to the next ready item:

```
Warning: #<N> is not an executable Story, Task, or Bug (detected type: type:epic); skipping it for this run and continuing selection.
```

If no executable item remains, the run exits `0` and invokes no executor. `--dry-run` makes the same skip decisions without any executor invocation or GitHub mutation.

This skip applies only to the item's type. A Story, Task, or Bug with a missing or unrecognised `executor:` label is still a fatal configuration error (non-zero exit), and the error lists the supported labels:

```
       Add one of: executor:claude-code-haiku, executor:claude-code-opus, executor:claude-code-sonnet, executor:codex
```

The invoke step applies the type guard to the story the scheduler chose.

---

## Usage Limit Check in the Invoke Loop

Every session start goes through `invoke_executor_command()`. It calls `check_usage_limit` first (see [Usage limit](#usage-limit)), then `check_subscription_allowance`, and counts the session with `record_session_start` just before it starts. A fix round is an `/implement` session and counts like any other.

Under `--dry-run` the check is logged and nothing is counted or sent:

```
[DRY RUN] Would check usage limit before /<step>
```

---

## Subscription allowance and reserve

Before every model session start (`/implement` and `/review`), the dispatcher runs `scripts/dispatcher-allowance.sh` (issue #317, ADR-012). The script reads how much of the PO's five-hour and weekly Claude subscription allowance is left. A session starts only when **both** windows are at or above the reserve the PO has set. When the allowance cannot be read, nothing starts.

### Reserve variables

Set these as repository variables under **Settings → Secrets and variables → Actions → Variables**:

`https://github.com/<owner>/<repo>/settings/variables/actions`

| Variable | Valid values | Default |
|---|---|---|
| `RESERVE_FIVE_HOUR_PERCENT` | whole number `0`–`100` | `10` |
| `RESERVE_WEEKLY_PERCENT` | whole number `0`–`100` | `20` |

- The reserve is the share of each window, in percent, that autonomous work must leave untouched. Remaining share = (1 − `utilization`) × 100. A start needs remaining ≥ reserve in both windows; equality is a start.
- An unset or empty variable uses the default. GitHub passes an unset `vars.X` as an empty string.
- Any other value (`abc`, `-1`, `101`, `10%`, `7.5`) is an `[ALLOWANCE ERROR]` that names the variable and the value. No probe runs.
- A change applies on the next poll that finds work. No code change is needed. A hold written under the old values is ignored.

### Subscription token — `CLAUDE_CODE_OAUTH_TOKEN`

The probe signs in with the repository secret `CLAUDE_CODE_OAUTH_TOKEN`, an OAuth token for the PO's subscription created with `claude setup-token`.

- Save the secret with nothing before or after the token. The scripts remove every whitespace character before use, but a token with stray characters inside it is rejected with `401 OAuth access token is invalid`, which does not name the cause.
- The current token was created on 2026-10-08 and lasts one year. Renew it before 2027-10-08 by running `claude setup-token` again and replacing the secret.
- The script and the dispatcher log only the token's presence and its length after whitespace removal, never its value.

### The probe

One Claude Code turn on Haiku, with no tools, a fixed short prompt, and the repository's instructions left out (it runs from an empty temporary directory):

```
claude -p "Reply with the single word OK." --model haiku --tools "" --strict-mcp-config \
  --no-session-persistence --output-format stream-json --verbose
```

- `--bare` is never used: bare mode ignores the OAuth token (ADR-012 → Candidate B).
- Every variable whose name starts with `ANTHROPIC_` is removed from the probe's environment by `scripts/lib/claude-session.sh`, the helper the sessions use too (issue #314). If the init message does not report `apiKeySource: "none"`, the result is an error, so the probe can never bill a metered key.
- The probe times out after 120 seconds (override with `ALLOWANCE_PROBE_TIMEOUT`).
- The script reads `rate_limit_info.unifiedWindows.five_hour` and `.seven_day` (`utilization`, `resetsAt`) and `rate_limit_info.overageStatus` from the `rate_limit_event` line. Anthropic does not document `unifiedWindows`.

### Pinned Claude Code version

`.github/workflows/dispatcher.yml` installs Claude Code in the "Install Claude Code" step, only when the poll found work:

```
npm install -g @anthropic-ai/claude-code@2.1.296
```

The pin keeps the undocumented event shape stable. Every Claude session runs on the same install (issue #314), so the pin also fixes the session flags and what the model aliases mean. To change the version, edit that step, then run the dispatcher once with `workflow_dispatch` and check that the `[RESERVE]` line still shows both windows and the `[SESSION]` line shows `success` and `apiKeySource none`. `tests/test_dispatcher_workflow_allowance.py` checks that the version here matches the workflow.

### Outcomes and log lines

| Exit | Decision | Log line (stderr of the script) | Dispatcher behavior |
|---|---|---|---|
| `0` | `start` | `[RESERVE] five-hour 79% left (reserve 10%), weekly 71% left (reserve 20%) — start` | The session starts. |
| `1` | `refuse` | `[RESERVE SKIP] weekly 15% left, below reserve 20%; resets 2026-10-14T08:00Z` or `[RESERVE HOLD] below reserve until 2026-10-14T08:00Z; not probing` | Before `/implement`: no session, no comment, no board write; the scheduler may choose the story again on a later poll, and the run exits 0. Before `/review`: no session, one comment on the story that names the step, the window, the share left, the reserve and the reset time, and the run exits 0. The comment is not posted again while it is already the story's newest comment for that step. |
| `2` | `error` | `[ALLOWANCE ERROR] <reason> — starting nothing` | No session. The job fails, without a `dispatcher_error` Slack message. After `/implement`, the story gets the same comment with the reason. |

A probe that is itself stopped by a usage limit (result error `rate_limit`) with no readable `rate_limit_event` is a `refuse`, not an `error`. An `overageStatus` other than `"rejected"` is an `error`: usage credits look turned on, so a session could be billed past the limit.

A refusal partway through a cycle leaves the story at its current step. A story in the merge step is not affected: its `/merge` is a script and never checks the allowance (issues #293, #264). A refusal or an error before a fix round writes nothing: no comment is posted, and the fix round is tried again on a later run, before new work. For `/review` a later poll tries the step again once the allowance allows it. `/merge` and `/cleanup` are script-only and are never refused or held by the allowance (issue #264). Under `--dry-run`, the dispatcher logs `[DRY RUN] Would check subscription allowance before /<step>` and does not run the script.

The script prints exactly one JSON object on stdout in every exit path:

```json
{
  "decision": "start | refuse | error",
  "source": "probe | hold | none",
  "reason": "string; empty on start",
  "five_hour": { "utilization": 0.21, "remaining_percent": 79, "reserve_percent": 10, "resets_at": "2026-10-10T15:00:00Z" },
  "weekly":    { "utilization": 0.29, "remaining_percent": 71, "reserve_percent": 20, "resets_at": "2026-10-14T08:00:00Z" },
  "api_key_source": "none",
  "overage_status": "rejected"
}
```

Values that were not read are `null`. `remaining_percent` is rounded down for display (and shown as `0` when utilization is above 1); the decision uses the unrounded value.

### The hold

A refusal from a probe writes `.dispatcher-allowance/hold.json` (override with `ALLOWANCE_STATE_DIR`) with `until` set to the latest reset time among the windows below the reserve, and the two reserve values in force. Until that time, and while both reserve values are unchanged, the script refuses with `source: "hold"` and does not run Claude Code. The remaining share only goes up at a reset, so no chance to start is lost. A missing, unreadable or malformed hold file means the script probes; it never means a start without a probe.

The hold lives in the same `actions/cache` entry as the usage limit's session count, whose key changes every UTC day. A hold therefore lasts at most until the next UTC day; after that, one probe re-creates it.

### A repeated `[ALLOWANCE ERROR]`

An `[ALLOWANCE ERROR]` on every poll with work most likely means the undocumented `rate_limit_event` shape has changed, or the token has expired. Each such run fails visibly in Actions (and in GitHub's failed-run email) but sends no Slack message. The remedy is to set `DISPATCHER_ENABLED=false`, read the reason in the log, and either renew the token or revisit ADR-012.

## Refinement sessions

`bash scripts/dispatcher-invoke.sh --repo <owner/repo> --refine <n> [--dry-run]` starts one refinement session for issue `<n>` (issue #319, ADR-012, Feature #460 criterion F2.5). It runs `.claude/commands/refine.md` with `$ARGUMENTS` set to `<n>` through `invoke_executor_command()`, so the token cleaning, the `ANTHROPIC_*` scrub, `CLAUDE_SESSION_ARGS`, the session count and the log lines are the implementation session's. `<n>` must be a positive whole number; `--refine` cannot be combined with `--issue` or `--resume` (exit `1`, nothing starts).

**How it starts.** In the scheduled run a `refine #N` decision of the [scheduler](#scheduler-new-work-from-github-facts) starts it, after the work in flight (issue #474), and the run ends after the session. A manual run also starts it: **Actions → Dispatcher → Run workflow**, with the input `refine_issue` set to the issue number. With `refine_issue` set the run passes the guard, installs Claude Code, restores the session state cache and runs only `dispatcher-invoke.sh --refine <refine_issue>` in the "Run dispatcher invoke" step, whatever the poll found; the usage-limit notification step is unchanged. With `refine_issue` empty the run is as before.

**Tier.** The model comes from the issue's type, not from its `executor:` label: `type:epic` and `type:feature` run on `opus`, every other issue (`type:story`, `type:task`, `type:bug`, or no `type:` label) on `sonnet`. The rule is fixed in `refine_executor_label()`; there is no repository variable for it.

**Gates, reused.** The pause switch (`DISPATCHER_ENABLED` not `true`: the workflow guard starts nothing, also with `refine_issue` set), the usage limit ([Usage limit](#usage-limit): a refinement session counts once, when it starts) and the allowance check ([Subscription allowance and reserve](#subscription-allowance-and-reserve): below the reserve in either window, no session starts). A refused start posts the same one comment on the issue as for `/review` and exits as for any session.

**One session, no branch.** The mode starts exactly one model session and then exits: no resume pass, no `/implement`, no `/review`, no `/merge`, no `/cleanup`, no chained story. The dispatcher runs no `git push`, no `git checkout -b` and no `gh pr create` and writes no board status; the board writer shows the issue's status from its facts. The workflow's `concurrency` group still serializes runs.

**Outcomes and log lines.**

| Outcome | Run | Written |
|---|---|---|
| Session finished (`result` success) | exit `0`, `[REFINE] #<n>: /refine finished` | if the session left an open decision blocker, one `decision_blocker` event (as after `/implement`) |
| Provider usage limit (`rate_limit`) | exit `0`, `[SESSION RATE LIMIT] /refine #<n> ...` | one `## Paused at a provider usage limit` comment with step `/refine <n>`; no board write, no `dispatcher_error`; a later `--refine <n>` starts a new session from the issue as it is |
| Failed session, wall-clock stop or 401 | exit `1`, `[SESSION ERROR]` line | the failure blocker and `po_blocker` event of a failed `/implement`; the 401 text is the same (run `claude setup-token` again and save the secret with nothing before or after it) |

`[REFINE] #<n>: starting /refine on <model>` is logged before the gates run. `--dry-run` prints `[DRY RUN] Would start Claude Code (<model>) on the subscription for /refine <n>` and starts nothing.

**After `/unblock`.** A refinement decision blocker answered with a standalone `/unblock` line is resumed by a fresh `--refine <n>` session that reads the answer (`refine.md` → Tech Lead rules → Resume after `/unblock`). The mode posts no CLAIM or CONFIRM marker and moves nothing. Deciding when that session is due is #473.

## Catch-all sort sessions

A `sort #N` decision of the [scheduler](#scheduler-new-work-from-github-facts) (issue #999, Feature #909 → F13.3) starts one sort-only session: `.claude/commands/catch-all-sort.md` with `$ARGUMENTS` set to `<n>`, through `invoke_executor_command()` on `claude-code-sonnet`, whatever the issue's `executor:` label. It shares `run_session_then_end()` with the refinement session, so the failure stop, the usage limit, the allowance reserve, the session count, the pause at a provider usage limit and the failed-session blocker are the same as for [Refinement sessions](#refinement-sessions). The run ends after the session, with no chained session. There is no manual input for it.

The run log has `Scheduler: sort #<n>; one catch-all sort session, then the run ends.`, then `[SORT] #<n>: starting /catch-all-sort on <model>` and, after a successful session, `[SORT] #<n>: /catch-all-sort finished`. A failed session posts the failure blocker of a failed `/refine` with step `/catch-all-sort` and exits `1`. `--dry-run` prints `[DRY RUN] Would start Claude Code (sonnet) on the subscription for /catch-all-sort <n>` and starts nothing. The session writes the sort entry or a decision blocker; until it does, the next run chooses the same issue again.

## Pause at a provider usage limit

A session stopped by the subscription's provider usage limit (issue #316, ADR-012) is not a failure and needs no PO action: the limit ends by itself at the reset.

**Detection.** `claude_limit_stop` in `scripts/lib/claude-session.sh` asks `hpw dispatcher usage-gate limit-stop`, whose rule (`limit_stop` in `usage_gate.py`) decides it from the session's stream: a final `result` that is not a success (`is_error` true or `subtype` not `success`) and has `rate_limit` or `rate_limit_error` in `error`, `subtype`, `error_type` or `error_category`, or `api_error_status` 429; or a `rate_limit_event` with `rate_limit_info.status` `rejected` when the stream has no successful result. Everything else (non-zero exit without a limit signal, wall-clock bound, 401, `apiKeySource` not `none`, missing `result`) stays a session error with the mid-cycle blocker. `run_claude_code_session()` returns `75` for a limit stop and sets `CLAUDE_LIMIT_RESET_TS` to the reset time in Unix seconds (`rate_limit_info.resetsAt`, else the latest `unifiedWindows.*.resetsAt` at utilization 1 or more), or to an empty string. `invoke_executor_command()` passes the code through.

**Placement.** The run exits `0` and starts no other session.

| Session | Story afterwards | Written |
|---|---|---|
| New `/implement` (Step E1) or the continue step | no board write; the next start continues on the existing branch and PR | the story branch's unpushed commits are pushed first ([push](#push-of-a-stopped-sessions-commits)), then the pause record |
| Fix round, no new head | no board write; the same round starts again on a later poll | the pause record; no fix-round attempt marker, no merge-owner marker |
| Fix round that pushed a new head (issues #446, #447) | handed off, the Codex review requested for the new head (the bookkeeping job posts a missing review request); no board write | in the same run: the merge-owner marker for the new head, the usual hand-off, then the pause record saying the head was handed off; no fix-round attempt marker, nothing read back later; the dispatcher posts no review request itself |
| Fix round that pushed a new head while the PR is still a draft (issue #446) | no board write | the pause record says the head is not ready for review; no merge-owner marker, no hand-off, no blocker (a draft PR is outside the missing-merge-owner rule) |
| `/review` of a Codex-implemented PR | no board write | the pause record; no per-head review attempt marker |
| Conflict round | no board write; the next run decides from the PR ([conflict round](DISPATCHER-REVIEW-LOOP.md#conflict-round)) | the pause record with step `conflict round`, for the PO only; no marker |

No `## Blocked Declaration` is posted, no Slack message is sent and no actionable event is registered.

**The record.** One comment headed `## Paused at a provider usage limit` names the step and target, the branch, the PR number and head SHA (or `no PR yet`), the reset time in UTC (or `unknown — the dispatcher checks the allowance on every poll`), what the dispatcher pushed when the session stopped (a Step E1 or continue session) or the commits the runner had not pushed (a fix round, `/review`, a conflict round) and whether it had uncommitted changes, what the dispatcher does next, and "No PO action is needed." It is not posted again while it is the story's newest comment for the same step and PR head. The run log has one `[SESSION RATE LIMIT]` line.

**Restart.** There is no timer. The usage limit check and the allowance check with its hold refuse every start until the window has reset, and a restart is counted by the usage limit like any session, which bounds a loop of limit stops. `/implement` continues on an existing branch for the story, with or without a PR (`.claude/commands/implement.md` steps 9 and 10). For a story with a draft PR, the fact that makes the next start continue is the pause record itself: while it is the story's newest pause record, is the dispatcher's, names step `/implement <n>` and the PR's current head, the in-flight plan lists the draft under `continue` with reason `paused`, whatever the head's `pytest` check ([Continuing a draft PR](DISPATCHER-REVIEW-LOOP.md#continuing-a-draft-pr), issue #798). After a session that ran, the `continue-attempt` marker holds that head; a refused start or a new pause writes none. A continued session that stops at the limit again records an `/implement` pause, not a fix round's, for the head it left (the pause rule's `continue_session` fact, while the PR is still a draft; a continue that left the PR Ready for review is handed off like a fix round), so the next reset continues the draft again.

**What is lost.** Only commits the session pushed survive: the next runner is fresh. After a Step E1 or continue session the dispatcher pushes the commits (see [Push of a stopped session's commits](#push-of-a-stopped-sessions-commits)); it never commits the working tree, so half-done uncommitted changes never reach the PR. After a fix round, a `/review` or a conflict round it pushes nothing, and the record counts what was not pushed.

### Push of a stopped session's commits

Issue #511 (spec #160 → E11, F1.9). A dispatcher `/implement` session at Step E1 or the continue step that stops with an error (`invoke_executor_command` returns non-zero) or at a usage limit (`CLAUDE_LIMIT_STOP_RC`) has its unpushed story-branch commits pushed by `push_stopped_session_commits` in `scripts/dispatcher-invoke.sh`, before the failure blocker or the pause record is written, so both name the result.

- **What runs.** An ordinary `git push origin HEAD` (`git push -u origin HEAD` when the branch has no remote branch yet). No force, no rebase, no commit, no retry. The count is the commits ahead of `@{upstream}`, or of `origin/main` when there is no remote branch. A branch with no PR yet is pushed like any other; the next `/implement` continues on it.
- **When it does not run.** Only the checked-out branch is pushed, and only when its name carries `issue-<n>` for the story (never `main`, never a detached HEAD): otherwise nothing is pushed and the record says `no story branch checked out; nothing pushed`. A fix round, a `/review` and a conflict round get no push. The `draft` outcome after `/implement` (also a draft that conflicts with main, issue #813) also runs the push in `hand_off_to_codex_review_loop`, before its blocker is posted, so the blocker's `State of in-progress work:` carries the same result; the push changes neither the exit code nor the failed-session count.
- **Result texts.** `N commit(s) pushed`, `none pending` (no push is attempted), `push failed: <cause>; N commit(s) not on the remote`, `no story branch checked out; nothing pushed`. The run log has one `[SESSION PUSH] #<n>: ...` line. A failed push changes neither the exit code, nor the failed-session count, nor the existence of the blocker.
- **Records.** The failure blocker's `State of in-progress work:` line carries the result, the branch, the head after the push and whether there were uncommitted changes (named, never committed or pushed). The pause record's line is `- Pushed when the session stopped: <result>, <dirty-tree text>`. When commits were pushed, both say that `pytest` was not run on the pushed head and that a draft PR with a red or missing `pytest` check is the normal state during implementation. A usage-limit stop is still not a failed session.
- **Merge owner.** A pushed head is the dispatcher's own work: after an error stop `record_failed_session_owner` records it, and after a usage-limit stop that pushed commits it is called too, so a continued session that pushes nothing new still reaches the merge. The continue attempt marker still names the head the session started from, and the failure blocker still holds the story until the PO's `/unblock`.

## The dispatcher script is read completely before any session starts

bash reads a script from the file in pieces, so a session that rewrites `scripts/dispatcher-invoke.sh` while the run waits for it (any story that changes the dispatcher does) could make the run resume in the middle of a line (issue #345). The whole body of the script is therefore one brace group closed by `}; exit $?` on a single line: bash parses it completely before the first session starts, and nothing is read from the file afterwards. Keep it that way: no code after the group.

The whole run uses the code it started with (issue #1038, spec #1034 → Decisions "Godkänd kod under hela körningen"): the restart for the next story runs `scripts/dispatcher-invoke.sh` of the run's copy of its start commit, not the checkout's file, so a merged change takes effect from the next run and a story branch's unmerged code never runs. The other files are safe for the same reason: the `scripts/lib/*.sh` libraries are sourced once at start from `SCRIPT_DIR`, and `dispatcher-merge.sh`, `dispatcher-cleanup.sh`, `dispatcher-usage-limit.sh`, `dispatcher-allowance.sh`, `dispatcher-notify-retry.sh`, `slack-notify.sh`, `merge-gate-summary` and `hpw` run as separate processes from the same copy (see the `hpw` pin above). Any new script the dispatcher sources or starts takes its path from `SCRIPT_DIR`, never from `REPO_ROOT` or `$PWD`.
