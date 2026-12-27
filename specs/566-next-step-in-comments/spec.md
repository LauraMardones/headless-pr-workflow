# Epic #566: Every comment that needs the PO names the next command

**Epic issue:** #566
**Milestone:** M6 Autonomous Execution

## Goal

When the automatic flow stops and the PO must act by hand, the GitHub comment that says so names the PO's next step: the exact command with its issue or PR number, where to run it, and what happens afterwards. Today many such comments say what is wrong but not what to do. On #545 the Session Summary said "Needs PO decision" after the PO had decided, and the next step (a spec change) was not named. On #535 a blocker said "fixed by hand" without a command. The PO then asks an agent to read the issue, which happens very often. After this Epic, the PO acts on the comment alone.

Some notifications concern no issue or PR, for example the Slack message "Dispatcher trigger stopped". Their next step has no number to name, and the PO runs it in a terminal. On 2026-12-10 the PO decided on #591 that such a next step names its command without a number.

After the three Features closed on 2026-12-15, one gap was left (#1063). All four Session Summaries that `/catch-all-sort` had posted by 2026-12-27 for a PO decision lack a complete next step. The test suite did not catch it, because it checks one example per comment kind and not each command file that writes the kind. On 2026-12-27 the PO decided on #1063 that the fix belongs to this Epic.

## Scope

In:

- Every comment that asks the PO to act: `## Blocked Declaration` of all five types, whoever posts it (dispatcher, a session, the review bookkeeping job).
- The `Next action:` line of a `## Session Summary` when the next step is the PO's. This includes the Session Summary of `/catch-all-sort` when the sort ends in a decision.
- Every Slack notification that asks the PO to act, for example `po_blocker`, `decision_blocker` and the closure requests.
- The `/verify-closure` comment that asks the PO to confirm.
- Each of these names three things: the command with its number, where to run it, and what happens afterwards.
- A decision blocker names the next step for each option.
- A notification that concerns no issue or PR names its command without a number. A terminal is a place to run a command.

Out:

- When the flow stops, which blocker types exist, and the merge and review gates.
- The flow acting on the PO's behalf. The comment tells the PO what to do; it does not do it.
- A standing issue that gives a number to notifications that concern no issue or PR.
- GitHub settings as a place to run a command. A settings fix follows the command as a link to its documentation.

## Acceptance Criteria

- **E1:** Every kind of comment in Scope names the PO's command with its issue or PR number, where to run it (Claude Code, Codex, a reply on GitHub, or a terminal), and what happens afterwards. A notification that concerns no issue or PR names its command without a number.
  - **Verified by:** a list of every such comment kind with one real or test example of each, and a test per kind that fails when one of the three parts is missing. The list marks the kinds that concern no issue or PR. The example for `dispatch_trigger_stopped` names the trigger check command, a terminal, and what happens afterwards. The example for a `/catch-all-sort` Session Summary that ends in a decision names the reply on the issue, a reply on GitHub, and what happens afterwards. The first real `/catch-all-sort` Session Summary that ends in a decision after the fix merges has all three parts; if none exists at closure, the test example counts.
- **E2:** A decision blocker names the next step for each of its options.
  - **Verified by:** the #545 case: option a) names `/spec 418` and where to run it.
- **E3:** When the PO has answered and the next step is still the PO's, the next Session Summary names that step instead of "Needs PO decision".
  - **Verified by:** the #545 case replayed: after `Decision a` and `/unblock`, the summary names `/spec 418`.
- **E4:** A new comment kind that asks the PO to act, or a new command file or script that writes an existing kind, cannot be added without the three parts. A kind that concerns an issue or PR cannot leave out its number.
  - **Verified by:** a check in the test suite that fails on a new kind that lacks a part, and on a kind that concerns an issue or PR whose next step has no number. The check also fails when any one listed producer of a kind (a command file or script that writes it) lacks a part, not only when the kind's example does.
- **E5:** The PO handles manual stops from the comment alone, without asking an agent to read the issue.
  - **Verified by:** the PO's own check of the first 3 manual stops after the last Feature merges.

## Decisions

### Which comments are in scope — 2026-11-15

**Chosen:** Every comment and notification that asks the PO to act. Refinement orders the work, with blockers and `Next action:` first.
**Rejected:** Only blockers and `Next action:`, with Slack and other comments later — the PO meets the problem very often, in every kind of comment.

### What a next step names — 2026-11-15

**Chosen:** Three parts: the command with its issue or PR number, where to run it, and what happens afterwards.
**Rejected:** More parts — the PO judged the three enough.

### Decision blockers — 2026-11-15

**Chosen:** Each option names its own next step.
**Rejected:** One `Resume instruction` for the whole blocker, as today — it does not say what follows each answer (#545).

### How E5 is measured — 2026-11-15

**Chosen:** The first 3 manual stops after the last Feature merges.
**Rejected:** 5 or 10 stops; no usage criterion at all.

### Milestone — 2026-11-15

**Chosen:** M6 Autonomous Execution. A new milestone split is a separate decision in #569.
**Rejected:** Decide the milestone split in this spec — it affects many Epics outside this one.

### A next step without a number — 2026-12-10

**Chosen:** A notification that concerns no issue or PR names its command without a number, where to run it, and what happens afterwards. The PO chose this with `Decision A` on #591 on 2026-12-10 and confirmed it in this session. It changes E1. The decision "What a next step names" (2026-11-15) still holds: a next step has three parts.
**Rejected:** Post such a stop as a comment on one standing issue and name that issue (option b on #591) — it adds a comment and dispatcher state for no gain. Remove these notifications from scope (option c on #591) — the PO would still get no next step for a stopped trigger.

### Which kinds may leave out the number — 2026-12-10

**Chosen:** Every kind in Scope that concerns no issue or PR, by that rule. The Tech Lead lists them in the inventory, starting with `dispatch_trigger_stopped`. `dispatcher_error` and `red_flow_health` are listed only when the flow waits for the PO on them.
**Rejected:** Only `dispatch_trigger_stopped`, with a new spec change for each further kind — the rule already says which kinds qualify.

### A terminal is a place to run a command — 2026-12-10

**Chosen:** E1 allows four places: Claude Code, Codex, a reply on GitHub, or a terminal. A fix that is not a command, such as a token change in GitHub settings, follows the command as a link to its documentation.
**Rejected:** Also GitHub repository settings as a place — a settings change is not a command. Keep only the three places — the trigger check would then have to be wrapped in a session command.

### The check guards the number — 2026-12-10

**Chosen:** The E4 check fails when a kind that concerns an issue or PR writes a next step without a number. The inventory marks the kinds that concern no issue or PR.
**Rejected:** No guard, so that review must catch a dropped number — a kind could then lose its number without a failing test.

### The `/catch-all-sort` Session Summary — 2026-12-27

**Chosen:** The fix of #1063 belongs to this Epic. The PO chose this with `Decision A` on #1063 on 2026-12-27. The summary's `Next action:` line names the three parts when the sort ends in a decision.
**Rejected:** A new Epic (option b on #1063) — this Epic's Scope and E1 already cover the line. Close #1063 as not planned (option c on #1063) — the closure check of this Epic would be left to find the gap.

### The check covers every producer — 2026-12-27

**Chosen:** E4 also covers a new command file or script that writes an existing kind, and the check fails when any one listed producer lacks a part. This extends "The check guards the number" (2026-12-10), which still holds.
**Rejected:** Fix the sort summary and test only that command file — the next new command file could slip through the same way.

### E5 counts from the new Feature — 2026-12-27

**Chosen:** E5 stays as written. The last Feature is now the one this change adds, so the first 3 manual stops after it merges count. "How E5 is measured" (2026-11-15) still holds.
**Rejected:** Count the first 3 stops after #591 closed on 2026-12-15 — the Epic could close sooner, but the PO's check would leave out the fixed sort summary.

### One real sort summary is checked at closure — 2026-12-27

**Chosen:** E1 also checks the first real `/catch-all-sort` Session Summary that ends in a decision after the fix merges. If none exists at closure, the test example counts.
**Rejected:** Rely on the tests and on E5 — the tests read the command file, not the posted comment, and the 3 stops of E5 may not include a sort summary.

## Checked Against

- ADR-010 — no conflict. Commands record facts in comments; the next step is text for the PO. No script reads `Next action:` to set a status (only `hpw` prints it).
- ADR-008, ADR-009, ADR-011 — no conflict.
- `docs/PROJECT-STATUS.md` → Declaration format — conflict: `Resume instruction` is "n/a" for four of the five types. Resolved: this Epic changes the format, and the Feature that does so updates the document.
- `docs/TAKEOVER-RULES.md` — no conflict. It is the source for the next step when the PO takes over a merge.
- `AGENTS.md` → Codex Review Requests — constraint: a next step never writes the Codex review trigger phrase in a comment. It names the command that posts it.
- Epic #519 and Epic #272 — no conflict in scope. #519 changes the same dispatcher scripts (see Dependencies).
- #591 → Decisions — the PO's `Decision A` on 2026-12-10 chooses a change of E1 through this spec. This change carries out that decision.
- ADR-009 item 5 — an answer that changes scope goes through a spec PR. This change is that PR. No conflict.
- `docs/NEXT-STEP-KINDS.md` → Next-step text — conflict: the shared source writes every next step with a number, and its places do not include a terminal. Resolved: the Feature that adds the number-less form and the terminal place updates the document and the E4 check.
- `docs/DISPATCHER-CONFIG.md` → Dispatcher trigger — `dispatch_trigger_stopped` is queued with issue `0` and posts no issue comment. Its next step names the manual check command, and the setup and token docs follow it as a link. No conflict.
- #1063 → Blocked Declaration and the PO's `Decision A` on 2026-12-27 — this change carries out that decision. No conflict.
- `docs/NEXT-STEP-KINDS.md` and its check — conflict: the check reads one example per kind, and `refine-decision-summary` lists seven command files with one example. Resolved: the Feature that extends the check updates the document.
- `.claude/commands/catch-all-sort.md` → Session Summary — conflict: the template shows only `<next step>` for the line and does not say how to make it. Resolved: the same Feature changes the command file.
- Epic #530 — owns the sort and its outcomes. This change touches only the text of the sort's `Next action:` line. No conflict.
- The 533 workflow comments (Session Summaries, blockers and closure requests) posted from 2026-12-15 to 2026-12-27 — `/catch-all-sort` is the only producer found that leaves out a part of the PO's next step.

## Delegated to the Tech Lead

- Slicing into Features and Stories, and their order.
- The list of comment kinds in scope, by this rule: a comment is in scope when the flow waits for the PO.
- Field names and exact wording, for example a new field or a changed `Resume instruction`.
- The technical approach, for example one shared source for next-step text, and how E4's check finds new comment kinds.
- Which kinds concern no issue or PR, by the rule under Decisions, and how the inventory marks them.
- The wording of the number-less form and of the terminal place in the shared source, and which documentation link follows a settings fix.
- How the check tests each listed producer, and how a command file shows its next step so the check can read it.

## Dependencies

- Hard: none.
- Soft: Epic #519 changes the same dispatcher scripts. The scheduler's file-overlap rule keeps the two from colliding.

## Pre-mortem

For the scope change of 2026-12-27. Assume the Epic failed.

- **Risk:** The tests read the command file, but a session writes the real comment. The session uses its own wording while all tests pass.
  **Mitigation:** E1 checks the first real sort summary after the fix merges (Decisions, 2026-12-27).
- **Risk:** The wider check stops unrelated pull requests with unclear errors.
  **Mitigation:** The check's error names the file and the missing part.
- **Risk:** #1063 gets stuck, because the Feature it belongs to does not exist yet.
  **Mitigation:** `/refine 566` runs first and creates the Feature. The scheduler holds #1063 until then.

Lessons read: none matched

## Open Questions

None.
