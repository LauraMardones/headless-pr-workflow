# Epic #530: Standing catch-all: maintenance and out-of-scope findings

**Epic issue:** #530
**Milestone:** None (standing Epic, never closes)

## Goal

The PO needs reproducible evidence for spec #504 E2. Today a recorded M1 entry shows what the Tech Lead chose. It cannot show whether the sort would also admit new behaviour. The same M1 decision used in production must be observable offline before #1168 can supply that evidence.

Reduce interruptions for the PO while keeping new scope under the PO's control. From 24 to 31 December 2026 the PO counted 25 stops. Of 16 decision stops, 15 asked where a finding belonged. The PO answered ten decision stops and followed the recommendation nine times. Agreement in past cases gives no authority to decide new scope.

Work found outside an Epic's scope needs a home that outlives every Epic. Epic #504 delivers the mechanism that files such work as catch-all issues; this Epic is where they land. It holds the catch-all Feature, lists the maintenance the Tech Lead refines there without asking the PO, and never closes. Until it exists, #504's F1 (#513) and F2 (#514) cannot start: every catch-all issue needs this Epic's and its catch-all Feature's numbers, and the sort needs the maintenance list. For the PO, technical debt that is maintenance is paid as it is found, ahead of other Epic work, and only a finding that needs a new criterion reaches the PO.

Spec #504 calls the catch-all "slask"; the two words name the same thing.

The scope change of 2026-12-05 answers four catch-all findings that waited for this spec. Lines in the dispatcher's and board-status's run log become allowed maintenance (M11; #641, #717). A refinement names a PO merge before the PR exists (#484). An open PR keeps its board status after a scope change makes its refinement stale (#698).

A second scope change of 2026-12-05 answers two more. When a dispatcher draft stops, the PO is told to reply `/unblock` and let the dispatcher continue it, not to start a manual `/implement` that leaves a head the dispatcher cannot merge (#724). The dispatcher workflow sets one commit identity before any session starts, so no session spends turns on it (#732).

Since 2026-12-31, the Tech Lead can place a finding under #538 when a merged spec already determines the entire outcome. The issue shows the evidence so the PO can inspect the choice later.

The scope change of 2026-12-09 answers two decision blockers about what happens after the PO's `/unblock`. The blocker that a failed or stopped dispatcher `/implement` session posts on a draft PR tells the PO to reply `/unblock`, not to run a manual `/implement` (#793, E9 widened). A story with an open PR whose refinement is older than the PO's `/unblock` is re-refined by the scheduler, so it never waits without a blocker (#824, E11).

The scope change of 2026-12-13 makes this Epic a container again, as it was always meant to be. It holds the catch-all Feature, the closure exception, the maintenance list M1–M11 and the catch-all sort rules, and nothing else. Since 2026-11-21, PO answers to catch-all decision blockers have become product criteria of this Epic (E4–E11). Their Features are never checked at the closure of the Epic that owns their area. From now on, a fixed list in code names the Epic criteria this spec may have, and a test fails a spec PR that adds another one. An answer that changes scope goes into the spec of the Epic it belongs to, or into a new Epic's spec.

The scheduler still sorts each new issue first. The PO receives routine placement questions together each week and urgent questions immediately. The dispatcher shows how long each finding has waited.

## Scope

In:

- One executable comparison for the M1 boundary in the catch-all sort. After checking for a move, the Tech Lead supplies the applicable criterion of a closed Epic’s merged spec, the conditions it covers, what it requires, what happened and everything requested. The sort compares those facts under the existing maintenance rules. It must use the result wherever the command makes this M1 decision.

- The catch-all Feature: the one Feature under this Epic where catch-all issues land, with the lines and labels decided in spec #504 (2026-11-08). Its number and this Epic's number are constants in `src/headless_pr_workflow/catch_all.py`.
- The allowed-maintenance list: which kinds of catch-all finding the Tech Lead may refine without the PO, and where the line goes.
- The standing exception: the dispatcher's closure notifications and `/verify-closure` never act on this Epic or its catch-all Feature, read from the constants in `src/headless_pr_workflow/catch_all.py`. A second Feature under this Epic delivers it and closes as usual.
- This Epic's priority (P1) and that it has no milestone.
- The account of the automation (scope change, 2026-11-21, narrowed 2026-11-27): the dispatcher, board-status and the sessions the dispatcher starts run under their own GitHub App for everything except the Projects v2 board, so they spend fewer of the 5000 API calls per hour that `PROJECT_TOKEN` shares with the PO's sessions (issue #626). Every read and write of the board stays on `PROJECT_TOKEN`.
- The closure rule for work refined before criterion ids (scope change, 2026-11-28, issue #615; skip rule changed 2026-12-04, issue #759): `scripts/criteria-check` skips a closed issue that was created before 2026-11-07 and carries no criterion ids in the form the check reads (no `Criterion prefix:` line on a Feature, no `AC <n> serves F<k>.<m>` phrase on a Story, Task or Bug). `/verify-closure` takes the Epic body's coverage table as the trace of the Epic criteria those issues delivered. A Feature under this Epic delivers it and closes as usual. Open issues, issues created on or after 2026-11-07, and issues that carry criterion ids are checked in full.
- The Codex allowance reader (scope change, 2026-11-29, issue #639): a repository script that reads the Codex allowance outside the Codex sandbox and writes it to a file with a timestamp, and the hook command `CODEX_ALLOWANCE_COMMAND` that prints that file in the JSON the hook contract names; a file older than a maximum age is unreadable (fail-closed, ADR-012). A Feature under this Epic delivers it and closes as usual.
- Run-log lines as allowed maintenance (scope change, 2026-12-05, issues #641 and #717): a new or changed line in the dispatcher's or board-status's run log is allowed maintenance M11 under the conditions under Decisions. Catch-all issues for it are refined under the catch-all Feature.
- The PO merge named at refinement (scope change, 2026-12-05, issue #484): when a story, task or bug changes an ADR (`docs/decisions/ADR-*.md`) or an Epic spec (`specs/<number>-*/`), its refinement records that the PR is a PO merge (ADR-011 item 5) or that the decision-document change goes in its own PR, and `scripts/refine-check` fails such a refinement without that record. A Feature under this Epic delivers it and closes as usual.
- The board status of an open PR under a stale refinement (scope change, 2026-12-05, issue #698): a story, task or bug with an open linked PR shows the PR's status (In implementation, In review, Mergeable) when a scope change has made its refinement stale, not Not refined. The session gate stays: no fix round, conflict round, `/review` or `/merge` starts for it until it is re-refined. A Feature under this Epic delivers it and closes as usual.
- Continue the draft, not a manual `/implement` (second scope change, 2026-12-05, issue #724): the Merge Takeover text in `docs/TAKEOVER-RULES.md` and `docs/MERGE-POLICY.md`, and the dispatcher's merge-owner-missing blocker, tell the PO to reply `/unblock` and let the dispatcher continue the draft, where that flow applies (#578: a failed dispatcher `/implement` session; a silent stop after `CONTINUE_DRAFT_AFTER_MINUTES`), instead of starting a manual `/implement`. The Merge Takeover stays the path for a head the dispatcher does not own. A Feature under this Epic delivers it and closes as usual.
- The mid-cycle blocker names `/unblock` (scope change, 2026-12-09, #793): the mid-cycle blocker (`dispatcher-mid-cycle-blocker`) that a failed or stopped dispatcher `/implement` session posts on a draft PR (the cases `continue_reason` continues as `failed`) names the PO's `/unblock` reply and the dispatcher continuing the draft, not a manual `/implement`. The merge-owner-missing blocker keeps the Merge Takeover for its ownerless head and also says that a stopped draft is continued with `/unblock`. It widens E9; the Feature that delivers E9 delivers it.
- One commit identity for dispatcher sessions (second scope change, 2026-12-05, issue #732): the dispatcher workflow sets git's user name and email to `hpw-automation[bot]` and `359569321+hpw-automation[bot]@users.noreply.github.com` once, before any session it starts, with a test. A Feature under this Epic delivers it and closes as usual.
- After checking Moved and Maintenance, the Tech Lead may refine a finding under #538 without a PO reply only if a current criterion or decision in a merged Epic spec determines every part. The sort entry on the issue links to the spec at an immutable commit on main, identifies the exact criterion or decision and explains how it requires each part. Recheck against the current merged spec before refinement. Any doubt goes to the PO. `scripts/refine-check` must fail `catch_all_sort` for missing, unreadable or stale evidence. The Tech Lead judges whether the cited text entails the finding.
- Re-refinement after `/unblock` for a story in flight (scope change, 2026-12-09, #824): moved to Epic #306 by the scope change of 2026-12-13, together with E11 and Feature #876. It is no longer in this Epic's scope. A scope change of spec #306 takes it over (see Dependencies).
- Container only (scope change, 2026-12-13): this Epic holds the catch-all Feature #538, the closure-exception Feature #539, the maintenance list M1–M11, the catch-all sort rules and the Features that deliver those rules, and nothing else. A container criterion is about how a catch-all finding arrives, is sorted, waits or leaves. This Epic gains no other criterion and no other Feature. The Epic criteria this spec may have are a fixed list in `src/headless_pr_workflow/catch_all.py`. A test in the required `pytest` check fails when this spec names an Epic criterion that is not on the list. Adding one needs a code PR that changes the list.
- Answers go to the owning Epic (scope change, 2026-12-13): a PO answer to a catch-all decision blocker that changes scope goes into the spec of the chosen open Epic, or of a new Epic. It never goes into this spec. The catch-all issue then moves to that Epic when its spec PR has merged.
- The product criteria already here (scope change, 2026-12-13): E4 and E6–E10 stay, as a closed list. As a one-time exception, their Features are finished and closed under this Epic, and each criterion is verified at its own Feature's closure: #633 (E4), #697 (E6), #784 (E7), #785 (E8), #793 (E9) and #794 (E10). E5 is already verified (#693, closed). E11 is retired here and moves to Epic #306.
- The sort rules live here (scope change, 2026-12-13): from now on this spec owns the catch-all sort: when it runs, its outcomes, and what each outcome records. Spec #504's decisions of 2026-11-08 and 2026-12-08 stand. Where this spec changes the sort, this spec applies (see Checked Against).
- The scheduler sorts each unsorted catch-all issue of any type in its own step ahead of refinement and implementation, outside the ready buffer and Epic priority. A recorded placement question awaiting delivery counts as sorted. Sorting does no refinement. Maintenance and findings covered by a merged decision wait in the normal refinement queue.
- Send the PO one weekly list when placement questions are pending. Ask immediately for an active security risk, risk of data loss, an outage or work in progress that cannot safely continue without the PO's decision. Escalate a waiting question immediately if it becomes urgent. A waiting finding cannot enter refinement. Each row links the issue and recommends a choice. Show alternatives and next steps for every question. Propose an open Epic with a merged spec, Feature title and draft criteria (`/spec <epic>`), a new Epic with a working title and goal (`/spec "<working title>"`), or closing as not planned. Only the PO runs `/spec` and merges the resulting spec PR. One reply can name multiple issue numbers with an explicit choice for each. Each affected GitHub issue must link back to the verifiable PO answer.
- Moved to a Feature that is not refined yet (scope change, 2026-12-13): the outcome Moved may also target an open Feature that is not refined, under an open Epic, when that Epic's merged spec covers the finding. The sort entry names the spec section that covers it. The issue then waits under that Feature, and the Feature is broken down when the ready buffer needs it, as any other Feature.
- Every dispatcher run logs unsent questions with their age since sorting. Warn if delivery takes more than seven days. The five-day response clock starts at first delivery. Group overdue reminders for unanswered rows. Keep the two-day unsorted threshold and the five-day threshold from the PO's answer to a merged spec PR.

Out:

- Automating interpretation of free text, changing any other sort rule or its owner, or changing the order, refinement checks, scheduling or delivery of PO questions. #1161 keeps the separate merged-spec route and its evidence checks.

- The Claude allowance reading (`scripts/dispatcher-allowance.sh`) getting the same file-and-schedule treatment (scope change, 2026-11-29): it becomes its own finding if it is needed.
- Calling `account/rateLimitResetCredit/consume` or any call that spends a reset credit (scope change, 2026-11-29).
- Retro-fitting closed issues with `Criterion prefix:` lines, `F<k>.<m>` ids or `AC <n> serves` lines (scope change, 2026-11-28).
- Skipping open issues, issues created on or after 2026-11-07, or issues that carry criterion ids in the form the check reads (scope change, 2026-12-04; it replaces the 2026-11-28 line that kept the closed-date cut-off of 2026-10-01).
- The App reading or writing the Projects v2 board (scope change, 2026-11-27): the proof of 2026-11-26 and its re-run of 2026-11-27 show the App cannot see a user-owned board.
- The 5-minute dispatcher schedule.
- Reading less per run in the dispatcher and board-status: the Tech Lead does it in #626 without a spec.
- The edits to `docs/DISPATCHER-CONFIG.md` and ADR-012 that follow from the account decision: a separate PR (see Dependencies).
- The catch-all issue creation helper and the command wording (#516), the waiver and thread rules (#517), the sort before Feature breakdown (#514) and the closure list (#515).
- Changing the order or the sort key of refinement and implementation, or reserving ready-buffer slots for catch-all issues. Only the sort gets a step of its own (changed 2026-12-13).
- Follow-ups that existed before #504's mechanism (spec #504, 2026-11-08).
- A general mechanism for more than one standing Epic.
- Under M11: a log line that a script or command reads, and any change to the board status text or values, exit codes, flags, JSON output or GitHub comments (scope change, 2026-12-05).
- The dispatcher treating a story whose PR changes an ADR or an Epic spec as a PO merge from the start, with no `/merge` attempt (#484 option b, scope change, 2026-12-05): it becomes its own finding if the blocker after a refused `/merge` still recurs.
- Starting a fix round, conflict round, `/review` or `/merge` for a story whose refinement is stale (scope change, 2026-12-05): the session gate of Feature #460 criterion F2.7 stays as it is.
- Making a scope change stale only for the issues it touches (#698 option c, scope change, 2026-12-05).
- A merge-owner marker written from the PO's account for a head a manual session pushed (#724, the PO's decision of 2026-12-04): the rule in `docs/MERGE-POLICY.md` "A head pushed by a human or a manual session gets no marker" stays.
- New ways for the dispatcher to continue a draft: E9 changes only what the PO is told, not when the dispatcher continues (second scope change, 2026-12-05).
- The commit identity of the PO's own sessions and of sessions the dispatcher workflow does not start (second scope change, 2026-12-05).
- Inferring scope from a related topic, a draft PR, a partial match or a past PO answer.
- Changing M9, or a maintenance class for an ADR change that a merged spec names (#787's first blocker, option c).
- Treating a placement as permission to change scope or to bypass E7.
- The review loop or the board handling a story whose refinement is older than the PO's `/unblock` (#824 option b, scope change, 2026-12-09): such a story keeps showing Not refined until it is re-refined (Feature #785's out-of-scope case "a Session Summary before `/unblock`"), and `codex-review-bookkeeping` does not act on it.
- Keeping today's behaviour and relying on a manual `/refine` (#824 option c, scope change, 2026-12-09).
- Any product criterion or product Feature under this Epic, beyond E4 and E6–E10 (scope change, 2026-12-13).
- Moving the Features of E4 and E6–E10 to another Epic (scope change, 2026-12-13): their work is done or nearly done, and a move would cost more than it gives.
- A spec PR written by automation, before or after the PO's answer to a decision blocker (scope change, 2026-12-13): the PO runs `/spec`.
- Starting the refinement of a Feature at once because a finding was moved to it (scope change, 2026-12-13): the just-in-time breakdown of ADR-009 item 6 stays.
- A board field, a label or a board status for the age of a catch-all issue (scope change, 2026-12-13).
- The age signal for decision blockers on issues that are not catch-all issues (scope change, 2026-12-13).

## Acceptance Criteria

This Epic never closes, so its criteria are standing outcomes. Each is verified at a closure the PO confirms: #504's, or that of a Feature under this Epic that closes (the second Feature for E3, the Feature that delivers the account for E4, the Feature that delivers the closure rule for E5, the Feature that delivers the Codex allowance reader for E6, the Feature that delivers the PO-merge record for E7, the Feature that delivers the board status under a stale refinement for E8, the Feature that delivers the continue-the-draft text for E9, the Feature that delivers the commit identity for E10, and the Feature under this Epic that delivers each container rule of 2026-12-13 for E12–E16). E4 and E6–E10 are a closed list of product criteria (2026-12-13); every other criterion is a container criterion. The ids in use are E1–E10 and E12–E16. E11 is retired and is not used again.

- **E1:** A catch-all issue filed with the lines spec #504 decides is scheduled like any other issue. It is never skipped as `no-feature` or `no-parent`.
  - **Verified by:** #504's closure evidence: a catch-all issue under this Epic's catch-all Feature refined and implemented by the scheduler, and the scheduler log for it with no `no-feature` or `no-parent` skip.
- **E2:** Apart from allowed maintenance (M1–M11), a finding can be refined under #538 without a PO reply only when the entire outcome follows from a current merged spec. The PO can trace every part to its authority on the issue. Uncertain cases wait for the PO. For a closed Epic, the production sort and offline replay must agree on whether a proposed fix only restores a violated criterion.
  - **Verified by:** At the delivering Feature's closure, show an allowed maintenance case and a case like #1107 or #1145 traced to #160 E8 with a pinned link and reasons. Show that a partial match, an unmerged change (as before #1114 merged for #1115) and a decision superseded before refinement cannot proceed on that basis. Show passing tests for `catch_all_sort` accepting current, complete evidence without a reply and refusing missing, unreadable or stale evidence.
  - **M1 evidence for #504 E2:** Run the production decision offline in pytest on two unclassified findings. Use the same provenance, closed Epic, immutable spec URL, criterion ID and exact wording, observed failure and applicable rules. Establish that neither case has a covering open Feature, another approved basis or a PO reply. Change only the requested behaviour. Capture proposed edits and questions locally without a live agent or GitHub writes.
    - Restoring just the requirement produces M1 under #530 and #538, cites the violated criterion and allows refinement next without a PO question. Adding unsupported behaviour instead leaves the body and criteria intact, requests a PO decision explaining the gap and produces neither an M1 entry nor permission to refine.
    - Exercise the command’s actual path from interpreted facts through the proposed effects. Show that bypassing the shared comparison in the production command fails the test even if the comparison still works in isolation. Only external effects may be simulated.
    - Show that removing the closed-Epic M1 rule fails the first case and admitting the extension as maintenance fails the second. Record the pytest path, node IDs, paired inputs, pinned criterion, observed results and passing CI run URL with its exact PR head SHA in the #1168 handoff. Rerun on verified main for #504. This evidence is separate from #1161’s closure.
- **E3:** The PO never gets a closure request or a closure verification for this Epic or its catch-all Feature, even when the catch-all is empty.
  - **Verified by:** the closure evidence of Feature #539, recorded at one `main` SHA that contains the fix of #1045 (changed 2026-12-26):
    1. The required `pytest` check on that SHA is green. Its regression tests show that the catch-all Feature never gets `feature_closure_confirmation` and this Epic never gets `epic_closure_approval`, also when every catch-all story is Done, and that the log names each skip.
    2. `hpw dispatcher notify closure` run against the real board, for a catch-all story, with every open catch-all story named in `--finished` so that it counts as Done. The output has no event for the catch-all Feature or this Epic, and it has both skip lines. As a control, the same command for a finished story of an ordinary Feature whose stories are all Done returns `feature_closure_confirmation` for that Feature. The evidence states the commands, the SHA and the full output. The catch-all does not have to be empty.
    3. A real dispatcher log that names the skip of this Epic. Run 48232080000 (2026-12-09, before the fix of #1045) is accepted. If a later run with the fix has logged a skip of the catch-all Feature or this Epic, the first such run is linked too.
    4. `/verify-closure 530` refuses with a stated reason.
- **E4:** Everything except the board runs under the App's token, and dispatcher and board-status runs fail less often on the shared API rate limit than before the switch.
  - **Verified by:** the closure evidence of the Feature that delivers the account: the dispatcher and board-status runs over seven days after the switch, with the share failed on `could not read the work in flight` or `API rate limit exceeded` lower than the baseline of 11 failed runs in 40 (#626, 2026-11-21); a session the dispatcher started that pushed with the App's token; and a `scripts/merge-gate-summary` run under the App that reports its checks, not `required-unavailable`.

- **E5:** `/verify-closure` gives an Epic whose work was refined partly before criterion ids an actionable `criteria-check` result: closed issues refined before criterion ids produce no finding, and every Epic criterion is still shown as delivered. (Changed 2026-12-04.)
  - **Verified by:** the closure evidence of the Feature that delivers the closure rule: `scripts/criteria-check --epic 160` run on `main` exits `0` with no finding, and `/verify-closure 160` reports its coverage check as passed, with the Epic body's coverage table as the trace for the skipped issues and every issue it names closed.
- **E6:** A Codex worker can start when the Codex allowance allows it: `CODEX_ALLOWANCE_COMMAND` answers from a file that a script outside the Codex sandbox keeps current, and answers `allowance-unreadable` when the file is missing, malformed or too old.
  - **Verified by:** the closure evidence of the Feature that delivers the reader: a test that runs the reader against a fake `codex app-server` and passes, a run of the hook command that prints the file in the contract's JSON (`five_hour` and `weekly`), and a run with a file older than the maximum age that answers `allowance-unreadable` and exits non-zero.
- **E7:** A story, task or bug whose PR changes an ADR or an Epic spec says so before the PR exists: its refinement records that the PR is a PO merge or that the decision-document change goes in its own PR, so the PO merge is no surprise at `/merge`. (Added 2026-12-05.)
  - **Verified by:** the closure evidence of the Feature that delivers the record: an issue refined after the change whose scope changes an ADR or an Epic spec and that carries the record, and a `scripts/refine-check` run on such an issue without the record that fails and names the missing record.
- **E8:** After a scope change, a story, task or bug with an open linked PR keeps showing the PR's status on the board (In implementation, In review or Mergeable), not Not refined, while no session starts for it until it is re-refined. (Added 2026-12-05.)
  - **Verified by:** the closure evidence of the Feature that delivers the status: a board-status run after a spec PR merged in which an issue with an open linked PR and a stale refinement shows its PR's status, and the dispatcher log for the same issue with the `[RESUME SKIP] #<n>: stale spec record` line until its re-refinement.
- **E9:** When a dispatcher draft stops where the dispatcher can continue it, the PO is told to reply `/unblock` and let the dispatcher continue, not to start a manual `/implement`; the Merge Takeover is named only for a head the dispatcher does not own. (Added 2026-12-05.)
  - **Verified by:** the closure evidence of the Feature that delivers the text: `docs/TAKEOVER-RULES.md` and `docs/MERGE-POLICY.md` on `main` name the `/unblock` path where it applies; a passing test of the mid-cycle blocker (`dispatcher-mid-cycle-blocker`) on a draft PR after a failed or stopped dispatcher `/implement` session whose next step names the `/unblock` reply and not `/implement`; and a passing test of the merge-owner-missing blocker whose next step names the Merge Takeover for its ownerless head. (Changed 2026-12-09.)
- **E10:** Every session the dispatcher workflow starts commits as `hpw-automation[bot] <359569321+hpw-automation[bot]@users.noreply.github.com>` without setting git's identity itself. (Added 2026-12-05.)
  - **Verified by:** the closure evidence of the Feature that delivers the identity: a test that checks the dispatcher workflow sets the user name and email before the session starts, and the commits of a dispatcher `/implement` session after the change that carry that author with no `git config` call by the session.
- E11 (added 2026-12-09, retired 2026-12-13): the re-refinement after `/unblock` of a story in flight. It moves to Epic #306 with Feature #876 and bug #824. A scope change of spec #306 takes it over as a criterion of that Epic (see Dependencies). This spec no longer verifies it.
- **E12:** This spec gains no product criterion without the PO noticing: a spec PR that adds an Epic criterion to this spec that is not on the fixed list in `src/headless_pr_workflow/catch_all.py` fails the required `pytest` check. (Added 2026-12-13.)
  - **Verified by:** the closure evidence of the Feature that delivers the guard: a passing test that fails for a copy of this spec with an extra `**E<n>:**` criterion and passes for the spec on `main`, and the list in `catch_all.py` on `main` naming exactly E1–E10 and E12–E16.
- **E13:** Every new catch-all issue, of every type, is sorted ahead of all refinement and implementation, whatever the ready buffer and the Epic priorities hold. (Added 2026-12-13.)
  - **Verified by:** the closure evidence of the Feature that delivers the step: a passing scheduler test in which an unsorted catch-all issue gets the sort step while the ready buffer is full and a P0 Epic has refinement work; a dispatcher run log in which a catch-all issue is sorted in the first run that starts a session after the issue was created; and a `type:task` catch-all issue whose `scripts/refine-check` run passes `catch_all_sort`.
- **E14:** The PO receives routine placement questions together once a week and urgent ones immediately. Each has concrete options, a recommendation and next steps. One answer can decide several findings individually. New scope waits for the PO to merge the owning Epic's spec PR.
  - **Verified by:** At the delivering Feature's closure, show #1146–#1148 or equivalent findings in one list with distinct recommendations. Answer two by number in one reply. Verify the PO's identity and trace each choice from the right GitHub issue to the reply. Show that the third still waits and that no scope change takes effect before the PO merge. Show all four urgent conditions bypassing the list, including a finding that becomes urgent while waiting, and an empty week sending nothing. Include the early channel trial described under Pre-mortem.
  - **Verified by:** Replay the same 15 placement stops of 24–31 December 2026 in order, using only the facts available at each event. Link the 15 source cases and show the delivery timeline. Require at most seven interruptions. Count each delivered list, immediate request and combined reminder once. After four weeks in use, report interruptions by kind and the number of findings sorted. In both checks, show zero cases of new scope entering without the PO merging a spec PR.
- **E15:** A catch-all finding that the merged spec of an open Epic covers moves to that Epic's Feature, also while the Feature is not refined, instead of waiting in the catch-all. (Added 2026-12-13.)
  - **Verified by:** At Feature #911 closure, show a passing `scripts/refine-check` test for a target Feature with no criteria. A Moved entry that names the covering section of the Epic's merged spec passes. The same entry without that section fails. If a real catch-all finding moves to an unrefined Feature before closure, also link the first such finding and its sort entry. Otherwise the test suffices.
- **E16:** The PO sees overdue findings, including missed lists, without a separate reminder for each unanswered row. Every run logs ages oldest first. Flag unsorted findings after two days, missed delivery after seven days from sorting, unanswered questions after five days from first delivery and missing spec merges after five days from the PO answer.
  - **Verified by:** At the delivering Feature's closure, show log and Slack tests on both sides of each threshold. A missed list triggers a warning. Two overdue rows trigger one combined reminder, with no individual alerts or repeat on the next run. A later list does not reset their clocks. Keep the existing one-time five-day Slack signals for unsorted findings, immediate blockers and pending spec merges.

## Decisions

### Detect a bypass of the M1 comparison (E2) — 2027-01-01

**Chosen:** The production command must have an executable path from comparable facts to proposed issue edits, decision requests and the next step. Run that path offline. A change that disconnects the command from the comparison must break the test. The agent remains responsible for interpreting the source text before this path begins.

**Rejected:** Calling just the comparison or checking that its name appears in the command would miss a bypass. Simulating the decision or translating its result into proposed actions in the test would hide production errors.

### Shared M1 decision (E2) — 2027-01-01

**Chosen:** Option A of the [#1168 blocker](https://github.com/LauraMardones/headless-pr-workflow/issues/1168#issuecomment-8267355114). Deliver the executable M1 comparison separately. The Tech Lead interprets the text and identifies comparable facts. The comparison must establish a breach under the covered conditions and check the whole request against the approved behaviour. Only a breach with a request confined to restoring it qualifies for M1, subject to the general line and M9. A difference in wording alone proves nothing. The existing sort still considers any other applicable authority. Any uncertainty goes to the PO.

**Rejected:** Option B would lose repeatable evidence. A test-only classifier, keyword match or validator of an existing entry could pass after the production rule broke. Neither the agent nor the fixture may supply the comparison result as a class, entry, blocker or flag such as “restores only”. Extending automation to other outcomes would duplicate existing responsibilities.

### Test partial replies and changing urgency (E14) — 2026-12-31

**Chosen:** Try two findings and a partial reply through the actual channel early. Leave ambiguous choices pending. Escalate a queued question immediately when it becomes urgent.

**Rejected:** Simulations alone can miss delivery and identity failures. Assessing urgency only at intake leaves a new hazard waiting.

### Where the PO answers (E14) — 2026-12-31

**Chosen:** The Tech Lead chooses the channel, weekday and format. The PO's identity and choice must be verifiable from each affected GitHub issue.

**Rejected:** Mandating a thread on #538 or #530 would tie the workflow to one channel when the requirement is a verifiable record.

### Measuring interruptions (E14) — 2026-12-31

**Chosen:** Compare the same 15 placement cases with a target of at most seven interruptions, including reminders. Report actual interruptions and findings after four weeks. No new scope may enter without the PO merge.

**Rejected:** A live comparison alone depends on the volume and mix of new findings. Counts without a target would leave success undefined.

### One reply with a choice per issue (E14, E16) — 2026-12-31

**Chosen:** Keep the options, recommendation and next steps per finding from the 2026-12-13 E14 decision. Replace separate routine requests with one list. Apply only the choices the PO explicitly pairs with issue numbers. Unanswered rows wait. Group their five-day warnings instead of sending the individual events in the 2026-12-13 E16 decision.

**Rejected:** Blanket approval risks accepting an unintended recommendation. Separate replies and reminders preserve much of the interruption cost.

### Weekly placement questions (E13, E14, E16) — 2026-12-31

**Chosen:** Keep “The sort runs as a step of its own” (2026-12-13). Sort immediately and record each pending question. Change delivery under “A decision blocker names a home for the finding” and “An age signal replaces \"No periodic maintenance round\"” (both 2026-12-13). Send a weekly list only when something is waiting. Log time waiting for delivery, warn after seven days without delivery and count five days for a PO reply from first delivery.

**Rejected:** A finding count gives no predictable review time. Waiting for the originating Epic to end risks indefinite delay. Counting from sorting could warn the PO before the first list arrives.

### Urgent placement questions (E14) — 2026-12-31

**Chosen:** Ask immediately when there is an active security risk, risk of data loss, an outage or ongoing work cannot safely continue without the PO's decision. The weekly list covers other placement questions. ADR-009 refinement blockers remain immediate.

**Rejected:** Waiting for blocked work alone misses active hazards. Interrupting for every bug treats routine defects as emergencies.

### What the sort check can establish (E2) — 2026-12-31

**Chosen:** Replace the reply check for new cases with a check of the evidence named above. Missing, unreadable or stale evidence blocks refinement. The Tech Lead owns the interpretation. Past PO approvals remain as history.

**Rejected:** A second reviewer for every interpretation adds a handoff even for an explicit requirement. A link alone cannot establish that the finding follows from it.

### Evidence for a finding already decided by a merged spec (E2) — 2026-12-31

**Chosen:** This replaces the per-issue PO approval and linked reply requirement in “A PO one-off for a finding whose content a merged spec decides (E2) — 2026-12-06”. For any issue type the Tech Lead must show on the issue why the whole finding follows from a current merged criterion or decision. Pin the spec version, name the exact provision and justify each part. Recheck before refinement. If any part remains uncertain, the PO decides. The #538 → E2 trace, maintenance boundary and E7 still apply.

**Rejected:** Requiring a separate reply for settled work repeats the product decision. Limiting evidence to Decisions would exclude explicit criteria such as E8. Limiting this to bugs would exclude tasks such as #1115 after #1114 merged.

### Fewer interruptions for catch-all findings — 2026-12-31

**Chosen:** The Tech Lead follows decisions already made in merged specs. The PO gets the remaining placement questions together, except for urgent cases. Only the PO's merge of a spec PR can add scope.

**Rejected:** Batching alone would still ask the PO to repeat decisions. Delegating settled cases alone would still interrupt the PO separately for related findings such as #1146, #1147 and #1148.

### Evidence that the catch-all is skipped, without an empty catch-all (E3) — 2026-12-26

Scope change of E3's **Verified by** only. The criterion E3 and the standing exception of 2026-11-13 are unchanged. No Epic criterion and no Feature is added.

Problem: E3's evidence required every issue of the catch-all Feature #538 to be closed when #539 closes. The catch-all is refilled all the time, so that depends on chance and not on whether the code works. #823 was open when `/verify-closure 539` ran on `main` at `352cd6f` (2026-12-25). On 2026-12-26, 2 of the 31 catch-all issues were open (#823, #1048).

A trial in this session ran `closure_decision` on the real issue data with every catch-all story set to Done, on a board built from that data. At `352cd6f` it gave no event and no skip line, because of the defect #1045. At `2bcdc15`, with the fix, it gave no event and both skip lines. The absence of an event therefore proves nothing alone: the defective rule passes that check too.

**Chosen (evidence for the all-Done case):** The dispatcher's own command, `hpw dispatcher notify closure`, against the real board, with the open catch-all stories in `--finished`. It uses the real board read and the real rule, and it only prints its result; `scripts/dispatcher-invoke.sh` registers the events. The output must have no event for the two numbers, both skip lines, and a control in which an ordinary Feature gets its event.
**Rejected:** A replay of `closure_decision` on issue data read from GitHub, with the same requirements — it runs without board access, but its board is constructed, so it hides faults in the board read. The same replay without required skip lines or a control — the defective rule before #1045 passes it. The evidence as it was, with every catch-all issue closed — it waits for a coincidence.

**Chosen (dispatcher log):** Run 48232080000 is accepted, although it is from before the fix of #1045. It shows a real run that asked the rule, logged the skip of this Epic, and registered and delivered the event of Feature #805. It does not show the fixed rule or a skip of the catch-all Feature; items 1 and 2 of the evidence do. A later run with the fix is linked if one exists.
**Rejected:** Requiring a log from a run with the fix — it depends on which story finishes when, the same coincidence this change removes.

### Evidence for a move to an unrefined Feature (E15) — 2026-12-21

On 2026-12-20, #699 moved to Feature #856 after refinement. Its sort entry cites F4.1. That move used the existing rule and cannot demonstrate E15.

**Chosen:** [Option a on #911](https://github.com/LauraMardones/headless-pr-workflow/issues/911#issuecomment-7903214092). Keep the Moved rule agreed on 2026-12-13. The two test cases and conditional real example in E15 replace the requirement to use #699. Feature #911 can finish even if no qualifying finding arrives.

**Rejected:** Option b would retire E15 and leave future findings waiting in the catch-all. Option c would add a second sort entry to #699 after the fact, giving the impression that the move exercised E15.

### This Epic is a container only, and it owns the sort rules (E12, E14) — 2026-12-13

Scope change. The PO's choices in this session (options O1 and A2). It adds a rule for all later scope changes of this spec. It reverses no earlier entry; the entries of 2026-11-21 to 2026-12-09 that added E4–E11 stand as history, and the next entry decides what happens to those criteria.

Problem: the PO meant this Epic to hold the catch-all Feature and the maintenance list, nothing else. No rule said so. From 2026-11-21 on, each PO answer to a catch-all decision blocker that changed scope became a scope change of this spec, so this Epic gained eight product criteria (E4–E11) and their Features. They are never checked at the closure of the Epic that owns their area. Each such scope change also made every refined open issue under this Epic stale (22 open issues on 2026-12-13). Meanwhile the answers on #738 and #823 already point to the specs of #418 and #519, and wait there.

**Chosen:**
- This Epic holds the catch-all Feature #538, the closure-exception Feature #539, the maintenance list M1–M11, the catch-all sort rules and the Features that deliver those rules, and nothing else. A container criterion is about how a catch-all finding arrives, is sorted, waits or leaves.
- The sort rules live in this spec from now on (option O1). Spec #504 delivers the mechanism and then closes, so a later change to the sort needs a standing home. Spec #504 is not changed; where this spec changes the sort, this spec applies.
- A fixed list in `src/headless_pr_workflow/catch_all.py` names the Epic criteria this spec may have. A test in the required `pytest` check fails when this spec names an Epic criterion that is not on the list (option A2). Adding a criterion therefore needs a code PR that changes the list, on purpose.
- A PO answer to a catch-all decision blocker that changes scope goes into the spec of the chosen open Epic or of a new Epic, never into this spec. The catch-all issue moves to that Epic when its spec PR has merged.

**Rejected:**
- The sort rules stay in spec #504, and its scope changes carry C, D and E (option O2) — #504 closes, so later sort changes would have no home; #504 is P2, so the sort work would wait behind every P1 Epic.
- The rule as text only, in this spec and in `/spec` (option A1) — nothing would stop the next answer from becoming a criterion here, which is how E4–E11 arrived.
- `scripts/refine-check` fails a new Feature under this Epic that is not on an allowed list (option A3) — it acts only after the spec has merged and the Feature exists, which is too late.
- No rule; the PO watches each scope change — that is today's situation.

**Pre-mortem for the scope change of 2026-12-13:** Assume this change failed. The risks, each with its mitigation or the reason it is accepted:

- **Risk:** answers that go to another Epic's spec wait for good. Nobody runs `/spec` on the target Epic (#738 and #823 today), and the scheduler does not lift the `last-refinement-failed` gate when another Epic's spec merges (#872).
  **Mitigation:** E16 shows every answer that has waited more than 5 days for a spec PR, in the run log and in Slack. #872 is a dependency of E14 (see Dependencies).
- **Risk:** the eager sort spends the allowance on sort sessions ahead of delivery, for example after a review that files many findings.
  **Mitigation:** a sort-only session writes the outcome and nothing else, and the usage limit, the failure stop and the allowance reserve apply to it as to any session. A long run of findings is accepted: they are the debt this Epic exists to pay.
- **Risk:** the sort chooses a wrong home. It moves a finding to an unrefined Feature that does not really cover it, or it proposes draft criteria that read as a product decision.
  **Mitigation:** a Moved entry names the spec section that covers the finding, so the move can be checked. Options (a) and (b) are proposals; the PO chooses, and the scope enters only through the spec PR the PO merges. The target Feature's refinement still raises a decision blocker when the finding does not fit (ADR-009 item 4).
- **Risk:** the guard list in code is extended in a code PR without the PO seeing it.
  **Mitigation:** accepted. The list makes a new criterion a deliberate, visible change in a PR, and a spec PR still needs the PO's merge. It is not meant to make a new criterion impossible.
- **Risk:** this scope change makes every refined open issue under this Epic stale once more, also #880 and #724, which are in progress.
  **Mitigation:** accepted, as the last such round for product work. E8 keeps their PRs visible on the board, and the scheduler re-refines a stale issue first. After this change, scope changes of this spec touch only container rules.
- **Risk:** E11, Feature #876 and bug #824 have no owner between this merge and the scope change of spec #306.
  **Mitigation:** #876 is not refined and has no children, so no work in flight is lost. The scope change of spec #306 is a dependency, and the PO may merge it first.
- **Risk:** spec #504 and this spec disagree about the sort, and a session follows the wrong one.
  **Mitigation:** Checked Against names each line of #504 that this change touches and says which applies. The refine commands and `docs/REFINEMENT-PIPELINE.md` name this spec as the owner of the sort.

Lessons read: none matched

The pre-mortem is recorded here and not under a `## Pre-mortem` heading, because this spec is on the exemption list in `scripts/spec-check`, and the test of that list fails when an exempt spec gains the heading. The PO chose this on 2026-12-13, as for spec PR #895; #897 fixes the test for all exempt specs.

### The product criteria already here: finished in place, E11 moves to Epic #306 — 2026-12-13

Scope change. The PO's choice in this session (option B as recommended). It replaces, for E11 alone, "The scheduler re-refines a story in flight after `/unblock` (E11) — 2026-12-09" in one point: E11 and its Feature leave this Epic. The content of that entry stands and moves with it.

Problem: E4 and E6–E11 are product criteria in a container Epic. Moving a Feature to another Epic costs a spec PR on that Epic. It also makes every refined open child of that Epic stale. And it changes the Feature's `F<k>` prefix, so the `AC <n> serves F<k>.<m>` lines of its closed stories no longer match; `scripts/criteria-check` checks closed issues created on or after 2026-11-07 in full, so the target Epic's `/verify-closure` would report findings. State on 2026-12-13: all children of #633, #697, #784, #785 and #794 are closed; #793 has two open stories (#880, #724); #876 is not refined and has no children; #693 (E5) is closed.

**Chosen:**
- As a one-time exception, #633 (E4), #697 (E6), #784 (E7), #785 (E8), #793 (E9) and #794 (E10) are finished and closed under this Epic. Each criterion is verified at its own Feature's closure, as before. E4 and E6–E10 are a closed list.
- E11 is retired here and moves to Epic #306, which owns the scheduler's refinement rules (Feature #460). Feature #876 and bug #824 move with it once a scope change of spec #306 takes it over. The id E11 is not used again.

**Rejected:**
- Move every product Feature to the Epic of its area (#633, #794 to #519; #697 to #518; #784, #785 to #306; #793 to #566) — the work of five is done, and each move costs a spec PR, stale children and criterion-id findings at the target's closure, for no new outcome.
- Move #793 to #566 too — #880 and #724 are in progress; a move would re-refine them and five open children of #566.
- Keep E11 and #876 here — #876 is not refined, and #306 has a single open child (#856, also not refined), so the move costs almost nothing now and more later.

### The sort runs as a step of its own (E13) — 2026-12-13

Scope change. The PO's choice in this session (option C1). It replaces the rule of `docs/REFINEMENT-PIPELINE.md` → Catch-all sort "The scheduler needs no change: a catch-all issue is an ordinary step-6 refinement candidate".

Problem: the sort runs only inside `/refine-story` and `/refine-bug`, when the scheduler picks the catch-all issue as an ordinary step-6 candidate. It waits in the same queue, ready buffer and Epic priority as all refinement, with no time bound. `/refine-task` has no sort step, but `scripts/refine-check` runs `catch_all_sort` on every type, so a catch-all task fails every refinement (#877).

**Chosen:**
- A catch-all issue is unsorted while it has no sort entry and no decision blocker from a sort.
- The scheduler sorts each unsorted catch-all issue in a step of its own, ahead of all refinement and implementation steps, outside the ready buffer and outside Epic priority.
- A sort-only session writes the sort outcome and nothing else. It sorts every issue type, `type:task` included.
- The refinement of a Maintenance or PO one-off issue still waits in the normal refinement queue.

**Rejected:**
- The session that finds the work sorts it when it files the issue (option C2) — it mixes roles, and that session is busy with its own story.
- Catch-all issues first within step 6 (option C3) — they would still wait for room in the ready buffer.
- Keep the sort inside refinement — it waits with no time bound, which is the problem.

### A decision blocker names a home for the finding (E14) — 2026-12-13

Scope change. The PO's choice in this session (option D1). It widens the outcome Decision of spec #504 ("Anything else becomes a decision blocker"); the rest of #504's sort decision stands.

Problem: a Decision blocker today asks an open question and proposes no home. The PO's answer then becomes a scope change, and until now that was a scope change of this spec.

**Chosen:**
- When the sort outcome is Decision, the blocker offers concrete options. (a) An existing open Epic with a merged spec, with a proposed new Feature title and draft Feature criteria. (b) A new Epic, with a working title and a goal paragraph. (c) Close the issue as not planned. When a merged spec already decides the content, the PO one-off is also an option.
- The blocker recommends one option. Each option names its next step: `/spec <epic>`, `/spec "<working title>"`, a `Decision` reply for a one-off, or closing the issue.
- The PO runs `/spec`. No automation writes a spec.

**Rejected:**
- After the PO's answer, the next refinement opens the spec PR for the chosen home (option D2) — it needs the `/spec` rule "never headless or from the dispatcher" changed, and it would write a spec without the dialogue the Analyst holds with the PO.
- The sort opens a draft spec PR before the PO answers (option D3) — it drafts product scope before any PO choice (ADR-009 item 4), and for a new Epic, ADR-008 item 3 creates the Epic issue only after the PO decides.

### Moved also to a Feature that is not refined yet (E15) — 2026-12-13

Scope change. The PO's choice in this session (option E1). It widens the outcome Moved of spec #504 (its Checked Against: "Sorting moves a finding only to an existing criterion").

Problem (#699): the merged spec of Epic #306 decides #699's content (spec PR #845), and its Feature #856 exists. But Moved needs a refined Feature with criteria, and #856 waits for the just-in-time breakdown. So #699 waits in the catch-all with no blocker and no end.

**Chosen:**
- Moved may also target an open Feature that is not refined, under an open Epic, when that Epic's merged spec covers the finding. The sort entry names the spec section that covers it.
- The issue then waits under that Feature, and the Feature is broken down when the ready buffer needs it, as any other Feature.

**Rejected:**
- The move also starts the Feature's refinement at once (option E2) — it breaks the just-in-time breakdown of ADR-009 item 6 and would need an ADR change.
- Keep Moved for refined Features only — #699 and later findings like it stay in the catch-all.

### An age signal replaces "No periodic maintenance round" (E16) — 2026-12-13

Scope change. The PO's choices in this session (option F2, with 2 and 5 days, covering also answers that wait for a spec PR). It replaces "No periodic maintenance round for now — 2026-11-13". Its revisit condition is met: on 2026-12-13 the blocker on #738 had waited 8 days, and those on #823 and #824 5 days.

Problem: the 2026-11-13 entry lets decision blockers wait ("the PO batches them by leaving the decision blockers unanswered"). That contradicts the PO's intent that findings leave the catch-all soon. Nothing shows how long a catch-all issue has waited.

**Chosen:**
- Every dispatcher run log lists, oldest first: each catch-all issue unsorted for more than 2 days; each open decision blocker on a catch-all issue unanswered for more than 5 days; and each catch-all issue whose PO answer has waited more than 5 days for a spec PR to merge.
- When an item first passes 5 days, the dispatcher sends one Slack event for it.
- Ages come from GitHub timestamps: the issue's creation, the blocker comment and the PO's answer.

**Rejected:**
- The run log only, with no Slack event (option F1) — the PO does not read the run log every day.
- A board field, a label or a board status for age — it needs a change to `docs/PROJECT-STATUS.md` and a status value that ADR-010 does not have.
- The signal for every decision blocker, not only on catch-all issues — not chosen; this Epic owns only the catch-all.
- Unanswered blockers only, without answers that wait for a spec PR — #738 and #823 would stay invisible.
- Keep "No periodic maintenance round" — findings would keep waiting as they do now.

### The scheduler re-refines a story in flight after `/unblock` (E11) — 2026-12-09

Scope change. It answers the decision blocker on #824 with option a (the PO's reply `Decision A` with `/unblock`, 2026-12-08), with the PO's choice in this session that a test and the scheduler doc are the evidence. No earlier decision is reversed. Feature #785's out-of-scope case "a Session Summary before `/unblock`" keeps Not refined on the board; this entry adds no board rule.

Problem (#824, seen on #775 and PR #820, 2026-12-07): the PO answered a decision blocker with `/unblock` while the story had an open PR. Its latest refine Session Summary was older than the `/unblock`, so `facts.py` marked it not refined (`summary-before-unblock`) and the board showed Not refined. `scheduler.py` skips a story in flight unless its record is stale, so no `/refine` was scheduled. `codex-review-bookkeeping` acts only on a story In review or Blocked, so no review was requested. The story waited with no blocker until a manual `/refine 775`. `docs/commands/dispatcher-scheduler.md` says that any story resumed after `/unblock` is refined at step 2, but also that a story in flight is refined only when it is stale.

**Chosen:**
- A story, task or bug in `--in-implementation` or `--in-flight` whose latest refine Session Summary is older than the `unblocked_at` of its answered decision blocker is a step-2 refinement candidate with the reason `unblocked`, as a stale record is. `docs/commands/dispatcher-scheduler.md` states it.
- The gate stays: no fix round, conflict round, `/review` or `/merge` starts for it before the PO's answer is refined.
- A new Epic criterion E11, verified by a scheduler test and the scheduler doc. A Feature under this Epic delivers it and closes as usual. #824 is a bug of that Feature.

**Rejected:**
- The review loop still handles it (#824 option b) — review and merge would go on before the PO's answer is refined.
- Neither (#824 option c) — a story in this state can still wait with no blocker.
- A dispatcher run log of a real re-refinement as extra evidence — the case is rare and cannot be produced on demand; the test and the doc show the rule.

### The mid-cycle blocker names `/unblock`, not a manual `/implement` (E9 widened) — 2026-12-09

Scope change. It answers the decision blocker on #793 with option a (the PO's reply `Decision A` with `/unblock`, 2026-12-08). It widens "The PO is told to continue the draft, not to start a manual `/implement` (E9) — 2026-12-05" and changes E9's Verified by. The rest of that entry stands.

Problem (#793): the 2026-12-05 entry names one blocker for the `/unblock` path, the merge-owner-missing blocker (`dispatcher-merge-owner-blocker`). The continue flow (#578) applies in none of its cases: `conflict_round_rule` returns `not-open` for a draft, so that blocker is posted only for a non-draft PR, and `plan_in_flight` continues only a draft PR. The text that sends the PO to a manual `/implement` on a stopped draft is the mid-cycle blocker (`dispatcher-mid-cycle-blocker`). Its next step reads "run `/implement <n>` in Claude Code or Codex; then the PO replies /unblock". For a draft PR, the PO's `/unblock` alone already makes the dispatcher continue it (`continue_reason` → `failed`).

**Chosen:**
- The mid-cycle blocker that a failed or stopped dispatcher `/implement` session posts on a draft PR (the cases `continue_reason` continues as `failed`) names the PO's `/unblock` reply and the dispatcher continuing the draft, not a manual `/implement`.
- The merge-owner-missing blocker keeps the Merge Takeover for its ownerless head and also says that a stopped draft is continued with `/unblock`.
- E9's Verified by names a test of the mid-cycle blocker for the `/unblock` branch and a test of the merge-owner-missing blocker for the Merge Takeover branch.

**Rejected:**
- Keep the scope of 2026-12-05 (#793 option b) — the mid-cycle blocker would still send the PO to the manual `/implement` that leaves a head the dispatcher cannot merge (#724, PR #722), and E9's "/unblock where the flow applies" branch would have no case to test.

### A PO one-off for a finding whose content a merged spec decides (E2) — 2026-12-06

Scope change. It answers the second decision blocker on #787 with option a (the PO's reply `Decision a`, 2026-12-06). Earlier the same day, the PO's first `Decision a` on #787 approved it as a one-off under the catch-all Feature. This entry also records the PO's choices in this session: how wide the outcome is, how its criteria trace, and how the check confirms the approval. It adds a fourth outcome to the sort. "Allowed maintenance and where the line goes — 2026-11-13", M1–M11 and the general line are unchanged. No earlier decision is reversed.

Problem (#787): spec #518 decides the content of an ADR-012 amendment (its decisions A–D). It says that the amendment's own PO-merged PR is tracked in #787, but it gives the amendment no Feature criterion. So #787 is a catch-all issue. M9 keeps an ADR change out of allowed maintenance, so the sort can only end in a decision blocker. `scripts/refine-check` fails `catch_all_sort` for anything but an allowed class. The PO approved #787, but no rule lets its refinement record that approval and pass.

**Chosen:**
- A fourth sort outcome, **PO one-off**, for a catch-all finding that is not allowed maintenance and whose content a merged Epic spec already decides. The PO approves each one with a `Decision` reply on the issue. The finding is then refined under the catch-all Feature, with no spec change.
- The sort entry names the merged spec and the decisions that decide the content, and links the PO's reply.
- `scripts/refine-check` reads the linked comment. It passes `catch_all_sort` only when the comment is on the same issue, the PO's account wrote it, and it starts with `Decision`. When the comment cannot be read, the check fails.
- E2 names the one-off. The one-off's criteria serve an F1 criterion of the catch-all Feature, and that criterion serves E2 (ADR-009 item 3), so no ADR changes. The catch-all Feature #538 is re-refined.
- M9 stays as written: an ADR or a spec never changes as allowed maintenance. A one-off that changes an ADR or an Epic spec is a PO merge and carries the E7 record.

**Rejected:**
- A one-off for any finding the PO approves — new behaviour would enter through a reply on a blocker, not through a spec PR (ADR-008 item 5, ADR-009 item 5).
- An exception for #787 alone — the next decision document that a merged spec decides would need another scope change of this spec.
- The one-off's criteria trace to the deciding spec's decisions, with an ADR-009 amendment — it needs a separate ADR PR, and #787 would wait for it too.
- The check passes on a link in the sort entry alone — a session could write the entry without a real reply from the PO.
- Move the ADR-012 amendment to a Feature criterion of Epic #518 (option b in both blockers on #787) — it needs a spec PR for #518 and makes the refinement of #522 and #524 stale (ADR-009 item 7).
- A maintenance class for an ADR change that a merged spec names (#787's first blocker, option c) — it relaxes M9 for every Epic, with no PO approval per issue.

### The PO is told to continue the draft, not to start a manual `/implement` (E9) — 2026-12-05

Second scope change of 2026-12-05. It answers the second decision blocker on #724 with option b (the PO's reply `Decision B`, 2026-12-05), after the PO's reply `Decision b` of 2026-12-04 kept the rule that a manual session gets no merge-owner marker. It records the PO's choice in this session that the change gets its own Epic criterion. No earlier decision is reversed.

Problem (#724): a head pushed by a manual `/implement` session has no merge-owner marker, so the dispatcher blocks it (merge-owner-missing) and the PO must merge it as a Merge Takeover, as on PR #722. The dispatcher already continues a stopped draft itself (#578, Feature #560 F1.8): after the PO's `/unblock` when a dispatcher `/implement` session failed, and after `CONTINUE_DRAFT_AFTER_MINUTES` with a green check after a silent stop. The Merge Takeover text and the blocker do not say so, so the PO starts a manual session where the dispatcher could have continued.

**Chosen:**
- The Merge Takeover text in `docs/TAKEOVER-RULES.md` and `docs/MERGE-POLICY.md` and the merge-owner-missing blocker in `scripts/dispatcher-invoke.sh` tell the PO to reply `/unblock` and let the dispatcher continue the draft, where that flow applies, instead of starting a manual `/implement`.
- The Merge Takeover stays the path for a head the dispatcher does not own. The rule "A head pushed by a human or a manual session gets no marker" stays.
- A new Epic criterion E9; a Feature under this Epic delivers it and closes as usual. #724 is a story of that Feature.

**Rejected:**
- The dispatcher accepts a merge-owner marker from the PO's account (#724 first blocker, option a) — rejected by the PO on 2026-12-04; it widens who may write merge-owner evidence.
- Close #724 as not planned (#724 second blocker, option a) — the PO chose to change the text so the PO is pointed to the existing flow.
- No Epic criterion, only a scope line with the story under the catch-all Feature — the story would have no criterion to trace to, which stopped `/refine 724`, and M9 keeps a change to `docs/MERGE-POLICY.md` out of allowed maintenance.

### One commit identity for dispatcher sessions (E10) — 2026-12-05

Second scope change of 2026-12-05. It answers the decision blocker on #732 with option a (the PO's reply `Decision A`, 2026-12-05), with the PO's choices in this session of the identity and of an Epic criterion. No earlier decision is reversed.

Problem (#732): no script or workflow sets git's user name or email for the Claude Code session the dispatcher starts. On 2026-12-01 the `/implement #712` session (PR #728) found its first commit had no author, then ran `git config` and committed again: 2 of its 41 tool calls. Every `/implement` session on a fresh runner pays the same. No merged spec, ADR or `docs/*.md` rule says which author a dispatcher session's commits carry.

**Chosen:**
- The dispatcher workflow sets git's user name to `hpw-automation[bot]` and email to `359569321+hpw-automation[bot]@users.noreply.github.com` once, before any session it starts. It is the author of the repository's merged automation commits and the App's account (2026-11-21).
- A test checks that the workflow sets it before the session starts. `docs/DISPATCHER-CONFIG.md` describes it.
- A new Epic criterion E10; a Feature under this Epic delivers it and closes as usual. #732 is a story or bug of that Feature.

**Rejected:**
- Sessions keep setting their own identity (#732 option b) — every session on a fresh runner keeps paying for it.
- The Tech Lead chooses the identity — it is the author the PO sees on every automation commit, so the PO chose it.
- The rule under the account Feature #633 (E4), with no new criterion — E4 measures API rate-limit failures, not commit authors, and #633 would be re-refined for an unrelated change.

### Run-log lines are allowed maintenance (M11) — 2026-12-05

Scope change. It answers the decision blockers on #641 (the PO's reply `Decision a`, 2026-11-28) and #717 (the PO's reply `Decision a`, 2026-12-04), with the PO's choice in this session to cover both with one class. It adds M11 to the list of "Allowed maintenance and where the line goes — 2026-11-13". The rest of that entry stands, the general line included: M11 is the one place where a described log line may change without the PO.

Problem: #641 wants a log line that names the merge gate that stopped a PR; #717 wants a log line for each tool call, with the turn count, while a Claude Code session runs (`docs/DISPATCHER-CONFIG.md` describes those lines as printed after the session). Neither fits M1–M10, so each reached the PO as a decision blocker. No script or command in the repository reads the run log (checked 2026-12-05: no code reads Actions job logs); people and agents read it to explain what happened.

**Chosen:**
- **M11** A new or changed line in the dispatcher's or board-status's run log that only explains what happened — allowed, when all of these hold: no script or command reads the line; the board status text and values, exit codes, flags, JSON output and comments on GitHub stay the same; and the `docs/*.md` text that describes the line changes in the same PR. M9 still applies.
- One class covers both #641 (a new line) and #717 (lines that are described today and now come during the session). Both are refined under the catch-all Feature as M11, with no new Epic criterion; E2 covers them.

**Rejected:**
- M11 only for new lines, with #717 as its own criterion and Feature — not chosen by the PO; a change to a described log line carries the same low risk as a new one when no script reads it.
- A criterion for each log line — each would cost a spec PR for a change no one can break.
- Keep log lines with the PO — every diagnostic line would wait for a decision blocker.
- M11 also for command output, exit codes or JSON — those are contracts that scripts and the PO depend on (the general line).

### The refinement names the PO merge of a decision-document PR (E7) — 2026-12-05

Scope change. It answers the decision blocker on #484 with option a (the PO's reply `Decision A`, 2026-12-04) and records the PO's choice in this session that `scripts/refine-check` checks the record. No earlier decision is reversed.

Problem (#484): the refinement of #319 put an ADR-012 change in the story's scope without saying who merges the PR. ADR-011 item 5 says the PO merges every PR that changes an ADR or an Epic spec, also a mixed PR, and `/merge` refuses it. PR #480 stopped with a `Type: external` blocker until the PO merged it by hand.

**Chosen:**
- `/refine-story`, `/refine-task` and `/refine-bug` record, for an issue whose scope changes `docs/decisions/ADR-*.md` or `specs/<number>-*/`, either that the PR is a PO merge (ADR-011 item 5) or that the decision-document change goes in its own PR.
- `scripts/refine-check` fails a refinement of such an issue that has no record.
- The dispatcher and `/merge` do not change: a refused `/merge` still ends in the blocker it posts today.
- A Feature under this Epic delivers it and closes as usual, so E7 can be verified. #484 is a story or task of that Feature.

**Rejected:**
- The dispatcher also treats such a story as a PO merge from the start (#484 option b) — a larger change to the merge step and `docs/DISPATCHER-CONFIG.md`; it can follow as its own finding.
- No change (#484 option c) — the PO chose to remove the surprise at refinement.
- The record without a check in `scripts/refine-check` — cheaper, but the record can be forgotten, which is the problem #484 found.
- Keep it a catch-all task with no spec change — it adds a rule to the refine commands, which is new behaviour no M class covers.

### An open PR keeps its board status under a stale refinement; the session gate stays (E8) — 2026-12-05

Scope change. It answers the decision blocker on #698 with option b (the PO's reply `Decision B`, 2026-12-04) and records the PO's choice in this session that the session gate stays. No earlier decision is reversed.

Problem (#698): `docs/PROJECT-STATUS.md` (Not refined, Precedence step 6 and its notes, #460) makes an issue with a stale refinement show Not refined even with an open PR. Every scope change to this standing Epic makes all its open children stale, so their PRs vanish from In implementation, In review and Mergeable on the board, as #661 did with PR #696 on 2026-11-29.

**Chosen:**
- A story, task or bug with an open linked PR shows the PR's status (In implementation, In review, Mergeable) when its refinement is stale. `src/headless_pr_workflow/dispatcher/status.py` and `docs/PROJECT-STATUS.md` change to match.
- The session gate stays as Feature #460 criterion F2.7 and `docs/DISPATCHER-CONFIG.md` → Stale spec record describe it: no fix round, conflict round, `/review` or `/merge` starts until the issue is re-refined. The scheduler already chooses the re-refinement of such an issue first.
- A Feature under this Epic delivers it and closes as usual, so E8 can be verified. #698 is a story or bug of that Feature.

**Rejected:**
- Keep the documented rule (#698 option a) — the board hides the real step of a PR that is in flight.
- A scope change makes only the issues it touches stale (#698 option c) — needs a new way to decide what a spec change touches.
- Only fix rounds wait, and `/review` and `/merge` run on a stale refinement — it fits ADR-009 item 7's wording, but it changes F2.7 of the closed Feature #460 (Epic #306), a larger change.
- No session gate at all — conflicts with ADR-009 item 7 (re-refine before any further implementation).

### Closed work refined before criterion ids is skipped, not only work closed before 2026-10-01 — 2026-12-04

Scope change. It records the PO's decision of 2026-12-04 on #759 and the PO's choices in this session. It replaces the cut-off part of "Closed work from before ADR-009 is skipped by the criteria check — 2026-11-28" (the closed date 2026-10-01 and "issues closed on or after that date are checked in full"). The rest of that entry stands: the Epic body's coverage table is the trace, and a Feature under this Epic delivers the rule.

Problem (#759): after #615 (PR #758), `scripts/criteria-check --epic 160` on `main` at `7de67e0` still reports 378 findings (was 603). The 2026-10-01 date is not when criterion ids started: ADR-009 is dated 2026-09-28, but the refinement commands began writing `Criterion prefix:` lines and `AC <n> serves F<k>.<m>` phrases on 2026-11-07 (commits `ba35b56`, `04fd9da`). Issues refined in between have no ids, for example #417 (created 2026-11-01). Measured in this session: all 376 findings on issues fall on closed issues created before 2026-11-07 that carry no ids in the form the check reads (#314 and #322 use the older "Each criterion serves F308.1" wording, which the check does not read). The other 2 findings are E6 and E7 reported as not covered. Their coverage-table rows in #160 name such issues (E6: #289, #314, #315, #316, #318, #308; E7: #268, #264, #417, #408), and every issue they name is closed, so under the new rule the table traces them.

**Chosen:**
- `scripts/criteria-check` skips a closed issue that was created before 2026-11-07 and carries no criterion ids in the form the check reads: no `Criterion prefix:` line on a Feature, no `AC <n> serves F<k>.<m>` phrase on a Story, Task or Bug.
- Open issues are checked in full, as before. An open old issue gets its ids at its next refinement (ADR-009 item 7).
- Issues created on or after 2026-11-07, and old issues that carry criterion ids, are checked in full.
- E5 is verified by `scripts/criteria-check --epic 160` exiting `0` on `main` and `/verify-closure 160` reporting its coverage check as passed.
- ADR-018 changes to match, in a separate decision-document PR the PO merges (see Dependencies).

**Rejected:**
- Keep the closed date 2026-10-01 — #160 keeps 378 findings and cannot pass `/verify-closure`, and the same holds for other Epics refined in October and early November.
- Skip every closed issue with no criterion ids, whatever its date — a newer issue that lost its ids by mistake would be skipped without a finding (the reason the table with no cut-off was rejected on 2026-11-28).
- Skip every closed issue created before 2026-11-07, with or without ids — old issues that do carry ids would no longer be checked.
- Skip open issues too — an Epic could pass the check while old work without a trace is still open.
- E5 verified by no finding on skipped issues only, with the remaining findings listed — it would not show that an old Epic can pass.
- E5 verified by #160, #306 and #418 all exiting `0` — the strongest proof, but E5 would wait on three Epics' clean-up.
- Retro-fit the old issues with criterion ids — rejected on 2026-11-28, not reopened.

### The Codex allowance is read outside the sandbox and passed on as a file — 2026-11-29

Scope change. It answers the decision blocker on #639 with option a (the PO's reply `Decision a`, 2026-11-28) and records the PO's decision of 2026-11-21 from the test session on #639. No earlier decision is reversed.

Problem (#639): `CODEX_ALLOWANCE_COMMAND` is a hook the PO must write and the repository has no reader, so `scripts/codex-eligibility.sh` answers `allowance-unreadable` and no Codex worker can start. In the Codex sandbox on the PO's Windows laptop (Codex CLI 0.171.0) the reader fails: `codex` is not on `PATH`, and a copy of `codex.exe` answers `codex account authentication required to read rate limits`, also with the network open. The same reader works outside the sandbox.

**Chosen:**
- A script in the repository reads the allowance from `codex app-server` over stdio (`account/rateLimits/read`) outside the sandbox and writes it to a file with a timestamp. A scheduled job on the PO's computer runs it every few minutes.
- `CODEX_ALLOWANCE_COMMAND` is a small command that prints that file in the JSON the hook contract names. The Codex session only reads a file.
- A file older than a maximum age is unreadable: the hook answers `allowance-unreadable` and exits non-zero, which keeps the fail-closed behaviour of ADR-012. A change of shape in the `app-server` answer also exits non-zero.
- The script never calls `account/rateLimitResetCredit/consume`, which spends a reset credit.
- The repository gets a test with a fake `app-server`, and `docs/DISPATCHER-CONFIG.md` names the reader as the example for `CODEX_ALLOWANCE_COMMAND`, with the full Git Bash path (#638) and how the scheduled job is set up on Windows.
- A Feature under this Epic delivers it and closes as usual, so E6 can be verified. #639 is a story of that Feature.
- The maximum age and the scheduling interval are the Tech Lead's to set (see Delegated to the Tech Lead). The PO decided the principle: a file that is too old is unreadable.

**Rejected:**
- Do not build it, the reader stays on the PO's computer outside the repository (option b) — every Codex eligibility check would keep answering `allowance-unreadable` for anyone without the PO's private script.
- Run the reader inside the sandbox — it fails there (authentication error), and the cause is not known.
- A stale file is still used — it breaks ADR-012's fail-closed rule, which would need its own ADR change.
- Give the Claude allowance reading the same treatment now — not chosen; it is a separate finding if it is needed.
- Keep it a catch-all story with no spec change — it adds a script, a file and a rule, which is new behaviour that no M1–M10 class covers.

### Closed work from before ADR-009 is skipped by the criteria check — 2026-11-28

Scope change. It answers the decision blocker on #615 with option a (the PO's choice in this session). No earlier decision is reversed. ADR-009 item 3 (criteria traced to their parent) is amended for closed work before the cut-off; the amendment comes in a separate ADR PR (see Dependencies).

Problem (#615, 2026-11-20): `scripts/criteria-check --epic 160` reports 603 findings, nearly all on Features and stories closed before ADR-009 introduced criterion ids, so `/verify-closure 160` cannot pass. The same is likely for #306 and #418.

**Chosen:**
- `scripts/criteria-check` skips issues closed before 2026-10-01, the date ADR-009 introduced criterion ids. Open issues and issues closed on or after that date are checked in full.
- For the Epic criteria that skipped issues delivered, the trace is the Epic body's coverage table (for example E2 by #288, #290, #324). `/verify-closure` accepts it as the trace and checks that each Feature the table names is closed.
- A Feature under this Epic delivers the rule and closes as usual, so E5 can be verified at its closure. #615 is a story of that Feature.

**Rejected:**
- Accept the Epic body's table with no cut-off (option b) — it would also hide a missing trace on work refined after ADR-009.
- Retro-fit the closed issues with criterion ids (option c) — hundreds of closed issues edited, and the Epic criteria would need a human mapping.
- A documented exception for a list of issues (option d) — the list changes without a rule and can drift.
- The PO confirms each criterion at closure instead of the table — not chosen; the table already records the delivery.
- Keep it a catch-all bug with no spec change — it changes how closure is verified (ADR-009 item 3, `specs/README.md`), which is a product decision (M1–M10).

### The board stays on `PROJECT_TOKEN`, the App takes the rest — 2026-11-27

Scope change. Replaces the board part of "Own account for the automation: a GitHub App — 2026-11-21" (its board write, and its App permission "board (project) write"). The rest of that entry stands. That entry said that if the App cannot write the board, the PO decides again by a scope change. This is that decision.

Evidence: the App token proof (#664, run 45903090636, 2026-11-26) printed `board-read: refused` and `board-write: refused` with `no Projects v2 board is visible on LauraMardones/headless-pr-workflow`, and `branch-protection: ok` and `review-requests: ok`. On 2026-11-27 the PO accepted the App's new Projects permission, confirmed the board is linked to the repository, and ran the proof again: the same result.

**Chosen:**
- Every read and write of the Projects v2 board runs with `PROJECT_TOKEN`: board-status, and the dispatcher's reads of the work in flight and its board writes.
- Everything else runs under the App, as decided on 2026-11-21: the sessions the dispatcher starts (git pushes included), the merge gate's reads (branch protection, review requests) and the dispatcher's other GitHub calls.
- The saving is smaller than the 2026-11-21 decision expected: the board reads still spend `PROJECT_TOKEN`'s calls. E4 is reworded to measure a lower failure share, not none.

**Rejected:**
- Fix the App's access and re-run the proof — done twice, same result.
- Move the project to an organization — not chosen. It stays a possible later scope change.
- A bot account with its own token — rejected on 2026-11-21, not reopened.
- Keep E4 as "no failed run in a week" — it may not hold while the board reads share the limit with the PO's sessions.
- Remove E4 — the account change would have no measure of use.

### Own account for the automation: a GitHub App — 2026-11-21

Scope change. Reconfirms and extends the PO's answer on #626 (option b, `/unblock`, 2026-11-21). No earlier decision is reversed.

**Chosen:**
- The dispatcher, board-status and the sessions the dispatcher starts run under their own GitHub App, not `PROJECT_TOKEN`. `PROJECT_TOKEN` stays with the PO's own sessions. Reason: they share its 5000 calls per hour, and 11 of the last 40 dispatcher runs failed on the limit (#626, 2026-11-21).
- Sessions the dispatcher starts use the App's token for everything they do, git pushes included.
- The App's permissions: repository access (what the automation does today), board (project) write, and administration read, so the merge gate can read branch protection. The gate is not weakened: it still reports `checks=fail(required-unavailable)` when the read fails.
- Board write is not proven for a user-owned project. The Tech Lead proves it with a test call. If the App cannot write the board, this decision is not worked around: the PO decides again by a new scope change.
- `docs/DISPATCHER-CONFIG.md` and ADR-012 change to match, in a separate PR the PO merges (see Dependencies). The spec PR cannot carry them: a spec PR changes only the spec folder, and ADR-011 item 1.

**Rejected:**
- Keep `PROJECT_TOKEN` and only read less (#626 option a) — the limit stays shared with the PO's sessions, so a failure is rarer but still possible. Reading less still happens, as a Tech Lead task in #626 that needs no spec.
- A bot account (a second user with its own token) — #626 option b named it next to the App; the PO chose the App.
- The App for everything except board writes, which stay on `PROJECT_TOKEN` — board-status also failed on the limit, so it is a weaker fix.
- Moving the project to an organization now — not chosen. It is a possible later decision if the board-write proof fails.
- Changing the 5-minute dispatcher schedule — intentional (#626), not part of this decision.

### The standing exception is the constants in the catch-all module — 2026-11-13

**Chosen:** The dispatcher's closure notifications and `/verify-closure` skip this Epic and its catch-all Feature by the constants in `src/headless_pr_workflow/catch_all.py` that #516 and #517 also use. A second Feature under this Epic delivers the exception and closes as usual.
**Rejected:** A `standing` label on the Epic and the Feature — general enough for more standing Epics, but there is one. A list in the dispatcher configuration — it changes without a PR and can drift from the constants. A scope change to #504 so that #515 delivers it — #515 is the closure list, a different change.

### Priority P1 — 2026-11-13

**Chosen:** `prio:P1`. Maintenance is paid as it is found. The scheduler ranks candidates by Epic priority first, so catch-all work goes ahead of every P2 Epic. Among P1 Epics it loses ties to those whose specs merged earlier (#160, #306, #518).
**Rejected:** P2 — this spec merges after #418, #504 and #519, so catch-all work would come last among P2. P3 — catch-all work would run only when no other Epic has work. A reserved share of the ready buffer — a scheduler change, and catch-all issues taking buffer slots is what pays the debt at once.

### No milestone — 2026-11-13

**Chosen:** No milestone.
**Rejected:** M6 Autonomous Execution — a standing Epic would keep M6 open for good. A dedicated standing milestone — a milestone that never closes, for one Epic.

### English term "catch-all" replaces "slask" — 2026-11-13

**Chosen:** "catch-all": the catch-all Epic, the catch-all Feature, a catch-all issue, and the module `src/headless_pr_workflow/catch_all.py`. Spec #504 keeps "slask" as merged, and this spec maps the two words once. The Tech Lead renames the titles and bodies of #504 and #513 to #517 when refining them. The folder and branch slug keep `slask`, since a slug does not change once pushed.
**Rejected:** Keeping "slask" — a Swedish word in an English repository. "inbox" — work is refined and implemented there, not only held. "triage" — collides with the sort step (#514). "backlog" — collides with `PO status: Backlog`. "KTLO" or "sustaining" — jargon, and it does not cover findings that wait for the PO.

### Allowed maintenance and where the line goes — 2026-11-13

**Chosen:** A catch-all finding is allowed maintenance only if the fix changes no behaviour that a merged spec, an accepted ADR or a `docs/*.md` rule describes, or restores behaviour one of them already describes. A change to a command's output, exit codes, flags or contract counts as behaviour. Anything else reaches the PO as spec #504 describes. Applied to the kinds of finding expected:

- **M1** A bug that breaks an acceptance criterion of a closed Epic's merged spec — allowed (spec #504, 2026-11-08).
- **M2** A bug that breaks a rule in an accepted ADR or a `docs/*.md` rule that no open Epic owns — allowed.
- **M3** Flaky or broken tests, and test infrastructure — allowed.
- **M4** Documentation that contradicts an accepted ADR, a merged spec, or code that follows them — allowed; the documentation is corrected.
- **M5** Documentation that contradicts code when no ADR or spec settles which is right — to the PO.
- **M6** Patch and minor updates of dependencies and GitHub Actions — allowed.
- **M7** Major updates and new dependencies — to the PO.
- **M8** Refactoring — allowed only as part of the fix of an allowed finding that needs it; a refactoring on its own goes to the PO.
- **M9** Any change to `docs/MERGE-POLICY.md`, `docs/required-check-policy.json`, the approval gate, an ADR or a spec — never allowed, whatever M1–M8 say.
- **M10** A security fix that needs a major update — to the PO, as M7.

**Rejected:**
- A list of kinds without the general line — every kind not listed would need interpretation in refinement.
- M8: every refactoring allowed — at P1 it has no natural bound, "no behaviour change" cannot be checked before the work is done, and a broad refactoring holds back other stories through the scheduler's file-overlap rule. Every refactoring to the PO — a refactoring that an allowed fix needs would block that fix.
- M10: a security exception to M7 — catch-all work still queues behind the P1 Epics, so it saves little time, a major update is the change most likely to break CI, and the agent itself would judge what counts as a security fix. Fixes inside the pinned major version (`@v4`) already arrive with the moving tag.

### No periodic maintenance round for now — 2026-11-13

**Chosen:** No periodic or counted trigger for maintenance work. Refactorings and other findings that are not allowed maintenance reach the PO as spec #504 describes; the PO batches them by leaving the decision blockers unanswered until it suits, or by taking them at Epic closure (#504 E3), and starts a maintenance Epic with `/spec` when the list grows. An unanswered decision blocker is not refined and takes no ready-buffer slot.
**Rejected:** A maintenance round every fifth Epic or every third month, whichever comes first — a counted or timed trigger needs scheduler logic and stored state (ADR-010), and agents have no context-switch cost that batching the work would save. Letting refactorings wait without a decision blocker — changes spec #504's rule that every other finding reaches the PO as a decision blocker.
**Revisit:** if unanswered refactoring decision blockers grow many, or often stay open longer than one Epic, consider a periodic maintenance round as a scope change.

## Checked Against

### Shared M1 decision — 2027-01-01

- ADR-008 through ADR-011, `docs/ROLES.md` and `docs/PROJECT-STATUS.md` agree with a PO-merged scope change, criteria traced to E2 and no change to status or unblock rules.
- Spec #504 E2, Epic #530’s delegation of classification, the maintenance decision of 2026-11-13, the container and sort decisions of 2026-12-13 and the evidence decisions of 2026-12-31 agree with #538 F1.2–F1.4 and #1161 F17.1–F17.5. Interpretation stays with the Tech Lead. No new criterion or evidence duty for #1161.
- `docs/REFINEMENT-PIPELINE.md`, `.claude/commands/catch-all-sort.md` and `scripts/refine-check` preserve the required order but currently provide no executable M1 comparison. The separate delivery fills this gap at sort time. Checking an entry remains downstream.

### Fewer interruptions — 2026-12-31

- Epic #530 and its 2026-12-06 and 2026-12-13 decisions — the new entries above supersede the individual approval, delivery and reminder rules. E13 keeps its separate step. E15 and M1–M11 still take precedence. E12 permits changes to the existing sort criteria.
- Spec #504 E2 and its “Anything else” rule would require a blocker even for settled work. Under #530's 2026-12-13 container decision, #530 owns later sorting changes. The exception applies only to fully decided findings. #504 stays unchanged.
- ADR-008 item 5, ADR-009 items 3–5 and 7, ADR-011 items 1 and 5 — placement grants no scope. Criteria still trace through #538 to E2. Refinement still blocks on gaps or conflicts and records clarifications on the issue. Re-refine affected work after a spec change. The PO personally merges decision documents. No ADR change.
- ADR-010 and `docs/ROLES.md` — only the scheduler derives board status. The Tech Lead applies existing decisions.
- `docs/REFINEMENT-PIPELINE.md`, `.claude/commands/catch-all-sort.md` and `scripts/refine-check` currently require a PO reply for a one-off. Implementation must align those contracts with E2 and the delivery of decision blockers with E14 and E16. This spec changes no running checks.

- 2026-12-26 (E3 evidence) — the decision "The standing exception is the constants in the catch-all module" (2026-11-13): no conflict; only the evidence changes. ADR-008 item 5: the change comes as a spec PR. The container rule and the fixed criteria list (E12): no conflict; no criterion or Feature is added.
- 2026-12-26 (E3 evidence) — Feature #539, F2.1: conflict in its **Verified by**, which requires "the dispatcher log at this Feature's closure". Not changed here. Resolved by a re-refinement of #539 after this spec PR merges (Dependencies).
- 2026-12-26 (E3 evidence) — `closure_decision` in `src/headless_pr_workflow/dispatcher/notify.py`, `notify_closure_if_complete` in `scripts/dispatcher-invoke.sh`, `tests/test_dispatcher_notify.py`, `tests/test_verify_closure_command_catch_all.py` and `docs/DISPATCHER-DECISIONS.md` (`closure_notify`), read on `main` at `2bcdc15`: no conflict. No code change is needed for the new evidence.
- 2026-12-21 — Epic #530’s 2026-12-13 decision to use #699 as the first case conflicts with its actual move to F4.1. The PO's decision on #911 supersedes that evidence requirement only. ADR-008 item 5 and ADR-009 items 5–6 apply. The spec PR records the change and Feature breakdown remains just in time. ADR-010 and ADR-011 require no change.
- `docs/REFINEMENT-PIPELINE.md` → Catch-all sort and `scripts/refine-check` currently skip the sort check after a move. Feature #911 must demonstrate both outcomes for an unrefined target under E15.

- `specs/README.md` → Definition of Ready ("an outcome the PO can verify at Epic closure") and ADR-008 item 2 — conflict in wording: this Epic never closes. Resolved: each criterion is verified at a closure the PO confirms, #504's or the second Feature's. No change to `specs/README.md`.
- ADR-008 items 3, 5 and 7 — no conflict. The Epic issue was created before the spec file, scope changes only by spec PR, and the Epic issue is an index.
- ADR-009 item 3 (criteria traced to their parent) — no conflict. The catch-all Feature's criteria serve E1 and E2, the second Feature's serve E3. Catch-all stories trace to the catch-all Feature's criteria, bounded by M1–M10.
- ADR-009 item 4 (refinement makes no product decision) — no conflict. The line under Decisions makes the classification mechanical, and every finding outside it reaches the PO.
- ADR-009 item 7 (re-refinement after a scope change) — no conflict. Consequence: each scope change to this spec makes every refined catch-all issue stale, and the Tech Lead re-refines them.
- ADR-010 (status from facts, deterministic scheduling) — no conflict. P1 uses the scheduler's existing ordering, and no periodic trigger with stored state is added.
- ADR-011 (decision documents approved by the PO's merge) — no conflict. The PO merges this spec, and M9 keeps decision documents out of the catch-all.
- Spec #504 decisions of 2026-11-08 and 2026-11-09 — no conflict. M1 restates the closed-Epic bug decision, the allowed-maintenance list is written here as #504 decided, and "slask" is mapped to "catch-all".
- `.claude/commands/verify-closure.md` (evaluates any Epic or Feature it is given) — conflict. Resolved: the second Feature makes it refuse this Epic and its catch-all Feature.
- `scripts/dispatcher-invoke.sh` (`feature_closure_confirmation` and `epic_closure_approval` when every story or Feature is Done) — conflict. Resolved: the second Feature exempts this Epic and its catch-all Feature.
- `src/headless_pr_workflow/dispatcher/facts.py` and `scheduler.py` (`no-parent`, `no-feature`, Epic priority first, one ready buffer across Epics) — no conflict. Catch-all issues carry `Parent epic:` and `Feature group:`, and P1 follows the existing sort key.
- ADR-012 (Consequences: the session "holds `PROJECT_TOKEN`… until a narrower credential exists"), `docs/DISPATCHER-CONFIG.md` (GitHub Token — `PROJECT_TOKEN`; token of each step in a session; board status), ADR-013 and ADR-014 (the transport uses the token `gh` already uses, `PROJECT_TOKEN` in the workflow) — conflict. Resolved: the account decision (2026-11-21) supersedes that rule. A separate PR the PO merges changes ADR-012 and `docs/DISPATCHER-CONFIG.md`, and ADR-014's wording if needed (see Dependencies). Until it merges, the documents still name `PROJECT_TOKEN`.
- ADR-011 item 1 and the Definition of Ready — conflict with the PO's wish to change `docs/DISPATCHER-CONFIG.md` and ADR-012 in this spec PR. Resolved: a spec PR changes only the spec folder, so those changes go in a separate PR.
- ADR-011 item 5 — no conflict. Merges by the App's account are visible as a different account from the PO's, which makes the PO's own merge easier to tell apart. No change decided.
- `docs/MERGE-POLICY.md` and M9 — no conflict. The App's administration read keeps the merge gate whole; no gate is changed.
- #626 (`## Decisions`, 2026-11-21) — consistent. It records option b and keeps #626 blocked until this spec merges. Reading less (its ideas 2 and 3) stays a Tech Lead task.
- ADR-009 item 7 — no new consequence beyond the one already stated: #626 and any refined issue it affects are re-refined after this spec merges.
- Scope change of 2026-11-27: `docs/DISPATCHER-CONFIG.md`, ADR-012, ADR-014 and `.github/workflows/dispatcher.yml`, `board-status.yml` — conflict with the 2026-11-21 plan that board-status moves to the App. Resolved: the board stays on `PROJECT_TOKEN`; the decision-document PR names `PROJECT_TOKEN` for the board and the App for the rest. No ADR is superseded by this spec PR.
- #633 and its stories #664 and #665 (`Parent epic: #530`) — conflict. #665 ("The board writers run with the App's installation token") no longer matches the scope, and F3.2, F3.6 and F3.9 are narrowed. Resolved: the Tech Lead re-refines #633 and re-scopes or closes #665 after this spec merges (ADR-009 item 7).
- ADR-011 item 1 — no conflict. This PR changes only the spec folder.
- Scope change of 2026-11-28: ADR-009 item 3 (a criterion without a parent is not allowed; criteria traced on three levels) and `specs/README.md` → Definition of Ready — conflict for closed work before 2026-10-01. Resolved: the criteria check skips it and the Epic body's coverage table is its trace. A separate ADR PR the PO merges amends ADR-009 (ADR-011 item 1); until it merges, the ADR still reads as before.
- `scripts/criteria-check` and `.claude/commands/verify-closure.md` — conflict: both treat a missing criterion id as a finding. Resolved: the Feature that delivers the closure rule changes both.
- M1–M10 and M9 (this spec) — no conflict. #615 is not allowed maintenance, because it changes how closure is verified; it reached the PO as a decision blocker, and M9 keeps the ADR change in a decision-document PR.
- #615 (`## Blocked Declaration`, 2026-11-27) — consistent. Option a, with the PO's cut-off and trace source.
- ADR-009 item 7 — consequence: #615 and any refined issue it affects are re-refined after this spec merges.
- Scope change of 2026-11-29: ADR-012 (fail-closed allowance) — no conflict. A missing, malformed or too old file answers `allowance-unreadable`, which is the fail-closed answer. No ADR changes.
- `docs/DISPATCHER-CONFIG.md` (Eligibility command, `CODEX_ALLOWANCE_COMMAND` "is a hook the PO must write") — conflict. Resolved: the Feature that delivers the reader changes the text to name the reader as the example. No ADR is superseded, so no ADR PR is needed.
- `scripts/codex-eligibility.sh` — no conflict. It already answers `allowance-unreadable` when the hook gives nothing; the new hook only fills the gap.
- M1–M10 and M9 (this spec) — no conflict. #639 is not allowed maintenance, because it adds a script, a file and a staleness rule (new behaviour); it reached the PO as a decision blocker.
- #639 (`## Blocked Declaration`, 2026-11-27, and the finding comment of 2026-11-21) — consistent. Option a with the PO's decision of 2026-11-21.
- ADR-009 item 7 — consequence: #639 is re-refined after this spec merges.
- `docs/ROADMAP.md` milestones and `scripts/refine-check` — no conflict. `scripts/refine-check` does not check a milestone.
- Scope change of 2026-12-04: ADR-018 Decisions 1 and 2 (skip issues closed before 2026-10-01; check issues closed on or after it in full) — conflict. Resolved: a separate decision-document PR the PO merges changes them to the new rule (ADR-011 items 1 and 5); until it merges, ADR-018 reads as before. ADR-018 Decisions 3 and 4 (the coverage-table trace; ADR-009 item 3 for all other work) — no conflict.
- `scripts/criteria-check`, `.claude/commands/verify-closure.md`, `docs/REFINEMENT-PIPELINE.md` and `specs/README.md` — conflict: they name the closed date 2026-10-01. Resolved: the Feature that delivers the closure rule changes them.
- Feature #693 (F4, open; its F4.1 names the 2026-10-01 cut-off, and its Out of Scope excludes making `/verify-closure 160` pass) — conflict. Resolved: the Tech Lead re-refines #693 after this spec merges (ADR-009 item 7).
- M1–M10 and M9 (this spec) — no conflict. #759 is not allowed maintenance, because it changes how closure is verified; it reached the PO, and M9 keeps the ADR change in a decision-document PR.
- #759 (`Found under: #160`, the PO decision of 2026-12-04) — consistent, with the creation date 2026-11-07 as the PO's choice of what "refined before criterion ids" means.
- ADR-009 item 7 — consequence: #759 and #693 are re-refined after this spec merges.
- Scope change of 2026-12-05: "Allowed maintenance and where the line goes — 2026-11-13" (the general line: "A change to a command's output … counts as behaviour") — conflict for #717, whose tool lines `docs/DISPATCHER-CONFIG.md` describes as printed after the session. Resolved: M11 is the PO's exception for run-log lines only, with the doc changed in the same PR; command output, exit codes, flags and JSON stay behaviour.
- `docs/DISPATCHER-CONFIG.md` (Session log lines; the `[STATUS]` line of a PR whose gates do not all pass) — conflict. Resolved: the M11 fixes for #641 and #717 change the text that describes their lines. It is not an M9 document.
- M9 — no conflict. M11 changes no ADR, spec, merge policy, required-check policy or approval gate.
- Scripts and commands that read the run log — none found (no code reads Actions job logs, 2026-12-05). M11 holds only while that is true for the line changed.
- ADR-011 items 1 and 5 and `.claude/commands/merge.md` — no conflict. E7 names the PO merge earlier; who merges and `/merge`'s refusal do not change.
- `.claude/commands/refine-story.md`, `refine-task.md`, `refine-bug.md` and `scripts/refine-check` — conflict: none asks for or checks a PO-merge record. Resolved: the Feature that delivers E7 changes them.
- ADR-009 item 4 (refinement makes no product decision) — no conflict. The record states a rule ADR-011 already makes; it decides nothing new.
- `docs/PROJECT-STATUS.md` (Not refined: "A stale issue shows Not refined even with an open linked PR"; Precedence step 6; the note on #460) and `src/headless_pr_workflow/dispatcher/status.py` (`own_pr = not parented and bool(prs)`) — conflict. Resolved: the Feature that delivers E8 changes both.
- ADR-010 (status from facts) — no conflict. The status still comes from facts (the open linked PR and its gates); only the precedence changes.
- ADR-009 item 7 — no conflict. Re-refinement still comes before any further session on the issue.
- Feature #460 criterion F2.7 (Epic #306, closed), `docs/DISPATCHER-CONFIG.md` → Stale spec record and `scheduler.py` (a stale in-flight story is chosen for re-refinement) — no conflict. The session gate and the scheduler do not change.
- #484, #641, #698 and #717 (`## Decisions` on each, 2026-11-28 to 2026-12-04) — consistent with this entry.
- ADR-009 item 7 — consequence: this spec change makes every refined open issue under this Epic stale (#698's problem, until E8 is delivered). #641 and #717 are refined as M11 under the catch-all Feature; #484 and #698 move to the Features that deliver E7 and E8 at their re-refinement.
- Second scope change of 2026-12-05: `docs/MERGE-POLICY.md` (Merge Ownership, lines 184 and 201) and `docs/TAKEOVER-RULES.md` → Merge Takeover — conflict: they name only the Merge Takeover for a head with no dispatcher owner. Resolved: the Feature that delivers E9 adds the `/unblock` path where it applies. The rule that a manual session gets no marker stays.
- M9 — no conflict. A change to `docs/MERGE-POLICY.md` is never allowed maintenance, which is why #724 reached the PO and is in this spec. `docs/MERGE-POLICY.md` is not a decision document (ADR-011 item 1), so the story's PR needs no PO merge and no E7 record.
- `scripts/dispatcher-invoke.sh` (the merge-owner-missing blocker: "the PO follows docs/TAKEOVER-RULES.md → Merge Takeover for PR #<n>, or pushes a new head and posts /unblock") and `docs/NEXT-STEP-KINDS.md` (`dispatcher-merge-owner-blocker`) — conflict. Resolved: the Feature that delivers E9 changes the blocker's text and the doc that lists it.
- #578 (closed, PR #659), Feature #560 F1.8 and `docs/DISPATCHER-CONFIG.md` (the continue rules, `CONTINUE_DRAFT_AFTER_MINUTES`) — no conflict. E9 names that flow; it does not change it.
- `docs/DISPATCHER-CONFIG.md` (Token of each step in a dispatcher-started session; GitHub App — the account of the automation), `.github/workflows/dispatcher.yml` and `.claude/commands/implement.md` — no rule names a commit identity for a dispatcher session today (checked 2026-12-05). Resolved: the Feature that delivers E10 adds the step and its description.
- ADR-016 (GitHub App for the automation) and the account decision of 2026-11-21 — no conflict. The identity is the App's account; the token a session pushes with does not change.
- #724 and #732 (`## Decisions` on each, 2026-12-04 and 2026-12-05) — consistent with these entries.
- ADR-009 item 7 — consequence: this spec change makes every refined open issue under this Epic stale again. #724 and #732 move to the Features that deliver E9 and E10 at their re-refinement.
- Scope change of 2026-12-06: ADR-008 item 5 and ADR-009 item 5 (an answer that changes scope goes into a spec PR) — no conflict. A one-off adds no scope: a merged spec already decides its content, and the PO's reply only places it under the catch-all Feature.
- ADR-009 item 3 (a criterion without a parent is not allowed) — conflict for #787, whose criteria serve no Feature criterion. Resolved: E2 names the one-off, and the one-off's criteria serve an F1 criterion that serves E2. No ADR changes.
- ADR-009 item 4 (refinement makes no product decision) — no conflict. The PO approves each one-off; the refinement only records the approval.
- ADR-011 items 1 and 5 and E7 — no conflict. A one-off that changes an ADR or an Epic spec is a PO merge and carries the E7 record. This spec PR changes only the spec folder.
- M9 — no conflict. M9 does not change; a one-off is the PO's approval of one issue, not allowed maintenance.
- Spec #504 E2 and its sort decision ("Anything else becomes a decision blocker"; its Checked Against: a new criterion enters a spec only through a spec PR, never through the answer on the blocker) — no conflict. A one-off first reaches the PO as a decision blocker and adds nothing that a merged spec does not already decide. Spec #504 delegates how the sort marks each outcome to the Tech Lead.
- `.claude/commands/refine-story.md` and `refine-bug.md` → Catch-all sort, `docs/REFINEMENT-PIPELINE.md` → Catch-all sort, and `scripts/refine-check` (`catch_all_sort_check`: three outcomes, a pass only for M1, M2, M3, M4, M6 or M8) — conflict. Resolved: the work that delivers the one-off adds the fourth outcome and its check.
- `scripts/refine-check` (`MAINTENANCE_CLASSES` has no M11, checked 2026-12-06) — conflict with M11 (2026-12-05) and with F1.2 of #538, which name M11 as allowed. Not decided by this scope change; see Delegated to the Tech Lead.
- Feature #538 (F1.2 and F1.3 know three outcomes) — conflict. Resolved: #538 is re-refined after this spec merges (ADR-009 item 7).
- Spec #518 → Checked Against (the ADR amendment "has its own PO-merged PR tracked in #787") and its decisions A–D — consistent. They are the merged spec that decides #787's content.
- #787 (`## Decisions`, 2026-12-06, the PO's two `Decision a` replies) — consistent with this entry.
- ADR-009 item 7 — consequence: this spec change makes every refined open issue under this Epic stale again. #787 is re-refined as a PO one-off.
- Scope change of 2026-12-09: `docs/NEXT-STEP-KINDS.md` (`dispatcher-mid-cycle-blocker`: "run `/implement <n>` in Claude Code or Codex; then the PO replies /unblock") and `src/headless_pr_workflow/dispatcher/session_blocker.py` and `scripts/dispatcher-invoke.sh`, which post it — conflict with the widened E9. Resolved: the Feature that delivers E9 changes the blocker's next step and the doc that lists it.
- `src/headless_pr_workflow/dispatcher/in_flight.py` (`continue_reason`, `plan_in_flight`) and `conflict_round.py` (`conflict_round_rule`) — no conflict. The widened E9 names the existing continue flow (#578); it does not change when the dispatcher continues a draft.
- #589 (Epic #566; Blocked Declarations name the PO's next step) — no conflict. E9 changes only the wording of two next steps; #589's form stays.
- `docs/commands/dispatcher-scheduler.md` (step 2 "any Epic, Feature or story resumed after `/unblock`"; "Stories in implementation or in flight … refined only when it is stale") and `src/headless_pr_workflow/dispatcher/scheduler.py` (a story in flight is skipped unless `stale`) — conflict between the two rules for a story in flight. Resolved: the Feature that delivers E11 makes the scheduler and the doc refine such a story at step 2.
- `src/headless_pr_workflow/dispatcher/facts.py` (`summary-before-unblock`) and `status.py` — no conflict. The fact and the board status do not change; the story shows Not refined until it is re-refined.
- Feature #785 (F7, E8; its Out of Scope: "Any change to the scheduler" and "a Session Summary before `/unblock`: it keeps Not refined even with an open PR") — no conflict with its criteria. If E11 is delivered under #785, its Out of Scope changes at its re-refinement (see Delegated to the Tech Lead).
- The scheduler's refine gates `open-decision-blocker` and `last-refinement-failed` — no conflict. They still hold for a story in flight.
- `.github/workflows/codex-review-bookkeeping.yml` and #715 (acts only on a story In review or Blocked) — no conflict. E11 does not change the review loop (#824 option b rejected).
- ADR-009 items 4, 5 and 7 and ADR-010 — no conflict. The PO's answers that change scope go into this spec PR; the re-refinement after `/unblock` is decided from facts.
- M9 — no conflict. No ADR, `docs/MERGE-POLICY.md` rule or approval gate changes, so no decision-document PR and no E7 record.
- #793 and #824 (`## Decisions` and Session Summaries on each, 2026-12-08) — consistent with these entries.
- ADR-009 item 7 — consequence: this spec change makes every refined open issue under this Epic stale again. #793 writes its criteria and places #724; #824 moves to the Feature that delivers E11 at its re-refinement.
- Scope change of 2026-12-13: ADR-008 item 5 and ADR-009 item 5 (an answer that changes scope goes into a spec PR) — no conflict. Such an answer still goes into a spec PR; only the spec changes, to that of the Epic the PO chooses.
- ADR-008 item 3 and `.claude/commands/spec.md` ("Never run it headless or from the dispatcher") — no conflict. Option (b) of a decision blocker only proposes a working title; the PO's `/spec` session creates the Epic issue. No automation writes a spec (D2 and D3 rejected).
- ADR-009 item 4 (refinement makes no product decision) — no conflict. The options of a decision blocker are proposals, and the PO chooses. E15 moves a finding only when a merged spec covers it, and the sort entry names the covering section.
- ADR-009 item 6 (just-in-time Feature breakdown) — no conflict. E15 starts no breakdown (E2 rejected).
- ADR-009 item 3 (criteria traced to their parent) — no conflict. E11 is retired here; Feature #876 has no criteria yet, so no Feature criterion loses its parent. #876 and #824 get their parent criterion in Epic #306.
- ADR-009 item 7 — consequence: this spec change makes every refined open issue under this Epic stale again, the Features of E4 and E6–E10 and #880 and #724 included. #538 is re-refined, because its criteria name the sort outcomes.
- ADR-010 (status from facts, deterministic scheduling) — no conflict. Whether an issue is unsorted, and every age, are read from GitHub facts: the sort entry, the blocker comment, the PO's answer and their timestamps. Sending a Slack event once uses the existing notification state of `docs/DISPATCHER-CONFIG.md` → Slack Notifications, not new stored state.
- ADR-011 items 1 and 5 — no conflict. This PR changes only the spec folder. The list in `catch_all.py` and its test come in the PR of the Feature that delivers E12; that PR changes no decision document.
- ADR-012 (allowance, fail-closed) and `docs/DISPATCHER-CONFIG.md` (usage limit, failure stop, allowance reserve) — no conflict. A sort-only session is a session, and those rules apply to it.
- M9 — no conflict. The container rules change no ADR, merge policy, required-check policy or approval gate.
- Spec #504 E2 ("Before each Feature breakdown, every slask issue is sorted") — no conflict. The eager sort sorts earlier, so it still sorts before every breakdown. #504's closure evidence for E2 still applies.
- Spec #504 Scope ("Anything else becomes a decision blocker") and Checked Against ("Sorting moves a finding only to an existing criterion") — conflict with E14 and E15. Resolved: this spec owns the sort from 2026-12-13 (decision O1), and its rules apply where they differ. Spec #504 is not changed.
- Spec #504 → Delegated to the Tech Lead ("How the sort step marks each slask issue's outcome, and where it runs in the scheduler") — superseded for where the sort runs: the PO decided it (E13). How the outcome is marked stays with the Tech Lead.
- Spec #504 Out ("Changing how the scheduler orders work") — no conflict. The line bounds #504's own scope; this Epic adds the sort step.
- Spec #504 decision of 2026-12-08 (catch-all issues may be `type:task`), Feature #858 and story #877 (`/refine-task` sorts a catch-all task) — consistent. E13 sorts every type, so the sort entry exists before `scripts/refine-check` runs.
- `docs/REFINEMENT-PIPELINE.md` → Catch-all sort ("The scheduler needs no change"; Moved only to "an open, refined Feature"; "`/refine-story` and `/refine-bug` (not `/refine-task`)"), `docs/commands/dispatcher-scheduler.md` → Catch-all issues ("an ordinary step-6 refinement candidate"), `.claude/commands/refine-story.md` and `refine-bug.md` → Catch-all sort, `scripts/refine-check` (`catch_all_sort_check`) and `tests/test_refine_story_command.py` (`test_refine_task_has_no_catch_all_sort_step`) — conflict. Resolved: the Features that deliver E13, E14 and E15 change them.
- `src/headless_pr_workflow/dispatcher/scheduler.py` (no sort step; the step order) — conflict. Resolved: the Feature that delivers E13 adds the step.
- `src/headless_pr_workflow/dispatcher/notify.py` and `docs/DISPATCHER-CONFIG.md` → Slack Notifications (`decision_blocker`, `po_blocker` and the closure events; no event for age) — conflict. Resolved: the Feature that delivers E16 adds one event; the existing events do not change.
- `src/headless_pr_workflow/catch_all.py` (the two constants only) — conflict. Resolved: the Feature that delivers E12 adds the list.
- `scripts/spec-check` (`PRE_MORTEM_EXEMPT` names this spec) and `tests/test_spec_check.py::test_every_spec_without_pre_mortem_is_exempt` (#897) — conflict with `/spec` section 5, which adds a `## Pre-mortem` heading. Resolved: the pre-mortem is recorded inside the first decision of 2026-12-13, as in spec PR #895 (the PO's choice).
- `scripts/criteria-check` (reads `**E<n>:**` items) — no conflict. The retired E11 is written without that form, so it is no longer read as a criterion; E12–E16 are read as criteria.
- Spec #306 (the scheduler's refinement rules, Feature #460 and its F2.7) — E11's new home. No conflict until its scope change; see Dependencies.
- #872 (the `last-refinement-failed` gate does not lift when another Epic's spec merges) — conflict with E14. Resolved: #872 is a dependency.
- #699 and Feature #856 (Epic #306, spec PR #845) — consistent with E15; #699 is its first case.
- #738 and #823 (answers waiting for `/spec 418` and `/spec 519`) — consistent with E14; E16 shows them.
- "Allowed maintenance and where the line goes — 2026-11-13", M1–M11 and the PO one-off (2026-12-06) — unchanged. The PO one-off is one of the options of a decision blocker.

## Delegated to the Tech Lead

- Choose how to express comparable facts and invoke the shared M1 comparison. Keep the approved behaviour grounded in the cited criterion and independent of the requested change.

- Slicing the catch-all Feature and the second Feature, their Feature criteria, titles and criterion prefixes, and the order of their stories.
- Classifying each catch-all finding against M1–M10 by the line under Decisions.
- The `prio:` and `executor:` labels of each catch-all issue; `prio:` orders only among catch-all issues.
- How the dispatcher and `/verify-closure` read the constants, and the wording of the refusal.
- Renaming the titles and bodies of #504 and #513 to #517, and the module name `catch_all.py` in #516 and #517 (decided above).
- The account change: slicing it into a Feature (it closes, so E4 can be verified) and its stories, the App's exact permission names (including whether its Projects permission stays), how a job holds both tokens (the App's for everything but the board, `PROJECT_TOKEN` for the board), re-scoping or closing #665, and re-refining #626 and #633.
- The closure rule: slicing it into a Feature (it closes, so E5 can be verified) and its stories, with #615 as one of them, how `criteria-check` reads the closed date, how `/verify-closure` reads and checks the coverage table, and the wording of the findings.
- The Codex allowance reader: slicing it into a Feature (it closes, so E6 can be verified) and its stories, with #639 as one of them, the maximum age of the file and the interval of the scheduled job, the name and format of the file and its place, the exact JSON field names from the hook contract, and the wording of the docs and of the Windows job setup. Whether the Claude allowance reading needs the same, as a separate finding.
- The changed skip rule (2026-12-04): which Feature delivers it (#693 is still open and serves E5) and its stories, with #759 as one of them; how `criteria-check` reads the creation date and decides that an issue carries no criterion ids; the wording of the skip line; and the form of the ADR-018 change (a new ADR that amends it, as ADR-018 amends ADR-009).
- Classifying #641, #717 and later run-log findings as M11, and checking for each that no script or command reads the line.
- The PO-merge record (2026-12-05): slicing it into a Feature (it closes, so E7 can be verified) and its stories, with #484 as one of them; the wording and place of the record in the issue; how `scripts/refine-check` decides that an issue's scope changes an ADR or an Epic spec; and the name of the failed check.
- The board status under a stale refinement (2026-12-05): slicing it into a Feature (it closes, so E8 can be verified) and its stories, with #698 as one of them; whether E7 and E8 get one Feature each or share one; and the wording of `docs/PROJECT-STATUS.md`.
- The continue-the-draft text (second scope change, 2026-12-05): slicing it into a Feature (it closes, so E9 can be verified) and its stories, with #724 as one of them; in which cases of the merge-owner-missing blocker the continue flow applies; and the wording of the docs and the blocker.
- The commit identity (second scope change, 2026-12-05): slicing it into a Feature (it closes, so E10 can be verified) and its stories, with #732 as one of them; whether E9 and E10 get one Feature each or share one; where the workflow sets the identity (a `git config` step or environment variables) and the form of the test.
- E2 and E14 (2026-12-31) — the Tech Lead chooses the delivery channel, weekday and format, the evidence format and the mechanics of verification. The Tech Lead retains responsibility for interpreting the merged text, tracing work through #538 to E2 and re-refining affected work.
- The widened E9 (2026-12-09): the wording of the mid-cycle blocker's and the merge-owner-missing blocker's next steps and of `docs/NEXT-STEP-KINDS.md`, and the slicing of Feature #793 into stories, with #724 as one of them.
- The re-refinement after `/unblock` (2026-12-09): which Feature delivers E11 (Feature #785, with its Out of Scope changed, or a new Feature under this Epic) and its stories, with #824 as one of them; how the scheduler reads the blocker's `unblocked_at` for a story in flight; and the wording of `docs/commands/dispatcher-scheduler.md`. (Moved to Epic #306 on 2026-12-13; spec #306 delegates it from its scope change.)
- The container rules of 2026-12-13: slicing them into Features under this Epic and their stories; which Feature delivers each of E12–E16, and whether some share one; and the re-refinement of #538.
- The guard (E12): the form of the list in `catch_all.py`, where its test lives, and how the test reads the criteria of this spec.
- The eager sort (E13): where the step sits in the scheduler's step order; how the scheduler finds unsorted issues; the command the sort-only session runs, its executor and model; how many issues one run sorts; whether `/refine-story` and `/refine-bug` keep their sort step as a fallback; and whether #877 is still needed once E13 is delivered.
- The decision blocker (E14): its wording, how the sort picks the proposed Epic, and how it drafts the proposed Feature criteria and the goal paragraph.
- Moved to a Feature that is not refined (E15): how the sort entry names the covering spec section, and how `scripts/refine-check` treats such a Moved issue.
- The age signal (E16): the wording of the run-log block; the Slack event's name and fields; how an answer that waits for a spec PR is read from facts and when it stops waiting; and when the event is resolved.
- Re-refining the Features of E4 and E6–E10 in place after this spec merges.

## Dependencies

- #1168 remains blocked until the production comparison is on `main` and the existing PO unblock procedure is followed. Merging this spec alone does not unblock it. Spec #504 E2 consumes the paired test evidence.

- The E14 replay needs the 15 original placement questions, their timestamps and the spec versions in force at each point. The four-week follow-up needs actual delivery and sort counts.

- #1045 — the fix of the closure rule must be on the `main` SHA that #539 is verified on. Merged 2026-12-26 with PR #1046 (`2bcdc15`). The new E3 evidence does not replace it: the skip lines it requires are missing without the fix (2026-12-26).
- #539 — re-refined after this spec PR merges and before `/verify-closure 539`. F2.1 requires "the dispatcher log at this Feature's closure"; the re-refinement aligns that evidence with E3 (2026-12-26).
- The command in E3's evidence needs `gh` with GraphQL and read access to the board, so it runs in a local session, not in a Claude Code cloud session (2026-12-26).
- Order: the PO runs `/verify-closure` for #784, #785, #794, #908, #909, #910 and #912 before merging this spec PR. The merge makes the refinement of every open issue under this Epic stale. This is an order the PO chose, not a condition for the merge (2026-12-26).
- #504 — E1 and E2 are verified through its closure evidence. Order: this spec merges, the Tech Lead creates the catch-all Feature, #504's F1 (#513) and F2 (#514) can start, #504 closes, E1 and E2 are verified. A chain, not a cycle.
- #516 and #517 need this Epic's number (#530) and the catch-all Feature's number as constants in `src/headless_pr_workflow/catch_all.py`. The Feature's number exists only after the Epic refinement.
- The documents that follow from the account decision (2026-11-21): a separate PR changes `docs/DISPATCHER-CONFIG.md` and ADR-012 (and ADR-014's wording if needed). It is a decision-document PR that the PO merges (ADR-011 item 5). #626 stays blocked until this spec and that PR merge.
- The ADR-009 amendment for the closure rule (2026-11-28): a separate decision-document PR the PO merges (ADR-011 item 5). #615 stays blocked until this spec and that PR merge.
- #615 — the story that holds the closure-rule fix; re-refined after this spec merges.
- The ADR-018 change for the changed skip rule (2026-12-04): a separate decision-document PR the PO merges (ADR-011 item 5). #759 stays blocked until this spec and that PR merge.
- #759 — the bug that holds the changed skip rule; re-refined after this spec merges (2026-12-04).
- #639 — the story that holds the Codex allowance reader; re-refined after this spec merges (2026-11-29).
- #641 and #717 — refined as M11 under the catch-all Feature after this spec merges (2026-12-05).
- #484 — the task that holds the PO-merge record; re-refined after this spec merges and moved to the Feature that delivers E7 (2026-12-05).
- #698 — the bug that holds the board status under a stale refinement; re-refined after this spec merges and moved to the Feature that delivers E8 (2026-12-05).
- No decision-document PR is needed for the scope change of 2026-12-05: it changes no ADR (Checked Against).
- #724 — the story that holds the continue-the-draft text; re-refined after this spec merges and moved to the Feature that delivers E9 (second scope change, 2026-12-05).
- #732 — the bug that holds the commit identity; re-refined after this spec merges and moved to the Feature that delivers E10 (second scope change, 2026-12-05).
- No decision-document PR is needed for the second scope change of 2026-12-05: it changes no ADR (Checked Against).
- #787 — the first PO one-off. It is re-refined after this spec merges, and its `catch_all_sort` passes only after the `scripts/refine-check` change that reads the PO's reply merges (scope change, 2026-12-06).
- No decision-document PR is needed for the scope change of 2026-12-06: it changes no ADR (Checked Against). #787's own PR is the PO-merged ADR-012 amendment.
- #793 — the Feature that delivers E9; its next `/refine 793` writes its criteria and places #724 after this spec merges (scope change, 2026-12-09).
- #824 — the bug that holds the re-refinement after `/unblock`; re-refined after this spec merges and moved to the Feature that delivers E11 (scope change, 2026-12-09). Moved to Epic #306 with E11 (2026-12-13).
- A scope change of spec #306 that takes over E11's rule, with Feature #876 and bug #824 (2026-12-13): the PO runs `/spec 306`. Until it merges, #876 and #824 wait. The PO may merge it before this spec PR.
- #872 — the `last-refinement-failed` gate must lift when the spec PR that an answer waited for merges, whichever Epic it belongs to. E14 cannot be verified before it is fixed (2026-12-13).
- #877 — `/refine-task` sorts a catch-all task. It covers the gap until E13 is delivered; the Tech Lead decides whether it is still needed after (2026-12-13).
- #897 — an exempt spec may gain a `## Pre-mortem` heading. Until it is fixed, this spec records its pre-mortem inside a decision (2026-12-13).
- #538 — re-refined after this spec merges, because its criteria name the sort outcomes (2026-12-13).
- No decision-document PR is needed for the scope change of 2026-12-13: it changes no ADR (Checked Against).
- No decision-document PR is needed for the scope change of 2026-12-09: it changes no ADR (Checked Against).
- #638 (the full Git Bash path) and #640 (the sandbox and token side) — soft: the docs of the reader use the path from #638 and link #640.
- The PO sets up the scheduled job on the PO's own computer; an agent never holds the Codex login.
- The PO creates the GitHub App and stores its credential as a repository secret. An agent never holds or prints it.

## Pre-mortem

### Shared M1 decision — 2027-01-01

- **Risk** — The command goes back to deciding M1 in prose while an isolated test stays green. **Mitigation** — Exercise the production path early, including its connection to the command. Disconnect the comparison there and confirm the test fails. Capture external effects locally. This needs no new runtime, sandbox or account.
- **Risk** — The inputs encode the answer or omit part of the request. **Mitigation** — Check the approved facts against the exact pinned wording. Keep the observed failure fixed and vary only the requested behaviour. Verify both rule changes in E2 independently. The replay cannot prove that the agent understood free text. Uncertainty goes to the PO.

Lessons read: `docs/lessons/run-the-real-chain-early.md`

### Fewer interruptions — 2026-12-31

- **Risk** — A valid link hides a new product choice. **Mitigation** — Explain every part against the pinned text, recheck the current spec before refinement and send any uncertainty to the PO.
- **Risk** — A message arrives but a choice is attributed to the wrong issue. **Mitigation** — Early in delivery, use the actual channel and accounts to send two findings and answer only one. Trace the verified reply back from that issue and confirm the other remains pending. Leave ambiguous answers pending too.
- **Risk** — A delayed list conceals an outage. **Mitigation** — Log the age of unsent questions, warn on missed delivery and escalate immediately when urgency changes.

Lessons read: `docs/lessons/run-the-real-chain-early.md`

### E15 closure evidence — 2026-12-21

- **Risk:** A test appears green because the check skips issues that have left the catch-all. **Mitigation:** Check for an explicit pass with the covering section and an explicit failure when only that section is removed. A skip satisfies neither case.
- **Risk:** Verification waits indefinitely for a real move. **Mitigation:** At closure, include the first qualifying move if one occurred. Otherwise use the test alone.

### E3 closure evidence — 2026-12-26

- **Risk:** A rule that does nothing looks like a rule that skips. **Mitigation:** Both skip lines are required, and a control shows that an ordinary Feature gets its event.
- **Risk:** An open catch-all story is left out of `--finished`. **Mitigation:** The rule then prints no skip line, so the evidence fails instead of passing.
- **Risk:** #539 is still blocked after this change, because F2.1 keeps its old evidence. **Mitigation:** #539 is re-refined before `/verify-closure 539`, and that refinement changes F2.1's evidence, not only its spec line.

Lessons read: none matched

## Open Questions

None.
