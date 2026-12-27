# Epic #735: Code atlas: a map agents read before the code

**Epic issue:** #735

## Goal

An agent finds the code a change needs by searching for names and reading file after file. Everything it reads is carried in every later turn of the session. On 2026-12-01 the `/implement` session for #712 spent 14 tool calls reading code before its first edit, and 18 of its 41 tool calls in all. HPW has detailed maps for parts of the code, such as `docs/DISPATCHER-DECISIONS.md`, but no overview of the whole code base, and no folder or file says in a few lines what it is for.

After this Epic, HPW has a code atlas in three levels: a system map, a map per folder and a description at the top of each file. A session starts in the atlas and reads only the files its change needs. The atlas is ready for every app HPW builds. Together with the size limits of Epic #733 it makes small files cheap to find. The PO gains shorter and cheaper sessions now, because HPW is about to be used for other projects.

## Scope

In:

- Level 1: one system map of about one page that names each area of the code base and what it is for.
- Level 2: one map per folder, with one line per file that says what the file is responsible for.
- Level 3: a few lines at the top of every code, script and test file that say what the file is responsible for.
- Documentation files are listed in the system map and the folder maps; they get no description of their own at the top.
- Generated parts: the file lists and line counts in the maps are generated from the code. The descriptions of what a file is responsible for are written by hand.
- A check inside the required `pytest` check stops a pull request in which a file has no description or a map does not match the files.
- `AGENTS.md` and the `/implement`, `/refine` and `/review` commands tell a session to read the system map first, then the right folder map, and only then code.
- The existing detailed maps, such as `docs/DISPATCHER-DECISIONS.md` and `docs/PR-AUTOMATION-MAP.md`, stay. The folder maps link to them.
- The atlas and its check as a reusable part that a repository built with HPW can switch on, described in `docs/ADAPTERS.md`.
- Measuring the read calls before the first edit in `/implement` sessions, before and after the atlas.

Out:

- An index of functions and classes (a fourth level).
- An `hpw` command that prints part of the atlas.
- Loading the atlas into every session automatically.
- Installing the atlas in new projects automatically. That is the project bootstrap of Epic #236.
- Splitting large files. That is Epic #733.
- Merging the existing detailed maps into the atlas.
- Any board status change (ADR-010).

## Acceptance Criteria

- **E1:** A session can go from the system map to the right file in three steps: system map, folder map, file description.
  - **Verified by:** the atlas on the `main` commit verified at closure has a system map, a folder map for every folder with code, script or test files, and a description at the top of each such file; the check's report lists no gap.
- **E2:** A pull request cannot merge when a code, script or test file has no description at its top, or when a map does not match the files.
  - **Verified by:** named tests for a missing description, a file missing from its folder map, and a map entry for a file that no longer exists, each failing the required `pytest` check; a test for a correct change that passes.
- **E3:** A session is told to start in the atlas.
  - **Verified by:** a test that reads the rule in `AGENTS.md` and in the `/implement`, `/refine` and `/review` commands.
- **E4:** The effect of the atlas on the reading before the first edit is measured and recorded, whether or not it falls.
  - **Verified by:** the before group in `docs/ATLAS-READING.md` and the after group in the decision "E4 records the result instead of requiring half", both counted with `python -m headless_pr_workflow.atlas_reading`, at least 10 sessions each. The closure summary states both medians and that the original target was missed.
- **E5:** A repository other than HPW can switch the atlas and its check on without copying HPW code.
  - **Verified by:** a test that runs the check against a repository layout other than HPW's, and the switch-on steps in `docs/ADAPTERS.md`.

## Decisions

### Three levels — 2026-12-01

**Chosen:** A system map, a map per folder, and a description at the top of each file. A session goes from level 1 to level 3 and then reads only the code it needs.
**Rejected:** Two levels, a system map and file descriptions — the session would open more files to find the right one. Four levels, with an index of functions and classes — the most exact, but the most to keep current.

### How the atlas stays current — 2026-12-01

**Chosen:** File lists and line counts are generated. What a file is responsible for is written by hand. A check inside the required `pytest` check stops a pull request in which a file has no description or a map does not match the files.
**Rejected:** Everything by hand, with a check only that every file is listed — more text to maintain. Everything generated — always current, but it cannot say why a file exists or what it is responsible for.

### How a session uses the atlas — 2026-12-01

**Chosen:** `AGENTS.md` and the `/implement`, `/refine` and `/review` commands tell the session to read the system map first, then the right folder map, and only then code. It works for every agent.
**Rejected:** The same instruction plus an `hpw` command that prints part of the atlas — more to build. Loading the system map into every session — every session would pay for it, also when it does not need it.

### Who gets an atlas — 2026-12-01

**Chosen:** HPW gets an atlas, and the atlas and its check are built so that apps built with HPW can switch them on. Epic #236's bootstrap installs them in new projects. This matches the scope of Epic #733.
**Rejected:** HPW only — apps would start without a map.

### How the effect is measured — 2026-12-01

**Chosen:** The number of read calls before the first code edit in `/implement` sessions, before and after the atlas, from the dispatcher logs. The target is half. The #712 session made 14.
**Rejected:** Measuring without a target — the Epic would close even if the atlas changed nothing. No measurement — nobody would know whether the atlas is worth its upkeep.

### Which files get a description — 2026-12-01

**Chosen:** Every code, script and test file starts with a few lines that say what it is responsible for. Documentation files are listed in the system map and the folder maps only.
**Rejected:** Code and script files only — sessions often read large test files. Every file, including documentation and the commands under `.claude/` — more upkeep for files whose names and headings already say what they cover.

### The existing detailed maps — 2026-12-01

**Chosen:** `docs/DISPATCHER-DECISIONS.md`, `docs/PR-AUTOMATION-MAP.md` and the other detailed maps stay as the detailed level for their area. The folder maps link to them.
**Rejected:** Merging them into the atlas — one source, but much more work, and their tests and owners would change.

### E4 records the result instead of requiring half — 2026-12-27

Replaces the target in "How the effect is measured" (2026-12-01).

**Chosen:** The Epic can close with the measured result. Before: 38 sessions, median 4. After: 33 sessions, 16–27 December 2026, median 4. The target of 2 or fewer was missed. No saving is shown. The PO keeps the atlas because it makes the code base easier to understand, also in new projects.
**Rejected:** Keep the target — the median was already 4, not the 14 of the #712 session, and following the instruction itself takes about 3 reads. Measure the amount of text read — the counted log lines do not show it. Remove the atlas — the PO values it without a proven saving.

## Checked Against

- ADR-008, ADR-011 — this spec is written on a spec branch and approved by the PO's merge of the spec PR. No conflict.
- ADR-009 — the breakdown into Features and stories is left to refinement. No conflict.
- ADR-010 — no board status is set. No conflict.
- ADR-014 — the atlas check is a deterministic, tested rule in testable code. No conflict.
- `docs/MERGE-POLICY.md` → required checks — `main` requires the `pytest` check. The atlas check runs inside it, so no merge gate is added or weakened. No conflict.
- `docs/ADAPTERS.md` → Core Workflow Boundary, Repo Adapters and Assistant Adapters — the atlas check for an app is offered as a repo adapter. The instruction to start in the atlas is part of HPW's own commands and `AGENTS.md`; the workflow still works for an agent that ignores it. No conflict.
- `docs/DISPATCHER-DECISIONS.md` and `docs/PR-AUTOMATION-MAP.md` — they stay unchanged and are linked from the folder maps. No conflict.
- Epic #733 → E8 — the files its splits create start with a description of what they are responsible for. That description is level 3 of this atlas; this Epic sets its form, and #733 delegates the form to the Tech Lead until then. No conflict.
- Epic #236 → Repository and installation defaults — new projects get a version-pinned HPW project profile. This Epic makes the atlas ready to be part of it and does not change #236's scope. No conflict.
- #717 (the dispatcher log shows each tool call while a session runs) — the dispatcher log already lists each tool call of a session when it ends, which is enough for E4. No conflict.

## Delegated to the Tech Lead

- Slicing into Features and stories, and their order.
- Where the system map and the folder maps live, and their file names.
- The form of the description at the top of a file, and the tool that generates the file lists and line counts.
- Which folders count as code, script or test folders, and the exclusions, such as generated files and fixtures.
- How the check reports a gap.
- Which `/implement` sessions form the before and after groups for E4, and how a read call and the first code edit are recognized in the log.
- Writing the first descriptions for the files that exist today, and in which order.

## Dependencies

- Epic #733 (soft) — its splits create files whose descriptions follow this atlas's form; small files make the atlas more exact.
- Epic #236 (soft) — its bootstrap installs the atlas in new projects.
- #717 (soft) — a live log of each tool call makes E4 easier to read, but the existing end-of-session log is enough.

## Pre-mortem

- **Risk:** The closed Epic is read as proof that the atlas saves reading.
  **Mitigation:** E4 and the closure summary state that the target was missed.
- **Risk:** The atlas costs upkeep without a proven saving.
  **Mitigation:** Accepted. The file lists are generated and the check keeps them current.
- **Risk:** The logs expire after 90 days and the result can no longer be recounted.
  **Mitigation:** The spec records the group sizes, dates and medians.

Lessons read: none matched

## Open Questions

None.
