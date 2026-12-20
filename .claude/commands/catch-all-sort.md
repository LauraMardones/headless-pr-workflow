Act as the Tech Lead (`docs/ROLES.md`) with GitHub access.

Sort one catch-all issue into exactly one outcome and write that outcome, nothing else. This is the sort-only session of the catch-all sort step: it does not refine.

Repository:
LauraMardones/headless-pr-workflow

Issue:
#$ARGUMENTS

Do not implement code.

Follow the `## Tech Lead rules` in `.claude/commands/refine.md` that the sort needs: spec lookup and check, decision blockers instead of questions to the PO (rendered with `hpw next-step render`), and resume after `/unblock`. Ask the PO nothing in the session.

## Catch-all sort

Run this sort only when the issue's `Feature group:` number equals `CATCH_ALL_FEATURE` in `src/headless_pr_workflow/catch_all.py` (read the constant from that file, never from a literal here). Otherwise stop and write nothing. It runs after the Tech Lead rules' spec lookup and check for the issue's current Epic. Sort the issue into exactly one outcome, checked in this order:

1. **Moved:** the finding fits an existing criterion `F<k>.<m>` of an open Feature that has written `F<k>.<m>` criteria and is refined, under an open Epic with a merged spec. A closed Feature or Epic is never a target. Rewrite `Parent epic:`, `Feature group:` and the spec record to that Feature and its Epic (the spec lookup and check run again for the target Epic). Keep `Found under:` and `Origin:`. Moved adds no criterion (ADR-008 item 5, ADR-009). Refinement continues as a story, task or bug of that Feature, by type.
2. **Maintenance:** allowed maintenance by the general line of spec #530 → Decisions: class M1, M2, M3, M4, M6, M8 or M11 as part of an allowed fix (M1 is a bug that breaks a criterion of a closed Epic's merged spec). Refine the issue where it is, without the PO, with exactly one `prio:` and one `executor:` label.
3. **PO one-off:** the finding is not allowed maintenance, a merged Epic spec's decisions already decide its content, and a reply by the PO on the same issue that starts with `Decision` approves it as a one-off (usually the answer to the Decision blocker an earlier sort posted). Refine the issue under the catch-all Feature once that reply exists.
4. **Decision:** anything else (M5, M7, M8 on its own, M9, M10, or any change to described behaviour). Post a `Type: decision` Blocked Declaration that names the M class, or the part of the general line the finding fails; when a merged Epic spec decides the content, the blocker offers the one-off as an option. The issue body and its criteria stay unchanged.

Record the outcome where code can read it:

- For Moved, Maintenance and PO one-off, add a `### Catch-all sort — YYYY-MM-DD` entry under `## Decisions` (never for Decision: the body stays unchanged and the Blocked Declaration is the mark). A Maintenance entry names exactly one class token among `M1`, `M2`, `M3`, `M4`, `M6`, `M8`, `M11` and says how the fix meets the general line; an M8 refactoring needed by another allowed fix is named in prose as "refactoring" without a second class token. A Moved entry names the target Feature and its criterion `F<k>.<m>`. A PO one-off entry carries the line `PO one-off: <https link to the PO's comment>` and the line ``Deciding spec: `specs/<number>-<slug>/spec.md` → Decisions "<decision title>"``; its criteria serve F1.4 of the catch-all Feature (`CATCH_ALL_FEATURE`); when it changes an ADR or an Epic spec, it also carries the `Decision-document PR: PO merge (ADR-011 item 5)` line (E7). A re-refinement adds a new entry; old entries are not edited.
- The Session Summary carries one line: `Catch-all sort: moved to #<feature> (F<k>.<m>)`, `Catch-all sort: maintenance M<n>`, `Catch-all sort: PO one-off <link to the PO's reply>` or `Catch-all sort: decision M<n>` (`decision general-line` when the failed part is the general line and not an M class).
- `scripts/refine-check` reports `catch_all_sort` for an issue under the catch-all Feature: it fails without a sort entry, or when the latest entry names no class token, a class outside the allowed seven (M1, M2, M3, M4, M6, M8, M11), or more than one class. A latest entry with a `PO one-off:` line is judged by the one-off rule instead: it passes only when the line has exactly one link to a comment on this issue, a `Deciding spec:` line names a `specs/<number>-<slug>/spec.md` path, and that comment, read with `gh api`, was written by the PO's account (`DECISION_BLOCKER_PO_LOGIN`, default `DEFAULT_PO_LOGIN`) and starts with `Decision`; an unreadable comment fails the check.

## Applies to

Any issue of type `type:story`, `type:task` or `type:bug` whose `Feature group:` is the catch-all Feature. For any other issue the session writes nothing and stops.

## Writes

The session writes only:

- the `### Catch-all sort — YYYY-MM-DD` entry under `## Decisions` (Moved, Maintenance, PO one-off), and for Moved the rewritten `Parent epic:`, `Feature group:` and the spec record lines;
- for Decision, the `Type: decision` Blocked Declaration, with the `Next step` lines made by `hpw next-step render`;
- one Session Summary comment: `Command: catch-all-sort`, `Issue / PR: #<n>`, the `Catch-all sort: …` line and `Next action:`.

The session writes no other body section, no label and no `scripts/refine-check` gate, and refines nothing. `/refine-story`, `/refine-bug` and `/refine-task` continue from the latest sort entry.

## Session Summary

```
## Session Summary
Command: catch-all-sort
Issue / PR: #<issue-number>
Catch-all sort: <moved to #<feature> (F<k>.<m>) | maintenance M<n> | PO one-off <link> | decision M<n> | decision general-line>
Next action: <"Sorted; refinement next", or "Needs PO decision — <next step>">
```
