# A next step must name a command its target accepts

Tags: workflow, implement, review
Seen in: #530
Source: Deviation "review blocker" of #1009, in the closure of Feature #910 ([comment](https://github.com/LauraMardones/headless-pr-workflow/issues/910#issuecomment-8102281652))

## Lesson

When a change renders a command for the PO to run, check that the named command accepts exactly that argument form.

## Why

PR #1011 rendered `/spec "<working title>" <n>` while `.claude/commands/spec.md` told the session to stop on that form. Renderer and parser tests do not check this, and the PO could not have used option b. A review found it.

## How to apply

Read the argument rules of the command that the next step names. Add a contract test on that command file for the rendered form, as `test_spec_command_accepts_the_catch_all_new_epic_next_step` in `tests/test_spec_command.py` does.
