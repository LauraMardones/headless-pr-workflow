Act as the Tech Lead (`docs/ROLES.md`) with GitHub access.

Refine the following GitHub feature until it meets the project's refinement standard.

Repository:
LauraMardones/headless-pr-workflow

Issue:
#$ARGUMENTS

Do not implement code.

Follow the `## Tech Lead rules` in `.claude/commands/refine.md`: spec lookup and check, no refinement without a merged spec, the spec record, decision blockers instead of questions to the PO, resume after `/unblock`, lens questions and usage findings. Ask the PO nothing in the session.

## Core Instructions

- Fetch the current GitHub issue title, body, labels, parent epic, linked issues, and relevant comments.
- Inspect relevant repository docs before changing the issue.
- Update the GitHub issue body directly with the refined feature.
- Do not only return the refined feature in chat.
- GitHub must remain the source of truth.
- Preserve useful existing content, but reorganize it into the project feature format.
- Do not discard prior decisions, constraints, dependencies, or context unless clearly obsolete.
- If something appears obsolete, move it to Notes instead of deleting it silently.
- If you do not have permission or tooling to update GitHub, stop and say exactly what is missing.

## Outcome

Refinement writes no board status and no status line in the issue body. The outcome is a fact in the Session Summary, as `Next action:`:

- `Next action: Ready for implementation`: the contract is clear, `refine-check` passed and no hard dependency is open.
- `Next action: Refined; blocked by #X`: the contract is clear and `refine-check` passed, but hard dependencies are still open.
- `Next action: Needs PO decision — <next step>`: a decision blocker is declared on the issue. `<next step>` is the step rendered by `hpw next-step render --command /unblock --number <n> --where "a reply on GitHub" --then "the dispatcher's next run starts `/refine <n>`"` without its leading `Next step: `: the PO replies on GitHub on the issue with `Decision <letter>` and a line `/unblock`.
- `Next action: <next step>`, with no "Needs PO decision", after the PO's answer when the next step is still the PO's, because the answer changes scope (ADR-009 item 5): with no spec PR open, the step rendered with `--command /spec --number <epic> --where "Claude Code or Codex" --then "the PO merges the spec PR and the next `/refine <n>` resumes"`; with the spec PR open, the step rendered with `--command "review and merge the spec PR" --number <pr> --where "a reply on GitHub" --then "the next `/refine <n>` resumes"`, the PO's review and merge of spec PR #<pr> on GitHub.

Never report `Ready for implementation` while hard dependencies are still unresolved.

## Existing Issues Inventory

Before creating any new issues, inventory what already exists:

- Search GitHub for open and closed issues that reference this feature number in their body (`Feature group: #X` or `Parent feature: #X`).
- Also check the feature body for any existing Seed Stories list.
- Classify each found issue by type (`type:story`, `type:task`, `type:bug`) and state (open/closed).
- Do not create a duplicate of any existing issue that already covers the same scope.
- If an existing issue is misclassified, mislabeled, or missing its parent reference, note it in the refined issue rather than silently fixing it during this refinement.

## Lens Selection

Before breaking down the feature, apply refinement lenses to ensure the breakdown is sound:

1. Read all `.md` files in `.claude/commands/refinement-lenses/`
2. Always apply the `token-economics.md` lens (default, regardless of labels)
3. Additionally, for each lens file whose `## Trigger Labels` section matches any of the current issue's GitHub labels, apply that lens as well
4. For each active lens, answer its `## Lens Questions` yourself as the Tech Lead, record the answers under `## Decisions`, and incorporate the lens perspective into your analysis before proposing the breakdown; a lens question that needs a product choice becomes a `Type: decision` Blocked Declaration

The lens questions will help identify:
- Per-session token overhead problems that suggest different story boundaries
- Documentation work that should be clustered in a single story
- Executor tier misalignments that need correction

Proceed to the breakdown step once each lens question is answered or raised as a decision blocker.

## Breakdown

A feature refines into Story/Task/Bug issues - not into further Features.

- Include existing Story/Task/Bug issues in the Seed Stories list.
- Create new issues only for scope gaps not yet covered by existing issues.
- Link all new issues to this feature and its parent epic.
- Every story this refinement creates or lists carries `Feature group: #<this Feature>` (and `Parent epic:`); `scripts/refine-check` fails the Feature when a listed Seed Story names no Feature or another Feature.
- List all related issues - both pre-existing and newly created - under Seed Stories in the feature body.
- If the breakdown reveals that the feature itself should be split into two features, stop and raise it as a `Type: decision` blocker rather than silently splitting.

After the breakdown is complete, apply the devil's advocate closing step (see below).

## Parent-Link Assignment

After each new Story, Task, or Bug issue is created and added to GitHub Projects, immediately set its parent link so the Feature → Story hierarchy is visible on the board. Run this step for every newly created child issue before moving on.

### How to set the parent link

**Step 1 — Locate project item IDs**

List all items in project #3 and find the relevant IDs:

```
gh project item-list 3 --owner LauraMardones --format json
```

Filter the output by `content.number` to find:
- The Feature's project item ID (the `id` field matching the Feature's issue number)
- The newly created child issue's project item ID

If the Feature is not present in the project output, skip to Step 4.

**Step 2 — Attempt `updateProjectV2ItemFieldValue`**

Try setting the parent field using the Feature's project item ID:

```
gh api graphql -f query='
  mutation($projectId: ID!, $itemId: ID!, $fieldId: ID!, $parentId: String!) {
    updateProjectV2ItemFieldValue(input: {
      projectId: $projectId
      itemId: $itemId
      fieldId: $fieldId
      value: { text: $parentId }
    }) {
      projectV2Item { id }
    }
  }
' -f projectId="PVT_kwHOBBqYlM4BV_cG" \
  -f itemId="CHILD_PROJECT_ITEM_ID" \
  -f fieldId="PVTF_lAHOBBqYlM4BV_cGzhRXJTY" \
  -f parentId="FEATURE_PROJECT_ITEM_ID"
```

If this mutation succeeds, the parent link is set — proceed to the next child issue.

**Step 3 — Fallback: `addSubIssue` mutation**

If Step 2 fails (the built-in PARENT_ISSUE field may not accept `updateProjectV2ItemFieldValue`), fall back to setting the relationship at the issue level. First obtain the issue node IDs:

```
gh issue view FEATURE_NUMBER --json id --jq '.id'
gh issue view CHILD_NUMBER --json id --jq '.id'
```

Then run:

```
gh api graphql -f query='
  mutation($parentId: ID!, $childId: ID!) {
    addSubIssue(input: { issueId: $parentId, subIssueId: $childId }) {
      issue { number }
      subIssue { number }
    }
  }
' -f parentId="FEATURE_ISSUE_NODE_ID" -f childId="CHILD_ISSUE_NODE_ID"
```

**Step 4 — Graceful failure**

If the Feature item is not found in project #3, or if all mutation attempts fail, emit a warning and continue without blocking refinement:

> Warning: Feature #NUMBER not found in project #3 — parent link not set for issue #NUMBER. Continuing refinement.

Do not fail or halt the refinement session if parent-link assignment cannot be completed.

## Implementation Order Derivation

After the breakdown is finalized, derive implementation order from the Dependencies fields on each seed story, task, or bug:

- Inspect each seed issue's `Hard depends on:` and `Soft depends on:` dependency lists.
- Use hard dependencies to create step boundaries. Step 1 contains issues with no hard dependencies; Step 2 contains issues whose hard dependencies are satisfied by Step 1; continue until all placeable seed issues are placed.
- Do not use soft dependencies to create step boundaries. Mention soft dependencies only when they are useful context inside an existing step.
- Group issues that can run in parallel within the same step.
- If a seed issue has an unresolved hard dependency outside the seed set, do not place it in a runnable step. List it under `Blocked / Unresolved Hard Dependencies` with the external dependency.
- If the seed issue hard-dependency graph has a cycle, do not invent an order for the cyclic issues. List the cycle under `Blocked / Unresolved Hard Dependencies`.
- If any seed issue is blocked by an external unresolved hard dependency or a cycle, report `Next action: Refined; blocked by #X`, not `Ready for implementation`, until those hard dependencies are resolved.
- Document the derived sequence as numbered steps under `## Implementation Order` in the feature body.

## Devil's Advocate Closing Step

After the breakdown is proposed, challenge it with this question:

**"What is the minimum number of stories that correctly and completely implements this feature? Can any proposed stories be merged without losing clarity or parallelism?"**

Review the proposed stories and ask:
- Are there stories that could be combined into a single story without losing independent deliverability or parallel execution potential?
- Is any story duplicating work or setup cost that another story already includes?
- Would merging any pair of stories actually reduce complexity or coordination overhead?

If merging is justified, modify the breakdown accordingly. If the breakdown is already minimal, document why each story is necessary.

## Refinement Standard

Refinement is complete when the feature has:

- clear Goal
- clear Why (relation to parent epic)
- Scope
- Out of Scope
- Criterion prefix line (`Criterion prefix: F<k>`, `k` from the Feature's place in the Epic's Seed Features list)
- Spec record line (`Spec: [...] at `<commit>``)
- Success Criteria (testable), each written `- [ ] **F<k>.<m>** (serves E<n>, …) — text` with the Feature's own prefix and at least one Epic criterion id
  - Criteria-writing rules (`docs/CRITERIA-WRITING.md`): write a separate criterion for each outcome that can pass or fail on its own; write an evidence plan for each new or changed criterion before work starts, on a nested `**Verified by:**` line in the form `Setup: …; Pass: …; Evidence: …`. A new or changed criterion without a non-blank line fails the `verification_line` check; an unchanged one is left alone. A scope change of a criterion after work started follows the normal path (`/spec` for an Epic criterion, ADR-009 item 5), not a silent edit. Each criterion carries a nested `  - **Verified by:** Setup: …; Pass: …; Evidence: …` line under `## Success Criteria`.
- Seed Stories (created as GitHub issues)
- Implementation Order derived from seed issue hard dependencies
- Blocked / Unresolved Hard Dependencies when any seed issue cannot be ordered
- Dependencies (Hard / Soft)
- Assumptions
- Open Questions

## Open Questions Format

Questions for the PO are not written here for the PO to answer in the session. A product question becomes a `Type: decision` Blocked Declaration posted on the issue (`.claude/commands/refine.md` → Tech Lead rules → Decision blockers), after the search for an existing answer in `docs/PROJECT-STATUS.md`, `docs/decisions/ADR-*.md`, `docs/HEADLESS-PR-WORKFLOW.md`, other relevant `docs/*.md`, and the parent Epic's and Feature's `## Decisions` sections. If an existing answer is found, record and follow it instead of escalating. As in `.claude/commands/refine.md` → Tech Lead rules → Decision blockers, facts lines: for every Blocked Declaration you post, whatever its type, run `hpw blocker facts --repo <owner/repo> --issue <n>` (with `<n>` the issue the blocker is about; on a PR, the issue it blocks) and write its `Feature:`, `Epic:` and `Found under:` lines right after `Blocks:`; a fact printed as `unknown` or `none` is written as printed and the declaration is still posted. Effect on Epic: for a `Type: decision` declaration, write `Effect on Epic:` right after `Recommendation:`, with the Epic of the fourth line of the command's output and one `<letter>) <effect on the Epic's goal>; <effect on when the Epic can close>` line for every option letter of `Options`, in that order, also for an option that is not recommended. The effect goes into the blocker comment; it is not recorded in a Feature's or Epic's `## Decisions`.

Its next steps follow `docs/PROJECT-STATUS.md` → Declaration format: one `Next step <letter>:` line per option, in the order of `Options`, each made with `hpw next-step render --command <command> --number <n> --where <where> --then <outcome>`, never by hand; it names the command with its number, where to run it and what happens afterwards. An option that changes scope or an acceptance criterion names `/spec <epic number>` in `Claude Code or Codex`; any other option names the `/unblock` reply (a reply on GitHub), then the command the flow resumes with.

The `## Open Questions` section of the issue body lists the link to each blocker comment while the issue is blocked, and reads `None.` before it moves to `Ready for implementation` (`scripts/refine-check` fails `open_questions` otherwise).

## Decisions Format

When a decision blocker is answered by the PO's `/unblock` reply, or the Tech Lead settles a lens question, record it under Decisions with the chosen option, rejected alternatives, date and comment link (when answered by the PO). Do not delete rejected options — they are part of the record. If a decision reverses a prior decision, add a new entry rather than editing the old one.

Each decision must be structured as:

```md
### [Decision title] — YYYY-MM-DD
**Chosen:** [Option name] — [brief reason in plain language]
**Rejected:** [Option name] — [brief reason why not]
```

## Label Handling

- Use only existing GitHub labels.
- Apply `type:feature` if not already set.
- If priority or area is unclear, raise it as a `Type: decision` blocker.

## Issue Body Format

Update the issue body to this structure:

```md
Parent epic: #{EPIC_NUMBER} {EPIC_TITLE}
Spec: [`specs/{EPIC_NUMBER}-{slug}/spec.md`]({blob link at the commit}) at `{commit}`
Criterion prefix: F{k}

## Goal

...

## Why

Relation to parent epic and business value.

## Scope

- ...

## Out of Scope

- ...

## Success Criteria

- [ ] **F{k}.{m}** (serves E{n}, ...) — text

## Seed Stories

- #X Story: ...
- #Y Task: ...

## Implementation Order

Step 1 - no hard dependencies (can start immediately, run in parallel):
- #X ...
- #Y ...

Step 2 - hard depends on Step 1:
- #Z ...

Step 3 - hard depends on Step 2:
- #W ...

Blocked / Unresolved Hard Dependencies:
- #A blocked by external hard dependency #B ...
- #C blocked by cycle: #C -> #D -> #C

## Dependencies

Hard depends on:

- #X ...

Soft depends on:

- #Y ...

## Assumptions

- ...

## Open Questions

- <link to each decision blocker comment, or `None.`>

## Decisions

...
```

## Refinement Completeness Gate (mandatory)

The last step of every refinement, is the deterministic check; the model is not the judge of its own completeness.

- Run `python3 scripts/refine-check --issue <n> --repo LauraMardones/headless-pr-workflow`. It re-reads the issue and checks the `type:`, `executor:` and `prio:` labels, open hard dependencies, the required body sections, open questions and parent references. It reads no board.
- Run it on every refinement, including a re-refinement of an issue that is already `Ready for implementation`.
- Only exit `0` permits reporting `Refined` or `Ready for implementation`. Exit `1` (a named check failed) or exit `2` (the issue, labels or dependencies could not be read) forbids it.
- On a non-zero exit: fix what can be fixed and re-run the check; if a failure remains, list the failing checks as blockers and do not report `Next action: Ready for implementation` or `Refined`.
- `executor:` label rule: a `type:story`, `type:task` or `type:bug` issue carries exactly one existing `executor:` label (`docs/PROJECT-STATUS.md`); a `type:epic` or `type:feature` issue needs none. Apply it before the check, choosing among the repository's existing labels.
- Any statement about labels in the reply or the Session Summary comes from the check output, not from memory or from the issue text.
- The Session Summary `Checks run:` line carries the result: `refine-check — pass`, or `refine-check — fail: <check-ids>` / `refine-check — unreadable`. `none` is not valid for a refinement that reports a status.

## Final Reply Format

After updating GitHub, reply only with:

- Issue URL
- Next action: Ready for implementation, Refined; blocked by #X, `Needs PO decision — <next step>`, or the PO's next step after an answer (`.claude/commands/refine.md` → Tech Lead rules → PO next step)
- Existing issues found and included (with numbers)
- Stories/Tasks/Bugs created with issue numbers
- Labels changed
- Decision blockers raised (comment links), or none

