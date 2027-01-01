# Epic #726: Dispatcher lanes and weekly allowance pacing

**Epic issue:** #726

## Goal

Today the dispatcher runs one job at a time. A short job (a merge, a refinement or a review) waits behind an implementation session that can run for about three hours, so the PO sees the flow stand still. PR #1066 was ready to merge at 15:38 on 2026-12-27 and was merged at 16:08, because the run that held the dispatcher was busy with other stories. Of 82 PRs the dispatcher merged between 2026-12-15 and 2027-01-01, half waited about 5 minutes or less, but 21 waited more than 15 minutes and 10 more than 30.

After this Epic, short jobs flow beside a long implementation, for the PO who waits for finished work. It is delivered in three steps: the dispatcher finishes work in flight before each new story, merge and cleanup get their own short lane, and refinement and review join that lane once the PO has accepted a check of the provider's terms. It matters now because the PO writes specs while the dispatcher builds, so more finished work queues behind long sessions.

## Scope

In:

- **Work in flight before every new story.** The dispatcher looks for all work in flight before each new story in a run, not only when the run starts: merge and cleanup first, then fix rounds and reviews, then a new story.
- **A short lane for merge and cleanup.** They run beside a running model session. They start no model session, so there is still one model session at a time.
- **A merge hold the PO can set and remove** without a code change. While it is set, the dispatcher merges nothing and its other work goes on. It gives `/verify-closure` a `main` that the dispatcher does not move. A Slack reminder tells the PO about a hold that has been left on.
- **A check of Anthropic's terms** for two unattended sessions at once, recorded as an amendment to ADR-012 that the PO merges. No second model session runs at the same time before that merge.
- **Refinement and review in the short lane**, after that merge. The long lane runs implementation and fix rounds. Each lane runs at most one model session.
- One writer at a time of the dispatcher's saved state, also while two lanes run.
- The existing checks in both lanes: file overlap, dependencies, the limit on stories in implementation, the allowance reserve, the daily session limit, the failure stop and the pause switch.
- One log per session, so the PO can read the two lanes apart.

Out:

- Pacing the weekly allowance over the week. It becomes an Epic of its own later.
- A different reserve for each lane.
- More than two model sessions at once.
- A change to what `/verify-closure` requires of `main`, and automatic closure by the dispatcher.
- Merging a PR whose spec record is stale. The dispatcher still waits for a new refinement.
- Codex sessions (Epic #518).
- Changes to the merge, review or PO gates.
- Smaller stories and shorter sessions (Epic #418).

## Acceptance Criteria

- **E1:** When a run has finished one story, it takes the work in flight that is due before it starts another new story: merge and cleanup first, then fix rounds and reviews.
  - **Verified by:** A test with a run of two stories where a PR becomes ready to merge during the first one, and the log of one real run that merged a PR between two stories.
- **E2:** A PR that is ready to merge is merged and cleaned up while an implementation session is still running.
  - **Verified by:** One real PR whose merge time lies between the start and the end of an implementation session in the run logs.
- **E3:** Ready PRs no longer wait long. Of the first 20 PRs the dispatcher merges after the short lane is on, at least 18 are merged within 15 minutes of being ready, and none waits more than 30 minutes.
  - **Verified by:** A list of the 20 PRs with the time each was ready, the time it was merged and the wait. A PR is ready when its required checks are green and its approval holds for the current head. Time under the PO's merge hold, and time when a stale spec record holds the PR, is not counted; the list shows that time separately.
- **E4:** The PO can hold the dispatcher's merges, close a Feature or Epic with `/verify-closure`, and release the hold, while the dispatcher's other work goes on.
  - **Verified by:** One real closure: with the hold set, a ready PR stays unmerged and other dispatcher work runs; the closure completes on an unchanged `main`; after the release the PR is merged without further PO action. In addition, a test where a hold that has been on for 4 hours with a ready PR waiting sends one Slack reminder and stays on.
- **E5:** After the PO has merged the ADR-012 amendment, a refinement or a review runs while an implementation session is running, and the dispatcher never has more than two model sessions at once.
  - **Verified by:** The merged amendment, run logs where a refinement or review overlaps an implementation in time, and a test that refuses a third session.
- **E6:** Two lanes at once lose or double nothing and weaken no check.
  - **Verified by:** Tests where both lanes run at the same time: no saved state is lost, no story or merge starts twice, and the file-overlap, dependency, story-limit, reserve, daily-limit, failure-stop and pause-switch checks still refuse a start. In addition, the run logs behind E3 and E5 show no lost notification, no story started twice and no session started below the reserve.

## Decisions

### The terms check comes first, and the Epic stops if the PO does not accept it — 2026-12-06

**Chosen:** The Epic starts with a check of Anthropic's terms for two unattended sessions at once (2026-12-01). The result is an amendment to ADR-012, which today reads "one session at a time keeps to a fair reading" of "ordinary, individual usage". The PO decides by merging the amendment or not (ADR-011). The PO's view is that two sessions at once is ordinary human behavior. Two lanes are built only after the merge. If the PO does not merge it, the Epic stops and returns to the PO; no fallback is built.
**Rejected:** A single-lane fallback (short jobs first in one queue, with pacing) — with one session a short job still waits for the running implementation, and pacing can then only slow down, so it delivers little for an Epic. Two sessions at once without the check — the stake is the PO's account, including the PO's own interactive use.

Replaced in part on 2027-01-01 by "Work in flight before every new story, without waiting for the terms check" and "Merge and cleanup get the short lane first". The check still comes before two model sessions at once.

### Two lanes first, then weekly pacing — 2026-12-01

**Chosen:** The first delivery is two lanes. Weekly pacing follows in the same Epic.
**Rejected:** Both at once — a larger first step. Pacing first — with one session pacing can only slow down, and the felt problem is waiting.

Replaced in part on 2027-01-01 by "Weekly pacing becomes its own Epic".

### Which jobs run in which lane — 2026-12-02

**Chosen:** The short lane runs refinement, review, merge and cleanup. The long lane runs implementation and fix rounds.
**Rejected:** Fix rounds in the short lane — a fix round can run as long as an implementation and would block the short jobs again.

### At most two sessions, also under pacing — 2026-12-02

**Chosen:** The dispatcher never runs more than two sessions at once. Pacing only decides whether the long lane starts or waits.
**Rejected:** Pacing that opens a third lane when the dispatcher is behind pace — it goes beyond the two sessions the terms check covers.

### The PO's reserve stays, for now — 2026-12-01

**Chosen:** The reserve of the five-hour and weekly allowance for the PO's own use (Epic #160, 2026-10-01) stays, in both lanes. The goal "use the whole allowance" means the allowance above the reserve. The PO may revisit this later.
**Rejected:** Using the whole allowance including the reserve — the PO keeps room for their own work for now.

### All work in flight is taken before a new story — 2027-01-01

**Chosen:** Before each new story in a run, the dispatcher takes all work in flight: merge and cleanup, then fix rounds and reviews. This is the order a run already follows at its start. The PO accepts that a new story can wait for a long fix round.
**Rejected:** Only merge and cleanup between stories — it uses no allowance, but fix rounds and reviews would still wait for the next run.

### Work in flight before every new story, without waiting for the terms check — 2027-01-01

**Chosen:** This step is built at once. It still runs one session at a time, so the terms check does not concern it. It stays even if the PO rejects the ADR-012 amendment.
**Rejected:** Keep the 2026-12-06 rule that nothing in the Epic starts before the check — the benefit would wait for no reason.

### Merge and cleanup get the short lane first — 2027-01-01

**Chosen:** The short lane starts with merge and cleanup only, before the terms check. They start no model session, so there is still one model session at a time. Refinement and review join after the PO has merged the ADR-012 amendment. If the PO does not merge it, the merge lane stays and the rest returns to the PO.
**Rejected:** The whole short lane at once — one step less to build and test, but nothing would run beside an implementation until the check is accepted.

### The same reserve in both lanes — 2027-01-01

**Chosen:** Both lanes use the same reserve settings (10% of the five-hour and 11% of the weekly allowance on 2027-01-01). More of each five-hour window can be used and no new setting is needed. The PO accepts that a long session can use the last of a window, so that refinement and review wait until it resets. Merge and cleanup are not affected.
**Rejected:** A higher reserve for the long lane — it keeps room for short jobs, but that allowance is lost when there are none.

### Weekly pacing becomes its own Epic — 2027-01-01

**Chosen:** Weekly pacing leaves this Epic and becomes an Epic of its own later. This Epic gets smaller and can close sooner, and the lanes first show how much of the week is used. The PO accepts that the allowance can still run out early or be left over until then.
**Rejected:** Keep pacing here, as decided on 2026-12-01 — the whole goal in one Epic, but larger and closed later.

### A merge hold for closures — 2027-01-01

**Chosen:** The PO sets a hold before `/verify-closure` and removes it after the closure. Only the dispatcher's merges wait; its other work goes on. What `/verify-closure` requires does not change. The PO accepts having to remember to remove the hold.
**Rejected:** A milder requirement on `main` in `/verify-closure` — a larger change to a safety check, which belongs with the later Epic on automatic closure. No change — the PO would stop the whole dispatcher during each closure.

### How the shorter wait is measured — 2027-01-01

**Chosen:** Nine of ten of the first 20 PRs are merged within 15 minutes of being ready, and none waits more than 30. Time under the PO's merge hold is not counted. Time when a stale spec record holds the PR is not counted either: the longest wait measured, 200 minutes for PR #1182, had that cause and no lane can shorten it.
**Rejected:** All 20 within 15 minutes — one late run at GitHub could block the closure. One example of a merge during an implementation — it does not show that the everyday wait is shorter. Counting stale-spec time — a spec change during the measurement could fail the target although the lanes work.

### A Slack reminder for a hold that is left on — 2027-01-01

**Chosen:** The PO gets a Slack reminder when the hold has been on for 4 hours and a PR is waiting. The hold stays until the PO removes it, so `main` never moves in the middle of a closure.
**Rejected:** A hold that ends by itself after 4 hours — a closure that takes longer could need a new check and a new `yes`. Only a line in the run log — the PO would notice the hold only after wondering why nothing is merged.

## Checked Against

- ADR-012 (session start mechanism) — conflict for two model sessions: its Consequences say "One session at a time keeps to a fair reading". Resolved by order: the amendment is its own decision-document PR, and no second model session runs before the PO merges it. The first two steps keep one model session and have no conflict.
- ADR-010 (the board shows the current state) — no conflict. The board keeps its one writer, which already runs in a job of its own.
- ADR-011 (decision documents) — no conflict. The PO merges this spec and the ADR-012 amendment.
- ADR-013 (dispatcher trigger) — no conflict. The five-minute trigger stays.
- ADR-014 (dispatcher building blocks) — no conflict. New decision rules go into Python, and saved state goes through its block. One writer at a time is a requirement here (E6).
- ADR-016 (GitHub App) — no conflict. The lanes use the same App identity.
- `docs/MERGE-POLICY.md` — no conflict. Every merge passes the same gates with a fresh refresh. The merge hold can only stop a merge, never allow one.
- `docs/DISPATCHER-CONFIG.md` → "Order of actions in a run" and "Gates" — changed by this Epic: it describes one model session at a time through one workflow queue. The stories that change the behavior update the text.
- `.claude/commands/verify-closure.md` — no conflict. It still requires `main` to be unchanged from the technical check to the closure.
- Spec #160 → E5 and the reserve decision of 2026-10-01 — no conflict. The story limit, file overlap, usage limit, reserve and pause switch apply in both lanes.
- Spec #519 → E3 — no conflict, but a limit: `scripts/dispatcher-invoke.sh` has 2,872 lines, its ceiling, so this Epic cannot grow it.
- Spec #418 → Scope → Out — no conflict. Session guards and story size are not changed here.
- Epic #726's issue body and the PO's comment of 2027-01-01 — the body names weekly pacing, which is now out of scope by the PO's decision above.

## Delegated to the Tech Lead

- Slicing into Features and Stories, and their order, within the order of the three steps.
- The technical form of the two lanes, and how one writer at a time of the saved state is kept.
- How the merge hold is set and shown, provided that the PO can set and remove it without a code change, it also holds merges in a run that has already started, and a hold that is set is visible to the PO.
- Which lane a job kind not named here runs in: a session that writes code runs in the long lane, every other one in the short lane.
- The order between refinement and review in the short lane. Merge and cleanup always come first.
- How the waits in E3 are collected, provided that the time ready, the time merged and the excluded time can be checked on GitHub or in the run logs.

## Dependencies

- The PO's merge of the ADR-012 amendment, before refinement and review join the short lane (E5). The two first steps do not depend on it.
- No hard dependency on another Epic.

## Pre-mortem

Assume the Epic failed. Name each risk that could make it fail, with its mitigation (or the reason it is accepted).

- **Risk:** Two lanes write the saved state at the same time, so a notification, a session count or an allowance stop is lost.
  **Mitigation:** One writer at a time is a requirement with its own tests (E6), and it is in place before the short lane is turned on.
- **Risk:** The lanes work in tests but not on GitHub, and the basic faults are found last.
  **Mitigation:** An early story takes one small real PR through merge and cleanup beside a running session. The stories that build on the lane depend on it.
- **Risk:** More merges during an implementation move `main`, so the story branch gets a conflict and needs an extra round.
  **Mitigation:** The file-overlap check and today's conflict round stay. The remaining risk is accepted, because finished work reaches `main` sooner.
- **Risk:** The PO forgets the merge hold, and ready PRs pile up unseen.
  **Mitigation:** The Slack reminder after 4 hours.
- **Risk:** Two model sessions use up the allowance early in the week, and the PO's own work is affected.
  **Mitigation:** The reserve and the daily session limit apply in both lanes. An early end of the week's allowance is accepted until weekly pacing has its own Epic.
- **Risk:** The PO does not accept the terms check.
  **Mitigation:** The first two steps do not depend on it and stay. E5 then returns to the PO as a scope change.
- **Risk:** Two lanes read GitHub more often and reach its request limit, so both stop.
  **Mitigation:** The stories that turn on a lane compare the requests per hour before and after, from the API usage each run already reports. Today's stop at the request limit stays.

Lessons read: docs/lessons/run-the-real-chain-early.md

## Open Questions

None.
