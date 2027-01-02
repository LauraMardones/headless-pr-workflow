Review PR #$ARGUMENTS in LauraMardones/headless-pr-workflow.

Follow:
- docs/MERGE-POLICY.md

You are acting only as reviewer in this session.
Do not implement fixes in this session.
Do not merge the PR from the review session.

## When this command applies

- It remains the review path for `executor:codex` stories, which Claude Opus reviews, and for a separate-session review under ADR-007 path 2.
- A Claude-implemented story (`executor:claude-code-*`) is reviewed by Codex (ADR-006). The `codex-review-bookkeeping` workflow then posts the review Session Summary with no model session, so do not run this command for it unless a path 2 review is explicitly wanted.

## GitHub operation fallback

- Prefer the GitHub plugin/MCP integration for GitHub reads and mutations when it is available.
- If the plugin/MCP integration is unavailable, use the authenticated `gh` CLI for required reads and mutations.
- Use a direct GitHub API request only when neither the plugin/MCP integration nor `gh` supports the required operation.
- Before any mutation, verify the target repository, PR number, and current head SHA. Refresh them again if the review state changes.
- Never expose, print, log, persist, or commit GitHub credentials.
- The fallback changes only the transport. It never bypasses workflow gates, and it must produce the same durable GitHub evidence as the preferred integration.

Important:
- Review only the current head SHA.
- Use GitHub as source of truth.
- If no blockers remain and no waiver-kind Out of scope finding is unwaived, use formal approval when GitHub allows it. While a waiver-kind Out of scope finding is unwaived, submit a `COMMENT` review and record no approval (step 7). A catch-all-kind finding whose thread `hpw resolve-catch-all-thread` confirmed resolved waits for no waiver.
- If GitHub blocks approval because the authenticated account owns the PR, record the separate-session review summary documented in docs/MERGE-POLICY.md exactly, including the `Reviewer provider:` line.
- Never compose or paraphrase the separate-session review summary. Generate it with `hpw review-evidence-text` or copy the template below verbatim; the approval gate rejects any other wording.

Workflow facts this command records (it writes no board status; the board shows these facts):
- If blockers are found: a `REQUEST_CHANGES` review on the current head and `--next implementation` in the Session Summary.
- If no blockers remain for the current head SHA and no waiver-kind Out of scope finding is unwaived (catch-all-kind findings only count when their threads are confirmed resolved): approval evidence on the current head and `--next merge` in the Session Summary.
- If no blockers remain but a waiver-kind Out of scope finding is unwaived: a `COMMENT` review and a `Type: decision` blocker until the PO waives it.

Required behavior:
1. Refresh PR state from GitHub before reviewing.
2. Record the current PR head SHA before review.
3. Review only that current head SHA.
4. Validate the PR using the relevant deterministic checks and documented repo checks.
   - before reading the code around the diff: Start in the code atlas: read the system map ATLAS.md at the repository root first, then the ATLAS.md of each folder the change touches, and only then the code files it points to.
5. Review for:
   - correctness
   - safety and failure modes
   - missing or weak deterministic tests
   - acceptance criteria of the linked issue that the change does not meet, or that are testable but not covered by a test
   - unresolved blockers
   - review/implementation separation
   - whether any new commit has made earlier approval stale
   - a criterion whose required event did not occur, and whose plan named no equivalent evidence in advance, is not `PASS`: it is a finding against the criterion and not an approval basis (`docs/CRITERIA-WRITING.md` → A required event that never occurs); a substitute named only after the miss never makes it `PASS`, and a missing event is never proof of success
   - classify every finding against the linked story's `## Acceptance Criteria`, `## Scope`, `## Out of Scope` and the documented policy (`docs/MERGE-POLICY.md`, accepted ADRs, `AGENTS.md`):
     - **Blocker**: the change breaks or does not meet the story's acceptance criteria, its documented scope or documented policy, or the change itself introduces a defect (a bug in code the PR added or changed)
     - **Out of scope**: a valid observation the story does not own: behaviour the PR did not add or change, an edge case outside the story's acceptance criteria, or an Epic/Feature requirement the story did not take on
     - an Out of scope finding is one of two kinds:
       - **catch-all kind**: a finding about code the PR did not add or change (a defect or behaviour in a file or lines outside the PR's own change). It gets a catch-all issue, the reply lines in its thread, and its thread is resolved by `hpw resolve-catch-all-thread` (step 7). No `Type: decision` waiver blocker is declared for it
       - **waiver kind**: an edge case outside the story's acceptance criteria, or an Epic/Feature requirement the story did not take on. It follows the waiver path of step 7: a reply without resolving the thread, a `Type: decision` blocker, the PO's waiver, and the PO resolves the thread
     - when in doubt, a finding is a Blocker; when in doubt whether an Out of scope finding is catch-all kind, it is waiver kind
     - the classification is this session's judgement; the helper does not recompute it from the diff
     - classifying is not a waiver: only the PO waives a finding, with a PR comment that names it and its follow-up issue
   - do not report again an Out of scope finding the PO already waived on the PR; a PO comment that names a Blocker is not a waiver, because a Blocker is fixed in the PR and is never waived, so keep reporting it
6. If blockers are found:
   - before declaring a `Type: decision` blocker, search `docs/PROJECT-STATUS.md`, `docs/decisions/ADR-*.md`, `docs/HEADLESS-PR-WORKFLOW.md`, other relevant `docs/*.md`, and the parent Epic's and Feature's `## Decisions` sections; follow and record an existing answer instead of escalating it
   - only if no documented answer exists, declare the decision blocker with the Blocked Status Protocol's required `Checked:` line naming what was searched
   - Next steps (`docs/PROJECT-STATUS.md` → Declaration format): a `Type: decision` declaration carries one `Next step <letter>:` line per option, in the order of `Options`; a declaration of any other type carries `Next step:`. Make every line with `hpw next-step render --command <command> --number <n> --where <where> --then <outcome>`, never by hand; it names the command with its number, where to run it and what happens afterwards. An option answered with a reply names `/unblock` (a reply on GitHub) as its command; the Codex review trigger phrase is never written in a next step.
   - Facts lines: for every Blocked Declaration you post, whatever its type, run `hpw blocker facts --repo <owner/repo> --issue <n>` (with `<n>` the issue the blocker is about; on a PR, the issue it blocks) and write its `Feature:`, `Epic:` and `Found under:` lines right after `Blocks:`; a fact printed as `unknown` or `none` is written as printed and the declaration is still posted. This covers the decision and waiver blockers and any other blocker this session declares. Effect on Epic: for a `Type: decision` declaration, write `Effect on Epic:` right after `Recommendation:`, with the Epic of the fourth line of the command's output and one `<letter>) <effect on the Epic's goal>; <effect on when the Epic can close>` line for every option letter of `Options`, in that order, also for an option that is not recommended. The effect goes into the blocker comment; it is not recorded in a Feature's or Epic's `## Decisions`.
   - when declaring the decision blocker, also write the `Question:` (one sentence), `Options:` (2–4 lines, each `<letter>) <option> — <consequence>`) and `Recommendation:` (one option letter plus a one-sentence reason) fields, after `Checked:`
   - record findings on GitHub in the correct PR review surfaces
   - use "Request changes" when available
   - clearly describe the blockers
   - state that the next action is implementation
   - before resolving an older review thread, refresh it, confirm it belongs to the verified PR, and resolve it only if the finding is superseded; never resolve a still-actionable thread
   - if a superseded thread cannot be resolved because `gh` or GraphQL is unavailable, leave the thread open and list it in the Session Summary with `--deviation`; never treat it as resolved
7. If no blockers remain (while a waiver-kind Out of scope finding is unwaived, or a catch-all-kind thread is not confirmed resolved, the Out of scope bullets at the end of this step replace approval and `--next merge`):
   - if the PR is still Draft, mark it Ready for review before final approval output when possible
   - if GitHub allows formal approval, approve the PR
   - if GitHub blocks formal approval because the authenticated account owns the PR, submit a `COMMENT` review that carries the separate-session review summary from docs/MERGE-POLICY.md (Path 2)
   - generate the summary with `hpw review-evidence-text <head-sha> --reviewer-provider <claude|codex>`, using the full 40-character head SHA, and post its exact output
   - if the helper cannot be run, copy this template verbatim, changing only `<head-sha>` and `<claude|codex>`:

     ```text
     Reviewed head SHA `<head-sha>`.

     No blockers remain for <head-sha>.

     solo-maintainer override accepted.

     Reviewer provider: <claude|codex>

     This solo-maintainer override is the approval to rely on for the current head SHA.
     ```

   - never compose or paraphrase these sentences
   - put the summary as its own block at the top of the review body, above the Session Summary; never rely on a `Deviation:` line as the only place that carries it
   - set `Reviewer provider:` to the provider running this review session (`claude` for Claude Code, `codex` for Codex); the approval gate rejects the summary when that provider is the one that implemented the PR, per the linked story's `executor:` label, so do not record it in that case and report that a different provider must review
   - ensure the approval evidence is recorded against the current head SHA
   - after posting a separate-session review summary, run `hpw approval-check $ARGUMENTS --repo LauraMardones/headless-pr-workflow` and confirm it prints `separate-session review: accepted`
   - if it is not accepted, post one corrected review on the same head SHA and run the check again
   - if it is still not accepted, do not claim the PR is ready to merge: record no approval, name the rejected evidence in `--blockers`, do not use `--next merge` (use `--next implementation`, the only other value the script accepts), and add a `--deviation` saying that only the review evidence needs redoing, not the code
   - if `hpw approval-check` cannot be run in the session, say so with `--deviation`; the verbatim-template rule still applies
   - state that the next action is merge
   - an Out of scope finding is reported with a proposed catch-all issue (title and one-line reason) or a link to an existing catch-all issue checked with `hpw catch-all-issue link <n> --repo <owner/repo>`
   - post every Out of scope finding that has no review thread yet as an inline review comment on the current head, so it opens an unresolved thread; a finding named only in the review body leaves the review-thread gate nothing to hold. When the finding has no line in the PR's diff (for example a defect in a file the PR did not change), put the comment on the changed line closest to it, or on the first changed line of the PR, and name the finding's real file and line in the comment
   - it is not listed in `--blockers`, does not by itself cause `REQUEST_CHANGES`, and is recorded with a `--deviation` line
   - for each catch-all-kind finding, once its catch-all issue is created or linked and its thread exists (post its inline comment before the final review, so the thread is there to resolve): reply in that thread with exactly these two lines, copied verbatim and never paraphrased, before any free text, with `<n>` the catch-all issue number:

     ```text
     Classification: Out of scope — code the PR did not add or change
     Catch-all issue: #<n>
     ```

     then run `hpw resolve-catch-all-thread $ARGUMENTS --thread <thread-node-id> --issue <n> --head <current-head-sha> --repo LauraMardones/headless-pr-workflow`. It resolves the thread only after fresh checks of the PR, its head, the thread, the reply lines and the catch-all issue. Never resolve such a thread any other way
   - if the helper exits non-zero or cannot run (`gh` or GraphQL unavailable), the finding counts as waiver kind for this round: its thread stays unresolved, the waiver bullets below apply to it, and a `--deviation` line names the failed check
   - when the only findings left are catch-all-kind ones and the helper confirmed every one of their threads resolved, nothing waits for the PO: approve, or record the separate-session review summary, as above, so the story moves to `In merge`, and use `--next merge`; name each finding, its catch-all issue and its resolved thread in a `--deviation` line
   - a waiver-kind finding keeps the PR unmergeable until the PO waives it (`Type: decision` blocker), so do not use `--next merge` while one is unwaived
   - **Waiver blocker:** when the only findings are unwaived waiver-kind Out of scope ones (counting a catch-all-kind finding whose helper call failed), this session records them itself and does not rely on a later `/implement` round: create the catch-all issues with `hpw catch-all-issue create --repo <owner/repo> --found-under <the story's Epic number> --origin <link to the finding> --title <text> --reason <text>` (use `--kind bug` for a defect, `--kind task` for technical work that needs no user story (for example tests, documentation or dependency updates), and the default story otherwise or when unclear) or link existing ones with `hpw catch-all-issue link <n> --repo <owner/repo>` (where `gh` is unavailable the GitHub plugin creates the issue with the same lines and the chosen `type:` label, and the Session Summary says the helper could not run), declare one `Type: decision` blocker on the story (Question: waive the listed findings for this PR; Options: A) waive and track in the follow-up issues, B) bring them into this story's scope and fix them here; Recommendation: A; Next step A: a reply on GitHub that names the findings as waived plus `/unblock`, then `/implement <n>` continues; Next step B: `/unblock` with B chosen, then `/implement <n>` in `Claude Code or Codex` fixes the findings in this story); make each `Next step <letter>:` line with `hpw next-step render --command <command> --number <n> --where <where> --then <outcome>`, never by hand, submit the review with event `COMMENT` (neither `APPROVE` nor `REQUEST_CHANGES`), leave the story in "In review", use `--blockers none` and `--next implementation` (the only other value the script accepts; it records that no merge is possible yet, not that code must change), and name the findings and follow-up issues in the `--deviation` line; the missing approval and the unresolved thread keep `/merge` from succeeding if the orchestrator reaches it anyway
8. If the PR head SHA changes during review, stop and re-evaluate against the new SHA instead of continuing on stale review context.

Do not rely on chat-only feedback as workflow-authoritative if it is not also recorded on GitHub.

---

## Required GitHub Output — Must Not Be Skipped

**Formal PR review posted on the current head SHA** using the available GitHub operation fallback. If formal self-approval is unavailable, record the documented separate-session review summary against that same verified SHA.

- If blockers remain: submit with event `REQUEST_CHANGES`.
- If no blockers remain but at least one waiver-kind Out of scope finding is unwaived (including a catch-all-kind finding whose helper call failed): submit with event `COMMENT`, as in step 7; record no approval and no separate-session review summary until the PO has waived it.
- If no blockers and no unwaived waiver-kind Out of scope findings remain, and every catch-all-kind thread is confirmed resolved by `hpw resolve-catch-all-thread`: submit with event `APPROVE`, or leave a separate-session review summary with its `Reviewer provider:` line if GitHub blocks self-approval.

The Session Summary block is **unconditionally required**. Generate it with `scripts/session-summary.sh --command review --pr $ARGUMENTS --head <reviewed-sha> --checks <checks> --blockers <blockers> --next <implementation|merge>` and post the exact stdout with the formal review. Use `--next implementation` when blockers require another implementation cycle or an unwaived waiver-kind Out of scope finding waits for the PO, and `--next merge` only when neither remains. Supply every required argument; use explicit values such as `--blockers none`. Use repeatable `--deviation <text>` flags for deviations, residual risks, or decisions. Do not add any recap section or freeform PR-body/AC repetition after the generated block. When the session ends with an open Blocked Declaration owned by the PO (the waiver `Type: decision` blocker of this review), also pass `--next-step "<line>"` to the summary command: the line comes from `hpw next-step render`, never by hand, and it is one plain `Next step:` line (no letter). For a `Type: decision` blocker it is the reply on GitHub on the story: `--command /unblock --where "a reply on GitHub"` with a `--then` that names `Decision <letter>` and the line `/unblock`; for any other blocker type reuse the declaration's own `Next step:` line. `Next:` keeps its value, and the step never contains the Codex review trigger phrase.
