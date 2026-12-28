# Read ownership again right before work starts or is taken over

Tags: product, implement, dispatcher
Seen in: #518
Source: P1 findings of #528 (8) and #894 (1)

## Lesson

Code that starts, replays, resumes or takes over a piece of work reads the owner, the lease and the head again right before it acts. A state read earlier in the same run may no longer hold.

## Why

Seven of the eight P1 findings on PR #532 (#528) were about replay, resume or takeover. In several of them an owner's progress, finish or expired lease between the first read and the write let two sessions work on the same issue. The P1 finding on PR #901 (#894) was also about recovery: a second attempt lost the facts that made the fix round resumable.

## How to apply

For each path that can start work (new claim, replay, resume, recovery), list what can change between the read and the write. Read those facts again after every slow check, start nothing when they changed, and add a test that changes them in between.
