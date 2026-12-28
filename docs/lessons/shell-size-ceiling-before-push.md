# Check the shell size ceiling before pushing a change to dispatcher-invoke.sh

Tags: workflow, implement, dispatcher
Seen in: #530
Source: Failed pytest heads of #880, in the closure of Feature #793 ([comment](https://github.com/LauraMardones/headless-pr-workflow/issues/793#issuecomment-8088211883))

## Lesson

A change that adds lines to `scripts/dispatcher-invoke.sh` can break its line ceiling. Run `python -m pytest tests/test_dispatcher_shell_size.py` before pushing it.

## Why

Two pushed heads of PR #902 (`a4b9a85`, `1e143ff`) failed CI on this test, and `dcdee6e` then moved code to fit. PR #906 (#724) also needed a commit for the same ceiling (`6c80ae3`). A full CI run takes about 10 minutes to report this.

## How to apply

Put new logic in the Python package and keep the shell change small. When a story lists `scripts/dispatcher-invoke.sh` under Files affected, run that one test file before the first push with the shell change.
