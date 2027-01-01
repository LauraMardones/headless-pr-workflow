# Name the focused test files; CI `pytest` on the PR head is their evidence

Tags: workflow, implement
Seen in: #617
Source: spec #617 → Decisions "Private notes move into the repo"

## Lesson

Select the test files for the changed modules and their directly affected callers, and name them in the handoff. The required CI `pytest` run for the exact PR head is the focused test evidence; a local focused run is allowed but never required, and a skipped local run is no deviation. This restates `AGENTS.md` → Running Tests.

## Why

CI runs the same tests and more on every PR, and the green `pytest` check on the exact head already gates Ready for review; a required local run, or a deviation line for skipping it, adds cost without new evidence.

## How to apply

Find the test files for the changed code and its callers with repository search, name each with a reason in the handoff `--checks`, and cite the CI `pytest` run's result, run URL and head SHA. Run the files locally with `python -m pytest <files>` only when it helps.
