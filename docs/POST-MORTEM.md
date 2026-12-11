# Post-mortem facts

`hpw post-mortem` prints the same facts about a closed piece of work, read the same way from GitHub every time, so a post-mortem records what happened and not what a session remembers (Epic #617, Feature #625). It reads GitHub only (GET requests) and writes nothing: no comment, label, board status or file (ADR-010).

```text
hpw post-mortem story --issue <n> --repo <owner/repo> [--pr <n>] [--when-required] [--json]
hpw post-mortem closure --issue <n> --repo <owner/repo> [--json]
```

## Who records a post-mortem, and when

- A `type:bug`: always.
- A `type:story` or `type:task`: only after a deviation (see Deviation test), at `/cleanup`.
- A Feature or an Epic: in `/verify-closure` phase 1.

The commands that call `hpw post-mortem` are separate stories (#870 `/cleanup`, #871 `/verify-closure`); this document and the command define the facts.

## Facts

The facts, in this order. The review figures are those of `docs/REVIEW-ROUNDS.md` (`review_rounds.count_pr`); they are not defined again here.

1. **Issue**: the issue number and its type label.
2. **Merged PR**: the merged PR that closes the issue (the latest merged one, or `--pr`), its merge time, and the hours from PR creation to merge.
3. **Review**: review requests, Codex reviews, P1 findings and fix rounds as `docs/REVIEW-ROUNDS.md` defines them, plus the reviews with state `CHANGES_REQUESTED`.
4. **CI**: the number of PR head commits whose `pytest` check concluded `failure`, of the commits checked. A commit is checked when it has a `pytest` check run; the latest run of a commit counts; a cancelled or skipped run is no failure.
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
| `CI loop` | `pytest` failed on two or more distinct head commits of the PR |
| `rework` | the issue was reopened at least once, or another PR that closes the issue was closed without merge |
| `residual risk` | at least one `residual risk:` item in the latest implement Session Summary |

The result is `Deviation: none` or `Deviation: <reasons>`, the reasons in the order of the table. One failed `pytest` head is no `CI loop`. A post-mortem is required for every `type:bug`, and for a `type:story` or `type:task` only when the result is not `none`.

## Output

`story` prints `## Post-mortem facts`, the marker `<!-- hpw:post-mortem issue=<n> pr=<pr> -->`, then one `- <fact>: <value>` line per fact, ending with `- Deviation:`. `--when-required` prints nothing when no post-mortem is required (exit `0`). `--json` prints one object with the keys `issue`, `type`, `pr`, `merged_at`, `hours_to_merge`, `review`, `ci`, `sessions`, `rework`, `residual_risks`, `catch_all_issues`, `deviation` (a list of reason strings) and `required` (boolean).

`closure` for a `type:feature` lists every Story, Task and Bug whose body names `Feature group: #<n>`; for a `type:epic`, every Feature whose body names `Parent epic: #<n>` and every Story, Task and Bug under them or directly under the Epic. It prints the table `| Child | Type | Deviation | P1 findings | Fix rounds | Failed pytest heads | Reopened | Residual risks |` with one row per closed child that has a merged PR (an Epic adds a `Feature` column; a closed child without a merged PR is a row with `no merged PR`), then `Totals:`, `Decision blockers declared:` (`## Blocked Declaration` comments with `Type: decision` on the target and its children) and `Elapsed:` (first child PR's creation to last child PR's merge). `--json` has the keys `target`, `type`, `children`, `totals`, `decision_blockers` and `elapsed_hours`.

## Exit codes

`0` on success, also when `--when-required` prints nothing. `2` with a one-line reason on stderr and nothing on stdout when the issue, its labels, the PR or any fact cannot be read, when no merged PR closes the issue, or when the issue is not of a type the subcommand accepts (`story`: `type:story`, `type:task`, `type:bug`; `closure`: `type:feature`, `type:epic`).
