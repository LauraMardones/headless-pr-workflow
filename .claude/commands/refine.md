Act as the Tech Lead (`docs/ROLES.md`) with GitHub access. Refinement makes no product decision (ADR-009 item 4).

Refine GitHub issue #$ARGUMENTS in LauraMardones/headless-pr-workflow by identifying its type and following the correct refinement standard.

Do not implement code.

## GitHub operation fallback

- Prefer the GitHub plugin/MCP integration for GitHub reads and mutations when it is available.
- If the plugin/MCP integration is unavailable, use the authenticated `gh` CLI for required reads and mutations.
- Use a direct GitHub API request only when neither the plugin/MCP integration nor `gh` supports the required operation.
- Before any mutation, verify the target repository and issue or PR number. For review- or merge-related mutations, also verify the current head SHA where applicable.
- Never expose, print, log, persist, or commit GitHub credentials.
- The fallback changes only the transport. It never bypasses workflow gates, and it must produce the same durable GitHub evidence as the preferred integration.

## Step 0 — Check for PO usage feedback

Before identifying the issue type, check whether recent implementations under the same Feature or Epic have attracted PO usage feedback that should inform this refinement. Put no question to the PO in the session.

**Determine the parent Feature or Epic:**
- Read the issue body for a `Parent epic:`, `Feature group:`, or `Closes #` reference.
- If found, record the parent issue number.
- If not found, log a note ("Parent Feature/Epic could not be determined — skipping usage-feedback check") and proceed immediately to Step 2.

**Fetch recently closed/merged work under the parent (14-day lookback):**
- Use `mcp__github__list_issues` with `state: closed` and a `since` filter set to 14 days ago, scoped to the repository `LauraMardones/headless-pr-workflow`.
- Filter results to items whose body references the parent issue number (e.g. `Parent epic: #N` or `Feature group: #N`), or search closed PRs via `mcp__github__list_pull_requests` with `state: closed` and the same date window.
- If no recent items exist, proceed immediately to Step 2.

**Check for PO usage feedback comments:**
- For each recently closed issue or merged PR found, use `mcp__github__issue_read` (method: `get_comments`) to fetch its comments.
- Look for PO comments (author: LauraMardones or comments describing usage observations, unexpected behaviour, or product feedback).
- "Usage feedback" means observations from actually using the delivered product — not refinement discussion, implementation notes, or approval comments.

**Classify each usage finding (usage-finding rule):**

- **Affects scope or an acceptance criterion:** it becomes a `Type: decision` Blocked Declaration (see Tech Lead rules → Decision blockers). The affected criterion stays unchanged.
- **Any other finding:** note it in the refined issue under `## Decisions` (issue/PR, date, observation) and continue refinement.
- **No feedback found, or parent undetermined:** proceed immediately to Step 2.

## Tech Lead rules

These rules apply to every refinement. `refine-epic.md` and `refine-feature.md` point here and follow them.

- **Role:** the Tech Lead (`docs/ROLES.md`), not a product owner. Refinement makes no product decision (ADR-009 item 4) and asks the PO nothing inside the session.
- **Spec lookup:** the spec is the one folder `specs/<epic>-*/spec.md` on `main`, where `<epic>` is the issue's own number for a `type:epic` issue and the `Parent epic: #N` number otherwise.
- **No merged spec:** when that folder does not exist on `main`, or more than one matches, stop before any write. Edit no issue body, label or comment, and name the missing or ambiguous spec as the reason in the reply. Issues already refined under that Epic are not touched.
- **Spec check:** before the spec is used, fetch `main` so the commit exists locally, then run `python3 scripts/spec-check <spec-path> --ref <commit>`, with `<commit>` the current `main` commit of the spec. Exit `1`: post a `Type: decision` Blocked Declaration whose `Question` names each failing check id from the output, change no acceptance criterion, and leave the issue body unchanged. Exit `2`: stop, write nothing, and report the spec as unreadable with the script's reason.
- **Spec record:** the issue body carries exactly one line ``Spec: [`<spec-path>`](<blob link at the commit>) at `<commit>` `` with an optional note after it; `<commit>` is 7–40 hex characters. Every refinement, also a re-refinement that changes no criterion, moves this line to the `main` commit the spec was read and checked at, in both the link and the commit field. Never leave the body unchanged while its record is older than the newest commit on `main` that changed the spec. `scripts/refine-check` verifies the line and fails an older record (`spec_record`).
- **Decision blockers:** what the spec does not settle becomes a `## Blocked Declaration` with `Type: decision` in the format of `docs/PROJECT-STATUS.md` → Blocked Status Protocol, posted on the issue being refined; the affected criterion stays unchanged and the issue body stays unchanged. Before declaring one, search for an existing answer as described in Step 2; the pre-check of existing decisions stays. Next steps (`docs/PROJECT-STATUS.md` → Declaration format): a `Type: decision` declaration carries one `Next step <letter>:` line per option, in the order of `Options`; a declaration of any other type carries `Next step:`. Make every line with `hpw next-step render --command <command> --number <n> --where <where> --then <outcome>`, never by hand; it names the command with its number, where to run it and what happens afterwards. An option answered with a reply names `/unblock` (a reply on GitHub) as its command; the Codex review trigger phrase is never written in a next step. An option that changes scope or an acceptance criterion names `/spec <epic number>` in `Claude Code or Codex`, then the PO merges the spec PR and the next `/refine` resumes (the #545 case: option a) `/spec 418`); any other option names the `/unblock` reply, then the command the flow resumes with. Facts lines: for every Blocked Declaration you post, whatever its type, run `hpw blocker facts --repo <owner/repo> --issue <n>` (with `<n>` the issue the blocker is about; on a PR, the issue it blocks) and write its `Feature:`, `Epic:` and `Found under:` lines right after `Blocks:`; a fact printed as `unknown` or `none` is written as printed and the declaration is still posted. Effect on Epic: for a `Type: decision` declaration, write `Effect on Epic:` right after `Recommendation:`, with the Epic of the fourth line of the command's output and one `<letter>) <effect on the Epic's goal>; <effect on when the Epic can close>` line for every option letter of `Options`, in that order, also for an option that is not recommended. The effect goes into the blocker comment; it is not recorded in a Feature's or Epic's `## Decisions`.
- **Resume after `/unblock`:** the next run reads the PO's reply that contains a `/unblock` line, records the answer under the issue's `## Decisions` with its date and comment link, and continues from it. For a catch-all sort blocker the letter may instead come from a `## Placement answer` by the automation account, which lifts the blocker as `/unblock` does: the session reads the PO reply linked by its `Reply:` line, checks that its author is the PO (`DECISION_BLOCKER_PO_LOGIN`) and that one of its lines is exactly `#<n>: Decision <letter>` for this issue with the answer's letter, and only then records `### Home decision` with the link to that reply (`catch-all-sort.md` → Resume of an answered home blocker); when the reply cannot be read, its author is not the PO, or no such line exists, it records nothing, writes no other part of the issue and reports it in the Session Summary. The PO's `/unblock` on the issue keeps working. An answer that changes scope is recorded, the affected criterion stays unchanged, and the issue stays blocked until a spec PR with the change merges (ADR-009 item 5). `/refine` records an answer whenever it is the session that runs; an *`/implement` answer* (a `Decision <letter>` to a decision blocker `/implement` declared while the story's PR was a draft, `src/headless_pr_workflow/dispatcher/implement_answer.py`) is recorded by the continued `/implement` session (`implement.md` step 1), which writes nothing when `/refine` already recorded it.
- **PO next step:** when the next step is the PO's, `Next action:` names it, rendered by `hpw next-step render` (`docs/NEXT-STEP-KINDS.md`) as the command with its number, where to run it and what follows, without the leading `Next step: `. Three cases:
  - an open `Type: decision` blocker, `Next action: Needs PO decision — <next step>`, rendered with `hpw next-step render --command /unblock --number <n> --where "a reply on GitHub" --then "the dispatcher's next run starts `/refine <n>`"`: the PO replies on GitHub on the issue with `Decision <letter>` and a line `/unblock`, then the dispatcher's next run starts `/refine <n>`. The words "Needs PO decision" may precede the step;
  - an answer after `/unblock` that changes scope, with no spec PR open, `Next action: <next step>` with no "Needs PO decision", after the PO's answer, rendered with `--command /spec --number <epic> --where "Claude Code or Codex"`: `/spec <epic>` in Claude Code or Codex, then the PO merges the spec PR and the next `/refine <n>` resumes;
  - the same with the spec PR open (read it from GitHub), rendered with `--command "review and merge the spec PR" --number <pr> --where "a reply on GitHub"`: the PO's review and merge of spec PR #<pr> on GitHub, then the next `/refine <n>` resumes.

  After an answer, `Next action:` never reads "Needs PO decision". `Next action: Ready for implementation` and `Next action: Refined; blocked by #X` stay as they are: the next step is the flow's. The dispatcher reads `Checks run:` and the `/unblock` line, never the `Next action:` value.
- **Code atlas:** Start in the code atlas: read the system map ATLAS.md at the repository root first, then the ATLAS.md of each folder the change touches, and only then the code files it points to. This applies to the sub-prompts this file sends the session to.
- **Lessons:** after the spec check and before the lens questions, run `python3 scripts/lessons match --tag refine`, read each listed file and no other lesson file (`docs/lessons/README.md`), and name them in the Session Summary as `lessons — <comma-separated paths | none matched | unreadable: <reason>>`. A failed run never blocks the session: record it as `unreadable: <reason>`.
- **Lens questions:** the Tech Lead answers each active lens's `## Lens Questions` in the session and records the answers under `## Decisions`. A lens question that needs a product choice becomes a decision blocker.
- **Usage findings:** classified in Step 0.

## Step 2 — Identify issue type

Fetch the issue from GitHub. Check its labels for exactly one of:

- `type:epic` → follow `.claude/commands/refine-epic.md`
- `type:feature` → follow `.claude/commands/refine-feature.md`
- `type:story` → follow `.claude/commands/refine-story.md`
- `type:task` → follow `.claude/commands/refine-task.md`
- `type:bug` → follow `.claude/commands/refine-bug.md`

Before declaring a decision blocker, search existing repository documentation, including `docs/PROJECT-STATUS.md`, `docs/decisions/ADR-*.md`, `docs/HEADLESS-PR-WORKFLOW.md`, other relevant `docs/*.md`, and the parent Epic's and Feature's `## Decisions` sections. If an existing answer is found, record and follow it instead of escalating it.

## Step 3 — If no type label is set

Inspect the issue title for a recognized prefix:

- Starts with `Epic:` or `[Epic]` → type is `type:epic`
- Starts with `Feature:` or `[Feature]` → type is `type:feature`
- Starts with `Story:` or `[Story]` → type is `type:story`
- Starts with `Task:` or `[Task]` → type is `type:task`
- Starts with `Bug:` or `[Bug]` → type is `type:bug`

If the type is identified from the title:
- Add the correct `type:X` label to the issue on GitHub before proceeding.
- Then follow the corresponding sub-prompt.

## Step 4 — If type is still unclear

Stop. Do not guess. Reply with:

- Issue URL
- Current labels
- Issue title
- Why the type could not be determined
- What label the user should add to proceed

Never silently pick a type or apply a wrong label.

---

## Required GitHub Output — Must Not Be Skipped

**Issue body updated on GitHub** with refined content and **Session Summary posted** with `Next action: Ready for implementation`, `Next action: Refined; blocked by #X` or `Next action: Needs PO decision`, using the available GitHub operation fallback.

Refinement is not complete until the sub-prompt's `## Refinement Completeness Gate (mandatory)` has run: `python3 scripts/refine-check --issue $ARGUMENTS --repo LauraMardones/headless-pr-workflow` as the last step. Only exit `0` permits reporting `Refined` or `Ready for implementation`; on exit `1` or `2` the failing checks are listed as blockers. A re-refinement of an issue already `Ready for implementation` runs the same check. A `type:story`, `type:task` or `type:bug` issue needs exactly one existing `executor:` label. Statements about labels come from the check output.

After refining, post a comment on the issue using this structure (omit inapplicable fields):

```
## Session Summary
Command: refine
Issue / PR: #<issue-number>
Checks run: refine-check — <pass | fail: <check-ids> | unreadable>; lessons — <comma-separated paths | none matched | unreadable: <reason>>
Blockers: <list, or "none">
Next action: <"Ready for implementation", "Refined; blocked by #X", "Needs PO decision — <next step>", or the PO's <next step> after an answer>
```
