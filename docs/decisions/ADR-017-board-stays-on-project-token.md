# ADR-017: The board stays on PROJECT_TOKEN, the App takes the rest

**Status:** Accepted
**Date:** 2026-11-28
**Related:** Epic #530 (spec #530 → Decisions, 2026-11-27, "The board stays on `PROJECT_TOKEN`, the App takes the rest"; PR #688), issue #664, issue #689, Feature #633, ADR-012, ADR-014, `docs/DISPATCHER-CONFIG.md`
**Amends:** ADR-016 (Decisions 1 and 3)
**Effective when:** issue #666, the work that switches the dispatch job to the App's token, is merged. Until then the workflows use `PROJECT_TOKEN` as `docs/DISPATCHER-CONFIG.md` describes.

## Context

ADR-016 Decision 4 left one thing unproven: whether the App `hpw-automation` can write the user-owned Projects v2 board. Issue #664 ran the proof (runs 45903090636, 45941082064 and 45941549614). The App's token was refused for `board-read` and `board-write` (`no Projects v2 board is visible on LauraMardones/headless-pr-workflow`); `branch-protection` and `review-requests` were ok. Spec #530 records the PO's scope change of 2026-11-27 (PR #688): the board stays on `PROJECT_TOKEN`.

## Decision

1. Every read and write of the Projects v2 board, board-status included, runs with `PROJECT_TOKEN`.
2. The dispatcher's other calls and the sessions it starts, `git push` included, run under the App.
3. The App has repository access and administration read, and no board permission.
4. Decisions (1) to (3) replace ADR-016 Decision 1 (board-status runs under the App) and Decision 3 (the App's board write permission). ADR-016 Decisions 2 and 5 stand.
5. ADR-016 Decision 4 (the board-write proof, then a new PO decision) is answered by the proof's result and the spec's scope change; no further decision is open.

## Consequences

- ADR-012 (Consequences, "The Claude session holds `PROJECT_TOKEN`…"): no edit, because its last sentence says the dispatcher-started sessions move to the App, which still holds.
- ADR-014 (Decision, "Transport", `GH_TOKEN`, "which is `PROJECT_TOKEN` in the workflow"): no edit, because it holds for the board writer jobs, and ADR-016 → Consequences already says to read it as the token the workflow sets in `GH_TOKEN`.
- The saving is smaller than ADR-016 expected: the board reads still spend `PROJECT_TOKEN`'s calls.
- Revisit if the evidence of Feature #633 (F3.8) shows that `PROJECT_TOKEN`'s limit still stops the dispatcher, or if the App's own limit is reached.
