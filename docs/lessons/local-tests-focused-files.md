# Run focused test files locally, the full suite in CI

Tags: workflow, implement
Seen in: #617
Source: spec #617 → Decisions "Private notes move into the repo"

## Lesson

Run the test files for the changed modules and their directly affected callers locally, and leave the full suite to CI. This restates `AGENTS.md` → Running Tests.

## Why

The full suite is slow; CI runs it on every PR, so a local full run adds cost without new evidence.

## How to apply

Find the test files for the changed code and its callers with repository search, run only those with `python -m pytest <files>`, and record them in the handoff.
