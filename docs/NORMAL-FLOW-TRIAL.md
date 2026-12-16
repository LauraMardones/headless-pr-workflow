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

## Closure reading

`/verify-closure 792` and `/verify-closure 160` read the timeline of each trial story by hand (issue #814). The timeline runs from the story's `Next action: Ready for implementation` comment to the deletion of its PR's head branch. The verifier classifies every action in it (comment, review, label, review-thread resolution, merge, branch deletion) as `automatic` or `PO action`. A story with a PO action in its timeline does not pass (Pass above).

The account name is never the basis. The Codex review bookkeeping job writes its comments through `PROJECT_TOKEN`, so the PO's account carries both PO actions and automatic ones (spec #160 → Normal-flow trial). Since issue #893 the job resolves review threads with the GitHub App's installation token, so a thread it resolved after that change shows a Bot as its resolver; a thread it resolved before that change shows the PO's account.

An action is **automatic** when one of these holds:

- **Bot actor.** The actor's account type is Bot, for example `hpw-automation[bot]`, `github-actions[bot]` or the Codex review bot. A review thread the bookkeeping job resolved after issue #893 merged has `hpw-automation[bot]` as its resolver (`resolvedBy`) and is automatic by this rule alone, with no log line.
- **Bookkeeping comment.** A comment by a user account carries the `hpw:codex-review-bookkeeping` marker and, on the line directly after it, `Run: <url>`. The URL names a run of `.github/workflows/codex-review-bookkeeping.yml` in this repository, and that run was running when the comment was posted. `gh api repos/<owner>/<repo>/actions/runs/<run id>` gives the run's `path`, `run_started_at` and `updated_at`; for a re-run, `.../runs/<run id>/attempts/<n>` gives each attempt's times.
- **Bookkeeping thread resolution.** For a thread resolved before issue #893 merged: a review thread resolved by a user account, whose thread id a bookkeeping run's log records on that PR: `[THREAD RESOLVED] thread=<id> pr=<n> head=<sha> run=<url>`. The job writes this line only after GitHub confirms the resolution. `gh run view <run id> --log --repo <owner/repo>` shows the log.

Every other action is a **PO action** (fail closed). That includes a marker with no `Run:` line, a `Run:` line whose run is of another workflow or repository or was not running at the comment's time, a thread resolution that no readable log line records, and an actor that cannot be read.

Limits:

- **Comments before the run line.** Bookkeeping comments posted before issue #814 merged have no `Run:` line. They read as PO actions, so a trial story with such a comment does not pass. The verifier names each such comment.
- **Log retention.** GitHub keeps run logs for 90 days. A thread resolution whose log is gone reads as a PO action, so closure follows the trial closely.
- **Thread resolutions through the PO's account.** GitHub records who resolved a thread, not when. A thread the job resolved before issue #893 merged, reopened and then resolved by hand, can still read `automatic` from an earlier log line; closure may proceed with this limit named for those resolutions (Feature #792 → Decisions, 2026-12-12). Issue #893 moved the job's thread resolutions to the App identity: a thread the job resolved after it shows a Bot as its resolver, and a later manual resolution shows the PO's account, so this limit does not apply to them.
