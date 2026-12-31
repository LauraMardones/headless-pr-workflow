# A credential switch covers every script that inherits the credential

Tags: workflow, implement, dispatcher
Seen in: #530
Source: P1 findings of #666, in the closure comment of #633 (https://github.com/LauraMardones/headless-pr-workflow/issues/633#issuecomment-8079326197)

## Lesson

When a job's default token changes, every script that inherits it changes identity too, also the scripts the diff does not touch.

## Why

On the PR of #666 the poll's `GH_TOKEN` became the App's, and `scripts/flow-review.sh`, called by the poll, still read the board with it. The App cannot see the board, so after a merge the poll would have continued without flow-health data. The Codex review found it before the merge; no test did.

## How to apply

Before the switch, search `scripts/` and `src/` for each kind of call the new credential cannot make, include direct `curl` calls, and add a test with a different sentinel per token for each script found.
