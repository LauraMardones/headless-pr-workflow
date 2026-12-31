# Trace each new decision state through the whole workflow during refinement

Tags: workflow, refine, review, dispatcher
Seen in: #160
Source: [Review scope in #351](https://github.com/LauraMardones/headless-pr-workflow/issues/351) and [pending waiver handling in #357](https://github.com/LauraMardones/headless-pr-workflow/issues/357)

## Lesson

During refinement, trace a new decision state through every component that reads or changes it. Specify how work stops, who gets notified, what happens while the decision is pending and how work resumes.

## Why

#351 introduced a distinction between blockers and findings outside the story's scope. #357 followed up because review bookkeeping and the dispatcher also needed to respect a pending PO decision on a waiver.

## How to apply

Walk through one example from the first request for a decision to each possible outcome. For each affected component, record what it does on entry, on a repeated run while waiting and after the PO responds. Turn those expectations into acceptance criteria that cover premature restarts, duplicate notifications and the next action for each outcome.
