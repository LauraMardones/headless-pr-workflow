# scripts

Detailed maps: [PR automation map](../docs/PR-AUTOMATION-MAP.md) and [dispatcher decisions](../docs/DISPATCHER-DECISIONS.md).

<!-- atlas:generated:start -->
- [`ac-summary.sh`](ac-summary.sh) — Extract Markdown checklist lines from an issue's Acceptance Criteria and (89 lines)
- [`app-token-proof.sh`](app-token-proof.sh) — Prove what the GitHub App's installation token (in GH_TOKEN) can do (issue #664, F3.1). (219 lines)
- [`codex-allowance.sh`](codex-allowance.sh) — Reads the Codex allowance outside the sandbox and prints it for the allowance hook. (19 lines)
- [`codex-eligibility.sh`](codex-eligibility.sh) — Eligibility hook that tells the local Codex worker whether it may start a session. (21 lines)
- [`codex-run.sh`](codex-run.sh) — Scheduled WSL 2 launcher that claims one item and starts a sandboxed Codex session. (190 lines)
- [`codex-worker.sh`](codex-worker.sh) — Entry point of the local Codex worker: claim, progress and finish calls. (36 lines)
- [`criteria-check`](criteria-check) — Check that every criterion in one Epic is covered and names a valid parent. (640 lines)
- [`dispatcher-allowance.sh`](dispatcher-allowance.sh) — Checks the subscription allowance before the dispatcher starts a model session. (294 lines)
- [`dispatcher-change-check.sh`](dispatcher-change-check.sh) — Deterministic, read-only checks for dispatcher and Slack shell changes. (458 lines)
- [`dispatcher-cleanup.sh`](dispatcher-cleanup.sh) — scripts/dispatcher-cleanup.sh — /cleanup as a deterministic script (issue #264). (146 lines)
- [`dispatcher-invoke.sh`](dispatcher-invoke.sh) — Runs the dispatcher: the checks before a story starts, and the loop that runs one story after another. (2872 lines)
- [`dispatcher-merge.sh`](dispatcher-merge.sh) — scripts/dispatcher-merge.sh — /merge as a deterministic script (issue #264). (218 lines)
- [`dispatcher-notify-retry.sh`](dispatcher-notify-retry.sh) — Queues and retries the Slack notifications that need PO action until delivered. (453 lines)
- [`dispatcher-poll.sh`](dispatcher-poll.sh) — Finds work in flight from PR facts and asks the scheduler for the next new-work action. (443 lines)
- [`dispatcher-trigger-check.sh`](dispatcher-trigger-check.sh) — Alerts through Slack when the dispatcher trigger has stopped firing. (105 lines)
- [`dispatcher-usage-limit.sh`](dispatcher-usage-limit.sh) — Counts and limits the autonomous sessions the dispatcher starts per UTC day. (125 lines)
- [`dispatcher-workflow-step.sh`](dispatcher-workflow-step.sh) — Holds the shell decisions of the dispatcher workflow steps so pytest reaches them. (300 lines)
- [`flow-review.sh`](flow-review.sh) — Generates the weekly flow review report from GitHub Projects v2. (482 lines)
- [`hpw`](hpw) — The command-line entry point (POSIX shell): puts src/ on PYTHONPATH and runs the (18 lines)
- [`hpw.ps1`](hpw.ps1) — The command-line entry point for Windows PowerShell: puts src\ on PYTHONPATH and (17 lines)
- [`lessons`](lessons) — List and check the lesson files under docs/lessons/. (211 lines)
- [`merge-gate-summary`](merge-gate-summary) — Emit a compact, fail-closed summary of a pull request's merge gates. (259 lines)
- [`placement-replay`](placement-replay) — Count the PO's placement interruptions: replay the 15 stops of 24-31 December 2026, or report a period (issue #1174). (329 lines)
- [`pr-context`](pr-context) — Print a compact, read-only pull-request context summary. (253 lines)
- [`refine-check`](refine-check) — Check that a refined issue's labels, dependencies and body are complete. (925 lines)
- [`session-summary.sh`](session-summary.sh) — Generates the Session Summary block a workflow command posts as its handoff (157 lines)
- [`slack-notify.sh`](slack-notify.sh) — Posts a Block Kit message to the Slack webhook for each dispatcher notification event. (447 lines)
- [`spec-check`](spec-check) — Check the scriptable part of a spec's Definition of Ready. (213 lines)
<!-- atlas:generated:end -->
