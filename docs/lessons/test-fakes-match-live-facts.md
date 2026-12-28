# A test fake uses the values the real system produces

Tags: workflow, implement, review
Seen in: #518
Source: bugs #894 (Deviation `review blocker, CI loop, residual risk`) and #955 → Defect Description

## Lesson

A fake for another step of the flow returns what that step really produces: the same board status, account and `author_association`. A fake with convenient values can hide the defect the test should find.

## Why

In #894 the fake review session set the card to `In implementation`, but the real `/review` writes no board status. In #955 the test's reviews came from the PO or a `COLLABORATOR`, but the dispatcher's review account is a `CONTRIBUTOR`. Both tests passed, and in real use no Codex fix round started after a review with blockers.

## How to apply

When a test fakes another command, account or service, read one real example of its output (a comment, a review, a card) or the code that writes it, and copy its status, account and association into the fake. Do not set by hand a state that the real step does not set.
