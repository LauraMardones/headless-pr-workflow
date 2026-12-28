# Epic #617: Learning loop: pre-mortem, post-mortem and lessons

**Epic issue:** #617

## Goal

Agents keep no memory between sessions, so the same mistakes repeat. HPW has a pre-mortem only inside `/implement` step 15 and no post-mortem. After this Epic, risks are named before work starts and facts are recorded at closure. Lessons live in `docs/lessons/`, where later sessions read them. The PO and every agent gain from it now, because Epics run mostly unattended and nobody carries the lessons in their head.

## Scope

In:

- A `## Pre-mortem` section in the spec template, a new Definition of Ready item, and `spec-check` requiring the heading only for new specs.
- A Feature pre-mortem lens in `.claude/commands/refinement-lenses/`.
- A post-mortem at Epic and Feature closure, on every Bug, and on a Story or Task only after a deviation (review blocker, CI loop, rework or residual risk).
- `/verify-closure` posts the facts in its one evidence comment. `retro.md`, next to `spec.md`, is written later through a PR.
- `docs/lessons/`: an index and one file per lesson, with tags that separate workflow lessons from product lessons. A lens or command reads only the files whose tags match.
- The Tech Lead owns the lessons folder. The PO approves by merging the PR. A workflow lesson may change `AGENTS.md` and command files through that same PR.
- A lesson that hits two Epics is promoted to a test, a lens question or a rule, and its lesson file is deleted.
- Two private working-practice notes move into lessons: status from a live source, and the focused-file-only rule for local tests.
- Scope change 2026-12-27: `hpw post-mortem` counts a PR head as a failed `pytest` head only when a test part really failed (#1048).
- Scope change 2026-12-27: when a Feature under an Epic that never closes (#530) closes with lesson proposals, the Tech Lead opens a lessons PR for them. The proposals already waiting in the closures of #793, #910 and #912 are handled the same way.
- Scope change 2026-12-28: when the facts of a closure include a bug or a deviation, `/verify-closure` reads what is behind them. It then proposes a lesson, or gives a one-line reason for `none` (#1101).
- Scope change 2026-12-28: an Epic's closure also looks for causes that several of its Features share.
- Scope change 2026-12-28: one more lessons PR covers the two proposals under #530 that the change of 2026-12-27 missed, from the closures of #697 and #633.

Out:

- Scope change 2026-12-28: closures that are already done. Their comments are not rewritten. An open Epic picks up its closed Features when it closes.
- Scope change 2026-12-28: a reason for `none` when the facts include no bug and no deviation.
- Scope change 2026-12-27: how the required `pytest` check and the merge gate treat cancelled test parts. They still block.
- Scope change 2026-12-27: a lessons PR at Feature closure for Epics that do close. Their lessons still come with the Epic's `retro.md` PR.
- Changing the `/implement` step 15 pre-mortem.
- The PO's private Bash and `gh` permission notes. They depend on her permission setup and stay private.
- Any board status change (ADR-010).

## Acceptance Criteria

- **E1:** `/spec` cannot reach a merged spec without a `## Pre-mortem`.
  - **Verified by:** `spec-check` fails a new spec without the heading, while the 8 merged specs still pass.
- **E2:** Every Feature breakdown applies a pre-mortem lens.
  - **Verified by:** the next refined Feature shows the lens answers under `## Decisions`.
- **E3:** Closing an Epic or Feature, and every Bug, produces recorded post-mortem facts. A Story or Task produces them only after a deviation.
  - **Verified by:** one real closure of each kind.
- **E4:** A session reads only the lessons whose tags match its work.
  - **Verified by:** a lens or command run that lists the lesson files it read.
- **E5:** A lesson that recurs in a second Epic is promoted and its file is deleted.
  - **Verified by:** the promotion rule in `docs/lessons/README.md`, and `tests/test_lessons.py`, where `scripts/lessons check` fails a lesson that names two Epics and is not promoted. A real promotion is not required (scope change 2026-12-27).
- **E6:** Post-mortem facts count a PR head as failed in CI only when a test really failed, so a cancelled run causes no `CI loop` deviation.
  - **Verified by:** `hpw post-mortem story --issue 724` reports no failed `pytest` head for PR #906 (it reported 3), and a test covers a head whose `pytest` check is `failure` while its parts are only cancelled or successful.
- **E7:** Lesson proposals from a Feature under an Epic that never closes reach the PO in a lessons PR.
  - **Verified by:** one merged lessons PR that covers the proposals from the closures of #793, #910 and #912, each added as a lesson or named in the PR as not accepted.
- **E8:** A closure whose facts include a bug or a deviation proposes a lesson, or gives a one-line reason for `none` that names the issues it read.
  - **Verified by:** tests where the closure check refuses a summary with a bare `none` in that case, and accepts a bare `none` when there is no bug and no deviation; and one real closure with a bug or a deviation, made after the change.
- **E9:** An Epic's closure finds lessons that span its Features, without reading every bug again.
  - **Verified by:** the summary of one real Epic closure made after the change, which may be this Epic's own. It names the Features whose lessons section it used, and the Features whose bugs and P1 findings it read again.
- **E10:** The lesson proposals from the closures of #697 and #633 reach the PO in a lessons PR.
  - **Verified by:** one merged lessons PR that covers both, each added as a lesson or named in the PR as not accepted.

## Decisions

### Epic pre-mortem happens in `/spec` — 2026-11-20

**Chosen:** The pre-mortem is done in `/spec`, before the PO approves the spec PR.
**Rejected:** At refinement — a risk can change scope, and scope is the PO's call.

### Template and `spec-check` — 2026-11-20

**Chosen:** `## Pre-mortem` goes into `specs/_template/spec.md` with a new Definition of Ready item. `spec-check` requires the heading only for new specs. `/refine` runs `spec-check <spec> --ref <main commit>`, which reads the template at that commit.
**Rejected:** Requiring it for all specs — it would break the 8 merged specs (#160, #306, #418, #504, #518, #519, #530, #566).

### One lessons folder with tags — 2026-11-20

**Chosen:** `docs/lessons/` holds an index and one file per lesson. Tags separate workflow lessons from product lessons. A lens reads only the files whose tags match.
**Rejected:** Separate folders for workflow and product lessons — a lens would need two reading paths.

### Who owns lessons — 2026-11-20

**Chosen:** The Tech Lead owns the folder. The PO approves by merging the PR (ADR-011).
**Rejected:** The PO writes each lesson herself.

### Workflow lessons may change rules — 2026-11-20

**Chosen:** A lesson about the workflow may change `AGENTS.md` and command files through the same PR-merge flow.
**Rejected:** A separate ADR for every rule change.

### Post-mortem by level — 2026-11-20

**Chosen:** Epic and Feature at closure, every Bug always, Story and Task only after a deviation (review blocker, CI loop, rework or residual risk).
**Rejected:** All levels always — it costs tokens for little signal.

### Private notes move into the repo — 2026-11-20

**Chosen:** The status-from-live-source note and the local-tests rule move into `docs/lessons/` once it exists. The Bash and `gh` command notes stay private. The executor-label, verify-closure-CI and follow-up notes are already covered by the refine commands, `AGENTS.md` and the catch-all mechanism.
**Rejected:** Moving the Bash and `gh` notes — they depend on the PO's permission setup.

### Local tests rule — 2026-11-20

**Chosen:** Run only the changed module's own test file locally; CI runs the rest. This matches `AGENTS.md` and `/implement` step 16.
**Rejected:** Never run tests locally — it would change `AGENTS.md` and `/implement` step 16.

### Post-mortem facts and `retro.md` — 2026-11-20

**Chosen:** `/verify-closure` phase 1 may post only its one evidence comment, so the facts go there. `retro.md`, next to `spec.md`, is written later through a PR.
**Rejected:** `/verify-closure` writing `retro.md` itself — phase 1 may not change repository contents.

### Feature pre-mortem is a lens — 2026-11-20

**Chosen:** A new lens in `.claude/commands/refinement-lenses/`.
**Rejected:** More questions in `/refine-feature` — a lens is found automatically and needs no hardcoded list.

### Promotion of recurring lessons — 2026-11-20

**Chosen:** A lesson that hits two Epics is promoted to a test, a lens question or a rule, and its lesson file is deleted.
**Rejected:** Keeping every lesson forever — the folder would grow until agents stop reading it.

### The false CI failure count is fixed in this Epic — 2026-12-26

Scope change. Adds E6. The PO answered `Decision A` on #1048.

**Chosen:** The fix for #1048 belongs to this Epic, as a new Feature "Post-mortem facts count only real CI failures". Feature #625 is closed.
**Rejected:** A new Epic "Reliable post-mortem facts" — an Epic for one counting fix. Closing #1048 as not planned — the false `CI loop` would stay in post-mortems.

### Only a failed test part makes a failed head — 2026-12-27

Problem: the `pytest` check sums up the test parts (`pytest-part`) and concludes `failure` also when they were only cancelled. A new push cancels the older run, so ordinary pushes were counted as failures.

**Chosen:** A PR head counts as a failed `pytest` head only when at least one of its test parts failed or timed out. A head without test parts keeps today's rule, which reads the `pytest` check. The `pytest` check still fails on cancelled parts, so the merge gate is unchanged.
**Rejected:** Any cancelled part clears the head — it hides a real failure when one part failed and another was cancelled.

### Lessons from an Epic that never closes — 2026-12-27

Problem: lesson files are written after an Epic closes, together with `retro.md` (`docs/POST-MORTEM.md` → `## retro.md`). Epic #530 never closes, so its proposals never reach `docs/lessons/`.

**Chosen:** When a Feature under an Epic that never closes is closed with lesson proposals, the Tech Lead opens a lessons PR that the PO merges. The three waiting proposals (#793, #910, #912) are handled the same way. Other Epics keep the flow of "Post-mortem facts and `retro.md`" (2026-11-20). `/verify-closure` phase 1 still writes no file.
**Rejected:** A lessons PR at every Feature closure, for every Epic — more PRs for the PO to merge. Leaving it out — the lessons stay in closure comments, where no later session reads them.

### E5 is verified by the rule and its test — 2026-12-27

Replaces only how E5 is verified. The criterion and "Promotion of recurring lessons" (2026-11-20) are unchanged.

**Chosen:** E5 is verified by the written promotion rule and the tests of the lessons folder. No real promotion is proven when this Epic closes.
**Rejected:** Keeping one real promotion as the evidence — no lesson has recurred in a second Epic, so this Epic would stay open for an unknown time.

### Closure lessons are read from the bugs and findings — 2026-12-28

Scope change. Adds E8. The PO answered `Decision A` on #1101.

Problem: the facts table shows counts, not causes, and the command allows a bare `none`. At least 17 of the 25 closed Features and Epics whose facts showed a bug or a deviation got a bare `none`. For Epic #518, reading the bugs and findings afterwards gave three lessons (PR #1096).

**Chosen:** The change belongs to this Epic, as a new Feature "Closure lessons are read from defects and P1 findings". It applies to a closure whose facts include a bug or a deviation (review blocker, CI loop, rework or residual risk).
**Rejected:** A new Epic "Closure lesson reasons" — a separate spec for a narrow change. Closing #1101 as not planned — the bare `none` would stay allowed. Only bugs or P1 findings as the condition — closures with other deviations could still skip the step. Every closure — a clean closure would have to write a reason that says little.

### A bare `none` blocks the closure summary — 2026-12-28

**Chosen:** When the facts include a bug or a deviation, `/verify-closure` does not post its summary until the lessons section holds a proposal, or `none` with a one-line reason that names the issues read. The session corrects this itself; the PO is not asked.
**Rejected:** A written rule only — nothing would stop a bare `none`, so the step could be skipped again.

### An Epic's closure reads its Features first — 2026-12-28

Adds E9.

**Chosen:** An Epic's closure reads the lessons section of each Feature's closure and looks for causes that several Features share. It reads the bugs and P1 findings again only for a Feature that wrote a bare `none` despite a bug or a deviation.
**Rejected:** Reading every bug and finding again — it repeats work and costs most for large Epics. Only collecting what the Features wrote — lessons that span Features are missed, as in #518.

### The two missed proposals get a lessons PR — 2026-12-28

Adds E10. Adds to "Lessons from an Epic that never closes" (2026-12-27), which named only #793, #910 and #912.

**Chosen:** The Tech Lead opens one more lessons PR for the proposals in the closures of #697 (a timeout must stop the whole process tree) and #633 (a credential switch covers every script that inherits the credential). The PO merges it.
**Rejected:** Leaving them — they stay in closure comments, where no later session reads them.

## Checked Against

- ADR-008, ADR-009 — no conflict. The spec is the PO's decision document; refinement and the Tech Lead's lessons follow it.
- ADR-010 — no conflict. Post-mortems and lessons record facts and set no board status.
- ADR-011 — no conflict. The lessons PR and the spec PR are approved by the PO's merge. A PR that mixes lessons with command or `AGENTS.md` changes follows the normal gates.
- `specs/README.md` and `specs/_template/spec.md` — change: the template gains `## Pre-mortem` and the Definition of Ready gains an item. The Feature that does so updates both.
- `.claude/commands/implement.md` step 15 — no conflict. It stays the only pre-mortem for code changes.
- `.claude/commands/verify-closure.md` — constraint: phase 1 posts only one evidence comment, so `retro.md` is written later.
- `.claude/commands/refinement-lenses/_template.md` — no conflict. A new lens is found automatically.
- `AGENTS.md` → Running Tests — no conflict. The local-tests lesson restates it.
- `docs/ROLES.md` — no conflict. The Analyst runs the pre-mortem and the Tech Lead owns the lessons.

Checked for the scope change of 2026-12-27:

- ADR-008 item 5, ADR-009 items 4 and 5 — no conflict. The change comes as a spec PR, and #1048 waits for its merge.
- ADR-010, ADR-011 — no conflict. No board status is set, and the PO approves the lessons PR by merging it.
- `docs/POST-MORTEM.md` → Facts, CI — no conflict in intent. It already says a cancelled run is no failure; the code does not follow it. The Feature for E6 states the rule for test parts there.
- `docs/POST-MORTEM.md` → `## retro.md` — change: it ties lesson files to Epic closure. The Feature for E7 adds the path for an Epic that never closes.
- `docs/lessons/README.md` → Rules — no conflict. The Tech Lead writes lessons, the PO merges, and the promotion rule stays.
- `.claude/commands/verify-closure.md` — no conflict. Phase 1 writes no file, and Epic #530 is still never verified or closed.
- `.github/workflows/tests.yml` — no conflict. The `pytest` summary job is not changed.
- Spec #530 — no conflict. Epic #530 still never closes, and none of its criteria changes.

Checked for the scope change of 2026-12-28:

- ADR-008 item 5, ADR-009 items 4 and 5 — no conflict. The change comes as a spec PR, and #1101 waits for its merge.
- ADR-010, ADR-011 — no conflict. No board status is set, and the PO approves the lessons PR by merging it.
- `.claude/commands/verify-closure.md` → section 9 — change: it allows a bare `none`. The Feature for E8 adds the condition. Phase 1 still posts one comment and writes no file, and a proposal still comes only from a fact in the facts table.
- `docs/POST-MORTEM.md` → `## retro.md` — change in wording: it starts a lessons PR when the lessons section "is not `none`". `none` with a reason still counts as no proposal. `hpw post-mortem retro` copies the section, so the reason also reaches `retro.md`.
- `docs/lessons/README.md` → Rules — no conflict. The Tech Lead writes lessons and the PO merges.
- Spec #530 — no conflict. None of its criteria changes.

## Delegated to the Tech Lead

- Slicing into Features and Stories, and their order.
- The lesson file format and the tag names.
- The wording of the pre-mortem and post-mortem lens questions.
- How commands and lenses find the lessons whose tags match.
- The list of facts a post-mortem records, and the exact deviation test for a Story or Task.
- Scope change 2026-12-27: how the count reads the test parts, which session opens the lessons PR for E7, and which proposals the Tech Lead accepts as lessons.
- Scope change 2026-12-28: the exact form of the reason line, what a session reads behind a CI loop, rework or residual risk, how the closure check finds a bare `none`, and which of the two proposals for E10 become lessons.

## Dependencies

- Hard: none.
- Soft: Epic #306 and Epic #600 also change the refine commands. The scheduler's file-overlap rule keeps them from colliding.
- Soft, scope change 2026-12-28: E6 (#1078). Until it is delivered, a false `CI loop` can make a closure read more than it needs to.

## Pre-mortem

This spec predates the template section, so it is a trial of it.

- Lessons grow until agents skip them. Mitigation: tag-matched reading (E4) and promotion (E5).
- A post-mortem on every deviation adds token cost to small work. Mitigation: Story and Task only after a deviation.
- A lesson rewrites a rule on thin evidence. Mitigation: the PO approves each rule change by merge.

Scope change 2026-12-27:

- **Risk:** The new count hides a real CI failure.
  **Mitigation:** A head with one failed and one cancelled part still counts as failed, and a test covers that case.
- **Risk:** The lessons PRs for Epic #530 are forgotten, because no Epic closure reminds the Tech Lead.
  **Mitigation:** E7 needs one merged lessons PR, and refinement decides which session opens it.
- **Risk:** Promotion fails in practice, because E5 closes without a real one.
  **Mitigation:** Accepted. `scripts/lessons check` fails in CI when a lesson names two Epics, so a missed promotion of a recorded lesson is seen.
- **Risk:** Work directly under #530's catch-all Feature #538 gets no lesson proposals, because #538 never closes either.
  **Mitigation:** Accepted by the PO on 2026-12-27. `/cleanup` still records the facts on the issue: for every Bug, and for a Story or Task after a deviation.

Lessons read: none matched

Scope change 2026-12-28:

- **Risk:** The reason becomes an empty phrase, such as "no lesson found".
  **Mitigation:** The reason names the issues read (E8), and the PO sees it in the summary before replying `yes`.
- **Risk:** Sessions propose weak lessons to avoid writing a reason, and the lessons folder fills up.
  **Mitigation:** A proposal still needs a fact as its source. The Tech Lead accepts or rejects it, and the PO merges.
- **Risk:** The block stops closures that are otherwise ready.
  **Mitigation:** The session writes the reason itself and continues. Tests cover both the refused and the accepted case.
- **Risk:** Closing a large Epic costs too many tokens.
  **Mitigation:** The Epic reads its Features' lessons first, and reads bugs again only where a Feature left a bare `none` (E9).
- **Risk:** The step works in tests but not in a real closure (lesson `run-the-real-chain-early.md`).
  **Mitigation:** E8 and E9 each need one real closure. The change uses no new runtime, sandbox or account.

Lessons read: docs/lessons/run-the-real-chain-early.md

## Open Questions

None.
