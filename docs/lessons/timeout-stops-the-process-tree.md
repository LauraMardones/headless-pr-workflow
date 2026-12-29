# A timeout must stop the whole process tree

Tags: product, implement
Seen in: #530
Source: P1 findings of #639, in the closure comment of #697 (https://github.com/LauraMardones/headless-pr-workflow/issues/697#issuecomment-8079282687)

## Lesson

Code that starts another program with a time limit stops the whole process tree at the limit, and joins or closes the output pipe only after the tree is gone.

## Why

The started program can be a launcher whose child holds the output pipe open. Killing only the launcher left `scripts/codex-allowance.sh read` waiting on that pipe past its 30-second limit (P1 finding on PR #714).

## How to apply

Start the program in its own process group, kill the group at the limit, bound every later wait, and add a test with a launcher that has a silent child.
