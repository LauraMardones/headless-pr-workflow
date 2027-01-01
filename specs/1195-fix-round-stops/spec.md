# Epic #1195: Fix-round stops: a Tech Lead decides the way forward

**Epic issue:** #1195

## Goal

When a PR reaches the fix-round limit, a Tech Lead session decides the way forward. The PO is stopped only when a new decision is needed. The review and merge rules do not change.

Today the dispatcher stops above `CODEX_FIX_ROUND_MAX` and waits for the PO. It does not say why the PR needed so many rounds or what to do next.

For whom: the PO, who has to work out the way forward at every such stop.

Why now: from 2026-12-25 to 2027-01-01, 6 of 29 stops came from the limit: 4 limit stops (#738 and #1174, two each) and 2 follow-on stops because the merge owner was missing. Since 2026-10-14 there were 16 limit stops on 10 PRs. In 5 of those PRs the issue and PR conversation comments show no PO decision: the work just continued.

## Scope

In:

- When a Claude-implemented story passes the fix-round limit, the dispatcher starts one Tech Lead session instead of stopping the PO at once.
- The session reads the story, its Feature and spec criteria, the PR diff and all findings. It changes no code.
- It picks one way forward and records it with its reason on the story:
  - **Continue:** the findings are unrelated and running out.
  - **Split:** the finished part is delivered and the rest becomes a new story.
  - **Set a boundary:** the same kind of finding keeps coming back, and the requirement is clarified without lowering it.
- After the choice, the PR gets up to as many new fix rounds as `CODEX_FIX_ROUND_MAX`.
- The PO gets a short message about each choice and does not have to answer it.
- The PO gets a question with a recommendation when the spec or the meaning of a criterion would change, something promised would be dropped, a review, merge or safety gate would be weakened, or none of the three ways forward fits.
- When the session itself fails, the dispatcher stops for the PO as today. A PR never goes on without a recorded choice.

Out:

- Waiving a Blocker finding, approving or merging.
- Changing the default of `CODEX_FIX_ROUND_MAX`.
- `executor:codex` stories.
- A missing merge owner with other causes.
- Having the reviewer mark findings of the same kind.

## Acceptance Criteria

"The 6 PRs" are the first 6 PRs that reach the fix-round limit after the change is live.

- **E1:** Every PR that reaches the limit gets a recorded choice with its reason on the story, or a question to the PO. The PO gets a short message about each choice.
  - **Verified by:** the story and the message for each of the 6 PRs.
- **E2:** At least 3 of the 6 PRs go on to merge without the limit stopping the PO.
  - **Verified by:** a count of the stops in the GitHub comments of the 6 PRs and their stories, by the rules under Decisions → The measure.
- **E3:** When the PO is still stopped, the PO sees why. A question has options and a recommendation. A stop after the extra fix rounds lists the Blocker findings that remain.
  - **Verified by:** reading every stop among the 6 PRs.
- **E4:** No PR is merged with an unresolved or waived Blocker finding. After a split, the moved code is gone from the PR and the new story links the moved findings.
  - **Verified by:** the review of the merged head of each of the 6 PRs that was merged. If none of them was split, a named test shows the split.
- **E5:** No PR stops for a missing merge owner after fix rounds that the dispatcher ran.
  - **Verified by:** the comments on the 6 PRs and their stories.
- **E6:** When the Tech Lead session fails, the dispatcher stops for the PO and starts no new fix round.
  - **Verified by:** a named test.

## Decisions

### Up to 3 fix rounds after the Tech Lead's choice — 2027-01-01 (PO)

**Chosen:** After the Tech Lead session's choice, the PR gets up to as many new fix rounds as `CODEX_FIX_ROUND_MAX` (3 by default). The PR moves on as soon as its review is clean. The Tech Lead session runs once per PR. If Blocker findings remain after these rounds, the dispatcher stops and waits for the PO, as today. There is no new setting, and the default of `CODEX_FIX_ROUND_MAX` does not change.
**Rejected:** One round, as #1083 proposes — of the 5 PRs that just continued after their first limit stop, only 1 was clean after one more round.
**Rejected:** Up to 2 rounds — 2 of the same 5 PRs were clean by then, against 3 of 5 with up to 3 rounds.

### Claude runs the Tech Lead session — 2027-01-01 (PO)

**Chosen:** The dispatcher starts the Tech Lead session with Claude. It is a new session that neither wrote nor reviewed the code. It changes no code and cannot approve or merge. Codex reviews every new PR head, as today.
**Rejected:** Codex — its sessions run on the PO's computer, so the PR would wait until that computer is awake, and the Actions dispatcher starts no Codex sessions today. Accepted trade-off: Claude shares the author's model family.

### Codex-implemented stories stay outside this Epic — 2027-01-01 (PO)

**Chosen:** The new rule covers only the dispatcher's own limit for Claude-implemented stories. `executor:codex` stories keep their separate limit and stop as today.
**Rejected:** The same rule for both — the Codex worker counts its rounds separately and runs on the PO's computer, so it needs a second solution. No limit stop from it was found in the issue and PR conversation comments since 2026-10-14; all 16 came from the dispatcher.

### On a split, the code leaves the PR together with its Blocker findings — 2027-01-01 (PO)

**Chosen:** When the Tech Lead session splits a story:

- the new story gets the moved criterion and a link to every unresolved Blocker finding that belongs to it;
- the code for the moved part is removed from the PR, so the defect cannot reach `main`;
- Blocker findings in the part that stays are fixed in the PR as usual;
- Codex reviews the new head, and an older Codex thread is resolved only on that clean result, as today;
- if the code cannot be removed without breaking something, the session may not split: it picks another way forward or asks the PO.

A Blocker finding is never waived.
**Rejected:** Ask the PO at every split that touches an unresolved Blocker finding — a PR reaches the limit because it has unresolved findings, so most splits would still stop the PO.
**Rejected:** Keep the code in the PR and move only the finding to the new story — in practice that waives a Blocker.

### The follow-on stop for a missing merge owner is a criterion, not separate work — 2027-01-01 (PO)

**Chosen:** A PR that continues after the Tech Lead session's choice, with fix rounds the dispatcher runs, must not stop because its merge owner is missing. The dispatcher already records the merge owner for heads it pushes, so the Epic checks this outcome and builds nothing special for it. The merge-owner rule does not change: a head pushed by hand still stops as today, and missing merge owners with other causes are out of scope.
**Rejected:** Leave it out — nobody would then check that the follow-on stop is gone; it caused 2 of the 6 limit-related stops from 2026-12-25 to 2027-01-01.

### The measure: at least 3 of the first 6 PRs go on without stopping the PO — 2027-01-01 (PO)

**Chosen:** Count PRs, not weeks. Of the first 6 PRs that reach the limit after the change is live, at least 3 go on to merge without the limit stopping the PO.

- Counts as a stop: a question from the Tech Lead session, a new stop after the extra fix rounds, or a missing merge owner after those rounds.
- Does not count: a question about waiving an Out of scope finding; that rule exists already and does not change.
- Source: the comments on GitHub, where the stops are recorded today.
- Baseline: since 2026-10-14, all 10 PRs that reached the limit stopped the PO at least once.

**Rejected:** Stops per week — that number also depends on how much is being built.
**Rejected:** A higher target — 5 of the 10 earlier PRs continued with no visible PO decision, and a higher target could push the session to guess when it should ask.

### When the PO is still asked — 2027-01-01 (PO)

**Chosen:** The Tech Lead session asks the PO, with a recommendation, when the spec or the meaning of a criterion would change, something promised would be dropped, a review, merge or safety gate would be weakened, or none of the three ways forward fits. When the session itself fails, the dispatcher stops for the PO as today.
**Rejected:** Let the PR go on without a recorded choice when the session fails — nobody would then have decided the way forward.

### The reviewer does not mark findings of the same kind — 2027-01-01 (PO)

**Chosen:** Leave it out, to keep the Epic small. The Tech Lead session reads all findings itself.
**Rejected:** Include the optional marking from #1083 — it changes the reviewer's work as well.

## Checked Against

- ADR-009 (the Tech Lead has two parts, a scheduler and refinement sessions), ADR-012 (the Claude session kinds the dispatcher starts) and `docs/ROLES.md` → Tech Lead — conflict: a Tech Lead session at the fix-round limit is a new session kind. Resolved: both ADRs and the role text are updated in a decision-document PR that the PO merges before the dispatcher uses the new session (see Dependencies).
- ADR-009 items 4 and 5 (no product decisions; an answer that changes scope goes into a spec PR) — no conflict. The session asks the PO when the spec or the meaning of a criterion would change.
- ADR-006, ADR-007 and `docs/MERGE-POLICY.md` (Blocker never waived, only the PO waives an Out of scope finding, review threads, approval on the current head) — no conflict. None of these rules changes.
- ADR-012 and `docs/DISPATCHER-CONFIG.md` (subscription, allowance reserve, usage limit) — no conflict. The new session follows the same limits; a pause at a usage limit is a wait, not a failed session.
- ADR-014 (dispatcher rules in tested Python, Bash for running order and session start) — no conflict. The new rules follow it.
- `docs/DISPATCHER-REVIEW-LOOP.md` → Fix round (Maximum fix rounds) — conflict: it says the dispatcher posts a blocker at once above the limit. Resolved: the Epic changes that step and the text with it.
- `docs/DISPATCHER-REVIEW-LOOP.md` → A head left without an owner, and `docs/TAKEOVER-RULES.md` → Merge Takeover — no conflict. The merge-owner rule stays.
- `docs/DISPATCHER-CODEX-WORKER.md` → Fix-round maximum — no conflict. It is a separate limit and stays as it is.
- Spec #418 (the fix-round stop stays outside that Epic, 2026-12-31) — no conflict. This is the separate Epic it names.
- Spec #306 (re-refinement after `/unblock` for a story in flight) — no conflict. A PO answer to the Tech Lead session's question follows that rule.
- Spec #519 (E3, E4: the dispatcher's shell files shrink) and spec #733 (file size limits) — no conflict as long as the counted shell files do not grow (see Dependencies).
- Spec #726 (dispatcher lanes), merged 2027-01-01 — no conflict. By its rule, a session that writes no code runs in the short lane, so the Tech Lead session belongs there once that lane runs model sessions; the extra fix rounds run in the long lane. Until then one model session runs at a time, as today. Both Epics amend ADR-012 (see Dependencies).
- Issue #1083 — the proposal behind this Epic. This spec differs from it in one point: up to `CODEX_FIX_ROUND_MAX` extra rounds instead of one.

## Delegated to the Tech Lead

- How the work is split into Features and stories, and their order, within the pre-mortem's rule that one early story runs the whole chain on a real PR before the split is built.
- Which Claude model the session uses.
- The form of the message to the PO and where it is shown.
- How the choice is recorded on GitHub and how the extra rounds are counted.

## Dependencies

- Hard: the update of ADR-009 and ADR-012, in a decision-document PR that the PO merges, before the dispatcher uses the new session.
- Soft: Epic #726 changes the same dispatcher code and also amends ADR-012. Neither Epic waits for the other; the later ADR-012 change builds on the one already merged.
- Soft: Epic #519 and Epic #733 change the same dispatcher code. They do not block this Epic, but the dispatcher's counted shell files may not grow.

## Pre-mortem

Assume the Epic failed. Name each risk that could make it fail, with its mitigation (or the reason it is accepted).

- **Risk:** The session always picks "continue", and fix rounds are spent for nothing.
  **Mitigation:** It runs once per PR and must give its reason, and the PO sees every choice.
- **Risk:** "Set a boundary" becomes a way to lower the requirement.
  **Mitigation:** The session must ask the PO when the meaning of a criterion would change. Codex reviews every new head as usual.
- **Risk:** The new session works in tests but not in the real environment.
  **Mitigation:** One early story runs the whole chain on a real PR, from the limit through the choice and a fix round to merge, before the split is built.
- **Risk:** The part that was split off is forgotten.
  **Mitigation:** The new story belongs to the same Feature, which cannot close before the story is done.
- **Risk:** The Claude allowance runs out faster.
  **Mitigation:** Today's reserve and limits apply to the new session and the extra rounds. When the allowance is used up, the PR waits.
- **Risk:** It takes a long time before 6 PRs have reached the limit.
  **Mitigation:** Accepted. The Epic stays open until then.

Lessons read: docs/lessons/run-the-real-chain-early.md

## Open Questions

None.
