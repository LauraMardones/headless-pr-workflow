# Epic #504: Slask: work found outside an Epic's scope

**Epic issue:** #504
**Milestone:** M6 Autonomous Execution

## Goal

Work that an implementation or review session finds outside its Epic's scope gets one place to land: the catch-all ("slask") Feature under the standing slask Epic. Before each Feature breakdown, the Tech Lead sorts what has landed there. A finding that fits an existing Feature criterion moves to that Feature. Maintenance that the slask spec allows is refined where it is. A finding that needs a new criterion reaches the PO as a decision blocker. What fits nowhere is listed to the PO when the Epic it came from closes, and the PO chooses a new spec or closing it.

Today each out-of-scope finding becomes a follow-up issue under its own Epic with no Feature, or under no Epic at all. The scheduler skips both (`no-feature`, `no-parent`). An open follow-up under an Epic also keeps `/verify-closure` from closing that Epic. So findings are either lost or block closure. Spec #306 left this to a separate Epic (2026-11-07), and the just-in-time Feature breakdown it waited for (#489) is now delivered.

## Scope

In:

- `/implement`, `/review` and `/refine` create a slask issue, or link an existing one, for work found outside their scope, with the lines and labels decided below.
- `/review` stops holding a PR for a finding in code the PR did not change. Other out-of-scope findings still wait for the PO's waiver.
- Before each Feature breakdown the Tech Lead sorts the slask: a finding that fits an existing Feature criterion moves there. Allowed maintenance is refined where it is. A bug that breaks a criterion of a closed Epic's spec is refined without the PO. Anything else becomes a decision blocker.
- `/verify-closure` lists to the PO the slask issues found under the Epic it closes. The PO chooses a new spec or closing each one.
- The scheduler no longer skips slask issues as `no-feature` or `no-parent`.

Out:

- The standing slask Epic, its spec and the list of allowed maintenance (own `/spec` session).
- Sorting follow-ups that existed before the mechanism.
- #399 and #400.
- Changing how the scheduler orders work.

## Acceptance Criteria

- **E1:** Work found outside a session's scope lands as a slask issue carrying `Found under:` and `Origin:`, and the type the finding needs: `type:bug` for a defect, `type:task` for technical work that needs no user story (for example tests, documentation or dependency updates), otherwise `type:story`. A PR is not held for a finding in code the PR did not change.
  - **Verified by:** Cite a merged PR, its review finding in unchanged code, the linked catch-all issue and the absence of a waiver for that finding. If no such PR can be documented, cite passing deterministic tests on the verified main commit that exercise the review path with a simulated GitHub thread. They must show that the unchanged-code finding is linked to a catch-all issue, that this finding alone requires no waiver and does not hold the PR, and that a remaining blocker still prevents merge. Also cite a real catch-all task with its `Found under:` and `Origin:` lines and passing tests of `hpw catch-all-issue create` showing the labels and provenance for bug, task and story, including the default type.
- **E2:** Before each Feature breakdown, every slask issue is sorted. One that fits a Feature criterion is moved to that Feature. Allowed maintenance, and a bug that breaks a criterion of a closed Epic's spec, are refined without the PO. Anything else reaches the PO as a decision blocker.
  - **Verified by:** Cite a passing scheduler test showing that unsorted work takes precedence over Feature breakdown. Give one evidence row for each outcome. Show the destination Feature and criterion for a move, the allowed maintenance class for refinement in place, the closed Epic and its violated criterion for a regression, and the decision blocker for work requiring a new decision. Use linked GitHub records where available. For a missing outcome, cite a passing deterministic scenario on the verified main commit with its inputs and observed result. Show that only the decision case requires PO action. Include a negative case where a proposed change goes beyond the closed Epic's approved behavior and requires a decision.
- **E3:** An out-of-scope finding no longer stops its Epic from closing, and nothing found is lost: when an Epic closes, the PO gets a list of the open slask issues found under it and chooses a new spec or closing each one.
  - **Verified by:** Cite at least one Epic closed after the mechanism was introduced with at least one catch-all issue found under it still open at closure. Link the technical summary, the closure evidence and the listed issues. Verify that the list matches the open catch-all issues at that time, includes their origins and offers both PO choices. An earlier Epic with an empty list neither proves nor disqualifies this case.

## Decisions

### Two Epics: the mechanism and the standing slask Epic — 2026-11-08

**Chosen:** This Epic delivers the mechanism and closes as usual. The standing slask Epic is a separate Epic with its own spec, written in its own `/spec` session. It holds the slask Feature, lists the maintenance the Tech Lead may refine without asking the PO, and never closes.
**Rejected:** One Epic that is both the mechanism and the container — the mechanism would never be verified at an Epic closure, and this spec would need an exception from the Definition of Ready.

### The session that finds the work creates the slask issue — 2026-11-08

**Chosen:** `/implement`, `/review` and `/refine` create the issue when they find work outside the scope of what they work on, or link an existing open issue that covers it. The PO may add one by hand. The issue carries `Parent epic:` (the slask Epic), `Feature group:` (the slask Feature), `Found under: #<epic>` (the Epic where the work was found), `Origin:` (a link to the finding) and the label `type:bug` for a defect, otherwise `type:story`. It has no `prio:` label, no `executor:` label and no `PO status:` line; refinement sets what it needs.
**Rejected:** Keep the follow-up under the Epic where it was found — the scheduler skips it (`no-feature`) and it keeps that Epic from closing. Derive the Epic of origin from the `Origin:` link through the PR and the story — a chain of reads that breaks when one link is missing; a line in the issue is a fact that can be read directly.

### Only a finding in code the PR did not change passes without a PO waiver — 2026-11-08

**Chosen:** An out-of-scope finding about behaviour the PR did not add or change goes to the slask and no longer holds the PR. An edge case outside the story's criteria, and an Epic or Feature requirement the story did not take on, still wait for the PO's waiver, as today.
**Rejected:** Every finding waits for the waiver, as today — the PO decides on defects that are not the story's. No finding waits — the PO would no longer see gaps in the story's own delivery before it merges.

### The allowed maintenance is listed in the standing slask Epic's spec — 2026-11-08

**Chosen:** The kinds of maintenance the Tech Lead may refine without asking the PO, and where the line goes, are decided in the standing slask Epic's spec. A finding that is no such maintenance and fits no existing Feature criterion goes to the PO as this spec describes.
**Rejected:** List the maintenance in this spec — the list belongs with the Epic that holds the work, and the PO changes it there with a scope-change spec PR.

### A bug that breaks a criterion of a closed Epic is fixed without the PO — 2026-11-08

**Chosen:** A bug in delivered work whose Epic is closed is refined in the slask without asking the PO when it breaks an acceptance criterion of that Epic's merged spec: the fix restores behaviour the PO already approved. A bug that needs new behaviour reaches the PO at once as a decision blocker, because no closure of its Epic will list it.
**Rejected:** Every such bug goes to the PO — the PO would approve again what the spec already says. Reopen the closed Epic — it undoes a closure the PO confirmed.

### Only new findings; existing follow-ups are not sorted — 2026-11-08

**Chosen:** The mechanism handles findings made after it is in place. Follow-up issues that already exist without a Feature or an Epic are not sorted or listed by this Epic; the PO places them by hand, as today. On 2026-11-08 the PO placed #507 under #160, #508 under #306, kept #367 and #369 under #418, and left #399 and #400 for a later Epic of their own.
**Rejected:** A one-time sort of every open follow-up without a Feature or an Epic when the mechanism is delivered — it adds a criterion for a handful of issues the PO can place in one sitting.

### Automation resolves the thread of a finding in code the PR did not change — 2026-11-09

**Chosen:** When a review finding is classified as Out of scope because it is in code the PR did not add or change, and its slask issue is created or linked in the thread, automation resolves that thread. This is a second resolution path in `docs/MERGE-POLICY.md`, next to the superseded Codex thread. Every other thread, and every other merge gate, is unchanged.
**Rejected:** The PO resolves the thread by hand — merge would still wait for the PO, which undoes the decision that such a finding no longer holds the PR. Open no thread for such a finding — Codex opens its own threads, so a Codex finding would still block merge.

### Catch-all issues may also be `type:task` — 2026-12-08

**Chosen:** This replaces the label rule of "The session that finds the work creates the slask issue" (2026-11-08); the rest of that entry stands. The session that finds the work chooses the type: `type:bug` for a defect, `type:task` for technical work that needs no user story (for example tests, documentation or dependency updates), otherwise `type:story`. When the choice is unclear, the type is `type:story`, as before. `hpw catch-all-issue create` accepts `--kind task`. Reason: technical catch-all work was refined with `/refine-story` and had to get a User Story and Business Value, and the helper refused a session that needed a task.
**Rejected:** The same three types with `type:task` when unclear — it changes the type sessions use today when they are unsure. `type:task` replaces `type:story` (only bug or task) — a finding that changes what a command's user sees still needs the story format. A decision with no change to E1 — `/verify-closure` would not check the type.

### E1 — Evidence for review findings and task creation — 2026-12-31

**Chosen:** Prefer a merged PR with a linked finding in unchanged code. When that record is unavailable, exercise the review path with a simulated thread and a separate blocker. Pair a real catch-all task with tests of the creation command for all three types and the default. This changes the evidence required for E1. The waiver and thread rules of 2026-11-08 and 2026-11-09 still apply.
**Rejected:** Require a historical example of every step. A task records its origin and type but may leave no record of the command that created it.

### E2 — Evidence for each sorting outcome — 2026-12-31

**Chosen:** Check scheduling order and account for all four outcomes. Use GitHub records where available and deterministic scenarios for missing cases. Distinguish a regression against an approved criterion from a request for new behaviour.
**Rejected:** Wait for a live example of every outcome. The timing of a regression in a closed Epic is outside the team's control.

### E3 — Evidence from an Epic with open findings — 2026-12-31

**Chosen:** Use a real Epic closure with open catch-all findings after the mechanism was introduced. Compare the list with the issue history at closure.
**Rejected:** Require the first Epic to have an open finding. [The first closure](https://github.com/LauraMardones/headless-pr-workflow/issues/735#issuecomment-8127742904) had an empty list and could not demonstrate this behaviour.

## Checked Against

- ADR-008 item 5 (scope changes only by spec PR) — no conflict. A slask finding that needs a new criterion reaches the PO as a decision blocker; the new criterion enters a spec only through a spec PR, never through the answer on the blocker.
- ADR-009 (refinement makes no product decision) — no conflict. Sorting moves a finding only to an existing criterion, and refines without the PO only maintenance the PO listed in the standing slask Epic's spec or a bug against a criterion the PO already approved.
- ADR-010 (status from facts; the scheduler skips `no-parent` and `no-feature`) — no conflict. A slask issue carries `Parent epic:` and `Feature group:`, so it is scheduled like any other issue, and it has no `PO status:` line.
- ADR-011 (decision documents approved by the PO's merge) — no conflict. This spec and the standing slask Epic's spec are both spec PRs the PO merges.
- ADR-006 (Codex findings are inline threads, so the unresolved-thread gate blocks on them) — no conflict. The gate is unchanged; only the resolution of one kind of thread is added (decision of 2026-11-09).
- `docs/MERGE-POLICY.md` → Out of scope findings and Path 1 (only the PO waives; automation resolves only a superseded Codex thread) — conflict. Resolved by the decisions of 2026-11-08 and 2026-11-09: a finding in code the PR did not change needs no waiver, and automation resolves its thread. The delivering stories update `docs/MERGE-POLICY.md`, `.claude/commands/review.md` and `.claude/commands/implement.md`.
- `.claude/commands/implement.md` (a follow-up issue gets `PO status: Backlog` and no parent) — conflict. Replaced by the decision of 2026-11-08 on the slask issue's lines and labels.
- `.claude/commands/verify-closure.md` (an open child blocks closure) — no conflict. A slask issue is a child of the standing slask Epic, not of the Epic it was found under, so it does not block that Epic; the closure check only lists it.
- Spec #306 (2026-11-07: catch-all work is a separate Epic) — no conflict; this is that Epic.
- Specs #306 and #418 on #399 and #400 — inconsistent with each other: #418 places them in #306, while #306 leaves them for a later Epic. Outside this Epic; on 2026-11-08 the PO left them for a later Epic of their own.
- `src/headless_pr_workflow/catch_all_issue.py` (`KINDS = ("story", "bug")`; `link` reports every issue that is not `type:bug` as a story) — conflict. Resolved by the decision of 2026-12-08; the delivering work changes the helper.
- `.claude/commands/implement.md`, `review.md`, `refine-story.md`, `refine-task.md` and `refine-bug.md` (`--kind bug` for a defect, otherwise the default story) — conflict. Resolved by the decision of 2026-12-08.
- Spec #530 → Decisions, allowed maintenance M1–M10 — no conflict. The type does not decide whether a finding is allowed maintenance. M9 forbids a catch-all session to change a spec, so this change is a spec PR (ADR-008 item 5).
- ADR-010 and `docs/DISPATCHER-CONFIG.md` (`type:story`, `type:task` and `type:bug` are executable) — no conflict. A `type:task` catch-all issue is scheduled like a story.
- Evidence change of 2026-12-31 — no conflict with ADR-008 through ADR-011 or the Epic issue's refinement decisions. The PO approves the evidence change by merging this spec PR. The review gates in `docs/MERGE-POLICY.md`, the sorting order in `docs/DISPATCHER-CONFIG.md` and the evidence checks in `.claude/commands/verify-closure.md` still apply. Report E2's four outcomes together in the evidence for its single criterion.

## Delegated to the Tech Lead

- Slicing into Features and stories, and their order.
- Which job resolves a thread (`/review`, the Codex bookkeeping job, or both), and how it proves the finding's slask issue exists.
- How the sort step marks each slask issue's outcome, and where it runs in the scheduler.
- How `/verify-closure` reads `Found under:` and shows the list.
- Which Feature carries the `type:task` change, now that F1 #513 is closed, and how `hpw catch-all-issue link` reports a task.

## Dependencies

- The standing slask Epic, with its spec merged, before E1–E3 can be proven. Its spec is written in its own `/spec` session.
- #489 (Feature breakdown only when the ready buffer needs refilling): delivered.

## Pre-mortem

- **Risk:** A simulated review passes even though a real blocker would be ignored.
  **Mitigation:** Exercise the review path with a linked finding and show that a separate blocker still prevents merge. Keep the real task and Epic closure as checks against GitHub.
- **Risk:** A successful move hides a missing test for a regression in a closed Epic.
  **Mitigation:** Account for each sorting outcome separately. Compare the regression with a request for new behaviour that needs a decision.
- **Risk:** A later move or closure changes which findings appear open today.
  **Mitigation:** Compare the technical summary and closure evidence with the issue histories at the time of closure.

Lessons read: `docs/lessons/run-the-real-chain-early.md`

## Open Questions

None.
