# Command: `hpw dispatcher facts read`

Reads, from GitHub alone, the facts the scheduler needs to choose the next refinement or implementation action, and derives three facts per issue: **refined**, **ready** and **stale**. It never writes to GitHub (ADR-010: decisions come from facts, never from board status; ADR-014: one building block, one JSON line). Code: `src/headless_pr_workflow/dispatcher/facts.py`.

```
hpw dispatcher facts read --repo <owner/repo> [--epic <n>] [--dry-run]
```

Python, same result as the command prints: `read_facts(gateway, repo, *, epic=None, env=None) -> Result`.

`--epic <n>` limits the output to that Epic and the issues whose `Parent epic:` is `#n`. `--dry-run` is accepted and changes nothing: the command has no write to skip.

Environment: `GH_TOKEN` (through `gh`), `DECISION_BLOCKER_PO_LOGIN` (the PO's login; `/unblock` counts only from it). When it is unset or blank, the default PO login (`DEFAULT_PO_LOGIN` in `write.py`) is used and one `[FACTS]` line on stderr says so.

## Exit codes

| Code | Meaning |
|---|---|
| `0` | read. One issue that cannot be read is reported on that issue and stays exit `0`. |
| `2` | invalid arguments |
| `3` | the open-issue list, the `specs/` folder or a spec file's history could not be read (`epics` and `issues` are empty) |

Exit `1` is not used.

## Output

One JSON line on stdout: `{"ok", "block": "facts", "operation": "read", "result": "read" | "unreadable", "epics", "issues", "error"}`. Log lines go to stderr; tokens are masked.

Each Epic: `number`, `title`, `prio`, `spec`, `record`, `stale`, `refinement`, `decision_blocker`. The last two follow the rules below for a Feature or story; both are `null` when the Epic's comments cannot be read (stderr names the step).

- `spec.state`: `merged` (with `path`, the newest `commit` on `main` that changed it and its `committed_at`), `missing` (no `specs/<epic>-*/spec.md` on `main`) or `ambiguous` (more than one). The last two carry a `reason` naming `specs/<epic>-*/spec.md`.

Each Feature or story (Story, Task, Bug): `number`, `title`, `type`, `prio`, `epic`, `feature` (the `Feature group:` of a story), `criterion_prefix` (Feature only), `record`, `refinement`, `decision_blocker`, `dependency_blocker` (stories), `other_blocker` (stories), `dependencies` (stories), `files_affected`, `refined`, `ready`, `stale`, `unsorted`, `urgency_recheck`, `reasons`. `prio` is the `prio:` label.

## Facts

**`record.state`** compares the issue's `Spec:` line (the format `scripts/refine-check` checks) with the Epic's newest spec commit through GitHub compare:

| State | When |
|---|---|
| `current` | the line names the Epic's spec path at a commit equal to, or descending from, the newest spec commit |
| `stale` | the commit is older (`behind` or `diverged`) |
| `missing` | no `Spec:` line |
| `invalid` | malformed line, another path, or a commit GitHub cannot find |
| `unchecked` | the line is valid, but the Epic has no merged spec to compare with |

**`refinement`** is the latest refine Session Summary (`## Session Summary` with `Command: refine` or `Command: refine-<type>`): `created_at`, `url` and `refine_check` (`pass`, `fail`, `unreadable`, or `none` when there is no summary), and `waits_for_spec`: for a summary that does not pass, the spec its `Next action:` line names (issue #872), else `null`. The line names an Epic with run `` `/spec <epic>` `` or a spec PR with reply `` `review and merge the spec PR` on #<pr> `` (the wording of `hpw next-step render`, `docs/NEXT-STEP-KINDS.md`); a line that names neither gives `null`. The object has `epic` or `pr` (the other `null`), `state` (`merged`, `not-merged` or `unreadable`) and `merged_at`: the newest commit time of that Epic's spec on `main`, or the PR's merge time; `null` unless `merged`. `spec_epic` (issue #1010) is the Epic whose spec is waited for: the `/spec <epic>` number, or for a spec PR the one Epic whose `specs/<epic>-*/` folder the PR changes (`null` when it changes none or several, and for a working title); it adds to the fields above and changes none of them. A read failure, of the PR's file list too, gives `unreadable` and does not make the issue unreadable.

**A sort after the refinement** (issue #1023). For a story (Story, Task, Bug) whose latest refine summary passes, a trusted `## Session Summary` with `Command: catch-all-sort` created strictly later than that refine summary makes the story not refined and not ready, with the reason `sorted-after-refinement`: the sort moved it after it was refined, so it waits under its new Feature. A refine summary created at or after the sort summary leaves the facts as before. With no refine summary, or one that does not pass, `no-passing-summary` is the only reason. A Feature or Epic is unchanged; `refinement` keeps its shape.

**`decision_blocker`** is the latest `## Blocked Declaration` with `Type: decision`: `state` `none`, `open` or `unblocked` (with `unblocked_at`). It is `unblocked` when a later comment by `DECISION_BLOCKER_PO_LOGIN` has a line that is exactly `/unblock`. `unblocked_at` is the time of the `/unblock` that answers the decision blocker: the newest one before the first later trusted `## Blocked Declaration`, or the first one after the decision blocker when none lies before that declaration, so a later `/unblock` of another blocker type does not move it (#746). A catch-all sort decision blocker (the reading of `placement._is_sort_blocker`) has a second lift (#1177): a later `## Placement answer` comment by the automation account `hpw-automation[bot]` (`write.APP_LOGIN`; a copy by any other account, the PO and other bots included, lifts nothing) with the `## Placement answer` heading line, the marker `<!-- hpw:placement-answer reply=<id> issue=<n> -->`, a line `Reply: <url>` that links a comment on the catch-all Feature's issue (`CATCH_ALL_FEATURE`) whose id is the marker's `reply=`, and a line `Decision <letter>`. It makes the blocker `unblocked` with `unblocked_at` the answer's `created_at`, read by `session_blocker.placement_answers` in the open-blocker rule, here and in `notify.latest_decision_blocker`. An answer older than the blocker lifts nothing.

**`dependency_blocker`** (stories only; `null` otherwise) has the same shape for a `## Blocked Declaration` with `Type: dependency`. It is `unblocked` when a later `/unblock` line by `DECISION_BLOCKER_PO_LOGIN` exists, or a trusted `Unblocked` comment (the Blocked Status Protocol's resolution line) follows it, or a passing refine Session Summary is later than the declaration. While it is `open` the story is not ready (`open-dependency-blocker`); `refined` is unchanged, so the story counts as refined-but-waiting.

**`other_blocker`** (stories only; `null` otherwise) has the same shape for a `## Blocked Declaration` with `Type: external`, `resource` or `conflict`; the newest declaration of those three types decides. It is `unblocked` when a later `/unblock` line by `DECISION_BLOCKER_PO_LOGIN` exists, or a trusted `Unblocked` comment that is not itself a declaration follows it (the rule of `other_blocker_open`). A passing refine Session Summary does not lift it. A newer declaration after a lift opens it again. While it is `open` the story is not ready (`open-other-blocker`); `refined`, `decision_blocker` and `dependency_blocker` are unchanged (#561).

**Trusted authors.** `refinement`, `decision_blocker`, `dependency_blocker` and `other_blocker` count only comments by `DECISION_BLOCKER_PO_LOGIN`, an `OWNER`, `MEMBER` or `COLLABORATOR`, or a Bot (the rule of `latest_decision_blocker_json`). Any other author is ignored.

**`dependencies`** lists each issue in the leading run of an entry under `Hard depends on:` (the text on the label line, or one list item with its continuation lines) as `closed`, `open` or `unresolvable` (not found, or its read failed); `None.` means none. The leading run is `#<n>` references at the start of the entry, optionally after one kind word (`Issue`, `Story`, `Task`, `Bug`, `Feature`, `Epic`, `PR`), joined by `,`, `/`, `&`, `+` or `and`; every `#<n>` after the run is context and no dependency, and an entry with no leading reference counts as an entry without an issue number. `dependencies.state` is `unreadable` when the `## Dependencies` section or the line is missing. A close reason is not used: closed is closed.

**`unsorted`** (issue #999) is set for each open Story, Task or Bug whose `Feature group:` is the catch-all Feature (`CATCH_ALL_FEATURE` in `src/headless_pr_workflow/catch_all.py`), and `null` for every other issue and for an issue whose facts could not be read. It is `true` when the body's `## Decisions` section has no `### Catch-all sort` entry (the same heading test as "no sort entry" of `catch_all_sort` in `scripts/refine-check`, `has_sort_entry` in `facts.py`) and `decision_blocker.state` is `none`; `false` when there is a sort entry, or a `Type: decision` Blocked Declaration, open or answered. [`hpw dispatcher scheduler next`](dispatcher-scheduler.md) gives each unsorted issue the sort step.

**`urgency_recheck`** (issue #1173) is `null`, or `{"comment": "<html_url>", "created_at": "<ISO time>"}` for an open Story, Task or Bug under the catch-all Feature that waits for the weekly placement list (its open decision blocker is a trusted catch-all sort blocker with `Delivery: weekly list` and no trusted `## Placement escalation` with a `Delivery: immediate` line after it) and has a counting comment: the newest trusted comment (the trust of the blocker readings) created after the blocker and after the latest `Urgency check: routine` comment, that is no `## Placement escalation`, `## Placement answer`, list (`hpw:placement-list`), acknowledgement (`hpw:placement-ack`) or `Urgency check: routine` comment, no `## Session Summary`, and no comment whose every non-blank line is `Decision <letter>` or `/unblock`. It is `null` for every other issue; an untrusted comment never sets it. The rule is `urgency_recheck` in `src/headless_pr_workflow/dispatcher/placement.py`. [`hpw dispatcher scheduler next`](dispatcher-scheduler.md) gives such an issue the sort step with reason `urgency-recheck`.

**`files_affected`** (Feature or story) lists the paths under `## Files affected`, parsed by the one parser the new-work pre-flight of `scripts/dispatcher-invoke.sh` also uses (`hpw dispatcher admission start`): the section runs from the first line starting with `## Files affected` to the next line starting with `##`, each `- ` item loses its backticks and a `(note)`. It is `null` when the section is missing and `[]` when it has no items. `hpw dispatcher scheduler next` uses it for the file-overlap check ([dispatcher-scheduler.md](dispatcher-scheduler.md)).

**`refined`** (Feature or story) is true only when all hold:

1. under an Epic with spec `merged`, `record.state` is `current` (under `missing` or `ambiguous` no record is required);
2. the latest refine Session Summary reports `pass`;
3. the decision blocker is not `open`;
4. when the blocker is `unblocked`, that summary is later than `unblocked_at`, unless the PO's `/unblock` is an *`/implement` answer* (issue #1051, the rule `implement_answer` of [DISPATCHER-DECISIONS.md](../DISPATCHER-DECISIONS.md)): the newest trusted `Type: decision` declaration names `/implement <n>`, one PO reply names a single `Decision <letter>` whose `Next step` does not name `/spec`, a standalone `/unblock` follows, and the story's linked open PR was a draft at that `/unblock` (from its draft events). Then `refined` follows from conditions 1 to 3 alone and `reasons` leaves out `summary-before-unblock`, while the PR is a draft and after it is Ready for review, until the story closes or a newer decision declaration is posted. The open PRs and the PR's draft events are read only when the comments carry such a candidate. Each of these keeps `summary-before-unblock`: a blocker declared by `/refine`; one declared by `/implement` with no linked open PR; the waiver blocker of a fix round (a `Question:` line with a form of "waive", in any letter case, #1065; `implement_declaration` leaves it out), on a draft PR as on one that is Ready for review, while a declaration that names a waiver only in an option still counts; a chosen option that names `/spec`; a reply with no single readable `Decision <letter>`; draft events or open PRs that cannot be read.

**`ready`** is true only for a Story, Task or Bug that is refined, whose hard dependencies are all `closed` (or that has none), whose `Hard depends on:` has no entry without an issue number (other than a `none` entry, text on the label line included), and whose `dependency_blocker` and `other_blocker` are not `open`. An Epic or Feature is never ready. A story becomes ready on the first read after its last hard dependency closes.

**`stale`** is true for an Epic, Feature or story whose Epic has spec `merged` and whose `record.state` is `stale` or `invalid`. Under an Epic with no merged spec it is false.

## Reasons

Every fact that does not hold carries a reason in `reasons`: `record-<state>`, `no-passing-summary`, `sorted-after-refinement`, `open-decision-blocker`, `summary-before-unblock`, `blocked-by #N`, `unresolvable #N`, `dependencies-unreadable`, `dependency-without-issue`, `open-dependency-blocker`, `open-other-blocker`. An issue that cannot be placed or read has one reason and is never refined, ready or stale: `no-parent`, `parent-not-open-epic`, `unreadable: <step>` (body, comments, or a failed compare).

Stderr has one line per issue, `[FACTS] #<n> <type> refined=<yes|no> ready=<yes|no> stale=<yes|no> <reasons>`, one line per Epic without a merged spec naming the expected path, and one line naming the failed step when the result is `unreadable`.
