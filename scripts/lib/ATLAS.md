# scripts/lib

Detailed maps: [dispatcher decisions](../../docs/DISPATCHER-DECISIONS.md), [review loop](../../docs/DISPATCHER-REVIEW-LOOP.md), [configuration](../../docs/DISPATCHER-CONFIG.md).

<!-- atlas:generated:start -->
- [`app-token.sh`](app-token.sh) — Starts and stops the App token broker and exports the App token for the dispatch job. (136 lines)
- [`app_token.py`](app_token.py) — The App installation token of the dispatch job, renewed before it expires (issue #666, ADR-016, ADR-017). (293 lines)
- [`claude-session.sh`](claude-session.sh) — Shared helper that starts every Claude Code process on the PO's subscription token. (91 lines)
- [`conflict-round.sh`](conflict-round.sh) — Shim that asks `hpw` what a review-loop story's conflicting PR needs. (29 lines)
- [`decision-blocker.sh`](decision-blocker.sh) — Turns a decision Blocked Declaration comment into the decision_blocker Slack context. (52 lines)
- [`evidence-pending.sh`](evidence-pending.sh) — Writes and reads the evidence-pending comment for durable text that could not be posted. (28 lines)
- [`in-flight.sh`](in-flight.sh) — Finds the work in flight from GitHub facts, never from a board status. (214 lines)
- [`limits.sh`](limits.sh) — Shared check of the WIP and queue limits set in repository variables. (33 lines)
- [`review-routing.sh`](review-routing.sh) — Shim that picks the review path of a story through `hpw dispatcher admission`. (20 lines)
- [`scheduler.sh`](scheduler.sh) — Asks the scheduler for the next new-work action and reads its JSON. (65 lines)
- [`turn-count-hook.sh`](turn-count-hook.sh) — Claude Code PostToolUse / PostToolUseFailure hook that tells a running /implement session its turn count (issue #1059). (42 lines)
<!-- atlas:generated:end -->
