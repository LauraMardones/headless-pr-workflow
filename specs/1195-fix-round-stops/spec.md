# Epic #1195: Fix-round stops: a Tech Lead decides the way forward

**Epic issue:** #1195

## Goal

When a PR reaches the fix-round limit, a Tech Lead session decides the way forward. The PO is stopped only when a new decision is needed. The review and merge rules do not change.

Today the dispatcher stops above `CODEX_FIX_ROUND_MAX` and waits for the PO. It does not say why the PR needed so many rounds or what to do next.

For whom: the PO, who has to work out the way forward at every such stop.

Why now: from 2026-12-25 to 2027-01-01, 6 of 29 stops came from the limit: 4 limit stops (#738 and #1174, two each) and 2 follow-on stops because the merge owner was missing. Since 2026-10-14 there were 16 limit stops on 10 PRs. In 5 of those PRs the issue and PR conversation comments show no PO decision: the work just continued.

## Scope

In:

- <…>

Out:

- <…>

## Acceptance Criteria

- **E1:** <An outcome the PO can verify at Epic closure.>
  - **Verified by:** <How the PO checks it at closure, e.g. a usage scenario, a measurement, or a named test.>
- **E2:** <…>
  - **Verified by:** <…>

## Decisions

### <Decision title>

**Chosen:** <…>
**Rejected:** <alternative> — <why>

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
