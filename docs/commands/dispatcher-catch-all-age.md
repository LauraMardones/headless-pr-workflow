# Command: `hpw dispatcher catch-all-age`

Prints the catch-all issues that wait too long, oldest first, so a blocker left unanswered for days is visible in the run log. It reads GitHub facts alone (`read_facts` for the standing catch-all Epic, filtered to `CATCH_ALL_FEATURE`, and the open-issue list for `created_at`); it never writes, reads no board and queues nothing. The retry step of `dispatcher.yml` runs it on every enabled cycle. Code: `src/headless_pr_workflow/dispatcher/catch_all_age.py`.

```
hpw dispatcher catch-all-age --repo <owner/repo> [--dry-run] [--json]
```

`--dry-run` is accepted and changes nothing: the rule has no write.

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

A wait ends when the spec merges, a later refinement passes, the issue closes or it leaves the catch-all Feature. An item whose `waits_for_spec` is `unreadable`, or whose comments cannot be read, is not listed.

## Output

```
[CATCH-ALL AGE] 3 catch-all issues wait too long, oldest first:
[CATCH-ALL AGE] #738 waits-for-spec 16d since 2026-12-05T09:12:00Z: /spec 418 not merged — <title>
[CATCH-ALL AGE] #823 unanswered 7d since 2026-12-14T10:00:00Z: <blocker comment URL> — <title>
[CATCH-ALL AGE] #950 unsorted 3d since 2026-12-18T08:00:00Z: no sort entry — <title>
```

Oldest `since` first, ties by issue number; one item reads `1 catch-all issue waits too long, oldest first:`. With none: `[CATCH-ALL AGE] none`. When the facts cannot be read: `[CATCH-ALL AGE] unreadable: <reason>`, exit `0`, no item line.

With `--json`, one line: `{"operation": "catch-all-age", "result": "listed" | "none" | "unreadable", "items": [{"issue", "kind", "since", "days", "url", "title"}], "error"?}`, `items` in the order of the block.
