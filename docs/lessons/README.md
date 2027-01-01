# Lessons

Lessons are short files that a session reads when its command matches a lesson's tag. `python3 scripts/lessons match --tag <tag>` lists the matching files; a session reads those files and no other lesson file.

## Format

A lesson is `docs/lessons/<slug>.md` with:

- a `# <title>` line;
- a `Tags:` line: exactly one kind tag and at least one topic tag, comma-separated;
- a `Seen in:` line: one or more Epic references `#<n>`;
- a `Source:` line;
- the sections `## Lesson`, `## Why` and `## How to apply`.

Kind tags:

- `workflow`: a lesson about how HPW works: commands, gates, sessions.
- `product`: a lesson about what is built.

## Tags

Topic tags: spec, refine, implement, review, merge, cleanup, verify-closure, unblock, dispatcher, lens-pre-mortem

A lens uses the tag `lens-<lens file stem>`, added to the `Topic tags:` line by the PR that adds the lens. `scripts/lessons` reads the vocabulary from that line only.

## Matching

`match` lists a lesson file when at least one of its topic tags is a requested tag (and its kind equals `--kind` when given). Read only the listed files.

## Rules

- The Tech Lead owns this folder and writes and edits lessons.
- The PO approves each lesson by merging its PR. No agent merges a PR that changes `docs/lessons/` (#862).
- A workflow lesson may change `AGENTS.md` and command files in the same PR.
- A lesson that recurs in a second Epic is promoted in the PR that records the second Epic: the PR adds a test, a lens question or a rule that replaces it, deletes the lesson file, removes it from `## Index` and adds a `## Promoted` entry.

## Index

- [`check-parent-before-counting.md`](check-parent-before-counting.md) — Verify parentage before counting an Epic's children — Tags: workflow, verify-closure
- [`combined-check-hides-the-cause.md`](combined-check-hides-the-cause.md) — Read the parts behind a combined check before naming a cause — Tags: product, implement
- [`credential-switch-covers-inheriting-scripts.md`](credential-switch-covers-inheriting-scripts.md) — A credential switch covers every script that inherits the credential — Tags: workflow, implement, dispatcher
- [`decision-states-across-the-workflow.md`](decision-states-across-the-workflow.md) — Trace each new decision state through the whole workflow during refinement — Tags: workflow, refine, review, dispatcher
- [`guard-settings-need-a-trusted-base.md`](guard-settings-need-a-trusted-base.md) — A guard whose settings a PR can edit needs a trusted base — Tags: workflow, refine, lens-pre-mortem
- [`local-tests-focused-files.md`](local-tests-focused-files.md) — Name the focused test files; CI `pytest` on the PR head is their evidence — Tags: workflow, implement
- [`next-step-names-an-accepted-command.md`](next-step-names-an-accepted-command.md) — A next step must name a command its target accepts — Tags: workflow, implement, review
- [`partial-read-is-not-empty.md`](partial-read-is-not-empty.md) — A partial read failure is not an empty result — Tags: workflow, implement, dispatcher
- [`reread-state-before-takeover.md`](reread-state-before-takeover.md) — Read ownership again right before work starts or is taken over — Tags: product, implement, dispatcher
- [`run-the-real-chain-early.md`](run-the-real-chain-early.md) — Run the whole chain for real before building the rest on it — Tags: workflow, spec, lens-pre-mortem
- [`shell-size-ceiling-before-push.md`](shell-size-ceiling-before-push.md) — Check the shell size ceiling before pushing a change to dispatcher-invoke.sh — Tags: workflow, implement, dispatcher
- [`status-from-live-source.md`](status-from-live-source.md) — Report a status only from a live read — Tags: workflow, refine, implement, review, merge, verify-closure
- [`test-fakes-match-live-facts.md`](test-fakes-match-live-facts.md) — A test fake uses the values the real system produces — Tags: workflow, implement, review
- [`timeout-stops-the-process-tree.md`](timeout-stops-the-process-tree.md) — A timeout must stop the whole process tree — Tags: product, implement

## Promoted

None.
