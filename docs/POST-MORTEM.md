# Post-mortem facts

`hpw post-mortem` prints the same facts about a closed piece of work, read the same way from GitHub every time, so a post-mortem records what happened and not what a session remembers (Epic #617, Feature #625). It reads GitHub only (GET requests) and writes nothing: no comment, label, board status or file (ADR-010).

```text
hpw post-mortem story --issue <n> --repo <owner/repo> [--pr <n>] [--when-required] [--json]
hpw post-mortem closure --issue <n> --repo <owner/repo> [--json]
hpw post-mortem retro --epic <n> --repo <owner/repo>
hpw post-mortem lessons --issue <n> --repo <owner/repo> --summary <draft file>
```

## Who records a post-mortem, and when

- A `type:bug`: always.
- A `type:story` or `type:task`: only after a deviation (see Deviation test), at `/cleanup`.
- A Feature or an Epic: in `/verify-closure` phase 1.

The commands that call `hpw post-mortem` are separate stories (#870 `/cleanup`, #871 `/verify-closure`); this document and the command define the facts. `/verify-closure` runs `closure` as a required check and records its stdout under `### Post-mortem facts` in its summary.

## Facts

The facts, in this order. The review figures are those of `docs/REVIEW-ROUNDS.md` (`review_rounds.count_pr`); they are not defined again here.

1. **Issue**: the issue number and its type label.
2. **Merged PR**: the merged PR that closes the issue (the latest merged one, or `--pr`), its merge time, and the hours from PR creation to merge.
3. **Review**: review requests, Codex reviews, P1 findings and fix rounds as `docs/REVIEW-ROUNDS.md` defines them, plus the reviews with state `CHANGES_REQUESTED`.
4. **CI**: the number of PR head commits with a failed test part, of the commits checked. A commit with `pytest-part (<n>)` check runs is failed when the latest run (by `started_at`, then `id`) of at least one part concluded `failure` or `timed_out`; the summary `pytest` check is not read for it, because it fails when its parts were only cancelled. A commit with no `pytest-part` run is failed when its latest `pytest` run concluded `failure`. A commit is checked when it has a `pytest` or a `pytest-part` run; a cancelled or skipped run is no failure.
5. **Sessions**: the number of `Command: implement` Session Summaries on the PR and how many of them have `Next: implementation`.
6. **Rework**: the number of `reopened` events on the issue, and the other PRs that close the issue and were closed without merge.
7. **Residual risks**: the `residual risk:` items on the `Deviation:` line of the latest `Command: implement` Session Summary on the PR (items are joined by `; `); earlier summaries are not read.
8. **Catch-all issues**: the issues named on a `Catch-all issue: #<n>` line in the PR's review-thread replies.
9. **Deviation**: the result of the deviation test.

## Deviation test

Four reasons, each read only from the facts above:

| Reason | True when |
|---|---|
| `review blocker` | at least one P1 or P0 Codex finding, or at least one `CHANGES_REQUESTED` review |
| `CI loop` | a test part failed on two or more distinct head commits of the PR |
| `rework` | the issue was reopened at least once, or another PR that closes the issue was closed without merge |
| `residual risk` | at least one `residual risk:` item in the latest implement Session Summary |

The result is `Deviation: none` or `Deviation: <reasons>`, the reasons in the order of the table. One failed `pytest` head is no `CI loop`. A post-mortem is required for every `type:bug`, and for a `type:story` or `type:task` only when the result is not `none`.

## Output

`story` prints `## Post-mortem facts`, the marker `<!-- hpw:post-mortem issue=<n> pr=<pr> -->`, then one `- <fact>: <value>` line per fact, ending with `- Deviation:`. `--when-required` prints nothing when no post-mortem is required (exit `0`). `--json` prints one object with the keys `issue`, `type`, `pr`, `merged_at`, `hours_to_merge`, `review`, `ci`, `sessions`, `rework`, `residual_risks`, `catch_all_issues`, `deviation` (a list of reason strings) and `required` (boolean).

`closure` for a `type:feature` lists every Story, Task and Bug whose body names `Feature group: #<n>`; for a `type:epic`, every Feature whose body names `Parent epic: #<n>` and every Story, Task and Bug under them or directly under the Epic. It prints the table `| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |` with one row per closed child that has a merged PR (an Epic adds a `Feature` column; a closed child without a merged PR is a row with `no merged PR`), then `Totals:`, `Decision blockers declared:` (`## Blocked Declaration` comments with `Type: decision` on the target and its children) and `Elapsed:` (first child PR's creation to last child PR's merge). `--json` has the keys `target`, `type`, `children`, `totals`, `decision_blockers` and `elapsed_hours`.

`retro` reads the latest `## Technical Closure Verification` comment (marker `<!-- verify-closure:issue=<n>;main=`) of the closed Epic and of each Feature whose body names `Parent epic: #<n>`, and prints a `retro.md`: `# Retro: Epic #<n> — <title>`, `Closed: <date>`, then `## Epic #<n>` and one `## Feature #<k> — <title>` per Feature, each with `Summary: <comment URL>` and the `### Post-mortem facts` and `### Lesson proposals` content of that summary. It has no `--json`.

## Lessons check

`lessons` reads the `### Lesson proposals` section of a drafted closure summary (the local file given by `--summary`) and checks it against the closure facts, which it collects itself as `closure` does; a facts table pasted into the draft is never used. It makes GET reads only. The children a section must name are the closure rows with type `type:bug` or a Deviation other than `none`. A section is accepted when it holds at least one `#### ` proposal, when it is one reason line `none — read #<n>[, #<n>...]: <reason>` that names every such child with a non-empty reason, or when it is a bare `none` and no such child exists. Otherwise the check prints `lessons: #<n> not named — <type:bug | deviation reasons>` for each missing child and `lessons: write a proposal, or none — read #<n>[, #<n>...]: <reason>`, and exits `1`. It prints `lessons: ok` and exits `0` for an acceptable section.

### Epic closures

An Epic's closure reads the `### Lesson proposals` section of each direct child Feature's latest closure summary first, and looks for causes that two or more Features share; such a proposal names each Feature's fact row on `Source:`. It reads bugs and P1 findings again only for a Feature that the Group rule puts in the second group. The Epic's section opens with the line

`Features read: lessons section of <#f, ... | none>; bugs and P1 findings again of <#f, ... | none>`

and every Feature under the Epic appears on it exactly once.

Group rule, recomputed by the check from GitHub (never from a facts table in the draft): a Feature is in `bugs and P1 findings again` when its latest closure summary has no `### Lesson proposals` section or the section is exactly `none`, and its closure facts include a `type:bug` child or a Deviation other than `none`. Every other Feature is in `lessons section of`; a section `none — read ...` is not bare.

For an Epic target the check also prints one line per fault and exits `1` when the `Features read:` line is missing or malformed (`lessons: the section must open with ...`), a Feature is left out (`lessons: #<n> not named in the Features read line`), a Feature is named twice (`lessons: #<n> named twice in the Features read line`), a number is no Feature under the Epic, or a Feature is in the wrong group (`lessons: #<n> is read again, not lessons section of` and the other way round). After the line, the rest of the section is checked as for a Feature, with the Features in place of the children: a proposal, or one reason line `none — read #<n>[, #<n>...]: <reason>` that names every Feature whose facts include a bug or a deviation (`lessons: #<n> not named — ...`). A Feature with no closure summary, or any failed read, exits `2` with a one-line reason on stderr; it is never read as a missing section. `/verify-closure` runs it on the drafted summary before posting (issue #1101, Feature #1116).

## retro.md

After an Epic closes, the Tech Lead opens one PR that adds `specs/<n>-<slug>/retro.md`, next to the Epic's `spec.md`, with the output of `hpw post-mortem retro --epic <n>`, and adds as lesson files under `docs/lessons/` the lesson proposals the Tech Lead accepts. The PO merges that PR, as a `specs/` and `docs/lessons/` change (ADR-011, #862). A reason line `none — read #<n>: <reason>` is no proposal, so it starts no lessons PR. `/verify-closure` writes neither file: phase 1 records the facts and proposals in its one evidence comment, and the Epic's `## Closure Evidence` names this step on its `- Retro:` line. A Feature has no spec folder; its part is a section of its Epic's retro. A Feature closed before its summary carried these sections makes `retro` exit `2`; the Tech Lead then writes that part by hand in the retro PR.

A Feature whose `Parent epic:` is the catch-all Epic #530 (`CATCH_ALL_EPIC`) has no Epic retro, because #530 never closes. After such a Feature closes with a `### Lesson proposals` section that holds a proposal (a `#### ` block; the line `none` and a `none — read #<n>: <reason>` line are no proposal), the Tech Lead opens one lessons PR that adds each accepted proposal as a lesson file under `docs/lessons/` with its `## Index` entry, and names each other proposal in the PR body as not accepted, with a reason. The PO merges it (ADR-011, #862). Features of other Epics keep the Epic's `retro.md` PR, and `/verify-closure` writes no file.

## Exit codes

`0` on success, also when `--when-required` prints nothing. `2` with a one-line reason on stderr and nothing on stdout when the issue, its labels, the PR or any fact cannot be read, when no merged PR closes the issue, or when the issue is not of a type the subcommand accepts (`story`: `type:story`, `type:task`, `type:bug`; `closure`: `type:feature`, `type:epic`; `retro`: `type:epic`; `lessons`: `type:feature`, `type:epic`). `lessons` exits `1` when the section leaves a bug or deviation child unnamed (for an Epic: a Feature or the `Features read:` line at fault), and `2` also when `--summary` is missing or unreadable or the draft has no `### Lesson proposals` section. `retro` also exits `2` when the Epic or one of its Features is open, or a summary or one of its two sections is missing or unreadable.
