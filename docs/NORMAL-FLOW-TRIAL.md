# Normal-flow trial

This document publishes the rules of the normal-flow trial of Epic #160 (spec #160 → Normal-flow trial, criterion E1) and how each dispatcher `/implement` start is recorded (issue #811). The recorder is `hpw dispatcher trial record` (`src/headless_pr_workflow/dispatcher/trial.py`); `scripts/dispatcher-invoke.sh` calls it in `invoke_executor_command` right before every `/implement` session starts.

The recorder only records the dispatcher's choice. It never changes which story starts, and it never skips a story: a story that fails a check still starts, and its start is recorded as an exclusion.

## Checks

A start is **eligible** when every check passes. Otherwise it is **excluded**, and the record names every failing check. Each check has a stable id; the record carries the id, `pass` or `fail`, and the evidence.

| Check id | Passes when | Evidence in the record |
|---|---|---|
| `ready-to-implement` | A first start (Step E1) of a story the scheduler took as ready to implement; or a later round (`resume`: a fix or continue round; `conflict`: a conflict round) of a story this trial already recorded as eligible | The round, and the sequence number of the eligible record |
| `no-open-hard-dependency` | Every issue under `Hard depends on:` in the story's `## Dependencies` is closed | `no hard dependency`, the closed issues, or the open ones |
| `size-gate` | `scripts/refine-check` passes for the story (the refinement size rules) | The `refine-check` exit code and its failing check ids |
| `session-fit` | The story has a `Session fit: <reason>` line in its body, or in its latest refine Session Summary | The reason, or `no session-fit reason` |
| `allowance` | The GitHub and subscription allowance and reserve check (the usage gate) let the start go ahead | The usage gate's action |
| `dispatcher-enabled` | `DISPATCHER_ENABLED` is `true` | The value; the dispatch step runs only behind the guard step's `DISPATCHER_ENABLED == true`, so unset there reads as `true` |
| `no-po-action-pending` | The story has no open Blocked Declaration and its `## Decisions` plan no PO decision-document merge (`Decision-document PR: PO merge`) | The open blocker, the planned merge, or that there is none |

A fact that cannot be read fails its check, with the cause as its evidence. The refine commands for a story, a task and a bug ask for the `Session fit:` line.

## Bounds

The record carries the configured session bounds in force at the start: `AGENT_MAX_TURNS` (the turn limit) and `AGENT_MAX_WALLCLOCK_SECONDS` (the wall-clock budget of the job). See [DISPATCHER-CONFIG.md](DISPATCHER-CONFIG.md) → Bounds.

## Trial id

The trial id is `nft-` followed by a hash of the rules version, the check ids with their rules, and the two bounds. A changed rule or a changed bound therefore starts a new trial id. Before the first record of a trial id, the recorder posts one **rules record** on #160:

```text
## Normal-flow trial rules
<!-- hpw:dispatcher action=trial-rules trial=<id> turns=<AGENT_MAX_TURNS> wallclock=<AGENT_MAX_WALLCLOCK_SECONDS> -->
```

followed by the bounds and a table of every check id and its rule.

## Record format

Each `/implement` start gets one **start record**, a comment on #160 written by the dispatcher's account, before the session starts:

```text
## Normal-flow trial record
<!-- hpw:dispatcher action=trial-start trial=<id> seq=<n> story=<n> round=<first|resume|conflict> run=<run id> -->

Trial: <id>
Sequence: <n>
Story: #<n> (Epic #<n>)
Round: <first|resume|conflict>
Result: eligible | excluded (<failing check ids>)
Bounds: AGENT_MAX_TURNS=<n>, AGENT_MAX_WALLCLOCK_SECONDS=<n>
Run: <run URL>
```

followed by a table with each check's id, result and evidence. The record is posted on #160 even when the story belongs to another Epic.

- **Order.** The sequence number counts the start records of the trial id, so the records are in implementation-start order.
- **Before the start.** The record is written and read back before the session starts. A record that cannot be written stops that start: the run log names the cause (`[TRIAL RECORD ERROR]`) and no session starts.
- **Replay.** The marker identifies the start by trial id, story, round and run id. A replayed run (a re-run of the same workflow run) finds its own record and posts no second one.

## Start, pass, fail and restart

- **Start.** A trial starts with its rules record, written before its first start record.
- **Pass.** The trial passes when three consecutive eligible stories, in record order, are each delivered from ready to branch deletion with no PO action and no stop condition (spec #160 → E1). Excluded starts in between stay in the record with their reasons.
- **Fail.** A capacity stop, an oversized-story hand-off or another interruption of an eligible story is not a pass. A defect in the delivery flow (for example a missing review request, a broken hand-off or a manual merge takeover) fails the trial and cannot be waived or relabelled as a resource or external blocker.
- **Restart.** After the cause is addressed, a new run of three consecutive eligible stories starts under the same rules, after the failed attempt in the same record sequence. A changed rule or bound starts a new trial id with its own rules record. A record is never removed or edited: a stop or a flow defect stays visible, and no exclusion is added after an outcome is known.

## Timeline command (issue #814)

`hpw trial timeline --issue <n> --repo <owner/repo> [--json]` rebuilds a trial story's timeline from GitHub reads only (the story's issue timeline, the timeline and review threads of the merged PR that closes it, and the trial records on #160). It writes nothing. It is the evidence `/verify-closure 792` and `/verify-closure 160` read for E1, E2, E6 and E7.

**Bookkeeping provenance.** The Codex review bookkeeping job writes through `PROJECT_TOKEN`, so its comments carry the PO's account. `hpw codex-review-bookkeeping` therefore appends a `Run: <url>` line after the hidden marker of every comment it posts (Session Summary, review request, blocker), when the workflow supplies `RUN_URL`; the marker string itself is unchanged. For every review thread it resolves it writes the job-log line `[THREAD RESOLVED] thread=<id> pr=<n> head=<sha> run=<url>` (`run=-` without a run URL) after GitHub confirms the resolution.

**Actions.** In time order, from the story's `Next action: Ready for implementation` comment (or its first event, said in the output) to the deletion of the PR's head branch: conversation comments, reviews, label events, PR opened, ready for review, merged, head branch deleted and review-thread resolutions. Commits are left out (a push has no actor on the timeline); the head SHAs are named under the evidence.

**Classification.** Each action is `automatic` or `PO action`, with its basis:

- `automatic`: the actor is a Bot (`app bot`); or a user account whose comment has a `hpw:codex-review-bookkeeping` marker and a `Run: <url>` line whose run exists in this repository, is of `.github/workflows/codex-review-bookkeeping.yml` and whose window (see Runs) holds the comment time; or a user account that resolved a review thread that a bookkeeping run (see Runs) logged as `[THREAD RESOLVED] thread=<id>`.
- `PO action`: everything else, including a marker with no verifiable run and an unreadable actor. The account name is never the basis.

GitHub records who resolved a thread (`reviewThreads.resolvedBy`) but not when; a thread resolution's time is the log line's timestamp, or `unknown` (sorted last) when no log line is found, and then it is a `PO action`. Logs are kept 90 days, so run the command soon after the trial story; an expired log reads `not found` with the cause.

**Runs.** A run's window runs from its creation to its last update, so a re-run keeps its first attempt inside it, and its log is read for every attempt. The bookkeeping runs searched for `[THREAD RESOLVED]` lines are those created from the PR's opening to the branch deletion; the merge and cleanup runs are searched among dispatcher runs created up to one day before the event. A required check's result is that of its latest check run on the merged head, or the commit status of that name.

**Known limit.** GitHub keeps no history of a thread being reopened, and the bookkeeping job resolves threads through the PO's account. A thread the job resolved, that is then reopened and resolved by hand, still reads `automatic` from the job's log line. #893 moves the job's thread resolutions to the App, so the resolver itself shows the origin.

**Output.** One line per action (time, actor, kind, classification, basis), then: the merged head SHA, the independent review on that head (an approval, a clean Codex comment naming the head with no later commit, or a separate-session review, as in `docs/MERGE-POLICY.md`), the required checks on it with results, the session start evidence (the `[SESSION] /implement #<story> … apiKeySource none` line of that story's session in the run named in the story's `trial-start` record), the merge run and the cleanup run (the dispatcher workflow run whose window holds the merged event and the branch deletion), the story's trial record, the trial period, and `PO actions: <n>`. Evidence that cannot be found reads `not found` with the cause. Exit `0`: built (`not found` and `PO action` do not change it); `1`: the issue is not a story or has no merged closing PR; `2`: a required GitHub read failed. Whether merge and cleanup used no model stays the run-log check of E7.
