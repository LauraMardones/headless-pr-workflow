# Epic #733: Code size limits for HPW and the apps it builds

**Epic issue:** #733

## Goal

HPW is the PO's agentic software factory: the harness for future software development. An agent reads the files a change touches, and everything it reads is carried in every later turn of the session. Large files therefore cost turns and tokens every time an app is changed, for as long as the app lives. On 2026-12-01 #712 listed 10 files of about 4,500 lines and its `/implement` session stopped at the turn budget after spending 18 of 41 tool calls reading code. HPW itself has 13 tracked files over 1,000 lines.

After this Epic, file size is governed from the start. HPW follows a warning limit and a stop limit on every file, a pull request cannot make a file too large, and the check is ready for every app HPW builds. The PO gains lower and more predictable cost for every later change, now, because HPW is about to be used for other projects and their files are still small.

## Scope

In:

- One size rule for code, test and documentation files: a warning at 500 lines and a stop at 1,000 lines per file.
- A ratchet in the required `pytest` check: a new file must stay at or under the stop limit, a file at or under it must not grow past it, and a file already over it must not grow. A file over the warning limit gives a visible warning and does not stop the pull request.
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

## Dependencies

- Epic #236 (soft) — its bootstrap installs the check in new projects.
- Epic #519 (soft) — it shrinks `scripts/dispatcher-invoke.sh`, and its open stories touch large test files.
- #731 (soft) — the refinement layer builds on its line count.

## Open Questions

None.
