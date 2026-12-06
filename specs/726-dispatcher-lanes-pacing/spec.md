# Epic #726: Dispatcher lanes and weekly allowance pacing

**Epic issue:** #726

## Goal

Today the dispatcher runs one session at a time. A short job (a refinement, a review or a merge) waits behind an implementation session that can run for about three hours, so the PO sees the flow stand still. Five-hour windows that the dispatcher does not use are lost allowance.

This Epic first checks whether the provider's terms allow two unattended sessions at once. If the PO accepts that check, short jobs get their own lane beside one long implementation lane. Then the dispatcher paces its use of the weekly allowance, so the allowance above the PO's reserve is used by the end of the week, rather than running out early or being left unused.

## Scope

In:

- A check of Anthropic's terms for two unattended sessions at once, recorded as an amendment to ADR-012 that the PO merges. Nothing else in this Epic starts before that merge.
- Two lanes: a long lane for implementation and fix rounds, and a short lane for refinement, review, merge and cleanup. Each lane runs at most one session.
- One writer of the dispatcher's saved state, also while two sessions run.
- The allowance check before every session in both lanes, with the PO's reserve kept.
- One log per session, so the PO can read the two lanes apart.
- Weekly pacing: the dispatcher compares the weekly allowance left with the time left of the week, and starts or holds the long lane accordingly.

Out:

- More than two sessions at once, also under pacing.
- A single-lane fallback (short jobs first in one queue) if the PO does not merge the ADR-012 amendment.
- Codex sessions (Epic #518).
- Changes to the merge, review or PO gates.
- Smaller stories and shorter sessions (Feature #564, Epic #418).
- Live progress of a running session in the log (#717).

## Acceptance Criteria

- **E1:** <An outcome the PO can verify at Epic closure.>
  - **Verified by:** <How the PO checks it at closure, e.g. a usage scenario, a measurement, or a named test.>
- **E2:** <…>
  - **Verified by:** <…>

## Decisions

### The terms check comes first, and the Epic stops if the PO does not accept it — 2026-12-06

**Chosen:** The Epic starts with a check of Anthropic's terms for two unattended sessions at once (2026-12-01). The result is an amendment to ADR-012, which today reads "one session at a time keeps to a fair reading" of "ordinary, individual usage". The PO decides by merging the amendment or not (ADR-011). The PO's view is that two sessions at once is ordinary human behavior. Two lanes are built only after the merge. If the PO does not merge it, the Epic stops and returns to the PO; no fallback is built.
**Rejected:** A single-lane fallback (short jobs first in one queue, with pacing) — with one session a short job still waits for the running implementation, and pacing can then only slow down, so it delivers little for an Epic. Two sessions at once without the check — the stake is the PO's account, including the PO's own interactive use.

### Two lanes first, then weekly pacing — 2026-12-01

**Chosen:** The first delivery is two lanes. Weekly pacing follows in the same Epic.
**Rejected:** Both at once — a larger first step. Pacing first — with one session pacing can only slow down, and the felt problem is waiting.

### Which jobs run in which lane — 2026-12-02

**Chosen:** The short lane runs refinement, review, merge and cleanup. The long lane runs implementation and fix rounds.
**Rejected:** Fix rounds in the short lane — a fix round can run as long as an implementation and would block the short jobs again.

### At most two sessions, also under pacing — 2026-12-02

**Chosen:** The dispatcher never runs more than two sessions at once. Pacing only decides whether the long lane starts or waits.
**Rejected:** Pacing that opens a third lane when the dispatcher is behind pace — it goes beyond the two sessions the terms check covers.

### The PO's reserve stays, for now — 2026-12-01

**Chosen:** The reserve of the five-hour and weekly allowance for the PO's own use (Epic #160, 2026-10-01) stays, in both lanes. The goal "use the whole allowance" means the allowance above the reserve. The PO may revisit this later.
**Rejected:** Using the whole allowance including the reserve — the PO keeps room for their own work for now.

## Checked Against

- <ADR, `docs/*.md` section, or parent-issue decision> — <no conflict | conflict and how it is resolved>

## Delegated to the Tech Lead

- <Choices refinement may make on its own, e.g. slicing, technical approach, ordering.>

## Dependencies

- <Other Epics or external work this depends on, or "None".>

## Open Questions

None.
