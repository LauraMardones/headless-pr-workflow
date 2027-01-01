Act as the Tech Lead (`docs/ROLES.md`) with GitHub access.

Sort one catch-all issue into exactly one outcome and write that outcome, nothing else. This is the sort-only session of the catch-all sort step: it does not refine.

Repository:
LauraMardones/headless-pr-workflow

Issue:
#$ARGUMENTS

Do not implement code.

Follow the `## Tech Lead rules` in `.claude/commands/refine.md` that the sort needs: spec lookup and check, decision blockers instead of questions to the PO (rendered with `hpw next-step render`), and resume after `/unblock`. Ask the PO nothing in the session.

## Urgency re-check

Choose the mode first. When the issue's newest open Blocked Declaration is a trusted `Type: decision` declaration of this sort with `Delivery: weekly list` and a trusted comment newer than it and newer than the latest urgency record (a `## Placement escalation` with a `Delivery: immediate` line, or a comment with a line `Urgency check: routine — <reason>`) is a counting comment, run the re-check mode instead of the sort (issue #1173). A counting comment is none of: a `## Placement escalation`, `## Placement answer`, placement list (`hpw:placement-list`) or acknowledgement (`hpw:placement-ack`) comment, an `Urgency check: routine` comment, a `## Session Summary`, or a comment whose every non-blank line is `Decision <letter>` or `/unblock`. The rule is `urgency_recheck` in `src/headless_pr_workflow/dispatcher/placement.py`; the scheduler starts this session for it with the reason `urgency-recheck`.

The re-check mode reads the counting comments only for urgency, against the four conditions of Decision delivery (below): `security`, `data-loss`, `outage`, `work-in-progress`. A doubt is routine. It writes exactly one comment on the issue, in one of two forms:

- urgent: a comment that starts with `## Placement escalation` and has the line `Delivery: immediate — <security | data-loss | outage | work-in-progress>: <one-sentence reason>`, the reason naming the condition and the comment that shows it; the `decision_blocker` event for the open blocker is then due at once and the issue leaves the weekly list;
- routine: a comment with the line `Urgency check: routine — <one-sentence reason>`; the question keeps waiting for the weekly list and no event is sent.

The re-check mode writes nothing else: no body change, no sort entry, no label and no Session Summary (a `Command: catch-all-sort` Session Summary would mark a refined story `sorted-after-refinement`), and it refines nothing.

## Catch-all sort

Run this sort only when the issue's `Feature group:` number equals `CATCH_ALL_FEATURE` in `src/headless_pr_workflow/catch_all.py` (read the constant from that file, never from a literal here). Otherwise stop and write nothing. It runs after the Tech Lead rules' spec lookup and check for the issue's current Epic. Sort the issue into exactly one outcome, checked in this order:

1. **Moved:** the finding fits an existing criterion `F<k>.<m>` of an open Feature that has written `F<k>.<m>` criteria and is refined, under an open Epic with a merged spec. A closed Feature or Epic is never a target. Rewrite `Parent epic:`, `Feature group:` and the spec record to that Feature and its Epic (the spec lookup and check run again for the target Epic). Keep `Found under:` and `Origin:`. Moved adds no criterion (ADR-008 item 5, ADR-009). An open Feature with no `F<k>.<m>` criteria (not refined yet) is also a valid target when it is under an open Epic whose merged spec passes `scripts/spec-check` and covers the finding; a closed Feature or Epic is never a target. The issue then waits under that Feature and the move starts no breakdown of the Feature. Refinement continues as a story, task or bug of that Feature, by type.
2. **Maintenance:** allowed maintenance by the general line of spec #530 → Decisions: class M1, M2, M3, M4, M6, M8 or M11 as part of an allowed fix (M1 is a bug that breaks a criterion of a closed Epic's merged spec). Refine the issue where it is, without the PO, with exactly one `prio:` and one `executor:` label. For M1, after Moved, a closed-Epic M1 decision is made only through `hpw catch-all-m1 <facts-file> --json` (`src/headless_pr_workflow/catch_all_m1.py`, issue #1190), never in prose: the Tech Lead interprets the closed Epic's spec text and writes the facts file (`issue`, `epic`, `spec_url` pinned to a 40-hex commit of `main`, `criterion` with its id and exact wording, `covered_conditions`, `required_behaviours` each with its condition, what it requires and what was observed, `requested_behaviours` each naming the required behaviour it restores or `null`, `changed_paths`, and `home_epic` and `working_title` for the Decision options), never a class, entry, blocker, outcome, next action or a flag such as "restores only" (the command refuses such a file with exit `2`). Its output is applied as returned: for `m1` its `entry`, `session_summary_line` and `next_action`; for `decision` a `Type: decision` Blocked Declaration with its `blocker_request` explanation of the gap and `Next step <letter>:` lines (the other fields as in Decision below), the body unchanged, no sort entry, and its `session_summary_line` and `next_action`. An open-Epic finding and the other classes follow the rules here unchanged.
3. **Decided by a merged spec:** a finding of any type (`type:story`, `type:task` or `type:bug`) that is not allowed maintenance and whose every part a current criterion or decision of a merged Epic spec requires. Refine the issue under the catch-all Feature with no PO reply, on the pinned evidence of its sort entry (Record the outcome, below). A finding with any part left uncertain (a partial match, a change not merged yet, a decision superseded before refinement, a part no provision requires) gets no such entry and ends in Decision, with the body unchanged.
4. **Decision:** anything else (M5, M7, M8 on its own, M9, M10, or any change to described behaviour). Post a `Type: decision` Blocked Declaration that names the M class, or the part of the general line the finding fails, and offers concrete homes for the finding. The issue body and its criteria stay unchanged.

**Decision options.** The Decision declaration keeps the format of `docs/PROJECT-STATUS.md` → Declaration format (2–4 options, one line each in `Options:`). Its options are, in this order:

- a) an existing open Epic with a merged spec, never the catch-all Epic: an open `type:epic` issue other than the catch-all Epic (`CATCH_ALL_EPIC` in `src/headless_pr_workflow/catch_all.py`) whose merged spec passes `scripts/spec-check`, with a proposed Feature title and 1–3 draft Feature criteria, each one testable sentence with no `F<k>.<m>` id;
- b) a new Epic: a working title and a goal paragraph of at most five sentences;
- c) close the issue as not planned.

So a blocker has 3 options. No option names spec #530 as a home. `Recommendation:` names exactly one letter.

**How the proposed Epic is picked.** Option a) proposes the first open `type:epic` issue, other than the catch-all Epic, with a merged spec that passes `scripts/spec-check`, in this order: the Epic named in `Found under:` when the finding is in that spec's area (its Scope or Checked Against names the finding's file, command or doc); otherwise the open Epic whose spec's Scope or Checked Against names the most of the finding's files, commands or docs, lowest number on a tie. When none names any, option a) is still listed with the closest Epic, and b) is recommended.

**How the recommendation is chosen.** a) when the picked Epic's spec names the finding's area. Otherwise b). c) when the finding no longer reproduces on `main` or another issue already covers it, with the evidence named.

**Draft criteria and goal paragraph.** They are drafted only from the issue's `Reason`/Goal, its `Origin:` link and the picked spec's Goal. They go in a block after the declaration's fields, headed `Proposals (not scope):`, so `Options:` keeps one line per option. The block states that the draft criteria and the goal paragraph are proposals, and that only the PO's `/spec` session makes them scope and may change them (ADR-009 item 4).

**Facts and effect.** Facts lines: for every Blocked Declaration you post, whatever its type, run `hpw blocker facts --repo <owner/repo> --issue <n>` (with `<n>` the issue the blocker is about; on a PR, the issue it blocks) and write its `Feature:`, `Epic:` and `Found under:` lines right after `Blocks:`; a fact printed as `unknown` or `none` is written as printed and the declaration is still posted. Effect on Epic: for a `Type: decision` declaration, write `Effect on Epic:` right after `Recommendation:`, with the Epic of the fourth line of the command's output and one `<letter>) <effect on the Epic's goal>; <effect on when the Epic can close>` line for every option letter of `Options`, in that order, also for an option that is not recommended. The effect goes into the blocker comment; it is not recorded in a Feature's or Epic's `## Decisions`. The options and recommendation rules above stay as they are.

**Decision delivery.** The Decision declaration carries exactly one `Delivery:` line, right after the `Effect on Epic:` block and before `Declared by: claude-code (/catch-all-sort)` (the declarer the notification rule reads), in one of two forms: `Delivery: weekly list` or `Delivery: immediate — <security | data-loss | outage | work-in-progress>: <one-sentence reason>`. Choose `immediate` only when the finding, read from the issue's `Reason`/Goal and its `Origin:` link, states one of four conditions: `security` an active security risk, `data-loss` a risk of data loss, `outage` an outage, `work-in-progress` work in progress that cannot safely continue without the PO's decision; the reason names the condition and the fact that shows it. A doubt is `weekly list`. A `weekly list` question waits for the weekly placement list on the catch-all Feature (`CATCH_ALL_FEATURE`), no `decision_blocker` event is queued for it, and its declaration does not @mention the PO; an `immediate` one is announced at once and @mentions the PO, as every decision blocker (`docs/PROJECT-STATUS.md` → Decision blockers). For `Delivery: weekly list` the Session Summary's `Next action:` is `Needs PO decision — <next step>`, with `<next step>` the step made by `hpw next-step render --command "#<n>: Decision <letter>" --number <CATCH_ALL_FEATURE> --where "a reply on GitHub" --then "the dispatcher applies the choice and the next run resumes"` without its leading `Next step: `, with `<CATCH_ALL_FEATURE>` the number read from `src/headless_pr_workflow/catch_all.py`, never written by hand: the PO answers in the weekly list on the catch-all Feature. In either form the body stays unchanged and no sort entry is written.

**Next steps.** Every option's `Next step <letter>:` line is made by `hpw next-step render`, with the label `Next step:` changed to `Next step <letter>:` (`docs/PROJECT-STATUS.md` → Declaration format), never by hand, in the form `hpw next-step render --command <command> --number <n> --where <where> --then <outcome>`:

- a) `--command /spec --number <epic> --where "Claude Code or Codex"`, then the PO merges the spec PR and the next `/refine <n>` resumes;
- b) `--command '/spec "<working title>"' --number <n> --where "Claude Code or Codex"` (`.claude/commands/spec.md` → Choose the mode accepts a quoted working title with its catch-all issue number), then the PO replies `Home: #<epic>` with `/unblock` on #<n>;
- c) `--command /unblock --number <n> --where "a reply on GitHub"`, the `/unblock` reply on the issue with the chosen `Decision <letter>`.

`<n>` is the catch-all issue's number. No next step contains the Codex review trigger phrase.

Record the outcome where code can read it:

- For Moved, Maintenance and Decided by a merged spec, add a `### Catch-all sort — YYYY-MM-DD` entry under `## Decisions` (never for Decision: the body stays unchanged and the Blocked Declaration is the mark). A Maintenance entry names exactly one class token among `M1`, `M2`, `M3`, `M4`, `M6`, `M8`, `M11` and says how the fix meets the general line; an M8 refactoring needed by another allowed fix is named in prose as "refactoring" without a second class token. A Moved entry names the target Feature and its criterion `F<k>.<m>`; for a target with no criteria it carries one line ``Covering spec section: `specs/<epic>-<slug>/spec.md` → <section>`` instead, where the path is the target Epic's spec and `<section>` starts with the text of a `##` or `###` heading of that spec (the rest after ` → ` is free), and it adds no criterion. A Decided-by-a-merged-spec entry carries one or more lines ``Deciding provision: [`specs/<n>-<slug>/spec.md`](https://github.com/<owner>/<repo>/blob/<40-hex commit>/specs/<n>-<slug>/spec.md) at `<commit>` → <provision>``, with the full 40-hex commit of `main` it was read at and `<provision>` either `E<n>` or `Decisions "<decision heading>"`, and one line `Part: <part of the finding> — <provision>: <how it requires this part>` for each part of the finding; its criteria serve F1.4 of the catch-all Feature (`CATCH_ALL_FEATURE`); when it changes an ADR or an Epic spec, it also carries the `Decision-document PR: PO merge (ADR-011 item 5)` line (E7). A re-refinement adds a new entry; old entries are not edited.
- The Session Summary carries one line: `Catch-all sort: moved to #<feature> (F<k>.<m>)`, `Catch-all sort: moved to #<feature> (covering spec section)`, `Catch-all sort: maintenance M<n>`, `Catch-all sort: decided by spec <path> → <provision>` or `Catch-all sort: decision M<n>` (`decision general-line` when the failed part is the general line and not an M class).
- `scripts/refine-check` reports `catch_all_sort` for an issue under the catch-all Feature: it fails without a sort entry, or when the latest entry names no class token, a class outside the allowed seven (M1, M2, M3, M4, M6, M8, M11), or more than one class. A latest entry with a `Deciding provision:` or `Part:` line (or a line of the earlier reply-based form, which fails as missing evidence) is judged by the evidence rule instead (`src/headless_pr_workflow/catch_all_evidence.py`): it passes only when every cited provision is pinned to a commit of this repository reachable from `main`, its text at that commit equals its text on `main`, no later `Decisions` entry replaces or supersedes it, and every `Part:` line names a cited provision with a reason; it fails as `missing`, `unreadable` or `stale` otherwise, and a failed read is a fail. The check reads no comment and no PO reply.

## Resume of an answered home blocker

`/refine-story`, `/refine-bug` and `/refine-task` read this part when they sort after `/unblock` or a `## Placement answer` and the answered blocker is a Decision blocker of this sort (options a) to c) above). The chosen option is the letter of the PO's `Decision <letter>` reply; for b) the PO's later `Home: #<epic>` reply names the Epic. The sort-only session does not run this part, and what it writes (Writes, below) is unchanged.

- **An answer in the weekly placement list.** The letter may also come from a `## Placement answer` comment by the automation account on the issue (issue #1177): it lifts the blocker as the PO's `/unblock` does, and the PO's `/unblock` on the issue keeps working as before. The session reads the comment linked by the answer's `Reply:` line and checks that its author is the PO and that one of its lines is exactly `#<n>: Decision <letter>` for this issue with the answer's letter. Only then does it record `### Home decision` with the link to that PO reply and follow the a), b) or c) path below. When the reply cannot be read, its author is not the PO, or no such line exists, the session records nothing, writes no other part of the issue, and reports it in the Session Summary. A scope change still waits for the PO's merge of the spec PR (ADR-009 item 5).
- **Record the answer.** Every answer is recorded under `## Decisions` as a decision entry, `### Home decision — YYYY-MM-DD (Tech Lead)`, with the link to the PO's reply, `**Chosen:**` the option letter and its home, and `**Rejected:**` the other options. No answer is written as a scope change of spec #530 (`CATCH_ALL_EPIC`): the home is the chosen Epic's spec, and only the PO's `/spec` session writes it.
- **Next action per option.** `Next action:` of the Session Summary is the step made by `hpw next-step render`, never by hand, and after an answer it never reads "Needs PO decision":
  - `Decision a`: `--command /spec --number <epic> --where "Claude Code or Codex" --then "the PO merges the spec PR and the next `/refine <n>` resumes"`; with that Epic's spec PR open (an open PR that changes `specs/<epic>-*/`), `--command "review and merge the spec PR" --number <pr> --where "a reply on GitHub" --then "the next `/refine <n>` resumes"`.
  - `Decision b`: with no `Home: #<epic>` reply yet, the blocker's own next step b stands: `--command '/spec "<working title>"' --number <n> --where "Claude Code or Codex" --then "the PO replies `Home: #<epic>` with `/unblock` on #<n>"`. After that reply the resume reads `<epic>` from it: while that Epic's spec PR is open, the review and merge of the spec PR as in a), otherwise `/spec <epic>` as in a).
  - `Decision c`: the resumed refinement closes the issue as not planned (`gh issue close <n> --reason "not planned"`) and says so in the Session Summary: `Catch-all sort: closed as not planned (Decision c)`.
- **Move after the home spec merges.** Once the home Epic's spec has merged since the answer (`refinement.waits_for_spec` of `hpw dispatcher facts read`, `docs/commands/dispatcher-facts.md`) and that Epic's record is `current`, the resume sorts the issue Moved to the home Epic's Feature that covers it (the Moved rule, outcome 1, where an open Feature that is not refined yet is a valid target, #911). It rewrites `Parent epic:`, `Feature group:` and the spec record, keeps `Found under:` and `Origin:`, and its `### Catch-all sort — YYYY-MM-DD` entry carries the ``Covering spec section: `specs/<epic>-<slug>/spec.md` → <section>`` line and the line `Answered blocker: <https link to the Blocked Declaration>`. Until that record is `current` the scheduler holds the issue with `home-epic-not-refined #<epic>` (`docs/commands/dispatcher-scheduler.md`), so the resume never runs before the covering Feature exists.

## Applies to

Any issue of type `type:story`, `type:task` or `type:bug` whose `Feature group:` is the catch-all Feature. The re-check mode (Urgency re-check, above) applies to such an issue with an open weekly sort blocker and a counting comment newer than it. For any other issue the session writes nothing and stops.

## Writes

In the re-check mode the session writes only its one `## Placement escalation` or `Urgency check: routine` comment (Urgency re-check, above). Otherwise the session writes only:

- the `### Catch-all sort — YYYY-MM-DD` entry under `## Decisions` (Moved, Maintenance, Decided by a merged spec), and for Moved the rewritten `Parent epic:`, `Feature group:` and the spec record lines;
- for Decision, the `Type: decision` Blocked Declaration, with the `Next step` lines made by `hpw next-step render`;
- one Session Summary comment: `Command: catch-all-sort`, `Issue / PR: #<n>`, the `Catch-all sort: …` line and `Next action:`.

The session writes no other body section, no label and no `scripts/refine-check` gate, and refines nothing. `/refine-story`, `/refine-bug` and `/refine-task` continue from the latest sort entry.

## Session Summary

```
## Session Summary
Command: catch-all-sort
Issue / PR: #<issue-number>
Catch-all sort: <moved to #<feature> (F<k>.<m>) | moved to #<feature> (covering spec section) | maintenance M<n> | decided by spec <path> → <provision> | decision M<n> | decision general-line>
Next action: <"Sorted; refinement next", or "Needs PO decision — <next step>">
```

When the sort ends in a decision (outcome 4) with `Delivery: immediate`, `Next action:` is `Needs PO decision — <next step>`, with `<next step>` the step made by `hpw next-step render --command /unblock --number <n> --where "a reply on GitHub" --then "the dispatcher's next run starts `/refine <n>`"` without its leading `Next step: `, never written by hand: the PO replies on GitHub on the issue with `Decision <letter>` and a line `/unblock`. With `Delivery: weekly list` it is `Needs PO decision — <next step>` with the weekly step of Decision delivery (above) instead. Every other outcome writes `Next action: Sorted; refinement next`.
