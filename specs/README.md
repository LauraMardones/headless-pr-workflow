# Epic Specs

Each Epic's specification lives here as `specs/<epic-number>-<slug>/spec.md`, optionally with `plan.md` (ADR-008). `spec.md` covers planning and analysis (what and why); `plan.md` covers design (how). The PO writes them with the Analyst in a spec session (`/spec`). Merging the spec PR approves the specification (ADR-011) and starts work on the Epic. Refinement breaks it down (ADR-009), so no `tasks.md` is committed.

The spec session creates the Epic issue once the PO decides to pursue the idea and before any spec file is written, so the spec folder and the spec PR can use its number. `/spec` takes no number for a new Epic; `/spec <number>` resumes an interrupted specification or starts a scope change. The spec PR refers to the Epic with `Refs #<number>`, never `Closes`, `Fixes` or `Resolves`, which would close the Epic on merge (ADR-008).

Start from [`_template/spec.md`](_template/spec.md).

## Definition of Ready for Refinement

A spec PR is merged only when every item below holds. The aim is that refinement raises decision blockers only for real product questions, not for things the spec could have settled.

- [ ] **Goal and problem** state what changes for whom, and why now.
- [ ] **Scope** lists what is in and what is out.
- [ ] **Epic acceptance criteria** have ids (`E1`, `E2`, …). Each is an outcome the PO can verify at Epic closure, not an implementation step, and states **Verified by:** how the PO checks it. Criteria-writing rules (`docs/CRITERIA-WRITING.md`): write a separate criterion for each outcome that can pass or fail on its own; write an evidence plan for each new or changed criterion before work starts, on a nested `**Verified by:**` line in the form `Setup: …; Pass: …; Evidence: …`. A new or changed criterion without a non-blank line fails the `verification_line` check; an unchanged one is left alone. A scope change of a criterion after work started follows the normal path (`/spec` for an Epic criterion, ADR-009 item 5). Form: `- [ ] **E<n>** — <outcome>` with a nested `  - **Verified by:** Setup: …; Pass: …; Evidence: …` line.
- [ ] **Decisions** record every product choice made during specification, with the rejected alternatives.
- [ ] **Checked against** names the ADRs, `docs/*.md` and parent-issue decisions the specification was checked against, and states any conflict found, resolved or intentionally superseded (a supersession comes with its own ADR PR).
- [ ] **Delegated to the tech lead** lists what refinement may decide on its own, such as slicing, technical approach and ordering. Everything not listed and not already decided is a product question.
- [ ] **Dependencies** on other Epics or external work are listed.
- [ ] **Pre-mortem** names the risks that could make the Epic fail, each with a mitigation or the reason it is accepted, and the lesson files read. A mitigation that changes scope is a PO decision recorded under Decisions. Specs merged before this section existed are exempt from the heading (a fixed list in `scripts/spec-check`); every later spec needs it, and `scripts/spec-check` checks the heading. An exempt spec may gain a Pre-mortem without a code change, and the list takes no new entries.
- [ ] **Open questions: none.** Every question is answered under Decisions or delegated.

The section headings and an empty Open Questions section are checked by `scripts/spec-check`, which `/spec` runs on the pushed `spec.md`. The rest is checked by the PO and the Analyst in the spec session before the PR is opened.

## Acceptance Criteria Levels

| Level | Written by | Content | Traces to |
|---|---|---|---|
| Epic (`E1`) | PO, in this spec | Outcome | — |
| Feature (`F1.1`) | Refinement | Capability | At least one Epic criterion |
| Story, Task, Bug | Refinement, just-in-time | Testable behavior | At least one Feature criterion |

Every Epic criterion is covered by at least one Feature criterion. A criterion with no parent adds scope and is not allowed (ADR-009). `scripts/criteria-check --epic <n>` checks that every Epic criterion is covered and every Feature, Story, Task and Bug criterion names its parent. Closed issues created before 2026-11-07 that carry no criterion ids are skipped (ADR-019), and the Epic body's coverage table traces an Epic criterion that only those issues delivered (ADR-018).

## Changing a Spec

Any scope change is a new spec PR. A decision-blocker answer that only clarifies, without changing scope, is recorded under the issue's `## Decisions` instead (ADR-009).
