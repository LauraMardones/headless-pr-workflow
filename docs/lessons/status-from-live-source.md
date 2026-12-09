# Report a status only from a live read

Tags: workflow, refine, implement, review, merge, verify-closure
Seen in: #617
Source: spec #617 → Decisions "Private notes move into the repo"

## Lesson

A status, label, check result or PR state is reported only from a read made in the same session from GitHub or from a command's output, never from memory, the issue text or an earlier comment.

## Why

Those sources go stale: a head moves, a check reruns, a label changes. A status copied from them reports a state that no longer holds.

## How to apply

Before writing a status, label, check result or PR state into a comment, read it again from GitHub or run the command, and report what that read shows.
