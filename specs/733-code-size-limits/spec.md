# Epic #733: Code size limits for HPW and the apps it builds

**Epic issue:** #733

## Goal

HPW is the PO's agentic software factory: the harness for future software development. An agent reads the files a change touches, and everything it reads is carried in every later turn of the session. Large files therefore cost turns and tokens every time an app is changed, for as long as the app lives. On 2026-12-01 #712 listed 10 files of about 4,500 lines and its `/implement` session stopped at the turn budget after spending 18 of 41 tool calls reading code. HPW itself has 13 tracked files over 1,000 lines.

After this Epic, file size is governed from the start. HPW follows a warning limit and a stop limit on every file, a pull request cannot make a file too large, and the check is ready for every app HPW builds. The PO gains lower and more predictable cost for every later change, now, because HPW is about to be used for other projects and their files are still small.

## Scope

In:

- One size rule for code, test and documentation files: a warning at 500 lines and a stop at 1,000 lines per file.
- A ratchet in the required `pytest` check: a new file must stay at or under the stop limit, a file at or under it must not grow past it, and a file already over it must not grow. A file over the warning limit gives a visible warning and does not stop the pull request.
- A guard on the ratchet's own configuration (#929): on a pull request, the check compares the size record and the counted file set with those of the pull request's base version, so a pull request cannot loosen them to let a file through. Another repository chooses whether to supply a base version; without one, its check works as before.
- Splitting every tracked HPW file that is over 1,000 lines, except `scripts/dispatcher-invoke.sh`.
- Every new file that such a split creates starts with a few lines that say what it is responsible for.
- The check as a reusable part: a repository built with HPW can switch it on without copying HPW code, and `docs/ADAPTERS.md` describes it as a repo adapter.
- Refinement: a story that would take a file past the stop limit plans the split of that file before implementation. This builds on #731.
- The agent instruction: `/implement` tells the session to split a file rather than take it past the stop limit.
- Measurement: #730 (a planned handoff at the turn budget is counted as a story too large for one session) moves into this Epic.

Out:

- Installing the check in new projects automatically. That is the project bootstrap of Epic #236; this Epic only makes the check ready for it.
- Shrinking `scripts/dispatcher-invoke.sh`. Epic #519 owns it (#519 → E3).
- Limits on function length or code complexity.
- Continuing a handed-off draft pull request without the PO's `/unblock` (PO decision of 2026-12-01, recorded on #730).
- Any board status change (ADR-010).

## Acceptance Criteria

- **E1:** HPW has no tracked file over 1,000 lines, except `scripts/dispatcher-invoke.sh`.
  - **Verified by:** the size check's own report on the `main` commit verified at closure lists no other file over the stop limit.
- **E2:** A pull request cannot merge when it adds a file over 1,000 lines, takes a file past 1,000 lines, or grows a file that is already over 1,000 lines. A pull request that only moves lines out of such a file into files under the limit can merge.
  - **Verified by:** named tests for each of these four cases fail or pass as stated inside the required `pytest` check, and one real pull request shows the red `pytest` check for a size violation.
- **E3:** A file over 500 lines is visible as a warning on the pull request that changes it, without stopping it.
  - **Verified by:** a named test, and the `pytest` check output of a real pull request that changes such a file.
- **E4:** A repository other than HPW can switch the same check on, with its own file set, without copying HPW code.
  - **Verified by:** a test that runs the check against a repository layout other than HPW's, and the switch-on steps in `docs/ADAPTERS.md`.
- **E5:** Refinement catches a story that would take a file past the stop limit before it is implemented.
  - **Verified by:** `scripts/refine-check` tests for the failing and passing cases, and the first 5 stories refined after the change that touch a file over 500 lines.
- **E6:** An implementation session splits a file instead of taking it past the stop limit.
  - **Verified by:** a test that reads the rule in `.claude/commands/implement.md`, and the first merged pull request after the change that brings a file near the limit.
- **E7:** Every planned handoff at the turn budget is recorded as a story too large for one session (#730).
  - **Verified by:** the record of the first planned handoff after the change, with the story, its listed file count, the files its pull request changed, and its number of `/implement` sessions.
- **E8:** Every file created by this Epic's splits says at its top what it is responsible for, so a session can tell from the first lines whether it needs to read further.
  - **Verified by:** a named test lists the files the splits created and checks that each starts with such a description.
- **E9:** A pull request cannot get a file past the ratchet by loosening the ratchet's own configuration. It cannot merge when it raises a recorded line count, adds a record for a file over 1,000 lines, or changes the counted file set so that a file over 1,000 lines that the base version's file set counts is no longer counted. A pull request that only renames a recorded file, without adding lines to it, can merge. In HPW, a pull request whose base version cannot be read cannot merge.
  - **Verified by:** named tests for each of these five cases fail or pass as stated inside the required `pytest` check, a named test shows that a repository that supplies no base version keeps the check it has today, and the `pytest` check output of one real pull request shows that the comparison with the base version ran.

## Decisions

### Who follows the limits — 2026-12-01

**Chosen:** HPW follows the limits, and the check is built as a reusable part that apps built with HPW can switch on. Automatic installation in new projects comes through the bootstrap of Epic #236, which is a dependency, not part of this Epic.
**Rejected:** HPW only — apps would start without the limits and grow large files before a later Epic. HPW and apps in full — this Epic would have to build or wait for #236's bootstrap first.

### How the limit acts on a pull request — 2026-12-01

**Chosen:** A ratchet inside the required `pytest` check: a new file must be at or under the stop limit, and a file already over it must not grow. A violating pull request cannot merge. No new required check is added.
**Rejected:** A warning only — easy to ignore, and files keep growing. A hard limit for all files at once — the check could not be switched on until all 13 large files were split.

### The files already over 1,000 lines — 2026-12-01

**Chosen:** This Epic splits every tracked HPW file over 1,000 lines, except `scripts/dispatcher-invoke.sh`, which Epic #519 shrinks. The ratchet stops them from growing meanwhile.
**Rejected:** The ratchet only — the large files would shrink only by chance, and HPW would not follow its own rule. Splitting every file over the warning limit — far more work for a smaller gain.

### The limits — 2026-12-01

**Chosen:** A warning at 500 lines and a stop at 1,000 lines per file, for code, test and documentation files. 1,000 lines is Pylint's default module limit.
**Rejected:** A warning at 300 and a stop at 500 — cheaper reading for agents, but many more HPW files over the limit today. Limits derived by the Tech Lead from data at refinement — the PO sets the limits in the spec.

### No exception to the ratchet — 2026-12-01

**Chosen:** No exception. A change that needs to grow a file over the stop limit splits the file first, in its own story.
**Rejected:** An exception approved by the PO on the pull request — every exception costs the PO's time. An exception list in the repository — the rule becomes easy to bypass.

### Layers besides the check — 2026-12-01

**Chosen:** Refinement plans the split before implementation, the `/implement` instruction tells the session to split rather than cross the limit, and the measurement of planned handoffs (#730) moves into this Epic.
**Rejected:** The check alone — oversized stories would be found only when the pull request turns red, after the session has spent its turns.

### A description at the top of each file a split creates — 2026-12-01

**Chosen:** Every new file that a split in this Epic creates starts with a few lines that say what it is responsible for. They become the file level of the code atlas, which gets its own Epic, so the split files need not be revisited later.
**Rejected:** Leaving the descriptions to the atlas Epic — the split files would be touched twice.

### The ratchet's configuration is compared with the base version — 2026-12-23

**Chosen:** On a pull request, the check compares the size record and the counted file set with the base version and rejects a raised count, a new record, and a change that stops counting a file over the stop limit. This carries out the PO's `Decision a` on #929 (2026-12-15) and extends it to the counted file set. It replaces the part of #739 → Decisions → "The record and how it shrinks" that rejected comparing with the base commit; that was a Tech Lead decision, not a decision of this spec.
**Rejected:** Accepting the gap, with review as the only protection — one pull request can raise the record and the file together, which E2 says cannot merge. Guarding the record only — a file could still be let through by excluding it from the count.

### When the base version cannot be read — 2026-12-23

**Chosen:** In HPW the pull request's check fails. Another repository chooses whether to supply a base version; without one, it keeps the check without the comparison, so the check stays portable (E4).
**Rejected:** Skipping the comparison with a warning in HPW — an error in the CI setup would silently turn the guard off.

### Exceptions to the configuration guard — 2026-12-23

**Chosen:** One: a pull request may move a record to a file's new name when the old file is gone and the new one has no more lines. Everything else follows "No exception to the ratchet" (2026-12-01), which stays in force. A split that turns out wrong is fixed forward, not reverted, when the revert would bring back a file over the stop limit; a file already over the limit is split before it starts to be counted.
**Rejected:** No exception at all — renaming a recorded file would require splitting it first. Allowing reverts too — a revert is hard to recognise reliably, and the exception would reopen the gap.

### The guard gets its own criterion — 2026-12-23

**Chosen:** A new criterion, E9. E2 keeps its text, which its finished stories delivered.
**Rejected:** Extending E2 — the guard could not be verified on its own at closure.

### Loosening the file set in one pull request and growing the file in a later one — 2026-12-23

**Chosen:** Accepted. A pull request may exclude a path that holds no file over the stop limit, and a later one may then make a file there large. Review sees the change to the file set in the first pull request. Large generated files and fixtures are excluded the same way.
**Rejected:** The PO's approval of every change to the excluded files — it costs the PO's time, the reason an exception approved by the PO was rejected on 2026-12-01.

## Checked Against

- ADR-008, ADR-011 — this spec is written on a spec branch and approved by the PO's merge of the spec PR. No conflict.
- ADR-009 — the breakdown into Features and stories is left to refinement. No conflict.
- ADR-010 — no board status is set. No conflict.
- ADR-014 — the size check is a deterministic, tested rule; it lives in testable code, not in the dispatcher shell. No conflict.
- `docs/MERGE-POLICY.md` → required checks — `main` requires the `pytest` check. The size check runs inside it, so no merge gate is added or weakened. No conflict.
- `docs/ADAPTERS.md` → Core Workflow Boundary and Repo Adapters — core must not own local team preferences, and repo adapters may add pre-merge gates. The limits for an app are offered as a repo adapter that the app switches on; HPW applies the same adapter to itself. No conflict.
- Feature #564 (size rule at refinement) and story #731 (line count in `refine-check`) — E5 builds on them and does not change their file-count rule. No conflict.
- Epic #519 → E3 — `scripts/dispatcher-invoke.sh` is excluded from E1 and stays with #519. The ratchet stops it from growing, which matches #519's goal of shrinking it. Several open #519 stories add tests to test files over 1,000 lines; they must split those files first, or wait for this Epic's split (see Delegated to the Tech Lead). No conflict in goals.
- Epic #236 → Repository and installation defaults — new projects get a version-pinned HPW project profile. This Epic makes the check ready to be part of that profile and does not change #236's scope. No conflict.
- #730 — the PO decided on 2026-12-01 against continuing a handed-off draft without `/unblock`. This Epic keeps that decision.
- #739 → Decisions → "The record and how it shrinks" (scope change of 2026-12-23) — conflict: it rejects comparing with the base commit. The decision "The ratchet's configuration is compared with the base version" replaces that part.
- E4 and `docs/ADAPTERS.md` → File-size adapter (scope change of 2026-12-23) — the base version is optional for other repositories, so the check stays portable. The adapter's "What it does not catch" text must be updated with the change. No conflict.
- `docs/MERGE-POLICY.md` → required checks (scope change of 2026-12-23) — the guard runs inside the existing `pytest` check, and no required check is added. No conflict.
- Epic #519 (scope change of 2026-12-23) — its rule that the shell size limits may only be lowered points the same way. No conflict.

## Delegated to the Tech Lead

- Slicing into Features and stories, and their order.
- When the ratchet is switched on relative to the open #519 stories, so that none of them is left unable to finish.
- How each large file is split, and in which order.
- The form of the description at the top of a split file, until the atlas Epic sets one.
- How the ratchet records the current size of the files over the limit, and how that record shrinks.
- How the warning at 500 lines is shown in the `pytest` check output.
- The exact file set the rule covers and its exclusions, such as generated files, fixtures, lockfiles and binary files, within the PO's decision that code, test and documentation files count.
- How refinement detects a story that would take a file past the limit.
- Whether #731 moves under this Epic. #730 moves under this Epic.
- How CI supplies the base version, and how the check reads it.
- How a rename is recognised, within the decision "Exceptions to the configuration guard".
- Whether #929 moves under this Epic, and to which Feature.

## Dependencies

- Epic #236 (soft) — its bootstrap installs the check in new projects.
- Epic #519 (soft) — it shrinks `scripts/dispatcher-invoke.sh`, and its open stories touch large test files.
- #731 (soft) — the refinement layer builds on its line count.

## Pre-mortem

Scope change of 2026-12-23 (the guard on the ratchet's configuration, E9). Assume it failed. Earlier parts of this spec merged before this section existed.

- **Risk:** The guard never runs: CI fetches no history, so the base version is missing and the check passes without the comparison.
  **Mitigation:** An unreadable base version fails the check on a pull request (E9), and closure needs the output of a real pull request that shows the comparison ran.
- **Risk:** Honest pull requests turn red because `main` moved: another pull request lowered the record after this one branched.
  **Mitigation:** The base version is the `main` commit the tested merge was built on, not the point where the branch started. A named test covers a record lowered on `main`.
- **Risk:** The guard breaks runs without a pull request, such as local runs and the run on `main` that `/verify-closure` uses.
  **Mitigation:** An unreadable base version fails only on a pull request. A named test covers a run without one.
- **Risk:** A bad split causes a fault on `main` and cannot be reverted quickly.
  **Mitigation:** Accepted in the decision "Exceptions to the configuration guard". HPW's splits are done, and only `scripts/dispatcher-invoke.sh` is still over the limit.
- **Risk:** A pull request changes the check's own code or test so that it no longer catches anything.
  **Mitigation:** Accepted. Review sees the change, and any check that lives in the repository has this limit.
- **Risk:** A file set loosened in one pull request lets a file grow in a later one.
  **Mitigation:** Accepted in the PO's decision of 2026-12-23.

Lessons read: none matched

## Open Questions

None.
