# ADR-012: How Model Sessions Are Started Without the PO

**Status:** Accepted; amended by ADR-016 (the account of dispatcher-started sessions); amended for the session turn limit (Epic #160, 2026-12-08) and amended for two sessions at once (Epic #726, 2027-01-02)
**Date:** 2026-10-10
**Related:** #289 (spike), #160 (E5, E6), #306, #308, #304, #518, #522, #787, #726, #1229, ADR-006, ADR-007, ADR-009, ADR-010
**Supersedes:** ADR-003
**Amends:** ADR-002's "the dispatcher invokes executors via API calls, not embedded sessions" and "executor sessions run outside GitHub Actions"
**Effective when:** #314 (implementation sessions) and #317 (allowance and reserve) are merged. #315 (review of Codex-implemented stories), #316 (pause and resume at a usage limit), #318 (`gh` with GraphQL for `/merge`) and #319 (refinement sessions, Epic #306) complete it. Until #314 lands, the dispatcher's current API loop is what the code does; it must not be used with a metered key (spec #160). The Epic #518 amendment takes effect when the PO merges this ADR update; #522 must implement and prove the local Codex path before it is used for unattended work. The WSL 2 amendment (Epic #518, 2026-12-05, #787) takes effect when the PO merges it in its own decision-document PR; #788 implements the revised route only after that merge. The two sessions at once amendment (Epic #726, 2027-01-02, #1229) takes effect when the PO merges it in its own decision-document PR and the F4 code stories #1230 and #1231 are merged; until then the dispatcher runs one model session at a time.

## Context

The dispatcher starts implementation sessions through an embedded loop that calls the Anthropic and OpenAI APIs with metered keys (ADR-003). Spec #160 forbids metered API use: all autonomous model work runs on the PO's subscriptions, with a reserve of the allowance kept for the PO (E5, E6). ADR-009 adds refinement sessions, and ADR-006 leaves the review of Codex-implemented stories on the API path until this ADR.

Spike #289 compares two ways to start a session without the PO:

- **A.** A Claude Code cloud session started by a routine (schedule or API trigger).
- **B.** The GitHub Actions dispatcher starting Claude Code on the runner (`claude-code-action` or `claude -p`), signed in with a subscription OAuth token from `claude setup-token`.

The spike checks the provider's terms before any trial session is started, because the check costs no allowance and a trial does.

## Decision

Accepted by the PO on 2026-10-10 after the trial; the merge of this ADR is the approval (ADR-011). The trial is recorded under [Trial record](#trial-record) and [Findings per criterion](#findings-per-criterion).

Claude model sessions continue to be started by the GitHub Actions dispatcher, which runs Claude Code on the runner signed in with the PO's subscription token (`CLAUDE_CODE_OAUTH_TOKEN` from `claude setup-token`). No API key is used. This is candidate B, and it applies to these Claude session kinds:

- **Implementation:** the dispatcher starts `/implement` for the next ready story.
- **Refinement:** the Tech Lead's scheduler (ADR-009) starts refinement sessions the same way.
- **Review of a Codex-implemented story:** the dispatcher starts `/review` the same way, replacing the API call ADR-006 left in place.

Before it starts a Claude session, the dispatcher reads the five-hour and weekly allowance from a one-turn Claude Code run and starts nothing when either is below the PO's reserve.

### Codex Plus amendment (Epic #518, 2026-11-11)

*Superseded in part by the [WSL 2 amendment (Epic #518, 2026-12-05)](#wsl-2-amendment-epic-518-2026-12-05): the scheduling in the Codex app and the condition that the computer and app must be running no longer apply. The text below is kept as written.*

Codex may also execute unattended refinement, implementation and fix rounds through scheduled tasks in the signed-in Codex app on the PO's computer, using the PO's existing Plus subscription. The computer and app must be running for a task to start. This local path complements the Claude path above; Codex is not started on the GitHub Actions runner. It uses no OpenAI API key, metered API billing, copied interactive login in CI, or Business/Enterprise subscription. If the local Plus path cannot meet the safety and evidence requirements, implementation stops for a new PO decision rather than changing the authentication or billing model.

Assignment, the current owner, progress, interruption, and handoff are recorded as durable GitHub facts. The scheduled worker claims assigned work and checks those facts before starting or resuming, so repeated task runs and a lost response after a GitHub write cannot create duplicate sessions or discard pushed commits. The worker resumes from the recorded issue, PR, branch and head SHA after an interruption; local app state is not the authority for ownership or completion. The exact queue, claim and polling mechanics belong to #522.

When the computer or app is unavailable, or a usage limit or reserve blocks a start, Codex-assigned work remains waiting and resumable. It is not automatically reassigned to Claude. Before each new Codex session, the worker enforces a PO reserve of **10% of the five-hour allowance and 20% of the weekly allowance**, with both thresholds configurable without a code change. It also protects Claude capacity for independent review before taking in new Codex work. If the necessary allowance or review capacity cannot be confirmed, the worker waits rather than starting unchecked.

Claude independently reviews Codex PRs against their **current head SHA**. Blocking findings return to a bounded Codex fix round, followed by tests and renewed independent review of the new head. Codex does not review its own PR for approval. Codex work supplies the same tests, PR evidence and handoff as Claude work. The existing independent approval, required-check, unresolved-thread, merge-ownership, fresh-refresh and PO decision gates remain in force; this amendment grants no merge or product-decision exception.

### WSL 2 amendment (Epic #518, 2026-12-05)

This amendment records spec 518 decisions A–D (`specs/518-codex-unattended-executor/spec.md`) and adds no product decision. It supersedes the desktop scheduling of the Codex Plus amendment of 2026-11-11 (scheduled tasks in the Codex app) and its condition that the computer and app must be running.

**A. Scheduled local execution in WSL 2.** The local Codex worker runs in WSL 2 (Ubuntu) with Codex CLI signed in with the PO's ChatGPT Plus subscription. Windows Task Scheduler starts the WSL launcher every 30 minutes while the PO is logged on, skips a new run while one is active and limits each run to four hours. When the laptop, WSL or the worker is unavailable, work stays waiting and resumable as before. Rejected: scheduled tasks in the Windows Codex app, because Bash exits with `-1073741502` (`0xC0000142`) in both the elevated and unelevated app sandboxes, and the worker, hooks and session contracts require Bash.

**B. Claim outside the sandbox, execute inside it.** The launcher runs the allowance read and the claim outside the Codex sandbox. Only a successful claim with an item starts `codex exec`, with the invocation in the prompt; a refusal, an invalid or unreadable result or a timeout starts no session. Model execution uses subscription authentication; no OpenAI or Codex API key is used. The sandbox can reach only `api.github.com` and `github.com`. It receives `GH_TOKEN` and never `CLAUDE_CODE_OAUTH_TOKEN`, which stays outside it. Rejected: running the claim or the Claude allowance probe inside the sandbox, because the claim belongs to the launcher and the probe needs a token that must stay outside.

**C. Token delivery.** `GH_TOKEN` and `CLAUDE_CODE_OAUTH_TOKEN` are Windows user environment variables passed to WSL through `WSLENV`. Token values are never written to a file, repository, log or comment. Rejected: storing or copying either token into launcher files, configuration, logs or GitHub artifacts.

**D. Replace the Windows desktop sandbox setup.** The WSL setup replaces the Windows desktop sandbox setup. On the PO's laptop on 2026-12-05, WSL 2 ran Bash, Python 3 and jq in the sandbox, and the network allowlist reached only the two GitHub hosts. That setup evidence is not the live proof, which stays with #543. Rejected: keeping the Windows desktop app with a push workaround, because it restored `git push` only and the Bash failures still prevent running the worker.

**Unchanged.** The Claude path in GitHub Actions, the reserves (10% of the five-hour and 20% of the weekly Codex allowance, both configurable without a code change), Claude's protection of review capacity, independent Claude review of the current head SHA, the merge gates, the wait-and-resume contract and the ban on automatic Claude failover stay as stated above.

Candidate A (cloud sessions started by a routine) is not chosen. It worked for implementation, but GitHub GraphQL is blocked there by design, so `/merge`'s merge gate cannot run.

Provider terms (2026-10-08): both candidates are allowed; see [Provider terms check](#provider-terms-check). No pay-per-use billing is involved: the PO confirmed on #289 on 2026-10-08 that usage credits are off and the API console balance is zero with auto-reload off, and every session that reported its allowance showed `overageStatus: "rejected"`.

### Session turn limit amendment (Epic #160, 2026-12-08)

This amendment records spec #160 → Decisions (E13, "The session turn limit becomes a setting the PO can raise", 2026-12-06) and adds no product decision. It makes the session turn limit configurable without a code change, within a cap of 150. It does not change ADR-003, which is superseded by this ADR and keeps its table as history.

- **Variable:** the repository variable `AGENT_MAX_TURNS`, passed by the dispatcher workflow to every dispatcher session. The PO sets it; no code change is needed.
- **Default:** 60 when the variable is unset.
- **Valid range:** whole numbers from 60 to 150. A value outside the range, or one that is not a whole number, gives 60 and a line in the run log, so a wrong setting cannot use up the five-hour window.
- **Hand-off point:** `/implement` stops starting new work at two thirds of the configured limit, rounded down: 40 at 60, 73 at 110, 100 at 150. The hand-off point follows the limit instead of a fixed 40 turns.
- **Wall-clock bound unchanged:** `AGENT_MAX_WALLCLOCK_SECONDS` stays 3 hours per dispatcher job, shared by every session in that job. A session that runs out of it stops as it does today. The turn limit does not change this bound.
- **Hand-off waits for the PO:** a story that is handed off still waits for the PO's `/unblock` (#730). No automatic continuation is added.

### Two sessions at once amendment (Epic #726, 2027-01-02)

This amendment records the check of Anthropic's terms that spec #726 requires before the dispatcher runs two model sessions at once (spec #726 → Decisions, "The terms check comes first, and the Epic stops if the PO does not accept it", 2026-12-06; issue #1229). It is a decision-document PR that only the PO merges (ADR-011). No second model session runs at the same time as another before that merge. The check was done on 2027-01-02 by a Claude Opus 5.5 session; every page below was read on 2027-01-02. The documentation pages carry no date of their own. This is a reading of published terms by an agent, not legal advice; the PO's merge is the decision.

**The check.** The [Provider terms check](#provider-terms-check) of 2026-10-08 is the model. Each rule that bears on two unattended sessions at once, as read on 2027-01-02:

Consumer Terms of Service, effective Oct 8, 2025 (unchanged since the check of 2026-10-08), section 3 — <https://www.anthropic.com/legal/consumer-terms>:

> Except when you are accessing our Services via an Anthropic API Key or where we otherwise explicitly permit it, to access the Services through automated or non-human means, whether through a bot, script, or otherwise.

Section 2 of the same terms:

> You may not share your Account login information, Anthropic API key, or Account credentials with anyone else. You also may not make your Account available to anyone else.

Changed since 2026-10-08: the page now gives this as two sentences; the check of 2026-10-08 quoted it as one. The rule is the same. The terms say nothing about concurrent or simultaneous sessions.

Claude Code, Legal and compliance — <https://code.claude.com/docs/en/legal-and-compliance>:

> Consumer Terms of Service - for Free, Pro, Max, and Ultra users

> Advertised usage limits for Pro, Max, and Ultra plans assume ordinary, individual usage of Claude Code and the Agent SDK.

> **OAuth authentication** is intended exclusively for purchasers of Claude Free, Pro, Max, Ultra, Team, and Enterprise subscription plans and is designed to support ordinary use of Claude Code and other native Anthropic applications.

> Anthropic does not permit third-party developers to offer Claude.ai login into their own applications, or to route requests through Free, Pro, Max, or Ultra plan credentials on behalf of their users. Moreover, developers may not collect, store, or intermediate Claude.ai credentials or session tokens — sign-in to a Claude account must complete through Anthropic's own flow.

> Nor does it prevent an end user from signing in to the unmodified Claude Code binary with their own Claude subscription, including where a platform hosts Claude Code as described under *Can customers offer Claude Code in their products?* above.

> Anthropic reserves the right to take measures to enforce these restrictions and may do so without prior notice.

Changed since 2026-10-08: the page adds the Ultra plan to each rule, the sentence "Moreover, developers may not collect, store, or intermediate Claude.ai credentials or session tokens", the sentence "Nor does it prevent an end user […]", and a section "Can customers offer Claude Code in their products?" for products that run Claude Code for their own end users. "Ordinary, individual usage" is still not defined and has no number.

Authentication, "Generate a long-lived token" — <https://code.claude.com/docs/en/authentication>:

> For CI pipelines, scripts, or other environments where interactive browser login isn't available, generate a one-year OAuth token with `claude setup-token`

> This token authenticates with your Claude subscription and requires a Pro, Max, Ultra, Team, or Enterprise plan.

Claude Code GitHub Actions — <https://code.claude.com/docs/en/github-actions>:

> **Automation mode**: when the workflow provides a `prompt` input, Claude runs without waiting for a mention, subject to the [checks on who can trigger runs](#who-can-trigger-runs).

> For a secret shared across repositories, use a Claude Console API key that keeps working after its creator leaves […]. Avoid an OAuth token, which is tied to the subscription of the person who ran `claude setup-token`.

> If you authenticate with an OAuth token, runs use your Claude subscription instead of API billing.

Changed since 2026-10-08: the automation mode sentence is reworded (it read "With a `prompt` input, the Claude Code GitHub Action runs in automation mode on any GitHub event, including a cron schedule") and the advice to avoid an OAuth token for a secret shared across repositories is new.

Pages on sessions at the same time. No page read states a limit on the number of concurrent sessions. Anthropic documents parallel sessions as ordinary use of Claude Code:

- Common workflows, "Run parallel sessions with worktrees" — <https://code.claude.com/docs/en/common-workflows>: "Work on a feature in one terminal while Claude fixes a bug in another, without the edits colliding." and "Run the same command with a different name in a second terminal to start an isolated parallel session."
- Agent teams — <https://code.claude.com/docs/en/agent-teams>: "Agent teams let you coordinate multiple Claude Code instances working together." and "Start with 3-5 teammates for most workflows."
- Using Claude Code with your Pro or Max plan — <https://support.claude.com/en/articles/11145838-using-claude-code-with-your-pro-or-max-plan>: "Pro and Max plans have a five-hour session limit and a weekly limit." and "These limits are shared across Claude and Claude Code, meaning all activity in both tools counts against the same limits."
- Automate work with routines — <https://code.claude.com/docs/en/routines>: "Scheduled tasks draw down subscription usage the same way interactive sessions do." Changed since 2026-10-08: the page now calls routines scheduled tasks.

Usage Policy, effective Dec 8, 2026 — <https://www.anthropic.com/legal/aup>:

> Agentic use cases must comply with the Usage Policy. Users are responsible for ensuring that agents they build or deploy, including actions those agents take through tools, browsers, or connected systems, comply with this Usage Policy.

Changed since 2026-10-08: the policy was effective September 15, 2025 then. Its platform-abuse rules concern activity across multiple accounts and automated account creation; the dispatcher uses one account and creates none. It adds no restriction on the number of coding sessions.

**The reading.** Two sessions at once, one implementation or fix round in the long lane and one refinement, review or other session that writes no code in the short lane, on the PO's one subscription under the same reserve, keeps to a fair reading of these terms. The reasons:

- **Permission for unattended use is unchanged.** The explicit permission that the check of 2026-10-08 found for candidate B still stands: Anthropic documents the `claude setup-token` token for "CI pipelines, scripts" and for the GitHub Action's automation mode. Nothing in the terms ties that permission to one session at a time.
- **Individual.** Both sessions are the PO's own: one purchaser, one account, the unmodified Claude Code, on the PO's own repository, with the token as a secret of that one repository and used only by the PO's own workflows. No one else's requests go through the PO's credentials, so the rules on third-party developers, sharing an account and intermediating credentials do not apply. The advice to avoid an OAuth token for a secret shared across repositories concerns a team's shared secret; this token is one person's, in one repository.
- **Ordinary.** Anthropic's own documentation presents parallel sessions as a normal way to work: two terminals with a session each, and agent teams of three to five instances. Two sessions, one of which writes no code, are fewer than those examples. The PO's view (spec #726 → Decisions, 2026-12-06) is that two sessions at once is ordinary human behavior; that view is the PO's, and this reading agrees with it.
- **Bounded.** Two sessions draw from the same five-hour and weekly limits as one; the plan's limits are shared across all activity, so a second session adds no allowance. The dispatcher keeps the PO's reserve and the daily session limit for both lanes together, and never starts a third session. So the total use stays within the same bounds as today; only the order changes, so that short work does not wait behind a long session.

**Remaining risk.** "Ordinary, individual usage" still has no number, and Anthropic may enforce without notice. The check of 2026-10-08 named "many parallel sessions around the clock" as a use that may not be a fair reading; two sessions under a daily limit and a reserve is far from that, but nothing in the terms settles where the line is. The PO can ask Anthropic through the contact on the Legal and compliance page if a firmer answer is wanted. If Anthropic changes the terms or states a limit on concurrent sessions, this amendment is revisited (see [Consequences](#consequences)).

**The decision it asks the PO to accept** (spec #726 → Scope and Decisions):

- At most two model sessions at once, and at most one in each lane.
- The short lane runs refinement, review and any other session kind that writes no code; the long lane runs implementation and fix rounds.
- Both lanes use the same reserve (`RESERVE_FIVE_HOUR_PERCENT`, `RESERVE_WEEKLY_PERCENT`) and the same daily session limit (`USAGE_LIMIT_SESSIONS_PER_DAY`).
- No third session, also under pacing.
- No pay-per-use billing: usage credits stay off.

**Rejected:**

- More than two sessions at once — it goes beyond what this check covers (spec #726 → Scope → Out; Decisions, "At most two sessions, also under pacing", 2026-12-02).
- A different reserve for each lane — a higher reserve for the long lane keeps room for short jobs, but that allowance is lost when there are none (spec #726 → Scope → Out; Decisions, "The same reserve in both lanes", 2027-01-01).
- Two sessions at once without this check — the stake is the PO's account, including the PO's own interactive use (spec #726 → Decisions, 2026-12-06).

**Effect.** This amendment takes effect when the PO merges it and the F4 code stories #1230 and #1231 are merged. Until then the dispatcher runs one model session at a time. If the PO does not merge it, #1230 and #1231 do not start and Feature #1203 returns to the PO as a scope change (spec #726 → Pre-mortem). The merge, review and PO gates are unchanged.

## Consequences

- `scripts/merge-gate-summary` keeps using `gh` with GraphQL. The Actions runner provides it; no script change is needed for `/merge`.
- The embedded API loop in `scripts/dispatcher-invoke.sh` and the API-key secrets are removed in the follow-up work under #308 (#314, #315).
- ADR-002's runner choice and five-minute poll stand for Claude. Its "the dispatcher invokes executors via API calls" and "executor sessions run outside GitHub Actions" are replaced for Claude: those sessions run inside Actions jobs on the subscription. Epic #518 adds the separate local Codex path described above.
- A Claude session is bound by the Actions job limit and gets a fresh runner each time. A session stopped by a usage limit leaves its pushed commits on the branch and is started again after the reset. This has not been observed yet; #316 must prove it.
- The Claude session holds `PROJECT_TOKEN`, which can merge. Until a narrower credential exists, the merge gate rests on the command instructions and branch protection, as it does today. ADR-016 moves the dispatcher-started sessions to their own GitHub App once it is effective.
- The allowance reading depends on a field (`unifiedWindows`) that Anthropic does not document. If it disappears, the dispatcher must stop starting sessions, not start them unchecked.
- "Ordinary, individual usage" is the limit Anthropic sets on subscription use and it has no number. One session at a time keeps to a fair reading of it. Amended 2027-01-02: two sessions at once, at most one per lane, also keeps to a fair reading of it; see [Two sessions at once amendment (Epic #726, 2027-01-02)](#two-sessions-at-once-amendment-epic-726-2027-01-02).
- Revisit if Anthropic changes the terms or the token, if GraphQL becomes available in cloud sessions, or if the allowance can no longer be read.

## Provider terms check

Done 2026-10-08 by a Claude Opus 5.5 session, before any trial session. All sources were retrieved on 2026-10-08. The documentation pages carry no date of their own. This is a reading of published terms by an agent, not legal advice.

### The rule

Consumer Terms of Service, effective October 8, 2025, section 3 (list of things the user may not do) — <https://www.anthropic.com/legal/consumer-terms>:

> Except when you are accessing our Services via an Anthropic API Key or where we otherwise explicitly permit it, to access the Services through automated or non-human means, whether through a bot, script, or otherwise.

Section 2 of the same terms:

> You may not share your Account login information, Anthropic API key, or Account credentials with anyone else or make your Account available to anyone else.

Claude Code, Legal and compliance — <https://code.claude.com/docs/en/legal-and-compliance>:

> Your use of Claude Code is subject to: […] Consumer Terms of Service - for Free, Pro, and Max users

So unattended use of the subscription is allowed only where Anthropic explicitly permits it. The question for each candidate is whether such a permission exists.

### Candidate A: cloud sessions started by a routine

Automate work with routines — <https://code.claude.com/docs/en/routines>:

> Routines are available on Pro, Max, Team, and Enterprise plans.

> Each example pairs a trigger type with the kind of work routines are suited to: unattended, repeatable, and tied to a clear outcome.

> Routines draw down subscription usage the same way interactive sessions do.

> When a routine hits your subscription usage limit, organizations with usage credits turned on can keep running routines on metered overage. Without usage credits, additional runs are rejected until your usage window resets.

> Routines are in research preview. Behavior, limits, and the API surface may change.

**Reading: allowed.** Routines are an Anthropic product for unattended runs on a subscription. This is an explicit permission. With usage credits off (PO confirmation on #289, 2026-10-08) a run at the limit is rejected and not billed.

### Candidate B: GitHub Actions with a subscription OAuth token

Authentication, "Generate a long-lived token" — <https://code.claude.com/docs/en/authentication>:

> For CI pipelines, scripts, or other environments where interactive browser login isn't available, generate a one-year OAuth token with `claude setup-token`

> This token authenticates with your Claude subscription and requires a Pro, Max, Team, or Enterprise plan.

Claude Code GitHub Actions — <https://code.claude.com/docs/en/github-actions>:

> `CLAUDE_CODE_OAUTH_TOKEN`: an OAuth token that authenticates with your Claude subscription, available on Pro, Max, Team, and Enterprise plans. Generate one by running `claude setup-token` locally.

> With a `prompt` input, the Claude Code GitHub Action runs in automation mode on any GitHub event, including a cron schedule.

> If you authenticate with an OAuth token, runs use your Claude subscription instead of API billing.

**Reading: allowed**, for both `claude-code-action` and plain `claude -p`. Anthropic documents the token for "CI pipelines, scripts" and names the repository secret to store it in. Two conditions follow from the documentation:

- `claude -p` must not be run with `--bare`: "Bare mode does not read `CLAUDE_CODE_OAUTH_TOKEN`" (Authentication page). Bare mode needs an API key, which the spike forbids.
- The token is the PO's account credential. It may be used only by the PO's own workflows. The repository is public with the PO as sole collaborator; GitHub does not pass secrets to fork pull requests, and no workflow that uses the token may be triggerable by another person.

### What limits both candidates

Legal and compliance, "Acceptable use" and "Authentication and credential use":

> Advertised usage limits for Pro and Max plans assume ordinary, individual usage of Claude Code and the Agent SDK.

> **OAuth authentication** is intended exclusively for purchasers of Claude Free, Pro, Max, Team, and Enterprise subscription plans and is designed to support ordinary use of Claude Code and other native Anthropic applications.

> Anthropic does not permit third-party developers to offer Claude.ai login into their own applications, or to route requests through Free, Pro, or Max plan credentials on behalf of their users.

> Anthropic reserves the right to take measures to enforce these restrictions and may do so without prior notice.

> For questions about permitted authentication methods for your use case, please contact sales.

The third-party restriction does not apply: the PO is the purchaser, runs the unmodified Claude Code on the PO's own repository and offers nothing to other users.

**Remaining risk.** "Ordinary, individual usage" is not defined and has no number. One story at a time on one person's repository is a fair reading of it; many parallel sessions around the clock may not be. Nothing in the terms settles where the line is, and Anthropic may enforce without notice. The PO can ask Anthropic through the contact named above if a firmer answer is wanted before the trial.

The Usage Policy (effective September 15, 2025, <https://www.anthropic.com/legal/aup>) adds no restriction on unattended coding sessions; it says agentic use must comply with the policy like any other use.

## Documented behavior before the trial

Read from the documentation on 2026-10-08. This table is what was known before the trial. What the trial observed is under [Findings per criterion](#findings-per-criterion); where the two differ, the findings count.

| Criterion | What the documentation says | Source |
|---|---|---|
| 3. Reading the allowance | Claude Code passes `rate_limits.five_hour.used_percentage`, `rate_limits.seven_day.used_percentage` and their `resets_at` times to a status line script. They appear "only for claude.ai Pro and Max subscribers" and "only after the first API response in the session". Whether a script can get them from a non-interactive `claude -p` run or inside a cloud session is not documented. | [statusline](https://code.claude.com/docs/en/statusline) |
| 4. Branch naming (A) | "Claude pushes its work to a branch prefixed with `claude/` unless your prompt directs it to push to another branch." | [routines](https://code.claude.com/docs/en/routines) |
| 5. At a usage limit | "Claude Code blocks further requests until the reset time shown in the message." A routine run at the limit is rejected (quote above). A non-interactive run ends with error category `rate_limit`. | [errors](https://code.claude.com/docs/en/errors), [headless](https://code.claude.com/docs/en/headless) |
| 7. `gh` with GraphQL (A) | "the proxy rejects requests to GitHub's GraphQL endpoint with a 403 […] The restriction applies to every request through the proxy regardless of the credentials you supply, so a `GH_TOKEN` you set gets the same 403." `gh` is pre-installed and REST calls through `gh api` work. | [cloud-environments](https://code.claude.com/docs/en/cloud-environments) |
| 1. Start without the PO (A) | Schedule triggers: "The minimum interval is one hour". API trigger: an HTTP POST with a routine-scoped bearer token starts a session. | [routines](https://code.claude.com/docs/en/routines) |
| 2. Shared allowance (A) | "cloud sessions share rate limits with all other Claude and Claude Code usage within your account". | [claude-code-on-the-web](https://code.claude.com/docs/en/claude-code-on-the-web) |

## Trial record

Time box: five working days from 2026-10-08 16:35 UTC (PO comment on #289), ending 2026-10-15. The PO read the quotes above and released both candidates for trial in the same comment. `CLAUDE_CODE_OAUTH_TOKEN` exists as a repository secret since 2026-10-08 16:32 UTC.

### Reading the allowance (criterion 3, E5): a script can

Observed 2026-10-08, Claude Code 2.1.293, on the PO's machine, signed in with the subscription and with no API key in the environment (`apiKeySource: "none"` in the session's init message).

A non-interactive run, `claude -p "<prompt>" --output-format stream-json --verbose`, emits one `rate_limit_event` line. Its `rate_limit_info` held:

- `unifiedWindows.five_hour.utilization` 0.19 and `unifiedWindows.seven_day.utilization` 0.29, each with a `resetsAt` time in Unix seconds;
- `status: "allowed"`;
- `overageStatus: "rejected"` with `overageDisabledReason: "org_level_disabled"`, which matches the PO's confirmation that usage credits are off.

So the remaining allowance is one minus the utilization, readable with `jq`. Limits of this finding:

- Reading costs one model request. The probe used one Sonnet turn; a cheaper model and a shorter prompt have not been tried.
- The SDK reference documents `rate_limit_event` with `status`, `resetsAt` and `utilization` ([typescript](https://code.claude.com/docs/en/agent-sdk/typescript)). `unifiedWindows`, which carries both windows at once, is not in that reference and may change without notice.
- The same event was later seen on a GitHub-hosted runner with the OAuth token (candidate B, below). Reading it from inside a cloud session (candidate A) was not tried.
- Sending `/usage` as the prompt did not work from Git Bash, which rewrote it to a file path. It has not been tried from another shell.

The local probe output is not in the repository and has no link. The candidate B run below shows the same event on a GitHub-hosted runner.

### Candidate B: minimal session on a GitHub-hosted runner

A throwaway workflow on branch `claude/spike-session-start-trial-b` (not for merge) installs Claude Code with `npm`, runs one `claude -p` turn with `CLAUDE_CODE_OAUTH_TOKEN` and no API key, and calls GitHub GraphQL through `gh`. It is triggered by a push to that branch; a schedule or `workflow_dispatch` trigger needs the file on `main`, so the five-minute poll itself is not exercised here.

| Run | Result |
|---|---|
| [37811036581](https://github.com/LauraMardones/headless-pr-workflow/actions/runs/37811036581) | Session failed: `401 OAuth access token is invalid`. `gh` GraphQL worked. |
| [37811243108](https://github.com/LauraMardones/headless-pr-workflow/actions/runs/37811243108) | Same 401. The stored secret has the expected `sk-ant-oat` prefix but contains one whitespace character (length 109). |
| [37811391159](https://github.com/LauraMardones/headless-pr-workflow/actions/runs/37811391159) | With the whitespace stripped in the job (length 108): session succeeded, `apiKeySource: "none"`, one Haiku turn. `rate_limit_event` reported five-hour utilization 0.21 and weekly 0.29, with `overageStatus: "rejected"`. `gh` 2.102.0 answered a GraphQL query for PR #309's review threads with the job's `GITHUB_TOKEN`. |

Findings so far for candidate B, all from the last run:

- **Criterion 2 (runs on the subscription): pass** for a minimal session. No API key was passed to the job.
- **Criterion 3 (allowance readable): pass.** The same event as on the PO's machine, at the cost of one Haiku turn.
- **Criterion 7 (`gh` with GraphQL): pass** for a repository query with `GITHUB_TOKEN`. Projects v2 writes need `PROJECT_TOKEN`, as the dispatcher already uses; not re-tested.
- **Setup note (criterion 6):** a token pasted with a trailing space or line break is stored as given and fails with a 401 that does not name the cause. The secret should be saved again without the whitespace, or the job must strip it.

Allowance before and after, as the sessions reported it: five-hour 0.19 (local probe, Sonnet) then 0.21 (this run, Haiku); weekly 0.29 both times. The PO's other use in between is not known, so the difference is not the cost of the probes.

### Full sessions on real work (2026-10-10)

Both sessions ran `/implement` on a small task written for the trial, on Sonnet, with a WIP exception from the PO ([#289 comment](https://github.com/LauraMardones/headless-pr-workflow/issues/289#issuecomment-6064792151)). The PO created the routine and committed the workflow file, because the desktop app does not let an agent session create an unattended agent. That is setup; neither session needed a PO action after it. The PO confirmed that the routine started from its schedule, not from "Run now".

| | Candidate A: routine, cloud session | Candidate B: Actions runner, OAuth token |
|---|---|---|
| Task and PR | #310, PR #312 | #311, PR #313 |
| Evidence | [session](https://claude.ai/code/session_01AESqLg4wUKr9oreJmRbdY9), [Session Summary](https://github.com/LauraMardones/headless-pr-workflow/pull/312#issuecomment-6096394547) | [run 38043641593](https://github.com/LauraMardones/headless-pr-workflow/actions/runs/38043641593), [Session Summary](https://github.com/LauraMardones/headless-pr-workflow/pull/313#issuecomment-6096398127) |
| Branch | `claude/issue-310-adr-index` | `claude/issue-311-adr-header-test` |
| Result | One file changed as scoped, CI `pytest` green, Session Summary posted, PR ready for review | Same |
| Could not do | `scripts/ac-summary.sh` and board writes (GraphQL 403); `pytest` had to be installed first | Nothing failed. It skipped the board write although `gh` with GraphQL was available |
| Allowance | Not read from inside the session; the PO reads it on the usage page | Read by the job: five-hour 0.05 before, 0.07 after; weekly 0.02 before and after |

Cost. The two sessions ran at the same time, so the 0.02 rise in the five-hour window is their sum plus two Haiku probe turns, not the cost of either one. The PO's usage page before both: session 4%, week 2%, campaign credit US$20 of US$100 left, usage credits 0 EUR. After both: session 8%, week 3%, campaign credit still shown as US$20 of US$100, usage credits 0 EUR. So all trial work on 2026-10-10 together moved the five-hour window by at most 4 points and the week by 1 point. That total also includes the PO's desktop Claude Code session that ran the spike. The split between campaign credit and plan allowance for candidate A could not be established: the credit is shown in whole dollars and did not change, so session A cost less than the display can show, or was not charged to the credit. No finding in this ADR depends on the campaign credit except the cost of candidate A, which is not chosen. Session B reported 11 turns in 45 seconds.

### Refinement session (issue #319)

Issue #319 added `dispatcher-invoke.sh --refine <n>` and the `refine_issue` input of the Dispatcher workflow (`docs/DISPATCHER-CONFIG.md` → Refinement sessions). The proof run is a PO-triggered run on the runner: one refinement session on a low-risk issue, started through `refine_issue` with no PO action after setup.

| Item | Record |
|---|---|
| Run URL | not yet run |
| Issue refined | not yet run |
| Allowance before and after | not yet run |
| Decision blocker, `/unblock` and next session | not yet run |

This row set is filled in when the run has happened; criterion 8 stays open for refinement until then.

## Findings per criterion

| # | Criterion | A: routine, cloud session | B: Actions runner, OAuth token |
|---|---|---|---|
| 1 | Starts without the PO | **Pass.** Started by the routine. A schedule cannot run more often than hourly; the five-minute poll would have to fire the routine's API trigger (not tried). | **Pass** for an Actions event. The trial used a push trigger; the dispatcher's existing cron is the same kind of event (not re-tried with the token). |
| 2 | Runs on the subscription | **Pass**, but cloud sessions draw the campaign credit first until 2026-11-05, so the cost seen now is not the steady-state cost. | **Pass.** `apiKeySource: "none"`; no API key in the job. |
| 3 | Reserve can be enforced | **Partial.** Reading the allowance from inside the session was not tried. A job outside it can read it first, which needs candidate B's token anyway. | **Pass.** The job read both windows and started the session only above the reserve (10% and 20%). |
| 4 | Branch naming | **Pass** when the prompt names the branch. | **Pass.** |
| 5 | Pauses cleanly at a limit | **Not observed.** Documented: further runs are rejected until the window resets. | **Not observed.** Documented: requests are blocked until the reset; a `claude -p` run ends with error `rate_limit`. Work already pushed stays on the branch. |
| 6 | Simple for the PO | One routine per kind of work, set up in a web form; connectors must be removed by hand; research preview. | One secret, one workflow. A token saved with stray whitespace fails with an unexplained 401. The token lasts one year. |
| 7 | `gh` with GraphQL | **Fail.** 403 by design; `scripts/merge-gate-summary` cannot run. | **Pass.** |
| 8 | All three session kinds | Implementation tried. Refinement and review not tried. `/merge` cannot run here (criterion 7). | Implementation tried. Review not tried; nothing found that would prevent it. Refinement: the start step exists since issue #319 (see [Refinement session](#refinement-session-issue-319)); the proof run is not yet recorded. |
| 9 | Isolation and safety | Isolated VM; GitHub credentials stay outside the session. | Fresh runner per job, but the session holds `PROJECT_TOKEN`, which can merge. Only the instructions and branch protection stop it. |

Not established, by PO decision of 2026-10-10 not to spend more allowance on the trial: behavior at a real usage limit (criterion 5, now #316), a refinement session (#319) and the review of a Codex-implemented story (#315). Criteria 5 and 8 stay open until those stories land.
