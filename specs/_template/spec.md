# Epic #<number>: <title>

**Epic issue:** #<number>

## Goal

<What changes, for whom, and why now. A few sentences.>

## Scope

In:

- <…>

Out:

- <…>

## Acceptance Criteria

Criteria-writing rules (`docs/CRITERIA-WRITING.md`): write a separate criterion for each outcome that can pass or fail on its own; write an evidence plan for each new or changed criterion before work starts, on a nested `**Verified by:**` line in the form `Setup: …; Pass: …; Evidence: …`. A new or changed criterion without a non-blank line fails the `verification_line` check; an unchanged one is left alone. A scope change of a criterion after work started follows the normal path (`/spec` for an Epic criterion, ADR-009 item 5).

Form: `- [ ] **E<n>** — <outcome>` with a nested `  - **Verified by:** Setup: …; Pass: …; Evidence: …` line.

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

