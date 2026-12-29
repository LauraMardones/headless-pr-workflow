# Epic #306: Tech Lead: from spec merge to ready stories without the PO

**Epic issue:** #306

## Goal

After the PO merges a spec PR, the Epic is broken into Features and stories, and stories become ready to implement, with no PO action apart from decision blockers. The Tech Lead's scheduler derives every next action in the chain, and the board status, from GitHub facts. The board no longer starts any work.

Today the PO starts every refinement by hand, the refine commands ask the PO product questions mid-session, and moving a board card is enough to start work. ADR-008 to ADR-010 decided the change on 2026-09-28. Without this Epic they stay accepted and not in effect.

## Scope

In:

- Start signal: the Tech Lead notices a merged spec PR, for a new spec or a scope change, and starts the Epic-to-Feature breakdown with no PO action.
- Spec check before use: before the Tech Lead starts work on a merged spec, a script checks that the spec meets the Definition of Ready in `specs/README.md`. A spec that fails reaches the PO as a decision blocker (#438).
- Refinement sessions start as ADR-012 describes: the dispatcher runs Claude Code on the PO's subscription token, with the same gates as an implementation session (#319).
- Rewritten `/refine*` commands: a tech-lead role that reads the spec at a known commit, makes no product decisions, raises a decision blocker for a specification defect instead of asking the PO, records the spec commit it refined against, and writes no board status and no `PO status:` line. This includes the refinement completeness check (`scripts/refine-check`, #344).
- Traced acceptance criteria: Feature criteria name the Epic criteria they serve, and story criteria name their Feature criteria. Stories already carry a requirements mapping (#350). A script checks across the Epic that every Epic criterion is covered and that no criterion lacks a parent.
- A comment on an issue the scheduler cannot place: when a Story, Task or Bug is opened without a `Parent epic:` or a `Feature group:` line, the automation posts a comment within two minutes that names the missing line and how to fix it. It never edits the issue's body, labels or board status, and it writes nothing while `DISPATCHER_ENABLED` is not `true` (#699).
- Just-in-time story refinement: the Tech Lead keeps 3–5 stories ready to implement and refines no further ahead. The big-bang exception in `docs/REFINEMENT-PIPELINE.md` is removed. A refined story that waits for a hard dependency counts toward the buffer. One exception: an unrefined hard dependency of such a waiting story is refined even when the buffer is full, so only those dependencies can take the buffer above five.
- Just-in-time Feature breakdown: the Tech Lead breaks the next Feature into stories only when the ready buffer needs refilling and no story from an earlier breakdown is left to refine. A story that cannot be refined now, because it waits for the PO's answer to a decision blocker or its last refinement failed, does not hold back the next breakdown. The Epic-to-Feature breakdown still happens at once after a spec merge.
- Order between Epics: the PO sets a priority label on an Epic and the scheduler follows it. Equal priority falls back to the earlier spec merge.
- Re-refinement after a scope change: affected Features and stories are re-refined before any of them is implemented further.
- Re-refinement after `/unblock` for a story in flight: a Story, Task or Bug with an open linked PR, whose latest refinement is older than the PO's `/unblock` on its decision blocker, is refined again by the scheduler, as a story with a stale spec record is. No fix round, conflict round, `/review` or `/merge` starts for it before that. This also holds when the PO's answer waives a review finding. When the refinement waits for a spec change, also in another Epic, the scheduler refines the story again once that spec has merged. One exception: an answer that `/implement` records itself under spec #519 (E5) needs no refinement. `docs/commands/dispatcher-scheduler.md` states the rule (#824, Feature #876; taken over from spec #530).
- The scheduler: a script, with no model, chooses the next action from hard dependencies, priority, queue limits, the WIP limit of two and file overlap. It replaces the board trigger in the dispatcher, including for starting implementation.
- The board shows facts: only the scheduler writes status, it overwrites manual moves, and the intent statuses are removed or renamed. `/implement`, `/review`, `/merge` and `/cleanup` stop moving cards.
- The board follows events: the scheduler's writer runs on every dispatcher run and also on PR and issue events, such as a PR opened, marked ready for review or merged, or an issue closed. The board then shows a session's result within two minutes, while the session still runs. The writer stays the only writer, two writes never leave an older status on an item, and it writes nothing while `DISPATCHER_ENABLED` is not `true`.
- The Epic issue as index: the Tech Lead keeps it linked to the spec and showing progress.
- No refinement under an Epic with no merged spec. Stories already refined under such an Epic can still be implemented.
- A usage finding that affects scope or an acceptance criterion becomes a decision blocker. Any other finding is noted.
- `/verify-closure` checks an Epic against its spec's Epic criteria. For the checks only the PO can perform, it gives the PO the exact steps and what to expect.
- The `/refine*` commands stay invocable by hand, under the same rules.
- `docs/PROJECT-STATUS.md` (fact and intent, transitions, recovery) and `docs/REFINEMENT-PIPELINE.md` (pipeline shape, escalation triggers) are brought in line.
- #258 and #283 are re-refined against ADR-010.
- The "ready for refinement" Slack notification is retired.
- Refinement sessions respect the usage limit, the reserve and the pause switch from #160.
- An end-to-end proof from the initial spec merge to the first story ready for implementation.

Out:

- The cycle from a ready story to cleanup, which is #160. Only its trigger and its status display change here.
- Choosing how sessions are started. ADR-012 decided it, from spike #289 in #160.
- The `/spec` command and the specification phase itself (#302 under #173).
- Writing the specs for #173, #236 and #272.
- Product decisions in refinement, and removing decision blockers as a human touchpoint.
- Changing the values of the ready buffer (3–5) or the WIP limit (two). Both are repository variables (#358).
- WSJF ordering (#400) and recording the allowance cost of each issue (#399). They wait for a later Epic.
- A dashboard that replaces the board.
- Pre-delivery intake (#236).
- Adding a missing `Parent epic:` or `Feature group:` line automatically, or moving such an issue to the catch-all. The comment only reports.
- A hook that stops a plain `gh issue create` in an assistant session (#699 → Out of scope).
- Letting the review loop or the board handle a story whose refinement is older than the PO's `/unblock` (#824 option b). The board shows such a story as Not refined until it is re-refined.
- How `/implement` continues after the PO answers its own decision blocker. Spec #519 (E5, Feature #878) owns it.

## Acceptance Criteria

Give each criterion its own result, even when several use the same run. For E1 and E9, follow one real Epic from its initial spec merge through Feature breakdown to its first story ready for implementation. This is the integration Epic. Other checks may use different real cases.

Use repeatable tests for scheduler decisions. Cite the tested revision and the result for each case. Use timestamped GitHub records for integration effects. Missing evidence leaves the result unproven. The checks for E17–E19 apply unless E20 applies. The event and comment checks assume an enabled dispatcher. For E17–E19 cite the corresponding rule in `docs/commands/dispatcher-scheduler.md`.

Historical runs qualify when the evidence links the events, timestamps and running revision, shows the relevant behavior was already deployed, and explains why subsequent changes do not invalidate the observation. If the behavior changed, use evidence from the changed version. A missing timestamp cannot prove a deadline. At closure, give the PO steps for any hands-on judgment still needed.

- **E1:** A merged spec starts the Epic-to-Feature breakdown without a PO command.
  - **Verified by:** On the integration Epic, link the merge, the first refinement and the resulting Features. Check the timeline for any manual start.
- **E2:** Every Feature criterion names a valid Epic criterion.
  - **Verified by:** Run `scripts/criteria-check` on the integration Epic and check each Feature reference against its spec.
- **E3:** Refinement escalates a product choice the spec does not settle without deciding it.
  - **Verified by:** The PO compares a usage finding that contradicts an unrefined story criterion with the resulting decision blocker and the criterion history. The blocker must leave the choice open and the criterion unchanged. Use a recorded case or have the PO post the finding.
- **E4:** An unrefined story cannot become ready for implementation.
  - **Verified by:** Check that an unrefined story with no dependencies is excluded from the ready set.
- **E5:** Moving a board card cannot start work.
  - **Verified by:** Replay the same GitHub facts with two different card positions. Neither a refinement nor an implementation may start solely because of the move.
- **E6:** The board shows each implementation issue's current stage.
  - **Verified by:** Compare the integration Epic's cards with the stage derived from issue and PR facts at the same time. List any mismatch.
- **E7:** After a scope change, affected Features are refined against the new spec before work on their stories continues.
  - **Verified by:** For a merged scope change, show that each affected Feature's refinement record names the new spec commit and precedes the first subsequent implementation action on its stories.
- **E8:** Epic closure evaluates the criteria in the merged spec.
  - **Verified by:** Compare this spec's criterion ids and wording with the verification matrix for #306. Each must have exactly one row with its own result and evidence.
- **E9:** When no decision blocker arises, the first story under the Epic becomes ready for implementation automatically after the initial spec merge, without further PO action.
  - **Verified by:** On the same Epic as E1, link the spec merge, the parent Feature and the first story to become ready. Record the merge and readiness times. Show from the scheduler or issue history that refinement had passed and all hard dependencies were satisfied at readiness. Check the intervening timelines for decision blockers and PO commands or comments. The example qualifies only if none occurred.
- **E10:** An Epic without a merged spec gets no new refinement.
  - **Verified by:** In the scheduler test with a missing spec, check the skip reason and absence of refinement for the Epic and its descendants. Previously refined work remains eligible for implementation.
- **E11:** Every story criterion names a valid Feature criterion.
  - **Verified by:** Check the story references in the integration Epic's coverage output. As a cross-check, follow one actual story criterion through its Feature to the spec.
- **E12:** Every Epic criterion has delivery coverage.
  - **Verified by:** For the integration Epic, show a covering Feature criterion or a permitted coverage-table trace for each id. Report gaps and skipped issues separately.
- **E13:** A Story, Task or Bug missing placement metadata gets a comment identifying the missing line and how to supply it.
  - **Verified by:** Check the comment text for missing `Parent epic:`, missing `Feature group:` and both missing. If a real case exists, link its comment. Otherwise cite the comment tests.
- **E14:** The placement comment arrives within two minutes of opening the issue.
  - **Verified by:** Compare issue creation and comment timestamps on a real affected issue. If there was none, cite the opening-event tests and state that no live timing was observed.
- **E15:** A merged spec that fails the Definition of Ready reaches the PO as a decision blocker.
  - **Verified by:** Use a failing `spec-check` case such as unresolved Open Questions and trace the failure to the decision blocker before breakdown.
- **E16:** Refinement resumes after the PO answers a decision blocker.
  - **Verified by:** Replay an answered blocker with an older refinement record. Check that the next refinement starts automatically after `/unblock` and uses the answer.
- **E17:** A story with an open PR is selected for re-refinement after `/unblock`, including a waiver.
  - **Verified by:** Check both in-flight lists for reason `unblocked`, including with a full buffer.
- **E18:** An open PR cannot advance while required re-refinement is outstanding.
  - **Verified by:** Test each prohibited action separately after `/unblock` and before successful re-refinement (fix round, conflict round, review, merge). Any start fails this rule. Check the rule in `docs/commands/dispatcher-scheduler.md`.
- **E19:** A story in flight is selected again when the spec its refinement awaits merges.
  - **Verified by:** Check the waiting state before merge and `spec-merged` afterwards, including a spec in another Epic.
- **E20:** An answer recorded by `/implement` under #519 E5 is exempt from the extra refinement.
  - **Verified by:** Compare a recorded answer with an otherwise identical unrecorded answer. Only the recorded case may bypass the gate.
- **E21:** An open hard dependency prevents a refined story from becoming ready.
  - **Verified by:** Use a story with two hard dependencies and check readiness while both are open and after only one closes.
- **E22:** An otherwise eligible refined story becomes ready on the first scheduler run after its last hard dependency closes.
  - **Verified by:** Compare the last dependency's closure time with the next run's readiness decision.
- **E23:** The scheduler refills the buffer when fewer than three stories are ready and eligible work remains within capacity.
  - **Verified by:** With eligible work and room in the buffer, check that two ready stories trigger refill and three stop it.
- **E24:** A refined story waiting on a hard dependency counts towards the buffer.
  - **Verified by:** Compare the buffer count with and without one waiting story. It must increase by one.
- **E25:** An unrefined hard dependency of a waiting story remains eligible for refinement even with a full buffer.
  - **Verified by:** At capacity, check that the scheduler selects the dependency and identifies the waiting story.
- **E26:** Only hard dependencies of waiting stories may take the buffer above five.
  - **Verified by:** With five counted stories, offer an unrelated candidate and a needed dependency. Check the reason for every admission above five.
- **E27:** Unless needed to refine a waiting story’s hard dependency, a new Feature breakdown waits until the buffer needs refilling.
  - **Verified by:** With no earlier story left to refine, check that a full buffer holds the next Feature back and an open buffer permits breakdown.
- **E28:** Unless needed to refine a waiting story’s hard dependency, a new Feature breakdown waits for eligible stories from earlier breakdowns to be refined.
  - **Verified by:** With an open buffer, compare the next action before and after the last eligible earlier story is refined. A blocked or failed refinement alone must not hold up the Feature.
- **E29:** The next scheduler run corrects a manually moved card.
  - **Verified by:** For an unrefined card manually moved to Ready, compare its move history with the next enabled run's write. The card must return to the stage derived from unchanged GitHub facts.
- **E30:** Pausing the dispatcher prevents new refinement sessions.
  - **Verified by:** In a dispatcher run or repeatable test with `DISPATCHER_ENABLED=false` and eligible work, check the session-start log for zero new refinements.
- **E31:** The Epic issue links to its current spec.
  - **Verified by:** Follow the integration Epic's spec link and compare its revision with the latest merged spec revision.
- **E32:** Feature progress shows how much work remains.
  - **Verified by:** Compare each displayed Feature count with its open and total child issues at the same observation time.
- **E33:** Epic progress shows how much work remains.
  - **Verified by:** Compare the Epic index and board with the actual outstanding work at the same observation time.
- **E34:** The board follows PR events within two minutes, even during a session.
  - **Verified by:** For one real story, pair each draft-open, ready-for-review and merge timestamp with the corresponding board write. Report each delay. Any delay over 120 seconds fails.
- **E35:** The board follows issue events within two minutes, even during a session.
  - **Verified by:** Pair a real issue event during a session with the resulting board change. Check the elapsed time against 120 seconds.
- **E36:** A stage lasting longer than two minutes appears while it is active, even within a single session.
  - **Verified by:** Compare the board history with the PR intervals for In implementation and In review. A qualifying stage first shown after it ended fails.
- **E37:** After a scope change, affected stories are re-refined before further implementation.
  - **Verified by:** For each affected story, compare the refinement record naming the new spec commit with the first subsequent implementation action. An earlier start fails.

### Trace from the earlier criteria

The table identifies which outcomes to review when updating a parent reference. Link only outcomes the child actually serves. Historical summaries retain their original meaning at their recorded spec revision.

| Earlier criterion | Current criteria |
|---|---|
| E1 | E1, E9, E10 |
| E2 | E2, E11, E12, E13, E14 |
| E3 | E3, E15, E16, E17, E18, E19, E20 |
| E4 | E4, E21, E22, E23, E24, E25, E26, E27, E28 |
| E5 | E5, E29, E30 |
| E6 | E6, E31, E32, E33, E34, E35, E36 |
| E7 | E7, E37 |
| E8 | E8 |

## Decisions

### The whole scheduler belongs to this Epic — 2026-10-01

**Chosen:** #306 delivers the complete ADR-010 scheduler. It replaces the board as trigger for the entire chain, including starting implementation and showing the review, merge and done states. This matches the #160 spec, which keeps the board trigger only until #306 replaces it.
**Rejected:** Only up to "ready to implement" — implementation would keep the board trigger, the rest of ADR-010 would have no home, and the #160 spec would need a correction.

### Milestone — 2026-10-01

**Chosen:** Milestone 6 — Autonomous Execution, the milestone of #160, which this Epic was split from.
**Rejected:** M7 Pre-Delivery Intake — it is about what happens before delivery items exist. A new milestone — not needed.

### Epics without a merged spec get no new refinement — 2026-10-02

**Chosen:** The Tech Lead refines nothing under an Epic that has no merged spec. This applies to the Epics created before ADR-008 (#173, #236, #272). Stories already refined under those Epics can still be implemented. To continue such an Epic, the PO runs `/spec` with its issue number.
**Rejected:** Refine old Epics from their issue body — the issue body would become a source of scope again, which ADR-008 rules out. Stop all work under old Epics, including refined stories — it would halt #236's refined stories until its spec is written.

### Epic closure against the spec is part of this Epic — 2026-10-02

**Chosen:** `/verify-closure` checks an Epic against its spec's Epic criteria (ADR-009), and that change is delivered by #306.
**Rejected:** Leave it to Epic #272 — #306 would deliver traced criteria that nothing checks at closure.

### A usage finding that affects scope or a criterion is a decision blocker — 2026-10-02

**Chosen:** When refinement meets a usage finding that affects scope or an acceptance criterion, it raises a decision blocker for the PO. An answer that changes scope goes into a spec PR. A finding that affects neither is noted and refinement continues.
**Rejected:** Refinement incorporates the finding itself — it would let refinement change what was specified, against ADR-009. Leave usage findings out of #306 — findings would reach no story unless the PO wrote a spec PR unprompted.

### Refinement can still be started by hand — 2026-10-02

**Chosen:** The `/refine*` commands stay invocable by hand, for example when the scheduler is paused. A manual run follows the same tech-lead rules and makes no product decisions.
**Rejected:** Only the Tech Lead starts refinement — the PO would have no fallback when the scheduler or session start is down.

### The proof Epic is not named in advance — 2026-10-08

**Chosen:** The criteria are verified on the first Epic whose spec merges after this Epic's work is in place.
**Rejected:** Name #236 or #272 now — closure of #306 would depend on the PO writing that particular spec. A small purpose-made test Epic — it proves the chain on artificial scope and leaves throwaway issues.

### Closure verification guides the PO through the hands-on checks — 2026-10-08

**Chosen:** `/verify-closure` gives the PO step-by-step instructions for every check the PO performs by hand, including what to post and what to expect.
**Rejected:** Leave the PO to work the steps out from the **Verified by:** lines — the PO asked to be prompted.

### Eight Epic criteria, three of them checked by hand — 2026-10-08

**Chosen:** Eight criteria. The PO acts by hand for three (E3, E5, E7) and reads evidence for the rest. "No refinement without a spec" is part of E1, and the pause switch is part of E5. "The scheduler uses no model" and "refinement respects the usage limit and the reserve" stay in scope and are not Epic criteria: the first is an ADR-010 rule checked in review, and #160's E5 verifies the limits for every session.
**Rejected:** Ten criteria with five hands-on checks — too much for the PO to verify at closure.

### Status names are delegated — 2026-10-08

**Chosen:** The Tech Lead chooses the board's status names and the fact behind each, bound by ADR-010: every status describes a state, and the PO can read each issue's stage and what remains of each Feature and Epic.
**Rejected:** The PO decides the status list — the PO sees the result on the board and in `docs/PROJECT-STATUS.md` and does not need to choose the names.

### The PO orders Epics with a priority label — 2026-10-08

**Chosen:** When several Epics have a merged spec, the scheduler serves them by the priority label the PO sets on the Epic. Equal priority falls back to the earlier spec merge. A label is a fact, so this fits ADR-010.
**Rejected:** Earlier spec merge first, always — the PO could not let a later Epic overtake. Delegate the ordering between Epics to the Tech Lead — the PO would not steer between Epics.

### No big-bang refinement — 2026-10-08

**Chosen:** Story refinement is always just-in-time against the ready buffer of 3–5. The big-bang exception in `docs/REFINEMENT-PIPELINE.md` is removed. A small Epic simply has all its stories in the buffer at once.
**Rejected:** Keep big-bang refinement as a choice a spec can make — one more mode to build and test.

### WSJF ordering and allowance cost per issue stay out — 2026-11-06

**Chosen:** WSJF ordering (#400) and recording the allowance cost of each issue (#399) are not part of #306. They wait for a later Epic. The order stays as decided above: the PO's priority label on the Epic, then the Tech Lead's rule within it.
**Rejected:** Take both into #306, as the merged #418 spec expects — it needs an ADR amending ADR-010 and cost data that does not exist yet. Take only #399 — it adds scope that no criterion of this Epic needs.

### Starting refinement sessions is part of this Epic — 2026-11-06

**Chosen:** Refinement sessions start as ADR-012 describes, and #319 belongs to #306, as ADR-012 states. Only the choice of mechanism stays out; ADR-012 made it.
**Rejected:** Leave the session start for refinement in #160 — #306 would depend on #160 for the step that removes the PO from refinement.

### A script checks a spec before the Tech Lead uses it — 2026-11-06

**Chosen:** Before work starts on a merged spec, a script checks it against the Definition of Ready (#438). A spec that fails reaches the PO as a decision blocker, and refinement makes no guess.
**Rejected:** Rely only on the check in the spec session — once refinement starts without the PO, nothing would catch a spec merged with a gap.

### Features are broken into stories just in time — 2026-11-07

**Chosen:** The next Feature is broken into stories only when the ready buffer needs refilling and no story from an earlier breakdown is left to refine. Stories created by a Feature breakdown wait as a queue, and story refinement draws from that queue. A story waiting for the PO's answer or after a failed refinement does not hold back the next breakdown. This extends "No big-bang refinement" from stories to Features; that decision stands.
**Rejected:** Break down every Feature right after the Epic refinement, as the scheduler delivered by #473 does (step 4 runs before implementation starts, with no limit) — it is big-bang refinement at Feature level, and usage findings could no longer reach later Features. A fixed number of Features broken down ahead — one more number to set, while the buffer already says when more work is needed. The PO moves issues to "Ready for refinement" by hand to start refinement — the board would trigger work again, against ADR-010.

### Out-of-scope findings are handled by a separate Epic — 2026-11-07

**Chosen:** Work found during implementation that lies outside an Epic's scope goes to a catch-all Feature under a catch-all Epic for the whole repository. That Epic gets its own spec, which states how the Tech Lead sorts its findings into existing Features and what maintenance the Tech Lead may refine without asking the PO. This Epic does not change for it.
**Rejected:** Add the sorting of findings and the follow-up of leftovers to this Epic — this Epic would depend on an Epic that has no spec yet.

### No milestone — 2026-11-15

**Chosen:** This Epic has no milestone. The `**Milestone:**` line is removed from this spec. This replaces the decision "Milestone — 2026-10-01". HPW no longer uses milestones (ADR-015).
**Rejected:** Keep the line as a historical record, as ADR-015 item 4 allows for merged specs — this spec changes anyway in this PR, and the line would name a milestone that no longer guides any work.

### The board is written on PR and issue events — 2026-11-15

**Chosen:** Besides each dispatcher run, the scheduler's writer also runs on PR and issue events, so the board shows a session's result while the session still runs. It stays the only writer, and two writes never leave an older status on an item. The PO chose this on #573 (option b, [comment](https://github.com/LauraMardones/headless-pr-workflow/issues/573#issuecomment-6894961375)) and confirmed it in this session. Evidence on #573: in run 43699972219 the board showed "Ready to implement" for about eight minutes after the session had opened PR #568, and never showed "In implementation".
**Rejected:** Run the writer again inside the dispatcher run after each session ends (#573 option a) — "In implementation" and "In review" stay invisible when one session does both. Keep one write per dispatcher run (#573 option c, Feature #461 decision "Where the writer runs") — the board stays stale for the length of a session.

### The board follows an event within two minutes — 2026-11-15

**Chosen:** Two minutes from a PR or issue event to the board showing its result.
**Rejected:** Five minutes, the dispatcher's own rhythm — a stage of a few minutes could still be missed. Leave the bound to the Tech Lead — E6 could not be checked against a fixed number at closure.

### The timing is part of E6 — 2026-11-15

**Chosen:** E6 is amended: the board follows an event within two minutes, and its **Verified by:** adds the event and board times for one proof story.
**Rejected:** A new criterion E9 — one more closure check for the same outcome, a board that shows the current state.

### Event-driven board writes follow the pause switch — 2026-11-15

**Chosen:** No board write while `DISPATCHER_ENABLED` is not `true`, also on PR and issue events. #160's decision "Pause mechanism" keeps its meaning: the switch stops every dispatcher write.
**Rejected:** Keep writing the board while paused — the board would stay current when the PO merges by hand, but the pause switch would no longer stop every dispatcher write.

### A waiting story's unrefined dependency is refined even when the buffer is full — 2026-12-04

**Chosen:** A refined story that waits for a hard dependency keeps counting toward `READY_BUFFER_MAX`. An unrefined hard dependency of such a waiting story is refined even when the buffer is full, so only those dependencies can take the buffer above `READY_BUFFER_MAX`. The PO chose this on #703 (option b, [reply](https://github.com/LauraMardones/headless-pr-workflow/issues/703#issuecomment-7401341567) to the [blocker](https://github.com/LauraMardones/headless-pr-workflow/issues/703#issuecomment-7401231663)) and confirmed it in this session. Evidence on #703: on 2026-11-30 eight refined stories waited on open dependencies (#680–#686, #543), so the buffer read ready 0 and waiting 8, every run skipped all candidates with `buffer-full`, and #639, which #543 waits for, was never refined. This adds an exception to "No big-bang refinement" and "Features are broken into stories just in time"; both decisions stand.
**Rejected:** Stop counting waiting stories, so the limit counts ready stories only (#703 option a) — refined stories that wait could pile up without a limit, and each would be refined again after a scope change. Keep the rule and close #703 (option c) — the PO would keep breaking such stalls by hand, by raising `READY_BUFFER_MAX` or starting the dependency's refinement.

### The dependency exception is part of E4 — 2026-12-04

**Chosen:** E4 is amended: it states that a waiting story counts toward the buffer and that only its unrefined hard dependencies can take the buffer above five. Its **Verified by:** adds a run that refined such a dependency while the buffer was full.
**Rejected:** A new criterion E9 — one more closure check for the same outcome, a buffer that keeps refinement going within its limit.

### Evidence for the dependency exception — 2026-12-04

**Chosen:** The proof Epic gives the evidence when the case happens there. When it does not, the scheduler's tests for the case are the evidence, as E3 uses the spec check's tests.
**Rejected:** The proof Epic only — the case may not occur, and the PO or the Tech Lead would have to set up a stall by hand. The tests only — no live run would show the rule at work when one is available.

### The mechanics of the dependency exception are delegated — 2026-12-04

**Chosen:** The Tech Lead decides how the exception works with the scheduler's other rules, including a dependency whose Feature is not refined yet. Two bounds hold: the buffer alone never holds such a dependency back, and nothing is refined under an Epic with no merged spec.
**Rejected:** The exception also refines the dependency's Feature when the buffer is full, as a product rule — it fixes one mechanism in the spec where the outcome is enough. The exception covers the dependency story only — under an unrefined Feature the stall could remain.

### An issue the scheduler cannot place gets a comment when it is opened — 2026-12-08

**Chosen:** When a Story, Task or Bug is opened without a `Parent epic:` or a `Feature group:` line, the automation posts a comment that names the missing line and how to fix it. Both lines count, because the scheduler skips the issue in both cases (`no-parent`, `no-feature`). The comment belongs to this Epic, next to Feature #460's F2.11 ("no Story, Task or Bug stays directly under an Epic"). The PO chose this home on #699 (option a, [reply](https://github.com/LauraMardones/headless-pr-workflow/issues/699#issuecomment-7415809233) to the [blocker](https://github.com/LauraMardones/headless-pr-workflow/issues/699#issuecomment-7408842659)) and confirmed it in this session. Evidence on #699: on 2026-11-29 the open issues #399, #484 and #508 had no `Feature group:` line, and a rule in an assistant memory had not prevented it (#626).
**Rejected:** A class for guards on catch-all filing in spec #530 (#699 option b) — the rule that no story stays without a Feature belongs to this Epic. Do not do it (#699 option c) — the `no-feature` note (#616) comes only after a scheduler run and covers no issue without `Parent epic:`. A comment for a missing `Parent epic:` only — a missing `Feature group:` would still be found only after a scheduler run.

### The comment only reports — 2026-11-29

**Chosen:** The automation posts a comment and never edits the issue's body, labels or board status. It does not add the missing lines, because `Found under:` and `Origin:` cannot be known, and spec #504 (E1) requires both on a catch-all issue. The PO chose this on #699 (option A, 2026-11-29, in a PO session). Reconfirmed by the PO on 2026-12-08.
**Rejected:** Move the issue to the catch-all automatically (#699 option B) — the automation would have to guess the origin.

### The comment comes within two minutes — 2026-12-08

**Chosen:** Two minutes from the issue being opened to the comment, the same bound as the board after an event (E6).
**Rejected:** No bound in the spec — E2 could not be checked against a fixed number at closure.

### The comment follows the pause switch — 2026-12-08

**Chosen:** No comment while `DISPATCHER_ENABLED` is not `true`. #160's decision "Pause mechanism" keeps its meaning: the switch stops every automation write, as for the event-driven board writes.
**Rejected:** Comment also while paused — the pause switch would no longer stop every automation write.

### The comment is part of E2 — 2026-12-08

**Chosen:** E2 is amended: a Story, Task or Bug opened without `Parent epic:` or `Feature group:` gets the comment within two minutes. An issue without a parent is a gap in the chain E2 traces. Its **Verified by:** adds one real issue with the open and comment times.
**Rejected:** Amend E4 — E4 is about when a story becomes ready, not about a missing parent. A new criterion E9 — one more closure check for the same outcome, a chain with no missing parent.

### Evidence for the comment — 2026-12-08

**Chosen:** The closure evidence shows one real issue that got the comment, with its open and comment times. When no such issue was opened, the tests for the comment are the evidence, as for the dependency exception in E4.
**Rejected:** The PO opens an issue by hand to check it — a fourth hands-on check, against the decision "Eight Epic criteria, three of them checked by hand". The tests only — no live run would show the comment when one is available.

### A hook against plain issue creation stays out — 2026-12-08

**Chosen:** A hook that stops a plain `gh issue create` in an assistant session is not part of this Epic, as #699 states. The PO may ask for it later.
**Rejected:** Take it into this Epic — #699 left it out, and the comment covers every way an issue is opened, including the GitHub web form.

### A story with an open PR is re-refined after `/unblock` — 2026-12-08

**Chosen:** A Story, Task or Bug with an open linked PR, whose latest refinement is older than the PO's `/unblock` on its decision blocker, is refined again by the scheduler, as a story with a stale spec record is. No fix round, conflict round, `/review` or `/merge` starts for it before that. The PO chose this on #824 (option a, [reply](https://github.com/LauraMardones/headless-pr-workflow/issues/824#issuecomment-7529359115), 2026-12-08). Spec #530 first held the rule as its E11 and moved it to this Epic on 2026-12-13, with Feature #876 and bug #824. Reconfirmed by the PO on 2026-12-20. Evidence on #824: on 2026-12-07 the PO answered the decision blocker on #775 while PR #820 was open. The scheduler chose no refinement and no review was requested, so the story waited with no blocker until a manual `/refine 775`.
**Rejected:** The review loop keeps handling the story (#824 option b) — review and merge would go on before the PO's answer is refined. Neither (#824 option c) — a story in this state can still wait with no blocker.

### An answer that `/implement` records itself needs no refinement — 2026-12-20

**Chosen:** The rule does not apply to an answer that `/implement` records itself under spec #519 (E5): there, work continues on the same PR with no `/refine` session. Every other answer on a story with an open PR is refined first, including an answer that changes scope. This narrows the decision of 2026-12-08, which was written the day before spec #519 gained E5.
**Rejected:** Refine first after every answer — one rule, but one extra session for each answer to an `/implement` blocker, and it would reverse the PO's decision in spec #519.

### A waiver of a review finding is refined like any other answer — 2026-12-20

**Chosen:** When the PO waives a review finding and replies `/unblock` on a story with an open PR, the story is refined again before work continues. One rule covers both answers the PO can give: waive the finding, or fix it in the story, which changes the story's criteria.
**Rejected:** Skip refinement after a waiver — it saves one short session per waiver, but needs one more rule that recognises a waiver and counts the story as refined.

### A story in flight is refined again when the spec it waits for merges — 2026-12-20

**Chosen:** When the refinement of a story with an open PR waits for a spec change, the scheduler refines the story again once that spec has merged, also when the spec belongs to another Epic. Today the scheduler lifts the hold after such a merge but still skips the story, because it is in flight and its own spec record is not stale. A spec change in the story's own Epic is already covered, because it makes the record stale.
**Rejected:** Accept the risk — the story would wait, shown as "Refinement failed" on the board, until someone runs `/refine` by hand.

### The re-refinement after `/unblock` is part of E3 — 2026-12-20

**Chosen:** E3 is amended, because it already says that refinement resumes after the PO's answer.
**Rejected:** A new criterion E9 — one more closure check for the same outcome, refinement that resumes after the PO's answer.

### Evidence for the re-refinement after `/unblock` — 2026-12-20

**Chosen:** A scheduler test and the scheduler document, as the PO chose in spec #530 on 2026-12-09, and also a test for the stop before a fix round, conflict round, review or merge. That stop is not built for this case today.
**Rejected:** Only the scheduler test and the document — E3 would promise the stop with no evidence for it. A run log of a real re-refinement (rejected in spec #530 on 2026-12-09) — the case is rare and cannot be produced on demand.

### Evidence from real runs and repeatable tests — 2026-12-29

**Chosen:** Replace “The proof Epic is not named in advance” (2026-10-08). A documented earlier run can prove a behavior that was already in place. Keep one real end-to-end timeline for E1 and E9. Test deterministic decisions separately, including the dependency exception. This replaces the requirement in “Evidence for the dependency exception” to look for that case on the proof Epic first. The evidence rules for each outcome above govern where earlier checks required a fresh manual action.

**Rejected:** Wait for the next new Epic for every check, or retain all the earlier live scenarios as prerequisites. An unrelated later delivery or a rare event would delay verification of behavior for which suitable evidence already exists.

### One result per outcome — 2026-12-29

**Chosen:** Replace the grouping in “Eight Epic criteria, three of them checked by hand” (2026-10-08) and the later decisions grouping timing under E6, the dependency exception under E4, the comment under E2 and re-refinement under E3. Keep one outcome at each of E1–E8 and assign E9–E37 to the others. The trace table maps the earlier ids. At re-refinement, check each Feature link against the specific outcome it serves. The product rules, exceptions and thresholds stay in force.

**Rejected:** Decimal Epic ids are outside the current checker format. Eight combined verdicts would still hide which outcomes failed.

### E9 ends at the first ready story — 2026-12-29

**Chosen:** For the real timeline in “Evidence from real runs and repeatable tests”, stop at the first story ready for implementation. This replaces the 3–5 story count in E9 from PR #1149. E23–E28 still check refill, capacity, dependencies and Feature breakdown. The buffer settings stay at 3–5.

**Rejected:** Require three ready stories at once. Implementation can take a story out of the ready queue before the next one becomes ready. A snapshot of the queue would then hide a successful automatic handoff.

## Checked Against

- E9, 2026-12-29 — ADR-009 item 6, `docs/REFINEMENT-PIPELINE.md` and `docs/commands/dispatcher-scheduler.md` retain the existing buffer rules. E1 and E9 still share one real timeline. E16 still covers resumption after a decision blocker.

- 2026-12-29 — ADR-008 through ADR-011, `specs/README.md`, `docs/commands/dispatcher-scheduler.md`, `scripts/criteria-check` and `.claude/commands/verify-closure.md`. Integer Epic ids preserve the existing verification format. The split changes the meaning of references in #306 and its Features, so their coverage must be checked again after merge. The spec leaves the board and approval rules unchanged.

- ADR-001 (runner integration) — no conflict; superseded by ADR-002.
- ADR-002 (GitHub Actions runner) — no conflict for the runner. Its dispatch trigger (the poll acts on board status) is amended by ADR-010, and this Epic implements that amendment.
- ADR-003 (interim executor session boundary) — not affected; superseded by ADR-012.
- ADR-006 and ADR-007 (Codex review, approval gate) — no conflict; both are Accepted. The scheduler derives "mergeable" from these gates and does not change them.
- ADR-008 (Epic spec in the repository) — no conflict. This Epic delivers what its "Effective when" clause waits for: the refine commands and the decision pre-check read the spec, the spec merge is the start signal (item 4), and the Epic issue becomes an index (item 7). Whether delivered specs are kept as living documentation is not decided here.
- ADR-009 (refinement is Tech Lead work) — no conflict. This Epic delivers its items 1–7 and the `/verify-closure` consequence. Its "Effective when" clause also waits for #289, which ADR-012 answered; the session start for refinement is #319 in this Epic.
- ADR-010 (the board shows current state) — no conflict. This Epic implements it in full. The ADR leaves the exact fact behind each status, and how Epics created before ADR-008 are shown, to `docs/PROJECT-STATUS.md`; the decision "Epics without a merged spec get no new refinement" settles the behaviour, and the display is delegated.
- ADR-011 (decision documents approved by the PO's merge) — no conflict. This spec PR is a decision document.
- ADR-012 (how model sessions are started) — no conflict. Refinement sessions start by its mechanism, and its "Effective when" line names #319 under this Epic. Its rule of one session at a time also holds for refinement sessions.
- ADR-013 (dispatcher trigger) — no conflict. An external caller starts the dispatcher every five minutes; the scheduler runs inside that dispatcher run.
- ADR-014 (dispatcher building blocks) — no conflict. It binds the technical approach: a new rule that decides from GitHub facts what the dispatcher does is written in Python, and board writes go through the verified-write block. The blocks (#432, #433, #434) are delivered.
- ADR-015 (retire milestones) — conflict: this spec named a milestone and had a milestone decision. Resolved by the decision "No milestone", which replaces "Milestone — 2026-10-01". ADR-015 item 4 lets merged specs keep their milestone text; the PO chose to remove it here because this spec changes anyway.
- `docs/PROJECT-STATUS.md` — conflict in several sections, all resolved by rewriting them in this Epic: Fact vs Intent and the transition table (intent statuses authorize work); Recovery Protocol (rolls status back); Blocked Status Protocol → Resolution (status moved back by hand, and `/unblock` returns a story to a trigger status); "In refinement" and File Ownership Tagging (refinement done by the PO); Rolling Refinement ("refine story N+1 while implementing story N"), which ADR-009 item 6 replaces with the ready buffer. The decision-blocker rules, including the question, options and recommendation from #296, the WIP limit and the file-overlap rule are kept.
- `docs/REFINEMENT-PIPELINE.md` — conflict: the pipeline starts at `spec-kit → gh issue create`, the escalation triggers go to the Human Approver in the session, and big-bang refinement is allowed. Resolved by rewriting the document in this Epic: the pipeline starts at the spec merge, the triggers become decision blockers, and the big-bang exception is removed (see Decisions). Its section on the refinement completeness gate (#344) writes and compares board status and is rewritten with the commands. The buffer of 3–5, now repository variables, and the usage-feedback loop are kept.
- `docs/ADAPTERS.md` → Executor Routing — conflict: the `executor:` label is applied when a status changes. Resolved in this Epic: the label is set in refinement, which is delegated.
- `docs/DISPATCHER-CONFIG.md` and `docs/commands/project-status-sync.md` — they describe the poll reading board status and a status sync that only reports. Both are updated when the scheduler is implemented.
- `.claude/commands/refine*.md` and `scripts/refine-check` — conflict: refinement writes the board status with `scripts/set-project-status` (#318), and the completeness check compares it with a `PO status:` line. Resolved by the command rewrite in scope. The rest of the check, and the requirements mapping in `/refine-story` (#350), are kept.
- `docs/ROLES.md` → Tech Lead, and `specs/README.md` → Definition of Ready and Acceptance Criteria Levels — no conflict.
- `docs/MERGE-POLICY.md`, `docs/HEADLESS-PR-WORKFLOW.md`, `docs/WORKTREE-MODEL.md` and `docs/DELIVERY-BASELINE.md` — no conflict. The delivery baseline's states are already separate from board status.
- `AGENTS.md` → GitHub Operations — it describes board status writes by the commands as best-effort. Updated when the commands stop writing status.
- #160 spec, decisions "Trigger model", "Dispatch trigger mechanism", "Pause mechanism" and "Notification channel" — no conflict. They name #306 as the point where the trigger and what the poll reads change.
- #160 spec, Scope and E3 — the "ready for refinement" notification stays until #306 retires it. If #160 is still open at that point, its E3 names an event that no longer occurs, and #160 needs a scope-change spec PR.
- #160 spec, Out: "Replacing the manually invoked command contracts" — no conflict. This Epic changes what the commands write; they stay invocable by hand.
- Epic #64 decisions (WIP limit of two with no file overlap; only the PO resolves decision blockers) — no conflict.
- Epic #173 (rolling, just-in-time refinement as normative; Product Validator findings as workflow inputs) — no conflict. The big-bang exception that came with it is removed by a decision in this spec.
- #258 and #283 — both assume the board is a trigger, and #283 cites ADR-005, which was not adopted. Their bodies are input only; both are re-refined against ADR-010 and this spec.
- #257 and PR #299 (de-duplication of the "ready for refinement" notification, merged) — not affected until this Epic retires that notification.
- Spec #418, Out — it names #306 as the home of WSJF ordering (#400) and the allowance cost per issue (#399). Conflict, resolved by the decision "WSJF ordering and allowance cost per issue stay out". #418's spec is not changed by this PR.
- #319 and #356 — refined before this spec merged, as provisional. Their bodies are input only and are re-refined against this spec.
- ADR-009 item 6 (Feature-to-Story breakdown just in time against the ready buffer) — no conflict. The decision "Features are broken into stories just in time" states the rule that item asks for.
- `docs/commands/dispatcher-scheduler.md` (#473, delivered under Feature #460) — conflict: step 4 refines every unrefined Feature before implementation starts, with no limit. Resolved by the decision "Features are broken into stories just in time"; the scheduler rule and its document change with it. Its ready-buffer rule (step 6 only while ready is below the minimum and ready plus waiting is below the maximum) already counts refined stories that wait for a dependency, and is kept.
- Open issues under this Epic (#460, #461, #474–#479) — this scope change makes their refinement records stale, so the Tech Lead re-refines them against this spec (E7). The open PR for #474 is reviewed against the re-refined story.
- ADR-010 item 3 (one writer that rewrites the status on each run), checked 2026-11-15 for the event-driven board writes — no conflict. The writer stays the only one; it also runs between dispatcher runs.
- ADR-013 (an external scheduler starts the dispatcher every five minutes), checked 2026-11-15 — no conflict. A board write on an event runs only the writer and starts no session, so it is not a dispatcher run, and the five-minute trigger is unchanged.
- #160 spec, Out "Dispatch latency under five minutes" and decision "Dispatch trigger mechanism" (project-event webhook rejected), checked 2026-11-15 — no conflict. Both are about starting work. A board write on an event starts no work, and it uses PR and issue events, not project webhooks.
- #160 spec, decision "Pause mechanism" — no conflict; kept by the decision "Event-driven board writes follow the pause switch".
- Feature #461 → F3.3 ("every dispatcher run writes") and its decision "Where the writer runs" (#478, one write per dispatcher run) — conflict with the decision "The board is written on PR and issue events". Resolved by that decision; #461 is re-refined against this spec (E7). Its decision "Status writes follow the pause switch" is kept.
- `docs/PROJECT-STATUS.md` → One writer and `docs/DISPATCHER-CONFIG.md` → Board status — the only writer (checked 2026-11-15) — both say the dispatcher runs the writer once per run. Updated when the event-driven writes are implemented.
- #573 (Story under catch-all Feature #538) — its outcome and the PO's choice of option b (2026-11-15) are carried into Scope, E6 and Decisions after the PO confirmed them in this session. Its draft criteria are input only. Which Feature holds it is delegated.
- ADR-009 item 6 (Feature-to-Story breakdown just in time against the buffer of 3–5 in `docs/REFINEMENT-PIPELINE.md`), checked 2026-12-04 for the dependency exception — no conflict. The numbers live in `docs/REFINEMENT-PIPELINE.md`, and a dependency is refined above the limit only because a refined story waits for it, which is still just in time.
- ADR-010 item 4 (scheduling is deterministic, from hard dependencies and queue limits), checked 2026-12-04 — no conflict. The exception follows hard dependencies, a GitHub fact, and the scheduler stays a script with no model.
- ADR-015 item 2 and Scope → Out "Changing the values of the ready buffer (3–5)", checked 2026-12-04 — no conflict. `READY_BUFFER_MIN` and `READY_BUFFER_MAX` keep their values; only the rule changes.
- The entry above on `docs/commands/dispatcher-scheduler.md` (#473), which keeps the ready-buffer rule that counts refined stories waiting for a dependency, and that document's Steps (step 6) and Ready buffer, checked 2026-12-04 — conflict: every step-6 candidate is skipped with `buffer-full`, including an unrefined hard dependency of a waiting story. Resolved by the decision "A waiting story's unrefined dependency is refined even when the buffer is full"; waiting stories still count, and the scheduler rule and its document change with the exception.
- Feature #460 → F2.4 (story refinement only while ready plus refined-but-waiting stories stay below `READY_BUFFER_MAX`) and its decision on the ready buffer, checked 2026-12-04 — conflict with the same decision. Resolved by it; #460 is re-refined against this spec (E7).
- `docs/DISPATCHER-CONFIG.md` → WIP and queue limits (`READY_BUFFER_MAX`, "the most ready and waiting stories") and → Ready buffer, and `docs/REFINEMENT-PIPELINE.md` → Buffer Target ("Why not more than 5"), checked 2026-12-04 — they state the limit with no exception. Updated when the exception is implemented. The escalation row for a buffer at zero with no issue refinable without an unresolved dependency is kept.
- #703 (Bug under catch-all Feature #538, found under #306), checked 2026-12-04 — its outcome and the PO's choice of option b are carried into Scope, E4 and Decisions after the PO confirmed them in this session. Which Feature holds it is delegated.
- #704 and #508 (the scheduler reads every issue number on the `Hard depends on` line as a dependency, also context mentions), checked 2026-12-04 — no conflict, a risk: with the exception, a wrongly read dependency can start a refinement above `READY_BUFFER_MAX`. Their order against the exception is part of the delegated ordering.
- #699 (Story under catch-all Feature #538, found under #530), checked 2026-12-08 — its outcome, the PO's option A of 2026-11-29 and option a of 2026-12-04 are carried into Scope, E2 and Decisions after the PO confirmed them in this session. Its draft scope and open questions are input only. Which Feature holds it is delegated.
- Feature #460 → F2.11 and the `no-feature` note (#616; `docs/DISPATCHER-CONFIG.md` → Scheduler, "The `no-feature` note"), checked 2026-12-08 — no conflict, an overlap: the note comes after a scheduler run and covers only a missing `Feature group:`; the new comment comes when the issue is opened and also covers a missing `Parent epic:`. How the two relate is delegated. #460 is closed (2026-12-05), so where the criterion lives is part of the delegated slicing.
- `docs/commands/dispatcher-facts.md` (`no-parent`) and `docs/commands/dispatcher-scheduler.md` (`no-feature`), checked 2026-12-08 — no conflict. The scheduler's skip reasons are unchanged; the comment adds no scheduling rule.
- ADR-010 items 3 and 4 (one writer of board status; scheduling from facts), checked 2026-12-08 — no conflict. The comment writes no board status and starts no work.
- ADR-013 (an external scheduler starts the dispatcher every five minutes), checked 2026-12-08 — no conflict. A comment on an issue event starts no session, so it is not a dispatcher run.
- ADR-014 (dispatcher building blocks), checked 2026-12-08 — no conflict. It binds the technical approach: the rule that decides from GitHub facts whether to comment is written in Python, and the comment goes through the verified write and the own-account marker.
- ADR-016 and ADR-017 (the automation's own GitHub App; the board stays on `PROJECT_TOKEN`), checked 2026-12-08 — no conflict. The comment is an automation write like the `no-feature` note; which token writes it follows those ADRs.
- #160 spec, decision "Pause mechanism", checked 2026-12-08 — no conflict; kept by the decision "The comment follows the pause switch".
- Spec #530 → Checked Against (`facts.py` and `scheduler.py`: catch-all issues carry `Parent epic:` and `Feature group:`) and spec #504 → E1 and its decision on how a catch-all issue is filed (`Found under:` and `Origin:`), checked 2026-12-08 — no conflict. The comment adds no line and so never guesses an origin.
- This spec's decision "Eight Epic criteria, three of them checked by hand", checked 2026-12-08 — no conflict. The comment adds no hands-on check (decision "Evidence for the comment").
- Spec #530 → its retired E11, the decisions "The scheduler re-refines a story in flight after `/unblock` (E11) — 2026-12-09" and "The product criteria already here: finished in place, E11 moves to Epic #306 — 2026-12-13", and its Dependencies, checked 2026-12-20 — no conflict. This scope change is the one they wait for. The rule is carried over with one narrowing, the decision "An answer that `/implement` records itself needs no refinement".
- Spec #519 → E5 and Feature #878 (F4.1, F4.4; `/implement` continues after the PO answers its own decision blocker), checked 2026-12-20 — conflict with the rule as spec #530 worded it: the same story would be refined first. Resolved by the same decision. #878 keeps today's path for every answer it does not recognize, such as a waiver or an answer that changes scope, and those answers fall under this spec's rule.
- `docs/commands/dispatcher-scheduler.md` (step 2 "any Epic, Feature or story resumed after `/unblock`"; "Stories in implementation or in flight") and `src/headless_pr_workflow/dispatcher/scheduler.py` (`choose_next` skips a story in flight unless it is stale), checked 2026-12-20 — conflict between the two rules for a story in flight. Resolved by the decision "A story with an open PR is re-refined after `/unblock`"; the scheduler and its document change with it.
- `src/headless_pr_workflow/dispatcher/in_flight.py` (`resume_gate`) and `docs/DISPATCHER-REVIEW-LOOP.md` → Stale spec record, checked 2026-12-20 — conflict: spec #530 says "the gate stays", but the gate stops a fix round, conflict round, `/review` or `/merge` only for a stale spec record, not for a refinement older than `/unblock`. Resolved in this Epic: the stop is extended to this case, and the document with it.
- `.claude/commands/refine.md` → Resume after `/unblock`, checked 2026-12-20 — no conflict. It already says that an issue whose answer changes scope stays blocked until the spec PR merges, so a refinement that waits for that merge does not lift the stop.
- `.claude/commands/implement.md` → the waiver path, checked 2026-12-20 — no conflict. The steps after a waiver stay; they start after the re-refinement (decision "A waiver of a review finding is refined like any other answer").
- `src/headless_pr_workflow/dispatcher/facts.py` (`summary-before-unblock`), `status.py` and `docs/PROJECT-STATUS.md` → Not refined, checked 2026-12-20 — no conflict. This scope change adds no board rule; the story shows Not refined until it is re-refined. #878 changes the fact for the answers `/implement` records.
- The refine gates `open-decision-blocker` and `last-refinement-failed`, checked 2026-12-20 — no conflict. They still hold for a story in flight. The merge of the spec a refinement waits for already lifts the second one (#872, `waits_for_spec`), but `choose_next` then skips a story in flight. Resolved by the decision "A story in flight is refined again when the spec it waits for merges".
- ADR-006, ADR-007 and `docs/MERGE-POLICY.md`, checked 2026-12-20 — no conflict. No merge or approval gate is weakened; a merge waits for one more condition.
- ADR-009 items 4, 5 and 7, checked 2026-12-20 — no conflict. Refinement records the PO's answer, an answer that changes scope still goes into a spec PR, and this spec change makes the refined open issues under this Epic stale (#856).
- ADR-010 item 4 and ADR-014, checked 2026-12-20 — no conflict. The rule follows GitHub facts and is written in tested Python.
- This spec's decision "Eight Epic criteria, three of them checked by hand", checked 2026-12-20 — no conflict. The rule adds no criterion and no hands-on check.
- #824 and #876, checked 2026-12-20 — the PO's option a on #824 is carried into Scope, E3 and Decisions after the PO confirmed it in this session. Both bodies are input only.

## Delegated to the Tech Lead

- Slicing into Features and stories, and whether the issues already under this Epic (#258, #283, #319, #356, #438) are kept, rewritten or closed after re-refinement.
- Ordering within the Epic, including shared-file ordering.
- The technical approach for each scope item, including whether `scripts/dispatcher-poll.sh` and `scripts/project-status-sync.sh` are extended or replaced, within ADR-014.
- The board's status names and the fact behind each, including how Epics, Features and Epics without a merged spec are shown, within ADR-010.
- The scheduler's working rules other than the Epic priority label, the ready buffer of 3–5, the WIP limit of two and the just-in-time Feature breakdown: how priority is applied within an Epic, and tie-breaks.
- How the queue of stories waiting for refinement is shown on the board, within ADR-010.
- For the event-driven board writes: which PR and issue events start a write, how two writes are kept from leaving an older status, and whether #573 is kept, moved under a Feature of this Epic or rewritten.
- For the dependency exception: how the scheduler finds an unrefined hard dependency of a waiting story, in which step it refines it, how it works with the Epic-first and Feature-first rules (including a dependency whose Feature is not refined yet), and whether #703 is kept, moved under a Feature of this Epic or rewritten. Bound by the decision "The mechanics of the dependency exception are delegated".
- For the comment on an issue the scheduler cannot place: which issue events start the check (opened, and whether also edited), whether an issue gets one comment or an updated one, what happens to an issue opened with no type label, the exact text and the fix it names, how it relates to the `no-feature` note of #616, and whether #699 is kept, moved under a Feature of this Epic or rewritten. Bound by the decisions "The comment only reports", "The comment comes within two minutes" and "The comment follows the pause switch".
- For the re-refinement after `/unblock` of a story in flight: how the scheduler reads the `/unblock` time, how it reads spec #519's exception from one shared source, where the stop before a fix round, conflict round, `/review` or `/merge` is placed, the wording of the documents, the stories of Feature #876 and its new criterion prefix under this Epic, and whether #824 is kept, moved under #876 or rewritten. Bound by the decision "A story with an open PR is re-refined after `/unblock`", the decisions of 2026-12-20 and the pre-mortem: the exception has one shared source.
- How a spec merge and a scope change are detected, and how "affected" Features and stories are determined for re-refinement.
- The form of the refinement record, where the spec commit is recorded, and how a criterion names its parent.
- The form of the Epic issue as index.
- What becomes of the refinement lenses, which today put questions to the PO.
- The form of the step-by-step instructions `/verify-closure` gives the PO.
- Executor and model choice per issue and per refinement session.

Not delegated: if a status cannot be derived from GitHub facts without stored state (the "Revisit" case in ADR-010), or if the ADR-012 mechanism cannot start refinement sessions, that is a decision blocker for the PO.

## Dependencies

- ADR-012, from spike #289 in Epic #160 (closed): how sessions are started. Its refinement part, #319, is in this Epic. The implementation sessions it builds on are delivered.
- Epic #160: the decision-blocker protocol, `/unblock` resume, the Slack notifications, the usage limit, the reserve and the pause switch. #160 does not depend on #306.
- The `/spec` command (#302 under Epic #173) — delivered.
- Feature #876 and bug #824 move from Epic #530 to this Epic when this scope change merges. Spec #530 already released them (2026-12-13), so it needs no change.
- Epic #519, Feature #878 (`/implement` records the PO's answer to its own blocker) — soft. Until it is delivered, those answers are refined first like any other.
- The integration check needs a traceable spec-to-ready timeline. An existing Epic can supply it under the evidence rules above.
- External: the GitHub Projects v2 API and a token that can write the board (`PROJECT_TOKEN`).

## Pre-mortem

Scope change of 2026-12-20 (re-refinement after `/unblock` of a story in flight). Assume it failed. Earlier parts of this spec merged before this section existed.

- **Risk:** The scheduler and spec #519's exception (E5, #878) read the PO's answer differently, so a story is refined needlessly or gets stuck.
  **Mitigation:** Both read one shared rule, with tests that send the same comments through both.
- **Risk:** The new stop holds back reviews and merges it should not.
  **Mitigation:** Tests show that a story with no answered decision blocker, or one refined after the PO's answer, goes on as today.
- **Risk:** The PO's answer needs a spec change in another Epic, and the story waits after that spec merges.
  **Mitigation:** The decision "A story in flight is refined again when the spec it waits for merges", with a test under E3.
- **Risk:** This Epic closes later, because it now also waits for #876 and #824, and the proof Epic comes after them.
  **Mitigation:** Accepted. Both are small, and the rule belongs to this Epic's scheduler.

Scope change of 2026-12-29 (separate outcomes and historical evidence).

- **Risk:** An older run exercised a different scheduler or board writer.
  **Mitigation:** Check the deployed revision and later changes before relying on the run. Identify missing observations early by tracing E1 and E9 together. If the chain cannot be reconstructed, collect a real run.
- **Risk:** A retained id appears covered by a Feature that delivered a different part of the old criterion.
  **Mitigation:** Review the five Features against the trace table, including the retained ids. Update the Epic coverage table and relevant parent references during re-refinement, then run `scripts/criteria-check` before closure. Keep historical evidence tied to its original revision.

Scope change of 2026-12-29 (E9, first ready story).

- **Risk:** A story starts implementation before anyone captures the Ready card, so a later board snapshot misses the transition.
  **Mitigation:** Trace the first story through its Feature as soon as the chain runs. Retain the timestamped readiness decision or equivalent issue history. An open PR alone cannot prove when the story became ready.

Lessons read: `docs/lessons/run-the-real-chain-early.md` (2026-12-29). None matched on 2026-12-20.

## Open Questions

None.
