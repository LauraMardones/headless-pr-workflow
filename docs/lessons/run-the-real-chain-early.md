# Run the whole chain for real before building the rest on it

Tags: workflow, spec, lens-pre-mortem
Seen in: #518
Source: bugs #828, #886, #894 and #955, found by the live proof #543; residual risks of #788

## Lesson

When an Epic depends on a new runtime, sandbox or account, one early story runs the smallest whole chain in the real environment. A live proof only at the end finds the basic faults last.

## Why

Most of the worker was merged on 2026-11-14 and 2026-11-15, tested with fakes. The Windows app sandbox could not start Git Bash, so the worker moved to WSL 2 in December. The real runs from 2026-12-08 then found four bugs: the session could not write to `.git` (#828), no merge-owner marker was written (#886), and no fix round started after a review with blockers (#894, #955).

## How to apply

In the spec and the Feature pre-mortem, name each runtime, sandbox and account that has not been used before. Place a story early that takes one small real item through it, from start to commit, push, review, fix round and merge, and let the stories that build on the chain depend on it.
