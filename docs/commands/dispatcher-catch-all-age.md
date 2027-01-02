# Command: `hpw dispatcher catch-all-age`

Prints the catch-all issues that wait too long, oldest first, so a blocker left unanswered for days is visible in the run log. It reads GitHub facts alone (`read_facts` for the standing catch-all Epic, filtered to `CATCH_ALL_FEATURE`, the open-issue list for `created_at`, the comments of the `CATCH_ALL_FEATURE` issue once per run for its placement lists, and the comments of each issue whose facts show an open decision blocker, all from GitHub at that moment, no cache); it never writes and reads no board; only with `--queue` does it queue `catch_all_wait` events (below). The retry step of `dispatcher.yml` runs it on every enabled cycle. Code: `src/headless_pr_workflow/dispatcher/catch_all_age.py`.

```
hpw dispatcher catch-all-age --repo <owner/repo> [--queue] [--dry-run] [--json]
```

`--queue` (issue #1014): after printing its block, register one `catch_all_wait` Slack event for each listed `unsorted`, `unanswered` or `waits-for-spec` item more than 120 hours (not 5 whole days) past its `since`, with `scripts/dispatcher-notify-retry.sh register --event catch_all_wait --issue <n> --since <since> --context <json>`; the key `catch_all_wait:<issue>:<since>` de-duplicates a later run, and a new wait on the issue has a new `since`. An `awaiting-delivery` or `missed-delivery` item registers none; an `unanswered` item first delivered by a list (detail `list <YYYY-Www> <list comment URL>`) registers none either: the rows a list delivered first share one `catch_all_overdue` event (issue #1180), registered with `--issue 538 --since <list week>` (key `catch_all_overdue:538:<list week>`) once the rows are more than 120 hours past that list, with the context `week`, `list_url`, `count`, `rows` (each `issue`, `title`, `url`, whole `days` since the list, `since`) and `next_step` (the `#<n>: Decision <letter>` reply on #538, rendered as for `placement_list`). A later run, a later list naming the same rows and an answer to some rows add no second event, because a later list never moves a row's first delivery. When at least one item is `missed-delivery`, one `placement_list_missed` event per ISO week of the run is registered with `--issue 538 --since <YYYY-Www>` (key `placement_list_missed:538:<YYYY-Www>`), its `rows` naming every missed row (`days` since sorting, `since` the blocker comment), `count`, `week` and the `/unblock` next step of the oldest missed row. The retry script drops either event when its one `--json` read lists none of its rows (by `issue` and `since`) and none of their issues is `unreadable`. The context holds `issue`, `issue_title`, `issue_url`, `kind`, `since`, `days` and `next_step` (rendered by the `hpw next-step` renderer: `/unblock` for `unanswered`, `/catch-all-sort` for `unsorted`, the spec step for `waits-for-spec`). A failed `register` logs `[CATCH-ALL AGE] Warning: could not register <key>` on stderr and the next cycle tries again; an `unreadable` read queues nothing. The retry step passes `--queue`; the retry script's resolution read does not, so it never queues. With `--dry-run`, `register` only logs `[DRY RUN] Would register actionable event`. Without `--queue` the rule has no write; `--dry-run` alone changes nothing.

`--queue` also runs the placement step (issue #1171, `src/headless_pr_workflow/dispatcher/placement_step.py`), before the age read (issue #1179), so a list it posts in this run already counts as delivered in the block, also when the block is `none`. It posts the week's placement list on the catch-all Feature's issue when `placement.plan` says it is due and registers one `placement_list` event (`--issue <CATCH_ALL_FEATURE> --since <ISO week>`), and every later run of that week registers the week's list comment again under the same key, so a failed registration is retried and the week keeps one event; for each PO reply there that is not acknowledged yet it posts the `## Placement answer` comments on the answered issues, then the acknowledgement. Every text is the plan's, unchanged. It prints one `[PLACEMENT]` line per action on stderr (the list posted with its URL, an answer or an acknowledgement posted, `nothing due: <reason>`) and one `[PLACEMENT] Error: <reason>` line per failure; a failed read posts nothing. With `--dry-run` it prints what it would post and posts and registers nothing. The exit and the `--json` line are unchanged: `0` also when the step fails.

## Exit codes

| Code | Meaning |
|---|---|
| `0` | the block was printed, including `none` and `unreadable: <reason>` |
| `2` | invalid arguments |

## The five kinds

Elapsed time is compared with the threshold (more than 48 hours, more than 120 hours, more than 168 hours); days are whole days elapsed since `since`. An item at or under its threshold is left out. An issue is at most one kind: a row that is `unanswered` is never also `awaiting-delivery` or `missed-delivery`.

| Kind | Threshold | Since | Read from | Detail | `catch_all_wait` |
|---|---|---|---|---|---|
| `unsorted` | 2 days | the issue's `created_at` | the `unsorted` fact of the facts reader (Story #999) | `no sort entry` | yes |
| `awaiting-delivery` | none: listed at any age | the blocker comment (the sort time) | the latest decision blocker is `open`, is a sort blocker with `Delivery: weekly list`, is not escalated, and no trusted `hpw:placement-list` comment created at or after it names the issue | `no list yet` | no |
| `missed-delivery` | 7 days (168 hours) | the blocker comment | the same row, more than 168 hours after sorting | `no list within 168 hours` | no |
| `unanswered` | 5 days | the blocker's first delivery (`placement.first_delivery`, issue #1179): the first such list comment naming the issue for a weekly row; the `## Placement escalation` comment for a row escalated before any list; the blocker comment for `Delivery: immediate`, for a blocker with no `Delivery:` line and for a decision blocker that is no sort blocker. A later list never moves it | the latest decision blocker is `open` and was delivered | `list <YYYY-Www> <list comment URL>`, `escalated <escalation comment URL>`, or the blocker comment URL | yes, keyed by the first delivery; a row first delivered by a list: no, its list's `catch_all_overdue` instead (#1180) |
| `waits-for-spec` | 5 days | the PO's answer (`unblocked_at`: the `/unblock`, or the `## Placement answer` comment) | the latest decision blocker is answered, the latest refine Session Summary after `unblocked_at` does not pass, and its `refinement.waits_for_spec` is `not-merged` (a `/spec <n>`, `/spec "<working title>"` or `review and merge the spec PR` step in `Next action:`) | `<spec step> not merged` | yes |

A wait ends when the spec merges, a later refinement passes, the issue closes or it leaves the catch-all Feature. An item whose `waits_for_spec` is `unreadable`, or whose comments cannot be read (by the facts reader or by the delivery read), is not listed; with `--json` its number is in `unreadable`, so the retry script keeps a queued `catch_all_wait` event for it instead of resolving it.

## Output

```
[CATCH-ALL AGE] 6 catch-all issues wait too long, oldest first:
[CATCH-ALL AGE] #738 waits-for-spec 16d since 2026-12-05T09:12:00Z: /spec 418 not merged — <title>
[CATCH-ALL AGE] #971 missed-delivery 7d since 2026-12-14T11:00:00Z: no list within 168 hours — <title>
[CATCH-ALL AGE] #980 unanswered 7d since 2026-12-14T06:00:00Z: list 2026-W51 <list comment URL> — <title>
[CATCH-ALL AGE] #823 unanswered 7d since 2026-12-14T10:00:00Z: <blocker comment URL> — <title>
[CATCH-ALL AGE] #970 awaiting-delivery 6d since 2026-12-15T12:00:00Z: no list yet — <title>
[CATCH-ALL AGE] #950 unsorted 3d since 2026-12-18T08:00:00Z: no sort entry — <title>
```

Oldest `since` first, ties by issue number; one item reads `1 catch-all issue waits too long, oldest first:`, also when every item is an unsent row. With none: `[CATCH-ALL AGE] none`. When the facts or the comments of the `CATCH_ALL_FEATURE` issue cannot be read: `[CATCH-ALL AGE] unreadable: <reason>`, exit `0`, no item line.

With `--json`, one line: `{"operation": "catch-all-age", "result": "listed" | "none" | "unreadable", "items": [{"issue", "kind", "since", "days", "url", "title"}], "unreadable": [<issue numbers>], "error"?}`, `items` in the order of the block; `kind` is one of `unsorted`, `awaiting-delivery`, `missed-delivery`, `unanswered`, `waits-for-spec`.
