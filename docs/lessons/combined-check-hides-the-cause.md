# Read the parts behind a combined check before naming a cause

Tags: product, implement
Seen in: #617
Source: type:bug of #1048 (Feature #1078), [closure of Epic #617](https://github.com/LauraMardones/headless-pr-workflow/issues/617#issuecomment-8282310040)

## Lesson

A check that sums up other checks says only that something did not succeed. Code that reports why must read the parts behind it.

## Why

The `pytest` check fails when its test parts fail, and also when they were only cancelled. `hpw post-mortem` read only that check, so three ordinary pushes to PR #906 were reported as failed tests and a false `CI loop`. The first tests in PR #896 had no test parts, so they could not show the mistake.

## How to apply

Before code turns a check result into a fact, look up in the workflow file what makes that check fail. Read the parts when more than one cause is possible. Add a test for each cause, including a cancelled part under a failed summary.
