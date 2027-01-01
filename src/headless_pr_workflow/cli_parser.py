"""Argument parser for the hpw commands and the catalog and scaffold printers."""

from __future__ import annotations

import argparse
import json
import sys

from .catch_all_issue import KINDS
from .catalog import COMMANDS, find_command
from .review_rounds import FLOW_FILTER
from .merge_pr import MERGE_METHODS
from .review_policy import REVIEWER_PROVIDERS
from dataclasses import asdict


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hpw",
        description="Headless PR Workflow command scaffold.",
    )
    subparsers = parser.add_subparsers(dest="command")

    catalog_parser = subparsers.add_parser("catalog", help="List known workflow commands.")
    catalog_parser.add_argument("--json", action="store_true", help="Emit command catalog as JSON.")

    for command in COMMANDS:
        command_parser = subparsers.add_parser(command.name, help=command.description)
        command_parser.add_argument("target", nargs="?", help="PR, issue, branch, or repo target depending on command.")
        command_parser.add_argument("--repo", help="GitHub repository in OWNER/REPO format.")
        command_parser.add_argument("--json", action="store_true", help="Emit scaffold metadata as JSON.")
        if command.name == "pr-context":
            command_parser.add_argument("--include-raw", action="store_true", help="Include raw GitHub CLI payload in JSON output.")
        if command.name == "review-evidence-text":
            command_parser.add_argument(
                "--reviewer-provider",
                choices=REVIEWER_PROVIDERS,
                help="Provider running the review session. Required; printed on the `Reviewer provider:` line.",
            )
        if command.name == "codex-review-bookkeeping":
            command_parser.add_argument(
                "--all",
                action="store_true",
                help="Run for every open, non-draft PR instead of one PR number.",
            )
            command_parser.add_argument(
                "--dry-run",
                action="store_true",
                help="Report the decision without posting a comment or moving the story.",
            )
            command_parser.add_argument(
                "--errors-file",
                help="Write the failures of the run to this JSON file, for the failure notification (issue #330).",
            )
        if command.name == "target-branch-check":
            command_parser.add_argument("--expected-base", help="Expected PR base branch. Defaults to the repository default branch.")
        if command.name == "merge-owner":
            command_parser.add_argument(
                "--session-id",
                help="Current session identity. Defaults to HPW_SESSION_ID when unset.",
            )
            command_parser.add_argument(
                "--expected-owner",
                help="Explicit expected merge owner identity. Defaults to HPW_EXPECTED_MERGE_OWNER when unset.",
            )
            command_parser.add_argument(
                "--expected-owner-sha",
                help="Head SHA that the expected owner evidence applies to. Defaults to HPW_EXPECTED_MERGE_OWNER_SHA.",
            )
        if command.name == "merge-pr":
            command_parser.add_argument(
                "--method",
                choices=MERGE_METHODS,
                default="merge",
                help="Merge method to use for dry-run or live execution.",
            )
            command_parser.add_argument(
                "--expect-head",
                help="Refuse (exit 1, no merge) unless the freshly read PR head SHA equals this SHA.",
            )
            command_parser.add_argument(
                "--execute",
                action="store_true",
                help=(
                    "Perform the GitHub merge after fresh readiness gates pass. "
                    "No --admin, --auto, or branch deletion behavior is supported."
                ),
            )
        if command.name == "post-merge-sync":
            command_parser.add_argument(
                "--execute",
                action="store_true",
                help=(
                    "Perform the verified local sync sequence: backup, restore, fast-forward, verify, cleanup. "
                    "Without this flag the command is dry-run/report-only."
                ),
            )
            command_parser.add_argument(
                "--worktree",
                help="Inspect and operate on the Git worktree containing this path. Defaults to current directory.",
            )
        if command.name == "branch-cleanup":
            command_parser.add_argument(
                "--execute",
                action="store_true",
                help=(
                    "Perform verified safe deletions of local and remote branches. "
                    "Without this flag the command is dry-run/report-only."
                ),
            )
        if command.name == "catch-all-issue":
            command_parser.add_argument("number", nargs="?", type=int, help="Issue number for the `link` action.")
            command_parser.add_argument("--found-under", type=int, help="Epic number the work was found under (create).")
            command_parser.add_argument("--origin", help="https link to the finding in this repository (create).")
            command_parser.add_argument("--title", help="Issue title (create).")
            command_parser.add_argument("--reason", help="Short reason text for the issue body (create).")
            command_parser.add_argument(
                "--kind",
                choices=KINDS,
                default="story",
                help="Issue kind for create: bug for a defect, task for technical work that needs no user story, story by default.",
            )
        if command.name == "resolve-catch-all-thread":
            command_parser.add_argument("--thread", help="Review thread node id.")
            command_parser.add_argument("--issue", type=int, help="Catch-all issue number named in the thread reply.")
            command_parser.add_argument("--head", help="PR head SHA the session classified; refused when the PR head differs.")
        if command.name == "catch-all-m1":
            command_parser.add_argument("--date", help="Date of the sort entry, YYYY-MM-DD; defaults to today.")
            command_parser.add_argument("--repo-root", default=".", help="Local repository whose git object store holds the pinned spec.")
        if command.name == "next-step":
            command_parser.add_argument("--command", dest="step_command", help="The PO's command, for example `/spec` (render).")
            command_parser.add_argument("--number", help="Issue or PR number the command names; omit it only with `a terminal` (render).")
            command_parser.add_argument("--where", help="`Claude Code`, `Codex`, `a reply on GitHub`, `a terminal`, or `Claude Code or Codex` (render).")
            command_parser.add_argument("--then", help="What happens afterwards, one sentence (render).")
            command_parser.add_argument("--line", help="A rendered `Next step:` line to read back into its parts (check).")
        if command.name == "review-rounds":
            command_parser.add_argument("--last", type=int, help="Report the N most recently merged PRs.")
            command_parser.add_argument("--prs", help="Comma-separated PR numbers or ranges such as 309-355.")
            command_parser.add_argument(
                "--flow",
                choices=(FLOW_FILTER,),
                help="Limit the set to PRs whose closing issue is an executable issue labelled flow:orchestration or cp:critical-path.",
            )
        if command.name == "post-mortem":
            command_parser.add_argument("--issue", type=int, help="Issue number of the story, task, bug, feature or epic.")
            command_parser.add_argument("--epic", type=int, help="Closed Epic whose retro.md to print (retro).")
            command_parser.add_argument("--pr", type=int, help="Merged PR to read instead of the PR that closed the issue (story).")
            command_parser.add_argument("--summary", help="Drafted closure summary file to check (lessons).")
            command_parser.add_argument("--when-required", action="store_true", help="Print nothing when no post-mortem is required (story).")
        if command.name == "workflow-status":
            command_parser.add_argument(
                "--path",
                help="Local worktree path to inspect. Defaults to current working directory.",
            )

    return parser


def _print_catalog(as_json: bool) -> int:
    if as_json:
        print(json.dumps([asdict(command) for command in COMMANDS], indent=2))
        return 0

    for command in COMMANDS:
        print(f"{command.name}\t{command.priority}\t{command.phase}\t{command.command_type}\t{command.layer}\t{command.status}")
    return 0


def _print_scaffold(command_name: str, target: str | None, as_json: bool) -> int:
    command = find_command(command_name)
    if command is None:
        print(f"unknown command: {command_name}", file=sys.stderr)
        return 2

    payload = asdict(command)
    payload["target"] = target
    payload["implemented"] = False
    payload["message"] = "Command contract is scaffolded; live GitHub behavior is not implemented yet."

    if as_json:
        print(json.dumps(payload, indent=2))
        return 0

    print(f"{command.name}: {command.description}")
    print(f"status: {command.status}")
    print("implementation: pending")
    if target:
        print(f"target: {target}")
    return 0
