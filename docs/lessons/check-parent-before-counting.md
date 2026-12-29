# Verify parentage before counting an Epic's children

Tags: workflow, verify-closure
Seen in: #160
Source: [Epic #160 retro](../../specs/160-autonomous-story-execution/retro.md) (#398, #412, #615)

## Lesson

Count an issue in an Epic's totals only after verifying its current parent. Keep historical references and the Epic where someone discovered the issue separate from ownership.

## Why

The #160 summary counted #398 and #412, which belong to #418, and #615, which belongs to #530. The first two mention an earlier assignment. The third records where the team found the bug. These references inflated the totals for #160.

## How to apply

Before aggregating, compare each candidate's current `Parent epic:` field with the target Epic. Keep `Found under:` links for tracing discoveries. If the parent is unclear, flag the issue for verification before counting it. When quoting a published table, preserve it and document any discrepancy alongside it.
