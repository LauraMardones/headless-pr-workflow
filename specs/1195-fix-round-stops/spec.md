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

- <ADR, `docs/*.md` section, or parent-issue decision> — <no conflict | conflict and how it is resolved>

## Delegated to the Tech Lead

- <Choices refinement may make on its own, e.g. slicing, technical approach, ordering.>

## Dependencies

- <Other Epics or external work this depends on, or "None".>

## Pre-mortem

Assume the Epic failed. Name each risk that could make it fail, with its mitigation (or the reason it is accepted).

- **Risk:** <what could make the Epic fail.>
  **Mitigation:** <what prevents or limits it, or why it is accepted.>

Lessons read: <paths from scripts/lessons match --tag spec | none matched | unreadable: <reason>>

## Open Questions

None.
