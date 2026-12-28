# Epic #160: Autonomous story-level execution dispatcher

**Epic issue:** #160
**Milestone:** 6 — Autonomous Execution

## Goal

A story that is refined, has no open hard dependency and fits a bounded implementation session is implemented, reviewed, merged and cleaned up without the PO while the required GitHub and subscription capacity is available. Decision blockers, closure confirmations, Red flow-health alerts and the PO's own merge of a PR that changes decision documents (ADR-011) remain PO touchpoints. Capacity stops and stories that exceed the session budget follow the explicit stop and restart rules in E5–E12; they are checked separately from the normal delivery flow.

Today every step has a command, but the PO still starts each one by hand and relays work between them. The PO can make product judgments but cannot do code review, so that relay is the main bottleneck. The dispatcher foundation is delivered; what still needs the PO in the story cycle is review, approval, merge and cleanup.

This Epic owns the delivery flow after a story is ready, including a safe stop and the prescribed restart when normal delivery cannot continue. Refinement and slicing, lower GitHub request consumption, smaller files and cheaper code reading have their own owners. Their progress affects which stories can demonstrate the normal flow, but this Epic does not promise that every refined story finishes within one session or that external capacity is always available.

## Scope

In, delivered:

- A dispatcher that starts implementation for ready stories without the PO, within the WIP limit the PO sets in the repository variable `WIP_LIMIT_IMPLEMENTATION`, with no file overlap.
- Slack notifications for decision blockers, closure confirmation requests, Red flow health, a reached budget cap and dispatcher errors.
- One Slack notification when an item becomes ready for refinement. It stays in use until Epic #306 makes refinement start without the PO.
- Daily budget caps per executor type, and a pause switch (`DISPATCHER_ENABLED`).
- Automatic resume after the PO answers a decision blocker, and a check against documented decisions before a blocker is raised.
- The test suite runs in CI on every PR.
- The dispatcher skips items that are not stories.

In, remaining:

- Review without the PO: one Codex review of finished work, and an approval gate satisfied by independent review on the current head (ADR-006, ADR-007).
- Merge and cleanup without the PO and without a model call.
- The test check is required for merge. Today it runs but does not block: `docs/required-check-policy.json` still declares required checks absent.
- A decision, recorded in an ADR, on how implementation and refinement sessions are started (#289).
- All autonomous model work runs on the PO's existing subscriptions. Only the included allowance may be used. Metered APIs, paid credits and overage charges are excluded.
- A usage limit the PO sets, including a reserve of the PO's subscription allowance for the PO's own use. The PO can change it without a code change.
- Notifications that need PO action are not lost when a delivery fails.
- A decision blocker can be decided from the notification: it states the question, the options and a recommendation.
- An end-to-end proof in this repository: three consecutive stories eligible for the normal-flow trial, each from ready to cleanup without PO action. The eligibility rules are recorded before the trial, as specified below.
- Separate proof that a GitHub-capacity stop and a story that exceeds the session budget preserve progress, expose the cause and follow the prescribed restart rules (E12).
- A stop on repeated failed sessions: the dispatcher starts no new session, tells the PO once, and starts again only after a PO action (#503).
- After the PO merges a PR that changes decision documents, the story reaches `Done` and cleanup with no further PO action (#505).
- A story whose `/implement` session left a draft PR behind continues on its existing branch and draft PR, and does not hold a WIP place with no session at work (#578). Two cases: a session that failed, continued after the PO's `/unblock`; and a session that stopped silently after its push, continued after a set time with a green required test check and no hand-off.
- A head pushed by a dispatcher `/implement` session that then failed counts as dispatcher-owned, so the dispatcher merges it after a continued session hands it off, whether or not that continued session pushes a new commit (#578, third case: #628 with PR #654).
- A dispatcher `/implement` session that stops before it pushes its work does not lose its commits: the dispatcher pushes the commits on the story branch that are not on the remote, and says in its blocker or pause record how many it pushed (#511). This covers every stop, an error and a provider usage limit alike. Uncommitted changes are reported, not committed.
- A session turn limit the PO sets without a code change (#808). The repository variable `AGENT_MAX_TURNS` is passed by the dispatcher workflow to every dispatcher session. When it is not set, the limit stays 60, so nothing changes until the PO sets it. A value above 150, or an invalid value, gives 60 and a line in the run log, so a wrong setting cannot use up the five-hour window. The `/implement` hand-off point follows the limit: the session stops starting new work at about two thirds of the configured limit, instead of at a fixed 40 turns. A story that is handed off still waits for the PO's `/unblock`.

### Normal-flow trial

- The trial starts after refinement: a candidate is ready to implement, has no open hard dependency, meets the existing refinement size rules and has a recorded reason why its scope and reading fit the configured session budget. The required GitHub and subscription capacity is available at its start, the dispatcher is enabled, and no existing blocker or planned PO decision-document merge requires PO action.
- Before the first trial story starts, record the eligibility rules, the configured bounds and the evidence used to apply them on the Epic. Record each candidate and its eligibility evidence before its implementation starts. Use eligible stories in implementation-start order, including eligible work from other Epics; do not choose three successes afterwards. Record intervening ineligible stories and their reasons too.
- All three trial stories must complete without PO commands, review requests, approvals, manual continuation, merge or cleanup between becoming ready and branch deletion. A comment written by automation through the PO's account is not a PO action when its durable job or session evidence proves the automatic origin; the account name alone proves neither manual nor automatic action.
- A capacity stop, an oversized-story handoff or another interruption is not a passing E1 story. Keep its evidence and check the applicable stop criteria separately. Start a new three-story trial under the same published rules after the condition is addressed; record a changed rule before a new trial starts. Never remove an unsuccessful attempt from the record or invent an exclusion after seeing its outcome.
- A defect in the delivery flow, including a missing review request, broken handoff or manual merge takeover, still blocks closure until it is addressed and a new trial passes. Calling it a resource or external blocker does not make it an allowed exclusion. A capacity or size explanation needs concrete evidence, not the blocker label alone.

Out:

- Improving the slicing and size rules, reducing GitHub API consumption and changing the automation's account, splitting large files, and the code atlas. Those improvements remain with their existing owners (#306, #418, #530, #733 and #735). This Epic checks the normal delivery flow and stop handling without requiring those entire Epics to be complete.
- Automatically continuing a planned turn-budget handoff without the PO's `/unblock`. The existing size-feedback decision recorded on #730 stays in force.
- A session turn limit above 150, and any change to the wall-clock bound (`AGENT_MAX_WALLCLOCK_SECONDS`, 3 hours per dispatcher job).

- A dispatcher push of unpushed commits after a `/review` fix round or a conflict round. Only `/implement` sessions are covered (#511).
- A WIP commit made by the dispatcher for uncommitted changes (#511).
- Everything before a story is ready to implement. It moved to Epic #306: the spec merge as start signal (ADR-008), refinement by the Tech Lead and the rewritten `/refine*` commands (ADR-009), the scheduler and board status derived from facts (ADR-010), and issues #258 and #283.
- Removing decision blockers, closure confirmations or Red flow-health alerts as human touchpoints.
- Replacing the manually invoked command contracts (`/implement`, `/review`, `/merge`, `/cleanup`).
- Real-time dashboards or custom UIs.
- A Slack bot or two-way Slack interaction.
- Dispatch latency under five minutes.
- Open-source model integration.
- An owned or persistent runner host, and failover to another provider when a limit is reached (ADR-005, not adopted).
- A second human approver.
- A Codex review of every push.
- Approval through a Codex review for PRs with no linked story.

## Acceptance Criteria

- **E1:** A story eligible under the published normal-flow trial rules is implemented, independently reviewed, merged and cleaned up without PO action while no stop condition arises. Problems in the delivery flow remain failures of this outcome.
  - **Verified by:** three consecutive eligible stories in this repository, in implementation-start order, selected and recorded under the Normal-flow trial rules before they start. Their readiness and eligibility records, issue and PR timelines, dispatcher run logs and branch-deletion evidence show the complete delivery without a PO action from ready to branch deletion. All interrupted attempts and intervening exclusions remain visible, with their evidence and stop-check outcome; a flow defect must be addressed before a new trial can pass.
- **E2:** No PR merges without an independent review on its current head and green required checks, and the PO never supplies a review or approval.
  - **Verified by:** each of the same three eligible proof PRs from E1 shows an independent review on the merged head SHA and green required checks; the fail-closed merge-gate tests pass in CI. The normal-flow eligibility rules waive no review, check, thread or merge gate.
- **E3:** The PO is notified in Slack within five minutes when a decision blocker, a closure confirmation request, a Red flow-health event, a reached usage limit or an item ready for refinement occurs. Each event is notified once, and a notification that needs PO action still arrives when a delivery attempt fails.
  - **Verified by:** a provoked decision blocker with a timestamp comparison, and a simulated failed delivery followed by a delivered notification.
- **E4:** The PO can decide a decision blocker from the notification alone, answer with a GitHub comment, and the work resumes without any further PO action.
  - **Verified by:** a provoked blocker whose notification states the question, options and recommendation, answered by one comment, after which the story continues on the next poll.
- **E5:** Autonomous work stays within limits: at most as many stories in implementation as the PO sets in the repository variable `WIP_LIMIT_IMPLEMENTATION` (3 on 2026-12-28), with no file overlap; a usage limit the PO sets, which pauses work and notifies the PO; a reserve of the PO's five-hour and weekly subscription allowance below which no new session starts; and a switch that stops new work. The PO can change the usage limit and the reserve without a code change.
  - **Verified by:** setting `DISPATCHER_ENABLED=false` and seeing no session start on the next poll; setting the usage limit below current usage and receiving the pause notification; changing the reserve without a code change and seeing a session start refused below the new value; and run logs that show the same WIP limit as `WIP_LIMIT_IMPLEMENTATION`, and no new story started when the limit is reached or when files overlap.
- **E6:** Autonomous sessions start without the PO and use only the included allowance of the PO's existing subscriptions. No autonomous model work uses metered APIs, paid credits or other usage-based billing. Sessions pause cleanly at a provider limit.
  - **Verified by:** ADR-012 (#289) is accepted on `main`. The repository secret inventory shows that the model-provider API keys have been removed. The PO confirms the account controls under “Included allowance only” at setup and after any relevant change. For the same three eligible stories as E1, match every autonomous session, including failed attempts, reviews, retries and fix rounds, to its run configuration and authentication logs. They must show the subscription path in ADR-012 without a metered API key. Verify provider-limit pauses separately under E5 and E6. Missing or conflicting evidence leaves E6 unproven.
- **E7:** Merge and cleanup use no model.
  - **Verified by:** the run logs of the same three eligible proof stories from E1 show no model invocation for merge and cleanup.
- **E8:** After repeated failed sessions, the dispatcher starts no new session and sends the PO one Slack message that names the failed sessions, their stories and links to their runs. It starts again only after a PO action, and never on its own, also not when its saved state is lost. The PO can change how many failures stop it without a code change. A session stopped by a provider usage limit does not count as a failure.
  - **Verified by:** provoked failed sessions up to the threshold, after which the next poll starts no session and the PO receives exactly one message with the sessions, stories and run links; a further poll with the dispatcher's saved state removed still starts no session; the PO's action, after which the next poll starts a session; and changing the threshold without a code change and seeing the new value take effect.
- **E9:** When the PO has merged a PR that changes decision documents, its story reaches `Done` and is cleaned up with no further blocker and no further PO action.
  - **Verified by:** a story whose PR changes a decision document and is merged by the PO in GitHub; its issue and PR timelines show no blocker and no PO comment or `/unblock` between the PO's merge and the deletion of its branch.
- **E10:** A story whose `/implement` session left a draft PR behind is continued by the dispatcher on its existing branch and draft PR, with no PO action beyond what the case already needs: after a failed session, the PO's `/unblock`; after a session that stopped silently after its push, none. The draft PR never keeps a WIP place with no session at work. A continued session that fails counts toward the stop in E8. A head pushed by any dispatcher `/implement` session that failed counts as dispatcher-owned, so after the continued session hands off the PR, the dispatcher merges it with no PO action, also when the continued session pushed no new commit.
  - **Verified by:** three cases in this repository or a provoked copy of them. First, a story whose `/implement` session failed and left a draft PR: after the PO's `/unblock`, the next poll starts `/implement` on the same branch and PR, not as new work. Second, a draft PR with a green required test check and no hand-off after the set time: the next poll starts `/implement` on it with no PO action. Third, a story whose `/implement` session pushed commits and then failed, and whose continued session marks the PR Ready and hands it off without pushing a new commit: the dispatcher merges the PR, with no merge-owner-missing blocker and no PO merge by hand. In all three, the timelines show no new branch or PR and no PO command other than the `/unblock` of the first case and of the third; a failed continued session is counted by the E8 stop.
- **E11:** When a dispatcher `/implement` session stops before it has pushed all its commits, the commits on the story branch that are not on the remote reach the remote, and the PO can see how many. This holds for an error stop and for a provider usage-limit stop. The dispatcher commits nothing itself: uncommitted changes are only reported. A usage-limit stop still does not count as a failed session for E8.
  - **Verified by:** two provoked stops of an `/implement` session that has local commits not on the remote: one with an error exit and one with a provider usage limit. In both, the commits are on the remote branch after the run, and the story's blocker or pause record states the number pushed (or that none was pending). A third provoked stop with uncommitted changes shows them reported and not committed, and the E8 count unchanged by the usage-limit stop.

- **E12:** A GitHub-capacity stop or a story that exceeds its bounded implementation session is handled explicitly: pushed work is preserved, remaining work is handled within E11's scope and limits, the cause and next action are visible, and continuation follows the applicable stop and restart rules, reusing the existing branch and PR when present. Such a stop is not a successful normal-flow delivery and does not waive a delivery-flow defect.
  - **Verified by:** a provoked GitHub-quota stop and a provoked turn-budget handoff in this repository or a copy, with run logs and before/after work records. They show the cause, any available reset time, the prescribed next action, preservation of pushed commits and E11's handling of remaining commits and uncommitted changes. A GitHub read that cannot be made starts no new work and causes no speculative write; the cause remains visible in the run log when GitHub cannot accept an issue record. The turn-budget handoff keeps the draft PR and waits for the PO's `/unblock` before continuation on the same branch and PR. Other restarts and failure counting follow E5, E6, E8 and E10; no automatic restart of an E8 failure stop is introduced.

- **E13:** The PO can raise the session turn limit without a code change, within a cap of 150, and stories that were sized for one session finish in one `/implement` session more often. When the limit is not set it is 60; a value above 150 or an invalid value gives 60 and a line in the run log. The `/implement` hand-off point follows the configured limit at about two thirds of it. A story that is handed off still waits for the PO's `/unblock`; no automatic continuation is added.
  - **Verified by:** setting `AGENT_MAX_TURNS` to 110 and seeing that limit, and the hand-off point that follows it, in the next session's run log; with the variable unset, set to 151 and set to an invalid value, each next session runs with 60, and the last two show a run-log line. With the limit at 110, at least two of the first three stories whose dispatcher `/implement` starts with that limit finish in a single `/implement` session. The three are read from the run logs and recorded on the Epic in start order. The record may come after the starts, because this fixed rule leaves no story to choose. A hand-off among them still shows the blocker and the PO's `/unblock` before the next session.

## Decisions

### Split the Epic where a story becomes ready to implement — 2026-10-01

**Chosen:** #160 keeps the dispatcher foundation and the story cycle: a story that is ready to implement is delivered without the PO. Everything before that point moves to Epic #306, specified in its own `/spec` session: the spec merge as start signal (ADR-008), refinement by the Tech Lead (ADR-009), and scheduling and board status derived from facts (ADR-010). #258 and #283 move with it. Until the new Epic delivers, the current dispatcher and status rules apply, as each of those ADRs states. The PO accepts that refinement stays manual until then, and that the end-to-end proof for #160 starts at a ready story.
**Rejected:** Keep everything in #160 — the Epic would close only when the full chain from spec merge to cleanup runs, which puts closure much further out and makes the spec about twice as large.

### Goal of #160 after the split — 2026-10-01

**Chosen:** A story that is refined and has no open hard dependency is implemented, reviewed, merged and cleaned up without the PO, apart from decision blockers, closure confirmations and Red flow-health alerts, and within the usage limits.
**Rejected:** "From spec merge to delivered Epic without the PO" — that is the combined goal of #160 and the new Epic, and it is not reachable by #160 alone after the split.

### Spike #289 stays in #160 — 2026-10-01

**Chosen:** #289 (how sessions are started) stays in #160, with the scope ADR-009 gave it: it covers refinement sessions as well as implementation sessions. Epic #306 depends on its result.
**Rejected:** Move #289 to the new Epic — the story cycle in #160 needs its answer first.

### The spec covers the whole Epic — 2026-10-01

**Chosen:** The spec covers delivered and remaining work, so that Epic closure verifies everything #160 promised.
**Rejected:** Cover only the remaining work — the delivered first wave would then never be checked against an Epic criterion.

### The end-to-end proof is three consecutive stories — 2026-10-01

**Chosen:** The Epic closes on three consecutive stories that each go from ready to cleanup with no PO action.
**Rejected:** One story — a single run can succeed by luck.

### No metered API usage — 2026-10-01

**Chosen:** All autonomous model work runs on the PO's existing subscriptions, and metered API usage ends with this Epic. This includes the dispatcher's review of Codex-implemented stories. For #289, "runs on the subscription" is a requirement, not a preference.
**Rejected:** Keep the API for some paths, or leave it to #289 to weigh — the PO wants to be rid of API costs altogether.

### Usage limits: only the outcome is specified — 2026-10-01

**Chosen:** The spec requires that a limit the PO sets pauses work and notifies the PO. The unit and granularity of that limit are delegated to the Tech Lead and decided after #289. This replaces the decision "Token budget granularity" (2026-06-02).
**Rejected:** Keep the daily token cap per executor type — it is tied to model tiers and to token estimates per story size, and it is probably the wrong unit once sessions run on the subscription.

### A reserve of the subscription allowance, set by the PO — 2026-10-01

**Chosen:** Autonomous work leaves a reserve of the five-hour and weekly subscription allowance for the PO's own use. No new autonomous session starts when less than the reserve remains. The starting values are 10% of the five-hour limit and 20% of the weekly limit. The PO can change them easily, without a code change.
**Rejected:** "The dispatcher does not consume the PO's chat allowance" (the earlier criterion) — Claude chat and Claude Code share one allowance, so it cannot hold once sessions run on the subscription. A reserve fixed in code — the PO wants to adjust it.

### Open-source model compatibility is not an Epic criterion — 2026-10-01

**Chosen:** The earlier criterion "all OSS compatibility invariants from Epic #64 are preserved" is left out of the spec. The invariants stay working rules in `docs/PROJECT-STATUS.md` and `docs/ADAPTERS.md`, and review checks PRs against those documents.
**Rejected:** Keep it as an Epic criterion — the PO could not verify it at closure.

### Out of scope, reconfirmed — 2026-10-01

**Chosen:** The ten earlier non-goals stay out of scope, as listed under Scope → Out. One is reworded: "rolling-window budget accounting" is no longer excluded, because the reserve on the five-hour limit needs it; failover to another provider stays excluded.
**Rejected:** Bring any of them into this Epic — the PO wants none of them from #160.

### Trigger model — 2026-06-02

**Chosen:** Self-starting: work starts without the PO issuing a run command. The board status stays the trigger only until Epic #306 replaces it (ADR-010). Reconfirmed by the PO on 2026-10-01.
**Rejected:** Manual kickstart per session — it still needs PO attention for every story cycle.

### Dispatch trigger mechanism — 2026-06-02

**Chosen:** Scheduled polling every five minutes. What the poll reads changes with Epic #306. Reconfirmed by the PO on 2026-10-01.
**Rejected:** Project-event webhook — GitHub project webhooks are less reliable and harder to debug, and five minutes of latency is acceptable.

### Runner — 2026-06-02

**Chosen:** GitHub Actions runs the dispatcher (ADR-002). Where sessions run is decided by #289. Reconfirmed by the PO on 2026-10-01.
**Rejected:** An external runner for the dispatcher — it needs infrastructure the PO would have to host.

### Notification channel — 2026-06-02

**Chosen:** Slack incoming webhook. The PO answers with a GitHub comment, which is the durable record and the signal the dispatcher acts on. Reconfirmed by the PO on 2026-10-01.
**Rejected:** Slack bot — it adds OAuth and infrastructure without removing a PO step.

### Pause mechanism — 2026-06-02

**Chosen:** The repository variable `DISPATCHER_ENABLED` (`true`/`false`), checked at the start of every run. Reconfirmed by the PO on 2026-10-01.
**Rejected:** A board label — less reliable as a control surface. A Slack command — it needs a Slack bot.

### Escalations must be decidable from the notification and must not be lost — 2026-09-27

**Chosen:** A decision blocker states the question, the options and a recommendation, and a notification that needs PO action is retried when delivery fails. The response channel stays a GitHub comment. Which Feature holds which story is left to refinement. Reconfirmed by the PO on 2026-10-01.
**Rejected:** A separate Feature for this work — a structural choice that now belongs to the Tech Lead.

### Codex reviews only finished work — 2026-09-27

**Chosen:** One Codex review request when a Claude-implemented PR is marked ready, plus one per round of fixes for Codex findings, with Codex automatic review off. Reconfirmed by the PO on 2026-10-01.
**Rejected:** A review request after every push — it spends the Codex allowance on unfinished work.

### PRs with no linked story cannot clear the gate through a Codex review — 2026-09-27

**Chosen:** The approval gate reads who implemented a PR from the linked story's `executor:` label. Without a linked story, a clean Codex review does not count, and the PR needs a separate-session review or a formal approval. Reconfirmed by the PO on 2026-10-01.
**Rejected:** Reading the implementer from commit trailers — weaker, text-based evidence. A policy-only exclusion with no tested gate rule.

### ADR-005 is not adopted — 2026-09-27

**Chosen:** No owned or persistent runner host, and no failover to another provider. Reconfirmed by the PO on 2026-10-01. Two parts of ADR-005 return in another form through decisions above: sessions run on the subscription ("No metered API usage"), and the five-hour window is accounted for ("A reserve of the subscription allowance, set by the PO").
**Rejected:** ADR-005's owned Raspberry Pi host with subscription login on it and rolling-window failover — infrastructure the PO would own and maintain.

### A stop on repeated failed sessions belongs in this Epic — 2026-11-08

**Chosen:** A failure-based stop (#503) is part of #160. The PO first chose this on 2026-11-08 (recorded on #503, option A). Reconfirmed by the PO on 2026-11-08 in this spec session.
**Rejected:** The catch-all Epic, or another Epic — the stop protects the autonomous story cycle that this Epic delivers.

### The failure-based stop is a new criterion, E8 — 2026-11-08

**Chosen:** A new criterion E8. E5 stays as it is and stays delivered (Feature #308 is closed).
**Rejected:** Extend E5 — E5 would no longer count as delivered, and E5 is about limits on healthy work, not a stop on failures.

### What the failure-based stop must do — 2026-11-08

**Chosen:** After repeated failed sessions no new session starts, and the PO gets one Slack message with the failed sessions, their stories and their run links. The dispatcher starts again only after a PO action, never on its own, and a lost saved state does not restart it. The PO can change the threshold without a code change. A session stopped by a provider usage limit does not count as a failure.
**Rejected:** A threshold fixed in code — the PO wants to adjust it, as with the usage limit and the reserve. A stop that clears itself after a time or when its state is lost — the stop is there because something is wrong that needs the PO. Counting provider usage-limit stops — those are healthy pauses that E5 and E6 already handle.

### The PO's merge of a decision document is a touchpoint, and the story continues after it — 2026-11-08

**Chosen:** The Goal names the PO's own merge of a PR that changes decision documents (ADR-011) as a fourth PO touchpoint. A new criterion, E9, requires that the story then reaches `Done` and cleanup with no further blocker and no further PO action (#505).
**Rejected:** Extend E1 — E1 is proven on three ordinary stories with no PO action, and a decision-document story always needs the PO's merge. No Epic criterion, only a story under #160 — then the Goal could never hold for such a story, and nothing would check it at closure.

### A draft PR left by `/implement` is continued, not only reported — 2026-11-22

**Chosen:** The dispatcher starts `/implement` again on the existing branch and draft PR in two cases: after the PO's `/unblock` when the session failed, and after a set time when the session stopped silently after its push with a green required test check and no hand-off (#578). The PO first chose this on 2026-11-22 as Decision A on #578, and confirmed it in this spec session. It matches E4: work resumes after the PO's answer with no further PO action, and in the silent case with none at all.
**Rejected:** Report only (option b on #578) — the PO continues by hand, and the stalled draft PR keeps its WIP place and blocks stories with file overlap, as #606 blocked #503, #507 and #607 for about 16 hours. Report and free the WIP slot (option c) — it changes the documented fact that an open draft PR is In implementation and still leaves the work to the PO.

### The continuation is a new criterion, E10 — 2026-11-22

**Chosen:** A new criterion E10, placed in this Epic. E1 and E8 stay as they are.
**Rejected:** Extend E1 — E1 is proven on three ordinary stories with no PO action and no failure. Extend E8 — E8 is the stop after repeated failed sessions, not the continuation of one.

### The wait before a silent stop is continued is the Tech Lead's to set — 2026-11-22

**Chosen:** The spec requires only that a set time exists and that the PO can change it without a code change, as for the usage limit and the reserve. The value, and what counts as "no hand-off", are delegated to the Tech Lead.
**Rejected:** The PO sets the number in this session — it is a technical value that depends on how long `/implement` normally runs, which refinement can read from the run logs.

### A continued session that fails counts toward the stop in E8 — 2026-11-22

**Chosen:** A session started by the continuation counts as any other session for the stop on repeated failed sessions. A provider usage-limit stop still does not count.
**Rejected:** Leave continued sessions out of the count — a session that always fails would then restart without limit and never reach the stop.

### A head from a failed dispatcher session counts as dispatcher-owned — 2026-11-24

**Chosen:** E10 and the matching Scope item are widened: a head pushed by a dispatcher `/implement` session that failed counts as dispatcher-owned, so a continued session that hands the PR off, with or without a new commit, reaches the dispatcher's merge with no PO action. The PO first chose this on 2026-11-24 as Decision A on #578 (the third case, #628 with PR #654) and confirmed it in this spec session. It extends the 2026-11-22 decision "A draft PR left by `/implement` is continued, not only reported", which stays as written.
**Rejected:** Keep the documented rule (option b on #578) — a head from a failed session stays without merge-owner evidence, the story gets the merge-owner-missing blocker after the hand-off, and the PO merges by hand, as for #628. That ends every continuation in a PO merge, against E10's promise of no PO action beyond the `/unblock`.

### The rule covers every failed dispatcher session — 2026-11-24

**Chosen:** The rule covers a head pushed by every failed dispatcher `/implement` session, not only the continuation case. The PO confirmed it in this spec session. How and when the owner is recorded is left to the Tech Lead.
**Rejected:** Only a session that the continuation of #578 later picks up — a failed session whose PR is then taken over by hand would be treated differently for no reason the PO can see, and the Tech Lead would need a second rule to tell the two apart.

### The dispatcher pushes the commits a stopped `/implement` session left behind — 2026-11-29

**Chosen:** When a dispatcher `/implement` session stops before it pushes its work, the dispatcher pushes the commits on the story branch that are not on the remote and states the number in its blocker or pause record. The PO first chose this on 2026-11-29 as Decision a on #511 (the case is #475, run 42558550948) and confirmed it in this spec session. The checkpoint rule that #490 added to `.claude/commands/implement.md` step 14 stays; it is advisory, so the dispatcher push is the safety net for a session that does not follow it.
**Rejected:** Rely on #490's rule alone (option b on #511, close #511 as not planned) — a session that does not follow the rule still loses its work, and the PO would learn it only from Feature #488's check.

### A new criterion, E11 — 2026-11-29

**Chosen:** A new criterion E11, placed in this Epic. E8 and E10 stay as they are.
**Rejected:** Extend E10 — E10 is about continuing a draft PR after a stop, and the push is what makes a continuation possible, but it is a separate outcome with its own check. Extend E8 — E8 is the stop after repeated failures.

### Only `/implement` sessions are covered — 2026-11-29

**Chosen:** The push covers a dispatcher `/implement` session. `/review` fix rounds and conflict rounds are out of scope for now; a later scope change can add them.
**Rejected:** Cover fix and conflict rounds too — a push there is new activity for the "one attempt per head" rules and the stale recovery, and #511 found no loss there.

### Uncommitted changes are reported, not committed — 2026-11-29

**Chosen:** The dispatcher pushes only commits the session made. Uncommitted changes are named in the record and left alone.
**Rejected:** A WIP commit by the dispatcher — it would put a commit under no session's name on the PR and could push half-finished code.

### A usage-limit stop is covered as well — 2026-11-29

**Chosen:** The push applies to every `/implement` stop, an error and a provider usage limit alike. The usage-limit stop still does not count as a failed session for E8 (see "What the failure-based stop must do", 2026-11-08), and it is not a new PO touchpoint.
**Rejected:** Errors only — a usage-limit stop loses the same commits, since the next runner is fresh, and `docs/DISPATCHER-CONFIG.md` today only counts them in the pause record.

### Normal delivery starts with a suitable ready story — 2026-12-05

**Chosen:** The PO confirmed the separation between normal delivery and its prerequisites in this session. E1 starts after refinement, with no open hard dependency, a story that fits the existing bounded-session rules and available GitHub and subscription capacity. Refinement and slicing, GitHub request consumption, smaller files and cheaper reading stay with their existing owners. This qualifies the 2026-10-01 decision "Goal of #160 after the split"; the boundary after readiness stays. No claim is made that every historical stop was caused by capacity or size, or that those problems have disappeared.
**Rejected:** Read the Goal as a guarantee that every refined story finishes regardless of size or available capacity — it would make #160 own the outcomes of several other Epics. Treat a broken review or merge handoff as an external prerequisite — the delivery flow is what #160 must prove.

### Three consecutive eligible stories, with rules recorded first — 2026-12-05

**Chosen:** Three suitable stories prove the normal delivery flow. Record the eligibility rules before the trial and each candidate before it starts; take eligible stories in implementation-start order and retain all attempts and exclusion evidence. An interrupted attempt is not a passing story; the next proof is a new three-story trial. E2, E6 and E7 use the same three stories and trial period. This amends "The end-to-end proof is three consecutive stories" (2026-10-01): the count and repeated end-to-end proof stay, and eligibility and separate stop checks are made explicit. No existing story or past manual action is declared a pass by this decision.
**Rejected:** Choose three successful stories after inspecting the outcomes, or silently discard interruptions — that would hide the failures the proof must expose. Count a manual review request, continuation or merge as automatic delivery — it would no longer show the PO's relief from relaying the work.

### Stop handling is checked separately, without changing restart authority — 2026-12-05

**Chosen:** The PO confirmed a separate requirement that capacity and oversized-story stops preserve progress, expose their cause and follow the prescribed restart rules. E12 makes that outcome explicit and uses E5–E11 for the existing protections. The 2026-12-01 decision recorded on #730, retained by spec #733, still requires the PO's `/unblock` after a planned turn-budget handoff. E8 still requires PO action after repeated failures, E10 still governs failed and silent draft continuation, and E11 still distinguishes commits from uncommitted changes. No larger turn budget or new automatic continuation is approved here.
**Rejected:** Require every such stop to count as a failed normal-flow proof without separately checking correct stop handling — it mixes the delivery flow with its prerequisites. Accept any blocker as proof of correct handling — the cause, saved work and restart path must be evidenced. Resume every interruption automatically — it would reverse the PO's size-feedback and failure-stop decisions.

### The session turn limit becomes a setting the PO can raise — 2026-12-06

**Chosen:** The turn limit becomes the repository variable `AGENT_MAX_TURNS`, passed by the dispatcher workflow to the session. Without the variable the limit stays 60. The `/implement` hand-off point follows the limit at about two thirds of it, instead of at a fixed 40 turns. The PO first chose this on 2026-12-06 as Decision A on #808 and confirmed it in this spec session. The reason: #771, #772 and #773 each stopped at about 60 turns although each was split to fit one session, so the fixed cost per story, not its size, now decides the outcome. This replaces the Scope → Out item "Raising the session turn limit" and the sentence "No larger turn budget or new automatic continuation is approved here" in "Stop handling is checked separately, without changing restart authority" (2026-12-05), as far as the turn budget is concerned; the rest of that decision stays.
**Rejected:** Keep the limit at 60 and close #808 as not planned (option b on #808) — stories that are split to fit keep stopping at the fixed cost, and each needs a PO `/unblock`; the remaining stories of Feature #526 (#774 to #779) are likely to stop the same way.

### A cap of 150, with 60 as the fallback — 2026-12-06

**Chosen:** A value above 150, or an invalid value, gives 60 and a line in the run log. The fallback is the old default, not the cap, so a wrong setting can neither use up the five-hour window nor go unnoticed.
**Rejected:** No cap — one wrong setting could let a single session use up the five-hour window.

### The lowest valid value is the Tech Lead's to set — 2026-12-06

**Chosen:** A value below a lower bound is invalid and gives 60. The Tech Lead sets that bound in refinement.
**Rejected:** 60 as the lowest value — the PO could not lower the limit, for example to test the hand-off. No lower bound — a very low value makes `/implement` hand off almost at once.

### The decision on #730 still holds — 2026-12-06

**Chosen:** A story that is handed off at the turn budget waits for the PO's `/unblock`, whatever the configured limit is. No automatic continuation is added. The decision of 2026-12-01 recorded on #730 and retained by spec #733 stays as it is.
**Rejected:** Continue a handed-off story automatically once the limit is higher — it would reverse the PO's size-feedback decision.

### The wall-clock bound stays at 3 hours per job — 2026-12-06

**Chosen:** `AGENT_MAX_WALLCLOCK_SECONDS` is not changed. It stays the hard bound against GitHub Actions' 6-hour job limit, shared by every session in one dispatcher job. A session that runs out of it stops as it does today.
**Rejected:** Make the wall-clock bound a repository variable too — a larger change with more to prove.

### The ADR change is an amendment to ADR-012 — 2026-12-06

**Chosen:** The configurable turn limit and its cap are recorded in an amendment to ADR-012, in its own PR that the PO merges (M9 in spec #530, ADR-011). ADR-003 is left as it is: it is superseded by ADR-012 and keeps its table as history.
**Rejected:** Edit ADR-003 — a change in a superseded ADR reads as if it were not in force. A new ADR only for the session bounds — one more file to keep in step, when ADR-012 already governs how sessions start.

### A new criterion, E13, verified on the next three stories — 2026-12-06

**Chosen:** A new criterion E13. It is verified on the first three ready stories whose `/implement` starts after the limit is set to 110, recorded before they start; at least two of them finish in a single `/implement` session. #774–#779 are used while they are open.
**Rejected:** Exactly #774–#779 — some of them may be implemented before the spec is merged and the variable is set, and then the criterion could not be verified.

### Verify subscription use from the runs themselves — 2026-12-14

**Chosen:** For E6, use the configuration and run logs for the three E1 stories together with evidence of API-key removal. This replaces the provider billing page check and the PO's billing comment in #792. The decision "No metered API usage" of 2026-10-01 still applies. After the interruption on #892 ([record 40](https://github.com/LauraMardones/headless-pr-workflow/issues/160#issuecomment-7710307592)), use the next three consecutive eligible stories under the published trial and restart rules. Earlier attempts and exclusions stay in the record.
**Rejected:** Require the PO to inspect provider billing pages for each trial. Account-wide activity can include unrelated work and does not identify how a particular dispatcher session started.

### Included allowance only — 2026-12-15

**Chosen:** The PO confirmed on 2026-12-15 that extra usage and automatic purchases are disabled on both the Claude and ChatGPT subscriptions and agreed to forgo extra credits for manual use on those accounts too. Keep Claude usage credits off and Codex automatic reload off. Existing credits can still fund Codex sessions, so an account with spendable extra credits cannot establish this safeguard. The PO reconfirms the controls after changes to the plan, credit availability or billing settings. This extends the 2026-12-14 decision without a billing-page review for every trial.
**Rejected:** Rely on subscription login and disabled automatic purchases alone. A session can consume credits already on the account.

### The WIP limit in E5 is the value the PO sets — 2026-12-28

Scope change. Changes E5 and the matching Scope item.

**Chosen:** The limit is the number of stories the PO sets in the repository variable `WIP_LIMIT_IMPLEMENTATION`, 3 on 2026-12-28. The rule that files must not overlap stays. E5 said at most two, but the limit has been a repository variable since #358 and the variable has been 3 since 2026-10-15.
**Rejected:** Keep "at most two" in E5 — the criterion would not match the limit the PO has set. Drop the file-overlap rule — the PO keeps it.

### E5 also checks the WIP limit and the file overlap — 2026-12-28

Scope change. Adds to E5's Verified by.

**Chosen:** The run logs show the same limit as `WIP_LIMIT_IMPLEMENTATION`, and that no new story starts when the limit is reached or when files overlap.
**Rejected:** Leave E5's Verified by as it was — it checked the pause, the usage limit and the reserve, but not the number of stories.

### The three E13 stories may be recorded after they start — 2026-12-10

Scope change. Reconfirmed by the PO on 2026-12-28. The PO first decided this on 2026-12-10, recorded on #810. It replaces "recorded before they start" and the use of #774–#779 as candidates in "A new criterion, E13, verified on the next three stories" (2026-12-06). The rest of that decision stays.

**Chosen:** The three stories are the first three dispatcher `/implement` starts with limit 110, in start order, read from the run logs. The [record on this Epic](https://github.com/LauraMardones/headless-pr-workflow/issues/160#issuecomment-7530478854) of 2026-12-08 names #775, #776 and #777. It may come after the starts, because the fixed rule leaves no story to choose. The PO set `AGENT_MAX_TURNS` to 110 on 2026-12-07, before #816 could make the record.
**Rejected:** Redo the check with three new stories recorded before they start — it delays E13 with no gain in evidence, since no story was chosen by hand.

## Checked Against

- ADR-001 (runner integration) — no conflict; superseded by ADR-002.
- ADR-002 (GitHub Actions runner) — no conflict for the dispatcher and the five-minute poll. Conflict: it has the dispatcher invoke executors through API calls, against "No metered API usage". Resolved by the ADR that #289 produces, which amends ADR-002 in its own ADR PR. Its dispatch trigger is amended by ADR-010, which takes effect with Epic #306.
- ADR-003 (interim executor session boundary) — conflict: the embedded API loop, against "No metered API usage". ADR-003 is interim and waits for #259, which was closed as not planned. Resolved by the ADR that #289 produces, which supersedes ADR-003 in its own ADR PR.
- ADR-006 (Codex Cloud review) — no conflict for Claude-implemented PRs. Conflict: it leaves the Claude Opus review of Codex-implemented stories on the dispatcher's API path. Resolved by the ADR that #289 produces, which must cover how that review is started. The ADR still says `Status: Proposed` on `main`; ADR-011 item 3 requires `Accepted`, and the change is part of the approval-gate work.
- ADR-007 (approval gate means independent review) — no conflict. Same status note as ADR-006.
- ADR-008 (Epic spec in the repository) — no conflict. This spec is the specification of #160. Using the spec merge as start signal is implemented by Epic #306.
- ADR-009 (refinement is Tech Lead work) — it amends #160's decision "Refinement execution model" (2026-06-03), its non-goal "Headless automatic Epic or Feature refinement" and its refinement touchpoint. None of the three is carried into this spec; the topic moved to Epic #306. Its widening of #289 to refinement sessions is kept.
- ADR-010 (the board shows current state) — conflict: the delivered dispatcher is triggered by board status. Resolved by the ADR's own "Effective when" clause: #160 keeps the current trigger until Epic #306 implements ADR-010. #258 and #283 moved to #306. The two #160 decisions on the Epic's board status (2026-09-27) are not carried.
- ADR-011 (decision documents approved by the PO's merge) — no conflict. This spec PR is a decision document. Item 5 (only the PO merges decision documents) is why the Goal names that merge as a PO touchpoint, and E9 covers what follows it.
- `docs/PROJECT-STATUS.md` → OSS Compatibility Invariants, and `docs/ADAPTERS.md` → Executor Routing — no conflict. "Capacity Is Abstracted For Metered And Unmetered Executors" agrees with specifying the usage limit as an outcome.
- `docs/PROJECT-STATUS.md` → Blocked Status Protocol and WIP Pre-Flight Check — no conflict.
- `docs/ADAPTERS.md` → Cross-Provider Review Pairing — the same conflict as under ADR-006, with the same resolution.
- `docs/MERGE-POLICY.md` and `docs/required-check-policy.json` — no conflict. Required checks are still declared absent for `main`; making the test check required is remaining scope.
- `docs/DISPATCHER-CONFIG.md` — it describes the daily token caps per executor type and the API-key secrets. Both are replaced by decisions in this spec, and the document is updated when that work is implemented.
- `docs/DISPATCHER-CONFIG.md` → Usage limit (checked 2026-11-08) — no conflict with E8. `USAGE_LIMIT_SESSIONS_PER_DAY` counts every session and stays. Its count resets when the cache entry is lost; E8 requires that a lost saved state does not restart the dispatcher, so E8's stop cannot rely on that cache alone.
- #503 (Story, 2026-11-08) — its wanted outcome and its placement in #160 are carried into E8 after the PO confirmed them in this session. Its questions for refinement are delegated to the Tech Lead.
- `docs/DISPATCHER-CONFIG.md` → the merged-PR path (checked 2026-11-08) — conflict with E9: a merged PR with no `Merge gate:` confirmation from the dispatcher counts `merge-confirmation-missing` and, after 3 runs, posts a blocker that needs a PO `/unblock`. A PR the PO merged by hand has no such confirmation. Resolved by E9; the document is updated when #505 is implemented.
- #505 (Story, 2026-11-08) — its wanted outcome is carried into E9 after the PO confirmed it in this session.
- #578 (Bug, 2026-11-22) and its widening comment (#606, silent stop after push) — the PO's Decision A is carried into E10 after the PO confirmed it in this session. The Tech Lead's Blocked Declaration on #578 cites "Spec #160 → F1 Out of Scope" as saying that a session leaving a draft PR keeps its draft-PR blocker. No such line exists in this spec on `main`, which does not mention draft PRs; nothing is narrowed.
- `docs/PROJECT-STATUS.md` (an open linked draft PR is the fact for In implementation; WIP pre-flight) and `docs/DISPATCHER-DECISIONS.md` (`wip_limit` / `target-in-implementation`, `draft_ready_signal`) — conflict with E10: a draft PR holds its WIP place and the in-flight rule never starts the story again (`in_flight.py`, `if draft: continue`). Resolved by E10; the documents and the rule are updated when #578 is implemented. The fact itself stays: a draft PR with a session at work is In implementation.
- `docs/DISPATCHER-CONFIG.md` → the `--in-implementation` lists and the review step — the same conflict, with the same resolution.
- `docs/DISPATCHER-CONFIG.md` → A head left without an owner (line 696) and the bullet that a session stopping after its push is not continued (line 738), checked 2026-11-24 — conflict with the widened E10: both leave a head from a failed session without merge-owner evidence, so a continued session ends in the merge-owner-missing blocker and a PO merge by hand. Resolved by the decision of 2026-11-24; the document is updated when #578 is implemented. The rule for a head the dispatcher did not push (a manual fix round) stays.
- `docs/MERGE-POLICY.md` → Merge Ownership and `docs/TAKEOVER-RULES.md` → Merge Takeover (checked 2026-11-24) — no conflict. The marker only says a dispatcher session pushed the head; the approval, check and review gates still decide the merge, and the merge-owner chain for the continuation is the Tech Lead's to document with #578.
- `docs/DISPATCHER-CONFIG.md` → fix round stopped by a provider usage limit (lines 871–873, issues #446 and #447) — no conflict. It already records the owner for a pushed head at the pause; the widened E10 extends the same outcome to a failed `/implement` session.
- #578 (Bug, 2026-11-24 comment and Decision A) — the third case is carried into E10 after the PO confirmed it in this session.
- E1 and E4 — no conflict. A failed session's blocker needing the PO's `/unblock` is existing dispatcher behaviour; E10 adds no PO touchpoint to the Goal. E8's stop is extended to continued sessions by a decision above.
- #160 decision "Token budget granularity" (2026-06-02) — replaced by "Usage limits: only the outcome is specified".
- #160 decisions "Feature #270 after the Raspberry Pi migration was dropped" and "Shared-file ordering never makes runnable work wait" (2026-09-27) — not carried as decisions; Feature structure and ordering are delegated to the Tech Lead.
- #160 success criterion on OSS compatibility invariants — left out; see Decisions.
- Epic #64 decisions (WIP limit of two with no file overlap; only the PO resolves decision blockers) — no conflict.
- #511 (Bug, Blocked Declaration and PO Decision a, 2026-11-29) — the decision is carried into E11 after the PO confirmed it in this session, together with the scope choices recorded above. Its open questions on fix and conflict rounds, a dirty working tree and the red `pytest` are settled by those decisions; the interaction with the "one attempt per head" rules and stale recovery is delegated.
- #490 (closed 2026-11-15) and `specs/418-fewer-reviews-reliable-tests/spec.md` — no conflict. #490 delivered gap 1, the checkpoint rule in `/implement` step 14, and rejected a dispatcher push only under Epic #418's scope. E11 is gap 2 and does not replace the rule.
- `docs/DISPATCHER-CONFIG.md` → "What is lost" (line 907) and the pause record (line 903), checked 2026-11-29 — conflict with E11: "The dispatcher does not commit or push leftover work." Resolved by E11, which lets the dispatcher push the session's own commits, and keeps "does not commit" for uncommitted changes; the document is updated when #511 is implemented.
- E5, E6 and E8 — no conflict. A usage-limit stop still pauses cleanly, and still does not count for the E8 stop. The push is no model call and no new PO touchpoint, so E1 and E7 hold.

- ADR-008, ADR-009, ADR-010 and ADR-011, checked 2026-12-05 — no conflict. The normal-flow boundary remains after refinement. This scope change is a spec-only PR that the PO merges; it neither changes issue/board status nor writes a Feature or Story breakdown. Only the Tech Lead refines the new E12 outcome after approval.
- `docs/REFINEMENT-PIPELINE.md` (readiness and story size), `specs/418-fewer-reviews-reliable-tests/spec.md`, `specs/733-code-size-limits/spec.md` and `specs/735-code-atlas/spec.md`, checked 2026-12-05 — no conflict. The trial applies existing size rules and records the reason a candidate fits the current budget; it creates no new numerical size limit. Slicing, size feedback, file splitting and cheaper reading stay in their existing scope. Completing those entire Epics is not a new hard dependency of #160.
- `docs/DISPATCHER-CONFIG.md` (GitHub rate-limit failures, session bounds, failure stop, draft continuation and the stopped-session push), `docs/PROJECT-STATUS.md` (blocker and readiness rules), `.claude/commands/implement.md` step 14, and #730, checked 2026-12-05 — no conflict in behaviour. E12 requires evidence of the existing stop and restart paths, including a run-log record when GitHub cannot accept a write. It does not invent an automatic restart, raise the turn limit or promise that uncommitted changes survive an ephemeral runner. The Goal's earlier broad wording is qualified by the 2026-12-05 decisions above.
- `docs/MERGE-POLICY.md` and `docs/required-check-policy.json`, checked 2026-12-05 — no conflict. The eligible-story trial still needs the independent review on the merged head, green required checks and every existing merge gate. An orchestration defect cannot be waived as a capacity or size exclusion.
- #401's finding (https://github.com/LauraMardones/headless-pr-workflow/issues/401#issuecomment-6726207192), #633 and #666, checked 2026-12-05 — evidence that size/reading and shared GitHub capacity affected runs, not proof that they explain every stop or that capacity is unlimited after the App change. The normal-flow trial and E12 use observed causes instead of assuming those explanations.

- #808 (Story, the Tech Lead's decision blocker and the PO's Decision A, 2026-12-06) — its wanted outcome is carried into the new Scope item and E13 after the PO confirmed it in this session. #808 is the story that serves E13; which Feature holds it is the Tech Lead's.
- ADR-003 (interim executor session boundary), checked 2026-12-06 — superseded by ADR-012, but its bounds table still names `AGENT_MAX_TURNS` 60, and its Consequences treat a change to that default as a change to accepted risk. Its Condition for Revisiting 2 (a real `/implement` run reaches `AGENT_MAX_TURNS`) has occurred with #771, #772 and #773. Resolved: ADR-003 is not edited; the amendment to ADR-012 records the configurable limit and its cap.
- ADR-012 (session start mechanism), checked 2026-12-06 — no conflict. It does not name the turn limit, and it receives the amendment. Its statement that a Claude session is bound by the Actions job limit stays, because the wall-clock bound is unchanged.
- ADR-011 and `specs/530-standing-slask-epic/spec.md` (M9), checked 2026-12-06 — no conflict. The ADR-012 amendment is a decision-document PR that only the PO merges; E9 covers its story after that merge.
- `scripts/dispatcher-invoke.sh` (`AGENT_MAX_TURNS="${AGENT_MAX_TURNS:-60}"`), `docs/DISPATCHER-CONFIG.md` (Bounds, and the table with `AGENT_MAX_TURNS` 60 and `AGENT_MAX_WALLCLOCK_SECONDS` 10800) and `docs/DISPATCHER-DECISIONS.md` (`session_bounds`), checked 2026-12-06 — conflict with E13: the dispatcher workflow passes no repository variable, so the limit is fixed at 60 in practice, and there is no cap or run-log line for a wrong value. Resolved by E13; the script and documents are updated when #808 is implemented. The variable name and the default of 60 stay, and `session_bounds` stays in Bash.
- `.claude/commands/implement.md` step 14 (turn budget: limit 60, stop at about 40), checked 2026-12-06 — conflict with E13: the hand-off point is fixed at 40 turns. Resolved by E13; the step is updated when #808 is implemented. The checkpoint rule and the pushed-state hand-off stay.
- #730 and `specs/733-code-size-limits/spec.md` (E7), checked 2026-12-06 — no conflict. A hand-off at the new point is still a planned hand-off at the turn budget, still recorded as a story too large for one session, and still needs the PO's `/unblock`. What counts as too large then depends on the configured limit.
- `specs/418-fewer-reviews-reliable-tests/spec.md` (E3, sessions that end with `error_max_turns`), checked 2026-12-06 — no conflict. The measure is unchanged; a higher limit changes only when a session reaches it.
- E5 and ADR-012 (the subscription reserve), checked 2026-12-06 — no conflict. The reserve is checked before a session starts; a longer session can use more of the five-hour window after its start. The cap of 150 bounds that use; no new check is added.
- E12, checked 2026-12-06 — no conflict. The turn-budget hand-off proof applies at whatever limit is configured.

- ADR-012, `docs/DISPATCHER-CONFIG.md`, `.github/workflows/dispatcher.yml` and `scripts/dispatcher-invoke.sh`, checked 2026-12-14 — the Claude workflow supplies subscription authentication and the session logs report `apiKeySource`. The start mechanism is unchanged.
- `docs/NORMAL-FLOW-TRIAL.md` and #814, checked 2026-12-14 — the order of eligible starts, interruptions and proof of automated actions still apply. The change to E6 does not qualify older comments missing their run links.
- The implementation index on #160 and F2.2 in #792 still require a billing observation. The 2026-12-14 E6 decision supersedes "Billing observation" in #792 (2026-12-06). After the spec merges, refinement updates both records under ADR-009.

Checked for the scope change of 2026-12-28:

- ADR-008 item 5, ADR-009 and ADR-011 — no conflict. The change comes as a spec PR that only the PO merges.
- ADR-010 item 4 — it names "WIP 2 for implementation" as an example of a queue limit. No supersession is needed: the ADR's Consequences say that queue limits are working rules and do not belong in the ADR.
- #358 (closed) and `docs/DISPATCHER-CONFIG.md` → WIP and queue limits — no conflict. The dispatcher and the flow review already read `WIP_LIMIT_IMPLEMENTATION`, and an unset or invalid value starts nothing. No code changes. The suggested value there is still 2; it is a suggestion, not the limit.
- `docs/PROJECT-STATUS.md` → WIP Pre-Flight Check — conflict: it says that the current value is 2 parallel stories. Resolved by E5: the variable is the source. The sentence is corrected in its own change after this spec merges.
- Epic #64 decision (WIP limit of two with no file overlap) — conflict for the number. Resolved by the decision "The WIP limit in E5 is the value the PO sets". The file-overlap rule stays.
- `specs/306-spec-merge-to-ready-stories/spec.md` — no conflict. It names a WIP limit of two, and says that the value is a repository variable.
- #810 (closed 2026-12-28), its decision of 2026-12-10 and F3.4 — no conflict. E13 now says the same as F3.4. The closure of #810 found that #776 and #777 finished in a single `/implement` session.
- E1 and `docs/NORMAL-FLOW-TRIAL.md` — no conflict. The normal-flow trial still records each candidate before its implementation starts. Only E13 accepts a later record.

## Delegated to the Tech Lead

- For the normal-flow trial: apply the existing readiness and size rules to the current session bounds, choose and record the fit and capacity evidence before each candidate starts, and collect the complete ordered attempt inventory. Publish the eligibility rules before the first start. The Tech Lead may choose suitable input stories and the evidence format, but may not choose successes afterwards, omit a failed attempt, waive a flow defect or change a restart authority.
- For E12: choose safe provoked cases in this repository or a copy, reuse existing stop tests and runtime evidence where they prove the required outcome, and specify the observable cause, saved-work and restart evidence. Implementation details and any needed refinement remain Tech Lead work; the PO's `/unblock`, notification and merge-gate rules are not delegated for removal.

- Slicing into Features and stories, including whether the existing Features (#267, #268, #269, #270, #288) and their issues are kept, regrouped or closed.
- Ordering, including shared-file ordering.
- The technical approach for each scope item.
- The unit and granularity of the usage limit, after #289.
- Where the usage limit and the reserve are configured, provided the PO can change them without a code change.
- Executor and model choice per issue.
- For E8: what counts as a failed session (apart from the provider usage-limit stop, which never counts), whether failures are counted in a row or within a time window, the starting threshold, where the setting and the failure count are kept, which PO action starts the dispatcher again, and whether failed `/merge` and `/cleanup` scripts count.
- For E9: how the dispatcher tells the PO's merge of a decision-document PR apart from other merges it did not confirm.
- For E10: the wait before a silent stop is continued, where it is set so the PO can change it without a code change, what counts as "no hand-off", how the dispatcher tells a draft PR with a session at work from one left behind, whether the continued session resumes on the same branch by a new `/implement` or by another command, and how the WIP count treats a draft PR left behind until it is continued.
- For the dispatcher-owned head after a failed session: where and when the merge-owner marker is recorded for a head a failed `/implement` session pushed (at the failure, or when the PR is handed off), how a head with no commit from a dispatcher session is told apart, and how `docs/DISPATCHER-CONFIG.md` and `docs/MERGE-POLICY.md` are updated.
- For E11: where in the dispatcher the push runs, how a branch with no PR yet is handled, how a push that fails is reported, what the blocker or pause record says when the pushed work fails the tests (a draft PR with a red `pytest` is the normal state during implementation), and how the push interacts with the "one attempt per head" rules and the stale recovery, since a push is new activity.
- For E13: the lowest valid value of `AGENT_MAX_TURNS`; how "about two thirds" is rounded and how `/implement` learns the configured limit; how the dispatcher workflow passes the variable; the wording of the run-log line for a value that falls back to 60; whether the record of a planned hand-off (#730) states the limit in force; which Feature holds #808; and a check that a session at 150 turns still leaves the review step room within the unchanged wall-clock bound, with the result recorded in refinement.

Not delegated: if #289 finds that a script cannot read the remaining subscription allowance, or that no mechanism meets E5 and E6 together, that is a decision blocker for the PO.

## Dependencies

- Epic #64 (status model, command contracts) — complete.
- External: the PO's Claude and ChatGPT subscriptions, Codex Cloud review, GitHub Actions and the Slack incoming webhook.
- Epic #306 depends on #289 from this Epic. #160 does not depend on #306.

- The normal-flow proof needs suitable ready stories under the existing session bounds and available GitHub and subscription capacity at their starts. The related improvements in #418, #530, #733 and #735 remain with those Epics; #160 does not acquire a hard dependency on their full completion. Capacity and size stops still need the separate E12 evidence.
- E13 adds no hard dependency. The ADR-012 amendment is a PO merge (ADR-011), and its verification uses the first three dispatcher `/implement` starts with limit 110: #775, #776 and #777 (Feature #526).

## Pre-mortem

- **Risk:** The dispatcher configuration changed after the trial. Reading today's workflow could hide a metered path used during a run.
  **Mitigation:** For each E1 story, match the session logs to the configuration at the revision used by that run. For Claude Code, check both the subscription login and `apiKeySource none`. Missing or conflicting evidence leaves E6 unproven.

- **Risk:** A session continues on paid credits after the allowance runs out despite a valid subscription login.
  **Mitigation:** Check the PO's account confirmation against the included-allowance decision and verify a clean pause separately. A credit balance available for overage leaves the safeguard unproven.
- **Risk:** A successful final run hides a retry that used different credentials, or the logs expire before verification.
  **Mitigation:** Retain the run link, attempt, revision and relevant non-secret authentication evidence for each session while the logs are available. Use the evidence for the actual executor. A Claude log cannot establish how a Codex session started.

Lessons read: none matched

Scope change 2026-12-28:

- **Risk:** A higher WIP limit lets stories collide or uses up the subscription allowance.
  **Mitigation:** The file-overlap rule, the usage limit and the reserve in E5 are unchanged and apply at every value.
- **Risk:** The number in the documents and the variable differ again.
  **Mitigation:** E5 names the variable as the limit. The 3 is only the value on a stated date.
- **Risk:** A record made after the starts hides that a story was chosen for its result.
  **Mitigation:** The rule is fixed: the first three starts with limit 110, in start order. The closure of #810 checked the order against the run logs.
- **Risk:** The run logs expire before this Epic closes.
  **Mitigation:** The closure summary of #810 keeps the start times, the number of sessions and the run links.

Lessons read: docs/lessons/run-the-real-chain-early.md (this change uses no new runtime, sandbox or account)

## Open Questions

None.
