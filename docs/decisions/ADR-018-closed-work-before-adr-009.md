# ADR-018: Closed work from before ADR-009 is traced by the Epic's coverage table

**Status:** Accepted; amended by ADR-019 (Decisions 1 and 2: closed, created before 2026-11-07, no criterion ids)
**Date:** 2026-12-03
**Related:** Epic #530 (spec #530 → Decisions, 2026-11-28, "Closed work from before ADR-009 is skipped by the criteria check"; PR #690), issue #615, Feature #693, ADR-008, `docs/REFINEMENT-PIPELINE.md`
**Amends:** ADR-009 (item 3)
**Effective when:** issue #615, the change to `scripts/criteria-check` and `/verify-closure`, is merged. Until then the check reports closed work from before 2026-10-01 as before.

## Context

ADR-009 item 3 says every criterion names its parent, and a criterion without a parent is not allowed. Criterion ids came with ADR-009, so issues closed before it have none. Issue #615 ran `scripts/criteria-check --epic 160` on 2026-11-20 and got 603 findings. Most of them are on Features and stories that have no criterion ids. With those findings, `/verify-closure 160` cannot pass. Spec #530 records the PO's scope change of 2026-11-28 (PR #690).

## Decision

1. `scripts/criteria-check` skips every child issue closed before 2026-10-01, the date ADR-009 introduced criterion ids. A skipped issue gives no finding.
2. Open issues and issues closed on or after 2026-10-01 are checked in full.
3. For an Epic criterion that no Feature criterion covers, its row in the Epic body's coverage table is the trace when the row names at least one skipped issue. Every issue that row names must be closed.
4. ADR-009 item 3 still applies to all other work. There, a criterion without a parent is still not allowed.

## Consequences

- Issue #615 changes `scripts/criteria-check`, `.claude/commands/verify-closure.md`, `docs/REFINEMENT-PIPELINE.md` and `specs/README.md` to match Decisions 1 to 3.
- Rejected: a coverage table with no cut-off, because it would also hide a missing trace on work refined after ADR-009.
- Rejected: retro-fitting the closed issues with criterion ids, because hundreds of closed issues would be edited and the Epic criteria would need a human mapping.
- Rejected: a listed exception for some issues, because the list changes without a rule and can drift.
- Revisit if an issue closed before 2026-10-01 is reopened, or if a coverage-table row turns out to be the only trace of an Epic criterion that was never delivered.
