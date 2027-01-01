# A guard whose settings a PR can edit needs a trusted base

Tags: workflow, refine, lens-pre-mortem
Seen in: #733
Source: P1 findings of #919, [closure of Feature #739](https://github.com/LauraMardones/headless-pr-workflow/issues/739#issuecomment-8131521742)

## Lesson

A check that reads its limits or exceptions from a file in the same pull request can be loosened by that pull request.

## Why

The first ratchet compared each file only with the record in the same tree, so raising both passed. Closing the gap took a spec change and a second issue (#929).

## How to apply

When refining a blocking check, ask whether one pull request can change both the checked thing and the check's settings. If so, compare the settings with the base version, or record the gap as accepted.
