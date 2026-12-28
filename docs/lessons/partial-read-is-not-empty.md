# A partial read failure is not an empty result

Tags: workflow, implement, dispatcher
Seen in: #530
Source: P1 findings and Deviation (review blocker) of #1014, in the closure of Feature #912 ([comment](https://github.com/LauraMardones/headless-pr-workflow/issues/912#issuecomment-8102294144))

## Lesson

When code drops or resolves saved state because an item is missing from a list, the list must also name the items it could not read.

## Why

In PR #1020 a failed comment read for one issue made the age list answer `none`, so the retry script would have dropped that issue's queued Slack event. Codex found it as a P1. The fix added an `unreadable` list and a test.

## How to apply

For each rule that reads "not in the list" as "done", add a test in which the read of one item fails and the saved state must stay.
