# Dispatcher Local Codex Worker Reference

This page covers the Local Codex worker of the headless PR workflow dispatcher. The rest of the dispatcher configuration stays in [`docs/DISPATCHER-CONFIG.md`](DISPATCHER-CONFIG.md); the Codex review loop hand-off and resume section moved to [`docs/DISPATCHER-REVIEW-LOOP.md`](DISPATCHER-REVIEW-LOOP.md).

## Local Codex worker

`executor:codex` work runs on the PO's computer, not on the Actions runner (ADR-012 → Codex Plus amendment, issue #528, and ADR-012 → WSL 2 amendment, issue #788). Windows Task Scheduler starts the launcher `scripts/codex-run.sh` in WSL 2 Ubuntu. Outside the Codex sandbox the launcher reads the Codex allowance and runs `scripts/codex-worker.sh claim`, which is `hpw dispatcher codex-worker` (code in `src/headless_pr_workflow/dispatcher/codex_worker.py`). The worker selects one queued item, claims it on GitHub and prints the invocation; only then does the launcher start one sandboxed `codex exec` session that follows it. It never writes a board status or a label, never starts Claude, and keeps no local state: every fact it decides from is on GitHub, so any later run on any computer reads the same answer. The Actions dispatcher still skips `executor:codex` stories at `/implement` and reviews a Codex PR in `In review` as described under [Review of a Codex-implemented PR](DISPATCHER-REVIEW-LOOP.md#review-of-a-codex-implemented-pr).

### Setup

Prerequisites on the computer:

- WSL 2 with Ubuntu (the PO's test used Ubuntu 24.04). The PO is logged on to Windows and the laptop is awake while runs are due; when it is not, or WSL cannot start, no run starts and the work waits (see [Recovery](#recovery)).
- In Ubuntu, `gh` (2.50 or later), `codex` (Codex CLI, signed in with `codex login` to the PO's ChatGPT Plus account) and `claude` (Claude Code, for the Claude allowance probe) installed under `~/.local`, so `~/.local/bin` holds them. The launcher puts `~/.local/bin` on its `PATH`.
- A clone of the repository in Ubuntu, dedicated to the launcher (it switches the clone to `main` at every run, see [Update and log](#update-and-log)), for example `~/dev/headless-pr-workflow`, with `bash`, `jq`, Python 3.11 or later and `git`. A Python venv at `~/dev/hpw-venv` with the repository installed: `python3 -m venv ~/dev/hpw-venv` and `~/dev/hpw-venv/bin/pip install -e "$HOME/dev/headless-pr-workflow[dev]"` (quoted with `$HOME`, because the shell does not expand `~` inside quotes); the `dev` extra brings `pytest` and `pytest-xdist`, so the session runs the focused tests offline (issue #828). On a laptop set up before that fix, run the install line again once. The launcher puts the venv's `bin` first on its `PATH` (`HPW_VENV` names another venv).
- `git` pushes through `gh`: `git config --global credential.https://github.com.helper '!~/.local/bin/gh auth git-credential'`, the `github.com` credential helper.
- `GH_TOKEN` and `CLAUDE_CODE_OAUTH_TOKEN` are Windows user environment variables, passed to WSL by `WSLENV` (a third Windows user variable): `WSLENV=GH_TOKEN/u:CLAUDE_CODE_OAUTH_TOKEN/u` (spec 518 decision C). Their values are never written to a file in Ubuntu, a profile, the repository, a log or a comment. `gh` uses `GH_TOKEN`.
- The link `~/.hpw/codex-run.sh` → the repository script, so the repository holds the single copy: `mkdir -p ~/.hpw && ln -sf ~/dev/headless-pr-workflow/scripts/codex-run.sh ~/.hpw/codex-run.sh`. The launcher follows the link to find the checkout and runs there.
- The task variables below (`CODEX_WORKER_ID`, the hook commands) exported in `~/.profile`, which `bash -lc` reads. No token goes there.
- `gh` signed in as the PO through `GH_TOKEN`, with the `repo` scope (issues, comments, pull requests, branches, compare) and the `project` scope (the board read; the `/implement` contract of #523 also writes board statuses with it). The worker reads the board, issues, comments, branches (`git/matching-refs`), pull requests and comparisons, and writes only issue comments.
- No `OPENAI_API_KEY` or `CODEX_API_KEY` in the task's environment. `claim` refuses to start while either is set (`refused`, reason `api-key-set`), so no session can fall back to metered API billing.

Environment of the task:

| Variable | Meaning | Default |
|---|---|---|
| `CODEX_WORKER_ID` | Name of this computer in the claim (`owner=`); a word such as `po-laptop`. Required for `claim` (or `--owner`). | none |
| `CODEX_WORKER_RUN_ID` | Name of one task run (`run=`). A retry of the same run passes the same name; a new run leaves it unset and gets a fresh one. | a random word |
| `CODEX_WORKER_ELIGIBILITY_COMMAND` | The fail-closed eligibility hook (#524): called as `<command> --repo <r> --issue <n> --command <c>`. Exit `0` is eligible; exit `1` is not, with an optional `{"reason": "<word>", "detail": "<one line>"}` on stdout; any other exit, a timeout of 60 seconds or a command that cannot start is `eligibility-unreadable`. Unset is `eligibility-unconfigured`. Every answer but exit `0` starts nothing. | unset: nothing starts |
| `CODEX_WORKER_LEASE_MINUTES` | How long a claim holds without a new record before a later run treats the session as interrupted. | `240` |
| `CODEX_WORKER_RETRY_MINUTES` | How long an attempt that ended with `wait` and no `--until` waits before the next attempt. | `60` |

Leave the hook unset and the worker starts nothing, as ADR-012 requires when the allowance cannot be confirmed. Set it to `bash <repo>/scripts/codex-eligibility.sh` (see [Eligibility command](#eligibility-command)) so the worker starts only above the subscription reserves.

#### Sandbox, network and GitHub token

The allowance read and the claim run outside the Codex sandbox; only the `codex exec` session runs inside it. The default `workspace-write` sandbox has no network, so the session cannot reach GitHub without the settings below (issues #640, #788). The PO's WSL test of 2026-12-05 is recorded under [Result in WSL 2](#result-in-wsl-2-2026-12-05).

**Permissions profile.** In `~/.codex/config.toml` in Ubuntu, a profile that extends the workspace profile and opens the network to the two GitHub hosts only, selected with `default_permissions` (the PO's test named it `ghnet`):

```toml
default_permissions = "ghnet"

[permissions.ghnet]
extends = ":workspace"

[permissions.ghnet.network]
enabled = true
domains = ["api.github.com", "github.com"]

[permissions.ghnet.filesystem.":workspace_roots"]
"." = "write"
".git" = "write"

[features]
network_proxy = true
```

A profile cannot be combined with `sandbox_mode`: set `default_permissions` and leave `sandbox_mode` out.

**Git directory and approvals (issue #828).** The sandbox keeps `.git` read-only, so a session that has to `git fetch`, `commit`, `worktree add` and `push` would ask for an approval that no person can give, and `codex exec` rejects it. Two settings make the git directory writable:

- The launcher starts `codex exec` with `--add-dir <git directory>`, the clone's common git directory that `git rev-parse --git-common-dir` names (so linked worktrees work too), and with `-c 'approval_policy="never"'`. With `never` a command the sandbox denies fails at once and the session sees the error. The launcher derives the path, so `config.toml` holds no per-clone path.
- The profile's `filesystem` table gives the workspace root's `.git` write access (`".git" = "write"` above). Extending `:workspace` keeps `.git` read-only "unless you explicitly override those rules", and an entry for the same path with `write` takes precedence over `read` ([Codex permissions](https://learn.chatgpt.com/docs/permissions)). The Codex docs do not say whether `--add-dir` alone lifts the `.git` rule, so the profile entry is required. The entry is relative to the workspace root, so it names no per-clone path either. A laptop set up before this fix adds the three `filesystem` lines once.

`approval_policy` is the Codex configuration key for approvals, and `-c` overrides a configuration key for one run ([Codex configuration reference](https://learn.chatgpt.com/docs/config-file/config-reference), [advanced configuration](https://learn.chatgpt.com/docs/config-file/config-advanced)). The session still reaches only `api.github.com` and `github.com`, `GH_TOKEN` is still its only token, and the launcher passes no `danger-full-access` and no bypass flag. A writable git directory lets the session rewrite local refs and hooks of the clone; the network limit, the token and the merge gates bound what reaches GitHub.

**Environment of the task** (`[shell_environment_policy]` in `config.toml`):

- `ignore_default_excludes = true`, so `GH_TOKEN` is passed on. The default removes every variable whose name contains `TOKEN`.
- `exclude = ["CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY"]`, so those names are removed explicitly once the default excludes are off.
- `CLAUDE_CODE_OAUTH_TOKEN` is not in the Codex task's environment. The launcher also removes it and every variable whose name ends in `_API_KEY` (so `OPENAI_API_KEY` and `CODEX_API_KEY`) from the `codex exec` environment. The token stays outside the sandbox, where the claim's Claude allowance probe (`scripts/dispatcher-allowance.sh`, the default `CLAUDE_ALLOWANCE_COMMAND`) needs it (see [Eligibility command](#eligibility-command)); without it the eligibility hook answers `allowance-unreadable` and no new work starts. The session's network stays limited to `api.github.com` and `github.com`.

```toml
[shell_environment_policy]
ignore_default_excludes = true
exclude = ["CLAUDE_CODE_OAUTH_TOKEN", "OPENAI_API_KEY", "CODEX_API_KEY"]
```

**Token rules.**

- The PO keeps the token as the `GH_TOKEN` Windows user environment variable, passed to WSL by `WSLENV`, outside the repository and outside the Codex task's files. The session receives it through `shell_environment_policy`. It is never written to `config.toml`, to the repository, to a log or to a comment.
- It is a classic personal access token with the scopes `repo`, `project` and `read:org`, and it has an expiry; renew it before then. A fine-grained token cannot read the user-owned board.
- This is a stopgap (PO decision, issue #640). [ADR-016](decisions/ADR-016-github-app-for-the-automation.md) describes the GitHub App route; its decision 4 says board write for a user-owned project is not proven for an App. The classic token stays until that is proven.

#### Result in WSL 2 (2026-12-05)

The PO's test on one Windows laptop (spec 518 decision D), which replaces the desktop-app route:

- **WSL 2 works.** Ubuntu 24.04 with Codex CLI 0.174.0 ran Bash, Python 3 and jq in the sandbox. With the `ghnet` profile, `api.github.com` answered HTTP 200 and `example.com` was blocked.
- **The claim ran.** A WSL `scripts/codex-worker.sh claim --dry-run` took about five minutes and returned `idle`. This is setup evidence only, not the live proof: the two-story proof of #543 is still required.
- **The Windows app failed in both sandbox modes.** With `[windows] sandbox = "elevated"` and with `[windows] sandbox = "unelevated"`, Git Bash exited `-1073741502` (`0xC0000142`), the process exit code, in the app's sandbox, so Bash, the worker and the session contracts cannot run there.
- **Push only.** In the app, `git push` worked with `GIT_ASKPASS` pointing to a `.cmd` script that returned `GH_TOKEN`. That restored push only and does not enable the worker, because Bash still fails.

The Windows Codex app is not a route for the worker (spec 518 → Out). Refinement, implementation, fix rounds and their `git push` run in the WSL session.

#### Scheduled run

Create one task in Windows Task Scheduler named `HPW Codex worker`:

- Action: program `conhost.exe`, arguments `--headless wsl.exe -d Ubuntu -- bash -lc ~/.hpw/codex-run.sh`.
- Trigger: every 30 minutes, indefinitely; run only when the PO is logged on (spec 518 decision A).
- Settings: if the task is already running, do not start a new instance (skip overlapping runs); stop the task if it runs longer than 4 hours.

The launcher bounds its own `codex exec` session at four hours too (`CODEX_RUN_TIMEOUT_SECONDS`, default `14400`). A session stopped by the bound exits `124`; the claim lease and the worker's recovery resume the item on a later run (see [Recovery](#recovery)). `scripts/codex-run.sh --dry-run` runs the claim's dry run, which writes nothing to GitHub, and starts no session.

#### Update and log

Before the allowance read, every run (a dry run too, which writes nothing to GitHub) brings the clone to the current `origin/main` (issue #825), so the claim, the command files and the worker are the current commit: `git fetch origin main`, a refusal when the working tree has uncommitted changes (untracked files do not count), `git checkout main`, `git merge --ff-only origin/main`. The clone is dedicated to the launcher, because a story branch a previous session left checked out is switched to `main`. The launcher never stashes, resets, cleans or commits.

The update fails closed. A failed fetch, a dirty tree, a failed checkout or a failed fast-forward (a `main` that diverged from `origin/main`) prints `codex-run: update: refused (<step>: <reason>); codex exec not started` and exits `1`, with no allowance read, claim or `codex exec`; every later run refuses the same way until the PO cleans the clone. A good update prints `codex-run: update: ok (main at <short-sha>)`. When the update rewrote `scripts/codex-run.sh` itself, the launcher restarts itself once (the variable `HPW_CODEX_RUN_REEXEC` guards against a loop), so bash does not keep reading a rewritten file.

Every run appends what it prints (its `codex-run:` lines, the allowance read, the claim and the `codex exec` output) to one log file per day, `codex-run-YYYYMMDD.log`, in `~/.hpw/logs`; `HPW_LOG_DIR` names another folder. The folder is created when missing, the exit code of a run is not changed by the logging, and no token or key value is written to it. The launcher never rotates or deletes old log files.

Each run prints one line per step, with no token or key value: the allowance read, the claim result (with its reason or the skipped items' reasons), and whether `codex exec` started. The exit code is `0` for an idle, waiting, refused or dry run and for a session that ended normally; non-zero when the allowance read, the claim command or `codex exec` fails, or the bound ends the session. A refused, unreadable or timed-out check starts no session and leaves the item in the worker's named wait; no work moves to Claude.

#### Eligibility command

`scripts/codex-eligibility.sh --repo <r> --issue <n> --command refine|implement` (issue #542, `src/headless_pr_workflow/dispatcher/codex_reserve.py`) answers the worker's hook contract: exit `0` is eligible, exit `1` is not and prints `{"reason": "<word>", "detail": "<one line>"}`, exit `2` (bad arguments or an unexpected error) reads as `eligibility-unreadable`. The worker's `codex-wait` text carries the reason and the detail (window, share left, reserve, reset time), once per attempt and reason, so a replay posts no second one and the next run after the reset asks again.

Every session start (new attempt, resume, fix round) needs the Codex Plus five-hour and weekly shares at or above the reserve; equality starts. Only **new** Codex work, a story with no `codex/issue-<n>-*` branch yet, also needs Claude review capacity: the Claude allowance at or above the existing Claude reserve, and fewer Codex PRs waiting for a Claude review than the limit. A resume or a fix round skips these two checks, because it shrinks the review queue. A Codex PR waits for a Claude review when it is open, ready for review, on a `codex/issue-<n>-*` branch and has no submitted review (other than the Codex connector's) of its current head.

Checks run cheapest first, and a refusal stops the rest: variables, the Codex reading, the review queue, the Claude probe. The command starts no model session other than the Claude allowance probe, starts no Claude work for the item, and never reads an OpenAI API key (`OPENAI_API_KEY` and `CODEX_API_KEY` are removed from the probes' environment).

| Variable | Meaning | Default |
|---|---|---|
| `CODEX_RESERVE_FIVE_HOUR_PERCENT` | Share of the Codex five-hour allowance that must be left. Whole number 0–100; empty is the default. | `10` |
| `CODEX_RESERVE_WEEKLY_PERCENT` | The same for the weekly allowance. | `20` |
| `CODEX_REVIEW_QUEUE_MAX` | New Codex work starts only when fewer Codex PRs than this wait for a Claude review. Whole number of 1 or more. | `1` |
| `CODEX_ALLOWANCE_COMMAND` | Required. A command on the PO's computer that prints one JSON object, `{"five_hour": {"remaining_percent": <0-100>, "resets_at": "<iso>"}, "weekly": {...}}`, with exit `0`. Set it to `scripts/codex-allowance.sh print`, which prints the file the launcher's allowance read keeps current (see [Codex allowance file](#codex-allowance-file)). It must not make a metered API call. Unset or any other result is `allowance-unreadable`. | unset: nothing starts |
| `CODEX_ALLOWANCE_FILE` | Path of the Codex allowance file, for `scripts/codex-allowance.sh read` and `print`. | `~/.hpw/codex-allowance.json` |
| `CODEX_ALLOWANCE_MAX_AGE_SECONDS` | Longest age of the file's `read_at` that `print` accepts. Whole number of 60 or more, decimal digits only; empty is the default. | `900` |
| `CODEX_ALLOWANCE_TIMEOUT` | Seconds the Codex reading may take. | `20` |
| `CLAUDE_ALLOWANCE_COMMAND` | Test hook: replaces `scripts/dispatcher-allowance.sh`, which runs unchanged (exit `0` start, `1` refuse, anything else unreadable) with `RESERVE_FIVE_HOUR_PERCENT` and `RESERVE_WEEKLY_PERCENT`, so no second Claude reserve exists. | the allowance script |
| `CODEX_CLAUDE_PROBE_TIMEOUT` | Seconds the Claude probe may take (it also gets `ALLOWANCE_PROBE_TIMEOUT` `25` unless set). | `35` |

The worker gives the hook 60 seconds, so keep the two probe timeouts together below that. The Claude probe needs `CLAUDE_CODE_OAUTH_TOKEN` in the claim's environment, as `scripts/dispatcher-allowance.sh` does; the launcher's claim step has it, the sandboxed session never does. Setup in Ubuntu: export the three commands in `~/.profile` as `bash` with the absolute WSL path of the clone (replace `/home/po` with your home folder):

```text
export CODEX_WORKER_ELIGIBILITY_COMMAND="bash /home/po/dev/headless-pr-workflow/scripts/codex-eligibility.sh"
export CODEX_ALLOWANCE_COMMAND="bash /home/po/dev/headless-pr-workflow/scripts/codex-allowance.sh print"
export CLAUDE_ALLOWANCE_COMMAND="bash /home/po/dev/headless-pr-workflow/scripts/dispatcher-allowance.sh"
```

The worker runs the hook without a shell and splits the command like a POSIX shell line, so `~` and `$HOME` are not expanded: write the full path. The claim runs in Linux Python inside WSL, so `bash` is Ubuntu's Bash.

- The Plus allowance reading may be undocumented; when its shape changes the command answers `allowance-unreadable`, never eligible, and ADR-012 requires a new PO decision if no readable form exists.

Reasons (the `reason` word, also in the `codex-wait` marker):

| Reason | Meaning |
|---|---|
| `codex-reserve` | A Codex window is below its reserve; the detail names the window, the share left, the reserve and the reset time. |
| `reserve-config` | A `CODEX_RESERVE_*` or `CODEX_REVIEW_QUEUE_MAX` value is invalid; no probe ran. |
| `claude-reserve` | New work only: the Claude allowance is below the Claude reserve. |
| `review-queue` | New work only: the number of Codex PRs waiting for a Claude review is at the limit. |
| `allowance-unreadable` | A Codex or Claude allowance could not be read (no command, failed, timed out, changed shape). |
| `review-queue-unreadable` | The review queue or the story's branches could not be read from GitHub. |
| `eligibility-unreadable` | The worker got an exit other than `0` or `1`, a timeout or a command that could not start. |

The session: `scripts/codex-run.sh` runs `scripts/codex-worker.sh claim --repo <HPW_REPO>` itself (default `LauraMardones/headless-pr-workflow`) and starts `codex exec` only for a `claimed` or `continued` result. The prompt carries the claim's `invocation` JSON and these rules:

> Do not run `claim` again. Follow `invocation.command_file` for `invocation.issue`. When `invocation.resume` is set, continue on that branch and PR from that head; never open a new branch or PR. After each push run the `invocation.progress` command with the branch, the full head SHA and the PR. At the end run the `invocation.finish` command: `--result done --head <full-sha>` (the full 40-character SHA, as `git rev-parse HEAD` prints it) after the hand-off, or `--result wait --reason <word>` (for example `usage-limit` with `--until <reset time>`) when the session cannot finish.

Thirty minutes keeps at most one idle read of the board per half hour; the lease, not the interval, bounds how long a stopped session blocks its item.

#### Codex allowance file

`scripts/codex-allowance.sh` (issue #639, `src/headless_pr_workflow/dispatcher/codex_allowance.py`) has two commands:

- `read` runs outside the Codex sandbox, where `codex app-server` can read the signed-in account. It sends `initialize`, `initialized` and `account/rateLimits/read` and nothing else, maps the window of 300 minutes to `five_hour` and the window of 10080 minutes to `weekly` (by length, not by position), and writes the file through a temporary file and a rename. Any changed shape, error answer, missing `codex` or no answer within 30 seconds exits `1` with one line on stderr and leaves the old file as it is, so it ages out.
- `print` is the hook for `CODEX_ALLOWANCE_COMMAND`. It reads only the file, starts no process and prints `{"five_hour": {...}, "weekly": {...}}`. A file that is missing, not JSON, has a window or `read_at` missing or invalid, is older than the maximum age or has a `read_at` more than 60 seconds in the future makes it print nothing, write one line on stderr and exit `1`; the eligibility hook then answers `allowance-unreadable`.

The file is `~/.hpw/codex-allowance.json` (or `CODEX_ALLOWANCE_FILE`), one object: `{"read_at": "<ISO 8601 UTC>", "five_hour": {"remaining_percent": <0-100>, "resets_at": "<iso>"}, "weekly": {...}}`. It lives under the user's home folder, which the Codex sandbox can read. Set `CODEX_ALLOWANCE_FILE` in both the job and the worker when they do not share one home folder.

The reading: `scripts/codex-run.sh` runs `scripts/codex-allowance.sh read` outside the sandbox at the start of every run, right before the claim, so no separate scheduled job is needed. `codex` must be on the launcher's `PATH` (`~/.local/bin`). When the read fails, the launcher still runs the claim: the old file ages out, the hook answers `allowance-unreadable`, no session starts, and the run exits non-zero. See [Sandbox, network and GitHub token](#sandbox-network-and-github-token) for what the session can reach.

### Queue and claim

The queue holds open executable Stories, Tasks and Bugs (`admission.classify_executable_type`) with exactly one `executor:` label, `executor:codex` (`admission.executor_labels`). The worker has no order of its own (#712):

| Queue entry | Command | Order |
|---|---|---|
| work in flight: a card that shows `In implementation` and has this account's `codex-claim` markers or an open linked PR; or a card that shows `In review` with an open linked PR whose current head is the head of this account's latest `codex-end result=done` and has a blocking review, or whose latest attempt of this account is a fix round that has not ended with `done` (#894) | `implement` (continue, or the fix round of #523) | first, by issue number |
| the scheduler's new work for `executor:codex` stories (`scheduler.codex_queue`) | `implement` or `refine` | then, in the scheduler's order |

The board status may hold an item back (a story in review is continued only for a fix round on its handed-off head, step 3 of [Codex review and fix-round cycle](#codex-review-and-fix-round-cycle)); it never starts new work and never orders it (ADR-010). `scheduler.codex_queue` asks `choose_next` with `executor="codex"` again and again, each time without the issues it already returned, so it lists the story refinements and implementation starts of `executor:codex` stories in the order the Actions scheduler uses: step, group, Epic prio, spec commit, the story's first `prio:` label, criterion prefix and number (see [Scheduler: new work from GitHub facts](DISPATCHER-CONFIG.md#scheduler-new-work-from-github-facts)). A story is *due for story refinement* when those rules choose it (parent Epic with a merged spec and a current record, refined parent Feature, ready buffer open or the story an unrefined hard dependency of a waiting story, no open decision blocker); an implementation start needs a ready story with a current spec record, the WIP limit not reached and no file overlap. `claim` reads the same facts and limits as the Actions scheduler (`codex_worker.scheduler_new_work`; `WIP_LIMIT_IMPLEMENTATION`, `READY_BUFFER_MIN` and `READY_BUFFER_MAX` must be set, or no new work is queued and the log says why). The in-implementation and in-flight lists come from PR facts, as in [Work in flight from PR facts](DISPATCHER-REVIEW-LOOP.md#work-in-flight-from-pr-facts) (`codex_worker.in_flight_lists`, `plan_in_flight`), never from the board status, with the same continuation facts as the Actions path (#745): for each draft PR of an `executor:claude-code-*` story the worker reads the check runs of the head (`GhGateway.check_runs`) and `CONTINUE_DRAFT_AFTER_MINUTES`, so a draft due for a silent continuation counts for the WIP limit and file overlap and any other draft does not. Check runs that cannot be read count that draft as in implementation and log a warning that names the PR; an invalid `CONTINUE_DRAFT_AFTER_MINUTES` queues no new work and the log names the variable. The worker may start less than the Actions scheduler for such unreadable facts, never more. So a stale record of a story in review is refined whatever the ready buffer holds, and a story in flight whose record is stale is refined before it is continued. Work in flight is classified like new work: the `type:` label, else the issue's native type. Facts, open PRs, an `executor:codex` story's spec record or the comments of a story's open linked PR (a fix round due holds a WIP place) that cannot be read make `claim` `unreadable`, and it starts nothing; the comments of a story with no PR that cannot be read only skip that story, as on the Actions path. The facts count every `executor:` label (`facts.py`): a story with two or more, in any order, is picked by neither runner, and the scheduler reports it as `skip #<n> conflicting-executor-labels <labels>`. Feature and Epic refinement stay with Claude on the Actions path. The Actions scheduler never chooses an `executor:codex` story, task or bug for refinement (`[SCHEDULER] skip #<n> codex-assigned`).

**A story in flight that the resume gate stops (#1071).** For each `executor:codex` story of the facts it read, `claim` and `status` ask the spec part of `in_flight.resume_gate`, the rule the Actions resume pass asks (`codex_worker_queue.holds`). When the gate stops a story in flight, for a stale spec record (`stale-record`) or a refinement older than the PO's `/unblock` (`refine-after-unblock`: the refinement after the `/unblock` failed, waits for a spec that has not merged, or has not started, for example because the parent Feature is not refined), its `implement` entry is dropped, so no session and no fix round starts for it, and the gate's `[RESUME SKIP] #<n>: ...` line goes to the log (stderr). The story is absent from the items of `status`, and `claim` writes no `codex-claim` for it and goes on to the next queued item. When the scheduler returns a `refine` action for the story (`unblocked`, `spec-merged` or `stale-record`), the entry is `refine`, as before. The facts are read and the gate is asked also when the scheduler limits or `CONTINUE_DRAFT_AFTER_MINUTES` are invalid; facts that cannot be read then make `claim` `unreadable` too. A story in flight that the gate allows is continued or gets its fix round as before.

One run claims at most one item.

Every fact is a hidden marker on the issue, written through [GitHub writes](DISPATCHER-CONFIG.md#github-writes--hpw-dispatcher-write) and read through [Markers](DISPATCHER-CONFIG.md#markers--hpw-dispatcher-marker): only comments of the login behind `gh` (`DISPATCHER_LOGIN` when set) count.

| Marker | Written by | Fields |
|---|---|---|
| `codex-claim` | `claim` | `issue`, `attempt`, `owner`, `run`, `command`, and the `pr`, `branch` and `head` the attempt resumes (`-` for none) |
| `codex-progress` | `progress`, after each push | `issue`, `attempt`, `run`, `pr`, `branch` (`codex/issue-<n>-<slug>`), `head` |
| `codex-renew` | `claim`, when a replay continues its claimed attempt | `issue`, `attempt`, `run` |
| `codex-end` | `finish`, or a later run for an interrupted attempt | `issue`, `attempt`, `run`, `result` (`done` or `wait`), `reason`, `head`, `until` when given, and `by` (the recovering run) on an interruption |
| `codex-wait` | `claim`, when an item cannot be claimed, or a replayed run cannot start its claimed attempt | `issue`, the `attempt` it waits before (or the claimed attempt it waits to start), `reason` |
| `merge-owner` (on the PR, issue #886) | `finish --result done` of an `implement` attempt, or the catch-up at the start of `claim` | `pr`, `head`: exactly the head the `codex-end result=done` names; the same marker the dispatcher writes for its own sessions |

**Merge owner of a handed-off head (issue #886).** The worker is a `merge-owner` writer in two cases only. (1) At the hand-off: when `finish --result done --head <sha>` of an `implement` attempt records its `codex-end` (written, or already there on a replay) and the run still owns the attempt, it posts `action=merge-owner pr=<pr> head=<sha>` on the attempt's PR: the PR of the attempt's newest `codex-progress`, else of its claim, else the issue's open linked PR. An abbreviated `--head` that the PR's current head starts with is written as that full SHA. (2) Catch-up: before it claims anything, `claim` looks at the open PR linked to each `executor:codex` issue on the board, and posts the same marker when this account's latest `codex-end result=done` of an `implement` attempt names exactly the PR's current head and that head has no merge-owner evidence (the marker or its evidence-pending copy, `decide_merge_owner`). A head pushed by the PO, a manual session or any other account after the hand-off, a PR with no `done` record and a `refine` hand-off get no marker. The marker is posted once (`write_marker`, `once`), so a replay or a lost response never posts a second one. A failed write never undoes the `codex-end` and never changes the result word or exit code; it is reported, and the next run's catch-up writes it. `finish` and `claim` report this in a `merge_owner` field of their JSON line: for `finish` one object with `result` `written`, `already`, `dry-run`, `skipped` (with `reason`: `not-done`, `refine-attempt`, `no-head`, `no-pr`, `pr-missing`, `pr-not-open`, `head-not-full-sha`, `not-handed-off`) or `failed` (with `error`); for `claim` a list with one such object per handed-off PR head it checked (`issue`, `pr`, `head`). A read that fails in the catch-up is a `failed` entry and never stops the claim.

The claim rule, for each item:

1. Read the item's markers. A marker that cannot be parsed, or a `codex-progress` or `codex-end` of a run that does not own its attempt, is a conflict: nothing starts, and one `codex-wait` with reason `conflicting-claim` is posted.
2. The owner of an attempt is the claim with the **lowest comment id** for that attempt number. Comment ids grow with time, so every reader agrees, whatever order the runs read in.
3. The newest attempt is *held* while it has no `codex-end` and its newest claim, progress or renew record is younger than the lease; the run skips the item (reason `claimed`) and writes nothing. After the lease it is *interrupted*: the run posts `codex-end result=wait reason=interrupted by=<run>` for it, reads the markers back and continues with step 5, with no retry wait. An interruption counts only when, by GitHub's own timestamps, the attempt's newest claim, progress or renew record before it (lower comment id) is older than the lease. So an owner record that lands between the run's read and its interruption keeps the attempt with its owner, and so does a computer clock ahead of GitHub's: the run then skips the item (reason `lease-held`) and starts nothing. Any other write that landed first is judged by the same rules on the read-back: after the owner's own `codex-end` its `until` (`retry-later`) or its handed-off head (`handed-off-on-head`) applies, and after another run's recovery that run's new attempt holds the item (`claimed`; a replay reports `lost`). Only the run's own counted interruption lets it continue at once.
4. After a `codex-end result=wait`, the next attempt waits until its `until`, or for the retry interval (reason `retry-later`, nothing written). After `codex-end result=done` of an `implement` attempt, no new `implement` attempt starts while the branch head is still the handed-off head (reason `handed-off-on-head`); a finished `refine` attempt suppresses neither the first implementation nor a later re-refinement; #523 decides when a fix round on that head is due.
5. The resume facts are checked against GitHub (see [Recovery](#recovery)).
6. The eligibility hook is asked. A refusal posts one `codex-wait` with the hook's reason and ends the run: the reserve is shared, so no other item is tried.
7. The run posts its `codex-claim` for the next attempt number, reads the markers back, and starts only when its own claim owns the attempt (`claimed`, exit `0`). Otherwise it reports `lost` (exit `1`); its claim stays on the issue as a losing claim that the rule ignores.

A replay of a run (the same `CODEX_WORKER_RUN_ID`, or `--run`) finds its newest own claim first and claims nothing new. It looks for that claim on every board issue with `executor:codex`, whatever its status or state, because its session may have moved the item out of the queue (for example to `In review`). When the claimed item is no longer queued and its attempt is still open, the replay starts nothing and claims no other item (`waiting`, reason `not-queued`). A run with no name gets a fresh one and reads only the queued items. Otherwise the replay reports `continued` with the same attempt while it owns the open attempt within the lease, the remote resume facts still check out and the eligibility hook still answers eligible (a replay starts the session too, so it resolves the branch, PR and current head again exactly as a new claim does, and so resumes a branch the session pushed before it could record progress; then it asks the hook again; a resume reason such as `pr-closed` or a hook refusal keeps the claim, posts one `codex-wait` for the claimed attempt with that reason and reports `waiting`, and an unreadable read reports `unreadable`; the lease may run out during these reads and the hook, so the replay then posts `codex-renew` for the attempt, reads the markers back and continues only when it still owns the open attempt: an interruption that landed before the renewal ends the attempt and the replay reports `lost`, and a renewal that landed first keeps the attempt, as any record within the lease does), `lost` when another run owns it, `ended` after its `codex-end`. After the lease a replay does not continue the attempt, because a new run may already treat it as interrupted: it takes steps 3 to 7 for that item only, posting `codex-end … reason=interrupted` for its own attempt and claiming the next attempt under the same run, so it starts only on a newly won attempt (`claimed`), and reports `lost` when another run recovered the item first. A claim write whose response was lost is found on the re-read before any retry (Block 1), so it is never posted twice and never becomes a new attempt; `progress` and `finish` post their marker once, so a retried call reports `already`. Both read the markers back after the write: when a run's interruption landed before their record, the attempt is no longer the session's, and they report `not-owner` so the session stops.

### Session runbook

What the scheduled Codex task's session does with a `claim` result (`claimed` or `continued`; issue #535). The rules of each command stay in its command file; the runbook only says how to start it and how to record progress and the end. A Codex session leaves the same evidence on GitHub as a Claude session.

1. **Fail closed first.** The session needs `gh` 2.50 or later with GraphQL access (`gh auth status`, and a GraphQL read such as `gh api graphql -f query='{viewer{login}}'`). When it is missing, or the session cannot read a required check (`refine-check`, `ac-summary`, the `pytest` check of the PR head), it runs `finish --result wait --reason gh-graphql-missing` (or `required-check-unreadable`) and reports the story as neither refined nor ready for implementation, and the PR is not marked Ready for review. `refine-check`, `ac-summary` and the required `pytest` check are never skipped. No `OPENAI_API_KEY` or `CODEX_API_KEY` is read or needed; `claim` refuses while one is set.
2. **Worktree and branch.** Work in a worktree (`docs/WORKTREE-MODEL.md`) on a branch whose name starts with `invocation.branch_prefix`. With `invocation.resume` set, continue on `resume.branch` from `resume.head` and on `resume.pr`; open no second branch or PR.
3. **`command: refine`.** Follow `.claude/commands/refine.md` with the issue number. The refined body, the passing `refine-check` run and the `## Session Summary` comment are the evidence. When it ends done, run `finish --result done --head <sha>` with the current `main` head the refinement used; a decision blocker ends with `finish --result wait --reason decision-blocker`.
4. **`command: implement`.** Follow `.claude/commands/implement.md`. After each push run `invocation.progress` with the branch, the full head SHA and the PR. Mark the PR Ready for review only when the required `pytest` check is green on the current head, with the implementation handoff and Session Summary. An `executor:codex` story gets no Codex review trigger comment (ADR-006); its paired Claude `/review` session reviews the head. End with `finish --result done --head <full-sha>` naming the handed-off head.
5. **Any other stop** ends with `finish --result wait --reason <word>` (`usage-limit` with `--until`, a blocker word, or the reasons in step 1).

### Codex review and fix-round cycle

One `executor:codex` story goes through this cycle, and `tests/test_codex_review_fix_cycle.py` runs it end to end with fakes (issue #575; no model session runs):

1. The worker's `implement` attempt pushes a head, marks the PR Ready for review and ends with `finish --result done --head <sha>`.
2. The review step ([Review of a Codex-implemented PR](DISPATCHER-REVIEW-LOOP.md#review-of-a-codex-implemented-pr)) starts one Claude `/review` on that PR head, once per head. Claude is the only reviewer of an `executor:codex` PR: no Codex review request is posted for it (ADR-006).
3. A review with blockers on the head leaves the PR not draft, so the board keeps the story `In review` (`status.py`); nothing writes `In implementation`. The worker finds the round from the PR's facts (#894): an `In review` card is work in flight when its open linked PR's current head is the head of this account's latest `codex-end result=done` (the head the worker handed off) and a review names that head from a trusted account other than the Codex bot, with blockers or `CHANGES_REQUESTED` (`fix_round_for`). Trusted for the round are the PO, owners, members and collaborators, and the dispatcher's own review accounts (#955): the App login `hpw-automation[bot]` and the `CODEX_BOOKKEEPING_LOGIN` account when it is set (`write.trusted_logins`), whose reviews GitHub shows as `CONTRIBUTOR`; any other `CONTRIBUTOR` or `NONE` account and a review without a login stay untrusted. `claim` then starts a fix round: an `implement` attempt on the same PR and branch (`invocation.resume`, plus `invocation.fix_round` with `round`, `max`, `pr` and `reviewed_head`); the queue entry's `status` is `In review`. A head the worker did not hand off starts no round. While the round's attempt has not ended with `done`, the card stays work in flight, so an interrupted or waiting round resumes on the same PR and branch; its recovery attempt keeps the round and `reviewed_head` of the attempt it continues, even after that attempt pushed a new head. The Codex reserve applies; the Claude review-capacity check for new work does not. The reviews are read only for `In review` `executor:codex` cards with an open linked PR; reviews that cannot be read make `claim` `unreadable`, and it starts nothing. One round runs per reviewed head, and the worker never opens a second PR or branch.
4. The fix round pushes a new head to the same PR and ends with `done` on it. The new head gets its own Claude `/review`, once; the first review's result is never reused for it.
5. A review of the new head with no blockers leaves the PR in the merge step; the script-only `/merge` and `/cleanup` run as for any story. Its merge-owner evidence is the worker's own `merge-owner` marker for the head its `codex-end result=done` names (issue #886): `finish` posts it at the hand-off, and a later `claim` posts it when that write failed (the catch-up below). The dispatcher reads it with the unchanged rule `hpw dispatcher marker merge-owner`; the worker's account counts because it is the `CODEX_BOOKKEEPING_LOGIN` account. A head anyone else pushed has no such record and gets no marker, so it stops at `merge-owner-missing` (Merge Takeover). A review with blockers starts the next fix round at step 3.

**Fix-round maximum.** `CODEX_FIX_ROUND_MAX` (a whole number of `1` or more, default `3`, set in the worker's environment) bounds the rounds per PR: the round number is the count of reviewed heads of that PR with blockers. When the next round would be above the maximum, `claim` starts no session, posts one `Type: resource` blocker on the story naming the PR (marker `action=fix-round-max pr=<pr>`, posted once) and returns `waiting`; the story stays with Codex and the PO decides. The blocker's `Next step:` line names the PO's command: a reply `/unblock` on the story, after which the worker may start the next round once `CODEX_FIX_ROUND_MAX` is raised, or the new head gets its `/review` once the findings are fixed on the PR branch. Raising the variable lets the next round start. The dispatcher's own `CODEX_FIX_ROUND_MAX` for Claude-tier stories ([Fix round](DISPATCHER-REVIEW-LOOP.md#fix-round)) counts different facts and is separate.

**No failover.** The dispatcher starts no Claude `/implement`, and no Claude fix round, for an `executor:codex` story in any status or on any code path (ADR-012): a Codex story whose fix round cannot start waits for Codex or the PO.

### Recovery

`claim` resumes from the newest `codex-progress` (or the newest claim that named a branch) and checks it against GitHub before it starts:

| Check | When it fails | Reason |
|---|---|---|
| The recorded branch still exists | the branch was deleted | `branch-missing` |
| The branch head is the recorded head, or contains it (compare `ahead`) | the branch was rewritten | `head-diverged` |
| The recorded PR is open and its head branch is the recorded branch | closed or merged, gone, or another branch | `pr-closed`, `pr-missing`, `pr-branch-mismatch` |
| With no record: at most one `codex/issue-<n>-*` branch and at most one open PR on it | two candidates | `ambiguous-branch`, `ambiguous-pr` |
| No open PR from another branch closes the issue | someone else holds the work | `foreign-pr` |

A failed check posts one `codex-wait` with the reason and starts nothing; the PO resolves it. A passing check puts the current remote head in the claim and in `invocation.resume`, so the session continues on the existing branch and PR with every pushed commit, including commits pushed after the last progress record. With no branch and no record, the session starts fresh under `invocation.branch_prefix`.

The recovery sequence after each kind of stop:

1. **Session interrupted** (WSL stopped, laptop asleep or off, the four-hour bound, crash): nothing is written until the next run after the lease. That run posts `codex-end … reason=interrupted by=<run>` for the old attempt, reads it back, and claims the next attempt from the recorded branch and the current remote head. The interrupted session can no longer record progress or an end (`not-owner`). A session that was only slow and records progress before the interruption lands keeps its attempt (`lease-held` for the other run).
2. **Usage limit:** the session runs `finish --result wait --reason usage-limit --until <reset>`. Runs before the reset skip the item (`retry-later`); the first run after it claims the next attempt and resumes.
3. **GitHub unreadable** (the board, the comments, the login, a branch or a PR): `unreadable`, exit `3`, nothing written and nothing started. The item keeps the state GitHub shows, and the next run decides again.
4. **Not eligible** (the reserve, or no hook): one `codex-wait` per attempt and reason; the next run asks again.

No path moves an item to Claude, changes its `executor:` label or writes a board status.

### Commands and output

```
scripts/codex-worker.sh claim    --repo <owner/repo> [--owner <id>] [--run <id>] [--dry-run]
scripts/codex-worker.sh progress --repo <owner/repo> --issue <n> --attempt <k> --run <id> --branch codex/issue-<n>-<slug> --head <full-sha> [--pr <n>] [--dry-run]
scripts/codex-worker.sh finish   --repo <owner/repo> --issue <n> --attempt <k> --run <id> (--result done --head <full-sha> | --result wait --reason <word> [--until <iso>]) [--dry-run]
scripts/codex-worker.sh status   --repo <owner/repo>
```

- **stdout:** one JSON line (`ok`, `block: "codex-worker"`, `operation`, `result`, `error`). `claim` adds `owner`, `run`, `issue`, `attempt`, `skipped` (each item it passed over, with `reason` and, where it posted one, the `evidence` result of its `codex-wait`) and, for `claimed` and `continued`, `invocation`: `repo`, `issue`, `attempt`, `owner`, `run`, `command`, `command_file`, `branch_prefix`, `resume` (`pr`, `branch`, `head`, or `null`), and the `progress` and `finish` command lines. `status` lists each queued item with its state (`free`, `held`, `expired`, `conflict`), attempt, owner, run, end and recorded facts: the operator's view, read from GitHub only.
- **Heads:** `--head` takes the full 40-character SHA, the form GitHub reports, and the worker stores it in lower case; an abbreviated SHA is an invalid argument (exit `2`), because the worker compares recorded heads with the remote head.
- **Exit codes:** `0` `claimed`, `continued`, `written`, `already`, `read`, `dry-run`; `1` `idle`, `waiting`, `lost`, `ended`, `refused`, `not-owner`, `failed`; `2` invalid arguments or an invalid `CODEX_WORKER_*_MINUTES`; `3` `unreadable`.
