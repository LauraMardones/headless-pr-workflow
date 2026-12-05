# ADR-019: Closed work refined before criterion ids is skipped by the criteria check

**Status:** Accepted
**Date:** 2026-12-04
**Related:** Epic #530 (spec #530 → Decisions, 2026-12-04, "Closed work refined before criterion ids is skipped, not only work closed before 2026-10-01"; PR #760), issues #759 and #693, ADR-009, ADR-018
**Amends:** ADR-018 (Decisions 1 and 2)
**Effective when:** issue #759, the change to `scripts/criteria-check` and `/verify-closure`, is merged. Until then the check skips only issues closed before 2026-10-01, as ADR-018 says.

## Context

ADR-018 skips closed work from before 2026-10-01, the date ADR-009 introduced criterion ids. Criterion ids were not written on that date. The refinement commands began writing `Criterion prefix:` lines and `AC <n> serves F<k>.<m>` phrases on 2026-11-07 (commits `ba35b56`, `04fd9da`). Issues refined in between have no ids. After #615 (PR #758), `scripts/criteria-check --epic 160` on `main` at `7de67e0` still reports 378 findings, all on such closed issues. Spec #530 records the evidence and the PO's decision of 2026-12-04 (PR #760). The code change is in #759.

## Decision

1. `scripts/criteria-check` skips a closed child issue that was created before 2026-11-07 and carries no criterion ids in the form the check reads: no `Criterion prefix:` line on a Feature, no `AC <n> serves F<k>.<m>` phrase on a Story, Task or Bug. A skipped issue gives no finding.
2. Open issues, issues created on or after 2026-11-07, and issues that carry criterion ids are checked in full.
3. ADR-018 Decisions 1 and 2 are replaced by Decisions 1 and 2 of this ADR. ADR-018 Decisions 3 and 4 stand unchanged, so the coverage-table trace and ADR-009 item 3 for all other work still apply.

## Consequences

- Issue #759 changes `scripts/criteria-check`, `.claude/commands/verify-closure.md`, `docs/REFINEMENT-PIPELINE.md` and `specs/README.md` to match Decisions 1 to 3.
- Rejected: keep the closed date 2026-10-01, because #160 keeps 378 findings and cannot pass `/verify-closure`.
- Rejected: skip every closed issue with no criterion ids, whatever its date, because a newer issue that lost its ids by mistake would be skipped without a finding.
- Rejected: skip every closed issue created before 2026-11-07, with or without ids, because old issues that do carry ids would no longer be checked.
- Rejected: skip open issues too, because an Epic could pass the check while old work without a trace is still open.
- Revisit if an issue skipped by this rule is reopened without criterion ids, or if a skipped issue turns out to be the only trace of an Epic criterion that was never delivered.
