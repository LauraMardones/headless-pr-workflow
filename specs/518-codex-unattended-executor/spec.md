# Epic #518: Codex as an unattended executor

**Epic issue:** #518
**Milestone:** M6 Autonomous Execution

## Goal

HPW uses the PO's existing ChatGPT Plus subscription for unattended Codex refinement, implementation and fix rounds from the PO's Windows laptop. Claude independently reviews Codex PRs. Work resumes after interruptions, respects both subscriptions' reserves and incurs no separate API billing.

Claude's allowance ran out before Codex could take a comparable share of implementation. HPW needs to use both subscriptions without having the PO start each story's model sessions.

## Scope

In:

- An accepted ADR-012 amendment for the scheduled WSL 2 Codex worker is a required capability of Feature #522 (serves E1 and E4). Its Feature criterion covers recording the already-decided content of decisions A–D in the ADR, in a separate decision-document PR personally merged by the PO before the revised route is implemented. Story #787 moves from catch-all Feature #538 to #522 after this spec change merges; it does not depend on #805.
- Windows Task Scheduler launches the local worker in WSL 2. A launcher checks allowances and claims one assigned item before handing its invocation to a sandboxed Codex CLI session for refinement, implementation or a fix round.
- Durable GitHub evidence records ownership, progress, interruption and handoff, allowing work to resume without duplicate starts or lost pushed commits.
- Codex uses the same tests, PR evidence, Session Summary and review of the current head SHA as Claude. Codex PRs go to independent Claude review and pass the existing merge gates.
- Codex reserve checks apply before every start, including a resume or fix round. New refinement and implementation attempts also require confirmed Claude review capacity, including the review queue limit. Refused or unreadable checks and timeouts leave work in a named, resumable wait.
- A live proof on real stories demonstrates unattended refinement, implementation, review and handoff, with evidence of a fix round and a wait followed by a resume.
- The Codex worker writes the merge-owner marker (`action=merge-owner pr=<pr> head=<sha>`) on a Codex PR itself, so the PR reaches the dispatcher's script-only `/merge` without a PO merge (#886, decision F). It writes the marker in two cases only: at hand-off with `result=done`, for the head that record names; and on a later run, for a handed-off PR whose current head has no marker, only when the worker's own `codex-end result=done` record names exactly that head. A head that the PO, a manual session or any other account pushed gets no marker. The worker writes with the PO's `GH_TOKEN`, which the dispatcher already trusts as the `CODEX_BOOKKEEPING_LOGIN` account. Feature #523 owns this capability (serves E1 and E4).

Out:

- Running the worker in the Windows Codex app.
- Metered API use, Business or Enterprise subscriptions, and copying an interactive login to GitHub Actions.
- Automatic transfer of Codex-assigned stories to Claude when Codex cannot run.
- General dispatcher simplification, which belongs to Epic #519.
- Changes to independent review, merge, PO decision or personal approval rules.
- Changes to the general PO one-off route under Epic #530, its Feature #805, or M9. #805 remains open work for the general rule; moving #787 does not change or close it.
- Deployment and maintenance of apps developed through HPW.
- A merge-owner marker for a head the PO or a manual session pushed, and any change to the merge gate, to `decide_merge_owner` or to the accounts the dispatcher trusts. The rule in `docs/MERGE-POLICY.md` that a head pushed by a human or a manual session gets no marker stays (spec #530, #724).

## Acceptance Criteria

- **E1:** Codex refines and implements at least two real eligible stories through the WSL 2 worker without the PO starting model sessions.
  - **Verified by:** Issue and PR timelines show claims from scheduled WSL runs, refinement evidence, commits, test results, PR handoffs and Session Summaries. From assignment through PR handoff, the scheduled WSL worker starts every refinement and implementation session. The PO may answer product questions and use `/unblock` under the standard blocker protocol. For each such interruption, link the blocker, the PO reply and the next scheduled worker claim. A manual session start disqualifies the story. This is the live proof in F3.4.
- **E2:** Claude independently reviews Codex PRs on the current head SHA. Blocking findings return to Codex for a bounded fix round before merge.
  - **Verified by:** At least one proof PR has a Claude review on its current head. A real blocker or the deterministic full-cycle test from #575, cited by name and CI run, shows a return to Codex, new tests and renewed review before merge. The WSL worker handles any live Codex fix round. This covers F3.5.
- **E3:** An interruption, an unavailable laptop or WSL worker, or a reserve or usage limit leaves work waiting and resumable without a duplicate start, lost pushed commits or automatic transfer to Claude.
  - **Verified by:** A later scheduled WSL run resumes a proof attempt on the same branch and PR after an interruption or limit clears. The proof may use a naturally occurring interruption, an interruption induced by stopping the WSL worker or turning off the laptop, or a reserve or usage-limit wait. The record shows the wait reason and resumed attempt. Deterministic tests cover reserve and usage limits, repeated runs and a lost response after a GitHub write. This covers F3.1–F3.3 and F3.6.
- **E4:** Codex work meets the same test, PR evidence, handoff and merge requirements as Claude work and incurs no separate API billing.
  - **Verified by:** ADR-012 contains the dated scheduled WSL 2 amendment from decisions A–D, and #787's separate decision-document PR shows the PO's personal merge before implementation of the revised route. Focused and CI tests are green on the proof PRs' current head SHAs, including the required `pytest` check. GitHub carries the handoff evidence and the proof PRs pass the existing merge gates. The proof PRs merge through the dispatcher's script-only `/merge` on a merge-owner marker that the Codex worker wrote for the merged head, with no PO merge and no Merge Takeover. The F3.7 record maps the proof to E1–E4 and F3.4–F3.7 and names the proof period. The PO confirms during closure that the period incurred no OpenAI API usage.

## Decisions

### Plus-abonnemanget och körplatsen — 2026-11-10

**Chosen:** Codex körs obemannat genom schemalagda uppgifter i den inloggade Codex-appen på PO:s dator. Datorn och appen får behöva vara igång. Inga OpenAI API-nycklar, köpta API-token eller Business-/Enterprise-abonnemang används för modellkörningen. Om denna väg inte kan uppfylla säkerhets- och beviskraven stoppar arbetet för ett nytt PO-beslut.

**Rejected:** Att köra Codex på HPW:s GitHub Actions-runner med en kopierad interaktiv inloggning — det är inte en dokumenterad Plus-autentisering för CI. En separat debiterad API-nyckel eller ett nytt Business-/Enterprise-abonnemang — de bryter mot målet att använda befintliga abonnemang utan separat debitering.

### Vänta och återuppta — 2026-11-10

**Chosen:** När datorn, appen eller Codex-ransonen hindrar arbete väntar Codex-tilldelade stories och återupptas med beständigt GitHub-tillstånd. Ingen automatisk överflyttning till Claude sker.

**Rejected:** Automatisk överflyttning till Claude — den skulle förbruka granskarreserven och ändra det tidigare beslutet i Epic #160 om ingen leverantörsfailover.

### Oberoende granskning och reserv — 2026-11-10

**Chosen:** Claude granskar Codex-PR:er på aktuell head-SHA enligt befintlig review- och mergepolicy. Codex lämnar samma test- och PR-bevis som Claude. Codex-arbetaren startar inte under en PO-reserv på 10 procent av femtimmarsgränsen eller 20 procent av veckogränsen; värdena kan ändras utan kodändring. Granskningskapacitet hos Claude skyddas också innan nytt Codex-arbete tas in.

**Rejected:** Codex granskar sitt eget arbete eller fortsätter starta arbete när ransongränserna gör full leverans omöjlig — det skulle försvaga oberoendet eller skapa en växande granskningskö.

### Separata Epic och ADR — 2026-11-10

**Chosen:** Codex-exekveraren kan levereras före den bredare förenklingen i Epic #519. En egen ADR-ändring av ADR-012 beslutar hur den lokala Codex-vägen kompletterar Claude-sessionerna i GitHub Actions innan implementation.

**Rejected:** Ett gemensamt Epic eller ett hårt beroende till #519 — det skulle hålla tillbaka Codex-piloten tills en bredare beteendeneutral ombyggnad är klar.

### A. Scheduled local execution in WSL 2 — 2026-12-05

**Chosen:** The local worker runs in WSL 2 (Ubuntu) using Codex CLI signed in with the PO's existing ChatGPT Plus subscription. Windows Task Scheduler starts the WSL launcher every 30 minutes while the PO is logged on. It skips a new run while one is already active and limits each run to four hours. The existing waiting and recovery contracts apply when the laptop, WSL or the worker is unavailable. This supersedes the desktop scheduling portion of the 2026-11-10 Plus decision and the app-availability condition of the wait-and-resume decision.

**Rejected:** Scheduled tasks in the Windows Codex app. On the PO's laptop, both Git Bash entry points (`C:/Program Files/Git/usr/bin/sh.exe` and `C:/Program Files/Git/bin/bash.exe`) exited with `-1073741502` (`0xC0000142`) in both the elevated and unelevated app sandboxes. The worker, hooks, and refinement and implementation contracts require Bash.

### B. Claim outside the sandbox and execute inside it — 2026-12-05

**Chosen:** The WSL launcher runs `scripts/codex-allowance.sh read` and `scripts/codex-worker.sh claim` outside the Codex sandbox. The existing eligibility hook checks both Codex Plus windows before each start (defaults of 10% and 20%, configurable, with equality eligible). For new work it also checks the existing Claude allowance reserve and review queue cap. Refusal, an invalid or unreadable result, or a timeout starts no Codex session. Only a successful claim with an item starts `codex exec`, passing the invocation JSON in the prompt. The sandboxed session follows that invocation and the existing runbook for progress, finish and recovery on the recorded issue, branch, PR and head. Model execution uses subscription authentication without an OpenAI or Codex API key. The launcher unsets `CLAUDE_CODE_OAUTH_TOKEN` before `codex exec` and `shell_environment_policy` explicitly excludes it. The sandbox can reach only `api.github.com` and `github.com`. It receives `GH_TOKEN` with `ignore_default_excludes = true`.

**Rejected:** Running claim or the Claude quota probe in the sandbox. Claim belongs to the launcher, and the Claude probe needs a token that must stay outside the sandbox.

### C. Token delivery — 2026-12-05

**Chosen:** `GH_TOKEN` and `CLAUDE_CODE_OAUTH_TOKEN` are Windows user environment variables delivered to WSL through `WSLENV` entries `GH_TOKEN/u` and `CLAUDE_CODE_OAUTH_TOKEN/u`. Token values are never written to a file, repository, log or comment.

**Rejected:** Storing or copying either token into launcher files, configuration, logs or GitHub artifacts.

### D. Replace the Windows desktop sandbox setup — 2026-12-05

**Chosen:** Replace the Windows desktop instructions under “Sandbox, network and GitHub token” in `docs/DISPATCHER-CONFIG.md` with the WSL setup. On the PO's laptop, WSL 2 with Ubuntu 24.04 and Codex CLI 0.174.0 ran Bash, Python 3 and jq in the sandbox. The `ghnet` permissions profile extends `:workspace`, uses the network proxy, and allows only the two GitHub hosts. The test returned HTTP 200 from `api.github.com` and blocked `example.com`. A WSL `claim --dry-run` took about five minutes and returned `idle` because no `executor:codex` stories were available. The dry run is setup evidence. The two-story live proof is still required.

**Rejected:** Using the Windows desktop app with the push workaround. The PO observed that `git push` worked with `GIT_ASKPASS` pointing to a .cmd script that returned `GH_TOKEN` from the environment. Git invokes credential helpers through `sh.exe` and invokes askpass directly. This restored push only. The Bash failures still prevent running the worker.

### E. The WSL ADR amendment belongs to the worker Feature — 2026-12-06

**Chosen:** The PO chooses option b of the Blocked Declaration on #787 posted on 2026-12-06 at 13:05 UTC ([declaration](https://github.com/LauraMardones/headless-pr-workflow/issues/787#issuecomment-7457872557)). Add the ADR-012 amendment to this Epic's scope as a Feature criterion and move #787 under that Feature. Feature #522 is the selected owner: it owns worker startup, subscription authentication, sandbox setup and recovery, so accepting the worker's launch mechanism belongs with that capability rather than command execution (#523) or the reserve and live-proof capability (#524). The new criterion serves E1 and E4; it requires the accepted ADR record and the PO-merged PR, not another live proof.

Decisions A–D are final and unchanged. #787 remains a separate ADR-only decision-document PR that only the PO personally merges in GitHub (ADR-011 item 5); this spec PR does not amend ADR-012 itself. After this spec PR merges, refinement moves #787 from Epic #530 / Feature #538 to Epic #518 / Feature #522, maps its criteria to the new Feature criterion, removes its hard dependency on #805 and replaces its catch-all one-off route with the Feature route. #788 still waits for the accepted amendment, and #543 still waits for #788. No board status or implementation is authorized by the unmerged spec PR.

This decision replaces, for #787 alone, the earlier option-a routing recorded in #787's Decisions ("M9 one-off route for an ADR amendment", "Sort outcome for a PO one-off" and the associated resume entries, 2026-12-06), and the specific #787 example and dependency in spec #530's 2026-12-06 one-off change. The general PO one-off outcome approved by spec PR #804 remains in force. #805 remains the general rule for one-offs and is neither changed nor closed by this decision.

**Rejected:** Continuing #787 as a PO one-off under #538 and waiting for #805 — the amendment is now explicitly owned by this Epic's worker Feature, so it needs no catch-all check exception. Changing or closing #805 — the general one-off rule still has its own purpose. Reopening decisions A–D or merging the ADR amendment together with #788 — the content is already decided, and the ADR must retain its separate PO-merged decision-document PR.

### F. The Codex worker writes the merge-owner marker — 2026-12-11

**Chosen:** The PO chose option a of the Blocked Declaration on #886 ([declaration](https://github.com/LauraMardones/headless-pr-workflow/issues/886#issuecomment-7594343187); [PO reply](https://github.com/LauraMardones/headless-pr-workflow/issues/886#issuecomment-7594417043), 2026-12-10). The Codex worker writes `action=merge-owner pr=<pr> head=<sha>` on the PR in two cases only: (1) at hand-off with `result=done`, for the head that record names; (2) on a later run, for a handed-off PR whose current head has no marker, only when the worker's own `codex-end result=done` record names exactly that head. A head that the PO, a manual session or any other account pushed gets no marker. The merge gate, `decide_merge_owner` and the accounts the dispatcher trusts do not change. Feature #523 owns the capability, because it owns the hand-off to Claude review and the `finish --result done` record; refinement adds a Feature criterion and moves #886 from catch-all Feature #538 to #523 after this spec change merges. E4's **Verified by** line now requires that the proof PRs merge through the dispatcher's script-only `/merge` on the worker's marker. The wording of E1–E4 is unchanged and no Epic criterion is added. Confirmed by the PO in this session on 2026-12-11.

**Rejected:** Option b of #886 — keep the rule that no marker comes from the PO's account, and merge each Codex PR by Merge Takeover. Every Codex PR would stop at merge-owner-missing and need the PO, so #543 could not show an unattended merge. Feature #522 as the owner — it owns claim and recovery, but the marker records the hand-off that #523 delivers. A new Epic criterion E5 — E4 already covers "the same merge requirements as Claude work"; a new id would add a criterion without a new outcome. A marker for any head on a Codex branch, or for a head the PO pushed — it would make a merge owner of a head no Codex session produced, which the 2026-12-04 rule of spec #530 (#724) forbids.

**Pre-mortem for decision F (2026-12-11):** Assume this change failed. The risks, each with its mitigation or the reason it is accepted:

- **Risk:** A head that no Codex session produced gets a merge-owner marker, for example when the PO pushes to the Codex branch after the worker's `done`, and the dispatcher merges it.
  **Mitigation:** The worker writes the marker only when its own `codex-end result=done` record names exactly the PR's current head. A deterministic test shows that a head pushed by anyone else gets no marker.
- **Risk:** The worker and the PO write with the same account, so the dispatcher cannot tell a worker marker from one written by hand.
  **Mitigation:** Accepted. The dispatcher already trusts that account (#666), no workflow command writes the marker from a manual session, and the worker's `done` record on the issue is the evidence for each marker.
- **Risk:** A lost response on the marker write leaves the head with no marker, or a retry writes it twice.
  **Mitigation:** The catch-up case writes a missing marker on a later run. A second marker for the same head names the same owner and is harmless.
- **Risk:** The live proof (#543) finds further defects, so the Epic still does not close.
  **Mitigation:** Accepted. #543's existing rule for defects found during the proof applies unchanged.

Lessons read: none matched

The pre-mortem is recorded here and not under a `## Pre-mortem` heading, because this spec is on the exemption list in `scripts/spec-check` and the test of that list fails when an exempt spec gains the heading. The PO chose this on 2026-12-11; #897 fixes the test for all exempt specs.

### G. PO decisions during unattended delivery — 2026-12-22

**Chosen:** Apply the same blocker protocol to Codex and Claude. The PO may make product decisions and use `/unblock` as described in `docs/PROJECT-STATUS.md`. The scheduled worker resumes the work automatically. The PO may never start a refinement, implementation or fix-round session for a proof story. This replaces the blanket ban on PO commands in E1's verification instructions. The two-story minimum and the review and merge requirements remain unchanged.

**Rejected:** Disqualifying every story with a PO command would exclude a scheduled run that paused for a required product decision and resumed automatically.

## Checked Against

- Decision G checks Epic #518, F3.4 in #524 and AC 1–2 in #543 against `docs/PROJECT-STATUS.md` (decision blockers), `docs/DISPATCHER-DECISIONS.md` (`po_unblock`, `refine_after_unblock`) and ADR-008 through ADR-011. The blanket ban in the proof wording conflicts with the shared blocker protocol. G changes the verification instructions only. No ADR or dispatcher rule changes.

- ADR-006, ADR-007 and `docs/MERGE-POLICY.md` require independent Claude review of Codex PRs at the current head SHA and the existing merge gates.
- ADR-008 and ADR-011 govern the spec and its approval by the PO's personal merge.
- ADR-009 and Epic #306 retain the existing Tech Lead rules and refinement evidence. ADR-010 continues to derive board status from durable GitHub facts.
- ADR-012's 2026-11-11 Codex Plus amendment and the local worker section of `docs/DISPATCHER-CONFIG.md` specify the desktop path that decisions A–D supersede. The dated ADR amendment has its own PO-merged PR tracked in #787. The launcher and runbook changes are tracked in #788. The Claude session route in GitHub Actions continues under ADR-012.
- ADR-014 and Epic #418 retain the approved GitHub building blocks for writes, markers and persisted state.
- Epic #160's limit on persistent hosts applies to that Epic. Epic #518 permits the PO's laptop as the local Codex host and retains the prohibition on automatic provider failover. Epic #519 remains separate.
- Features #522 and #523 and `scripts/codex-worker.sh` define the worker and invocation contracts. Feature #524's F3.1–F3.3 use the outside-sandbox eligibility path. F3.4–F3.7 use the scheduled WSL worker for the live proof in #543, including WSL worker or laptop unavailability for F3.6. #788 tracks aligning the proof instructions with this route.
- ADR-009 items 3, 5 and 7, `specs/README.md` and `.claude/commands/refine.md` — the amendment now has a parent capability under #522 serving E1/E4, and E4's verification explicitly includes the accepted ADR. Only the PO's merge makes the new scope effective. Refinement writes the Feature criterion and its story mapping against that merged spec before further implementation.
- ADR-011 items 1 and 5, `docs/ROLES.md` and `docs/MERGE-POLICY.md` — no conflict. This spec PR changes only this spec folder. #787 subsequently changes only ADR-012 in its own decision-document PR. Both PRs are personally merged by the PO in GitHub; no agent approval or merge substitutes for that.
- Spec #530's 2026-12-06 one-off decision and Dependencies, Features #538 and #805, and #787's current one-off refinement — conflict for #787's ownership and dependency only. Decision E supersedes that specific routing after this spec merges. The general one-off outcome, M9 and #805's general work remain unchanged; #787 no longer supplies the one-off example for #538's verification.
- ADR-009 item 7 — stale refinements after this scope change: **#522** (add the amendment criterion, take #787 as a Seed Story and replace its external-amendment dependency with owned work); **#523** (refresh its spec record and its assumptions about #787's catch-all ownership and the #522/#788 prerequisites); **#524** (refresh its spec record, the amendment's ownership and the proof prerequisites); **#538** (remove #787 from its inventory, routing and one-off proof example). #522, #523 and #524 currently record spec commit `1647437`; #538 records `6fc44ed` of spec #530 and needs this targeted reconciliation, not a change to that spec's general rule. #805 has no completed refinement to invalidate and remains unchanged. Re-refine #787 against the new parent criterion and refresh affected open stories, including #788 and #543, before further implementation; closed delivered stories are not rewritten.
- Decision F, `docs/MERGE-POLICY.md` ("A head a dispatcher `/implement` session pushed before it failed is owned by the dispatcher … A head pushed by a human or a manual session gets no marker.") — no conflict. The rule for human and manual heads stays. A head that the Codex worker's own `codex-end result=done` record names is a further case of a head an unattended session produced. The work for #886 adds that case to the policy text without changing the merge gate.
- Decision F, `docs/DISPATCHER-CONFIG.md` (Codex review and fix-round cycle, step 5: "the script-only `/merge` and `/cleanup` run as for any story"; the marker table's `merge-owner` row, "for the head the `/implement` session produced") — conflict with the current code, not with the text. The worker writes no marker, so step 5 does not happen today (#886, PR #883). The work for #886 delivers the described behaviour and names the worker as a writer of the `merge-owner` marker.
- Decision F, spec #530 → Scope → Out ("A merge-owner marker written from the PO's account for a head a manual session pushed") and its 2026-12-04 decision on #724 (option a, "the dispatcher accepts a merge-owner marker from the PO's account", rejected) — partial conflict, resolved here. The Out line covers heads a manual session pushed; a head named by the worker's own `done` record is not one, so the line stays and spec #530 needs no change. The rejected option widened which accounts the dispatcher accepts. That does not change: `write.trusted_logins` has accepted the `CODEX_BOOKKEEPING_LOGIN` account since #666. What decision F adds is that a marker from the PO's account now exists for one case, and it limits that case to the two in Scope.
- Decision F, ADR-006, ADR-007 and ADR-011 — no conflict. Independent Claude review on the current head and every merge gate stay. The marker only names who may run `/merge`.
- Decision F, ADR-014 — no conflict. The worker writes the marker with the existing marker building blocks.
- Decision F, ADR-009 item 7 — stale refinements after this scope change: **#523** (add the marker criterion with its next unused id, take #886 and refresh its spec record); **#538** (remove #886 from its inventory); **#886** (move its parent lines from #530 / #538 to #518 / #523 and write its criteria against the new Feature criterion); **#543** (the proof waits for #886). #522 and #524 only refresh their spec record.

## Delegated to the Tech Lead

- Choose queue format, work markers, worktree handling and the technical handoff between the WSL worker and GitHub Actions, within the decided schedule.
- Choose module boundaries, tests, and ordering within the implementation dependencies. Implement the existing reserve checks with their configurable values.
- Reuse the refinement, implementation and fix-round contracts and give their final checks authenticated GitHub access within the decided sandbox boundary.
- If the subscription-backed route cannot meet the objective, stop for a new PO decision. The billing model, provider tiers, review independence, reserve policy and PO and merge gates require PO decisions.
- After this spec change merges, write the amendment criterion under #522 (serves E1 and E4), choosing its next unused criterion id and exact testable wording, and trace #787's existing amendment criteria to it. Reconcile #522, #523, #524 and #538 as listed above. Move #787's parent metadata and GitHub sub-issue relationship from #538 to #522, record the superseded one-off route without erasing its decision history, and remove #805 from #787's hard dependencies. This is post-merge refinement, not work performed by the spec session. It changes no content of decisions A–D or rule delivered by #805.
- After this spec change merges (decision F): write the marker criterion under #523 (serves E1 and E4), choosing its next unused id and exact testable wording. Move #886's parent metadata and GitHub sub-issue relationship from #538 to #523 without erasing its decision history, and reconcile #538 and #543 as listed above. Choose where in the worker the two cases run, how the catch-up case reads the worker's own `done` record, the tests that show a foreign head gets no marker, and the wording in `docs/MERGE-POLICY.md` and `docs/DISPATCHER-CONFIG.md`. Never add a marker for a head the worker's own `done` record does not name.

- After decision G merges, align F3.4 in #524 with E1 and check the evidence from #543 against G, including the PO replies and scheduled claims for #627 and #840. Preserve the original timelines and record any gaps before verifying #524.

## Dependencies

- The accepted ADR-012 Codex Plus amendment (#527) established the local subscription-backed route. The separate WSL amendment tracked in #787, owned by #522 after this spec change merges, must be accepted through the PO's personal merge before implementing the revised route. #788 remains hard-dependent on #787. #787 has no dependency on #805; it uses the ordinary Feature route rather than the catch-all one-off route.
- The live proof (#543) waits for the WSL spec and the launcher, tests and documentation tracked in #788 to merge. It also waits for #886 (decision F): without the worker's marker, no Codex PR reaches the dispatcher's `/merge`.
- External operating conditions are the PO's ChatGPT Plus and Claude subscriptions, the PO logged on to an awake Windows laptop with Task Scheduler and WSL 2 Ubuntu available, and GitHub access for the required checks and evidence.
- Coordinate with the session, refinement and review contracts of Epics #160 and #306. Their closure is not a hard dependency.
- There is no hard dependency on Epic #519.

## Pre-mortem

Lessons read: none matched

- **Risk:** A manual restart after a PO reply passes as unattended work because the PO and worker share a GitHub account.
  **Mitigation:** Trace the reply to the blocker and the next scheduled run's claim, attempt and Session Summary. If the evidence cannot establish who started the session, the story cannot count toward E1.

## Open Questions

None.
