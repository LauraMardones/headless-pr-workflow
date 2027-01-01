# Command: `hpw dispatcher catch-all-age`

Prints the catch-all issues that wait too long, oldest first, so a blocker left unanswered for days is visible in the run log. It reads GitHub facts alone (`read_facts` for the standing catch-all Epic, filtered to `CATCH_ALL_FEATURE`, and the open-issue list for `created_at`); it never writes and reads no board; only with `--queue` does it queue `catch_all_wait` events (below). The retry step of `dispatcher.yml` runs it on every enabled cycle. Code: `src/headless_pr_workflow/dispatcher/catch_all_age.py`.

```
hpw dispatcher catch-all-age --repo <owner/repo> [--queue] [--dry-run] [--json]
```

`--queue` (issue #1014): after printing its block, register one `catch_all_wait` Slack event for each listed item more than 120 hours (not 5 whole days) past its `since`, with `scripts/dispatcher-notify-retry.sh register --event catch_all_wait --issue <n> --since <since> --context <json>`; the key `catch_all_wait:<issue>:<since>` de-duplicates a later run, and a new wait on the issue has a new `since`. The context holds `issue`, `issue_title`, `issue_url`, `kind`, `since`, `days` and `next_step` (rendered by the `hpw next-step` renderer: `/unblock` for `unanswered`, `/catch-all-sort` for `unsorted`, the spec step for `waits-for-spec`). A failed `register` logs `[CATCH-ALL AGE] Warning: could not register <key>` on stderr and the next cycle tries again; an `unreadable` read queues nothing. The retry step passes `--queue`; the retry script's resolution read does not, so it never queues. With `--dry-run`, `register` only logs `[DRY RUN] Would register actionable event`. Without `--queue` the rule has no write; `--dry-run` alone changes nothing.

`--queue` also runs the placement step (issue #1171, `src/headless_pr_workflow/dispatcher/placement_step.py`), after the block and the `catch_all_wait` registrations, also when the block is `none`. It posts the week's placement list on the catch-all Feature's issue when `placement.plan` says it is due and registers one `placement_list` event (`--issue <CATCH_ALL_FEATURE> --since <ISO week>`), and every later run of that week registers the week's list comment again under the same key, so a failed registration is retried and the week keeps one event; for each PO reply there that is not acknowledged yet it posts the `## Placement answer` comments on the answered issues, then the acknowledgement. Every text is the plan's, unchanged. It prints one `[PLACEMENT]` line per action on stderr (the list posted with its URL, an answer or an acknowledgement posted, `nothing due: <reason>`) and one `[PLACEMENT] Error: <reason>` line per failure; a failed read posts nothing. With `--dry-run` it prints what it would post and posts and registers nothing. The exit and the `--json` line are unchanged: `0` also when the step fails.

## Exit codes

| Code | Meaning |
|---|---|
| `0` | the block was printed, including `none` and `unreadable: <reason>` |
| `2` | invalid arguments |

## The three kinds

Elapsed time is compared with the threshold (more than 48 hours, more than 120 hours); days are whole days elapsed. An item at or under its threshold is left out. An issue is at most one kind.

| Kind | Threshold | Since | Read from |
|---|---|---|---|
| `unsorted` | 2 days | the issue's `created_at` | the `unsorted` fact of the facts reader (Story #999) |
| `unanswered` | 5 days | the decision blocker comment's `created_at` | the latest decision blocker is `open` |
| `waits-for-spec` | 5 days | the PO's `/unblock` (`unblocked_at`) | the latest decision blocker is answered, the latest refine Session Summary after `unblocked_at` does not pass, and its `refinement.waits_for_spec` is `not-merged` (a `/spec <n>`, `/spec "<working title>"` or `review and merge the spec PR` step in `Next action:`) |

A wait ends when the spec merges, a later refinement passes, the issue closes or it leaves the catch-all Feature. An item whose `waits_for_spec` is `unreadable`, or whose comments cannot be read, is not listed; with `--json` its number is in `unreadable`, so the retry script keeps a queued `catch_all_wait` event for it instead of resolving it.

## Output

```
[CATCH-ALL AGE] 3 catch-all issues wait too long, oldest first:
[CATCH-ALL AGE] #738 waits-for-spec 16d since 2026-12-05T09:12:00Z: /spec 418 not merged — <title>
[CATCH-ALL AGE] #823 unanswered 7d since 2026-12-14T10:00:00Z: <blocker comment URL> — <title>
[CATCH-ALL AGE] #950 unsorted 3d since 2026-12-18T08:00:00Z: no sort entry — <title>
```

Oldest `since` first, ties by issue number; one item reads `1 catch-all issue waits too long, oldest first:`. With none: `[CATCH-ALL AGE] none`. When the facts cannot be read: `[CATCH-ALL AGE] unreadable: <reason>`, exit `0`, no item line.

With `--json`, one line: `{"operation": "catch-all-age", "result": "listed" | "none" | "unreadable", "items": [{"issue", "kind", "since", "days", "url", "title"}], "error"?}`, `items` in the order of the block.
