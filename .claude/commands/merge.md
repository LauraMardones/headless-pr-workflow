Merge PR #$ARGUMENTS in LauraMardones/headless-pr-workflow using GitHub as source of truth.

Treat this as a merge-owner session.

Follow:
- docs/MERGE-POLICY.md

## GitHub operation fallback

- Prefer the GitHub plugin/MCP integration for GitHub reads and mutations when it is available.
- If the plugin/MCP integration is unavailable, use the authenticated `gh` CLI for required reads and mutations.
- Use a direct GitHub API request only when neither the plugin/MCP integration nor `gh` supports the required operation.
- Before any mutation, verify the target repository, PR number, and current head SHA. Refresh the head SHA and every required merge gate immediately before merging.
- Never expose, print, log, persist, or commit GitHub credentials.
- The fallback changes only the transport. It never bypasses workflow gates, and it must produce the same durable GitHub evidence as the preferred integration.

Workflow fact this command records (it writes no board status): the merged PR and the merge evidence in GitHub. The closed issue and the merged PR are what the board shows as done.

Decision documents (ADR-011) and lessons (spec #617):
- If the PR changes any Epic spec (`specs/<epic-number>-<slug>/`) or any ADR (`docs/decisions/ADR-*.md`), do not merge, even if asked to in chat and even if it also changes other files. Stop and report that the PO merges such PRs personally in GitHub.
- If the PR changes any file under `docs/lessons/` (a lesson or the index), do not merge, even if asked to in chat and even if it also changes other files. Stop and report that the PO merges such PRs personally in GitHub (spec #617): the PO's merge is the approval of the lesson.

GraphQL pre-flight (before any other step and before any GitHub mutation, including comments):
- Run `gh api graphql -f query='{ viewer { login } }'`.
- If `gh` is missing or the command exits non-zero, stop. Make no GitHub mutation: no merge and no PR comment.
- Report that merging requires GraphQL-capable `gh` (2.50 or later) to run the merge gate, the observed failure (`gh` not found or HTTP 403), and that GitHub Actions or a local session provides it.
- Do not fall back to the GitHub plugin/MCP integration or REST for the merge gate.

Required behavior:
1. Do a fresh GitHub refresh immediately before merging.
2. Verify:
   - current PR head SHA
   - approval source
   - review state
   - required checks
   - target branch
   - unresolved blockers
   - draft state
3. Actively check GitHub review evidence in the correct PR review surfaces, not only issue comments or a narrow approval summary view.
4. For approval, accept only evidence that the approval gate reports as accepted for the current head SHA, according to docs/MERGE-POLICY.md (Approval Gate: Independent Review):
   - a formal GitHub approval (`approval=formal`), or
   - a clean Codex review (`approval=codex-review`), or
   - a separate-session review naming a reviewing provider other than the implementer (`approval=separate-session`)

   Never judge a Codex comment or a review summary by reading it yourself: if `scripts/merge-gate-summary` reports `approval=fail(...)`, the evidence was rejected and the PR must not be merged.
5. Merge only if the relied-on approval source still applies to the current PR head SHA and all merge gates pass.
   - immediately before deciding, run `python3 scripts/merge-gate-summary --pr $ARGUMENTS --repo LauraMardones/headless-pr-workflow` against the freshly refreshed evidence
   - preserve its exact single `Merge gate:` stdout line as merge evidence
   - only exit `0` permits a merge; exit `1` means one or more evaluated gates do not pass, and exit `2` means the PR/head could not be safely evaluated, so both non-zero outcomes block the merge
6. If any merge gate is stale, missing, ambiguous, or failing:
   - stop
   - report the blocker instead of merging
   - report whether new implementation or only renewed review is required
7. If local state is dirty or unrelated work exists, report the safe next step instead of forcing sync or cleanup.
8. Do not rely on local branch state unless it is required for a documented post-merge follow-up.
9. If all merge gates pass:
   - merge the PR
   - confirm merged state in GitHub
   - confirm any remaining Definition of Done criteria
   - report any safe post-merge follow-up needed

Safe post-merge cleanup:
10. Perform only trivial and low-risk cleanup in this session.
11. You may delete the local topic branch only if all of the following are true:
   - the PR is confirmed merged
   - the branch is not checked out
   - no other worktree uses the branch
   - local git state is clean
   - git clearly recognizes the branch as safely merged without ambiguity
12. Do not remove worktrees in this session.
13. Do not delete remote branches in this session.
14. Do not force cleanup, reset, or sync.
15. If cleanup is unsafe, ambiguous, blocked by permissions, or complicated by squash merge semantics, stop cleanup and report that a separate post-merge cleanup session is needed.

Treat GitHub as authoritative for the merge decision.
Never merge a stale or ambiguously approved head SHA.

---

## Required GitHub Output — Must Not Be Skipped

**Merge confirmation comment posted on the merged PR** using the available GitHub operation fallback.

Include the exact `Merge gate:` evidence line produced immediately before the decision. Generate the post-merge handoff with `scripts/session-summary.sh --command merge --pr $ARGUMENTS --head <merged-head-sha> --checks <checks> --blockers none --next cleanup`, then post its exact stdout. Use repeatable `--deviation <text>` flags for deviations, residual risks, or decisions. Do not place the merge-gate line inside the generated block, and do not add recap sections or freeform PR-body/AC repetition after the generated Session Summary.
